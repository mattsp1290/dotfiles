"""Offline tests: real temporary trees; no live subprocess, sudo or downloads."""

from contextlib import nullcontext, redirect_stdout, redirect_stderr
import importlib.util
import io
import os
from pathlib import Path
import plistlib
import shutil
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/reset_battle_net.py"
SPEC = importlib.util.spec_from_file_location("reset_battle_net", SCRIPT)
reset = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = reset
SPEC.loader.exec_module(reset)


class ResetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.wow = self.home / "Applications/World of Warcraft"
        (self.wow / "Data").mkdir(parents=True)
        (self.wow / "_retail_/WTF").mkdir(parents=True)
        self.target = reset.Target(self.wow, "wow", False)
        self.stage = self.base / "stage/Battle.net-Setup.app"
        self.calls = []
        # Fail closed if any test accidentally tries to reach a real system command.
        guard = patch.object(reset.subprocess, "run", side_effect=AssertionError("Live command forbidden"))
        guard.start()
        self.addCleanup(guard.stop)
        self.output = io.StringIO()
        for stream in (redirect_stdout(self.output), redirect_stderr(self.output)):
            stream.__enter__()
            self.addCleanup(stream.__exit__, None, None, None)

    def bundle(self, app=None, executable=True, mode=0o700):
        app = app or self.stage
        (app / "Contents/MacOS").mkdir(parents=True)
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "net.battle.app", "CFBundleExecutable": "Battle.net",
        }))
        if executable:
            exe = app / "Contents/MacOS/Battle.net"
            exe.write_text("fixture")
            exe.chmod(mode)
        return app

    def fake_run(self, args, capture=False):
        self.calls.append([str(a) for a in args])
        if args[0] == "/bin/rm" or args[:2] == ["/usr/bin/sudo", "-n"]:
            target = Path(args[-1])
            self.assertTrue(reset.within(target, self.base), "Test attempted real deletion")
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        return ""

    def run_reset(self, process_effect=None, command=None, prepare_effect=None, targets=None):
        with patch.object(reset, "mutation_lock", return_value=nullcontext()), \
             patch.object(reset, "ensure_stopped", side_effect=process_effect) as stopped, \
             patch.object(reset, "prepare_installer", return_value=self.stage, side_effect=prepare_effect), \
             patch.object(reset, "run", side_effect=command or self.fake_run):
            reset.reset(targets or [self.target], self.home)
        return stopped

    def test_default_preview_no_commands_or_lock(self):
        with patch.object(reset, "account_home", return_value=self.home), \
             patch.object(reset, "run", side_effect=AssertionError("Preview command")), \
             patch.object(reset, "mutation_lock", side_effect=AssertionError("Preview lock")):
            self.assertEqual(reset.main([]), 0)
            self.assertEqual(reset.main(["--dry-run"]), 0)
        self.assertTrue(self.wow.exists())
        self.assertIn("DRY RUN", self.output.getvalue())

    def test_allowlist_both_libraries_and_preserves_other_games(self):
        paths = {t.path for t in reset.targets_for(self.home)}
        for library in (Path("/Library"), self.home / "Library"):
            self.assertIn(library / "Preferences/net.battle.app.plist", paths)
            self.assertIn(library / "Application Support/Blizzard Entertainment/World of Warcraft", paths)
            self.assertNotIn(library / "Application Support/Blizzard Entertainment", paths)
            self.assertNotIn(library / "Preferences/Blizzard", paths)
        self.assertIn(Path("/Users/Shared/Blizzard/Battle.net"), paths)
        self.assertNotIn(Path("/Users/Shared/Blizzard"), paths)

    def test_custom_paths_spaces_missing_and_markers(self):
        targets = reset.targets_for(self.home, [str(self.wow), str(self.base / "External Games/World of Warcraft")])
        self.assertEqual(sum(t.path == self.wow for t in targets), 1)
        self.assertTrue(any(t.path == self.base / "External Games/World of Warcraft" for t in targets))
        empty = self.base / "Empty/World of Warcraft"
        empty.mkdir(parents=True)
        with self.assertRaisesRegex(reset.ResetError, "markers"):
            reset.targets_for(self.home, [str(empty)])

    def test_custom_launcher_identity(self):
        app = self.bundle(self.base / "External/Battle.net.app")
        reset.targets_for(self.home, battle_paths=[str(app)])
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "other.app"}))
        with self.assertRaisesRegex(reset.ResetError, "not Battle.net"):
            reset.targets_for(self.home, battle_paths=[str(app)])

    def test_rejects_broad_relative_traversal_and_wrong_names(self):
        for raw in ("/", str(self.home), "/Applications", "/Library", "relative/World of Warcraft", "/tmp/../World of Warcraft", "/tmp/not-wow"):
            with self.subTest(raw=raw), self.assertRaises(reset.ResetError):
                reset.targets_for(self.home, [raw])

    def test_rejects_symlink_leaf_and_ancestor(self):
        alias = self.base / "Alias"
        alias.symlink_to(self.home, target_is_directory=True)
        for path in (alias / "Applications/World of Warcraft", alias):
            with self.assertRaisesRegex(reset.ResetError, "Symlink"):
                reset.validate_target(reset.Target(path, "wow", False), self.home)

    def test_rejects_mount_root_and_descendant(self):
        for mount in (self.wow, self.wow / "Data"):
            with patch.object(reset.os.path, "ismount", side_effect=lambda p: Path(p) == mount):
                with self.assertRaisesRegex(reset.ResetError, "mount|Mounted"):
                    reset.validate_target(self.target, self.home, scan_mounts=True)

    def test_cleanup_preserves_sentinel_and_symlink_destination(self):
        sentinel = self.home / "other-game"
        sentinel.mkdir()
        (sentinel / "save").write_text("keep")
        (self.wow / "external").symlink_to(sentinel, target_is_directory=True)
        self.run_reset()
        self.assertFalse(self.wow.exists())
        self.assertEqual((sentinel / "save").read_text(), "keep")
        self.assertEqual(self.calls[-1], ["/usr/bin/open", str(self.stage)])
        self.assertIn("PENDING", self.output.getvalue())

    def test_repeated_reset_skips_missing_targets(self):
        self.run_reset()
        self.calls.clear()
        self.run_reset()
        self.assertFalse(any("/bin/rm" in command for command in self.calls))

    def test_custom_nested_wow_kept_for_verification(self):
        nested = self.home / "Applications/Battle.net/World of Warcraft"
        (nested / "Data").mkdir(parents=True)
        (nested / "_retail_").mkdir()
        targets = reset.targets_for(self.home, [str(nested)])
        self.assertTrue(any(t.path == nested and t.kind == "wow" for t in targets))

    def test_installer_preparation_failure_does_not_delete(self):
        with self.assertRaisesRegex(reset.ResetError, "before deletion"):
            self.run_reset(prepare_effect=reset.ResetError("signature rejected"))
        self.assertTrue(self.wow.exists())
        self.assertFalse(self.calls)

    def test_process_appears_after_staging(self):
        with self.assertRaisesRegex(reset.ResetError, "before deletion"):
            self.run_reset(process_effect=[None, reset.ResetError("Agent started")])
        self.assertTrue(self.wow.exists())
        self.assertFalse(self.calls)

    def test_process_appears_after_cleanup_prevents_launch(self):
        with self.assertRaisesRegex(reset.ResetError, "Deletion began"):
            self.run_reset(process_effect=[None, None, reset.ResetError("Agent started")])
        self.assertFalse(self.wow.exists())
        self.assertFalse(any(c[0] == "/usr/bin/open" for c in self.calls))

    def test_sudo_preflight_before_deletion(self):
        privileged = reset.Target(self.wow, "wow", True)
        self.run_reset(targets=[privileged])
        self.assertEqual(self.calls[0], ["/usr/bin/sudo", "-v"])
        self.assertEqual(self.calls[1], ["/usr/bin/sudo", "-n", "/bin/rm", "-rf", "--", str(self.wow)])

    def test_sudo_failure_leaves_files(self):
        with self.assertRaisesRegex(reset.ResetError, "before deletion"):
            self.run_reset(targets=[reset.Target(self.wow, "wow", True)], command=lambda *a, **kw: (_ for _ in ()).throw(reset.ResetError("sudo failed")))
        self.assertTrue(self.wow.exists())

    def test_delete_failure_stops_and_explains_partial_cleanup(self):
        def fail(args, capture=False):
            self.calls.append(args)
            raise reset.ResetError("rm failed")
        with self.assertRaisesRegex(reset.ResetError, "Deletion began"):
            self.run_reset(command=fail)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.wow.exists())

    def test_silent_removal_failure_detected(self):
        with self.assertRaisesRegex(reset.ResetError, "Removal incomplete"):
            self.run_reset(command=lambda *a, **kw: None)
        self.assertTrue(self.wow.exists())

    def test_open_failure_reports_retry(self):
        def fail_open(args, capture=False):
            if args[0] == "/usr/bin/open":
                raise reset.ResetError("open failed")
            return self.fake_run(args, capture)
        with self.assertRaisesRegex(reset.ResetError, "install-only"):
            self.run_reset(command=fail_open)
        self.assertFalse(self.wow.exists())

    def test_process_matching_excludes_generic_agent(self):
        output = "10 /tmp/Agent\n11 /System/Library/PrivateFrameworks/UserActivity.framework/Agents/useractivityd\n"
        with patch.object(reset, "run", return_value=output):
            reset.ensure_stopped([self.target], self.home)
        for exe in ("/Users/Shared/Battle.net/Agent/Agent.1/Agent.app/Contents/MacOS/Agent", str(self.wow / "_retail_/WoW.app/Contents/MacOS/WoW"), str(self.stage / "Contents/MacOS/Setup")):
            with patch.object(reset, "run", return_value=f"42 {exe}\n"):
                with self.assertRaisesRegex(reset.ResetError, "PID 42"):
                    reset.ensure_stopped([self.target], self.home)

    def test_mutation_lock_contention(self):
        with patch.object(reset.tempfile, "gettempdir", return_value=str(self.base)):
            with reset.mutation_lock():
                with self.assertRaisesRegex(reset.ResetError, "already running"):
                    with reset.mutation_lock():
                        self.fail("Concurrent lock acquired")
            with reset.mutation_lock():
                pass

    def test_mutation_lock_rejects_symlink(self):
        lock = self.base / f"reset-battle-net-{os.getuid()}.lock"
        lock.symlink_to(self.base / "elsewhere")
        with patch.object(reset.tempfile, "gettempdir", return_value=str(self.base)):
            with self.assertRaises(OSError), reset.mutation_lock():
                pass

    def archive(self, entries):
        archive = self.base / "installer.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            for name, data, symlink in entries:
                info = zipfile.ZipInfo(name)
                info.external_attr = ((stat.S_IFLNK | 0o777) if symlink else (stat.S_IFREG | 0o644)) << 16
                bundle.writestr(info, data)
        return archive

    def test_archive_rejects_traversal_absolute_and_link_escape(self):
        fixtures = [
            [("../escape", "x", False)], [("/absolute", "x", False)],
            [("App/link", "../../escape", True)],
            [("App/link", "/tmp/escape", True)],
            [("App/link", "internal", True), ("App/link/file", "x", False)],
            [("App/a", "b", True), ("App/b", "a", True)],
        ]
        for entries in fixtures:
            with self.subTest(entries=entries), self.assertRaises(reset.ResetError):
                reset.validate_zip(self.archive(entries))

    def test_archive_accepts_internal_framework_links(self):
        reset.validate_zip(self.archive([
            ("App/F.framework/Versions/A/Framework", "binary", False),
            ("App/F.framework/Versions/Current", "A", True),
            ("App/F.framework/Framework", "Versions/Current/Framework", True),
        ]))

    def test_invalid_archive(self):
        archive = self.base / "not-a-zip"
        archive.write_text("an error page")
        with self.assertRaises(zipfile.BadZipFile):
            reset.validate_zip(archive)

    def test_missing_bundle_executable_blocks_signature_commands(self):
        self.bundle(executable=False)
        with patch.object(reset, "run", side_effect=AssertionError("Should not assess")):
            with self.assertRaisesRegex(reset.ResetError, "Missing"):
                reset.verify_bundle(self.stage, repair_executable=True)

    def test_permission_repair_and_pinned_signature(self):
        self.bundle(mode=0o600)
        with patch.object(reset, "run", side_effect=self.fake_run):
            with self.assertRaisesRegex(reset.ResetError, "not executable"):
                reset.verify_bundle(self.stage)
            reset.verify_bundle(self.stage, repair_executable=True)
        self.assertTrue(os.access(self.stage / "Contents/MacOS/Battle.net", os.X_OK))
        requirement_index = self.calls[0].index("--test-requirement")
        self.assertEqual(self.calls[0][requirement_index + 1], "=" + reset.BLIZZARD_REQUIREMENT)
        self.assertEqual(self.calls[1][0], "/usr/sbin/spctl")

    def test_permission_repair_does_not_bypass_signature_failure(self):
        self.bundle(mode=0o600)
        with patch.object(reset, "run", side_effect=reset.ResetError("wrong publisher")):
            with self.assertRaisesRegex(reset.ResetError, "wrong publisher"):
                reset.verify_bundle(self.stage, repair_executable=True)

    def test_staging_download_failure_removes_temp_stage(self):
        stage = self.base / "failed-stage"
        stage.mkdir()
        with patch.object(reset.tempfile, "mkdtemp", return_value=str(stage)), \
             patch.object(reset, "run", side_effect=reset.ResetError("download failed")):
            with self.assertRaisesRegex(reset.ResetError, "download failed"):
                reset.prepare_installer()
        self.assertFalse(stage.exists())
        self.assertTrue(self.wow.exists())

    def test_verify_pending_success_and_wow_still_present(self):
        launcher = reset.Target(self.home / "Applications/Battle.net.app", "launcher", False)
        with self.assertRaisesRegex(reset.ResetError, "WoW is still present"):
            reset.verify_installation([self.target, launcher])
        shutil.rmtree(self.wow)
        with self.assertRaisesRegex(reset.ResetError, "pending"):
            reset.verify_installation([self.target, launcher])
        self.bundle(launcher.path)
        with patch.object(reset, "run", side_effect=self.fake_run):
            reset.verify_installation([self.target, launcher])
        self.assertIn("Verified:", self.output.getvalue())
        self.assertFalse(any("/bin/rm" in c for c in self.calls))

    def test_install_only_never_deletes(self):
        with patch.object(reset, "account_home", return_value=self.home), \
             patch.object(reset, "mutation_lock", return_value=nullcontext()), \
             patch.object(reset, "ensure_stopped"), \
             patch.object(reset, "prepare_installer", return_value=self.stage), \
             patch.object(reset, "run", side_effect=self.fake_run):
            self.assertEqual(reset.main(["--install-only"]), 0)
        self.assertTrue(self.wow.exists())
        self.assertEqual(self.calls, [["/usr/bin/open", str(self.stage)]])

    def test_confirmation_rejected_and_nontty(self):
        with patch.object(reset, "account_home", return_value=self.home), \
             patch.object(reset, "reset", side_effect=AssertionError("Must not delete")):
            with patch.object(reset.sys.stdin, "isatty", return_value=False):
                self.assertEqual(reset.main(["--apply"]), 1)
            with patch.object(reset.sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="no"):
                self.assertEqual(reset.main(["--apply"]), 1)
        self.assertTrue(self.wow.exists())

    def test_explicit_yes_reaches_reset(self):
        with patch.object(reset, "account_home", return_value=self.home), patch.object(reset, "reset") as apply:
            self.assertEqual(reset.main(["--apply", "--yes"]), 0)
            apply.assert_called_once()

    def test_invalid_cli_combinations(self):
        for args in (["--yes"], ["--apply", "--dry-run"], ["--root", "/tmp"], ["--verify", "--install-only"]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                reset.parse_args(args)
            self.assertEqual(exc.exception.code, 2)

    def test_non_macos_and_root_rejected(self):
        with patch.object(reset.platform, "system", return_value="Linux"):
            with self.assertRaisesRegex(reset.ResetError, "macOS"):
                reset.account_home()
        with patch.object(reset.platform, "system", return_value="Darwin"), patch.object(reset.os, "getuid", return_value=0):
            with self.assertRaisesRegex(reset.ResetError, "normal account"):
                reset.account_home()

    def test_permission_error_is_not_absence(self):
        with patch.object(Path, "lstat", side_effect=PermissionError("blocked")):
            with self.assertRaises(PermissionError):
                reset.exists(self.wow)


if __name__ == "__main__":
    unittest.main()
