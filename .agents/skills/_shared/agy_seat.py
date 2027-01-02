"""Shared agy seat contract and safe subscription preflight diagnostics."""
from pathlib import Path
import re
import subprocess

NEON_MODEL = r'gemini-4-neon(?:-[a-z0-9]+)*'
MODEL_IDENTITY_NOTE = 'Reported identity unavailable; requested model is not independently verified'
LOGIN_COMMANDS = {'opus': 'claude auth login', 'sol': 'codex login', 'astra': 'codex login', 'agy': 'agy login'}
AGY_EXCLUDE = {
    'AGY_ADC_AUTH', 'GOOGLE_APPLICATION_CREDENTIALS',
    'GOOGLE_GEMINI_BASE_URL', 'GOOGLE_VERTEX_BASE_URL',
}
AGY_PREFIXES = ('GEMINI_', 'GOOGLE_API_', 'GOOGLE_CLOUD_', 'GOOGLE_GENAI_')


def agy_env(env):
    return {key: value for key, value in env.items()
            if key not in AGY_EXCLUDE and not key.startswith(AGY_PREFIXES)}


def missing_cli_error(seat, binary, login_cmd):
    return f'{seat}: missing CLI ({binary}); install it and run `{login_cmd}`'


def preflight_error(seat, command, code):
    timeout = ' (timeout)' if code == 124 else ''
    return (f'{seat}: {command} preflight exited {code}{timeout}; check CLI version, '
            f'network/credential access, then run `{LOGIN_COMMANDS[seat]}` (no API keys)')


def agy_help_supported(text):
    tokens = set(re.findall(r'(?<![\w-])--?[a-z][a-z-]*(?![\w-])', text))
    return {'-p', '--model', '--output-format', '--dangerously-skip-permissions'} <= tokens


def agy_model_ids(text):
    return {line.split()[0] for line in text.splitlines() if line.strip()}


def validate_repository_directory(cwd):
    if not Path(cwd).is_dir():
        raise ValueError(f'repository directory does not exist or is not a directory: {cwd}')


def agy_preflight(execute, model, cwd, binary='agy'):
    """The callback adapts each runner's execute signature and timeout convention."""
    validate_repository_directory(cwd)
    for args in (['usage'], ['--help'], ['models']):
        command = 'agy ' + ' '.join(args)
        try:
            code, out, err = execute([binary, *args])
        except FileNotFoundError:
            raise ValueError(missing_cli_error('agy', binary, LOGIN_COMMANDS['agy'])) from None
        except subprocess.TimeoutExpired:
            raise ValueError(preflight_error('agy', command, 124)) from None
        if code:
            raise ValueError(preflight_error('agy', command, code))
        # agy's only authentication signal is the exit status of `agy usage`.
        if args == ['--help'] and not agy_help_supported(out + err):
            raise ValueError('agy: update agy CLI; required headless/full-access flags unavailable')
        if args == ['models'] and model not in agy_model_ids(out):
            raise ValueError(f'agy: requested model {model} unavailable; inspect agy models')


def agy_argv(binary, model, request_path):
    prompt = (f'Read the full request in {request_path.resolve()} and follow it exactly. '
              'Return only the requested report.')
    return [binary, '-p=' + prompt, '--model', model,
            '--dangerously-skip-permissions', '--output-format', 'json']


def parse_agy_response(data):
    if (not isinstance(data, dict) or data.get('status') != 'SUCCESS' or data.get('error')
            or not isinstance(data.get('response'), str) or not data['response'].strip()):
        raise ValueError('agy returned an error or incomplete response')
    if 'model' in data and not isinstance(data['model'], str):
        raise ValueError('agy: invalid reported model identity; required family is Gemini 4 Neon')
    return data['response'], data.get('model')


def verify_agy_model(requested, reported):
    if reported is None:
        return
    if not isinstance(reported, str) or not re.fullmatch(NEON_MODEL, reported, re.IGNORECASE):
        raise ValueError('agy: different model family or invalid identity; required family is Gemini 4 Neon')
    if reported.lower() != requested.lower():
        raise ValueError('agy: CLI reported a different model than requested')
