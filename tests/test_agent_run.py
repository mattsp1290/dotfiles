#!/usr/bin/env python3
"""Tests for scripts/agent-run. No real model is ever called: claude, codex, agy and tmux are stubs."""
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agent-run"
ROUTING = ROOT / "config" / "spark-agents" / "routing.toml"
FAR = "2099-01-01T00:00:00Z"

sys.dont_write_bytecode = True  # do not leave scripts/__pycache__ in the checkout
loader = importlib.machinery.SourceFileLoader("agent_run", str(SCRIPT))
spec = importlib.util.spec_from_loader("agent_run", loader)
ar = importlib.util.module_from_spec(spec)
sys.modules["agent_run"] = ar
loader.exec_module(ar)

STUB = """#!/bin/sh
name=$(basename "$0")
mkdir -p "$STUB_DIR/calls"
if [ "$name" = agy ] && [ "$1" = usage ]; then cat "$STUB_DIR/agy-usage.txt" 2>/dev/null; exit 0; fi
f="$STUB_DIR/calls/$(date +%s%N)-$name-$$"
{
  echo "ARGV: $*"
  echo "CWD: $PWD"
  for v in AGENT_RUN AGENT_RUN_ID AGENT_RUN_EXPECTED_SECONDS AGENT_RUN_CLI AGENT_BOT DD_INSTRUMENT_SERVICE_WITH_APM CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY OPENAI_API_KEY CLAUDECODE ANTHROPIC_BASE_URL OPENAI_BASE_URL; do
    val=$(printenv $v || echo "<unset>")
    echo "$v=$val"
  done
  echo "PATH0=$(echo "$PATH" | cut -d: -f1)"
  echo "PID=$$"
} > "$f"
if [ ! -t 0 ]; then cat > "$f.stdin" 2>/dev/null; fi
mode=ok
[ -f "$STUB_DIR/mode.$name" ] && mode=$(cat "$STUB_DIR/mode.$name")
case "$mode" in
  ok) echo "stub $name ok"; exit 0 ;;
  limit) cat "$STUB_DIR/limit.$name" >&2; exit 1 ;;
  error) echo "boom" >&2; exit 3 ;;
  noise) echo "FAILED test_retry: got 429 rate limit exceeded from local fixture"; exit 3 ;;
  kill) kill -9 $$ ;;
  stream) echo '{"type":"system","subtype":"init"}'; echo '{"type":"result","subtype":"success","is_error":false,"result":"final answer"}'; exit 0 ;;
  stall) echo "started"; sleep 60 ;;
  slow) sleep 2; echo done; exit 0 ;;
  exit2) echo "bad flag" >&2; exit 2 ;;
  longlimit) cat "$STUB_DIR/limit.$name" >&2; yes xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx | head -c 30000 >&2; exit 1 ;;
  hang) while :; do echo tick; sleep 0.2; done ;;
esac
"""

TMUX_STUB = """#!/bin/sh
echo "$@" >> "$STUB_DIR/tmux.calls"
exit 0
"""


class Sandbox:
    def __init__(self, test):
        self.addCleanup = test.addCleanup
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="agent-run-test-"))
        test.addCleanup(shutil.rmtree, self.dir, True)
        self.home = self.dir / "home"
        self.state = self.dir / "state"
        self.bin = self.dir / "bin"
        self.stub = self.dir / "stub"
        self.repo = self.dir / "repo"
        for d in (self.home, self.bin, self.stub, self.repo):
            d.mkdir()
        for name in ("claude", "codex", "agy"):
            self.install_stub(name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "tracked.txt").write_text("v0\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "tracked.txt"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-q", "-m", "init"], check=True)
        self.prompt = self.dir / "prompt.md"
        self.prompt.write_text("do the thing\n")
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.home), "TZ": "UTC",
            "AGENT_RUN_STATE_DIR": str(self.state), "AGENT_RUN_POLL_SECONDS": "0.2",
            "AGENT_RUN_GIT_POLL_SECONDS": "1", "STUB_DIR": str(self.stub), "AGENT_BOT": "testbot",
        }

    def install_stub(self, name, body=STUB):
        p = self.bin / name
        p.write_text(body)
        p.chmod(0o755)

    def mode(self, name, mode, limit_text=None):
        (self.stub / f"mode.{name}").write_text(mode)
        if limit_text:
            (self.stub / f"limit.{name}").write_text(limit_text)

    def command(self, task, extra, out=None, repo=None):
        cmd = [sys.executable, str(SCRIPT), task, "--repo", str(repo or self.repo), "--prompt-file", str(self.prompt)]
        if out:
            cmd += ["--out", str(out)]
        return cmd + list(extra)

    def run(self, task, *extra, env=None, timeout=60, out=None, repo=None):
        e = dict(self.env)
        e.update(env or {})
        return subprocess.run(self.command(task, extra, out, repo), env=e, capture_output=True, text=True, timeout=timeout)

    def popen(self, task, *extra, env=None, out=None):
        e = dict(self.env)
        e.update(env or {})
        err = open(self.dir / "popen.err", "ab")
        proc = subprocess.Popen(self.command(task, extra, out), env=e, stdout=subprocess.DEVNULL, stderr=err)

        def cleanup():
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            err.close()
        self.addCleanup(cleanup)
        return proc

    def stub_script(self, name, body):
        self.install_stub(name, "#!/bin/sh\ncat > /dev/null\n" + body)

    def wait_for(self, predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return True
            time.sleep(0.1)
        return False

    def override(self, text):
        (self.repo / ".agents").mkdir(exist_ok=True)
        (self.repo / ".agents" / "routing.toml").write_text(text)

    def calls(self, name=None):
        out = []
        for f in sorted((self.stub / "calls").glob("*")) if (self.stub / "calls").exists() else []:
            if f.suffix == ".stdin":
                continue
            if name and f"-{name}-" not in f.name:
                continue
            rec = dict(line.split("=", 1) if "=" in line and not line.startswith("ARGV") else line.split(": ", 1)
                       for line in f.read_text().splitlines() if line)
            rec["cli"] = f.name.split("-")[1]
            rec["file"] = f
            out.append(rec)
        return out

    def jsonl(self, name):
        p = self.state / name
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def single_run_dir(self):
        dirs = [d for d in (self.state / "runs").iterdir() if d.is_dir()]
        assert len(dirs) == 1, dirs
        return dirs[0]


def plan(box, task, *extra):
    res = box.run(task, "--dry-run", *extra)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


class RoutingFile(unittest.TestCase):
    def test_shipped_routing_obeys_the_hard_rules(self):
        cfg = ar.load_toml(ROUTING)
        ar.validate_config(cfg)
        text = json.dumps(cfg).lower()
        self.assertNotIn("grok", text)
        self.assertNotIn("opencode", text)
        families = {a: (v["cli"], v["model"]) for a, v in cfg["alias"].items()}
        self.assertEqual(families["fable"], ("claude", "claude-fable-5-2"))
        self.assertEqual(families["opus"][0], "claude")
        self.assertEqual(families["sonnet"][0], "claude")
        self.assertEqual(families["sol"], ("codex", "gpt-6.2-sol"))
        self.assertEqual(families["astra"], ("codex", "gpt-6.2-astra"))
        self.assertEqual(families["neon"], ("agy", "gemini-4-neon-high"))
        self.assertEqual(set(cfg["task"]), {"research", "cross-review", "design", "implement", "fix",
                                            "review", "test-gen", "bulk-audit", "write"})
        for task in ("implement", "fix"):
            self.assertEqual(cfg["task"][task]["rotate"], ["sol", "neon"])
        self.assertEqual(cfg["task"]["review"]["seats"], {"opus": "opus", "sol": "sol", "agy": "neon"})
        self.assertFalse(cfg["task"]["review"].get("failover", False))

    def test_model_through_the_wrong_cli_is_rejected(self):
        base = ar.load_toml(ROUTING)
        for alias, cli, model in (("x", "grok", "grok-4.7"), ("x", "opencode", "gpt-6.2-sol"),
                                  ("x", "codex", "claude-fable-5-2"), ("x", "agy", "claude-opus-5-5-high"),
                                  ("x", "claude", "gpt-6.2-sol"), ("x", "claude", "gemini-4-neon-high"),
                                  ("x", "agy", "gpt-6.2-astra")):
            cfg = ar.merge_config(base, {"alias": {alias: {"cli": cli, "model": model}}})
            with self.assertRaises(ar.ConfigError, msg=f"{cli} {model}"):
                ar.validate_config(cfg)

    def test_repo_override_cannot_smuggle_a_forbidden_alias(self):
        box = Sandbox(self)
        (box.repo / ".agents").mkdir()
        (box.repo / ".agents" / "routing.toml").write_text('[alias.neon]\ncli = "opencode"\nmodel = "gemini-4-neon-high"\n')
        res = box.run("implement", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("not one of", res.stderr)


class Commands(unittest.TestCase):
    def test_each_cli_gets_its_own_models_and_flag_order(self):
        box = Sandbox(self)
        for task, expect in (("design", "fable"), ("test-gen", "sonnet"), ("research", "astra")):
            self.assertEqual(plan(box, task)["candidates"][0]["alias"], expect)
        design = plan(box, "design")["candidates"]
        by = {c["cli"]: c for c in design}
        self.assertEqual(by["claude"]["argv"][:4], ["claude", "--model", "claude-fable-5-2", "-p"])
        self.assertEqual(by["codex"]["argv"][:4], ["codex", "exec", "-m", "gpt-6.2-astra"])
        agy = by["agy"]["argv"]
        self.assertEqual(agy[0], "agy")
        self.assertIn("gemini-4-neon-high", agy)
        self.assertLess(agy.index("--model"), agy.index("-p"))
        self.assertLess(agy.index("--dangerously-skip-permissions"), agy.index("-p"))
        self.assertEqual(agy[-2], "-p")
        for c in design:
            self.assertNotIn("grok", " ".join(c["argv"]).lower())
            self.assertNotIn("opencode", " ".join(c["argv"]).lower())

    def test_research_astra_uses_live_web_search_and_claude_is_read_only(self):
        box = Sandbox(self)
        cands = {c["alias"]: c["argv"] for c in plan(box, "research")["candidates"]}
        self.assertIn("web_search=live", cands["astra"])
        self.assertIn("--allowedTools", cands["fable"])
        self.assertNotIn("--dangerously-skip-permissions", cands["fable"])

    def test_repo_override_wins_per_field_and_privacy_filters(self):
        box = Sandbox(self)
        (box.repo / ".agents").mkdir()
        override = box.repo / ".agents" / "routing.toml"
        override.write_text('[task.implement]\norder = ["astra", "neon"]\nrotate = []\ntimeout = "7m"\n')
        p = plan(box, "implement")
        self.assertEqual([c["alias"] for c in p["candidates"]], ["astra", "neon"])
        self.assertEqual(p["timeout_s"], 420)
        self.assertEqual(plan(box, "fix")["timeout_s"], 3600)
        override.write_text('[privacy]\nallow = ["codex"]\n')
        self.assertEqual([c["alias"] for c in plan(box, "implement")["candidates"]], ["sol", "astra"])
        override.write_text('[privacy]\nallow = ["none"]\n')
        res = box.run("implement")
        self.assertEqual(res.returncode, 78)
        self.assertEqual(box.calls(), [])
        self.assertIn("BLOCKED", (box.single_run_dir() / ".end").read_text())

    def test_cross_review_skips_the_writers_cli(self):
        box = Sandbox(self)
        self.assertEqual([c["alias"] for c in plan(box, "cross-review", "--writer", "astra")["candidates"]], ["fable", "neon"])
        self.assertEqual([c["alias"] for c in plan(box, "cross-review", "--writer", "fable")["candidates"]], ["astra", "neon"])

    def test_every_run_has_a_timeout_and_a_stall_limit(self):
        box = Sandbox(self)
        for task in ("research", "implement", "review", "bulk-audit"):
            extra = ("--seat", "opus") if task == "review" else ()
            p = plan(box, task, *extra)
            self.assertGreater(p["timeout_s"], 0)
            self.assertGreater(p["stall_s"], 0)
        res = box.run("implement", "--timeout", "0s")
        self.assertEqual(res.returncode, 2)


class Rotation(unittest.TestCase):
    def test_implement_alternates_codex_and_agy_and_logs_every_attempt(self):
        box = Sandbox(self)
        for _ in range(4):
            self.assertEqual(box.run("implement", "--bot", "op").returncode, 0)
        self.assertEqual([c["cli"] for c in box.calls()], ["codex", "agy", "codex", "agy"])
        runs = box.jsonl("runs.jsonl")
        self.assertEqual([r["cli"] for r in runs], ["codex", "agy", "codex", "agy"])
        first = runs[0]
        for key in ("ts", "bot", "task", "cli", "alias", "model", "repo", "run_id", "attempt", "exit_code", "duration_s", "result"):
            self.assertIn(key, first)
        self.assertEqual((first["bot"], first["task"], first["model"], first["result"], first["exit_code"]),
                         ("op", "implement", "gpt-6.2-sol", "ok", 0))
        self.assertEqual(runs[1]["model"], "gemini-4-neon-high")
        self.assertNotIn("astra", [r["alias"] for r in runs])

    def test_fix_rotates_independently_of_implement(self):
        box = Sandbox(self)
        box.run("implement")
        box.run("fix")
        self.assertEqual([c["cli"] for c in box.calls()], ["codex", "codex"])


class Failover(unittest.TestCase):
    def test_limit_hit_fails_over_logs_and_sets_cooldown(self):
        box = Sandbox(self)
        box.mode("codex", "limit", f"You've hit your usage limit. Try again at {FAR}\n")
        res = box.run("implement", "--bot", "det")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([c["cli"] for c in box.calls()], ["codex", "agy"])
        limits = box.jsonl("limits.jsonl")
        self.assertEqual(len(limits), 1)
        rec = limits[0]
        self.assertEqual((rec["bot"], rec["task"], rec["cli"], rec["model"], rec["exit_code"]),
                         ("det", "implement", "codex", "gpt-6.2-sol", 1))
        self.assertEqual(rec["reset_at"], FAR)
        self.assertFalse(rec["reset_guess"])
        self.assertIn("usage limit", rec["matched_text"])
        for key in ("ts", "repo", "run_id"):
            self.assertIn(key, rec)
        cooldown = json.loads((box.state / "cooldown" / "codex.json").read_text())
        self.assertEqual(cooldown["reset_at"], FAR)
        self.assertEqual([r["result"] for r in box.jsonl("runs.jsonl")], ["limit", "ok"])
        run = box.single_run_dir()
        self.assertEqual((run / ".end").read_text().splitlines()[:2],
                         ["EXIT=0 CLI=agy MODEL=gemini-4-neon-high", "DONE"])
        self.assertTrue((run / "run.1.sol.err").exists())
        self.assertIn("agy", (run / "STATUS.md").read_text())

    def test_cooldown_keeps_later_runs_off_the_exhausted_cli(self):
        box = Sandbox(self)
        box.mode("codex", "limit", f"usage limit reached, try again at {FAR}\n")
        box.run("implement")
        before = len(box.calls("codex"))
        for _ in range(3):
            self.assertEqual(box.run("implement").returncode, 0)
        self.assertEqual(len(box.calls("codex")), before)
        self.assertEqual([c["cli"] for c in box.calls()][1:], ["agy"] * 4)

    def test_limit_without_a_reset_time_guesses_and_says_so(self):
        box = Sandbox(self)
        box.mode("codex", "limit", "usage limit reached\n")
        box.run("implement")
        rec = box.jsonl("limits.jsonl")[0]
        self.assertTrue(rec["reset_guess"])
        reset = dt.datetime.strptime(rec["reset_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        delta = (reset - dt.datetime.now(dt.timezone.utc)).total_seconds()
        self.assertTrue(3000 < delta < 3700, delta)

    def test_agy_limit_takes_its_reset_from_agy_usage(self):
        box = Sandbox(self)
        box.run("implement")  # advance rotation so agy would be next
        (box.stub / "agy-usage.txt").write_text(
            "Gemini Models\tWeekly Limit Remaining\t42%\t2099-02-01T00:00:00Z\n"
            "Gemini Models\tFive Hour Limit Remaining\t0%\t2099-01-01T05:00:00Z\n")
        box.mode("agy", "limit", "RESOURCE_EXHAUSTED: quota\n")
        res = box.run("implement")
        self.assertEqual(res.returncode, 0)
        rec = box.jsonl("limits.jsonl")[0]
        self.assertEqual((rec["cli"], rec["reset_at"], rec["reset_guess"]), ("agy", "2099-01-01T05:00:00Z", False))

    def test_non_limit_failure_stops_without_failover(self):
        box = Sandbox(self)
        box.mode("codex", "error")
        res = box.run("implement")
        self.assertEqual(res.returncode, 3)
        self.assertEqual([c["cli"] for c in box.calls()], ["codex"])
        self.assertEqual(box.jsonl("limits.jsonl"), [])
        end = (box.single_run_dir() / ".end").read_text().splitlines()
        self.assertEqual(end[:2], ["EXIT=3 CLI=codex MODEL=gpt-6.2-sol", "STOP"])

    def test_missing_cli_fails_over(self):
        box = Sandbox(self)
        (box.bin / "codex").unlink()
        self.assertEqual(box.run("implement").returncode, 0)
        self.assertEqual([r["result"] for r in box.jsonl("runs.jsonl")], ["missing", "ok"])

    def test_review_seat_never_falls_back_to_another_family(self):
        box = Sandbox(self)
        box.mode("codex", "limit", f"usage limit, try again at {FAR}\n")
        res = box.run("review", "--seat", "sol")
        self.assertEqual(res.returncode, 75)
        self.assertEqual([c["cli"] for c in box.calls()], ["codex"])
        self.assertIn("BLOCKED", (box.single_run_dir() / ".end").read_text())
        self.assertEqual(box.run("review").returncode, 2)  # a seat is required

    def test_pinned_model_does_not_fail_over(self):
        box = Sandbox(self)
        box.mode("codex", "limit", f"usage limit, try again at {FAR}\n")
        self.assertEqual(box.run("implement", "--model", "sol").returncode, 75)
        self.assertEqual([c["cli"] for c in box.calls()], ["codex"])

    def test_every_cli_in_cooldown_blocks_with_the_reset_time(self):
        box = Sandbox(self)
        ar.set_cooldown(box.state, "claude", dt.datetime(2099, 1, 1, tzinfo=dt.timezone.utc), {})
        res = box.run("review", "--seat", "opus", "--no-wait")
        self.assertEqual(res.returncode, 75)
        self.assertEqual(box.calls(), [])
        self.assertIn(f"reset_at={FAR}", (box.single_run_dir() / ".end").read_text())

    def test_wait_flag_sleeps_until_the_reset_then_runs(self):
        box = Sandbox(self)
        soon = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=2)
        ar.set_cooldown(box.state, "claude", soon, {})
        start = time.monotonic()
        res = box.run("review", "--seat", "opus", "--wait")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertGreater(time.monotonic() - start, 0.9)
        self.assertEqual([c["cli"] for c in box.calls()], ["claude"])
        res = box.run("review", "--seat", "sol")
        self.assertEqual(res.returncode, 0)


class Watchdogs(unittest.TestCase):
    def test_timeout_kills_the_whole_process_group(self):
        box = Sandbox(self)
        box.mode("claude", "hang")
        start = time.monotonic()
        res = box.run("design", "--model", "fable", "--timeout", "2s", "--stall", "30s")
        self.assertEqual(res.returncode, 124, res.stderr)
        self.assertLess(time.monotonic() - start, 20)
        end = (box.single_run_dir() / ".end").read_text()
        self.assertIn("STOP", end)
        self.assertIn("reason=timeout", end)
        self.assertEqual(box.jsonl("runs.jsonl")[0]["result"], "timeout")
        pid = int(box.calls("claude")[0]["PID"])
        time.sleep(0.5)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_stall_kills_and_fails_over_without_a_limit_record(self):
        box = Sandbox(self)
        box.mode("claude", "stall")
        start = time.monotonic()
        res = box.run("design", "--stall", "2s", "--timeout", "60s")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertLess(time.monotonic() - start, 30)
        self.assertEqual([r["result"] for r in box.jsonl("runs.jsonl")], ["stall", "ok"])
        self.assertEqual([c["cli"] for c in box.calls()], ["claude", "codex"])
        self.assertEqual(box.jsonl("limits.jsonl"), [])
        self.assertFalse((box.state / "cooldown" / "claude.json").exists())

    def test_git_activity_counts_as_progress(self):
        box = Sandbox(self)
        script = '#!/bin/sh\nfor i in 1 2 3 4 5; do sleep 1; echo x > "$PWD/f$i"; done\n'
        box.install_stub("codex", script)
        res = box.run("fix", "--model", "sol", "--stall", "2s", "--timeout", "60s")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(box.jsonl("runs.jsonl")[0]["result"], "ok")

    def test_test_shim_limits_test_commands_only(self):
        box = Sandbox(self)
        shims = box.dir / "shims"
        ar.make_shims(shims, ar.DEFAULT_SHIMS)
        slow = '#!/bin/sh\nsleep 4\n'
        for name in ("pytest", "cargo"):
            (box.bin / name).write_text(slow)
            (box.bin / name).chmod(0o755)
        env = dict(os.environ, PATH=f"{shims}:{box.bin}:/usr/bin:/bin", AGENT_RUN_TEST_TIMEOUT="1")
        def go(*cmd):
            start = time.monotonic()
            rc = subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
            return rc, time.monotonic() - start
        rc, took = go("pytest", "-q")
        self.assertEqual(rc, 124)
        self.assertLess(took, 3.5)
        self.assertEqual(go("cargo", "test")[0], 124)
        rc, took = go("cargo", "build")
        self.assertEqual(rc, 0)
        self.assertGreater(took, 3.5)

    def test_agents_get_the_shim_dir_first_on_path_and_a_timeout_rule_in_the_prompt(self):
        box = Sandbox(self)
        self.assertEqual(box.run("design", "--model", "fable").returncode, 0)
        call = box.calls("claude")[0]
        run = box.single_run_dir()
        self.assertEqual(call["PATH0"], str(run / "shims"))
        self.assertTrue((run / "shims" / "pytest").is_symlink())
        self.assertIn("timeout 900", (call["file"].parent / (call["file"].name + ".stdin")).read_text())


class Environment(unittest.TestCase):
    def test_markers_scrub_and_apm_flag(self):
        box = Sandbox(self)
        secrets = {"CLAUDE_CODE_OAUTH_TOKEN": "t", "ANTHROPIC_API_KEY": "k", "OPENAI_API_KEY": "o"}
        res = box.run("design", "--model", "fable", "--timeout", "123s", env=secrets, out=box.dir / "out1")
        self.assertEqual(res.returncode, 0, res.stderr)
        run_id = box.jsonl("runs.jsonl")[-1]["run_id"]
        call = box.calls("claude")[0]
        self.assertEqual(call["AGENT_RUN"], "1")
        self.assertEqual(call["AGENT_RUN_ID"], run_id)
        self.assertIn(run_id, (box.dir / "out1" / "STATUS.md").read_text())
        self.assertEqual(call["AGENT_RUN_EXPECTED_SECONDS"], "123")
        self.assertEqual(call["AGENT_RUN_CLI"], "claude")
        self.assertEqual(call["AGENT_BOT"], "testbot")
        self.assertEqual(call["DD_INSTRUMENT_SERVICE_WITH_APM"], "false")
        self.assertEqual(call["CLAUDE_CODE_OAUTH_TOKEN"], "<unset>")
        self.assertEqual(call["ANTHROPIC_API_KEY"], "<unset>")
        # codex keeps its own login; the OpenAI key must not override the ChatGPT subscription
        res = box.run("fix", "--model", "sol", "--timeout", "45m", env=secrets, out=box.dir / "out2")
        self.assertEqual(res.returncode, 0, res.stderr)
        call = box.calls("codex")[0]
        self.assertEqual(call["AGENT_RUN"], "1")
        self.assertEqual(call["AGENT_RUN_EXPECTED_SECONDS"], "2700")
        self.assertEqual(call["OPENAI_API_KEY"], "<unset>")
        self.assertEqual(call["DD_INSTRUMENT_SERVICE_WITH_APM"], "false")
        self.assertIn("forced_login_method", call["ARGV"])

    def test_default_expected_seconds_matches_the_tasks_timeout(self):
        box = Sandbox(self)
        box.run("implement", "--model", "sol")
        self.assertEqual(box.calls("codex")[0]["AGENT_RUN_EXPECTED_SECONDS"], "5400")

    def test_prompt_reaches_claude_and_codex_on_stdin_and_agy_by_path(self):
        box = Sandbox(self)
        box.run("design", "--model", "fable")
        box.run("fix", "--model", "sol")
        box.run("fix", "--model", "neon")
        for call in box.calls():
            if call["cli"] in ("claude", "codex"):
                self.assertIn("do the thing", pathlib.Path(str(call["file"]) + ".stdin").read_text())
            else:
                self.assertIn("prompt.md", call["ARGV"])

    def test_worktree_runs_in_a_fresh_checkout(self):
        box = Sandbox(self)
        self.assertEqual(box.run("fix", "--model", "sol", "--worktree").returncode, 0)
        run = box.single_run_dir()
        self.assertTrue((run / "worktree" / ".git").exists())
        self.assertEqual(box.calls("codex")[0]["CWD"], str(run / "worktree"))


class Tmux(unittest.TestCase):
    def test_tmux_session_is_named_with_the_agentrun_prefix(self):
        box = Sandbox(self)
        box.install_stub("tmux", TMUX_STUB)
        res = box.run("implement", "--tmux", "--bot", "landr", "--timeout", "30m")
        self.assertEqual(res.returncode, 0, res.stderr)
        info = json.loads(res.stdout)
        self.assertTrue(info["tmux_session"].startswith("agentrun-repo-implement-"), info)
        self.assertTrue(info["tmux_session"].endswith(info["run_id"]))
        lines = (box.stub / "tmux.calls").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(f"new-session -d -s {info['tmux_session']} "), lines[0])
        self.assertIn(f"--run-id {info['run_id']}", lines[0])
        self.assertIn("AGENT_RUN_STATE_DIR=", lines[0])
        self.assertNotIn("--tmux", lines[0])
        self.assertEqual(box.calls(), [])

    def test_the_inner_run_inside_tmux_exports_the_same_run_id(self):
        box = Sandbox(self)
        res = box.run("fix", "--model", "sol", "--run-id", "fixed-id-1")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(box.calls("codex")[0]["AGENT_RUN_ID"], "fixed-id-1")
        self.assertEqual(box.jsonl("runs.jsonl")[0]["run_id"], "fixed-id-1")


class Parsing(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)

    @classmethod
    def setUpClass(cls):
        cls.old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        time.tzset()

    @classmethod
    def tearDownClass(cls):
        if cls.old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = cls.old_tz
        time.tzset()

    def at(self, text, now=None):
        got = ar.parse_reset(text, now or self.NOW)
        return got.strftime("%Y-%m-%dT%H:%M") if got else None

    def test_real_claude_message(self):
        now = dt.datetime(2026, 11, 15, 12, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(self.at("You've hit your weekly limit \u00b7 resets Nov 16, 4pm (UTC)", now), "2026-11-16T16:00")

    def test_year_wraps_and_zones(self):
        now = dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(self.at("resets Jan 2, 4pm (UTC)", now), "2027-01-02T16:00")
        self.assertEqual(self.at("resets Dec 20, 7pm (America/New_York)"), "2026-12-21T00:00")

    def test_other_shapes(self):
        self.assertEqual(self.at("try again at Nov 22nd, 2026 3:45 PM"), "2026-11-22T15:45")
        self.assertEqual(self.at("limit reached; resets 2026-12-20T19:00:00Z"), "2026-12-20T19:00")
        self.assertEqual(self.at("retry in 2 hours 30 minutes"), "2026-12-14T14:30")
        self.assertEqual(self.at("resets 4pm (UTC)"), "2026-12-14T16:00")
        self.assertEqual(self.at("resets 9am (UTC)"), "2026-12-15T09:00")
        self.assertIsNone(self.at("something went wrong"))

    def test_agy_usage_picks_the_exhausted_window(self):
        text = ("Gemini Models\tWeekly Limit Remaining\t42%\t2026-12-21T00:46:22Z\n"
                "Gemini Models\tFive Hour Limit Remaining\t51%\t2026-12-15T02:20:09Z\n"
                "Claude and GPT models\tWeekly Limit Remaining\t100%\t\n")
        self.assertIsNone(ar.parse_agy_usage(text))  # nothing is empty: the caller guesses
        text = text.replace("51%", "0%")
        self.assertEqual(ar.parse_agy_usage(text).isoformat(), "2026-12-15T02:20:09+00:00")
        text = text.replace("42%", "0%")
        self.assertEqual(ar.parse_agy_usage(text).isoformat(), "2026-12-21T00:46:22+00:00")
        self.assertIsNone(ar.parse_agy_usage("nothing"))


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def read_pid(path):
    return int(pathlib.Path(path).read_text().strip())


class Teardown(unittest.TestCase):
    def test_descendants_that_ignore_sigterm_are_killed_before_the_run_ends(self):
        box = Sandbox(self)
        box.stub_script("codex", "sh -c 'trap \"\" TERM; echo $$ > \"$STUB_DIR/orphan.pid\"; sleep 30' &\necho started\nsleep 60\n")
        res = box.run("fix", "--model", "sol", "--stall", "2s", "--timeout", "30s")
        self.assertEqual(res.returncode, 1, res.stderr)
        pid = read_pid(box.stub / "orphan.pid")
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertFalse(alive(pid))

    def test_shimmed_test_commands_stay_in_the_agents_group_and_die_with_it(self):
        box = Sandbox(self)
        (box.bin / "pytest").write_text('#!/bin/sh\necho $$ > "$STUB_DIR/pytest.pid"\nsleep 30\n')
        (box.bin / "pytest").chmod(0o755)
        box.stub_script("codex", "pytest &\necho started\nsleep 60\n")
        res = box.run("fix", "--model", "sol", "--stall", "2s", "--timeout", "30s")
        self.assertEqual(res.returncode, 1, res.stderr)
        pid = read_pid(box.stub / "pytest.pid")
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertFalse(alive(pid))

    def test_sigterm_while_waiting_for_a_reset_still_writes_end(self):
        box = Sandbox(self)
        ar.set_cooldown(box.state, "claude", dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2), {})
        out = box.dir / "waitout"
        proc = box.popen("review", "--seat", "opus", "--wait", "--max-wait", "100h", out=out)
        self.assertTrue(box.wait_for(lambda: (out / "STATUS.md").exists() and "waiting-for-reset" in (out / "STATUS.md").read_text()))
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=20), 143)
        end = (out / ".end").read_text()
        self.assertIn("STOP", end)
        self.assertIn("terminated", end)

    def test_sighup_kills_the_child_and_writes_end(self):
        box = Sandbox(self)
        box.mode("codex", "hang")
        out = box.dir / "hupout"
        proc = box.popen("fix", "--model", "sol", out=out)
        self.assertTrue(box.wait_for(lambda: bool(box.calls("codex"))))
        child = int(box.calls("codex")[0]["PID"])
        self.addCleanup(lambda: alive(child) and os.kill(child, signal.SIGKILL))
        proc.send_signal(signal.SIGHUP)
        self.assertEqual(proc.wait(timeout=20), 143)
        self.assertIn("STOP", (out / ".end").read_text())
        self.assertFalse(alive(child))

    def test_an_old_end_file_does_not_survive_into_a_new_run(self):
        box = Sandbox(self)
        out = box.dir / "reused"
        out.mkdir()
        (out / ".end").write_text("EXIT=0 CLI=codex MODEL=old\nDONE\n")
        box.mode("codex", "slow")
        proc = box.popen("fix", "--model", "sol", out=out)
        self.assertTrue(box.wait_for(lambda: bool(box.calls("codex"))))
        self.assertFalse((out / ".end").exists())
        self.assertEqual(proc.wait(timeout=30), 0)
        self.assertIn("MODEL=gpt-6.2-sol", (out / ".end").read_text())

    def test_a_signal_death_is_reported_as_128_plus_the_signal(self):
        self.assertEqual(ar.exit_code(-9), 137)
        self.assertEqual(ar.exit_code(3), 3)
        box = Sandbox(self)
        box.mode("codex", "kill")
        res = box.run("fix", "--model", "sol")
        self.assertEqual(res.returncode, 137)
        self.assertIn("EXIT=137", (box.single_run_dir() / ".end").read_text())


class Progress(unittest.TestCase):
    def test_silent_edits_to_an_already_dirty_file_count_as_progress(self):
        box = Sandbox(self)
        box.stub_script("claude", 'for i in 1 2 3 4 5 6; do sleep 1; echo "edit $i" >> tracked.txt; done\n')
        res = box.run("design", "--model", "fable", "--stall", "2s", "--timeout", "60s", env={"AGENT_RUN_GIT_POLL_SECONDS": "0.5"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(box.jsonl("runs.jsonl")[0]["result"], "ok")

    @unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc")
    def test_cpu_work_counts_as_progress(self):
        box = Sandbox(self)
        busy = f"{sys.executable} -c 'import time; t = time.time()\nwhile time.time() - t < 3.5: pass'\n"
        box.stub_script("codex", busy)
        res = box.run("fix", "--model", "sol", "--stall", "1s", "--timeout", "60s", env={"AGENT_RUN_GIT_POLL_SECONDS": "600"})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(box.jsonl("runs.jsonl")[0]["result"], "ok")

    def test_every_candidate_stalling_is_stop_not_blocked(self):
        box = Sandbox(self)
        for name in ("claude", "codex", "agy"):
            box.mode(name, "stall")
        res = box.run("design", "--stall", "1s", "--timeout", "120s")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertEqual([r["result"] for r in box.jsonl("runs.jsonl")], ["stall"] * 3)
        end = (box.single_run_dir() / ".end").read_text().splitlines()
        self.assertEqual(end[1], "STOP")

    def test_claude_streams_events_and_the_final_answer_lands_in_last_md(self):
        box = Sandbox(self)
        box.mode("claude", "stream")
        out = box.dir / "streamout"
        self.assertEqual(box.run("design", "--model", "fable", out=out).returncode, 0)
        argv = box.calls("claude")[0]["ARGV"]
        self.assertIn("--output-format stream-json --verbose", argv)
        self.assertEqual((out / "last.md").read_text(), "final answer\n")


class LimitDetection(unittest.TestCase):
    def test_a_status_code_in_ordinary_output_is_not_a_usage_limit(self):
        box = Sandbox(self)
        box.mode("codex", "noise")
        res = box.run("implement")
        self.assertEqual(res.returncode, 3)
        self.assertEqual([c["cli"] for c in box.calls()], ["codex"])
        self.assertEqual(box.jsonl("limits.jsonl"), [])
        self.assertFalse((box.state / "cooldown").exists())

    def test_a_pinned_run_that_hits_a_limit_reports_the_reset_in_end(self):
        box = Sandbox(self)
        box.mode("codex", "limit", f"usage limit, try again at {FAR}\n")
        self.assertEqual(box.run("fix", "--model", "sol").returncode, 75)
        self.assertIn(f"reset_at={FAR}", (box.single_run_dir() / ".end").read_text())

    def test_cooldown_never_shortens_an_active_one(self):
        state = pathlib.Path(tempfile.mkdtemp(prefix="cooldown-"))
        self.addCleanup(shutil.rmtree, state, True)
        far = dt.datetime(2099, 2, 1, tzinfo=dt.timezone.utc)
        near = dt.datetime(2099, 1, 1, tzinfo=dt.timezone.utc)
        ar.set_cooldown(state, "codex", far, {})
        self.assertEqual(ar.set_cooldown(state, "codex", near, {}), far)
        self.assertEqual(ar.read_cooldown(state, "codex"), far)
        later = dt.datetime(2099, 3, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(ar.set_cooldown(state, "codex", later, {}), later)

    def test_reset_parsing_edge_cases(self):
        now = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)
        def at(text, when=now):
            got = ar.parse_reset(text, when)
            return got.strftime("%Y-%m-%dT%H:%M") if got else None
        self.assertEqual(at("please try again in 45m"), "2026-12-14T12:45")
        self.assertEqual(at("Usage limit reached in your workspace. Try again in 2 hours."), "2026-12-14T14:00")
        self.assertEqual(at("2026-12-14T02:00:00Z ERROR: hit your weekly limit - resets Dec 20, 4pm (UTC)"), "2026-12-20T16:00")
        self.assertEqual(at("2026-12-14T02:00:00Z quota; retry at 2026-12-14T20:30:00Z"), "2026-12-14T20:30")
        at("resets Feb 29, 4pm (UTC)", dt.datetime(2028, 3, 5, tzinfo=dt.timezone.utc))  # must not raise
        naive = "Gemini Models\tFive Hour Limit Remaining\t0%\t2026-12-15T02:20:09\n"
        self.assertEqual(ar.parse_agy_usage(naive).isoformat(), "2026-12-15T02:20:09+00:00")

    def test_agy_usage_is_asked_when_the_limit_message_has_only_a_past_timestamp(self):
        box = Sandbox(self)
        box.run("implement")  # next primary is agy
        (box.stub / "agy-usage.txt").write_text("Gemini Models\tFive Hour Limit Remaining\t0%\t2099-01-01T05:00:00Z\n")
        box.mode("agy", "limit", "2026-01-01T00:00:00Z RESOURCE_EXHAUSTED: quota exceeded\n")
        self.assertEqual(box.run("implement").returncode, 0)
        rec = box.jsonl("limits.jsonl")[0]
        self.assertEqual((rec["reset_at"], rec["reset_guess"]), ("2099-01-01T05:00:00Z", False))


class Guards(unittest.TestCase):
    def test_a_repo_subdirectory_still_picks_up_the_repos_privacy_override(self):
        box = Sandbox(self)
        box.override('[privacy]\nallow = ["none"]\n')
        sub = box.repo / "sub" / "deep"
        sub.mkdir(parents=True)
        self.assertEqual(box.run("fix", repo=sub).returncode, 78)
        self.assertEqual(box.calls(), [])

    def test_review_seats_cannot_be_pinned_or_remapped_to_another_family(self):
        box = Sandbox(self)
        res = box.run("review", "--seat", "opus", "--model", "neon")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(box.calls(), [])
        box.override('[task.review.seats]\nopus = "neon"\n')
        res = box.run("review", "--seat", "opus", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("own family", res.stderr)

    def test_shim_names_are_validated_and_real_files_are_never_replaced(self):
        box = Sandbox(self)
        victim = box.dir / "victim"
        victim.write_text("keep me\n")
        box.override(f'[shims]\ncommands = ["{victim}"]\n')
        self.assertEqual(box.run("fix", "--dry-run").returncode, 2)
        self.assertEqual(victim.read_text(), "keep me\n")
        for bad in ("../x", "a/b", "", "agent-run-shim", "-x"):
            with self.assertRaises(ar.ConfigError, msg=bad):
                ar.make_shims(box.dir / "shims-x", [bad])
        shims = box.dir / "shims-y"
        shims.mkdir()
        (shims / "pytest").write_text("real file\n")
        with self.assertRaises(ar.ConfigError):
            ar.make_shims(shims, ["pytest"])
        self.assertEqual((shims / "pytest").read_text(), "real file\n")

    def test_test_timeout_must_be_positive(self):
        box = Sandbox(self)
        box.override("[defaults]\ntest_timeout = 0\n")
        res = box.run("fix", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("test_timeout", res.stderr)

    def test_shim_covers_global_options_custom_commands_and_npm_run_test(self):
        box = Sandbox(self)
        shims = box.dir / "shims"
        ar.make_shims(shims, ar.DEFAULT_SHIMS + ["mytool"])
        for name in ("cargo", "go", "npm", "mytool"):
            (box.bin / name).write_text("#!/bin/sh\nsleep 3\n")
            (box.bin / name).chmod(0o755)
        env = dict(os.environ, PATH=f"{shims}:{box.bin}:/usr/bin:/bin", AGENT_RUN_TEST_TIMEOUT="1")
        def rc(*cmd, extra=None):
            return subprocess.run(cmd, env={**env, **(extra or {})}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        self.assertEqual(rc("cargo", "+nightly", "test", "-q"), 124)
        self.assertEqual(rc("go", "-C", "sub", "test", "./..."), 124)
        self.assertEqual(rc("npm", "run", "test:unit"), 124)
        self.assertEqual(rc("mytool", "x"), 0)
        self.assertEqual(rc("mytool", "x", extra={"AGENT_RUN_SHIM_WRAP": "mytool"}), 124)

    def test_rejected_and_pinned_runs_do_not_use_up_a_rotation_slot(self):
        box = Sandbox(self)
        self.assertEqual(box.run("implement", "--timeout", "soon").returncode, 2)
        self.assertEqual(box.run("implement", "--model", "sol").returncode, 0)
        self.assertEqual(box.run("implement", "--model", "sol").returncode, 0)
        self.assertEqual(box.run("implement").returncode, 0)
        self.assertEqual(box.run("implement").returncode, 0)
        self.assertEqual([r["alias"] for r in box.jsonl("runs.jsonl")], ["sol", "sol", "sol", "neon"])

    def test_nested_override_tables_merge_per_key(self):
        base = ar.load_toml(ROUTING)
        merged = ar.merge_config(base, {"task": {"research": {"extra": {"neon": ["--effort", "low"]}}}})
        extra = merged["task"]["research"]["extra"]
        self.assertEqual(set(extra), {"astra", "fable", "neon"})

    def test_cli_environment_overrides_are_scrubbed_per_cli(self):
        box = Sandbox(self)
        env = {"CLAUDECODE": "1", "ANTHROPIC_BASE_URL": "http://x", "OPENAI_BASE_URL": "http://y"}
        box.run("design", "--model", "fable", env=env)
        box.run("fix", "--model", "sol", env=env)
        claude, codex = box.calls("claude")[0], box.calls("codex")[0]
        self.assertEqual((claude["CLAUDECODE"], claude["ANTHROPIC_BASE_URL"]), ("<unset>", "<unset>"))
        self.assertEqual(codex["OPENAI_BASE_URL"], "<unset>")

    def test_tmux_checks_arguments_first_and_passes_resolved_dirs(self):
        box = Sandbox(self)
        box.install_stub("tmux", TMUX_STUB)
        res = box.run("review", "--tmux")
        self.assertEqual(res.returncode, 2)
        self.assertFalse((box.stub / "tmux.calls").exists())
        xdg = box.dir / "xdg"
        res = box.run("fix", "--tmux", env={"AGENT_RUN_STATE_DIR": "", "XDG_STATE_HOME": str(xdg)})
        self.assertEqual(res.returncode, 0, res.stderr)
        info = json.loads(res.stdout)
        self.assertTrue(info["out"].startswith(str(xdg / "agent-run" / "runs")))
        line = (box.stub / "tmux.calls").read_text()
        self.assertIn(f"AGENT_RUN_STATE_DIR={xdg / 'agent-run'}", line)
        self.assertIn(f"--out {info['out']}", line)


class PassTwo(unittest.TestCase):
    def test_a_misspelled_key_is_an_error_not_a_silent_no_op(self):
        box = Sandbox(self)
        box.override('[privacy]\nalow = ["none"]\n')
        res = box.run("fix", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("alow", res.stderr)
        self.assertIn(".agents/routing.toml", res.stderr)
        box.override('[task.fix]\ntimout = "5m"\n')
        self.assertEqual(box.run("fix", "--dry-run").returncode, 2)

    def test_broken_toml_names_the_file_instead_of_a_traceback(self):
        box = Sandbox(self)
        box.override("[privacy\n")
        res = box.run("fix", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn(".agents/routing.toml", res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_bad_values_fail_validation_before_anything_starts(self):
        for text in ('[limits]\ncodex = "("\n', '[defaults]\nheartbeat = "soon"\n', '[defaults]\ntest_timeout = 0.5\n',
                     '[shims]\nwrap_all = "foo"\n', '[task.fix.extra]\nsol = "x"\n', '[defaults]\nreset_guess = true\n'):
            box = Sandbox(self)
            box.override(text)
            res = box.run("fix", "--model", "sol")
            self.assertEqual(res.returncode, 2, (text, res.stderr))
            self.assertNotIn("Traceback", res.stderr)
            self.assertEqual(box.calls(), [], text)

    def test_a_subdirectory_override_can_narrow_but_never_widen_the_roots_privacy_rule(self):
        box = Sandbox(self)
        sub = box.repo / "sub"
        (sub / ".agents").mkdir(parents=True)
        box.override('[privacy]\nallow = ["none"]\n')
        (sub / ".agents" / "routing.toml").write_text('[privacy]\nallow = ["claude", "codex", "agy"]\n')
        self.assertEqual(box.run("fix", repo=sub).returncode, 78)
        self.assertEqual(box.calls(), [])
        box.override('[privacy]\nallow = ["codex", "agy"]\n')
        (sub / ".agents" / "routing.toml").write_text('[privacy]\nallow = ["codex", "claude"]\n')
        plan = json.loads(box.run("fix", "--dry-run", repo=sub).stdout)
        self.assertEqual({c["cli"] for c in plan["candidates"]}, {"codex"})

    def test_the_stall_digest_sees_edits_from_a_subdirectory_and_inside_a_worktree_out_dir(self):
        box = Sandbox(self)
        sub = box.repo / "sub"
        sub.mkdir()
        (sub / "b.txt").write_text("1\n")
        before = ar.git_digest(str(sub))
        (sub / "b.txt").write_text("22222\n")
        self.assertNotEqual(ar.git_digest(str(sub)), before)
        out = box.dir / "out"
        out.mkdir()
        wt = out / "worktree"
        subprocess.run(["git", "-C", str(box.repo), "worktree", "add", "-q", "--detach", str(wt)], check=True)
        d1 = ar.git_digest(str(wt), str(out) + os.sep)
        (wt / "new.txt").write_text("x")
        self.assertNotEqual(ar.git_digest(str(wt), str(out) + os.sep), d1)
        inner = box.repo / "outdir"
        inner.mkdir()
        d2 = ar.git_digest(str(box.repo), str(inner) + os.sep)
        (inner / "run.log").write_text("noise")
        self.assertEqual(ar.git_digest(str(box.repo), str(inner) + os.sep), d2)

    def test_background_children_of_a_cli_that_exits_normally_are_reaped(self):
        box = Sandbox(self)
        box.stub_script("codex", 'sleep 30 &\necho $! > "$STUB_DIR/bg.pid"\nexit 0\n')
        self.assertEqual(box.run("fix", "--model", "sol").returncode, 0)
        pid = read_pid(box.stub / "bg.pid")
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        self.assertTrue(box.wait_for(lambda: not alive(pid), 5))

    def test_a_second_sigterm_during_teardown_does_not_skip_the_sigkill(self):
        box = Sandbox(self)
        box.stub_script("codex", "sh -c 'trap \"\" TERM; echo $$ > \"$STUB_DIR/orphan.pid\"; sleep 30' &\nsleep 60\n")
        proc = box.popen("fix", "--model", "sol", out=box.dir / "dbl")
        self.assertTrue(box.wait_for(lambda: (box.stub / "orphan.pid").exists()))
        pid = read_pid(box.stub / "orphan.pid")
        self.addCleanup(lambda: alive(pid) and os.kill(pid, signal.SIGKILL))
        proc.send_signal(signal.SIGTERM)
        time.sleep(0.5)
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=30), 143)
        self.assertFalse(alive(pid))

    def test_tmux_clears_a_stale_end_and_hands_over_an_absolute_routing_path(self):
        box = Sandbox(self)
        box.install_stub("tmux", TMUX_STUB)
        shutil.copy(ROOT / "config" / "spark-agents" / "routing.toml", box.dir / "r.toml")
        out = box.dir / "tmuxout"
        out.mkdir()
        (out / ".end").write_text("EXIT=0 CLI=x MODEL=y\nDONE\n")
        rel = os.path.relpath(box.dir / "r.toml", os.getcwd())
        res = box.run("fix", "--tmux", "--out", str(out), env={"AGENT_RUN_ROUTING": rel})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((out / ".end").exists())
        self.assertIn(f"AGENT_RUN_ROUTING={(box.dir / 'r.toml').resolve()}", (box.stub / "tmux.calls").read_text())

    def test_a_bad_argument_with_an_explicit_out_still_leaves_an_end_file(self):
        box = Sandbox(self)
        out = box.dir / "o2"
        res = box.run("fix", "--model", "nope", "--out", str(out))
        self.assertEqual(res.returncode, 2)
        text = (out / ".end").read_text()
        self.assertTrue(text.startswith("EXIT=2 "), text)
        self.assertIn("STOP", text)

    def test_a_reused_out_dir_shows_only_this_runs_artifacts(self):
        box = Sandbox(self)
        out = box.dir / "reuse"
        out.mkdir()
        (out / "last.md").write_text("stale answer\n")
        (out / "run.1.sol.log").write_text("stale\n")
        self.assertEqual(box.run("fix", "--model", "neon", out=out).returncode, 0)
        self.assertFalse((out / "last.md").exists())
        self.assertFalse((out / "run.1.sol.log").exists())
        self.assertTrue((out / "run.1.neon.log").exists())

    def test_a_cli_failing_with_one_of_our_own_exit_codes_is_reported_as_stop(self):
        box = Sandbox(self)
        box.mode("codex", "exit2")
        res = box.run("fix", "--model", "sol")
        self.assertEqual(res.returncode, 1)
        self.assertIn("cli_exit=2", (box.single_run_dir() / ".end").read_text())

    def test_flag_filters_that_empty_the_list_are_usage_errors_not_privacy_blocks(self):
        box = Sandbox(self)
        res = box.run("review", "--seat", "opus", "--cli", "codex")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(box.calls(), [])

    def test_a_limit_message_before_a_long_stderr_is_still_found(self):
        box = Sandbox(self)
        box.mode("codex", "longlimit", "ERROR: usage limit reached. try again in 2 hours")
        res = box.run("fix", "--model", "sol")
        self.assertEqual(res.returncode, 75, res.stderr)
        self.assertEqual(len(box.jsonl("limits.jsonl")), 1)

    def test_the_shim_script_path_is_never_overwritten_in_a_reused_out_dir(self):
        box = Sandbox(self)
        out = box.dir / "o3"
        (out / "shims").mkdir(parents=True)
        mine = out / "shims" / "agent-run-shim"
        mine.write_text("mine\n")
        self.assertEqual(box.run("fix", "--model", "sol", out=out).returncode, 2)
        self.assertEqual(mine.read_text(), "mine\n")
        self.assertEqual(box.calls(), [])

    def test_a_seat_must_run_its_own_model_even_inside_its_own_cli(self):
        box = Sandbox(self)
        box.override('[task.review.seats]\nsol = "astra"\n')
        res = box.run("review", "--seat", "sol", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("own model", res.stderr)

    def test_an_override_that_changes_order_must_say_what_to_do_about_rotate(self):
        box = Sandbox(self)
        box.override('[task.fix]\norder = ["astra"]\n')
        res = box.run("fix", "--dry-run")
        self.assertEqual(res.returncode, 2)
        self.assertIn("rotate = []", res.stderr)
        box.override('[task.fix]\norder = ["astra"]\nrotate = []\n')
        self.assertEqual(box.run("fix", "--dry-run").returncode, 0)


class Installer(unittest.TestCase):
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp(prefix="agent-run-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home)}

    def install(self, *args):
        return subprocess.run(["sh", str(ROOT / "scripts" / "install-agent-run.sh"), *args], env=self.env,
                              capture_output=True, text=True)

    def test_dry_run_changes_nothing_and_install_is_idempotent(self):
        res = self.install("--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(os.readlink(self.home / ".local" / "bin" / "agent-run"), str(SCRIPT))
        self.assertTrue((self.home / ".config" / "spark-agents" / "routing.toml").is_symlink())
        self.assertTrue((self.home / ".codex" / "astra.config.toml").is_symlink())
        self.assertTrue((self.home / ".local" / "shims" / "agy").is_symlink())
        again = self.install()
        self.assertIn("ok ", again.stdout)
        self.assertNotIn("linked", again.stdout)

    def test_codex_default_is_only_touched_on_request_and_only_the_stale_line(self):
        cfg = self.home / ".codex" / "config.toml"
        cfg.parent.mkdir()
        original = 'model = "gpt-6.1-sol"\nmodel_reasoning_effort = "medium"\n[projects."/x"]\nmodel = "gpt-6.1-sol"\n'
        cfg.write_text(original)
        self.install()
        self.assertEqual(cfg.read_text(), original)
        self.install("--set-codex-default")
        self.assertEqual(cfg.read_text(), original.replace('model = "gpt-6.1-sol"\nmodel_reasoning', 'model = "gpt-6.2-sol"\nmodel_reasoning'))
        self.assertEqual((cfg.parent / "config.toml.bak-agent-run").read_text(), original)

    def test_a_multiline_value_that_looks_like_the_model_line_is_preserved(self):
        cfg = self.home / ".codex" / "config.toml"
        cfg.parent.mkdir()
        original = 'instructions = """\nmodel = "gpt-6.1-sol"\n"""\nmodel = "gpt-6.1-sol"\n'
        cfg.write_text(original)
        self.install("--set-codex-default")
        self.assertEqual(cfg.read_text(), 'instructions = """\nmodel = "gpt-6.1-sol"\n"""\nmodel = "gpt-6.2-sol"\n')

    def test_a_symlink_that_only_starts_with_the_checkout_path_but_resolves_elsewhere_is_left_alone(self):
        target = self.home / ".local" / "bin" / "agent-run"
        target.parent.mkdir(parents=True)
        sneaky = f"{ROOT}/../agent-run-nonexistent-{os.getpid()}"
        target.symlink_to(sneaky)
        res = self.install()
        self.assertEqual(os.readlink(target), sneaky)
        self.assertIn("Skipping", res.stderr)

    def test_a_symlink_pointing_elsewhere_and_an_indented_table_are_left_alone(self):
        mine = self.home / "mine.toml"
        mine.write_text("mine\n")
        target = self.home / ".config" / "spark-agents" / "routing.toml"
        target.parent.mkdir(parents=True)
        target.symlink_to(mine)
        res = self.install()
        self.assertEqual(os.readlink(target), str(mine))
        self.assertIn("Skipping", res.stderr)
        cfg = self.home / ".codex" / "config.toml"
        cfg.parent.mkdir(exist_ok=True)
        original = 'model_reasoning_effort = "medium"\n  [profiles.x]\nmodel = "gpt-6.1-sol"\n'
        cfg.write_text(original)
        self.install("--set-codex-default")
        self.assertEqual(cfg.read_text(), original)
        cfg.unlink()
        cfg.symlink_to(mine)
        mine.write_text('model = "gpt-6.1-sol"\n')
        self.install("--set-codex-default")
        self.assertEqual(mine.read_text(), 'model = "gpt-6.1-sol"\n')

    def test_existing_real_files_are_not_overwritten(self):
        target = self.home / ".config" / "spark-agents" / "routing.toml"
        target.parent.mkdir(parents=True)
        target.write_text("mine\n")
        res = self.install()
        self.assertEqual(res.returncode, 0)
        self.assertEqual(target.read_text(), "mine\n")
        self.assertIn("Skipping", res.stderr)


class AgyShim(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="agy-shim-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        real = self.dir / "real"
        real.mkdir()
        (real / "agy").write_text('#!/bin/sh\necho "$@"\n')
        (real / "agy").chmod(0o755)
        shims = self.dir / "shims"
        shims.mkdir()
        (shims / "agy").symlink_to(ROOT / "config" / "shims" / "agy")
        self.env = {"PATH": f"{shims}:{real}:/usr/bin:/bin"}

    def agy(self, *args, env=None):
        return subprocess.run(["agy", *args], env={**self.env, **(env or {})}, capture_output=True, text=True).stdout.strip()

    def test_bare_agy_gets_neon_first_so_p_is_never_first(self):
        self.assertEqual(self.agy("-p", "hi"), "--model gemini-4-neon-high -p hi")
        self.assertEqual(self.agy("--dangerously-skip-permissions", "-p", "hi"),
                         "--model gemini-4-neon-high --dangerously-skip-permissions -p hi")

    def test_a_named_model_and_subcommands_pass_through(self):
        self.assertEqual(self.agy("--model", "gemini-4-neon-low", "-p", "hi"), "--model gemini-4-neon-low -p hi")
        self.assertEqual(self.agy("--model=x", "-p", "hi"), "--model=x -p hi")
        self.assertEqual(self.agy("usage"), "usage")
        self.assertEqual(self.agy("models"), "models")
        self.assertEqual(self.agy("-p", "--model"), "--model gemini-4-neon-high -p --model")

    def test_default_can_be_overridden(self):
        self.assertEqual(self.agy("-p", "hi", env={"AGY_DEFAULT_MODEL": "gemini-4-neon-xhigh"}),
                         "--model gemini-4-neon-xhigh -p hi")


if __name__ == "__main__":
    unittest.main()
