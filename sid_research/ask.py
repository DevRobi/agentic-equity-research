"""Ask questions about researched companies: hybrid retrieval over stored filings + a Claude answer.

Flow: the question is searched in each selected company's indexed passages (keyword BM25 +
local e5 embeddings, see retrieval.py). The best passages are numbered P1..Pn and sent to
Claude (llm.complete: Claude Code CLI on the subscription, or the API). Claude must answer
only from those passages and back every claim with an exact quote, which is verified here
against the passage text. Nothing is written to the research database except query vectors.
"""
from __future__ import annotations

import json
import re

from . import llm, retrieval

SYSTEM = """You are an equity research assistant answering questions about public companies.
Answer ONLY from the numbered source passages supplied with the question. Do not use outside
knowledge, even if you know the answer; if the passages do not contain it, say so plainly.

Rules:
- Cite passages inline as [P3], [P1][P5].
- Back every factual claim with a citation whose quote is copied character for character
  from that passage (one sentence or table row, at least 15 characters).
- Use numbers only as printed in the passages, with their period and units. If you compute a
  ratio or difference, say it is your calculation.
- State dates. When passages disagree or come from different periods, say so.
- Each passage header says whose document it is. A passage marked INDUSTRY, REGULATOR or MACRO
  SOURCE is context about another entity (a peer, former parent, regulator or the economy):
  never attribute its figures to the selected company; name the entity it describes.
- Be concise: lead with the direct answer, then the supporting detail.
- coverage: "answered" if the passages fully answer the question, "partial" if only in part,
  "not_in_sources" if they don't address it."""

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "coverage": {"type": "string", "enum": ["answered", "partial", "not_in_sources"]},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"passage": {"type": "string"}, "quote": {"type": "string"}},
                "required": ["passage", "quote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answer", "coverage", "citations"],
    "additionalProperties": False,
}


def indexed_tickers(db):
    """Tickers with searchable passages, most passages first: [(ticker, passages, embedded)]."""
    retrieval.initialize(db)
    return [tuple(row) for row in db.execute(
        'SELECT ticker, COUNT(*), SUM(vector IS NOT NULL) FROM rag_passages GROUP BY ticker ORDER BY 2 DESC')]


def unindexed_tickers(db):
    """Researched companies with saved documents but no search index yet."""
    rows = db.execute("SELECT DISTINCT substr(issuer_id, 9) FROM disclosures WHERE issuer_id LIKE 'IMPROVE:%'").fetchall()
    indexed = {t for t, *_ in indexed_tickers(db)}
    return sorted(r[0] for r in rows if r[0] and r[0] not in indexed)


def retrieve(db, root, tickers, question, total=12, embedder=retrieval.embed, include_related=False):
    """Best passages across the chosen companies, labelled P1..Pn."""
    per = max(4, total // max(1, len(tickers)))
    passages = []
    for ticker in tickers:
        for hit in retrieval.search(db, root, ticker, question, limit=per, include_related=include_related, embedder=embedder):
            meta = hit['metadata']
            passages.append({'ticker': ticker, 'text': hit['text'], 'title': meta.get('title'),
                             'url': meta.get('url'), 'published_at': meta.get('published_at'),
                             'relation': meta.get('relation'), 'score': hit['score']})
    passages.sort(key=lambda p: p['score'], reverse=True)
    for i, p in enumerate(passages, 1):
        p['label'] = f'P{i}'
    return passages


def source_label(p):
    """Whose document a passage is: the company's own filing, or context about another entity."""
    relation = (p.get('relation') or 'company').lower()
    if relation == 'company':
        return f"{p['ticker']} own document"
    return f"{relation.upper()} SOURCE (collected for {p['ticker']}; not {p['ticker']}'s own filing)"


def _normalize(text):
    text = (text or '').replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    text = text.replace('–', '-').replace('—', '-').replace('\xa0', ' ')
    return re.sub(r'\s+', ' ', text).strip().lower()


def verify(citations, passages):
    """Mark each citation verified if its quote appears in the passage it names."""
    by_label = {p['label']: p for p in passages}
    checked = []
    for c in citations or []:
        label = str(c.get('passage', '')).strip().strip('[]')
        passage = by_label.get(label)
        quote = c.get('quote', '')
        ok = bool(passage) and len(_normalize(quote)) >= 15 and _normalize(quote) in _normalize(passage['text'])
        checked.append({**c, 'passage': label, 'verified': ok, 'source': passage})
    return checked


def _prompt(question, passages, history=None):
    lines = []
    for turn in (history or [])[-3:]:
        lines.append(f"Earlier question: {turn['question']}\nEarlier answer: {turn['answer'][:1500]}")
    lines.append(f'Question: {question}\n\nSource passages:')
    for p in passages:
        lines.append(f"[{p['label']}] {source_label(p)} · {p['title']} · {p['published_at'] or 'date unverified'}\n{p['text']}")
    return '\n\n'.join(lines)


def ask(db, root, tickers, question, history=None, complete=None, embedder=retrieval.embed, total=12, include_related=False):
    """Answer a question about the given companies from their stored documents."""
    tickers = [t for t in tickers if t]
    if not tickers or not question.strip():
        raise ValueError('Choose at least one company and type a question.')
    passages = retrieve(db, root, tickers, question, total=total, embedder=embedder, include_related=include_related)
    if not passages:
        return {'answer': 'No stored passages matched this question for the selected companies. '
                          'A search miss does not prove the fact is absent from the filings.',
                'coverage': 'not_in_sources', 'citations': [], 'passages': [], 'provider': None}
    request = {'system': SYSTEM, 'messages': [{'role': 'user', 'content': _prompt(question, passages, history)}],
               'max_tokens': 4000, 'json_schema': ANSWER_SCHEMA}
    result = (complete or llm.complete)(request)
    try:
        data = json.loads(result.text)
    except (TypeError, ValueError):
        match = re.search(r'\{.*\}', result.text or '', re.S)
        data = json.loads(match.group(0)) if match else {'answer': result.text, 'coverage': 'partial', 'citations': []}
    citations = verify(data.get('citations'), passages)
    return {'answer': data.get('answer', ''), 'coverage': data.get('coverage', 'partial'), 'citations': citations,
            'passages': passages, 'provider': getattr(result, 'provider', None), 'model': getattr(result, 'model', None)}
