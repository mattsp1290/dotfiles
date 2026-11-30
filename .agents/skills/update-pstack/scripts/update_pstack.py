#!/usr/bin/env python3
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit
import uuid

UPSTREAM = "https://github.com/cursor/plugins.git"
REPOSITORY = "https://github.com/cursor/plugins"
SCHEMA = 1
PHASES = {"prepared", "applying", "applied", "rolling-back", "rolled-back"}


class UpdateError(Exception):
    code = 2


class BusyError(UpdateError):
    code = 3


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encoded(value) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def identity(value) -> str:
    return digest(encoded(value))


def relative(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise UpdateError(f"Invalid relative path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in {"", ".", ".."} for p in value.split("/")) or any(ord(c) < 32 for c in value):
        raise UpdateError(f"Unsafe relative path: {value!r}")
    return value


def read_json(path: Path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise UpdateError(f"Duplicate JSON field: {key}")
            result[key] = value
        return result
    try:
        return json.loads(path.read_bytes(), object_pairs_hook=unique)
    except (ValueError, OSError) as error:
        raise UpdateError(f"Cannot read JSON {path}: {error}") from error


def fsync_directory(path: Path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_bytes(path: Path, data: bytes, mode=0o600, *, temporary=None, created=None):
    if temporary is None:
        fd, temporary = tempfile.mkstemp(prefix=".update-pstack-", dir=path.parent)
    else:
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as output:
            if created:
                created(os.fstat(output.fileno()))
            output.write(data)
            output.flush()
            os.fchmod(output.fileno(), mode)
            os.fsync(output.fileno())
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def atomic_json(path: Path, value):
    atomic_bytes(path, encoded(value))


def git(repository: Path, *arguments: str) -> bytes:
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    result = subprocess.run(["git", "-C", str(repository), *arguments], capture_output=True, env=environment)
    if result.returncode:
        raise UpdateError(f"Git {' '.join(arguments[:2])} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


@dataclass(frozen=True)
class Image:
    kind: str
    sha256: str | None = None
    mode: int | None = None
    link: str | None = None

    def record(self):
        return {key: value for key, value in asdict(self).items() if value is not None}

    @classmethod
    def parse(cls, record):
        if not isinstance(record, dict) or set(record) - {"kind", "sha256", "mode", "link"} or record.get("kind") not in {"absent", "file", "link", "directory", "other"}:
            raise UpdateError("Invalid filesystem image")
        if record["kind"] == "file" and (not re.fullmatch(r"[a-f0-9]{64}", record.get("sha256", "")) or type(record.get("mode")) is not int):
            raise UpdateError("Invalid file image")
        return cls(**record)


ABSENT = Image("absent")


def observe(path: Path, put=None) -> Image:
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return ABSENT
    mode = stat.S_IMODE(info.st_mode)
    if stat.S_ISLNK(info.st_mode):
        return Image("link", link=os.readlink(path))
    if stat.S_ISREG(info.st_mode):
        data = path.read_bytes()
        return Image("file", put(data) if put else digest(data), mode)
    if stat.S_ISDIR(info.st_mode):
        children = [(p.name, observe(p).record()) for p in sorted(path.iterdir())]
        return Image("directory", identity(children), mode)
    return Image("other", str(info.st_mode), mode)


def inventory(root: Path, put=None) -> dict[str, dict]:
    result = {}
    def walk(directory):
        for path in sorted(directory.iterdir()):
            name = path.relative_to(root).as_posix()
            image = observe(path, put)
            result[name] = image.record()
            if image.kind == "directory":
                walk(path)
    walk(root)
    return result


def no_symlink_parents(root: Path, path: str):
    current = root
    for part in PurePosixPath(relative(path)).parts[:-1]:
        current /= part
        state = observe(current)
        if state.kind not in {"directory", "absent"}:
            raise UpdateError(f"Unsafe parent {current}; relocate the obstruction and prepare again")


@contextmanager
def lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise BusyError(f"Another updater owns {path}") from error
        yield
    finally:
        os.close(fd)


def normalized_link(path: Path, target: str) -> Path:
    target_path = Path(target)
    if not target_path.is_absolute():
        target_path = path.parent / target_path
    return target_path.parent.resolve() / target_path.name


@dataclass(frozen=True)
class Context:
    owner: Path
    home: Path
    state_root: Path
    installed: tuple[Path, ...]

    @classmethod
    def create(cls, owner: Path, home: Path | None = None):
        owner = Path(owner).resolve()
        home = Path(home or Path.home()).resolve()
        if Path(git(owner, "rev-parse", "--show-toplevel").decode().strip()).resolve() != owner:
            raise UpdateError("--dotfiles-root must be the Git root")
        for name in [".agents", ".agents/pstack", ".agents/skills"]:
            path = owner / name
            if path.is_symlink() or not path.is_dir():
                raise UpdateError(f"Expected an owned directory: {path}")
        shared = home / ".agents"
        if shared.is_symlink() and shared.resolve() != owner / ".agents":
            raise UpdateError("The shared agent root belongs to another checkout")
        plugin_link = shared / "pstack"
        if os.path.lexists(plugin_link) and plugin_link.resolve() != owner / ".agents/pstack":
            raise UpdateError("Installed pstack belongs to another checkout")
        source = owner / ".agents/skills"
        installed = []
        for path in [shared / "skills", home / ".claude/skills", home / ".codex/skills"]:
            if not path.exists():
                if path == shared / "skills":
                    raise UpdateError("Shared skill discovery is missing; install the shared agent links first")
                continue
            resolved = path.resolve()
            if any((home / Path(*path.relative_to(home).parts[:index])).is_symlink() for index in range(1, len(path.relative_to(home).parts) + 1)) and resolved != source:
                raise UpdateError(f"Foreign discovery root: {path}")
            if not resolved.is_dir():
                raise UpdateError(f"Discovery root is not a directory: {path}")
            if resolved != source and resolved not in installed:
                installed.append(resolved)
        state = (home / ".local/state/update-pstack").resolve()
        if state.is_relative_to(owner):
            raise UpdateError("Runtime state must be outside the entire owner checkout")
        return cls(owner, home, state, tuple(installed))

    @property
    def owner_state(self):
        return self.state_root / "owners" / digest(str(self.owner).encode())

    @property
    def roots(self):
        roots = {"plugin": self.owner / ".agents/pstack", "source": self.owner / ".agents/skills", "manifest": self.owner / ".agents", "state": self.owner_state}
        roots.update({f"install:{i}": path for i, path in enumerate(self.installed)})
        return roots

    def target(self, scope, path):
        path = relative(path)
        if scope not in self.roots:
            raise UpdateError(f"Unknown target scope: {scope}")
        if scope == "manifest" and path != "pstack.upstream.json":
            raise UpdateError("Invalid manifest destination")
        if scope == "state" and path != "local-resolutions.json":
            raise UpdateError("Invalid local resolution destination")
        if scope in {"source", *[s for s in self.roots if s.startswith("install:")]} and "/" in path:
            raise UpdateError("Discovery destinations must be direct children")
        return self.roots[scope] / path

    def root_tokens(self):
        return {key: [str(path), path.stat().st_dev, path.stat().st_ino] for key, path in self.roots.items() if key != "state"}


def merge_image(base: Image, local: Image, upstream: Image, blobs: Path, put) -> Image | None:
    if local == base:
        return upstream
    if upstream == base or local == upstream:
        return local
    if {base.kind, local.kind, upstream.kind} != {"file"}:
        return None
    if local.mode == base.mode:
        mode = upstream.mode
    elif upstream.mode == base.mode or local.mode == upstream.mode:
        mode = local.mode
    else:
        return None
    if local.sha256 == base.sha256:
        return Image("file", upstream.sha256, mode)
    if upstream.sha256 == base.sha256 or local.sha256 == upstream.sha256:
        return Image("file", local.sha256, mode)
    data = [(blobs / image.sha256).read_bytes() for image in [local, base, upstream]]
    try:
        for raw in data:
            raw.decode("utf-8")
            if b"\0" in raw:
                return None
    except UnicodeDecodeError:
        return None
    with tempfile.TemporaryDirectory(prefix="merge-", dir=blobs.parent) as temporary:
        paths = []
        for index, raw in enumerate(data):
            path = Path(temporary) / str(index)
            path.write_bytes(raw)
            paths.append(str(path))
        result = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True)
        if result.returncode == 0:
            return Image("file", put(result.stdout), mode)
        if result.returncode > 127:
            raise UpdateError("Git merge-file could not run")
    return None


def upstream_snapshot(repository: Path, revision: str, put):
    commit = git(repository, "rev-parse", "--verify", revision + "^{commit}").decode().strip()
    tree = git(repository, "rev-parse", commit + ":pstack").decode().strip()
    files = {}
    folded = {}
    for entry in git(repository, "ls-tree", "-r", "-z", tree).split(b"\0"):
        if not entry:
            continue
        header, raw_path = entry.split(b"\t", 1)
        try:
            path = relative(raw_path.decode("utf-8"))
        except UnicodeDecodeError as error:
            raise UpdateError("Upstream has a non-UTF-8 path") from error
        mode, kind, blob = header.decode().split()
        if mode not in {"100644", "100755"} or kind != "blob":
            raise UpdateError(f"Unsupported upstream node {mode} {path}")
        for index in range(1, len(PurePosixPath(path).parts) + 1):
            prefix = "/".join(PurePosixPath(path).parts[:index])
            key = prefix.casefold()
            if key in folded and folded[key] != prefix:
                raise UpdateError(f"Case-colliding upstream path: {path}")
            folded[key] = prefix
        data = git(repository, "cat-file", "blob", blob)
        files[path] = {"sha256": put(data), "mode": mode, "git_blob": blob}
    def raw(name):
        if name not in files:
            raise UpdateError(f"Upstream is missing {name}")
        return git(repository, "cat-file", "blob", files[name]["git_blob"])
    try:
        descriptor = json.loads(raw(".cursor-plugin/plugin.json"))
        other = json.loads(raw("plugin.json"))
        if not isinstance(descriptor, dict) or not isinstance(other, dict) or not isinstance(descriptor.get("version"), str):
            raise UpdateError("Invalid upstream plugin descriptors")
        if descriptor["version"] != other["version"] or descriptor["name"] != "pstack" or other.get("name") != "pstack":
            raise UpdateError("Upstream plugin descriptors disagree")
    except (ValueError, KeyError) as error:
        raise UpdateError("Invalid upstream plugin descriptors") from error
    core = sorted(p.split("/")[1] for p in files if re.fullmatch(r"skills/[^/]+/SKILL\.md", p))
    manifest = {"repository": REPOSITORY, "revision": commit, "subdirectory": "pstack", "git_tree": tree, "version": descriptor["version"], "license": descriptor.get("license", "MIT"), "imported_files": len(files), "core_skills": core, "dormant_automation_skills": sum(p.startswith("automations/") and p.endswith("/SKILL.md") for p in files), "files": files, "discovery_aliases": {name: "skills/" + name for name in core}, "codex_skill_namespace": "pstack:"}
    images = {path: Image("file", record["sha256"], 0o755 if record["mode"] == "100755" else 0o644).record() for path, record in files.items()}
    return manifest, images


def markdown_links(data: bytes):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return []
    lines = []
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            current = marker.group(1)[0]
            fence = None if fence == current else current if fence is None else fence
            continue
        if fence is None and not line.startswith("    "):
            lines.append(re.sub(r"`+[^`]*`+", "", line))
    text = "\n".join(lines)
    links = []
    for match in re.finditer(r"!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+['\"][^\n]*?['\"])?\s*\)", text):
        value = match.group(1).strip("<>")
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or value.startswith(("#", "/", "~")):
            continue
        value = unquote(parsed.path)
        if not value or any(c in value for c in "{}<>*$"):
            continue
        links.append(value)
    return links


class Session:
    def __init__(self, directory: Path, data: dict):
        self.directory = directory
        self.data = data
        self.context = Context.create(Path(data["owner"]), Path(data["home"]))
        if directory.parent != self.context.state_root / "sessions":
            raise UpdateError("Session is not in the owner's external sessions directory")
        self.blobs = directory / "blobs"

    def put(self, raw: bytes):
        value = digest(raw)
        path = self.blobs / value
        if not path.exists():
            atomic_bytes(path, raw)
        return value

    def bytes(self, image):
        image = Image.parse(image) if isinstance(image, dict) else image
        if image.kind != "file":
            raise UpdateError("Expected a regular snapshot file")
        path = self.blobs / image.sha256
        raw = path.read_bytes()
        if digest(raw) != image.sha256:
            raise UpdateError(f"Corrupt snapshot blob {image.sha256}")
        return raw

    def save(self):
        atomic_json(self.directory / "session.json", {"document": self.data, "sha256": digest(encoded(self.data))})

    def _reload(self):
        fresh = Session.open(self.directory)
        self.data = fresh.data
        self.context = fresh.context

    @classmethod
    def open(cls, directory: Path):
        directory = Path(directory).resolve()
        path = directory / "session.json"
        envelope = read_json(path)
        if not isinstance(envelope, dict) or set(envelope) != {"document", "sha256"} or not isinstance(envelope["document"], dict) or digest(encoded(envelope["document"])) != envelope["sha256"]:
            raise UpdateError("Session was edited outside the helper or its envelope is corrupt")
        data = envelope["document"]
        if data.get("schema_version") != SCHEMA or data.get("phase") not in PHASES:
            raise UpdateError("Unsupported session schema or phase")
        return cls(directory, data)

    @classmethod
    def prepare(cls, owner: Path, directory: Path, *, home: Path | None = None, source: Path | None = None):
        context = Context.create(Path(owner), home)
        directory = Path(directory).resolve()
        if directory.parent != context.state_root / "sessions" or directory.is_relative_to(context.owner):
            raise UpdateError("Use a fresh direct child of the external state sessions directory")
        context.owner_state.mkdir(parents=True, exist_ok=True, mode=0o700)
        context.state_root.chmod(0o700)
        directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with lock(context.owner_state / "lock"):
            if (context.owner_state / "active-session.json").exists():
                raise BusyError("An incomplete update requires recovery before preparation")
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError as error:
            raise UpdateError("Session already exists; choose a new session directory") from error
        (directory / "blobs").mkdir(mode=0o700)
        session = cls(directory, {"schema_version": SCHEMA, "session_id": uuid.uuid4().hex, "owner": str(context.owner), "home": str(context.home), "phase": "prepared"})
        manifest_path = context.owner / ".agents/pstack.upstream.json"
        manifest_image = observe(manifest_path, session.put)
        old = read_json(manifest_path)
        if not isinstance(old, dict) or old.get("repository") != REPOSITORY or old.get("subdirectory") != "pstack" or not isinstance(old.get("revision"), str) or not re.fullmatch(r"[0-9a-f]{40,64}", old["revision"]):
            raise UpdateError("Unexpected upstream manifest identity")
        repository = directory / "upstream.git"
        repository.mkdir(mode=0o700)
        git(repository, "init", "--bare", "--quiet")
        upstream = str(source) if source is not None else UPSTREAM
        git(repository, "fetch", "--quiet", "--depth=1", upstream, "refs/heads/main")
        revision = git(repository, "rev-parse", "FETCH_HEAD").decode().strip()
        target_manifest, target = upstream_snapshot(repository, revision, session.put)
        try:
            git(repository, "cat-file", "-e", old["revision"] + "^{commit}")
        except UpdateError:
            git(repository, "fetch", "--quiet", "--depth=1", upstream, old["revision"])
        base_manifest, base = upstream_snapshot(repository, old["revision"], session.put)
        if old != base_manifest:
            raise UpdateError("Recorded upstream manifest does not match the pristine base; repair metadata before updating")
        local = inventory(context.owner / ".agents/pstack", session.put)
        resolution_path = context.owner_state / "local-resolutions.json"
        resolution_image = observe(resolution_path, session.put)
        if resolution_image.kind not in {"file", "absent"}:
            raise UpdateError("Durable local resolutions must be a regular file or absent")
        resolutions = read_json(resolution_path) if resolution_image.kind == "file" else {"schema_version": SCHEMA, "owner": str(context.owner), "suppressed": {}, "retained": {}}
        if not isinstance(resolutions, dict) or resolutions.get("schema_version") != SCHEMA or resolutions.get("owner") != str(context.owner) or not isinstance(resolutions.get("suppressed"), dict) or not isinstance(resolutions.get("retained"), dict) or not isinstance(resolutions.get("protected", {}), dict):
            raise UpdateError("Invalid durable local resolutions; preserve and repair the state document")
        for path, evidence in resolutions.get("protected", {}).items():
            relative(path)
            if not isinstance(evidence, dict) or set(evidence) != {"local", "upstream"}:
                raise UpdateError("Invalid protected local-file ownership record")
            Image.parse(evidence["local"])
            Image.parse(evidence["upstream"])
        scopes = {scope: {p.name: observe(p, session.put).record() for p in path.iterdir()} for scope, path in context.roots.items() if scope == "source" or scope.startswith("install:")}
        evidence = {}
        for name in [".agents/pstack.local.md", ".agents/rules/pstack-models.md"]:
            evidence[name] = observe(context.owner / name, session.put).record()
        session.data.update({"base": base_manifest, "target": target_manifest, "base_files": base, "upstream_files": target, "local_files": local, "candidate": dict(local), "manifest_before": manifest_image.record(), "resolutions_before": resolution_image.record(), "resolutions": resolutions, "discovery_before": scopes, "evidence": evidence, "root_tokens": context.root_tokens(), "conflicts": {}, "answers": {}, "review": None, "warnings": []})
        session.data["input_digest"] = identity({key: session.data[key] for key in ["base", "target", "local_files", "manifest_before", "resolutions_before", "discovery_before", "evidence", "root_tokens"]})
        session._merge()
        session._discovery()
        session._materialize()
        with lock(context.owner_state / "lock"):
            if (context.owner_state / "active-session.json").exists():
                raise BusyError("Another update started during preparation")
            session._check_inputs()
            session.save()
        return session

    def _merge(self):
        base, local, target = [self.data[key] for key in ["base_files", "local_files", "upstream_files"]]
        protected = self.data["resolutions"].get("protected", {})
        covered = set()
        for path in sorted(set(base) | set(target) | set(protected)):
            b, l, u = [Image.parse(values.get(path, ABSENT.record())) for values in [base, local, target]]
            if u == b and path not in protected:
                self.data["candidate"][path] = l.record()
                continue
            ancestors = list(PurePosixPath(path).parents)[:-1]
            obstructing = next((p.as_posix() for p in reversed(ancestors) if Image.parse(local.get(p.as_posix(), ABSENT.record())).kind not in {"absent", "directory"}), None)
            if obstructing and u.kind != "absent":
                if obstructing not in covered:
                    paths = sorted({obstructing} | {p for p in set(base) | set(target) | set(local) if p.startswith(obstructing + "/")})
                    self._conflict("structural", paths, f"An existing file or link obstructs a new directory at {obstructing}")
                    covered.update(paths)
                continue
            if path in covered:
                continue
            if l.kind == "directory" and u.kind == "file":
                paths = sorted({path} | {p for p in local if p.startswith(path + "/")})
                self._conflict("structural", paths, f"Replacing {path} would remove these exact local descendants; keep local or relocate them and prepare again")
                covered.update(paths)
                continue
            if path in protected or b == ABSENT and l != ABSENT and u != ABSENT:
                evidence = {"local": l.record(), "upstream": u.record()}
                if protected.get(path) == evidence:
                    self.data["candidate"][path] = l.record()
                else:
                    self._conflict("ownership", [path], f"An upstream path collides with locally owned {path}; keep local ownership or adopt upstream ownership")
                continue
            merged = merge_image(b, l, u, self.blobs, self.put)
            if merged is None:
                self._conflict("file", [path], f"Local and upstream changes conflict at {path}")
            else:
                self.data["candidate"][path] = merged.record()

    def _conflict(self, kind, paths, message, **extra):
        evidence = {path: {key: self.data[key].get(path, ABSENT.record()) for key in ["base_files", "local_files", "upstream_files"]} for path in paths} if kind in {"file", "structural", "semantic", "ownership"} else extra.get("evidence", {})
        key = identity({"kind": kind, "paths": paths, "evidence": evidence, "target": extra.get("target"), "message": message if kind == "semantic" else None})
        self.data["conflicts"][key] = {"id": key, "kind": kind, "paths": paths, "message": message, "choices": ["local", "upstream"] if kind.startswith("discovery") or kind == "structural" else ["local", "upstream", "delete", "combined"], "evidence": evidence, **extra}
        return key

    def _discovery(self):
        for key in list(self.data["conflicts"]):
            if self.data["conflicts"][key]["kind"].startswith("discovery"):
                del self.data["conflicts"][key]
        candidate = self.data["candidate"]
        desired = {p.split("/")[1]: "skills/" + p.split("/")[1] for p, image in candidate.items() if re.fullmatch(r"skills/[^/]+/SKILL\.md", p) and image["kind"] == "file"}
        old = self.data["base"]["discovery_aliases"] | self.data["resolutions"]["retained"]
        changes = {}
        new_records = json.loads(json.dumps(self.data["resolutions"]))
        retained = {}
        for name in sorted(set(old) | set(desired)):
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
                raise UpdateError(f"Unsupported core skill name {name}")
            if name in desired and name not in self.data["target"]["discovery_aliases"]:
                retained[name] = desired[name]
            source_after = Image("link", link="../pstack/" + desired[name]) if name in desired else ABSENT
            source_before = Image.parse(self.data["discovery_before"]["source"].get(name, ABSENT.record()))
            old_source = Image("link", link="../pstack/" + old[name]) if name in old else ABSENT
            target_image = self.data["upstream_files"].get(f"skills/{name}/SKILL.md", ABSENT.record())
            source_suppressed = False
            for scope in self.data["discovery_before"]:
                before = Image.parse(self.data["discovery_before"][scope].get(name, ABSENT.record()))
                if scope == "source":
                    after, owned = source_after, before == old_source or before == source_after or before == ABSENT
                else:
                    after = Image("link", link=str(self.context.owner / ".agents/skills" / name)) if name in desired else ABSENT
                    expected = self.context.owner / ".agents/skills" / name
                    equivalent = before.kind == "link" and normalized_link(self.context.roots[scope] / name, before.link) == expected
                    owned = before == ABSENT or equivalent
                    if equivalent and name in desired:
                        after = before
                if source_suppressed and scope != "source":
                    continue
                if before == after:
                    continue
                address = {"scope": scope, "path": name}
                evidence = {"local": before.record(), "upstream": target_image, "desired": after.record()}
                remembered_key = identity({"root": str(self.context.roots[scope]), "path": name, "evidence": evidence})
                remembered = self.data["resolutions"]["suppressed"].get(remembered_key)
                if not owned:
                    conflict = self._conflict("discovery", [name], f"Keep the existing {scope} entry for {name}, or replace it with the upstream discovery link", target=address, before=before.record(), after=after.record(), evidence=evidence, remembered_key=remembered_key)
                    answer = self.data["answers"].get(conflict)
                    choice = answer["choice"] if answer else "local" if remembered else None
                    if choice == "local":
                        new_records["suppressed"][remembered_key] = {"root": str(self.context.roots[scope]), "path": name, "evidence": evidence}
                        if scope == "source":
                            source_suppressed = True
                        continue
                    if choice != "upstream":
                        continue
                    if before.kind == "directory":
                        raise UpdateError(f"Relocate the real directory at {self.context.target(scope, name)} and prepare again; the updater does not remove foreign directories")
                changes[(scope, name)] = {"target": address, "before": before.record(), "after": after.record()}
        new_records["retained"] = retained
        protected = dict(new_records.get("protected", {}))
        for key, conflict in self.data["conflicts"].items():
            if conflict["kind"] != "ownership" or key not in self.data["answers"]:
                continue
            for path in conflict["paths"]:
                if self.data["answers"][key]["choice"] == "upstream":
                    protected.pop(path, None)
                else:
                    protected[path] = {"local": self.data["candidate"].get(path, ABSENT.record()), "upstream": self.data["upstream_files"].get(path, ABSENT.record())}
        if protected or "protected" in new_records:
            new_records["protected"] = protected
        self.data["discovery_changes"] = list(changes.values())
        self.data["resolutions_after"] = new_records

    def _pending(self):
        return [value for key, value in self.data["conflicts"].items() if key not in self.data["answers"] and not (value.get("remembered_key") in self.data["resolutions"]["suppressed"])]

    def changed_paths(self):
        return sorted(path for path in set(self.data["candidate"]) | set(self.data["local_files"]) if self.data["candidate"].get(path, ABSENT.record()) != self.data["local_files"].get(path, ABSENT.record()))

    def staged_digest(self):
        return identity({"candidate": self.data["candidate"], "discovery": self.data["discovery_changes"], "resolutions": self.data["resolutions_after"]})

    def _materialize(self):
        for name, key in [("base", "base_files"), ("local", "local_files"), ("upstream", "upstream_files"), ("staged", "candidate")]:
            root = self.directory / name
            root.mkdir(exist_ok=True, mode=0o700)
            for path, record in self.data[key].items():
                image = Image.parse(record)
                destination = root / path
                if image.kind == "file":
                    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    atomic_bytes(destination, self.bytes(image), image.mode)
                elif destination.is_file():
                    destination.unlink()

    def _check_inputs(self):
        if self.context.root_tokens() != self.data["root_tokens"]:
            raise UpdateError("A managed root changed; prepare again")
        if inventory(self.context.owner / ".agents/pstack") != self.data["local_files"]:
            raise UpdateError("Local pstack changed after preparation; prepare again")
        if observe(self.context.owner / ".agents/pstack.upstream.json").record() != self.data["manifest_before"]:
            raise UpdateError("The upstream manifest changed; prepare again")
        if observe(self.context.owner_state / "local-resolutions.json").record() != self.data["resolutions_before"]:
            raise UpdateError("Durable discovery resolutions changed; prepare again")
        for scope, paths in self.data["discovery_before"].items():
            now = {p.name: observe(p).record() for p in self.context.roots[scope].iterdir()}
            if now != paths:
                raise UpdateError(f"Discovery changed at {scope}; prepare again")
        for name, before in self.data["evidence"].items():
            if observe(self.context.owner / name).record() != before:
                raise UpdateError(f"Reviewed evidence changed at {name}; prepare again")

    def status(self):
        self._reload()
        result = {key: self.data[key] for key in ["session_id", "input_digest", "phase", "base", "target"]}
        result.update({"session_dir": str(self.directory), "staged_digest": self.staged_digest(), "changed_paths": self.changed_paths(), "pending_conflicts": self._pending(), "review_complete": self.data["review"] == self.staged_digest(), "warnings": self.data["warnings"], "recovery_required": (self.context.owner_state / "active-session.json").exists()})
        for key in ["base", "target"]:
            result[key] = {field: result[key][field] for field in ["revision", "git_tree", "version", "imported_files"]}
        return result

    def _match_record(self, record):
        if not isinstance(record, dict) or any(record.get(key) != value for key, value in [("session_id", self.data["session_id"]), ("input_digest", self.data["input_digest"]), ("staged_digest", self.staged_digest())]):
            raise UpdateError("The record belongs to another session or stale staged/input state")
        if self.data["phase"] != "prepared":
            raise UpdateError("Only prepared sessions accept review or decisions")
        self._check_inputs()

    def review(self, record: dict):
        with lock(self.directory / "lock"):
            self._reload()
            self._match_record(record)
            reviewed = record.get("reviewed_paths")
            if not isinstance(reviewed, list) or any(relative(p) not in self.data["candidate"] for p in reviewed):
                raise UpdateError("Review paths must name staged plugin entries")
            declarations = record.get("conflicts", [])
            if not isinstance(declarations, list) or type(record.get("complete", False)) is not bool:
                raise UpdateError("Review conflicts must be a list and complete must be boolean")
            for declaration in declarations:
                if not isinstance(declaration, dict) or not isinstance(declaration.get("evidence", []), list):
                    raise UpdateError("Invalid semantic conflict declaration")
                paths = declaration.get("paths")
                if not isinstance(paths, list) or not paths or any(relative(p) not in self.data["candidate"] for p in paths):
                    raise UpdateError("Semantic conflict paths must name staged entries")
                message = declaration.get("message")
                if not isinstance(message, str) or not message.strip():
                    raise UpdateError("A semantic conflict needs its behavioral contradiction")
                for evidence in declaration.get("evidence", []):
                    if not isinstance(evidence, dict):
                        raise UpdateError("Invalid semantic evidence record")
                    path = relative(evidence.get("path"))
                    if path not in self.data["evidence"]:
                        raise UpdateError("Semantic evidence must be a prepared local guide or model rule")
                    if self.data["evidence"][path].get("sha256") != evidence.get("sha256"):
                        raise UpdateError("Semantic evidence fingerprint is stale")
                self._conflict("semantic", paths, message)
            if record.get("complete"):
                if self._pending() or not set(self.changed_paths()).issubset(reviewed):
                    raise UpdateError("Review completion needs every changed path and no pending conflicts")
                self._validate_result()
                self.data["review"] = self.staged_digest()
            self.save()
            return self.status()

    def resolve(self, record: dict):
        with lock(self.directory / "lock"):
            self._reload()
            self._match_record(record)
            decisions = record.get("decisions")
            if not isinstance(decisions, list) or not decisions:
                raise UpdateError("A decision batch must contain explicit user answers")
            seen = set()
            updated = json.loads(json.dumps(self.data))
            try:
                for answer in decisions:
                    if not isinstance(answer, dict):
                        raise UpdateError("Each decision must be an object")
                    key = answer.get("id")
                    if not isinstance(key, str):
                        raise UpdateError("A conflict ID must be a string")
                    if key in seen or key not in self.data["conflicts"] or key in self.data["answers"]:
                        raise UpdateError("Unknown, duplicate, or already resolved conflict ID")
                    seen.add(key)
                    conflict = self.data["conflicts"][key]
                    choice = answer.get("choice")
                    if choice not in conflict["choices"] or not isinstance(answer.get("answer"), str) or not answer["answer"].strip():
                        raise UpdateError("A resolution needs a supported choice and the user's actual answer")
                    if not conflict["kind"].startswith("discovery"):
                        for path in conflict["paths"]:
                            if choice in {"local", "upstream"}:
                                source = "local_files" if choice == "local" else "upstream_files"
                                image = self.data[source].get(path, ABSENT.record())
                                if conflict["kind"] == "structural" and choice == "upstream" and Image.parse(self.data["local_files"].get(path, ABSENT.record())).kind in {"file", "directory", "link", "other"}:
                                    raise UpdateError("Relocate structural obstructions and prepare again; no recursive replacement is permitted")
                            elif choice == "delete":
                                image = ABSENT.record()
                            else:
                                if not isinstance(answer.get("files"), dict):
                                    raise UpdateError("Combined resolution files must be an object")
                                spec = answer["files"].get(path)
                                if not isinstance(spec, dict) or spec.get("mode") not in {"100644", "100755"}:
                                    raise UpdateError("Combined resolution needs each path's session-relative file and mode")
                                candidate = self.directory / relative(spec.get("file"))
                                if not candidate.resolve().is_relative_to(self.directory) or candidate.is_symlink() or not candidate.is_file():
                                    raise UpdateError("Combined files must be regular files inside this session")
                                image = Image("file", self.put(candidate.read_bytes()), 0o755 if spec["mode"] == "100755" else 0o644).record()
                            self.data["candidate"][path] = image
                    self.data["answers"][key] = answer
                self._discovery()
                self.data["review"] = None
                self._materialize()
                self.save()
            except Exception:
                self.data = updated
                raise
            return self.status()

    def _broken_references(self, files):
        broken = set()
        for path, record in files.items():
            if not path.endswith(".md") or record["kind"] != "file":
                continue
            for link in markdown_links(self.bytes(record)):
                combined = PurePosixPath(path).parent / link
                parts = []
                escaped = False
                for part in combined.parts:
                    if part == "..":
                        if not parts:
                            escaped = True
                            break
                        parts.pop()
                    elif part != ".":
                        parts.append(part)
                target = "/".join(parts)
                exists = target in files and files[target]["kind"] != "absent" or any(p.startswith(target + "/") and value["kind"] != "absent" for p, value in files.items())
                if escaped or not exists:
                    broken.add((path, link))
        return broken

    def _validate_result(self):
        candidate = self.data["candidate"]
        for path, record in candidate.items():
            relative(path)
            image = Image.parse(record)
            if image.kind == "file":
                self.bytes(image)
                for parent in PurePosixPath(path).parents:
                    if str(parent) != "." and candidate.get(str(parent), {}).get("kind") not in {None, "absent", "directory"}:
                        raise UpdateError(f"Staged path has a nondirectory parent: {path}")
                if re.fullmatch(r"skills/[^/]+/SKILL\.md", path):
                    text = self.bytes(image).decode("utf-8")
                    name = re.search(r"^name:\s*['\"]?([^'\"\n]+)['\"]?\s*$", text, re.M)
                    if not text.startswith("---\n") or name is None or name.group(1).strip() != path.split("/")[1] or not re.search(r"^description:\s*\S", text, re.M):
                        raise UpdateError(f"Invalid core skill frontmatter: {path}")
        old_broken = self._broken_references(self.data["local_files"])
        broken = self._broken_references(candidate)
        self.data["warnings"] = [f"Pre-existing broken reference: {path} -> {link}" for path, link in sorted(old_broken)]
        new = broken - old_broken
        if new:
            raise UpdateError("New broken relative references: " + "; ".join(f"{path} -> {link}" for path, link in sorted(new)))
        descriptors = []
        for path in ["plugin.json", ".cursor-plugin/plugin.json"]:
            try:
                descriptors.append(json.loads(self.bytes(candidate[path]))["version"])
            except (ValueError, KeyError) as error:
                raise UpdateError(f"Invalid staged plugin descriptor: {path}") from error
        if descriptors[0] != descriptors[1]:
            raise UpdateError("Staged plugin descriptor versions disagree")

    def _operations(self):
        operations = []
        for path in self.changed_paths():
            before = self.data["local_files"].get(path, ABSENT.record())
            after = self.data["candidate"].get(path, ABSENT.record())
            if Image.parse(before).kind in {"directory", "other"} or Image.parse(after).kind in {"directory", "other"}:
                if before != after:
                    raise UpdateError(f"Relocate the structural obstruction at {path} and prepare again")
            operations.append({"target": {"scope": "plugin", "path": path}, "before": before, "after": after})
        operations += self.data["discovery_changes"]
        old_manifest = self.bytes(self.data["manifest_before"])
        manifest = old_manifest if json.loads(old_manifest) == self.data["target"] else encoded(self.data["target"])
        operations.append({"target": {"scope": "manifest", "path": "pstack.upstream.json"}, "before": self.data["manifest_before"], "after": Image("file", self.put(manifest), Image.parse(self.data["manifest_before"]).mode).record()})
        before_resolution = self.data["resolutions_before"]
        if self.data["resolutions_after"] != self.data["resolutions"]:
            operations.append({"target": {"scope": "state", "path": "local-resolutions.json"}, "before": before_resolution, "after": Image("file", self.put(encoded(self.data["resolutions_after"])), 0o600).record()})
        operations = [op for op in operations if op["before"] != op["after"]]
        for operation in operations:
            if any(Image.parse(operation[key]).kind not in {"absent", "file", "link"} for key in ["before", "after"]):
                target = operation["target"]
                raise UpdateError(f"Relocate the unsupported node at {self.context.target(target['scope'], target['path'])} and prepare again; recovery supports regular files and leaf links")
        def order(op):
            scope = op["target"]["scope"]
            deleting = op["after"]["kind"] == "absent"
            if scope.startswith("install:") and deleting:
                return (0, 0)
            if scope == "source" and deleting:
                return (1, 0)
            if scope == "plugin" and deleting:
                return (2, -op["target"]["path"].count("/"))
            return ({"plugin": 3, "source": 4, "manifest": 5, "state": 7}.get(scope, 6), 0)
        operations.sort(key=order)
        return operations

    def apply(self, *, fault=None):
        with lock(self.directory / "lock"), lock(self.context.owner_state / "lock"):
            self._reload()
            marker = self.context.owner_state / "active-session.json"
            if marker.exists() and read_json(marker).get("session_dir") != str(self.directory):
                raise BusyError("Another session requires recovery")
            if self.data["phase"] == "applied":
                self._verify_journal()
                if marker.exists():
                    marker.unlink()
                    fsync_directory(marker.parent)
                return self.status()
            if self.data["phase"] != "prepared":
                raise BusyError("This interrupted session requires rollback before a new update")
            self._check_inputs()
            if self._pending() or self.data["review"] != self.staged_digest():
                raise UpdateError("Resolve all conflicts and complete review of the current staged digest before apply")
            self._validate_result()
            operations = self._operations()
            journal = {"schema_version": SCHEMA, "session_id": self.data["session_id"], "operations": operations, "completed": [], "created_directories": [], "temporaries": []}
            atomic_json(self.directory / "journal.json", journal)
            if fault:
                fault("journal_saved", None, None)
            atomic_json(marker, {"session_id": self.data["session_id"], "session_dir": str(self.directory)})
            if fault:
                fault("marker_saved", None, None)
            self.data["phase"] = "applying"
            self.save()
            for index, operation in enumerate(operations):
                if fault:
                    fault("before_write", index, operation)
                self._write(operation, journal)
                if fault:
                    fault("after_write", index, operation)
                journal["completed"].append(index)
                atomic_json(self.directory / "journal.json", journal)
                if fault:
                    fault("completed", index, operation)
            self._verify_journal()
            self.data["phase"] = "applied"
            self.save()
            marker.unlink()
            fsync_directory(marker.parent)
            return self.status()

    def _write(self, operation, journal, reverse=False):
        scope, name = operation["target"]["scope"], operation["target"]["path"]
        path = self.context.target(scope, name)
        root = self.context.roots[scope]
        if self.context.root_tokens() != self.data["root_tokens"]:
            raise UpdateError("Managed root identity changed during application")
        no_symlink_parents(root, name)
        before, after = [Image.parse(operation[key]) for key in (["after", "before"] if reverse else ["before", "after"])]
        current = observe(path)
        if current == after:
            return
        if current != before:
            raise UpdateError(f"Live state diverged at {path}; preserve the edit and resolve recovery manually")
        if after.kind not in {"absent", "file", "link"}:
            raise UpdateError(f"Unsupported writable state at {path}")
        missing = []
        parent = path.parent
        while parent != root and not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for parent in reversed(missing):
            entry = {"scope": scope, "path": parent.relative_to(root).as_posix()}
            if not reverse and entry not in journal["created_directories"]:
                journal["created_directories"].append(entry)
                atomic_json(self.directory / "journal.json", journal)
            parent.mkdir(mode=0o755)
            fsync_directory(parent.parent)
        if after.kind == "absent":
            if current.kind == "directory":
                path.rmdir()
            else:
                path.unlink()
            fsync_directory(path.parent)
        else:
            temporary = path.parent / (".update-pstack-" + uuid.uuid4().hex)
            entry = {"target": {"scope": scope, "path": temporary.relative_to(root).as_posix()}, "image": after.record(), "identity": None}
            if os.path.lexists(temporary):
                raise UpdateError(f"Temporary destination already exists: {temporary}")
            journal.setdefault("temporaries", []).append(entry)
            atomic_json(self.directory / "journal.json", journal)
            def created(info):
                entry["identity"] = [info.st_dev, info.st_ino]
                atomic_json(self.directory / "journal.json", journal)
            try:
                if after.kind == "file":
                    atomic_bytes(path, self.bytes(after), after.mode, temporary=temporary, created=created)
                else:
                    temporary.symlink_to(after.link)
                    created(temporary.lstat())
                    os.replace(temporary, path)
                    fsync_directory(path.parent)
            finally:
                if os.path.lexists(temporary):
                    temporary.unlink()
        if observe(path) != after:
            raise UpdateError(f"Readback failed at {path}")

    def _verify_journal(self):
        journal = read_json(self.directory / "journal.json")
        if journal.get("session_id") != self.data["session_id"]:
            raise UpdateError("Journal belongs to another session")
        for operation in journal["operations"]:
            target = operation["target"]
            if observe(self.context.target(target["scope"], target["path"])).record() != operation["after"]:
                raise UpdateError(f"Applied state diverged at {target}")

    def _cleanup_temporaries(self, journal):
        if self.context.root_tokens() != self.data["root_tokens"]:
            raise UpdateError("Managed root identity changed during recovery")
        for entry in journal.get("temporaries", []):
            target = entry["target"]
            scope, name = target["scope"], target["path"]
            if not re.fullmatch(r"\.update-pstack-[a-f0-9]{32}", PurePosixPath(name).name):
                raise UpdateError("Invalid journaled temporary name")
            if scope not in self.context.roots or scope != "plugin" and "/" in relative(name):
                raise UpdateError("Invalid temporary target scope")
            root = self.context.roots[scope]
            path = root / relative(name)
            no_symlink_parents(root, name)
            current = observe(path)
            if current == ABSENT:
                continue
            expected = Image.parse(entry["image"])
            info = path.lstat()
            if entry.get("identity") is not None and entry["identity"] != [info.st_dev, info.st_ino]:
                raise UpdateError(f"Temporary identity changed at {path}; preserve it and resolve recovery manually")
            if expected.kind == "file" and current.kind == "file":
                owned = self.bytes(expected).startswith(path.read_bytes()) and current.mode in {0o600, expected.mode}
                if entry.get("identity") is None:
                    owned = owned and info.st_size == 0 and current.mode == 0o600
            else:
                owned = expected.kind == "link" and current == expected
            if not owned:
                raise UpdateError(f"Temporary state diverged at {path}; preserve it and resolve recovery manually")
            path.unlink()
            fsync_directory(path.parent)

    def rollback(self, *, fault=None):
        with lock(self.directory / "lock"), lock(self.context.owner_state / "lock"):
            self._reload()
            marker = self.context.owner_state / "active-session.json"
            if marker.exists() and read_json(marker).get("session_dir") != str(self.directory):
                raise BusyError("Another session requires recovery")
            if self.data["phase"] == "rolled-back":
                if marker.exists():
                    marker.unlink()
                    fsync_directory(marker.parent)
                return self.status()
            journal_path = self.directory / "journal.json"
            if not journal_path.exists():
                raise UpdateError("This session has no live write journal to roll back")
            journal = read_json(journal_path)
            if journal.get("schema_version") != SCHEMA or journal.get("session_id") != self.data["session_id"]:
                raise UpdateError("Invalid recovery journal")
            if self.data["phase"] == "prepared":
                self.data["phase"] = "rolled-back"
                self.save()
                if marker.exists():
                    marker.unlink()
                    fsync_directory(marker.parent)
                return self.status()
            atomic_json(marker, {"session_id": self.data["session_id"], "session_dir": str(self.directory)})
            self.data["phase"] = "rolling-back"
            self.save()
            self._cleanup_temporaries(journal)
            for index in reversed(range(len(journal["operations"]))):
                operation = journal["operations"][index]
                self._write(operation, journal, reverse=True)
                if fault:
                    fault("rollback_write", index, operation)
            self._cleanup_temporaries(journal)
            for target in reversed(journal["created_directories"]):
                path = self.context.target(target["scope"], target["path"])
                if path.is_dir() and not path.is_symlink():
                    try:
                        path.rmdir()
                        fsync_directory(path.parent)
                    except OSError:
                        if any(path.iterdir()):
                            raise UpdateError(f"New content prevents removing created directory {path}")
                        raise
            self.data["phase"] = "rolled-back"
            self.save()
            marker.unlink()
            fsync_directory(marker.parent)
            return self.status()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare, review, apply, or recover a local pstack update.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ["prepare", "status", "review", "resolve", "apply", "rollback"]:
        command = commands.add_parser(name)
        command.add_argument("--session-dir", required=True, type=Path)
        if name == "prepare":
            command.add_argument("--dotfiles-root", required=True, type=Path)
        elif name == "review":
            command.add_argument("--review-file", required=True, type=Path)
        elif name == "resolve":
            command.add_argument("--decisions", required=True, type=Path)
    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "prepare":
            session = Session.prepare(arguments.dotfiles_root, arguments.session_dir)
            result = session.status()
        else:
            session = Session.open(arguments.session_dir)
            if arguments.command == "review":
                result = session.review(read_json(arguments.review_file))
            elif arguments.command == "resolve":
                result = session.resolve(read_json(arguments.decisions))
            else:
                result = getattr(session, arguments.command)()
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except UpdateError as error:
        print(json.dumps({"error": str(error), "session_dir": str(arguments.session_dir)}), file=sys.stderr)
        return error.code
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error), "session_dir": str(arguments.session_dir), "recovery": "Inspect status; rollback if a journal exists."}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
