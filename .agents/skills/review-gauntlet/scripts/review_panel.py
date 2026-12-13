#!/usr/bin/env python3
"""Subscription-only CLI planning and independent packet review. Python 3.10+."""

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '_shared'))
from subscription_routing import agy_env, agy_help_supported, preflight_error
from repository_state import repository_root, snapshot, verify, write_json


SEATS = ("opus", "sol", "agy")
DEFAULT_MODELS = {"opus": "opus", "sol": "gpt-6.2-sol", "agy": "gemini-4-neon-high"}
CHILDREN = set()
CHILD_LOCK = threading.RLock()
CANCELLED = threading.Event()
PLAN_CONTRACT = """You are the Opus review planner. Size two review passes for
the supplied branch: correctness and maintainability. Choose 1-3 distinct seats
per pass from opus, sol, agy. Each seat uses its own subscription CLI.
Three reviewers per pass is a hard cap during escalation too.
Retries and native-subagent replacements occupy existing seats, not extra seats.
Review units reuse the panel; do not recommend auxiliary reviewers beyond it. Select
the smallest adequate panel based on behavioral risk, boundaries, tests, and
scope, not line count alone. One is valid for small mechanical work, two for
cross-boundary behavior, three for high-risk or poorly tested work. Honor the
user's explicit model requirements. A planning call does not count as a review.
Consider packet size and observed CLI latency; recommend bounded coherent
review units in your rationale when useful. All selected seats must review
the same packet for each unit, with all paths and cross-unit interactions covered.
Return ONLY JSON with keys correctness (array of seat names), maintainability
(array of seat names), rationale (nonempty string explaining both choices),
escalation_triggers (array of concrete strings), and request_id (the exact
REQUEST_ID supplied at the start of this request). Do not review or fix the code.
Use the real checkout and any tools or probes needed to ground your decision.
Return a plan without implementing fixes or changing repository files. Do not
read other seats' reports or recursively run this panel. If context is
insufficient after investigation, choose conservatively and explain it.
"""


def subscription_env(seat=None):
    env = os.environ.copy()
    # Preserve HOME/CODEX_HOME and login stores. Remove only child overrides.
    for key in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
        "ANTHROPIC_CUSTOM_HEADERS", "CLAUDE_CODE_USE_BEDROCK",
        "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDECODE",
        "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY", "CODEX_THREAD_ID",
        "CURSOR_API_KEY", "CURSOR_AUTH_TOKEN", "CURSOR_API_ENDPOINT",
        *(('GR' + 'OK') + suffix for suffix in ('_API_KEY', '_AUTH_TOKEN', '_API_ENDPOINT', '_BASE_URL')),
        "XAI_API_KEY", "XAI_BASE_URL", "XAI_API_BASE_URL",
    ):
        env.pop(key, None)
    return agy_env(env) if seat == "agy" else env


def kill_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def cancel_children(signum, frame):
    CANCELLED.set()
    with CHILD_LOCK:
        for pid in tuple(CHILDREN):
            kill_group(pid)


def execute(command, cwd, timeout, stdin=None, seat=None):
    """Kill descendants too: a timed-out CLI must not keep spending tokens."""
    with CHILD_LOCK:
        if CANCELLED.is_set():
            raise InterruptedError("runner cancelled")
        proc = subprocess.Popen(command, cwd=cwd, env=subscription_env(seat), text=True, encoding="utf-8",
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
        CHILDREN.add(proc.pid)
    try:
        stdout, stderr = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        kill_group(proc.pid)
        try:
            error.stdout, error.stderr = proc.communicate(timeout=2)
        except subprocess.TimeoutExpired as drain:
            def text(value):
                return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
            error.stdout, error.stderr = text(drain.stdout), text(drain.stderr)
            proc.stdout.close()
            proc.stderr.close()
            proc.wait(timeout=2)
        raise
    except BaseException:
        kill_group(proc.pid)
        proc.wait(timeout=2)
        raise
    finally:
        with CHILD_LOCK:
            CHILDREN.discard(proc.pid)
    return proc.returncode, stdout, stderr


def check_auth(seat, repo, model=None):
    commands = {"opus": ["claude", "auth", "status"],
                "sol": ["codex", "login", "status"],
                "agy": ["agy", "usage"]}
    login = {"opus": "claude auth login", "sol": "codex login",
             "agy": "agy login"}
    if not Path(repo).is_dir():
        raise ValueError(f"repository directory does not exist or is not a directory: {repo}")
    try:
        code, stdout, stderr = execute(commands[seat], repo, 30, seat=seat)
    except FileNotFoundError:
        raise ValueError(f"{seat}: missing CLI; run `{login[seat]}` after installing it") from None
    except subprocess.TimeoutExpired as error:
        raise ValueError(preflight_error(seat, 124, error.stderr)) from None
    if code:
        raise ValueError(preflight_error(seat, code, stderr))
    result = stdout + stderr
    if seat == "opus":
        auth = json.loads(stdout)
        if not isinstance(auth, dict):
            raise ValueError("opus: invalid authentication response")
        ok = auth.get("loggedIn") is True and auth.get("authMethod") == "claude.ai"
    elif seat == "sol":
        ok = "logged in using chatgpt" in result.lower()
    else:
        ok = code == 0
    if code or not ok:
        raise ValueError(f"{seat}: subscription login required; run `{login[seat]}`")
    if seat == "agy":
        code, help_out, help_err = execute(["agy", "--help"], repo, 30, seat=seat)
        if code or not agy_help_supported(help_out + help_err):
            raise ValueError("agy: update agy CLI; required headless/full-access flags unavailable")
        code, models, _ = execute(["agy", "models"], repo, 30, seat=seat)
        available = {line.split()[0] for line in models.splitlines() if line.strip()}
        if code or model not in available:
            raise ValueError(f"agy: requested model {model} unavailable; inspect agy models")
    return {"seat": seat, "auth": "subscription", "status": "ready"}


def validate_model(seat, model):
    patterns = {"opus": r"(?:opus|claude-opus-[a-z0-9.-]+)",
                "sol": r"gpt-[0-9.]+-sol(?:-[a-z0-9-]+)?",
                "agy": r"gemini-4-neon(?:-[a-z0-9]+)*"}
    if not re.fullmatch(patterns[seat], model):
        raise ValueError(f"{seat}: {model!r} is not an explicit model of the required family")


def command_for(seat, model, work):
    if seat == "opus":
        return ["claude", "--dangerously-skip-permissions", "-p", "--model", model, "--output-format", "json",
                "--no-session-persistence"]
    if seat == "sol":
        return ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox",
                "--model", model, "--ephemeral", "-c", 'forced_login_method="chatgpt"',
                "-c", 'model_reasoning_effort="high"',
                "--output-last-message", str(work / "answer.txt"), "-"]
    prompt = f"Read the full request in {(work / 'request.txt').resolve()} and follow it exactly. Return only the requested report."
    return ["agy", "-p=" + prompt, "--model", model,
            "--dangerously-skip-permissions", "--output-format", "json"]


def decode_json(text):
    if not isinstance(text, str):
        raise ValueError("CLI result must be a string")
    text = text.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # A model may prepend commentary to its final answer.
        # Accept only a complete JSON object at the end, never a mid-text snippet.
        decoder = json.JSONDecoder()
        for match in re.finditer(r"\{", text):
            try:
                value, end = decoder.raw_decode(text, match.start())
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict) and not text[end:].strip():
                return value
        raise ValueError("no terminal JSON object in CLI result") from None


def validate_report(report, kind):
    if not isinstance(report, dict):
        raise ValueError("response must be a JSON object")
    if kind == "plan":
        for phase in ("correctness", "maintainability"):
            seats = report.get(phase)
            if (not isinstance(seats, list) or not 1 <= len(seats) <= 3
                    or any(s not in SEATS for s in seats) or len(set(seats)) != len(seats)):
                raise ValueError(f"invalid {phase} panel")
        if not isinstance(report.get("rationale"), str) or not report["rationale"].strip():
            raise ValueError("planner omitted rationale")
        strings = report.get("escalation_triggers")
    else:
        if not isinstance(report.get("findings"), list):
            raise ValueError("missing findings array")
        for finding in report["findings"]:
            if not isinstance(finding, dict) or finding.get("severity") not in (
                    "critical", "important", "minor"):
                raise ValueError("invalid finding severity")
            if finding.get("line") is not None and (
                    type(finding["line"]) is not int or finding["line"] < 1):
                raise ValueError("invalid finding line")
            for key in ("path", "problem", "evidence", "proposed_check", "remedy"):
                if not isinstance(finding.get(key), str) or not finding[key].strip():
                    raise ValueError(f"finding omitted {key}")
        strings = report.get("coverage_gaps")
    if not isinstance(strings, list) or any(not isinstance(s, str) or not s.strip() for s in strings):
        raise ValueError("missing or invalid gaps/triggers array")


def review(seat, model, request, out, timeout, kind, request_id, repo):
    work = out / seat
    work.mkdir()
    (work / "request.txt").write_text(request, encoding="utf-8")
    result = {"seat": seat, "requested_model": model, "status": "failed"}
    if seat == "agy":
        result["reported_model"] = None
        result["model_identity_note"] = "Reported identity unavailable; requested model is not independently verified"
    try:
        result.update(check_auth(seat, repo, model))
        result["status"] = "failed"
        command = command_for(seat, model, work)
        result["command"] = command
        code, stdout, stderr = execute(command, repo, timeout,
                                       request if seat != "agy" else None, seat=seat)
        (work / "stdout.txt").write_text(stdout, encoding="utf-8")
        (work / "stderr.txt").write_text(stderr, encoding="utf-8")
        result["exit_code"] = code
        if code:
            raise ValueError(f"CLI exited {code}; inspect raw output")
        if seat == "sol":
            answer = (work / "answer.txt").read_text(encoding="utf-8")
        else:
            envelope = json.loads(stdout)
            if not isinstance(envelope, dict):
                raise ValueError("CLI envelope must be an object")
            if seat == "agy":
                if (envelope.get("status") != "SUCCESS" or envelope.get("error")
                        or not isinstance(envelope.get("response"), str) or not envelope["response"].strip()):
                    raise ValueError("agy returned an error or incomplete response")
                answer = envelope["response"]
                reported = envelope.get("model")
                if isinstance(reported, str):
                    result["reported_model"] = reported
                    result.pop("model_identity_note", None)
                    validate_model("agy", reported)
                    if reported != model:
                        raise ValueError(f"agy: CLI reported {reported}, requested {model}")
            else:
                if envelope.get("is_error") or envelope.get("type") != "result":
                    raise ValueError("CLI returned an error or non-result envelope")
                answer = envelope["result"]
            result["returned_model_metadata"] = (result.get("reported_model") if seat == "agy" else
                                                 envelope.get("modelUsage", envelope.get("model")))
        report = decode_json(answer)
        validate_report(report, kind)
        if report.get("request_id") != request_id:
            raise ValueError("response did not echo the packet request_id")
        (work / "review.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        result["has_coverage_gaps"] = kind != "plan" and bool(report["coverage_gaps"])
        result["status"] = "complete"
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        result["error"] = str(error)
        if isinstance(error, subprocess.TimeoutExpired):
            (work / "stdout.txt").write_text(error.stdout or "", encoding="utf-8")
            (work / "stderr.txt").write_text(error.stderr or "", encoding="utf-8")
    return result


def parse_seats(value):
    seats = value.split(",")
    if not seats or any(s not in SEATS for s in seats) or len(set(seats)) != len(seats):
        raise argparse.ArgumentTypeError("use distinct seats from opus,sol,agy")
    return seats


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("doctor", "plan", "run"))
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="target Git checkout (default cwd)")
    parser.add_argument("--seats", type=parse_seats, default=list(SEATS))
    parser.add_argument("--timeout", type=int, default=600)
    for seat, model in DEFAULT_MODELS.items():
        parser.add_argument(f"--{seat}-model", default=model)
    args = parser.parse_args(argv)
    seats = ["opus"] if args.action == "plan" else args.seats
    if args.timeout < 1:
        parser.error("timeout must be positive")
    try:
        for seat in seats:
            validate_model(seat, getattr(args, f"{seat}_model"))
        if args.action == "doctor":
            results = []
            for seat in seats:
                try:
                    results.append(check_auth(seat, args.repo, getattr(args, f"{seat}_model")))
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    results.append({"seat": seat, "status": "failed", "error": str(error)})
            complete = all(r["status"] == "ready" for r in results)
            print(json.dumps({"complete": complete, "seats": results}, indent=2))
            return 0 if complete else 1
        if not args.packet or not args.out:
            parser.error("plan/run require --packet and a new --out directory")
        repo = repository_root(args.repo)
        packet = args.packet.read_text(encoding="utf-8")
        if not packet.strip():
            raise ValueError("packet is empty")
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=False)
        os.chmod(out, 0o700)
        (out / "packet.md").write_text(packet, encoding="utf-8")
        before = snapshot(repo, [out])
        write_json(out / "repository-before.json", before)
        kind = args.action
        contract = PLAN_CONTRACT if kind == "plan" else (
            Path(__file__).resolve().parent.parent / "references/review-contract.md").read_text(encoding="utf-8")
        request_id = hashlib.sha256(packet.encode("utf-8")).hexdigest()
        request = "REQUEST_ID: " + request_id + "\n" + contract + "\n\n<packet>\n" + packet + "\n</packet>\n"
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(seats)) as pool:
            futures = [pool.submit(review, seat, getattr(args, f"{seat}_model"),
                                   request, out, args.timeout, kind, request_id, repo) for seat in seats]
            results = [future.result() for future in futures]
        verification = verify(before, out / "repository-verification.json")
        manifest = {"action": kind, "packet_sha256": request_id,
                    "repository": str(repo), "repository_unchanged": verification["unchanged"],
                    "selected_seats": seats,
                    "complete": verification["unchanged"] and not CANCELLED.is_set() and all(r["status"] == "complete" for r in results),
                    "cancelled": CANCELLED.is_set(),
                    "seats": results}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, indent=2))
        return 0 if manifest["complete"] else 1
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    signal.signal(signal.SIGINT, cancel_children)
    signal.signal(signal.SIGTERM, cancel_children)
    sys.exit(main())
