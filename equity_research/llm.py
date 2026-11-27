"""Single entry point for every model call in Agentic Equity Research.

Providers (env EQUITY_RESEARCH_LLM_PROVIDER):
  claude-code  shell out to the local Claude Code CLI (uses the logged-in Claude subscription,
               no API credits). Default when no Anthropic API key is configured.
  anthropic    official Anthropic Python SDK; reads ANTHROPIC_API_KEY or the saved key.

Model: env EQUITY_RESEARCH_LLM_MODEL, default claude-sonnet-5-5.

A request is a neutral dict: {model, system, messages:[{role:'user',content}], max_tokens,
json_schema?}. Older saved payloads in the previous OpenAI chat shape are normalized here so
resumed jobs keep working.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field

DEFAULT_MODEL = 'claude-sonnet-5-5'
# USD per 1M tokens (Claude Haiku 5.5, prompts up to 100K tokens).
PRICES = {'claude-haiku-5-5': (0.10, 0.50), 'claude-sonnet-5-5': (2.00, 10.00), 'claude-opus-5-5': (4.00, 20.00)}
DEFAULT_PRICE = (4.00, 20.00)  # unknown model: reserve conservatively
CLAUDE_CLI = os.environ.get('EQUITY_RESEARCH_CLAUDE_CLI') or shutil.which('claude') or os.path.expanduser('~/.local/bin/claude')
CLI_TIMEOUT = int(os.environ.get('EQUITY_RESEARCH_CLAUDE_CLI_TIMEOUT', '900'))
JSON_INSTRUCTION = '\n\nRespond with one JSON object only: no prose, no Markdown code fences.'


class LLMError(RuntimeError):
    """Provider failure with a safe, user-facing message (never contains credentials)."""
    def __init__(self, message, kind='error', status=None, retry_after=None):
        super().__init__(message)
        self.kind = kind            # rate_limit | quota | refusal | max_tokens | not_logged_in | connection | error
        # `code` mirrors an HTTP status so existing stop-the-queue checks (401/402/429) keep working.
        self.code = status or {'auth': 401, 'not_logged_in': 401, 'not_installed': 401, 'rate_limit': 429, 'quota': 402}.get(kind)
        self.retry_after = retry_after


@dataclass
class Completion:
    text: str
    stop_reason: str = 'end_turn'
    usage: dict = field(default_factory=dict)
    model: str = DEFAULT_MODEL
    provider: str = 'test'
    cost: float = 0.0


def model():
    return os.environ.get('EQUITY_RESEARCH_LLM_MODEL') or DEFAULT_MODEL


def _api_key():
    from .credentials import anthropic_key
    return anthropic_key()


def provider():
    chosen = (os.environ.get('EQUITY_RESEARCH_LLM_PROVIDER') or '').strip().lower()
    if chosen in ('anthropic', 'claude-code'):
        return chosen
    if chosen:
        raise ValueError("EQUITY_RESEARCH_LLM_PROVIDER must be 'claude-code' or 'anthropic'")
    return 'anthropic' if _api_key() else 'claude-code'


def available():
    """True when a call could be attempted (key present, or the Claude Code CLI is installed)."""
    try:
        chosen = provider()
    except ValueError:
        return False
    return bool(_api_key()) if chosen == 'anthropic' else os.path.exists(CLAUDE_CLI)


def describe():
    try:
        return f'{provider()} · {model()}'
    except ValueError as exc:
        return str(exc)


def cost(usage, model_id=None):
    price_in, price_out = PRICES.get(model_id or model(), DEFAULT_PRICE)
    usage = usage or {}
    tokens_in = (usage.get('input_tokens') or 0) + (usage.get('cache_creation_input_tokens') or 0)
    cached = usage.get('cache_read_input_tokens') or 0
    return tokens_in * price_in / 1e6 + cached * price_in * 0.1 / 1e6 + (usage.get('output_tokens') or 0) * price_out / 1e6


def estimate(request):
    """Conservative pre-call reservation: UTF-8 bytes bound input tokens; full output allowance."""
    price_in, price_out = PRICES.get(request.get('model') or model(), DEFAULT_PRICE)
    size = len((request.get('system') or '').encode()) + sum(len(json.dumps(m.get('content', ''), ensure_ascii=False).encode()) for m in request['messages'])
    return size * price_in / 1e6 + request['max_tokens'] * price_out / 1e6


def _blocks(content):
    """Convert legacy OpenAI `file` parts (base64 PDF data URLs) into Anthropic document blocks."""
    if not isinstance(content, list):
        return content
    out = []
    for part in content:
        if isinstance(part, dict) and part.get('type') == 'file':
            data = (part.get('file') or {}).get('file_data', '')
            out.append({'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf',
                                                         'data': data.split(',', 1)[-1]}})
        else:
            out.append(part)
    return out


def normalize(payload):
    """Accept the neutral shape or a legacy OpenAI chat payload; return the neutral shape."""
    payload = dict(payload)
    system = payload.pop('system', None) or ''
    messages = []
    for message in payload.pop('messages', []) or []:
        if message.get('role') == 'system':
            system = (system + '\n\n' if system else '') + str(message.get('content', ''))
        else:
            messages.append({'role': message.get('role', 'user'), 'content': _blocks(message.get('content', ''))})
    if not messages:
        messages = [{'role': 'user', 'content': payload.pop('input', '') or ''}]
    legacy_json = (payload.pop('response_format', None) or {}).get('type') == 'json_object'
    for legacy in ('reasoning_effort', 'thinking', 'temperature', 'top_p', 'top_k'):
        payload.pop(legacy, None)
    max_tokens = payload.pop('max_completion_tokens', None) or payload.pop('max_tokens', None) or 8000
    chosen = payload.pop('model', None)
    if not chosen or not str(chosen).startswith('claude'):
        chosen = model()
    request = {'model': chosen, 'system': system, 'messages': messages, 'max_tokens': int(max_tokens)}
    if payload.get('json_schema'):
        request['json_schema'] = payload['json_schema']
    if payload.get('json', legacy_json) or request.get('json_schema'):
        request['json'] = True
    return request


def effort():
    """Thinking effort for model calls (env EQUITY_RESEARCH_LLM_EFFORT: low|medium|high; default low).

    Low matches the API route and is much faster for extraction-style JSON tasks;
    raise it for deeper reasoning at the cost of time and subscription usage.
    """
    value = (os.environ.get('EQUITY_RESEARCH_LLM_EFFORT') or 'low').strip().lower()
    return value if value in ('low', 'medium', 'high', 'xhigh', 'max') else 'low'


def concurrency():
    """Maximum model calls in flight at once per process (env EQUITY_RESEARCH_LLM_CONCURRENCY, default 8)."""
    try:
        return max(1, int(os.environ.get('EQUITY_RESEARCH_LLM_CONCURRENCY', '8')))
    except ValueError:
        return 8


# One process-wide gate, so parallel documents x parallel parts never exceed the limit.
_SLOTS = threading.BoundedSemaphore(concurrency())


def complete(request):
    """Run one model call through the configured provider and return a Completion."""
    request = normalize(request)
    chosen = provider()
    with _SLOTS:
        result = _anthropic(request) if chosen == 'anthropic' else _claude_code(request)
    if result.stop_reason == 'max_tokens':
        raise LLMError('Model output hit max_tokens before finishing; retry with a larger limit.', 'max_tokens')
    if result.stop_reason == 'refusal':
        raise LLMError('The model declined this request (stop_reason=refusal). No output was saved.', 'refusal')
    return result


def _system(request):
    return (request.get('system') or '') + (JSON_INSTRUCTION if request.get('json') and not request.get('json_schema') else '')


def _anthropic(request):
    import anthropic
    key = _api_key()
    if not key:
        raise LLMError('No Anthropic API key. Set ANTHROPIC_API_KEY or save one in the app, or use EQUITY_RESEARCH_LLM_PROVIDER=claude-code.', 'auth')
    client = anthropic.Anthropic(api_key=key)
    output_config = {'effort': effort()}
    if request.get('json_schema'):
        output_config['format'] = {'type': 'json_schema', 'schema': request['json_schema']}
    try:
        response = client.messages.create(model=request['model'], max_tokens=request['max_tokens'],
                                          system=_system(request), messages=request['messages'],
                                          output_config=output_config)
    except anthropic.RateLimitError as exc:
        raise LLMError('Anthropic rate limit reached (HTTP 429). Saved work is retained; no automatic paid retry was made.',
                       'rate_limit', 429, exc.response.headers.get('retry-after')) from exc
    except anthropic.APIStatusError as exc:
        kind = 'quota' if exc.status_code in (402,) else 'error'
        raise LLMError(f'Anthropic API error (HTTP {exc.status_code}).', kind, exc.status_code) from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError('Could not reach the Anthropic API (network error).', 'connection') from exc
    usage = {'input_tokens': response.usage.input_tokens, 'output_tokens': response.usage.output_tokens,
             'cache_read_input_tokens': getattr(response.usage, 'cache_read_input_tokens', 0) or 0,
             'cache_creation_input_tokens': getattr(response.usage, 'cache_creation_input_tokens', 0) or 0}
    if response.stop_reason in ('max_tokens', 'refusal'):
        return Completion('', response.stop_reason, usage, response.model, 'anthropic', cost(usage, request['model']))
    text = ''.join(block.text for block in response.content if block.type == 'text')
    return Completion(text, response.stop_reason, usage, response.model, 'anthropic', cost(usage, request['model']))


def _claude_code(request, runner=None):
    """One tool-less, non-persistent Claude Code turn; prompt on stdin, JSON envelope on stdout."""
    if not os.path.exists(CLAUDE_CLI):
        raise LLMError(f'Claude Code CLI not found at {CLAUDE_CLI}. Install it or set EQUITY_RESEARCH_CLAUDE_CLI / EQUITY_RESEARCH_LLM_PROVIDER=anthropic.', 'not_installed')
    env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}  # bill the subscription, not an API key
    runner = runner or subprocess.run
    with tempfile.TemporaryDirectory() as empty:  # no project CLAUDE.md or settings leak into the call
        prompt, files = cli_prompt(request['messages'], empty)
        # Single-shot call: no tools, except Read when a PDF must be read from the temp folder.
        tools = ['--tools', 'Read', '--allowedTools', 'Read'] if files else ['--tools', '']
        command = [CLAUDE_CLI, '-p', '--output-format', 'json', '--model', request['model'], '--effort', effort(), *tools,
                   '--no-session-persistence', '--system-prompt', _system(request) or 'You are a careful equity research analyst.']
        if request.get('json_schema'):
            command += ['--json-schema', json.dumps(request['json_schema'])]
        try:
            proc = runner(command, input=prompt, capture_output=True, text=True, timeout=CLI_TIMEOUT, cwd=empty, env=env)
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f'Claude Code CLI did not answer within {CLI_TIMEOUT}s.', 'connection') from exc
    return parse_cli_output(proc.stdout, proc.returncode, proc.stderr, request['model'])


def cli_prompt(messages, folder=None):
    """Flatten a (possibly multi-turn repair) conversation into one stdin prompt for the CLI.

    PDF document blocks are written into `folder` and referenced by path. Returns (prompt, files).
    """
    import base64
    files = []

    def render(content):
        if not isinstance(content, list):
            return str(content)
        pieces = []
        for part in content:
            if isinstance(part, dict) and part.get('type') == 'document' and folder:
                path = os.path.join(folder, f'source_{len(files) + 1}.pdf')
                with open(path, 'wb') as handle:
                    handle.write(base64.b64decode(part['source']['data']))
                files.append(path)
                pieces.append(f'[Attached PDF: read the whole file at {path} with the Read tool before answering.]')
            elif isinstance(part, dict) and part.get('type') == 'image' and folder:
                path = os.path.join(folder, f'image_{len(files) + 1}.png')
                with open(path, 'wb') as handle:
                    handle.write(base64.b64decode(part['source']['data']))
                files.append(path)
                pieces.append(f'[Attached image: view {path} with the Read tool before answering.]')
            elif isinstance(part, dict) and part.get('type') == 'text':
                pieces.append(part.get('text', ''))
        return '\n'.join(pieces)

    if len(messages) == 1:
        return render(messages[0]['content']), files
    parts = []
    for message in messages:
        label = 'Your previous response' if message.get('role') == 'assistant' else 'Request'
        parts.append(f'### {label}\n{render(message["content"])}')
    return '\n\n'.join(parts), files


def log_call(model_id, usage, output_chars):
    """Append one line per model call to <data dir>/logs/llm_calls.jsonl (timings and token counts)."""
    try:
        import datetime
        root = os.environ.get('EQUITY_RESEARCH_DATA_DIR') or os.path.expanduser('~/Library/Application Support/EquityResearch')
        path = os.path.join(root, 'logs')
        os.makedirs(path, exist_ok=True)
        line = dict(at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), model=model_id,
                    output_chars=output_chars, **usage)
        with open(os.path.join(path, 'llm_calls.jsonl'), 'a') as handle:
            handle.write(json.dumps(line) + '\n')
    except OSError:
        pass


def parse_cli_output(stdout, returncode=0, stderr='', model_id=DEFAULT_MODEL):
    try:
        data = json.loads(stdout)
    except (TypeError, ValueError):
        detail = (stderr or stdout or '').strip().splitlines()[-1:] or ['no output']
        raise LLMError(f'Claude Code CLI returned no JSON (exit {returncode}): {detail[0][:200]}', 'error')
    message = str(data.get('result') or '')
    if data.get('is_error') or data.get('subtype') not in (None, 'success'):
        lowered = message.lower()
        if 'not logged in' in lowered or '/login' in lowered:
            raise LLMError('Claude Code is not logged in. Run `claude` once in a terminal and complete /login, then retry.', 'not_logged_in')
        if 'limit' in lowered or 'usage' in lowered:
            raise LLMError('Claude Code usage limit reached: ' + message[:200], 'rate_limit', 429)
        raise LLMError('Claude Code CLI error: ' + message[:300], 'error')
    usage = data.get('usage') or {}
    usage = {k: usage.get(k, 0) for k in ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')}
    usage.update({k: data[k] for k in ('duration_ms', 'duration_api_ms', 'num_turns') if k in data})
    log_call(model_id, usage, len(message))
    if data.get('structured_output') is not None:
        text = json.dumps(data['structured_output'], ensure_ascii=False)
    else:
        text = message
    stop = data.get('stop_reason') or 'end_turn'
    if stop not in ('max_tokens', 'refusal'):
        stop = 'end_turn'
    # Subscription usage is not billed per token; record the API-equivalent cost separately.
    return Completion(text, stop, usage, model_id, 'claude-code', 0.0)


def coerce(raw):
    """Test seam: accept a Completion or raw Anthropic Messages JSON (bytes/str/dict)."""
    if isinstance(raw, Completion):
        return raw
    data = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
    if not isinstance(data, dict) or not isinstance(data.get('content'), list):
        raise LLMError('Provider response has no content blocks', 'error')
    text = ''.join(b.get('text', '') for b in data['content'] if isinstance(b, dict) and b.get('type') == 'text')
    return Completion(text, data.get('stop_reason') or 'end_turn', data.get('usage') or {}, data.get('model') or model(), 'test')


URL_PATTERN = __import__('re').compile(r'https?://[^\s"\'<>\\)\]]+')


def web_search(prompt, *, allowed_domains=None, max_uses=4, max_tokens=4000, system=None, runner=None):
    """Model-driven web search. Returns (answer_text, consulted_urls).

    consulted_urls come from the search tool's own results (never from the model's prose), so
    callers can reject any URL the model names that the tool never returned.
    """
    system = system or 'You are a careful research assistant. Search results are leads, not evidence.'
    if provider() == 'anthropic':
        return _anthropic_search(prompt, allowed_domains, max_uses, max_tokens, system)
    return _claude_code_search(prompt, allowed_domains, max_uses, system, runner)


def _anthropic_search(prompt, allowed_domains, max_uses, max_tokens, system):
    import anthropic
    key = _api_key()
    if not key:
        raise LLMError('No Anthropic API key for web search. Set ANTHROPIC_API_KEY or use EQUITY_RESEARCH_LLM_PROVIDER=claude-code.', 'auth')
    tool = {'type': 'web_search_20250305', 'name': 'web_search', 'max_uses': max_uses}
    if allowed_domains:
        tool['allowed_domains'] = list(allowed_domains)
    try:
        response = anthropic.Anthropic(api_key=key).messages.create(
            model=model(), max_tokens=max_tokens, system=system, tools=[tool],
            messages=[{'role': 'user', 'content': prompt}], output_config={'effort': effort()})
    except anthropic.RateLimitError as exc:
        raise LLMError('Anthropic rate limit reached during web search (HTTP 429).', 'rate_limit', 429) from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f'Anthropic web search failed (HTTP {exc.status_code}).', 'error', exc.status_code) from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError('Could not reach the Anthropic API for web search.', 'connection') from exc
    if response.stop_reason == 'refusal':
        raise LLMError('The model declined this search request.', 'refusal')
    consulted, texts = set(), []
    for block in response.content:
        if block.type == 'web_search_tool_result' and isinstance(block.content, list):
            consulted.update(item.url for item in block.content if getattr(item, 'url', None))
        elif block.type == 'text':
            texts.append(block.text)
            for citation in getattr(block, 'citations', None) or []:
                if getattr(citation, 'url', None):
                    consulted.add(citation.url)
    return '\n'.join(texts), consulted


def _claude_code_search(prompt, allowed_domains, max_uses, system, runner=None):
    if not os.path.exists(CLAUDE_CLI):
        raise LLMError(f'Claude Code CLI not found at {CLAUDE_CLI}.', 'not_installed')
    if allowed_domains:
        prompt += '\n\nRestrict searches to these domains: ' + ', '.join(allowed_domains)
    prompt += f'\n\nUse at most {max_uses} searches.'
    command = [CLAUDE_CLI, '-p', '--output-format', 'stream-json', '--verbose', '--model', model(), '--effort', effort(),
               '--tools', 'WebSearch', '--allowedTools', 'WebSearch', '--no-session-persistence',
               '--system-prompt', system + JSON_INSTRUCTION]
    env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}
    runner = runner or subprocess.run
    with tempfile.TemporaryDirectory() as empty:
        try:
            proc = runner(command, input=prompt, capture_output=True, text=True, timeout=CLI_TIMEOUT, cwd=empty, env=env)
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f'Claude Code web search did not finish within {CLI_TIMEOUT}s.', 'connection') from exc
    return parse_search_stream(proc.stdout, proc.returncode, proc.stderr)


def parse_search_stream(stdout, returncode=0, stderr=''):
    """Final answer from the `result` event; consulted URLs only from WebSearch tool results."""
    consulted, final = set(), None
    for line in (stdout or '').splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get('type') == 'result':
            final = event
        elif event.get('type') == 'user':
            for block in (event.get('message') or {}).get('content') or []:
                if isinstance(block, dict) and block.get('type') == 'tool_result':
                    consulted.update(url.rstrip('.,;') for url in URL_PATTERN.findall(json.dumps(block.get('content'))))
    if final is None:
        raise LLMError(f'Claude Code web search returned no result (exit {returncode}): {(stderr or "")[-200:]}', 'error')
    completion = parse_cli_output(json.dumps(final), returncode, stderr)
    return completion.text, consulted
