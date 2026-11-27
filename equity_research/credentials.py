"""Local credentials outside the project, never included in research packets."""
import json
import os
from pathlib import Path

PATH = Path.home() / 'Library/Application Support/EquityResearch/credentials.json'
DEFAULT_MODEL = 'claude-sonnet-5-5'

def _key(field,environment):
    if os.environ.get(environment):
        return os.environ[environment]
    try:
        if PATH.stat().st_mode & 0o077:
            raise ValueError('Credential file must be accessible only to its owner (chmod 600).')
        return json.loads(PATH.read_text()).get(field)
    except FileNotFoundError:
        return None

def anthropic_key():return _key('anthropic_api_key','ANTHROPIC_API_KEY')

def exa_key():return _key('exa_api_key','EXA_API_KEY')

def save_anthropic_key(value):return _save_key('anthropic_api_key',value)

def save_exa_key(value):return _save_key('exa_api_key',value)

def _save_key(field,value):
    """Save a user-entered API key outside the project with owner-only permissions."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Enter a non-empty API key.')
    key = value.strip()
    PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(PATH.parent, 0o700)
    data = {}
    if PATH.exists():
        existing = json.loads(PATH.read_text())
        if not isinstance(existing, dict):
            raise ValueError('The local credentials file is not a JSON object.')
        data.update(existing)
    data[field] = key
    temp = PATH.with_name(f'.{PATH.name}.{os.getpid()}.tmp')
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, PATH)
        os.chmod(PATH, 0o600)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass

def research_model():
    return os.environ.get('EQUITY_RESEARCH_LLM_MODEL') or DEFAULT_MODEL


def research_key():
    """Truthy when some research model route is configured (API key or the Claude Code CLI)."""
    from .llm import available
    return available()
