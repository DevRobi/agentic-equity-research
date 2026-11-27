"""llm.py: provider selection, Claude Code CLI subprocess handling and the Anthropic SDK path (all mocked)."""
import base64
from pathlib import Path
import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from equity_research import llm


def cli_result(**fields):
    data = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '{"ok": true}',
            'stop_reason': 'end_turn', 'usage': {'input_tokens': 12, 'output_tokens': 3}}
    data.update(fields)
    return SimpleNamespace(stdout=json.dumps(data), stderr='', returncode=0)


class ProviderTests(unittest.TestCase):
    def test_default_model_is_sonnet_and_overridable(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(llm.model(), 'claude-sonnet-5-5')
        with patch.dict(os.environ, {'EQUITY_RESEARCH_LLM_MODEL': 'claude-sonnet-5-5'}):
            self.assertEqual(llm.model(), 'claude-sonnet-5-5')

    def test_provider_defaults_to_claude_code_without_a_key(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(llm, '_api_key', return_value=None):
            self.assertEqual(llm.provider(), 'claude-code')
        with patch.dict(os.environ, {}, clear=True), patch.object(llm, '_api_key', return_value='k'):
            self.assertEqual(llm.provider(), 'anthropic')
        with patch.dict(os.environ, {'EQUITY_RESEARCH_LLM_PROVIDER': 'claude-code'}), patch.object(llm, '_api_key', return_value='k'):
            self.assertEqual(llm.provider(), 'claude-code')
        with patch.dict(os.environ, {'EQUITY_RESEARCH_LLM_PROVIDER': 'openai'}):
            with self.assertRaises(ValueError):
                llm.provider()

    def test_cost_uses_model_prices(self):
        self.assertAlmostEqual(llm.cost({'input_tokens': 2_000_000, 'output_tokens': 1_000_000}), 14.0)
        self.assertAlmostEqual(llm.cost({'input_tokens': 2_000_000, 'output_tokens': 1_000_000}, 'claude-haiku-5-5'), 0.70)

    def test_normalize_strips_parameters_claude_rejects(self):
        request = llm.normalize(dict(model='gpt-6-luna', temperature=0.2, top_p=1, reasoning_effort='none',
                                     messages=[dict(role='system', content='S'), dict(role='user', content='U')],
                                     response_format={'type': 'json_object'}, max_completion_tokens=99))
        self.assertEqual(request, {'model': 'claude-sonnet-5-5', 'system': 'S', 'max_tokens': 99, 'json': True,
                                   'messages': [{'role': 'user', 'content': 'U'}]})


class ClaudeCodeTests(unittest.TestCase):
    def setUp(self):
        self.exists = patch.object(llm.os.path, 'exists', return_value=True)
        self.exists.start()

    def tearDown(self):
        self.exists.stop()

    def run_cli(self, result, request=None):
        runner = Mock(return_value=result)
        request = request or llm.normalize(dict(system='Be brief.', messages=[dict(role='user', content='Reply with OK')], max_tokens=50))
        return llm._claude_code(request, runner=runner), runner

    def test_command_is_single_shot_tool_less_and_prompt_goes_to_stdin(self):
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'must-not-leak'}):
            completion, runner = self.run_cli(cli_result(result='OK'))
        command = runner.call_args.args[0]
        kwargs = runner.call_args.kwargs
        self.assertEqual(command[1:5], ['-p', '--output-format', 'json', '--model'])
        self.assertEqual(command[command.index('--tools') + 1], '')
        self.assertIn('--no-session-persistence', command)
        self.assertEqual(command[command.index('--system-prompt') + 1], 'Be brief.')
        self.assertEqual(kwargs['input'], 'Reply with OK')
        self.assertTrue(kwargs['timeout'] > 0)
        self.assertNotIn('ANTHROPIC_API_KEY', kwargs['env'])
        self.assertEqual((completion.text, completion.provider, completion.cost), ('OK', 'claude-code', 0.0))
        self.assertEqual(completion.usage['input_tokens'], 12)

    def test_json_schema_uses_structured_output(self):
        schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok'], 'additionalProperties': False}
        request = llm.normalize(dict(messages=[dict(role='user', content='x')], json_schema=schema))
        completion, runner = self.run_cli(cli_result(result='', structured_output={'ok': True}), request)
        command = runner.call_args.args[0]
        self.assertEqual(json.loads(command[command.index('--json-schema') + 1]), schema)
        self.assertEqual(json.loads(completion.text), {'ok': True})

    def test_not_logged_in_gives_a_clear_error(self):
        with self.assertRaises(llm.LLMError) as caught:
            self.run_cli(cli_result(is_error=True, result='Not logged in · Please run /login'))
        self.assertEqual(caught.exception.kind, 'not_logged_in')
        self.assertEqual(caught.exception.code, 401)
        self.assertIn('/login', str(caught.exception))

    def test_timeout_and_garbage_output(self):
        runner = Mock(side_effect=subprocess.TimeoutExpired('claude', 5))
        with self.assertRaises(llm.LLMError) as caught:
            llm._claude_code(llm.normalize(dict(messages=[dict(role='user', content='x')])), runner=runner)
        self.assertEqual(caught.exception.kind, 'connection')
        with self.assertRaises(llm.LLMError):
            llm.parse_cli_output('not json', 1, 'boom')

    def test_missing_cli(self):
        with patch.object(llm.os.path, 'exists', return_value=False):
            with self.assertRaises(llm.LLMError) as caught:
                llm._claude_code(llm.normalize(dict(messages=[dict(role='user', content='x')])), runner=Mock())
        self.assertEqual(caught.exception.kind, 'not_installed')

    def test_max_tokens_and_refusal_are_raised_by_complete(self):
        with patch.object(llm, 'provider', return_value='claude-code'):
            for stop in ('max_tokens', 'refusal'):
                with patch.object(llm, '_claude_code', return_value=llm.Completion('', stop)):
                    with self.assertRaises(llm.LLMError) as caught:
                        llm.complete(dict(messages=[dict(role='user', content='x')]))
                    self.assertEqual(caught.exception.kind, stop)

    def test_pdf_and_repair_turns_are_flattened_for_the_cli(self):
        import tempfile
        pdf = {'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf', 'data': base64.b64encode(b'%PDF-1').decode()}}
        messages = [{'role': 'user', 'content': [pdf, {'type': 'text', 'text': 'Read it.'}]},
                    {'role': 'assistant', 'content': '{"bad": }'}, {'role': 'user', 'content': 'Fix the JSON.'}]
        with tempfile.TemporaryDirectory() as folder:
            prompt, files = llm.cli_prompt(messages, folder)
            self.assertEqual(Path(files[0]).read_bytes(), b'%PDF-1')
        self.assertIn('Your previous response', prompt)
        self.assertIn('Fix the JSON.', prompt)
        self.assertIn('Read tool', prompt)

    def test_web_search_urls_come_only_from_tool_results(self):
        events = [
            {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'Links: [{"url": "https://www.sec.gov/filing"}]'}]}},
            {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '{"sources": [{"url": "https://invented.example"}]}'},
        ]
        text, consulted = llm.parse_search_stream('\n'.join(json.dumps(e) for e in events))
        self.assertEqual(consulted, {'https://www.sec.gov/filing'})
        self.assertIn('invented.example', text)


class AnthropicTests(unittest.TestCase):
    def fake_client(self, response=None, error=None):
        create = Mock(return_value=response, side_effect=error)
        client = SimpleNamespace(messages=SimpleNamespace(create=create))
        return client, create

    def response(self, stop='end_turn', text='{"ok": true}'):
        return SimpleNamespace(stop_reason=stop, model='claude-sonnet-5-5',
                               content=[SimpleNamespace(type='text', text=text)],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0, cache_creation_input_tokens=0))

    def call(self, client, request=None):
        with patch.object(llm, '_api_key', return_value='test-key'), patch('anthropic.Anthropic', return_value=client):
            return llm._anthropic(llm.normalize(request or dict(messages=[dict(role='system', content='S'), dict(role='user', content='U')], json=True, max_tokens=500)))

    def test_request_shape_has_effort_and_no_sampling_or_thinking(self):
        client, create = self.fake_client(self.response())
        completion = self.call(client)
        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs['model'], 'claude-sonnet-5-5')
        self.assertEqual(kwargs['output_config'], {'effort': 'low'})
        self.assertTrue(kwargs['system'].startswith('S'))
        self.assertEqual(kwargs['messages'], [{'role': 'user', 'content': 'U'}])
        for forbidden in ('temperature', 'top_p', 'top_k', 'thinking'):
            self.assertNotIn(forbidden, kwargs)
        self.assertEqual(completion.text, '{"ok": true}')
        self.assertAlmostEqual(completion.cost, 1000 * 2.00 / 1e6 + 100 * 10.00 / 1e6)

    def test_structured_output_schema_is_passed(self):
        schema = {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False}
        client, create = self.fake_client(self.response())
        self.call(client, dict(messages=[dict(role='user', content='U')], json_schema=schema))
        self.assertEqual(create.call_args.kwargs['output_config']['format'], {'type': 'json_schema', 'schema': schema})

    def test_refusal_stop_reason_returns_no_text(self):
        client, _ = self.fake_client(self.response('refusal', 'partial'))
        self.assertEqual(self.call(client).stop_reason, 'refusal')
        self.assertEqual(self.call(client).text, '')

    def test_rate_limit_is_mapped(self):
        import anthropic
        import httpx2
        response = httpx2.Response(429, headers={'retry-after': '20'}, request=httpx2.Request('POST', 'https://api.anthropic.com/v1/messages'))
        client, _ = self.fake_client(error=anthropic.RateLimitError('slow down', response=response, body=None))
        with self.assertRaises(llm.LLMError) as caught:
            self.call(client)
        self.assertEqual((caught.exception.kind, caught.exception.code, caught.exception.retry_after), ('rate_limit', 429, '20'))

    def test_missing_key_is_an_auth_error(self):
        with patch.object(llm, '_api_key', return_value=None):
            with self.assertRaises(llm.LLMError) as caught:
                llm._anthropic(llm.normalize(dict(messages=[dict(role='user', content='x')])))
        self.assertEqual(caught.exception.code, 401)


if __name__ == '__main__':
    unittest.main()
