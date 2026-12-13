"""Child-only subscription routing and preflight diagnostics."""
import os
import re

AGY_EXCLUDE = {
    'AGY_ADC_AUTH', 'GOOGLE_APPLICATION_CREDENTIALS',
    'GOOGLE_GEMINI_BASE_URL', 'GOOGLE_VERTEX_BASE_URL',
}
AGY_PREFIXES = ('GEMINI_', 'GOOGLE_API_', 'GOOGLE_CLOUD_', 'GOOGLE_GENAI_')


def agy_env(env):
    return {key: value for key, value in env.items()
            if key not in AGY_EXCLUDE and not key.startswith(AGY_PREFIXES)}


def preflight_error(seat, code, stderr):
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', errors='replace')
    excerpt = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', stderr or '')
    for key, value in os.environ.items():
        if value and len(value) >= 4 and any(word in key.upper() for word in
                                            ('TOKEN', 'KEY', 'SECRET', 'PASSWORD', 'CREDENTIAL')):
            excerpt = excerpt.replace(value, '[redacted]')
    excerpt = re.sub(r'(?i)(bearer\s+|(?:token|key|secret|password)\s*[=:]\s*)[^\s,;]+',
                     r'\1[redacted]', excerpt)
    excerpt = ' '.join(''.join(c if c.isprintable() else ' ' for c in excerpt).split())[:240]
    timeout = ' (timeout)' if code == 124 else ''
    detail = f'; stderr: {excerpt}' if excerpt else ''
    login = '; run agy login' if seat == 'agy' else ''
    return (f'{seat}: CLI/auth preflight exited {code}{timeout}{detail}; check CLI version, '
            f'network/credential access, then local login (no API keys){login}')


def agy_help_supported(text):
    required = ('--model', '--output-format', '--dangerously-skip-permissions')
    return (all(flag in text for flag in required)
            and ('--prompt' in text or re.search(r'(?<!\S)-p(?=[\s,=]|$)', text) is not None))
