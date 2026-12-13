#!/usr/bin/env python3
"""Run independent subscription CLI seats; Python 3.10+, standard library only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '_shared'))
from repository_state import repository_root, snapshot, verify, write_json

ACTIVE = set()
ACTIVE_LOCK = threading.Lock()
STOP = threading.Event()
SEATS = ('opus', 'sol', 'agy')
DEFAULTS = {'opus': 'opus', 'sol': 'gpt-6.1-sol', 'agy': 'gemini-4-neon-high'}
# Keep the caller's environment intact. These changes apply only to child CLIs.
EXCLUDE = {
    'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL',
    'CLAUDE_CODE_OAUTH_TOKEN', 'OPENAI_API_KEY', 'OPENAI_BASE_URL',
    'CODEX_API_KEY', 'CURSOR_API_KEY', 'CURSOR_AUTH_TOKEN', 'CURSOR_API_ENDPOINT',
    'GEMINI_API_KEY', 'GEMINI_BASE_URL', 'GOOGLE_API_KEY', 'GOOGLE_API_BASE_URL',
    'GOOGLE_GENAI_USE_VERTEXAI', 'GOOGLE_APPLICATION_CREDENTIALS',
    'GOOGLE_CLOUD_PROJECT', 'GOOGLE_CLOUD_LOCATION', 'GOOGLE_CLOUD_QUOTA_PROJECT',
    'GOOGLE_GEMINI_BASE_URL', 'GOOGLE_VERTEX_BASE_URL',
    'XAI_API_KEY', 'XAI_BASE_URL', 'XAI_API_BASE_URL',
    'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT',
}
PREFIXES = ('CLAUDE_CODE_USE_', 'ANTHROPIC_CUSTOM_', 'AWS_BEARER_TOKEN_')


def child_env():
    return {k: v for k, v in os.environ.items()
            if k not in EXCLUDE and not k.startswith(PREFIXES)}


def execute(argv, cwd, env, timeout, prompt=None):
    """No shell interpolation; stop the complete process group on timeout/interruption."""
    with ACTIVE_LOCK:
        if STOP.is_set():
            raise ValueError('Run cancelled before CLI launch')
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding='utf-8', errors='replace', start_new_session=True)
        ACTIVE.add(proc)
    try:
        out, err = proc.communicate(prompt, timeout=timeout)
        return proc.returncode, out, err
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
        return 124, out, err + '\nProcess group stopped before completion.\n'
    finally:
        with ACTIVE_LOCK:
            ACTIVE.discard(proc)


def binary(seat):
    names = {'opus': ('claude',), 'sol': ('codex',),
             'agy': ('agy',)}[seat]
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    raise ValueError(f'{seat}: missing CLI ({" or ".join(names)}); install it and log in locally'
                     + (' with agy login' if seat == 'agy' else ''))


def valid_model(seat, model):
    patterns = {'opus': r'(?:opus|claude-opus-[a-z0-9.-]+)',
                'sol': r'gpt-[0-9.]+-sol',
                'agy': r'gemini-4-neon(?:-[a-z0-9]+)*'}
    if not re.fullmatch(patterns[seat], model):
        raise ValueError(f'{seat}: model must explicitly belong to the {seat} family')


def preflight(seat, model, cwd, env):
    valid_model(seat, model)
    cli = binary(seat)
    if seat == 'opus':
        argv = [cli, 'auth', 'status']
    elif seat == 'sol':
        argv = [cli, 'login', 'status']
    else:
        argv = [cli, 'usage']
    code, out, err = execute(argv, cwd, env, 30)
    if code:
        if seat == 'agy':
            raise ValueError('agy: subscription login required; run agy login')
        raise ValueError(f'{seat}: CLI/auth preflight exited {code}; check CLI version, sandbox '
                         'network/credential access, then local login (no API keys)')
    if seat == 'opus':
        data = json.loads(out)
        if not isinstance(data, dict):
            raise ValueError('Claude auth returned an unexpected JSON shape')
        okay = data.get('loggedIn') and data.get('authMethod') == 'claude.ai'
    elif seat == 'sol':
        okay = 'logged in using chatgpt' in (out + err).lower()
    else:
        okay = True  # agy usage exits zero only with subscription login.
    if not okay:
        raise ValueError(f'{seat}: subscription login not verified; sign in locally (no API key)')
    if seat != 'agy':
        help_args = [cli, 'exec', '--help'] if seat == 'sol' else [cli, '--help']
        required = (('--dangerously-bypass-approvals-and-sandbox', '--ephemeral', '--model', '--json', '--output-last-message')
                    if seat == 'sol' else
                    ('--dangerously-skip-permissions', '--print', '--model', '--effort', '--no-session-persistence', '--output-format', '--verbose'))
        code, help_text, _ = execute(help_args, cwd, env, 30)
        if code or any(flag not in help_text for flag in required):
            raise ValueError(f'{seat}: CLI lacks required headless/full-access flags; update it locally')
    if seat == 'agy':
        code, help_text, help_error = execute([cli, '--help'], cwd, env, 30)
        help_text += help_error  # agy writes its help to stderr.
        required = ('--prompt', '--model', '--output-format', '--dangerously-skip-permissions')
        if code or any(flag not in help_text for flag in required):
            raise ValueError('agy: update agy CLI; required headless/full-access flags unavailable')
        code, models, _ = execute([cli, 'models'], cwd, env, 30)
        ids = {line.split()[0] for line in models.splitlines() if line.strip()}
        if code or model not in ids:
            raise ValueError(f'agy: requested model {model} unavailable; inspect agy models')
    return cli


def command(seat, cli, model, response, prompt):
    if seat == 'opus':
        return [cli, '--dangerously-skip-permissions', '--print', '--model', model, '--effort', 'high',
                '--no-session-persistence', '--verbose', '--output-format', 'json'], prompt
    if seat == 'sol':
        return [cli, 'exec', '--dangerously-bypass-approvals-and-sandbox', '--ephemeral',
                '-c', 'forced_login_method="chatgpt"',
                '--model', model, '-c', 'model_reasoning_effort="high"', '--json',
                '--output-last-message', str(response), '-'], prompt
    packet = response.parent / 'request.txt'
    packet.write_text(prompt, encoding='utf-8')
    instruction = f"Read the full request in {packet.resolve()} and follow it exactly. Return only the requested report."
    return [cli, '-p=' + instruction, '--model', model,
            '--dangerously-skip-permissions', '--output-format', 'json'], None


def parse_response(seat, raw, response):
    if seat == 'sol':
        events = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if any(e.get('type') in ('error', 'turn.failed') for e in events):
            raise ValueError('CLI reported a failed turn; inspect stdout.jsonl')
        return response.read_text() if response.exists() else '', None, []
    data = json.loads(raw)
    if seat == 'agy':
        if (not isinstance(data, dict) or data.get('status') != 'SUCCESS' or data.get('error')
                or not isinstance(data.get('response'), str) or not data['response'].strip()):
            raise ValueError('agy returned an error or incomplete response; inspect stdout.jsonl')
        return data['response'], None, []
    primary = None
    # Claude can emit an event array even with --output-format json. Select the
    # terminal result, and obtain identity from its system/init event if present.
    if isinstance(data, list):
        events = [event for event in data if isinstance(event, dict)]
        results = [event for event in events if event.get('type') == 'result']
        if not results:
            raise ValueError('CLI JSON array contains no terminal result')
        primary = next((event.get('model') for event in events
                        if event.get('type') == 'system' and event.get('model')), None)
        data = results[-1]
    if not isinstance(data, dict):
        raise ValueError('CLI returned an unexpected JSON shape')
    if data.get('is_error') or data.get('error'):
        raise ValueError('CLI reported an error result; inspect stdout.jsonl')
    primary = data.get('model') or primary
    if primary is not None and not isinstance(primary, str):
        raise ValueError('CLI returned an invalid primary model identity')
    usage = list(data.get('modelUsage', {})) if seat == 'opus' else []
    # Usage can include helper models; never overwrite an explicit primary identity.
    reported = primary or (usage[0] if len(usage) == 1 else None)
    return data.get('result', ''), reported, usage


def verify_reported_model(seat, requested, reported, usage):
    patterns = {'opus': r'^(?:claude-)?opus(?:$|[-.])',
                'sol': r'^gpt-[0-9.]+-sol(?:$|[-.])',
                'agy': r'^gemini-4-neon(?:$|-)'}
    normalized = reported.lower() if reported else None
    if normalized and not re.search(patterns[seat], normalized):
        raise ValueError(f'CLI reported a different model family: {reported}')
    if not reported and usage:
        raise ValueError('Mixed usage models without primary identity; model selection is unverified')
    if normalized and requested != 'opus' and normalized != requested:
        # A pinned identifier must agree when the CLI supplies one. Unknown identity
        # stays explicit in metadata rather than inferred from generated prose.
        raise ValueError(f'CLI reported {reported}, requested {requested}')


def run_seat(seat, model, prompt, output, timeout, repo):
    target = output / seat
    target.mkdir(mode=0o700)
    started = time.monotonic()
    meta = {'seat': seat, 'requested_model': model, 'status': 'failed',
            'started_at': datetime.now(timezone.utc).isoformat(),
            'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
            'reported_model': None, 'repository': str(repo)}
    if seat == 'agy':
        meta['model_identity_note'] = 'Reported identity unavailable; requested model is not independently verified'
    try:
        env = child_env()
        cli = preflight(seat, model, repo, env)
        response = target / 'answer.md'
        argv, stdin = command(seat, cli, model, response, prompt)
        # The raw prompt is saved once at the run root, not duplicated in metadata.
        meta['command'] = argv
        code, out, err = execute(argv, repo, env, timeout, stdin)
        meta['exit_code'] = code
        (target / 'stdout.jsonl').write_text(out)
        (target / 'stderr.txt').write_text(err)
        if code:
            raise ValueError(f'CLI exited {code}; inspect per-seat logs')
        result, reported, usage = parse_response(seat, out, response)
        meta.update(reported_model=reported, usage_models=usage)
        if not isinstance(result, str) or not result.strip():
            raise ValueError('CLI returned no usable final text')
        verify_reported_model(seat, model, reported, usage)
        (target / 'response.md').write_text(result.rstrip() + '\n')
        meta.update(status='complete', reported_model=reported)
    except Exception as exc:
        meta['error'] = str(exc)
    meta['duration_seconds'] = round(time.monotonic() - started, 2)
    (target / 'metadata.json').write_text(json.dumps(meta, indent=2) + '\n')
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('doctor', 'run'))
    parser.add_argument('--seat', choices=(*SEATS, 'all'), default='all')
    parser.add_argument('--prompt', type=Path, help='UTF-8 packet, at most 96 KiB')
    parser.add_argument('--out', type=Path, help='new directory; existing paths are never reused')
    parser.add_argument('--repo', type=Path, default=Path.cwd(), help='target Git checkout (default cwd)')
    parser.add_argument('--timeout', type=int, default=600, help='per-seat seconds (default 600)')
    for seat in SEATS:
        parser.add_argument(f'--{seat}-model', default=DEFAULTS[seat])
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    seats = SEATS if args.seat == 'all' else (args.seat,)
    models = {seat: getattr(args, f'{seat}_model') for seat in seats}
    os.umask(0o077)
    if args.action == 'doctor':
        okay = True
        for seat in seats:
            try:
                cli = preflight(seat, models[seat], args.repo, child_env())
                print(json.dumps({'seat': seat, 'status': 'ready', 'cli': cli,
                                  'requested_model': models[seat]}))
            except Exception as exc:
                okay = False
                print(json.dumps({'seat': seat, 'status': 'blocked', 'error': str(exc)}))
        return 0 if okay else 1
    if not args.prompt or not args.out:
        parser.error('run requires --prompt and --out')
    repo = repository_root(args.repo)
    raw = args.prompt.read_bytes()
    prompt = raw.decode('utf-8')
    if not prompt.strip() or len(raw) > 96 * 1024:
        parser.error('prompt must be nonempty and at most 96 KiB; keep the shared brief focused')
    # Exclusive directory creation prevents concurrent runs overwriting one another.
    output = args.out.resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    (output / 'prompt.md').write_bytes(raw)
    before = snapshot(repo, [output])
    write_json(output / 'repository-before.json', before)
    def interrupted(signum, frame):
        STOP.set()
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        with ACTIVE_LOCK:
            for proc in ACTIVE:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    with ThreadPoolExecutor(max_workers=len(seats)) as pool:
        futures = [pool.submit(run_seat, s, models[s], prompt, output, args.timeout, repo) for s in seats]
        results = [f.result() for f in futures]
    verification = verify(before, output / 'repository-verification.json')
    for result in results:
        result['repository_unchanged'] = verification['unchanged']
        if not verification['unchanged']:
            result.update(status='failed', error='Repository changed or verification failed; inspect repository-verification.json')
        write_json(output / result['seat'] / 'metadata.json', result)
        print(json.dumps({'seat': result['seat'], 'status': result['status'],
                          'repository_unchanged': result['repository_unchanged'],
                          'path': str(output / result['seat']), 'error': result.get('error')}), flush=True)
    (output / 'manifest.json').write_text(json.dumps(results, indent=2) + '\n')
    return 0 if not STOP.is_set() and all(r['status'] == 'complete' for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
