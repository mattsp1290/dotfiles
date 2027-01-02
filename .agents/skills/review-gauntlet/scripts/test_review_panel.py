"""Run: python3 -m unittest discover -s path/to/review-gauntlet/scripts -v"""

import contextlib
import io
import importlib.util
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import shutil
from unittest.mock import patch

import review_panel as panel


FAKE_CLI = '''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
seat = {"claude":"opus", "codex":"sol", "agy":"agy"}[pathlib.Path(sys.argv[0]).name]
assert not any(k in os.environ for k in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'CURSOR_API_KEY', 'XAI_API_KEY', 'XAI_BASE_URL', 'CLAUDECODE'))
for key in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'GOOGLE_GENAI_USE_VERTEXAI', 'GOOGLE_APPLICATION_CREDENTIALS', 'GOOGLE_CLOUD_PROJECT', 'AGY_ADC_AUTH', 'GOOGLE_GENAI_USE_ENTERPRISE'):
 if seat == 'agy':
  assert key not in os.environ, key
 else:
  assert os.environ[key] == os.environ['TEST_EXPECT_' + key], key
if "status" in args or args == ["usage"]:
    if os.getenv("FAKE_AUTH_FAIL") == seat or (seat == "agy" and os.getenv("FAKE_API_AUTH")):
        print(json.dumps({"isAuthenticated":False})); sys.exit(1)
    print(json.dumps({"loggedIn":True, "authMethod":"claude.ai"}) if seat == "opus" else
          "Logged in using ChatGPT" if seat == "sol" else "Subscription usage table")
    sys.exit(0)
if args == ["--help"]:
    print(os.getenv("FAKE_HELP", "-p --model --output-format --dangerously-skip-permissions"), file=sys.stderr); sys.exit(0)
if args == ["models"]:
    print("gemini-4-neon-high\\n gemini-4-neon-low"); sys.exit(0)
if os.getenv("FAKE_FAIL") == seat:
    print("intentional failure", file=sys.stderr); sys.exit(7)
if os.getenv("FAKE_SLEEP") == seat:
    import time
    pathlib.Path(os.environ["FAKE_STARTED"]).touch()
    print("diagnostic before timeout", file=sys.stderr, flush=True)
    time.sleep(30)
assert pathlib.Path.cwd() == pathlib.Path(os.environ["FAKE_REPO"])
assert not any(flag in args for flag in ("--tools", "--deny", "--safe-mode", "--strict-mcp-config", "--mcp-config", "--setting-sources", "--ignore-user-config", "--no-subagents", "--no-memory", "--disable-web-search"))
if os.getenv("FAKE_MUTATE") == seat:
    pathlib.Path("source.txt").write_text("changed by agent")
if seat == "agy":
    assert sys.stdin.read() == ""
    instruction = args[0]
    assert len(args) == 6 and args[1] == '--model' and args[3:] == ['--dangerously-skip-permissions', '--output-format', 'json']
    assert instruction.startswith("-p=Read the full request in ")
    request = pathlib.Path(instruction.split(" in ", 1)[1].split(" and follow it exactly.", 1)[0]).read_text()
else:
    request = sys.stdin.read()
if "You are the Opus review planner" in request:
    report = {"tier":"docs-only", "correctness":["astra"], "maintainability":[], "rationale":"Local change", "escalation_triggers":[]}
else:
    report = {"findings":[], "coverage_gaps":["Missing callers"] if os.getenv("FAKE_GAP") == seat else []}
answer = "invalid JSON" if os.getenv("FAKE_INVALID") == seat else json.dumps(report)
report["request_id"] = request.split("REQUEST_ID: ",1)[1].splitlines()[0]
if not os.getenv("FAKE_INVALID") == seat: answer = json.dumps(report)
if os.getenv("FAKE_WRONG_ID") == seat:
    report["request_id"] = "wrong packet"; answer = json.dumps(report)
if seat == "sol":
    assert "--dangerously-bypass-approvals-and-sandbox" in args
    assert "--sandbox" not in args
    assert 'forced_login_method="chatgpt"' in args
    pathlib.Path(args[args.index("--output-last-message")+1]).write_text(answer)
    print(answer)
else:
    if seat == "opus": assert "--dangerously-skip-permissions" in args
    if seat == "agy":
        assert "--dangerously-skip-permissions" in args
        assert "--sandbox" not in args
    shape = os.getenv("FAKE_SHAPE")
    envelope = ({"response":[] if shape == "result-list" else "" if shape == "empty" else answer,
                 "status":os.getenv("FAKE_STATUS", "SUCCESS")} if seat == "agy" else
                {"type":"result", "is_error":os.getenv("FAKE_ERROR") == seat, "result":[] if shape == "result-list" else answer})
    if seat == "agy" and os.getenv("FAKE_MODEL"): envelope["model"] = os.environ["FAKE_MODEL"]
    if seat == "agy" and os.getenv("FAKE_ERROR") == seat: envelope["error"] = "failed"
    print(json.dumps([] if shape == "list" else envelope))
'''


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / "source.txt").write_text("original source")
        subprocess.run(["git", "-C", str(self.root), "add", "source.txt"], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "core.hooksPath=/dev/null",
                        "-c", "commit.gpgsign=false", "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.com", "commit", "-qm", "fixture"], check=True)
        fakebin = self.root / "bin"
        fakebin.mkdir()
        for name in ("claude", "codex", "agy"):
            path = fakebin / name
            path.write_text(FAKE_CLI)
            path.chmod(0o755)
        self.packet = self.root / "packet.md"
        self.packet.write_text("Review a local function. $(this is literal evidence)")
        routing = dict(GEMINI_API_KEY='fake', GOOGLE_API_KEY='fake', GOOGLE_GENAI_USE_VERTEXAI='1',
                       GOOGLE_APPLICATION_CREDENTIALS='fake', GOOGLE_CLOUD_PROJECT='cloud-project',
                       AGY_ADC_AUTH='1', GOOGLE_GENAI_USE_ENTERPRISE='1')
        self.env = patch.dict(os.environ, {**routing, **{'TEST_EXPECT_' + k: v for k, v in routing.items()},
            "PATH": str(fakebin) + os.pathsep + os.environ["PATH"],
            "ANTHROPIC_API_KEY": "fake", "OPENAI_API_KEY": "fake",
            "CURSOR_API_KEY": "fake", "XAI_API_KEY": "fake",
            "XAI_BASE_URL": "fake", "CLAUDECODE": "fake", "FAKE_REPO": str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def invoke(self, action="run", extra=()):
        out = self.root / "output"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = panel.main([action, "--packet", str(self.packet), "--out", str(out), "--repo", str(self.root), *extra])
        manifest = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").exists() else None
        return code, manifest

    def test_three_seats_auth_scrubbing_and_separate_reports(self):
        code, manifest = self.invoke()
        self.assertEqual(code, 0)
        self.assertTrue(manifest["complete"])
        self.assertEqual(set(manifest["selected_seats"]), set(panel.SEATS))
        for seat in panel.SEATS:
            report = self.root / "output" / seat / "review.json"
            value = json.loads(report.read_text())
            self.assertEqual(value["findings"], [])
            self.assertEqual(value["coverage_gaps"], [])
            self.assertEqual(value["request_id"], manifest["packet_sha256"])
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "fake")

    def test_agent_edits_fail_panel_without_erasing_reports_or_changes(self):
        (self.root / "source.txt").write_text("existing dirty work")
        with patch.dict(os.environ, {"FAKE_MUTATE": "sol"}):
            code, manifest = self.invoke(extra=("--seats", "sol"))
        self.assertEqual(code, 1)
        self.assertFalse(manifest["complete"])
        self.assertFalse(manifest["repository_unchanged"])
        evidence = json.loads((self.root / "output/repository-verification.json").read_text())
        self.assertEqual(evidence["changed_paths"], ["source.txt"])
        self.assertTrue((self.root / "output/sol/review.json").exists())
        self.assertEqual((self.root / "source.txt").read_text(), "changed by agent")

    def test_adaptive_single_seat_is_complete_only_for_selected_seat(self):
        code, manifest = self.invoke(extra=("--seats", "sol"))
        self.assertEqual(code, 0)
        self.assertEqual(manifest["selected_seats"], ["sol"])
        self.assertFalse((self.root / "output" / "opus").exists())

    def test_planning_calls_opus_and_returns_panel(self):
        code, manifest = self.invoke("plan")
        self.assertEqual(code, 0)
        self.assertEqual(manifest["selected_seats"], ["opus"])
        report = json.loads((self.root / "output/opus/review.json").read_text())
        self.assertEqual(report["correctness"], ["astra"])

    def test_astra_runs_alone_through_codex(self):
        code, manifest = self.invoke(extra=("--seats", "astra"))
        self.assertEqual(code, 0)
        self.assertEqual(manifest["selected_seats"], ["astra"])
        command = manifest["seats"][0]["command"]
        self.assertEqual(command[0], "codex")
        self.assertEqual(command[command.index("--model") + 1], "gpt-6.3-astra")
        with self.assertRaises(panel.argparse.ArgumentTypeError):
            panel.parse_seats("astra,opus")
        with self.assertRaises(ValueError):
            panel.validate_model("astra", "gpt-6.2-sol")

    def test_astra_preflight_names_selected_seat(self):
        for failure in [(1, "", ""), subprocess.TimeoutExpired("codex", 30)]:
            with self.subTest(failure=failure), patch.object(panel, "execute", side_effect=[failure]):
                with self.assertRaisesRegex(ValueError, "^astra: .*codex login"):
                    panel.check_auth("astra", self.root, panel.DEFAULT_MODELS["astra"])

    def test_tier_passes(self):
        full = ["agy", "opus", "sol"]
        for tier, first, second in (("small-low-risk", ["opus"], []),
                                    ("medium", full, []), ("small-but-risky", full, []),
                                    ("large", full, full), ("risky", full, full)):
            plan = dict(tier=tier, correctness=first, maintainability=second,
                        rationale="risk", escalation_triggers=[])
            panel.validate_report(plan, "plan")
            with self.assertRaises(ValueError):
                panel.validate_report(dict(plan, maintainability=[] if second else full), "plan")

    def test_failed_seat_does_not_erase_other_reports(self):
        with patch.dict(os.environ, {"FAKE_FAIL": "sol"}):
            code, manifest = self.invoke()
        self.assertEqual(code, 1)
        self.assertFalse(manifest["complete"])
        self.assertEqual([r["status"] for r in manifest["seats"]], ["complete", "failed", "complete"])
        self.assertIn("exited 7", manifest["seats"][1]["error"])

    def test_auth_failure_prevents_review(self):
        for failure in ({"FAKE_AUTH_FAIL": "agy"}, {"FAKE_API_AUTH": "1"}):
            with self.subTest(failure=failure), patch.dict(os.environ, failure):
                code, manifest = self.invoke(extra=("--seats", "agy"))
            self.assertEqual(code, 1)
            self.assertIn("agy login", manifest["seats"][0]["error"])
            self.assertNotIn("command", manifest["seats"][0])
            shutil.rmtree(self.root / "output")

    def test_invalid_output_is_not_no_findings(self):
        with patch.dict(os.environ, {"FAKE_INVALID": "opus"}):
            code, manifest = self.invoke(extra=("--seats", "opus"))
        self.assertEqual(code, 1)
        self.assertEqual(manifest["seats"][0]["status"], "failed")

    def test_zero_exit_error_envelope_is_failure(self):
        with patch.dict(os.environ, {"FAKE_ERROR": "agy"}):
            code, manifest = self.invoke(extra=("--seats", "agy"))
        self.assertEqual(code, 1)
        self.assertFalse(manifest["complete"])

    def test_agy_incomplete_response_is_failure(self):
        for reason in ("max_tokens", "max_turn_requests", "cancelled", "refusal"):
            with self.subTest(reason=reason), patch.dict(os.environ, {"FAKE_STATUS": reason}):
                code, manifest = self.invoke(extra=("--seats", "agy"))
                self.assertEqual(code, 1)
                self.assertFalse(manifest["complete"])
                shutil.rmtree(self.root / "output")

    def test_malformed_envelope_preserves_other_seat_results(self):
        for shape in ("list", "result-list"):
            with self.subTest(shape=shape):
                with patch.dict(os.environ, {"FAKE_SHAPE": shape}):
                    code, manifest = self.invoke()
                self.assertEqual(code, 1)
                self.assertFalse(manifest["complete"])
                self.assertEqual(manifest["seats"][1]["status"], "complete")
                shutil.rmtree(self.root / "output")

    def test_timeout_preserves_diagnostics(self):
        with patch.dict(os.environ, {"FAKE_SLEEP": "opus", "FAKE_STARTED": str(self.root / "started")}):
            code, manifest = self.invoke(extra=("--seats", "opus", "--timeout", "1"))
        self.assertEqual(code, 1)
        self.assertFalse(manifest["complete"])
        self.assertIn("diagnostic before timeout", (self.root / "output/opus/stderr.txt").read_text())

    def test_utf8_packet_under_ascii_locale(self):
        self.packet.write_text("Review café / 日本語", encoding="utf-8")
        env = dict(os.environ, LC_ALL="C", PYTHONUTF8="0")
        result = subprocess.run([sys.executable, panel.__file__, "run", "--packet", str(self.packet),
                                 "--out", str(self.root / "output"), "--repo", str(self.root), "--seats", "sol"],
                                env=env, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_file_level_finding_without_line_is_valid(self):
        panel.validate_report({"findings": [{"severity": "minor", "path": "missing.py",
            "line": None, "problem": "Missing file", "evidence": "Caller imports missing.py",
            "proposed_check": "Inspect import", "remedy": "Add file"}], "coverage_gaps": []}, "run")

    def test_commentary_before_terminal_json(self):
        report = panel.decode_json('Here is the review. {"findings": [], "coverage_gaps": []}')
        panel.validate_report(report, "run")
        with self.assertRaises(ValueError):
            panel.decode_json('{"findings": [], "coverage_gaps": []} unfinished answer')

    def test_single_line_fences_do_not_crash(self):
        report = panel.decode_json('```{"findings": [], "coverage_gaps": []}```')
        panel.validate_report(report, "run")
        with self.assertRaises(ValueError):
            panel.decode_json('```')

    def test_wrong_packet_is_not_a_complete_review(self):
        with patch.dict(os.environ, {"FAKE_WRONG_ID": "agy"}):
            code, manifest = self.invoke(extra=("--seats", "agy"))
        self.assertEqual(code, 1)
        self.assertIn("request_id", manifest["seats"][0]["error"])

    def test_sigterm_cancels_review_and_saves_manifest(self):
        started = self.root / "started"
        with patch.dict(os.environ, {"FAKE_SLEEP": "opus", "FAKE_STARTED": str(started)}):
            proc = subprocess.Popen([sys.executable, panel.__file__, "run", "--packet", str(self.packet),
                                     "--out", str(self.root / "output"), "--repo", str(self.root), "--seats", "opus"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 5
            while not started.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(started.exists(), "fake reviewer never started")
            proc.send_signal(signal.SIGTERM)
            proc.communicate(timeout=3)
            self.assertEqual(proc.returncode, 1)
            manifest = json.loads((self.root / "output/manifest.json").read_text())
            self.assertFalse(manifest["complete"])
            self.assertTrue(manifest["cancelled"])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_context_gap_is_preserved_for_lead_disposition(self):
        with patch.dict(os.environ, {"FAKE_GAP": "opus"}):
            code, manifest = self.invoke(extra=("--seats", "opus"))
        self.assertEqual(code, 0)
        self.assertTrue(manifest["seats"][0]["has_coverage_gaps"])
        report = json.loads((self.root / "output/opus/review.json").read_text())
        self.assertEqual(report["coverage_gaps"], ["Missing callers"])

    def test_refuses_overwriting_prior_artifacts(self):
        self.assertEqual(self.invoke()[0], 0)
        original = (self.root / "output/manifest.json").read_bytes()
        self.assertEqual(self.invoke()[0], 1)
        self.assertEqual((self.root / "output/manifest.json").read_bytes(), original)

    def test_rejects_invalid_panels_and_cross_family_models(self):
        for seats in ([], ["sol"], ["astra", "opus", "agy"], ["sol", "sol"], ["auto"], ["grok"], ["opus", "sol", "agy", "sol"]):
            with self.subTest(seats=seats), self.assertRaises(ValueError):
                panel.validate_report({"tier": "medium", "correctness": seats, "maintainability": [],
                                       "rationale": "risk", "escalation_triggers": []}, "plan")
        with self.assertRaises(ValueError):
            panel.validate_model("sol", "gpt-6.2-astra")

    def test_agy_model_availability_and_family(self):
        with self.assertRaises(ValueError):
            panel.validate_model("agy", "claude-opus-5")
        with self.assertRaises(ValueError):
            panel.validate_model("agy", "gemini-3-pro")
        with self.assertRaises(panel.argparse.ArgumentTypeError):
            panel.parse_seats("grok")
        with self.assertRaises(ValueError):
            panel.check_auth("agy", self.root, "gemini-4-neon-missing")

    def test_seat_logs_preserve_stderr_without_metadata_leak(self):
        evidence = 'quota exhausted; resets tomorrow café'
        for seat in panel.SEATS:
            for case, failure in enumerate(((7, '', evidence),
                                           subprocess.TimeoutExpired('cli', 1, output='partial', stderr=evidence),
                                           subprocess.TimeoutExpired('cli', 1, output=b'partial', stderr=evidence.encode()))):
                with self.subTest(seat=seat, case=case):
                    out = self.root / f'logs-{seat}-{case}'
                    out.mkdir(mode=0o700)
                    with patch.object(panel, 'check_auth', return_value={}), patch.object(panel, 'execute', side_effect=[failure]):
                        result = panel.review(seat, panel.DEFAULT_MODELS[seat], 'packet', out, 1, 'run', 'packet', self.root)
                    self.assertEqual(result['status'], 'failed')
                    self.assertEqual((out / seat / 'stderr.txt').read_text(), evidence)
                    self.assertNotIn(evidence, json.dumps(result, ensure_ascii=False))
                    self.assertEqual((out / seat).stat().st_mode & 0o777, 0o700)

    def test_missing_binary_names_login_for_each_seat(self):
        for seat, login in panel.LOGIN_COMMANDS.items():
            with self.subTest(seat=seat), patch.object(panel, "execute", side_effect=FileNotFoundError):
                with self.assertRaisesRegex(ValueError, login):
                    panel.check_auth(seat, self.root, panel.DEFAULT_MODELS[seat])

    def test_doctor_nonexistent_repo_reports_path(self):
        for seat in panel.SEATS:
            missing = self.root / "nonexistent"
            output = io.StringIO()
            with self.subTest(seat=seat), contextlib.redirect_stdout(output):
                code = panel.main(["doctor", "--repo", str(missing), "--seats", seat])
            self.assertEqual(code, 1)
            self.assertIn('repository directory does not exist or is not a directory: ' + str(missing), output.getvalue())
            self.assertNotIn("missing CLI", output.getvalue())

    def test_agy_requires_help_flags_on_stderr(self):
        for flag in ('-p', '--model', '--output-format', '--dangerously-skip-permissions'):
            help_text = '-p --model --output-format --dangerously-skip-permissions'.replace(flag, '')
            with self.subTest(flag=flag), patch.dict(os.environ, {"FAKE_HELP": help_text}):
                with self.assertRaisesRegex(ValueError, "required headless/full-access flags"):
                    panel.check_auth("agy", self.root, "gemini-4-neon-high")
        with patch.dict(os.environ, {"FAKE_HELP": "-p --model --output-format --dangerously-skip-permissions"}):
            self.assertEqual(panel.check_auth("agy", self.root, "gemini-4-neon-high")["status"], "ready")

    def test_agy_reported_wrong_family_rejected(self):
        with patch.dict(os.environ, {"FAKE_MODEL": "claude-opus-5"}):
            code, manifest = self.invoke(extra=("--seats", "agy"))
        self.assertEqual(code, 1)
        self.assertIn("required family", manifest["seats"][0]["error"])

    def test_agy_usage_diagnostics(self):
        for stderr in ('opaque-credential service unavailable', b'opaque-credential service unavailable'):
            with self.subTest(stderr=stderr), patch.object(panel, "execute", side_effect=subprocess.TimeoutExpired(['agy', 'usage'], 30, stderr=stderr)):
                with self.assertRaisesRegex(ValueError, "agy usage preflight exited 124.*timeout") as caught:
                    panel.check_auth("agy", self.root, "gemini-4-neon-high")
                self.assertNotIn('opaque-credential', str(caught.exception))
                self.assertNotIn('service unavailable', str(caught.exception))
                self.assertIn('agy login', str(caught.exception))

    def test_agy_empty_response_is_failure(self):
        with patch.dict(os.environ, {"FAKE_SHAPE": "empty"}):
            code, manifest = self.invoke(extra=("--seats", "agy"))
        self.assertEqual(code, 1)
        self.assertFalse(manifest["complete"])

    def test_timeout_kills_descendants(self):
        marker = self.root / "orphan-marker"
        child = f"import time,pathlib; time.sleep(0.5); pathlib.Path({str(marker)!r}).touch()"
        parent = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',sys.argv[1]]); time.sleep(5)"
        with self.assertRaises(subprocess.TimeoutExpired):
            panel.execute([sys.executable, "-c", parent, child], self.root, 0.15)
        time.sleep(0.6)
        self.assertFalse(marker.exists(), "timed-out CLI descendant survived")

    def test_detached_child_cannot_hold_output_drain_forever(self):
        parent = ("import subprocess,sys,time; "
                  "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(5)'],start_new_session=True); "
                  "print(p.pid,flush=True); time.sleep(30)")
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            panel.execute([sys.executable, "-c", parent], self.root, 0.2)
        detached_pid = int(caught.exception.stdout.strip())
        try:
            self.assertLess(time.monotonic() - started, 4)
        finally:
            try:
                os.kill(detached_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


    def test_agy_identity_has_same_result_in_both_runners(self):
        script = Path(panel.__file__).resolve().parents[2] / 'implementation-plan/scripts/panel.py'
        spec = importlib.util.spec_from_file_location('implementation_panel', script)
        implementation = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(implementation)
        omitted = object()
        for index, identity in enumerate((omitted, None, 42, [], '', 'claude-opus-5',
                                          'gemini-4-neon-low', 'gemini-4-neon-high',
                                          'GEMINI-4-NEON-HIGH', 'gemini-4-neon-high!')):
            with self.subTest(identity=identity):
                envelope = {'status': 'SUCCESS', 'response': json.dumps(
                    {'findings': [], 'coverage_gaps': [], 'request_id': 'packet'})}
                if identity is not omitted:
                    envelope['model'] = identity
                output = (0, json.dumps(envelope), 'opaque-credential')
                review_out = self.root / f'review-{index}'
                plan_out = self.root / f'plan-{index}'
                review_out.mkdir()
                plan_out.mkdir()
                with patch.object(panel, 'check_auth', return_value={}), patch.object(panel, 'execute', return_value=output):
                    review = panel.review('agy', 'gemini-4-neon-high', 'packet', review_out,
                                          30, 'run', 'packet', self.root)
                with patch.object(implementation, 'preflight', return_value='agy'), patch.object(implementation, 'execute', return_value=output):
                    plan = implementation.run_seat('agy', 'gemini-4-neon-high', 'packet',
                                                   plan_out, 30, self.root)
                expected = 'complete' if identity is omitted or identity in ('gemini-4-neon-high', 'GEMINI-4-NEON-HIGH') else 'failed'
                self.assertEqual(review['status'], expected)
                self.assertEqual(plan['status'], expected)
                self.assertEqual(review.get('error'), plan.get('error'))
                for record in (review, plan):
                    self.assertEqual('model_identity_note' in record,
                                     identity is omitted or expected == 'failed')
                self.assertIn('opaque-credential', (review_out / 'agy/stderr.txt').read_text())
                self.assertIn('opaque-credential', (plan_out / 'agy/stderr.txt').read_text())

    def test_agy_preflight_stage_failures_and_exact_flags(self):
        required = '-p --model --output-format --dangerously-skip-permissions'
        for stage in range(3):
            for failure in ((7, '', 'opaque-credential'), (124, '', 'opaque-credential'),
                            subprocess.TimeoutExpired('agy', 30, stderr=b'opaque-credential')):
                values = [(0, '', ''), (0, required, ''), (0, 'gemini-4-neon-high', '')][:stage]
                values.append(failure)
                with self.subTest(stage=stage, failure=failure), patch.object(panel, "execute", side_effect=values):
                    with self.assertRaises(ValueError) as caught:
                        panel.check_auth("agy", self.root, "gemini-4-neon-high")
                    message = str(caught.exception)
                    self.assertIn(('agy usage', 'agy --help', 'agy models')[stage], message)
                    self.assertNotIn('unavailable', message)
                    self.assertNotIn('opaque-credential', message)
        for flag in required.split():
            help_text = required.replace(flag, flag + '-interactive')
            with self.subTest(flag=flag), patch.object(panel, "execute", side_effect=[(0, "", ""), (0, help_text, "")]):
                with self.assertRaisesRegex(ValueError, 'required headless/full-access flags'):
                    panel.check_auth("agy", self.root, "gemini-4-neon-high")


if __name__ == "__main__":
    unittest.main()
