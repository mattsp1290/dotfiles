#!/usr/bin/env python3
"""Permanently remove local WoW and reset Battle.net. Read-only unless requested."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path, PurePosixPath
import platform
import plistlib
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile


DOWNLOAD_PAGE = "https://download.battle.net/en-us/desktop"
INSTALLER_URL = (
    "https://www.battle.net/download/getInstallerForGame"
    "?os=mac&locale=enUS&version=LIVE&gameProgram=BATTLENET_APP"
)
BLIZZARD_REQUIREMENT = 'anchor apple generic and certificate leaf[subject.OU] = "G847MC6JZ5"'
LIBRARY_PATHS = (
    "Application Support/Battle.net",
    "Application Support/Blizzard/Battle.net",
    "Application Support/Blizzard Entertainment/Battle.net",
    "Application Support/Blizzard Entertainment/World of Warcraft",
    "Caches/Battle.net",
    "Caches/net.battle.net",
    "Caches/net.battle.bootstrapper",
    "Caches/com.blizzard.worldofwarcraft",
    "Logs/Battle.net",
    "Logs/World of Warcraft",
    "Preferences/net.battle.app.helper.plist",
    "Preferences/net.battle.Authenticator.prefs",
    "Preferences/net.battle.Identity.prefs",
    "Preferences/net.battle.net.app.plist",
    "Preferences/net.battle.app.plist",
    "Preferences/net.battle.plist",
    "Preferences/net.battnet.battle.plist",
    "Preferences/com.blizzard.worldofwarcraft.plist",
    "Saved Application State/net.battle.app.savedState",
    "Saved Application State/com.blizzard.worldofwarcraft.savedState",
)


class ResetError(Exception):
    pass


@dataclass(frozen=True)
class Target:
    path: Path
    kind: str
    privileged: bool
    custom: bool = False


def exists(path):
    # Unlike Path.exists(), do not silently interpret permission errors as absence.
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def within(path, parent):
    return path == parent or parent in path.parents


def run(args, capture=False):
    try:
        return subprocess.run(
            [str(a) for a in args], check=True, text=True,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise ResetError(f"Command failed ({exc.returncode}): {args[0]}") from exc


def account_home():
    if platform.system() != "Darwin":
        raise ResetError("This script requires macOS.")
    if os.getuid() == 0 or os.geteuid() == 0:
        raise ResetError("Run as your normal account, not through sudo. The script elevates exact deletions.")
    if Path("/dev/console").stat().st_uid != os.getuid():
        raise ResetError("Run from Terminal in the logged-in macOS desktop account.")
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not home.is_absolute() or home == Path("/") or not home.is_dir():
        raise ResetError("Cannot establish a safe account home from the passwd database.")
    return home


def custom_path(raw):
    if not raw.startswith("/") or any(p in (".", "..") for p in raw.split("/")):
        raise ResetError(f"Custom paths must be absolute without dot segments: {raw!r}")
    if any(ord(c) < 32 for c in raw):
        raise ResetError("Control characters are not allowed in paths.")
    return Path(raw)


def targets_for(home, wow_paths=(), battle_paths=()):
    targets = []
    for apps in (Path("/Applications"), home / "Applications"):
        for name, kind in (("World of Warcraft", "wow"), ("Battle.net.app", "launcher"), ("Battle.net", "launcher")):
            targets.append(Target(apps / name, kind, not within(apps, home)))
    for library in (Path("/Library"), home / "Library"):
        targets.extend(Target(library / name, "data", not within(library, home)) for name in LIBRARY_PATHS)
    for name in ("Battle.net", "Blizzard/Battle.net"):
        targets.append(Target(Path("/Users/Shared") / name, "data", True))
    for paths, kind in ((wow_paths, "wow"), (battle_paths, "launcher")):
        for raw in paths:
            path = custom_path(raw)
            targets.append(Target(path, kind, not within(path, home), True))
    # Validate duplicates too: a malformed custom argument must not become silently trusted.
    for target in targets:
        validate_target(target, home)
    unique = {t.path: t for t in targets}
    # Keep nested roots for verification; deletion skips them after their parent disappears.
    return list(unique.values())


def bundle_info(app):
    try:
        with (app / "Contents/Info.plist").open("rb") as stream:
            info = plistlib.load(stream)
        if not isinstance(info, dict):
            raise ValueError("not a dictionary")
        return info
    except (OSError, ValueError, plistlib.InvalidFileException) as exc:
        raise ResetError(f"Cannot read bundle metadata: {app}") from exc


def validate_target(target, home, scan_mounts=False):
    path = target.path
    forbidden = {Path("/"), home, home / "Applications", home / "Library", Path("/Applications"), Path("/Library"), Path("/Users"), Path("/Users/Shared"), Path("/Volumes")}
    if not path.is_absolute() or path in forbidden or within(Path(__file__).resolve(), path) or within(home, path):
        raise ResetError(f"Refusing broad deletion target: {path}")
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ResetError(f"Symlink path requires manual inspection: {part}")
    if os.path.ismount(path):
        raise ResetError(f"Refusing mount root: {path}")
    if target.custom:
        expected = "World of Warcraft" if target.kind == "wow" else "Battle.net.app"
        if path.name != expected:
            raise ResetError(f"Custom {target.kind} path must name the exact {expected} directory: {path}")
        if exists(path):
            if not path.is_dir():
                raise ResetError(f"Not an installation directory: {path}")
            if target.kind == "wow":
                markers = (path / "Data").is_dir() and any(
                    (path / name).is_dir() for name in ("_retail_", "_classic_", "_classic_era_", "_classic_beta_", "_ptr_", "_beta_")
                )
                if not markers and not (path / "World of Warcraft.app").is_dir():
                    raise ResetError(f"No recognizable WoW installation markers: {path}")
            elif bundle_info(path).get("CFBundleIdentifier") != "net.battle.app":
                raise ResetError(f"Custom bundle is not Battle.net: {path}")
    if scan_mounts and path.is_dir():
        def fail_walk(error):
            raise error
        for directory, dirs, _ in os.walk(path, followlinks=False, onerror=fail_walk):
            for name in dirs:
                child = Path(directory) / name
                if not child.is_symlink() and os.path.ismount(child):
                    raise ResetError(f"Mounted descendant requires manual inspection: {child}")


def preview(targets, home):
    print(f"Account home (passwd database): {home}")
    print("Permanent deletion targets (no Trash or backup):")
    for target in targets:
        print(f"  {'PRESENT' if exists(target.path) else 'absent ':7} {'sudo' if target.privileged else 'user':4} {target.path}")
    print("WoW removal includes every edition, WTF, Interface/addons and screenshots under these roots.")
    print("Shared Battle.net data resets launcher settings/game discovery for other accounts and games.")
    print("Other game installations, generic Blizzard data, other users' private files and unknown custom installs are excluded.")


def ensure_stopped(targets, home):
    roots = [t.path for t in targets if t.kind in ("wow", "launcher")]
    roots += [Path("/Users/Shared/Battle.net"), Path("/Users/Shared/Blizzard/Battle.net")]
    # Other Blizzard games may use the same launcher agent/state being removed.
    for apps in (Path("/Applications"), home / "Applications"):
        roots += [apps / name for name in ("Warcraft III", "StarCraft II", "Diablo III", "Hearthstone")]
    output = run(["/bin/ps", "-axww", "-o", "pid=,comm="], capture=True)
    active = []
    for line in output.splitlines():
        fields = line.strip().split(None, 1)
        if len(fields) == 2 and fields[1].startswith("/"):
            exe = Path(fields[1])
            bundles = {"Battle.net-Setup.app", "Battle.net.app", "World of Warcraft.app", "WoW.app", "WoWClassic.app"}
            if any(within(exe, root) for root in roots) or bundles.intersection(exe.parts) or (exe.name == "Agent" and "Battle.net" in exe.parts):
                active.append(f"PID {fields[0]}: {fields[1]}")
    if active:
        raise ResetError("Quit these Blizzard processes in Activity Monitor, then rerun:\n" + "\n".join(active))


@contextmanager
def mutation_lock():
    # Keep the inode after unlocking; unlinking would allow parallel locks on two inodes.
    path = Path(tempfile.gettempdir()) / f"reset-battle-net-{os.getuid()}.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ResetError(f"Unsafe lock file: {path}")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ResetError("Another Battle.net reset/install is already running.") from exc
        yield
    finally:
        os.close(fd)


def validate_zip(archive):
    """Permit internal bundle symlinks, never extraction through a symlink member."""
    with zipfile.ZipFile(archive) as bundle:
        entries, links = {}, {}
        for entry in bundle.infolist():
            name = PurePosixPath(entry.filename)
            if name.is_absolute() or ".." in name.parts or not name.parts or "\\" in entry.filename or "\0" in entry.filename:
                raise ResetError("Unsafe installer archive member.")
            if name in entries:
                raise ResetError("Duplicate installer archive member.")
            mode = entry.external_attr >> 16
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK):
                raise ResetError("Special file in installer archive.")
            entries[name] = entry
            if stat.S_ISLNK(mode):
                links[name] = bundle.read(entry).decode("utf-8")
        for name in entries:
            if any(parent in links for parent in name.parents):
                raise ResetError("Archive member traverses a symlink.")
        for name, value in links.items():
            pending = list(name.parent.parts) + value.split("/")
            resolved, hops = [], 0
            if value.startswith("/") or "\\" in value or "\0" in value:
                raise ResetError("Unsafe absolute archive symlink.")
            while pending:
                part = pending.pop(0)
                if part in ("", "."):
                    continue
                if part == "..":
                    if not resolved:
                        raise ResetError("Archive symlink escapes staging directory.")
                    resolved.pop()
                    continue
                resolved.append(part)
                link = PurePosixPath(*resolved)
                if link in links:
                    hops += 1
                    if hops > 40 or links[link].startswith("/"):
                        raise ResetError("Unsafe or cyclic archive symlink.")
                    resolved.pop()
                    pending = links[link].split("/") + pending


def verify_bundle(app, repair_executable=False):
    info = bundle_info(app)
    name = info.get("CFBundleExecutable")
    if not isinstance(name, str) or name in ("", ".", "..") or Path(name).name != name:
        raise ResetError(f"Invalid bundle executable: {app}")
    executable = app / "Contents/MacOS" / name
    if not within(executable.resolve(), app.resolve()) or not executable.is_file():
        raise ResetError(f"Missing or escaping bundle executable: {executable}")
    if repair_executable:
        executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    if not os.access(executable, os.X_OK):
        raise ResetError(f"Bundle executable is not executable: {executable}")
    run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--test-requirement", "=" + BLIZZARD_REQUIREMENT, app])
    run(["/usr/sbin/spctl", "--assess", "--type", "execute", app])


def prepare_installer():
    stage = Path(tempfile.mkdtemp(prefix="reset-battle-net-")).resolve()
    try:
        archive = stage / "Battle.net-Setup.zip"
        run(["/usr/bin/curl", "--fail", "--location", "--show-error", "--silent",
             "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "30",
             "--max-time", "300", "--retry", "2", "--output", archive, INSTALLER_URL])
        validate_zip(archive)
        run(["/usr/bin/ditto", "-x", "-k", archive, stage])
        app = stage / "Battle.net-Setup.app"
        if app.is_symlink() or not app.is_dir():
            raise ResetError("Official ZIP no longer contains Battle.net-Setup.app.")
        verify_bundle(app, repair_executable=True)
        return app
    except BaseException:
        shutil.rmtree(stage)
        raise


def launch_installer(app):
    print(f"Staged installer retained at: {app.parent}")
    run(["/usr/bin/open", app])
    print("Installer launched; installation is PENDING. Complete the GUI and install Battle.net only.")
    print("If macOS requests Rosetta, complete Apple's prompt. Do not install World of Warcraft.")
    print("Then rerun with --verify (and the same custom paths). Confirm launch/sign-in yourself.")
    print("After setup has fully quit, you may delete the printed staging directory in Finder.")


def reset(targets, home):
    deletion_started = False
    installer = None
    try:
        with mutation_lock():
            ensure_stopped(targets, home)
            for target in targets:
                validate_target(target, home, scan_mounts=True)
            installer = prepare_installer()
            if any(t.privileged and exists(t.path) for t in targets):
                run(["/usr/bin/sudo", "-v"])
            ensure_stopped(targets, home)
            for target in targets:
                validate_target(target, home, scan_mounts=True)
            for target in targets:
                validate_target(target, home, scan_mounts=True)
                if not exists(target.path):
                    continue
                deletion_started = True
                print(f"Removing: {target.path}", flush=True)
                command = ["/bin/rm", "-rf", "--", target.path]
                if target.privileged:
                    command = ["/usr/bin/sudo", "-n", *command]
                run(command)
                if exists(target.path):
                    raise ResetError(f"Removal incomplete: {target.path}")
            ensure_stopped(targets, home)
            remaining = [str(t.path) for t in targets if exists(t.path)]
            if remaining:
                raise ResetError("Cleanup incomplete or files recreated: " + ", ".join(remaining))
            print("Selected cleanup targets are absent. Starting Battle.net reinstall.")
            launch_installer(installer)
    except (Exception, KeyboardInterrupt) as exc:
        state = "Deletion began; cleanup/reinstall may be incomplete. No rollback was performed." if deletion_started else "Stopped before deletion; existing installation files were not removed."
        retained = f" Staged installer: {installer}." if installer else ""
        raise ResetError(f"{state}{retained}\n{exc}\nAfter resolving the error, preview and rerun cleanup, or use --install-only to retry installation without deletion.") from exc


def verify_installation(targets):
    remaining = [str(t.path) for t in targets if t.kind == "wow" and exists(t.path)]
    if remaining:
        raise ResetError("WoW is still present at: " + ", ".join(remaining))
    apps = []
    for target in targets:
        if target.kind == "launcher":
            app = target.path if target.path.suffix == ".app" else target.path / "Battle.net.app"
            if exists(app):
                apps.append(app)
    if not apps:
        raise ResetError("Battle.net installation is pending: finish the installer, or use --install-only.")
    for app in apps:
        if bundle_info(app).get("CFBundleIdentifier") != "net.battle.app":
            raise ResetError(f"Unexpected Battle.net bundle identity: {app}")
        verify_bundle(app)
    print("Verified: signed Battle.net installation exists; selected WoW roots are absent.")
    print("This does not prove a reset happened or detect unknown installs. Confirm Battle.net launches and signs in.")


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, epilog="Apply permanently deletes WoW addons/settings/screenshots. Battle.net GUI setup must be completed manually. Requires Python 3, macOS desktop login and admin credentials.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview exact deletion paths (default; no changes)")
    mode.add_argument("--apply", action="store_true", help="delete selected local data, then launch fresh Battle.net installer")
    mode.add_argument("--install-only", action="store_true", help="download and launch installer without deleting anything")
    mode.add_argument("--verify", action="store_true", help="check Battle.net signature and selected WoW absence")
    parser.add_argument("--yes", action="store_true", help="acknowledge permanent deletion with --apply; skip interactive confirmation")
    parser.add_argument("--wow-path", action="append", default=[], metavar="ABSOLUTE_PATH", help="additional World of Warcraft directory; repeat as needed")
    parser.add_argument("--battle-net-path", action="append", default=[], metavar="ABSOLUTE_PATH", help="additional Battle.net.app bundle; repeat as needed")
    args = parser.parse_args(argv)
    if args.yes and not args.apply:
        parser.error("--yes requires --apply")
    return args


def main(argv=None):
    args = parse_args(argv)
    try:
        home = account_home()
        targets = targets_for(home, args.wow_path, args.battle_net_path)
        if args.verify:
            verify_installation(targets)
        elif args.install_only:
            with mutation_lock():
                ensure_stopped(targets, home)
                installer = prepare_installer()
                print(f"Staged installer: {installer}")
                ensure_stopped(targets, home)
                launch_installer(installer)
        else:
            preview(targets, home)
            if not args.apply:
                print("DRY RUN: nothing changed. Use --apply to perform this reset.")
                return 0
            if not args.yes:
                if not sys.stdin.isatty():
                    raise ResetError("Confirmation requires a terminal; use --apply --yes only for an already authorized reset.")
                if input("Type DELETE WOW to permanently remove the listed files: ") != "DELETE WOW":
                    raise ResetError("Cancelled; nothing deleted.")
            reset(targets, home)
        return 0
    except (ResetError, OSError, ValueError, zipfile.BadZipFile, KeyboardInterrupt) as exc:
        print(f"ERROR: {exc}\nOfficial installer/recovery: {DOWNLOAD_PAGE}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
