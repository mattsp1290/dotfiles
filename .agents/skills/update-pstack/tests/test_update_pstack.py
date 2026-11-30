import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/update_pstack.py"
SPEC = importlib.util.spec_from_file_location("update_pstack", SCRIPT)
u = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = u
SPEC.loader.exec_module(u)


def run_git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL).decode().strip()


def skill(name):
    return f"---\nname: {name}\ndescription: Fixture skill.\n---\n\n# {name}\n".encode()


class Fixture:
    def __init__(self, root):
        root = root.resolve()
        self.root = root
        self.source = root / "upstream"
        self.owner = root / "dotfiles"
        self.home = root / "home"
        self.source.mkdir()
        self.owner.mkdir()
        self.home.mkdir()
        run_git(self.source, "init", "-b", "main")
        run_git(self.source, "config", "user.name", "Fixture")
        run_git(self.source, "config", "user.email", "fixture@example.invalid")
        run_git(self.owner, "init", "-b", "main")
        self.write(".cursor-plugin/plugin.json", json.dumps({"name": "pstack", "version": "1.0", "license": "MIT"}).encode())
        self.write("plugin.json", json.dumps({"name": "pstack", "version": "1.0"}).encode())
        self.write("skills/alpha/SKILL.md", skill("alpha"))
        self.write("notes.txt", b"first\nsecond\nthird\nfourth\nfifth\n")
        self.write("asset.bin", b"\0\xff\x80")
        self.write("LICENSE", b"MIT fixture\n")
        self.commit()
        (self.owner / ".agents/pstack").mkdir(parents=True)
        (self.owner / ".agents/skills").mkdir()
        (self.owner / ".agents/rules").mkdir()
        (self.owner / ".agents/rules/pstack-models.md").write_text("code: local-model\n")
        (self.owner / ".agents/pstack.local.md").write_text("Keep local code model.\n")
        for path in (self.source / "pstack").rglob("*"):
            target = self.owner / ".agents/pstack" / path.relative_to(self.source / "pstack")
            if path.is_dir():
                target.mkdir(exist_ok=True)
            else:
                shutil.copy2(path, target)
        self.initial_manifest = self.manifest()
        (self.owner / ".agents/pstack.upstream.json").write_text(json.dumps(self.initial_manifest, indent=2) + "\n")
        (self.owner / ".agents/skills/alpha").symlink_to("../pstack/skills/alpha")
        (self.home / ".agents").mkdir()
        (self.home / ".agents/pstack").symlink_to(self.owner / ".agents/pstack")
        for directory in [self.home / ".agents/skills", self.home / ".claude/skills", self.home / ".codex/skills"]:
            directory.mkdir(parents=True)
            (directory / "alpha").symlink_to(self.owner / ".agents/skills/alpha")
        self.count = 0

    @property
    def live(self):
        return self.owner / ".agents/pstack"

    def write(self, name, data, mode=0o644):
        path = self.source / "pstack" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)

    def commit(self):
        run_git(self.source, "add", ".")
        run_git(self.source, "commit", "-qm", "fixture")
        return run_git(self.source, "rev-parse", "HEAD")

    def manifest(self):
        files = {}
        raw = subprocess.check_output(["git", "-C", str(self.source), "ls-tree", "-r", "-z", "HEAD:pstack"])
        for entry in raw.split(b"\0"):
            if entry:
                header, name = entry.split(b"\t")
                mode, _, blob = header.decode().split()
                data = subprocess.check_output(["git", "-C", str(self.source), "cat-file", "blob", blob])
                files[name.decode()] = {"sha256": hashlib.sha256(data).hexdigest(), "mode": mode, "git_blob": blob}
        core = sorted(name.split("/")[1] for name in files if name.startswith("skills/") and name.count("/") == 2 and name.endswith("/SKILL.md"))
        return {"repository": u.REPOSITORY, "revision": run_git(self.source, "rev-parse", "HEAD"), "subdirectory": "pstack", "git_tree": run_git(self.source, "rev-parse", "HEAD:pstack"), "version": json.loads((self.source / "pstack/plugin.json").read_text())["version"], "license": "MIT", "imported_files": len(files), "core_skills": core, "dormant_automation_skills": sum(name.startswith("automations/") and name.endswith("/SKILL.md") for name in files), "files": files, "discovery_aliases": {name: "skills/" + name for name in core}, "codex_skill_namespace": "pstack:"}

    def prepare(self):
        self.count += 1
        return u.Session.prepare(self.owner, self.home / f".local/state/update-pstack/sessions/test-{self.count}", home=self.home, source=self.source)


def record(session, **fields):
    state = session.status()
    return {key: state[key] for key in ["session_id", "input_digest", "staged_digest"]} | fields


def complete(session):
    return session.review(record(session, reviewed_paths=session.changed_paths(), conflicts=[], complete=True))


def choose(session, conflict, choice, **fields):
    return session.resolve(record(session, decisions=[{"id": conflict["id"], "choice": choice, "answer": "Fixture user chose " + choice, **fields}]))


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pstack-test-")
        self.addCleanup(self.temp.cleanup)
        self.f = Fixture(Path(self.temp.name))

    def test_clean_update_bytes_modes_deletions_and_links(self):
        f = self.f
        f.write("asset.bin", b"\x00new\xff")
        f.write("run.sh", b"#!/bin/sh\nexit 0\n", 0o755)
        f.write("skills/beta/SKILL.md", skill("beta"))
        f.write("automations/dormant/SKILL.md", skill("dormant"))
        (f.source / "pstack/notes.txt").unlink()
        revision = f.commit()
        session = f.prepare()
        self.assertEqual((f.live / "asset.bin").read_bytes(), b"\0\xff\x80")
        self.assertFalse(session.status()["pending_conflicts"])
        complete(session)
        session.apply()
        self.assertEqual((f.live / "asset.bin").read_bytes(), b"\x00new\xff")
        self.assertEqual((f.live / "run.sh").stat().st_mode & 0o777, 0o755)
        self.assertFalse((f.live / "notes.txt").exists())
        self.assertEqual(os.readlink(f.owner / ".agents/skills/beta"), "../pstack/skills/beta")
        self.assertEqual((f.home / ".agents/skills/beta").resolve(), f.live / "skills/beta")
        self.assertFalse((f.home / ".agents/skills/dormant").exists())
        self.assertEqual(json.loads((f.owner / ".agents/pstack.upstream.json").read_text())["revision"], revision)

    def test_independent_content_and_mode_changes_merge(self):
        f = self.f
        (f.live / "notes.txt").write_bytes(b"local\nsecond\nthird\nfourth\nfifth\n")
        f.write("notes.txt", b"first\nsecond\nthird\nfourth\nupstream\n", 0o755)
        f.commit()
        session = f.prepare()
        self.assertFalse(session.status()["pending_conflicts"])
        complete(session)
        session.apply()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"local\nsecond\nthird\nfourth\nupstream\n")
        self.assertEqual((f.live / "notes.txt").stat().st_mode & 0o777, 0o755)

    def test_local_content_and_upstream_only_chmod(self):
        f = self.f
        (f.live / "notes.txt").write_bytes(b"local only\n")
        (f.source / "pstack/notes.txt").chmod(0o755)
        f.commit()
        session = f.prepare()
        self.assertFalse(session.status()["pending_conflicts"])
        complete(session)
        session.apply()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"local only\n")
        self.assertEqual((f.live / "notes.txt").stat().st_mode & 0o777, 0o755)

    def test_extras_generated_files_local_deletion_and_sentinel_survive(self):
        f = self.f
        dependency = f.live / "skills/alpha/node_modules/cache.bin"
        dependency.parent.mkdir(parents=True)
        dependency.write_bytes(b"generated")
        (f.live / "local.txt").write_bytes(b"local")
        (f.live / "notes.txt").unlink()
        sentinel = f.owner / "unrelated"
        sentinel.write_bytes(b"untouched")
        f.write("new.txt", b"new")
        f.commit()
        session = f.prepare()
        complete(session)
        session.apply()
        self.assertEqual(dependency.read_bytes(), b"generated")
        self.assertEqual((f.live / "local.txt").read_bytes(), b"local")
        self.assertFalse((f.live / "notes.txt").exists())
        self.assertEqual(sentinel.read_bytes(), b"untouched")

    def test_overlap_requires_answer_and_retained_choice_survives_next_update(self):
        f = self.f
        (f.live / "notes.txt").write_bytes(b"local choice\n")
        f.write("notes.txt", b"upstream choice\n")
        f.commit()
        session = f.prepare()
        pending = session.status()["pending_conflicts"]
        self.assertEqual(len(pending), 1)
        with self.assertRaises(u.UpdateError):
            session.apply()
        choose(session, pending[0], "local")
        complete(session)
        session.apply()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"local choice\n")
        manifest = json.loads((f.owner / ".agents/pstack.upstream.json").read_text())
        self.assertEqual(manifest["files"]["notes.txt"]["sha256"], hashlib.sha256(b"upstream choice\n").hexdigest())
        f.write("other.txt", b"later")
        f.commit()
        later = f.prepare()
        self.assertFalse(later.status()["pending_conflicts"])
        complete(later)
        later.apply()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"local choice\n")

    def test_binary_add_add_and_delete_modify_conflicts(self):
        f = self.f
        (f.live / "asset.bin").write_bytes(b"\0local")
        f.write("asset.bin", b"\0remote")
        (f.live / "extra.bin").write_bytes(b"local")
        f.write("extra.bin", b"remote")
        (f.live / "notes.txt").write_bytes(b"modified")
        (f.source / "pstack/notes.txt").unlink()
        f.commit()
        session = f.prepare()
        pending = session.status()["pending_conflicts"]
        self.assertEqual({p["paths"][0] for p in pending}, {"asset.bin", "extra.bin", "notes.txt"})
        for path in ["asset.bin", "extra.bin", "notes.txt"]:
            current = next(p for p in session.status()["pending_conflicts"] if p["paths"] == [path])
            choose(session, current, "upstream")
        complete(session)
        session.apply()
        self.assertEqual((f.live / "asset.bin").read_bytes(), b"\0remote")
        self.assertEqual((f.live / "extra.bin").read_bytes(), b"remote")
        self.assertFalse((f.live / "notes.txt").exists())

    def test_conflicting_permissions_stay_pending(self):
        f = self.f
        (f.live / "notes.txt").chmod(0o600)
        (f.source / "pstack/notes.txt").chmod(0o755)
        f.commit()
        session = f.prepare()
        self.assertEqual(session.status()["pending_conflicts"][0]["paths"], ["notes.txt"])

    def test_structural_obstruction_preserved_and_bounded_repair(self):
        f = self.f
        (f.live / "folder").write_bytes(b"local obstruction")
        f.write("folder/new.txt", b"upstream")
        f.commit()
        session = f.prepare()
        conflict = session.status()["pending_conflicts"][0]
        self.assertEqual(conflict["kind"], "structural")
        choose(session, conflict, "local")
        complete(session)
        session.apply()
        self.assertEqual((f.live / "folder").read_bytes(), b"local obstruction")
        self.assertFalse((f.live / "folder/new.txt").exists())
        replay = f.prepare()
        self.assertFalse(replay.status()["pending_conflicts"])
        self.assertFalse(replay.changed_paths())

    def test_nonempty_directory_replacement_never_deletes_descendants(self):
        f = self.f
        (f.live / "obstacle").mkdir()
        (f.live / "obstacle/precious").write_bytes(b"keep")
        f.write("obstacle", b"upstream")
        f.commit()
        session = f.prepare()
        conflict = session.status()["pending_conflicts"][0]
        with self.assertRaises(u.UpdateError):
            choose(session, conflict, "upstream")
        self.assertEqual((f.live / "obstacle/precious").read_bytes(), b"keep")
        self.assertTrue(session.status()["pending_conflicts"])
        choose(session, session.status()["pending_conflicts"][0], "local")
        complete(session)
        session.apply()
        self.assertFalse(f.prepare().status()["pending_conflicts"])

    def test_structural_group_preserves_unchanged_descendants_after_relocation(self):
        f = self.f
        f.write("folder/stable.txt", b"stable")
        f.write("folder/change.txt", b"before")
        f.commit()
        initial = f.prepare()
        complete(initial)
        initial.apply()
        shutil.rmtree(f.live / "folder")
        (f.live / "folder").write_bytes(b"local obstruction")
        f.write("folder/change.txt", b"changed upstream")
        f.commit()
        session = f.prepare()
        pending = session.status()["pending_conflicts"]
        self.assertEqual(len(pending), 1)
        self.assertIn("folder/stable.txt", pending[0]["paths"])
        with self.assertRaisesRegex(u.UpdateError, "Relocate structural obstructions"):
            choose(session, pending[0], "upstream")
        self.assertEqual((f.live / "folder").read_bytes(), b"local obstruction")
        (f.live / "folder").rename(f.owner / "saved-obstruction")
        (f.live / "folder").mkdir()
        (f.live / "folder/stable.txt").write_bytes(b"stable")
        (f.live / "folder/change.txt").write_bytes(b"before")
        repaired = f.prepare()
        self.assertFalse(repaired.status()["pending_conflicts"])
        complete(repaired)
        repaired.apply()
        self.assertEqual((f.live / "folder/stable.txt").read_bytes(), b"stable")
        self.assertEqual((f.live / "folder/change.txt").read_bytes(), b"changed upstream")
        self.assertEqual((f.owner / "saved-obstruction").read_bytes(), b"local obstruction")

    def test_semantic_registration_combined_resolution_and_review_binding(self):
        f = self.f
        f.write("notes.txt", b"Use upstream-model.\n")
        f.commit()
        session = f.prepare()
        declaration = {"paths": ["notes.txt"], "message": "Upstream model contradicts the selected local model.", "evidence": [{"path": ".agents/rules/pstack-models.md", "sha256": hashlib.sha256(b"code: local-model\n").hexdigest()}]}
        session.review(record(session, reviewed_paths=session.changed_paths(), complete=False, conflicts=[declaration]))
        with self.assertRaises(u.UpdateError):
            session.apply()
        combined = session.directory / "combined.txt"
        combined.write_bytes(b"Use local-model with upstream workflow.\n")
        choose(session, session.status()["pending_conflicts"][0], "combined", files={"notes.txt": {"file": "combined.txt", "mode": "100644"}})
        self.assertFalse(session.status()["review_complete"])
        with self.assertRaises(u.UpdateError):
            session.apply()
        complete(session)
        session.apply()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"Use local-model with upstream workflow.\n")

    def test_stale_inputs_links_rules_and_manifest_reject_apply(self):
        for changed in ["file", "link", "rule", "manifest", "extra"]:
            with self.subTest(changed=changed), tempfile.TemporaryDirectory(prefix="stale-") as temporary:
                f = Fixture(Path(temporary))
                f.write("new.txt", b"new")
                f.commit()
                session = f.prepare()
                complete(session)
                if changed == "file":
                    (f.live / "notes.txt").write_bytes(b"late edit")
                elif changed == "link":
                    path = f.home / ".agents/skills/alpha"
                    path.unlink()
                    path.symlink_to("elsewhere")
                elif changed == "rule":
                    (f.owner / ".agents/rules/pstack-models.md").write_text("changed")
                elif changed == "manifest":
                    (f.owner / ".agents/pstack.upstream.json").write_text("{}")
                else:
                    (f.live / "extra").write_text("new extra")
                with self.assertRaises(u.UpdateError):
                    session.apply()
                self.assertFalse((f.live / "new.txt").exists())

    def test_unknown_duplicate_and_stale_decisions_rejected(self):
        f = self.f
        (f.live / "notes.txt").write_bytes(b"local")
        f.write("notes.txt", b"remote")
        f.commit()
        session = f.prepare()
        conflict = session.status()["pending_conflicts"][0]
        answer = {"id": conflict["id"], "choice": "local", "answer": "keep it"}
        for decisions in [[answer, answer], [answer | {"id": "unknown"}]]:
            with self.assertRaises(u.UpdateError):
                session.resolve(record(session, decisions=decisions))
        with self.assertRaises(u.UpdateError):
            session.resolve(record(session, decisions=[answer]) | {"staged_digest": "stale"})
        with self.assertRaises(u.UpdateError):
            session.review(record(session, reviewed_paths=[], complete=True, conflicts=[]))
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"local")

    def test_suppressed_source_alias_survives_session_cleanup(self):
        f = self.f
        foreign = f.owner / ".agents/skills/beta"
        foreign.mkdir()
        (foreign / "precious").write_bytes(b"mine")
        f.write("skills/beta/SKILL.md", skill("beta"))
        f.commit()
        session = f.prepare()
        conflict = session.status()["pending_conflicts"][0]
        self.assertEqual(conflict["kind"], "discovery")
        choose(session, conflict, "local")
        complete(session)
        session.apply()
        shutil.rmtree(session.directory)
        repeated = f.prepare()
        self.assertFalse(repeated.status()["pending_conflicts"])
        self.assertEqual((foreign / "precious").read_bytes(), b"mine")
        complete(repeated)
        repeated.apply()
        (foreign / "precious").write_bytes(b"new local evidence")
        changed = f.prepare()
        self.assertTrue(changed.status()["pending_conflicts"])

    def test_foreign_installed_link_choice_persists(self):
        f = self.f
        path = f.home / ".codex/skills/alpha"
        path.unlink()
        path.symlink_to("foreign")
        f.write("skills/alpha/SKILL.md", skill("alpha") + b"New upstream instructions.\n")
        f.commit()
        session = f.prepare()
        choose(session, session.status()["pending_conflicts"][0], "local")
        complete(session)
        session.apply()
        self.assertEqual(os.readlink(path), "foreign")
        shutil.rmtree(session.directory)
        repeated = f.prepare()
        self.assertFalse(repeated.status()["pending_conflicts"])

    def test_retained_removed_skill_alias_remains_owned_after_cleanup(self):
        f = self.f
        (f.live / "skills/alpha/SKILL.md").write_bytes(skill("alpha") + b"Local custom instructions.\n")
        (f.source / "pstack/skills/alpha/SKILL.md").unlink()
        f.commit()
        session = f.prepare()
        choose(session, session.status()["pending_conflicts"][0], "local")
        complete(session)
        session.apply()
        self.assertTrue((f.owner / ".agents/skills/alpha").is_symlink())
        shutil.rmtree(session.directory)
        repeated = f.prepare()
        self.assertFalse(repeated.status()["pending_conflicts"])
        complete(repeated)
        repeated.apply()
        self.assertEqual((f.home / ".agents/skills/alpha").resolve(), f.live / "skills/alpha")

    def test_removed_skill_retires_owned_source_and_installed_links(self):
        f = self.f
        (f.source / "pstack/skills/alpha/SKILL.md").unlink()
        f.commit()
        session = f.prepare()
        complete(session)
        session.apply()
        self.assertFalse(os.path.lexists(f.owner / ".agents/skills/alpha"))
        self.assertFalse(os.path.lexists(f.home / ".agents/skills/alpha"))
        session.rollback()
        self.assertEqual((f.home / ".agents/skills/alpha").resolve(), f.live / "skills/alpha")

    def test_same_directory_discovery_deduplicates_and_rolls_back(self):
        f = self.f
        shutil.rmtree(f.home / ".agents")
        (f.home / ".agents").symlink_to(f.owner / ".agents")
        shutil.rmtree(f.home / ".claude/skills")
        (f.home / ".claude/skills").symlink_to(f.owner / ".agents/skills")
        f.write("skills/beta/SKILL.md", skill("beta"))
        f.commit()
        session = f.prepare()
        self.assertFalse(session.directory.is_relative_to(f.owner))
        complete(session)
        session.apply()
        self.assertEqual(os.readlink(f.owner / ".agents/skills/beta"), "../pstack/skills/beta")
        self.assertEqual((f.home / ".agents/skills/beta").resolve(), f.live / "skills/beta")
        session.rollback()
        self.assertFalse(os.path.lexists(f.owner / ".agents/skills/beta"))
        self.assertEqual(os.readlink(f.owner / ".agents/skills/alpha"), "../pstack/skills/alpha")

    def test_crash_boundaries_recover_without_losing_files(self):
        for event in ["journal_saved", "marker_saved", "before_write", "after_write", "completed"]:
            with self.subTest(event=event), tempfile.TemporaryDirectory(prefix="crash-") as temporary:
                f = Fixture(Path(temporary))
                original = (f.owner / ".agents/pstack.upstream.json").read_bytes()
                f.write("new/deep/file.bin", b"\0new")
                f.write("notes.txt", b"new notes")
                f.write("skills/beta/SKILL.md", skill("beta"))
                f.commit()
                session = f.prepare()
                complete(session)
                def crash(point, index, operation):
                    if point == event:
                        raise RuntimeError("simulated crash")
                with self.assertRaises(RuntimeError):
                    session.apply(fault=crash)
                recovered = u.Session.open(session.directory)
                recovered.rollback()
                recovered.rollback()
                self.assertEqual((f.live / "notes.txt").read_bytes(), b"first\nsecond\nthird\nfourth\nfifth\n")
                self.assertEqual((f.owner / ".agents/pstack.upstream.json").read_bytes(), original)
                self.assertFalse((f.live / "new").exists())
                self.assertFalse(os.path.lexists(f.home / ".agents/skills/beta"))

    def test_rollback_refuses_post_apply_edit_and_can_resume(self):
        f = self.f
        f.write("notes.txt", b"upstream")
        f.commit()
        session = f.prepare()
        complete(session)
        session.apply()
        (f.live / "notes.txt").write_bytes(b"later user edit")
        with self.assertRaises(u.UpdateError):
            session.rollback()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"later user edit")
        (f.live / "notes.txt").write_bytes(b"upstream")
        u.Session.open(session.directory).rollback()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"first\nsecond\nthird\nfourth\nfifth\n")

    def test_incomplete_journal_blocks_another_session_and_lock_blocks_writer(self):
        f = self.f
        f.write("new.txt", b"new")
        f.commit()
        session = f.prepare()
        complete(session)
        with u.lock(session.context.owner_state / "lock"):
            with self.assertRaises(u.BusyError):
                session.apply()
        def crash(point, index, operation):
            if point == "marker_saved":
                raise RuntimeError("crash")
        with self.assertRaises(RuntimeError):
            session.apply(fault=crash)
        with self.assertRaises(u.BusyError):
            f.prepare()
        session.rollback()
        self.assertEqual(f.prepare().status()["phase"], "prepared")

    def test_pinned_commit_applies_when_main_advances_and_noop_preserves_bytes(self):
        f = self.f
        f.write("notes.txt", b"prepared upstream")
        revision = f.commit()
        session = f.prepare()
        f.write("notes.txt", b"later upstream")
        f.commit()
        complete(session)
        session.apply()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"prepared upstream")
        self.assertEqual(json.loads((f.owner / ".agents/pstack.upstream.json").read_text())["revision"], revision)
        later = f.prepare()
        complete(later)
        later.apply()
        before = (f.owner / ".agents/pstack.upstream.json").read_bytes()
        repeated = f.prepare()
        self.assertFalse(repeated.changed_paths())
        complete(repeated)
        repeated.apply()
        self.assertEqual((f.owner / ".agents/pstack.upstream.json").read_bytes(), before)

    def test_corrupt_manifest_and_unavailable_base_stop_before_live_write(self):
        for kind in ["hash", "tree", "revision"]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(prefix="bad-base-") as temporary:
                f = Fixture(Path(temporary))
                path = f.owner / ".agents/pstack.upstream.json"
                data = json.loads(path.read_text())
                if kind == "hash":
                    data["files"]["notes.txt"]["sha256"] = "0" * 64
                elif kind == "tree":
                    data["git_tree"] = "0" * 40
                else:
                    data["revision"] = "0" * 40
                path.write_text(json.dumps(data))
                with self.assertRaises(u.UpdateError):
                    f.prepare()
                self.assertEqual((f.live / "notes.txt").read_bytes(), b"first\nsecond\nthird\nfourth\nfifth\n")

    def test_unsupported_upstream_symlink_and_descriptor_mismatch_fail(self):
        f = self.f
        (f.source / "pstack/link").symlink_to("notes.txt")
        f.commit()
        with self.assertRaises(u.UpdateError):
            f.prepare()
        (f.source / "pstack/link").unlink()
        f.write("plugin.json", b'{"name":"pstack","version":"different"}')
        f.commit()
        with self.assertRaises(u.UpdateError):
            f.prepare()

    def test_new_broken_reference_blocks_but_code_example_is_not_a_reference(self):
        f = self.f
        f.write("README.md", b"```md\n[example](not-a-file.md)\n```\n[real](LICENSE)\n")
        f.commit()
        session = f.prepare()
        complete(session)
        session.apply()
        f.write("README.md", b"[missing](missing.md)\n")
        f.commit()
        later = f.prepare()
        with self.assertRaises(u.UpdateError):
            complete(later)

    def test_session_checksum_and_combined_escape_rejected(self):
        f = self.f
        session = f.prepare()
        path = session.directory / "session.json"
        envelope = json.loads(path.read_text())
        envelope["document"]["phase"] = "applied"
        path.write_text(json.dumps(envelope))
        with self.assertRaises(u.UpdateError):
            u.Session.open(session.directory)
        with self.assertRaises(u.UpdateError):
            u.relative("../escape")

    def test_foreign_shared_root_rejected(self):
        f = self.f
        shutil.rmtree(f.home / ".agents")
        foreign = f.root / "foreign"
        foreign.mkdir()
        (foreign / "sentinel").write_bytes(b"keep")
        (f.home / ".agents").symlink_to(foreign)
        with self.assertRaises(u.UpdateError):
            f.prepare()
        self.assertEqual((foreign / "sentinel").read_bytes(), b"keep")


    def test_discovery_decision_stays_with_physical_root_when_roots_change(self):
        f = self.f
        shutil.rmtree(f.home / ".claude/skills")
        codex = f.home / ".codex/skills/alpha"
        codex.unlink()
        codex.symlink_to("foreign")
        session = f.prepare()
        choose(session, session.status()["pending_conflicts"][0], "local")
        complete(session)
        session.apply()
        claude = f.home / ".claude/skills"
        claude.mkdir()
        (claude / "alpha").symlink_to("foreign")
        later = f.prepare()
        conflicts = later.status()["pending_conflicts"]
        self.assertEqual(len(conflicts), 1)
        scope = conflicts[0]["target"]["scope"]
        self.assertEqual(later.context.roots[scope], claude)
        self.assertEqual(os.readlink(codex), "foreign")

    def test_equivalent_link_spelling_is_preserved_without_collision(self):
        f = self.f
        alias = f.root / "alternate-owner"
        alias.symlink_to(f.owner)
        path = f.home / ".codex/skills/alpha"
        path.unlink()
        target = str(alias / ".agents/skills/alpha")
        path.symlink_to(target)
        session = f.prepare()
        self.assertFalse(session.status()["pending_conflicts"])
        complete(session)
        session.apply()
        self.assertEqual(os.readlink(path), target)

    def test_foreign_parent_link_for_discovery_is_rejected(self):
        f = self.f
        original = f.home / ".codex"
        foreign = f.root / "foreign-codex"
        original.rename(foreign)
        original.symlink_to(foreign)
        with self.assertRaises(u.UpdateError):
            f.prepare()
        self.assertEqual(os.readlink(foreign / "skills/alpha"), str(f.owner / ".agents/skills/alpha"))

    def test_stale_session_objects_cannot_overwrite_new_conflicts_or_phase(self):
        f = self.f
        f.write("notes.txt", b"upstream")
        f.commit()
        first = f.prepare()
        second = u.Session.open(first.directory)
        stale_completion = record(second, reviewed_paths=second.changed_paths(), complete=True, conflicts=[])
        first.review(record(first, reviewed_paths=first.changed_paths(), complete=False, conflicts=[{"paths": ["notes.txt"], "message": "Keep our local workflow.", "evidence": []}]))
        with self.assertRaises(u.UpdateError):
            second.review(stale_completion)
        self.assertEqual(len(second.status()["pending_conflicts"]), 1)
        choose(first, first.status()["pending_conflicts"][0], "upstream")
        complete(first)
        first.apply()
        with self.assertRaises(u.UpdateError):
            second.review(stale_completion)
        self.assertEqual(second.status()["phase"], "applied")
        first.rollback()
        with self.assertRaises(u.BusyError):
            second.apply()
        self.assertEqual(second.status()["phase"], "rolled-back")

    def test_session_state_write_interruption_keeps_recovery_readable(self):
        for phase in ["applying", "applied"]:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory(prefix="state-crash-") as temporary:
                f = Fixture(Path(temporary))
                f.write("notes.txt", b"upstream")
                f.commit()
                session = f.prepare()
                complete(session)
                write = u.atomic_json
                def interrupt(path, value):
                    write(path, value)
                    if path.name == "session.json" and value.get("document", {}).get("phase") == phase:
                        raise RuntimeError("crash immediately after atomic session state replacement")
                with patch.object(u, "atomic_json", interrupt):
                    with self.assertRaises(RuntimeError):
                        session.apply()
                reopened = u.Session.open(session.directory)
                self.assertEqual(reopened.status()["phase"], phase)
                reopened.rollback()
                self.assertEqual((f.live / "notes.txt").read_bytes(), b"first\nsecond\nthird\nfourth\nfifth\n")

    def test_wrong_json_types_are_input_errors(self):
        session = self.f.prepare()
        for fields in [{"conflicts": 1}, {"conflicts": [None]}, {"conflicts": [{"evidence": 1}]}, {"complete": "yes"}]:
            with self.subTest(fields=fields), self.assertRaises(u.UpdateError):
                session.review(record(session, reviewed_paths=session.changed_paths(), **fields))
        with self.assertRaises(u.UpdateError):
            session.resolve(record(session, decisions=[None]))

    def test_durable_resolution_directory_or_symlink_is_not_missing_state(self):
        for kind in ["directory", "link"]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory(prefix="bad-state-") as temporary:
                f = Fixture(Path(temporary))
                context = u.Context.create(f.owner, f.home)
                context.owner_state.mkdir(parents=True)
                path = context.owner_state / "local-resolutions.json"
                if kind == "directory":
                    path.mkdir()
                else:
                    path.symlink_to(f.owner / ".agents/pstack.upstream.json")
                with self.assertRaises(u.UpdateError):
                    f.prepare()

    def test_case_colliding_upstream_paths_are_rejected(self):
        f = self.f
        blob = run_git(f.source, "rev-parse", "HEAD:pstack/notes.txt")
        run_git(f.source, "update-index", "--add", "--cacheinfo", f"100644,{blob},pstack/Notes.txt")
        run_git(f.source, "commit", "-qm", "case collision")
        with self.assertRaises(u.UpdateError):
            f.prepare()


    def test_case_colliding_upstream_directory_prefixes_are_rejected(self):
        f = self.f
        blob = run_git(f.source, "rev-parse", "HEAD:pstack/notes.txt")
        for path in ["pstack/Foo/one", "pstack/foo/two"]:
            run_git(f.source, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        run_git(f.source, "commit", "-qm", "case directory collision")
        with self.assertRaises(u.UpdateError):
            f.prepare()


    def test_crashes_at_manifest_discovery_and_durable_state_writes_recover(self):
        for scope in ["manifest", "source", "install:0", "state"]:
            with self.subTest(scope=scope), tempfile.TemporaryDirectory(prefix="scoped-crash-") as temporary:
                f = Fixture(Path(temporary))
                original = (f.owner / ".agents/pstack.upstream.json").read_bytes()
                foreign = f.home / ".codex/skills/alpha"
                foreign.unlink()
                foreign.symlink_to("foreign")
                f.write("skills/beta/SKILL.md", skill("beta"))
                f.commit()
                session = f.prepare()
                choose(session, session.status()["pending_conflicts"][0], "local")
                complete(session)
                def crash(point, index, operation):
                    if point == "after_write" and operation["target"]["scope"] == scope:
                        raise RuntimeError("crash after scoped write")
                with self.assertRaises(RuntimeError):
                    session.apply(fault=crash)
                recovered = u.Session.open(session.directory)
                recovered.rollback()
                self.assertEqual((f.owner / ".agents/pstack.upstream.json").read_bytes(), original)
                self.assertFalse(os.path.lexists(f.owner / ".agents/skills/beta"))
                self.assertFalse((f.live / "skills/beta").exists())
                self.assertFalse((recovered.context.owner_state / "local-resolutions.json").exists())
                self.assertEqual(os.readlink(foreign), "foreign")

    def test_rollback_preserves_recreated_original_parents_on_retry(self):
        for interrupted in [False, True]:
            with self.subTest(interrupted=interrupted):
                root = self.f.root / f"undo-parents-{interrupted}"
                root.mkdir()
                f = Fixture(root)
                name = "nested/deep/owned.txt"
                f.write(name, b"original owned file\n", 0o755)
                f.commit()
                initial = f.prepare()
                complete(initial)
                initial.apply()
                manifest = (f.owner / ".agents/pstack.upstream.json").read_bytes()
                (f.source / "pstack" / name).unlink()
                f.commit()
                session = f.prepare()
                complete(session)
                session.apply()
                (f.live / "nested/deep").rmdir()
                (f.live / "nested").rmdir()
                if interrupted:
                    def crash(point, index, operation):
                        if point == "rollback_write" and operation["target"] == {"scope": "plugin", "path": name}:
                            raise RuntimeError("rollback interrupted after restoring original parents")
                    with self.assertRaises(RuntimeError):
                        session.rollback(fault=crash)
                    self.assertTrue(u.Session.open(session.directory).status()["recovery_required"])
                recovered = u.Session.open(session.directory)
                recovered.rollback()
                self.assertEqual((f.live / name).read_bytes(), b"original owned file\n")
                self.assertEqual((f.live / name).stat().st_mode & 0o777, 0o755)
                self.assertEqual((f.owner / ".agents/pstack.upstream.json").read_bytes(), manifest)
                self.assertEqual(recovered.status()["phase"], "rolled-back")
                self.assertFalse(recovered.status()["recovery_required"])
                u.Session.open(session.directory).rollback()
                self.assertEqual((f.live / name).read_bytes(), b"original owned file\n")
                self.assertFalse(f.prepare().status()["pending_conflicts"])

    def test_rollback_interruption_converges_on_repeat(self):
        f = self.f
        f.write("notes.txt", b"new")
        f.write("skills/beta/SKILL.md", skill("beta"))
        f.commit()
        session = f.prepare()
        complete(session)
        session.apply()
        def crash(point, index, operation):
            raise RuntimeError("rollback interrupted")
        with self.assertRaises(RuntimeError):
            session.rollback(fault=crash)
        u.Session.open(session.directory).rollback()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"first\nsecond\nthird\nfourth\nfifth\n")
        self.assertFalse((f.live / "skills/beta").exists())

    def test_other_process_lock_blocks_apply(self):
        session = self.f.prepare()
        complete(session)
        code = "import fcntl,sys; f=open(sys.argv[1], 'a'); fcntl.flock(f, fcntl.LOCK_EX); print('locked',flush=True); sys.stdin.read()"
        child = subprocess.Popen([sys.executable, "-c", code, str(session.context.owner_state / "lock")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "locked")
            with self.assertRaises(u.BusyError):
                session.apply()
        finally:
            child.communicate("")
        session.apply()
        self.assertEqual(session.status()["phase"], "applied")

    def test_independent_owner_is_not_blocked_by_another_owner_lock(self):
        other_root = self.f.root / "second-fixture"
        other_root.mkdir()
        other = Fixture(other_root)
        other.write("notes.txt", b"independent")
        other.commit()
        session = other.prepare()
        complete(session)
        first = self.f.prepare()
        with u.lock(first.context.owner_state / "lock"):
            session.apply()
        self.assertEqual((other.live / "notes.txt").read_bytes(), b"independent")

    def test_descriptor_name_mismatch_is_rejected(self):
        f = self.f
        f.write("plugin.json", b'{"name":"foreign","version":"1.0"}')
        f.commit()
        with self.assertRaises(u.UpdateError):
            f.prepare()


    def test_identical_extra_requires_ownership_and_survives_later_deletion(self):
        f = self.f
        path = f.live / "custom-helper.txt"
        path.write_bytes(b"local helper\n")
        f.write("custom-helper.txt", b"local helper\n")
        f.commit()
        session = f.prepare()
        pending = session.status()["pending_conflicts"]
        self.assertEqual([(p["kind"], p["paths"]) for p in pending], [("ownership", ["custom-helper.txt"])])
        with self.assertRaises(u.UpdateError):
            session.apply()
        choose(session, pending[0], "local")
        complete(session)
        session.apply()
        shutil.rmtree(session.directory)
        replay = f.prepare()
        self.assertFalse(replay.status()["pending_conflicts"])
        self.assertFalse(replay.changed_paths())
        (f.source / "pstack/custom-helper.txt").unlink()
        f.commit()
        later = f.prepare()
        self.assertEqual(later.status()["pending_conflicts"][0]["kind"], "ownership")
        self.assertEqual(path.read_bytes(), b"local helper\n")
        choose(later, later.status()["pending_conflicts"][0], "local")
        complete(later)
        later.apply()
        self.assertEqual(path.read_bytes(), b"local helper\n")
        self.assertNotIn("custom-helper.txt", json.loads((f.owner / ".agents/pstack.upstream.json").read_text())["files"])
        self.assertFalse(f.prepare().status()["pending_conflicts"])

    def test_upstream_discovery_choice_cannot_replace_a_real_skill_directory(self):
        f = self.f
        local = f.owner / ".agents/skills/beta"
        local.mkdir()
        (local / "SKILL.md").write_bytes(skill("beta") + b"\nMy local beta.\n")
        (local / "precious.txt").write_bytes(b"my data")
        manifest = (f.owner / ".agents/pstack.upstream.json").read_bytes()
        f.write("skills/beta/SKILL.md", skill("beta"))
        f.commit()
        session = f.prepare()
        conflict = next(p for p in session.status()["pending_conflicts"] if p["kind"] == "discovery" and p["target"]["scope"] == "source")
        with self.assertRaisesRegex(u.UpdateError, "Relocate the real directory"):
            choose(session, conflict, "upstream")
        self.assertEqual((local / "precious.txt").read_bytes(), b"my data")
        self.assertEqual((f.owner / ".agents/pstack.upstream.json").read_bytes(), manifest)
        self.assertFalse((f.live / "skills/beta").exists())
        self.assertFalse((session.directory / "journal.json").exists())
        with self.assertRaises(u.UpdateError):
            session.apply()

    def test_identical_extra_upstream_choice_explicitly_adopts_ownership(self):
        f = self.f
        path = f.live / "custom-helper.txt"
        path.write_bytes(b"same")
        f.write("custom-helper.txt", b"same")
        f.commit()
        session = f.prepare()
        choose(session, session.status()["pending_conflicts"][0], "upstream")
        complete(session)
        session.apply()
        (f.source / "pstack/custom-helper.txt").unlink()
        f.commit()
        later = f.prepare()
        self.assertFalse(later.status()["pending_conflicts"])
        complete(later)
        later.apply()
        self.assertFalse(path.exists())

    def test_protected_file_decision_is_reconsidered_when_evidence_changes(self):
        f = self.f
        path = f.live / "custom-helper.txt"
        path.write_bytes(b"my helper")
        f.write("custom-helper.txt", b"my helper")
        f.commit()
        session = f.prepare()
        choose(session, session.status()["pending_conflicts"][0], "local")
        complete(session)
        session.apply()
        path.write_bytes(b"my edited helper")
        edited = f.prepare()
        self.assertEqual(edited.status()["pending_conflicts"][0]["kind"], "ownership")
        choose(edited, edited.status()["pending_conflicts"][0], "local")
        complete(edited)
        edited.apply()
        f.write("custom-helper.txt", b"new upstream helper")
        f.commit()
        later = f.prepare()
        self.assertEqual(later.status()["pending_conflicts"][0]["kind"], "ownership")
        choose(later, later.status()["pending_conflicts"][0], "upstream")
        complete(later)
        later.apply()
        self.assertEqual(path.read_bytes(), b"new upstream helper")
        self.assertFalse(f.prepare().status()["pending_conflicts"])

    def _crash_before_live_replace(self, session, destination):
        code = """
import importlib.util, os, pathlib, sys
spec = importlib.util.spec_from_file_location('crash_helper', sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
replace = module.os.replace
def terminate(source, target):
    if pathlib.Path(target) == pathlib.Path(sys.argv[3]):
        os._exit(89)
    return replace(source, target)
module.os.replace = terminate
module.Session.open(pathlib.Path(sys.argv[2])).apply()
"""
        child = subprocess.run([sys.executable, "-c", code, str(SCRIPT), str(session.directory), str(destination)], capture_output=True, text=True)
        self.assertEqual(child.returncode, 89, child.stdout + child.stderr)

    def test_process_death_before_file_replacement_cleans_owned_temporary(self):
        f = self.f
        f.write("new/deep/helper.txt", b"new helper")
        f.commit()
        session = f.prepare()
        complete(session)
        self._crash_before_live_replace(session, f.live / "new/deep/helper.txt")
        recovered = u.Session.open(session.directory)
        self.assertTrue(recovered.status()["recovery_required"])
        journal = u.read_json(session.directory / "journal.json")
        residue = [recovered.context.roots[t["target"]["scope"]] / t["target"]["path"] for t in journal["temporaries"]]
        self.assertEqual(sum(os.path.lexists(path) for path in residue), 1)
        recovered.rollback()
        self.assertFalse((f.live / "new").exists())
        self.assertFalse(recovered.status()["recovery_required"])
        self.assertFalse(any(os.path.lexists(path) for path in residue))
        f.prepare()

    def test_process_death_before_link_replacement_cleans_owned_temporary(self):
        f = self.f
        f.write("skills/beta/SKILL.md", skill("beta"))
        f.commit()
        session = f.prepare()
        complete(session)
        self._crash_before_live_replace(session, f.owner / ".agents/skills/beta")
        recovered = u.Session.open(session.directory)
        recovered.rollback()
        self.assertFalse(os.path.lexists(f.owner / ".agents/skills/beta"))
        self.assertFalse((f.live / "skills/beta").exists())
        self.assertFalse(any(p.name.startswith(".update-pstack-") for p in (f.owner / ".agents/skills").iterdir()))
        f.prepare()

    def test_process_death_during_file_write_cleans_only_expected_prefix(self):
        f = self.f
        f.write("new/deep/helper.txt", b"new helper content")
        f.commit()
        session = f.prepare()
        complete(session)
        code = """
import importlib.util, os, pathlib, sys
spec = importlib.util.spec_from_file_location('partial_helper', sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
write = module.atomic_bytes
def terminate(path, data, mode=0o600, *, temporary=None, created=None):
    if pathlib.Path(path) == pathlib.Path(sys.argv[3]):
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created(os.fstat(fd))
        os.write(fd, data[:4])
        os.fsync(fd)
        os._exit(90)
    return write(path, data, mode, temporary=temporary, created=created)
module.atomic_bytes = terminate
module.Session.open(pathlib.Path(sys.argv[2])).apply()
"""
        child = subprocess.run([sys.executable, "-c", code, str(SCRIPT), str(session.directory), str(f.live / "new/deep/helper.txt")], capture_output=True, text=True)
        self.assertEqual(child.returncode, 90, child.stdout + child.stderr)
        recovered = u.Session.open(session.directory)
        recovered.rollback()
        self.assertFalse((f.live / "new").exists())
        self.assertFalse(recovered.status()["recovery_required"])
        f.prepare()

    def test_recovery_preserves_altered_temporary_and_unrelated_files(self):
        f = self.f
        f.write("new/deep/helper.txt", b"new helper")
        f.commit()
        session = f.prepare()
        complete(session)
        self._crash_before_live_replace(session, f.live / "new/deep/helper.txt")
        recovered = u.Session.open(session.directory)
        journal = u.read_json(session.directory / "journal.json")
        entry = next(t for t in journal["temporaries"] if (recovered.context.roots[t["target"]["scope"]] / t["target"]["path"]).exists())
        residue = recovered.context.roots[entry["target"]["scope"]] / entry["target"]["path"]
        residue.write_bytes(b"edited after crash")
        sentinel = residue.parent / "user.txt"
        sentinel.write_bytes(b"unrelated")
        with self.assertRaisesRegex(u.UpdateError, "Temporary state diverged"):
            recovered.rollback()
        self.assertEqual(residue.read_bytes(), b"edited after crash")
        self.assertEqual(sentinel.read_bytes(), b"unrelated")
        self.assertTrue(recovered.status()["recovery_required"])
        residue.unlink()
        sentinel.unlink()
        recovered.rollback()
        f.prepare()

    def test_prepared_journal_rollback_cannot_undo_a_later_session(self):
        f = self.f
        f.write("notes.txt", b"new upstream")
        f.commit()
        first = f.prepare()
        complete(first)
        def crash(point, index, operation):
            if point == "journal_saved":
                raise RuntimeError("intent journal only")
        with self.assertRaises(RuntimeError):
            first.apply(fault=crash)
        self.assertEqual(u.Session.open(first.directory).status()["phase"], "prepared")
        second = f.prepare()
        complete(second)
        second.apply()
        original = (f.owner / ".agents/pstack.upstream.json").read_bytes()
        u.Session.open(first.directory).rollback()
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"new upstream")
        self.assertEqual((f.owner / ".agents/pstack.upstream.json").read_bytes(), original)
        f.prepare()

    def test_completed_rollback_marker_is_retired_after_publication_crash(self):
        f = self.f
        f.write("notes.txt", b"upstream")
        f.commit()
        session = f.prepare()
        complete(session)
        session.apply()
        write = u.atomic_json
        def interrupt(path, value):
            write(path, value)
            if path.name == "session.json" and value.get("document", {}).get("phase") == "rolled-back":
                raise RuntimeError("crash after final rollback state publication")
        with patch.object(u, "atomic_json", interrupt):
            with self.assertRaises(RuntimeError):
                session.rollback()
        reopened = u.Session.open(session.directory)
        self.assertEqual(reopened.status()["phase"], "rolled-back")
        self.assertTrue(reopened.status()["recovery_required"])
        (f.live / "notes.txt").write_bytes(b"edit after completed rollback")
        reopened.rollback()
        self.assertFalse(reopened.status()["recovery_required"])
        self.assertEqual((f.live / "notes.txt").read_bytes(), b"edit after completed rollback")
        f.prepare()


if __name__ == "__main__":
    unittest.main()
