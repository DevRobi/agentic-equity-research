"""Record a few "Ask the filings" answers for the static demo (scripts/export_demo_snapshot.py).

Runs the real ask flow (hybrid retrieval + one Claude answer per question) against saved research
databases, opened READ-ONLY: query vectors are computed but not cached, and nothing is written to the
databases. Claude is called through the Claude Code CLI (subscription), never the API.

    .venv/bin/python scripts/record_demo_answers.py --spec questions.json -o demo_answers.json

questions.json: [{"db": ".../research.sqlite3", "tickers": ["TPB"], "question": "..."}, ...]
Embeddings use the docling venv (.venv-docling) of the project given by --project (default: this repo).
"""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
os.environ['EQUITY_RESEARCH_LLM_PROVIDER'] = 'claude-code'  # subscription via `claude -p`, never API credits

from equity_research import ask, retrieval  # noqa: E402


def embedder_for(project, cache):
    python = Path(project) / '.venv-docling' / 'bin' / 'python'
    script = REPO / 'scripts' / 'embed_local.py'

    def embed(texts, root):
        import numpy as np
        with tempfile.TemporaryDirectory(prefix='sid-demo-embed-') as tmp:
            source, output = Path(tmp) / 'texts.json', Path(tmp) / 'vectors.npy'
            source.write_text(json.dumps(texts))
            done = subprocess.run([str(python), str(script), str(source), str(output), '--cache', str(cache)],
                                  capture_output=True, text=True, timeout=600)
            if done.returncode:
                raise RuntimeError('Local embedding failed: ' + done.stderr[-800:])
            return np.load(output, allow_pickle=False)
    return embed


def read_only(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    return db


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--spec', required=True, help='JSON list of {db, tickers, question}')
    parser.add_argument('-o', '--output', required=True)
    parser.add_argument('--project', default=str(REPO), help='checkout whose .venv-docling runs the embeddings')
    parser.add_argument('--cache', default=str(Path.home() / 'Library/Application Support/EquityResearch/embedding-models'))
    args = parser.parse_args(argv)

    embed = embedder_for(args.project, args.cache)
    retrieval.initialize = lambda db: None  # tables exist already; never write to a saved database

    def query_vector(db, root, query, embedder):  # cached vector if present, otherwise compute without saving
        import numpy as np
        from equity_research import app
        key = app.digest((retrieval.MODEL + query).encode())
        row = db.execute('SELECT vector FROM rag_query_vectors WHERE key=?', (key,)).fetchone()
        if row:
            return np.frombuffer(row['vector'], dtype='float32')
        return np.asarray(embedder(['query: ' + query], root)[0], dtype='float32')
    retrieval.query_vector = query_vector

    out = []
    for item in json.loads(Path(args.spec).read_text()):
        db = read_only(item['db'])
        started = time.time()
        try:
            result = ask.ask(db, Path(item['db']).parent, item['tickers'], item['question'], embedder=embed)
        finally:
            db.close()
        print(f"{item['tickers']} {time.time() - started:.0f}s {result['coverage']} "
              f"{sum(c['verified'] for c in result['citations'])}/{len(result['citations'])} verified", file=sys.stderr)
        out.append({**result, 'question': item['question'], 'tickers': item['tickers'],
                    'recorded_at': time.strftime('%Y-%m-%d')})
    Path(args.output).write_text(json.dumps(out, indent=1, default=str))
    print(args.output)


if __name__ == '__main__':
    main()
