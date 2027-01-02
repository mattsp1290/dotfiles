"""Behavioral tests with disposable CLI doubles; no subscription requests."""
import importlib.util
import json
import os
import signal
import time
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'panel.py'
spec = importlib.util.spec_from_file_location('panel', SCRIPT)
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)

FAKE = r'''#!PYTHON
import json, os, pathlib, sys, time
seat = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
assert not any(k in os.environ for k in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'CURSOR_API_KEY', 'XAI_API_KEY', 'XAI_BASE_URL'))
for key in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'GOOGLE_GENAI_USE_VERTEXAI', 'GOOGLE_APPLICATION_CREDENTIALS', 'GOOGLE_CLOUD_PROJECT', 'AGY_ADC_AUTH', 'GOOGLE_GENAI_USE_ENTERPRISE'):
 if seat == 'agy':
  assert key not in os.environ, key
 else:
  assert os.environ[key] == os.environ['TEST_EXPECT_' + key], key
if args[-2:] == ['auth','status']:
 print(json.dumps({'loggedIn':True,'authMethod':'claude.ai'}))
elif args[-2:] == ['login','status']:
 print('Logged in using ChatGPT')
elif args == ['usage']:
 sys.exit(1 if os.getenv('TEST_API_AUTH') else 0)
elif args[-1:] == ['--help']:
 if seat == 'agy':
  print('-p --model --output-format --dangerously-skip-permissions', file=sys.stderr); sys.exit(0)
 print('--dangerously-skip-permissions --dangerously-bypass-approvals-and-sandbox -p --reasoning-effort --deny --permission-mode --no-subagents --no-memory --disable-web-search --print --model --verbose --ask-for-approval --skip-git-repo-check --ignore-user-config --ephemeral --sandbox --json --output-last-message --safe-mode --effort --tools --no-session-persistence --output-format', file=sys.stderr if seat == 'agy' else sys.stdout)
elif args == ['models']:
 print('gemini-4-neon-high\ngemini-4-neon-low')
else:
 if os.environ.get('TEST_FAIL_SEAT') == seat:
  print('quota exhausted', file=sys.stderr); sys.exit(7)
 if os.environ.get('TEST_SLEEP_SEAT') == seat:
  print('quota/reset diagnostic before timeout', file=sys.stderr, flush=True)
  if os.environ.get('TEST_STARTED'):
   pathlib.Path(os.environ['TEST_STARTED']).write_text(str(os.getpid()))
  time.sleep(30)
 assert pathlib.Path.cwd() == pathlib.Path(os.environ['TEST_REPO'])
 assert not any(flag in args for flag in ('--tools', '--deny', '--safe-mode', '--ignore-user-config', '--no-subagents', '--no-memory', '--disable-web-search'))
 if seat == 'claude': assert '--dangerously-skip-permissions' in args
 if seat == 'codex':
  assert '--dangerously-bypass-approvals-and-sandbox' in args
  assert '--sandbox' not in args
 if seat == 'agy':
  assert '--dangerously-skip-permissions' in args
  assert '--sandbox' not in args
 if os.getenv('TEST_MUTATE') == seat:
  pathlib.Path('source.txt').write_text('changed by agent')
 if seat == 'agy':
  assert sys.stdin.read() == ''
  assert len(args) == 6 and args[1] == '--model' and args[3:] == ['--dangerously-skip-permissions', '--output-format', 'json']
  assert args[0].startswith('-p=Read the full request in ')
  prompt = pathlib.Path(args[0].split(' in ',1)[1].split(' and follow it exactly.',1)[0]).read_text()
 else:
  prompt = sys.stdin.read()
 result = 'proposal: ' + prompt
 if seat == 'codex':
  target = args[args.index('--output-last-message')+1]
  pathlib.Path(target).write_text(result)
  print(json.dumps({'type':'turn.completed'}))
 elif seat == 'claude':
  print(json.dumps([{'type':'system','model':'claude-opus-5-5'},
                    {'type':'result','result':result,
                     'modelUsage':{'claude-opus-5-5':{},'claude-haiku-5':{}}}]))
 else:
  print(json.dumps({'response':result,'status':'SUCCESS'}))
'''


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        (self.root / 'source.txt').write_text('original source')
        subprocess.run(['git', '-C', str(self.root), 'add', 'source.txt'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'core.hooksPath=/dev/null',
                        '-c', 'commit.gpgsign=false', '-c', 'user.name=Fixture',
                        '-c', 'user.email=fixture@example.com', 'commit', '-qm', 'fixture'], check=True)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ('claude', 'codex', 'agy'):
            path = self.bin / name
            path.write_text(FAKE.replace('#!PYTHON', '#!' + sys.executable))
            path.chmod(0o700)
        self.prompt = self.root / 'packet.md'
        self.prompt.write_bytes(b'literal `touch NO` $(touch NO) $HOME; preserve this text\r\n')
        routing = dict(GEMINI_API_KEY='sentinel', GOOGLE_API_KEY='sentinel', GOOGLE_GENAI_USE_VERTEXAI='1',
                       GOOGLE_APPLICATION_CREDENTIALS='sentinel', GOOGLE_CLOUD_PROJECT='cloud-project',
                       AGY_ADC_AUTH='1', GOOGLE_GENAI_USE_ENTERPRISE='1')
        self.env = dict(os.environ, **routing, **{'TEST_EXPECT_' + k: v for k, v in routing.items()})
        self.env.update(dict(PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                        ANTHROPIC_API_KEY='sentinel', OPENAI_API_KEY='sentinel',
                        CURSOR_API_KEY='sentinel',
                        XAI_API_KEY='sentinel', XAI_BASE_URL='sentinel', TEST_REPO=str(self.root)))

    def run_cli(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args],
                              cwd=self.root, env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=15)

    def test_three_seats_literal_transport_and_provenance(self):
        out = self.root / 'results'
        run = self.run_cli('run', '--prompt', str(self.prompt), '--out', str(out))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        records = json.loads((out / 'manifest.json').read_text())
        self.assertEqual({r['seat'] for r in records}, set(panel.SEATS))
        self.assertEqual(len({r['prompt_sha256'] for r in records}), 1)
        for seat in panel.SEATS:
            self.assertTrue(next(r for r in records if r['seat'] == seat)['repository_unchanged'])
            self.assertEqual((out / seat / 'response.md').read_text().strip(),
                             'proposal: ' + self.prompt.read_text().strip())
        self.assertFalse((self.root / 'NO').exists())
        self.assertEqual((out / 'prompt.md').read_bytes(), self.prompt.read_bytes())
        self.assertEqual(records[0]['prompt_sha256'], panel.hashlib.sha256(self.prompt.read_bytes()).hexdigest())
        self.assertEqual(out.stat().st_mode & 0o777, 0o700)
        again = self.run_cli('run', '--prompt', str(self.prompt), '--out', str(out))
        self.assertNotEqual(again.returncode, 0)
        self.assertEqual(json.loads((out / 'manifest.json').read_text()), records)

    def test_agent_edits_fail_verification_and_preserve_report_and_source(self):
        # Same dirty filename before/after: status alone would miss this edit.
        (self.root / 'source.txt').write_text('existing dirty change')
        out = self.root / 'mutation'
        run = self.run_cli('run', '--seat', 'sol', '--prompt', str(self.prompt),
                           '--out', str(out), TEST_MUTATE='codex')
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        report = json.loads((out / 'repository-verification.json').read_text())
        self.assertFalse(report['unchanged'])
        self.assertEqual(report['changed_paths'], ['source.txt'])
        self.assertTrue((out / 'sol/response.md').exists())
        self.assertEqual((self.root / 'source.txt').read_text(), 'changed by agent')
        self.assertEqual(json.loads((out / 'manifest.json').read_text())[0]['status'], 'failed')

    def test_partial_failure_is_not_success_and_retry_is_isolated(self):
        out = self.root / 'partial'
        run = self.run_cli('run', '--prompt', str(self.prompt), '--out', str(out),
                           TEST_FAIL_SEAT='agy')
        self.assertEqual(run.returncode, 1)
        states = {r['seat']: r['status'] for r in json.loads((out / 'manifest.json').read_text())}
        self.assertEqual(states, {'opus':'complete','sol':'complete','agy':'failed'})
        retry = self.root / 'retry'
        run = self.run_cli('run', '--seat', 'agy', '--prompt', str(self.prompt), '--out', str(retry))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertFalse((retry / 'opus').exists())

    def test_timeout_preserves_failure_evidence(self):
        out = self.root / 'timeout'
        run = self.run_cli('run', '--seat', 'agy', '--timeout', '1',
                           '--prompt', str(self.prompt), '--out', str(out),
                           TEST_SLEEP_SEAT='agy')
        self.assertEqual(run.returncode, 1)
        meta = json.loads((out / 'agy/metadata.json').read_text())
        self.assertEqual(meta['exit_code'], 124)
        self.assertEqual(meta['status'], 'failed')
        self.assertIn('quota/reset diagnostic before timeout', (out / 'agy/stderr.txt').read_text())
        self.assertIn('Process group stopped', (out / 'agy/stderr.txt').read_text())

    def test_wrong_family_and_empty_results_are_rejected(self):
        with self.assertRaises(ValueError):
            panel.valid_model('sol', 'auto')
        with self.assertRaises(ValueError):
            panel.parse_response('agy', '{"is_error":true}', self.root / 'none')
        run = self.run_cli('doctor', '--seat', 'sol', '--sol-model', 'opus')
        self.assertEqual(run.returncode, 1)
        self.assertIn('family', run.stdout)

    def test_primary_model_cannot_be_masked_by_usage(self):
        raw = json.dumps({'result':'answer','model':'claude-sonnet-5',
                          'modelUsage':{'claude-opus-5':{},'claude-sonnet-5':{}}})
        _, reported, usage = panel.parse_response('opus', raw, self.root / 'none')
        self.assertEqual(reported, 'claude-sonnet-5')
        with self.assertRaises(ValueError):
            panel.verify_reported_model('opus', 'opus', reported, usage)
        with self.assertRaises(ValueError):
            panel.verify_reported_model('agy', 'gemini-4-neon-high', 'gemini-4-neon-low', [])

    def test_interrupt_stops_child_and_records_failure(self):
        for interrupt in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=interrupt):
                out = self.root / ('interrupt-' + str(interrupt))
                marker = self.root / ('started-' + str(interrupt))
                proc = subprocess.Popen([sys.executable, str(SCRIPT), 'run', '--seat', 'agy',
                                         '--prompt', str(self.prompt), '--out', str(out)],
                                        env=dict(self.env, TEST_SLEEP_SEAT='agy',
                                                 TEST_STARTED=str(marker)),
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    deadline = time.monotonic() + 5
                    while not marker.exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue(marker.exists(), 'fake model call never started')
                    proc.send_signal(interrupt)
                    stdout, stderr = proc.communicate(timeout=5)
                    self.assertEqual(proc.returncode, 1, stdout + stderr)
                    meta = json.loads((out / 'agy/metadata.json').read_text())
                    self.assertEqual(meta['status'], 'failed')
                    self.assertNotEqual(meta['exit_code'], 0)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int(marker.read_text()), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()

    def test_claude_event_array_and_malformed_output(self):
        raw = json.dumps([{'type':'system','model':'claude-opus-5-5'},
                          {'type':'result','is_error':False,'result':'useful review',
                           'modelUsage':{'claude-opus-5-5':{},'claude-haiku-5':{}}}])
        result, reported, usage = panel.parse_response('opus', raw, self.root / 'none')
        self.assertEqual(result, 'useful review')
        self.assertEqual(reported, 'claude-opus-5-5')
        panel.verify_reported_model('opus', 'opus', reported, usage)
        for malformed in ('[]', 'null', '"oops"'):
            with self.assertRaises(ValueError):
                panel.parse_response('opus', malformed, self.root / 'none')

    def test_agy_json_identity_and_result(self):
        raw = json.dumps({'response':'constructive review', 'status':'SUCCESS',
                          'model':'claude-opus-5'})
        result, reported, usage = panel.parse_response('agy', raw, self.root / 'none')
        self.assertEqual(result, 'constructive review')
        self.assertEqual(reported, 'claude-opus-5')
        self.assertEqual(usage, [])
        with self.assertRaisesRegex(ValueError, 'different model family'):
            panel.verify_reported_model('agy', 'gemini-4-neon-high', reported, usage)
        for identity in (None, 'gemini-4-neon-high'):
            envelope = {'response':'review', 'status':'SUCCESS'}
            if identity:
                envelope['model'] = identity
            _, reported, usage = panel.parse_response('agy', json.dumps(envelope), self.root / 'none')
            self.assertEqual(reported, identity)
            panel.verify_reported_model('agy', 'gemini-4-neon-high', reported, usage)

    def test_agy_incomplete_and_error_responses_are_rejected(self):
        for status in ('ERROR', 'CANCELLED', None):
            with self.subTest(status=status), self.assertRaises(ValueError):
                panel.parse_response('agy', json.dumps({'response':'partial', 'status':status}), self.root / 'none')
        for response in ('', '   ', None, []):
            with self.subTest(response=response), self.assertRaises(ValueError):
                panel.parse_response('agy', json.dumps({'response':response, 'status':'SUCCESS'}), self.root / 'none')
        with self.assertRaises(ValueError):
            panel.parse_response('agy', json.dumps({'response':'text', 'status':'SUCCESS', 'error':'failed'}), self.root / 'none')

    def test_agy_help_flags_on_stderr(self):
        required = '-p --model --output-format --dangerously-skip-permissions'
        for flag in required.split():
            with self.subTest(flag=flag), patch.object(panel, 'binary', return_value='agy'), patch.object(panel, 'execute', side_effect=[(0, '', ''), (0, '', required.replace(flag, ''))]):
                with self.assertRaisesRegex(ValueError, 'required headless/full-access flags'):
                    panel.preflight('agy', 'gemini-4-neon-high', self.root, {})
        with patch.object(panel, 'binary', return_value='agy'), patch.object(panel, 'execute', side_effect=[(0, '', ''), (0, '', required), (0, 'gemini-4-neon-high', '')]):
            panel.preflight('agy', 'gemini-4-neon-high', self.root, {})

    def test_agy_usage_diagnostics(self):
        for code in (7, 124):
            with self.subTest(code=code), patch.object(panel, 'binary', return_value='agy'), patch.object(panel, 'execute', return_value=(code, '', '\x1b[31mservice unavailable\nBearer private-token')):
                with self.assertRaisesRegex(ValueError, f'exited {code}') as caught:
                    panel.preflight('agy', 'gemini-4-neon-high', self.root, {})
                message = str(caught.exception)
                self.assertNotIn('service unavailable', message)
                self.assertIn('agy login', message)
                self.assertNotIn('private-token', message)
                self.assertNotIn('\x1b', message)
                if code == 124:
                    self.assertIn('timeout', message)

    def test_agy_requires_subscription_and_available_model(self):
        run = self.run_cli('doctor', '--seat', 'agy', TEST_API_AUTH='1')
        self.assertEqual(run.returncode, 1)
        self.assertIn('agy login', run.stdout)
        run = self.run_cli('doctor', '--seat', 'agy', '--agy-model', 'gemini-4-neon-missing')
        self.assertEqual(run.returncode, 1)
        self.assertIn('unavailable', run.stdout)
        for model in ('claude-opus-5', 'gemini-3-pro'):
            with self.assertRaises(ValueError):
                panel.valid_model('agy', model)
        run = self.run_cli('doctor', '--seat', 'grok')
        self.assertNotEqual(run.returncode, 0)

    def test_doctor_nonexistent_repo_reports_path(self):
        for seat in panel.SEATS:
            for repo in (self.root / 'nonexistent', self.prompt):
                with self.subTest(seat=seat, repo=repo):
                    run = self.run_cli('doctor', '--seat', seat, '--repo', str(repo), PATH='/nonexistent')
                    self.assertEqual(run.returncode, 1)
                    self.assertIn('repository directory does not exist or is not a directory: ' + str(repo), run.stdout)
                    self.assertNotIn('missing CLI', run.stdout)

    def test_seat_logs_preserve_stderr_without_metadata_leak(self):
        evidence = 'quota exhausted; resets tomorrow café'
        for seat in panel.SEATS:
            for case, failure in enumerate(((7, '', evidence),
                                           subprocess.TimeoutExpired('cli', 1, output='partial', stderr=evidence),
                                           subprocess.TimeoutExpired('cli', 1, output=b'partial', stderr=evidence.encode()))):
                with self.subTest(seat=seat, case=case):
                    out = self.root / f'logs-{seat}-{case}'
                    out.mkdir(mode=0o700)
                    with patch.object(panel, 'preflight', return_value=seat), patch.object(panel, 'execute', side_effect=[failure]):
                        result = panel.run_seat(seat, panel.DEFAULTS[seat], 'packet', out, 1, self.root)
                    self.assertEqual(result['status'], 'failed')
                    self.assertEqual((out / seat / 'stderr.txt').read_text(), evidence)
                    self.assertNotIn(evidence, json.dumps(result, ensure_ascii=False))
                    self.assertEqual((out / seat).stat().st_mode & 0o777, 0o700)

    def test_missing_binary_names_login_for_each_seat(self):
        for seat in panel.SEATS:
            login = panel.LOGIN_COMMANDS[seat]
            with self.subTest(seat=seat), patch.object(panel.shutil, 'which', return_value=None):
                with self.assertRaisesRegex(ValueError, login):
                    panel.binary(seat)

    def test_cancellation_prevents_later_launches(self):
        panel.STOP.set()
        try:
            with patch.object(panel.subprocess, 'Popen') as launch:
                with self.assertRaises(ValueError):
                    panel.execute(['never-launched'], self.root, self.env, 30)
                launch.assert_not_called()
        finally:
            panel.STOP.clear()

    def test_parent_credentials_are_not_modified(self):
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY':'sentinel','CLAUDE_CODE_USE_BEDROCK':'1'}):
            child = panel.child_env()
            self.assertNotIn('ANTHROPIC_API_KEY', child)
            self.assertNotIn('CLAUDE_CODE_USE_BEDROCK', child)
            self.assertEqual(os.environ['ANTHROPIC_API_KEY'], 'sentinel')


    def test_agy_preflight_stage_failures_and_exact_flags(self):
        required = '-p --model --output-format --dangerously-skip-permissions'
        for stage in range(3):
            for failure in ((7, '', 'opaque-credential'), (124, '', 'opaque-credential'),
                            subprocess.TimeoutExpired('agy', 30, stderr=b'opaque-credential')):
                values = [(0, '', ''), (0, required, ''), (0, 'gemini-4-neon-high', '')][:stage]
                values.append(failure)
                with self.subTest(stage=stage, failure=failure), patch.object(panel, "binary", return_value="agy"), patch.object(panel, "execute", side_effect=values):
                    with self.assertRaises(ValueError) as caught:
                        panel.preflight("agy", "gemini-4-neon-high", self.root, {})
                    message = str(caught.exception)
                    self.assertIn(('agy usage', 'agy --help', 'agy models')[stage], message)
                    self.assertNotIn('unavailable', message)
                    self.assertNotIn('opaque-credential', message)
        for flag in required.split():
            help_text = required.replace(flag, flag + '-interactive')
            with self.subTest(flag=flag), patch.object(panel, "binary", return_value="agy"), patch.object(panel, "execute", side_effect=[(0, "", ""), (0, help_text, "")]):
                with self.assertRaisesRegex(ValueError, 'required headless/full-access flags'):
                    panel.preflight("agy", "gemini-4-neon-high", self.root, {})


if __name__ == '__main__':
    unittest.main()
