# Reset Battle.net on macOS

Status: Ready. Two independent reviews and one adversarial review completed; accepted findings incorporated. Implementation has not occurred under this plan.

## Application context

```json
{
  "application_context": {
    "has_active_users": false,
    "backward_compatibility_required": false,
    "feature_flags": "not-applicable",
    "confirmation_digest": "a12b9646cdaa43a6e6ca43958d24e60a87f03c63afcf31303f6afc9d9367fd0b",
    "confirmed_at": "2026-09-24T23:33:50+00:00"
  }
}
```

The user answered no active consumers, no compatibility requirement, and feature flags not appropriate. With both booleans false, the prescribed structured value is not-applicable. This additive tool needs no migration or staged rollout.

## Outcome and scope

Create a shared skill and executable companion Python 3 script that permanently removes local World of Warcraft installations and settings, removes Battle.net and its known data, then downloads and launches a fresh official Battle.net installer. Only Battle.net is reinstalled. GUI installation and sign-in remain human steps; launching an installer is not installation success.

Success: a read-only preview names exact deletion targets; apply deletes only those validated targets; verification finds Battle.net installed with a valid Blizzard signature and the selected WoW installations absent. Automated tests prove boundaries and failure ordering without touching live installations.

New capability: `.agents/skills/reset-battle-net/` (new child of existing `.agents/skills/`). All implementation stays there. No Claude adapter or setup change is needed: `scripts/setup-agent-tools.sh` discovers each skill directory. Preserve unrelated untracked `.agents/plans/beans-rule-migration/`.

## Evidence and design

- `AGENTS.md` and `.agents/README.md` make `.agents/` authoritative and prefer skill-relative resources.
- `tests/test_setup_agent_tools.sh` checks automatic discovery and user-managed symlink preservation.
- Existing skill tests use Python unittest; Python 3 is available here but is a documented prerequisite, not assumed to ship with every macOS installation.
- [Blizzard game uninstall](https://us.support.blizzard.com/en/article/Uninstalling-Games-with-the-Battle-net-App) permits manual removal of a game installation. Account-side progress remains remote.
- [Blizzard reset guidance](https://us.support.blizzard.com/en/article/34719) identifies `/Users/Shared/Battle.net` and warns the launcher can forget other game locations.
- [Homebrew's maintained cask](https://github.com/Homebrew/homebrew-cask/blob/master/Casks/b/battle-net.rb) supplies the official ZIP endpoint, known user/shared data paths, a manual installer, and a Rosetta caveat. It is corroboration for these paths, not a dependency.
- [Official download page](https://download.battle.net/en-us/desktop) is the manual recovery source. Blizzard's article 30304 currently redirects to a help shell, so do not assert unseen article contents.

Change flow: preview → explicit apply and confirmation → platform/user/path/process checks → download and authenticate installer → privilege check → recheck processes and targets → permanent deletion → recheck processes and verify cleanup → launch installer → user completes GUI → explicit verification.

Local read-only inspection additionally found `net.battle.app.plist`, launcher bundle ID `net.battle.app`, and Blizzard signing team `G847MC6JZ5`. `/Users/Shared/Blizzard` currently contains a Battle.net child; delete only that child to preserve any other products. Other Blizzard game data is present on this machine, confirming that blanket vendor-directory removal would be overbroad.

## Decisions and boundaries

Use a stdlib-only Python 3 executable for testable path checks, ZIP inspection, and ordered subprocess orchestration. Use macOS curl, ditto, codesign, spctl, sudo, rm, and open via absolute paths. Do not install Homebrew or modify its receipts.

Deletion is exact allowlist based, with no recursive name search or blanket `com.blizzard.*` glob. Include `/Applications`, the invoking account's Applications and Library, `/Library`, and `/Users/Shared`; allow explicitly named custom WoW and Battle.net installation paths. Never delete the whole Library or Blizzard Entertainment parent tree. Shared launcher data resets other Blizzard game discovery; other game installations and game-specific settings must remain.

The default is dry run, with no download, sudo, lock creation, process signal, or mutation. Apply requires explicit acknowledgement; `--yes` allows previously authorized unattended execution. Refuse root/sudo invocation and use the actual login account, not an arbitrary HOME. Do not kill generic Agent processes; stop with actionable instructions if known game/launcher executables are running.

## Risks, assumptions, and gates

Permanent removal includes WoW WTF, Interface, screenshots and all editions beneath selected roots. There is no automatic rollback; a user-created backup is the only recovery for local data. Do not silently back up or empty Trash. “Forever” does not mean account deletion, subscription cancellation, secure erasure, or preventing a future manual reinstall.

Assume a normal single-user GUI macOS session with Python 3 and administrator credentials for shared locations. Run as the console user. Reject ambiguous symlink paths and unsafe custom roots before deletion. Prevent concurrent script runs; filesystem changes by unrelated programs during cleanup remain an operational constraint. Stop on any failure; no installer launch after incomplete cleanup. Download/signature failures must happen before deletion. If installation later fails, provide `--install-only` and the official download page so retry does not delete again.

Known locations cannot prove the absence of every custom installation, other users' private files, third-party addon-manager caches, snapshots, or backups. Report this scope. Do not read account tokens or credential files. Rosetta/GUI/authentication may require user interaction; never disable Gatekeeper or quarantine.

No unresolved blocking decisions. Non-blocking: current installer details may change; validation must fail closed and give the official recovery URL. No external repository requests or shared capability extraction is warranted for this host-maintenance skill.

## Document map

- [01-implementation.md](01-implementation.md): script and skill contracts, path coverage, failure boundaries, acceptance.
- [02-execution-handoff.md](02-execution-handoff.md): ordered implementation and verification gates.
