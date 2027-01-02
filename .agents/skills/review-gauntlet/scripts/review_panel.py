#!/usr/bin/env python3
"""Subscription-only CLI planning and independent packet review. Python 3.10+."""

import sys
sys.dont_write_bytecode = True

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '_shared'))
from agy_seat import (agy_env, agy_preflight, agy_argv, parse_agy_response,
                      verify_agy_model, NEON_MODEL, MODEL_IDENTITY_NOTE,
                      LOGIN_COMMANDS, missing_cli_error, preflight_error, validate_repository_directory)
from repository_state import repository_root, snapshot, verify, write_json


SEATS = ("opus", "sol", "agy")
SOLO_TIERS = ("docs-only", "small-low-risk")
DOUBLE_TIERS = ("large", "risky")
DEFAULT_MODELS = {"astra": "gpt-6.3-astra", "opus": "opus", "sol": "gpt-6.2-sol", "agy": "gemini-4-neon-high"}
CHILDREN = set()
CHILD_LOCK = threading.RLock()
CANCELLED = threading.Event()
PLAN_CONTRACT = """You are the Opus review planner. Select a tier for this PR.
docs-only or small-low-risk: one combined review by astra for a Claude implementer,
opus for Astra or Sol. For unknown or unmapped implementers or extra seats,
return tier medium or higher. Use the highest applicable risk even for short
diffs: localized risk is small-but-risky, broad or high-impact risk is risky.
small-but-risky or medium: one combined review by opus, sol, agy.
large or risky: correctness then maintainability, both by opus, sol, agy.
Honor any supplied minimum tier. Never substitute astra for sol.
Retries and native-subagent replacements occupy existing seats, not extra seats.
Review units reuse the panel; do not recommend auxiliary reviewers beyond it. Select
the tier based on behavioral risk, boundaries, tests, and
scope, not line count alone. A planning call does not count as a review.
Consider packet size and observed CLI latency; recommend bounded coherent
review units in your rationale when useful. All selected seats must review
the same packet for each unit, with all paths and cross-unit interactions covered.
Return ONLY JSON with keys tier (exact name above), correctness (seat array
for first or combined pass), maintainability (seat array, empty for one pass),
rationale (nonempty string explaining risk and seats),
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


def check_auth(seat, repo, model):
    commands = {"opus": ["claude", "auth", "status"],
                "sol": ["codex", "login", "status"],
                "astra": ["codex", "login", "status"]}
    if seat == "agy":
        agy_preflight(lambda argv: execute(argv, repo, 30, seat=seat), model, repo)
        return {"seat": seat, "auth": "subscription", "status": "ready"}
    validate_repository_directory(repo)
    try:
        code, stdout, stderr = execute(commands[seat], repo, 30, seat=seat)
    except FileNotFoundError:
        raise ValueError(missing_cli_error(seat, commands[seat][0], LOGIN_COMMANDS[seat])) from None
    except subprocess.TimeoutExpired:
        raise ValueError(preflight_error(seat, " ".join(commands[seat]), 124)) from None
    if code:
        raise ValueError(preflight_error(seat, " ".join(commands[seat]), code))
    result = stdout + stderr
    if seat == "opus":
        auth = json.loads(stdout)
        if not isinstance(auth, dict):
            raise ValueError("opus: invalid authentication response")
        ok = auth.get("loggedIn") is True and auth.get("authMethod") == "claude.ai"
    elif seat in ("sol", "astra"):
        ok = "logged in using chatgpt" in result.lower()
    if not ok:
        raise ValueError(f"{seat}: subscription login required; run `{LOGIN_COMMANDS[seat]}`")
    return {"seat": seat, "auth": "subscription", "status": "ready"}


def validate_model(seat, model):
    patterns = {"opus": r"(?:opus|claude-opus-[a-z0-9.-]+)",
                "sol": r"gpt-[0-9.]+-sol(?:-[a-z0-9-]+)?",
                "astra": r"gpt-[0-9.]+-astra(?:-[a-z0-9-]+)?",
                "agy": NEON_MODEL}
    if not re.fullmatch(patterns[seat], model):
        raise ValueError(f"{seat}: {model!r} is not an explicit model of the required family")


def command_for(seat, model, work):
    if seat == "opus":
        return ["claude", "--dangerously-skip-permissions", "-p", "--model", model, "--output-format", "json",
                "--no-session-persistence"]
    if seat in ("sol", "astra"):
        return ["codex", "exec", "--dangerously-bypass-approvals-and-sandbox",
                "--model", model, "--ephemeral", "-c", 'forced_login_method="chatgpt"',
                "-c", 'model_reasoning_effort="high"',
                "--output-last-message", str(work / "answer.txt"), "-"]
    return agy_argv("agy", model, work / "request.txt")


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
        tier = report.get("tier")
        first = report.get("correctness")
        second = report.get("maintainability")
        if tier in SOLO_TIERS:
            if first not in (["opus"], ["astra"]):
                raise ValueError("invalid solo reviewer")
        elif tier in ("small-but-risky", "medium", *DOUBLE_TIERS):
            if not isinstance(first, list) or sorted(first, key=str) != sorted(SEATS):
                raise ValueError("invalid first panel")
        else:
            raise ValueError("invalid review tier")
        expected = SEATS if tier in DOUBLE_TIERS else ()
        if not isinstance(second, list) or sorted(second, key=str) != sorted(expected):
            raise ValueError("invalid maintainability panel")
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
    work.mkdir(mode=0o700)
    (work / "request.txt").write_text(request, encoding="utf-8")
    result = {"seat": seat, "requested_model": model, "status": "failed"}
    if seat == "agy":
        result["reported_model"] = None
        result["model_identity_note"] = MODEL_IDENTITY_NOTE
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
        if seat in ("sol", "astra"):
            answer = (work / "answer.txt").read_text(encoding="utf-8")
        else:
            envelope = json.loads(stdout)
            if seat == "agy":
                answer, reported = parse_agy_response(envelope)
                verify_agy_model(model, reported)
                result["reported_model"] = reported
                if reported is not None:
                    result.pop("model_identity_note", None)
            else:
                if not isinstance(envelope, dict):
                    raise ValueError("CLI envelope must be an object")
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
            for name, captured in (("stdout.txt", error.stdout), ("stderr.txt", error.stderr)):
                if isinstance(captured, bytes):
                    captured = captured.decode("utf-8", errors="replace")
                (work / name).write_text(captured or "", encoding="utf-8")
    return result


def parse_seats(value):
    seats = value.split(",")
    if seats == ["astra"]:
        return seats
    if not seats or any(s not in SEATS for s in seats) or len(set(seats)) != len(seats):
        raise argparse.ArgumentTypeError("use astra alone or distinct seats from opus,sol,agy")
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
