#!/usr/bin/env python3
"""Record Git-visible state without copying source or restricting agent tools."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def repository_root(path):
    return Path(os.fsdecode(git(path, "rev-parse", "--show-toplevel")).strip()).resolve()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def snapshot(root, excludes=()):
    root = repository_root(root)
    # Resolve parents, but retain a final symlink as a path in the worktree.
    excluded = [Path(os.path.abspath(p)) for p in excludes]
    excluded = [p.parent.resolve() / p.name for p in excluded]
    if any(root == p or root.is_relative_to(p) for p in excluded):
        raise ValueError("cannot exclude the repository root")
    files = {}
    names = set(git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0"))
    for name in sorted(names - {b""}):
        relative = os.fsdecode(name)
        path = root / relative
        if any(path == p or path.is_relative_to(p) for p in excluded):
            continue
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            files[relative] = {"kind": "missing"}
            continue
        if stat.S_ISLNK(mode):
            value = {"kind": "symlink", "sha256": digest(os.fsencode(os.readlink(path)))}
        elif stat.S_ISREG(mode):
            hasher = hashlib.sha256()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    hasher.update(chunk)
            value = {"kind": "file", "sha256": hasher.hexdigest(), "mode": stat.S_IMODE(mode)}
        elif stat.S_ISDIR(mode):
            # Git lists directories for submodules, including uninitialized ones.
            value = {"kind": "submodule", "state": snapshot(path) if (path / ".git").exists() else None}
        else:
            raise ValueError(f"unsupported worktree file: {relative}")
        files[relative] = value
    branch = subprocess.run(["git", "-C", str(root), "symbolic-ref", "--quiet", "HEAD"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if branch.returncode not in (0, 1):
        branch.check_returncode()
    return {"root": str(root), "excludes": [str(p) for p in excluded],
            "head": os.fsdecode(git(root, "rev-parse", "--verify", "HEAD")).strip(),
            "branch": os.fsdecode(branch.stdout).strip() if branch.returncode == 0 else None,
            "index_sha256": digest(git(root, "ls-files", "--stage", "-z")),
            "files": files}


def compare(before, after):
    paths = sorted(p for p in before["files"].keys() | after["files"].keys()
                   if before["files"].get(p) != after["files"].get(p))
    fields = [key for key in ("root", "excludes", "head", "branch", "index_sha256")
              if before[key] != after[key]]
    return {"unchanged": not paths and not fields, "changed_paths": paths, "changed_fields": fields}


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def verify(before, out):
    """Always leave diagnostic evidence; a failed snapshot cannot mean unchanged."""
    try:
        after = snapshot(before["root"], before["excludes"])
        result = compare(before, after)
        result["after"] = after
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        result = {"unchanged": False, "error": str(error)}
    write_json(out, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("snapshot", "verify"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--exclude", type=Path, action="append", default=[])
    parser.add_argument("--before", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "snapshot":
        write_json(args.out, snapshot(args.repo, args.exclude))
        return 0
    if not args.before:
        parser.error("verify requires --before")
    result = verify(json.loads(args.before.read_text(encoding="utf-8")), args.out)
    print(json.dumps({k: v for k, v in result.items() if k != "after"}))
    return 0 if result["unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
