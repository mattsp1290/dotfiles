---
name: reset-battle-net
description: Permanently remove local World of Warcraft, reset Battle.net and its known macOS Library/shared data, then reinstall Battle.net only. Includes a dry-run-first Python 3 script for recurring launcher problems.
---

# Reset Battle.net on macOS

Use the bundled [script](scripts/reset_battle_net.py), resolved relative to this
SKILL.md. Run as the logged-in desktop user with Python 3; never run the whole
script under sudo. Apply requests admin credentials for system/shared deletions.

This permanently removes all WoW editions beneath selected installation roots,
including WTF settings, Interface/addons and screenshots. It removes Battle.net
and known data in `/Library`, the account's `~/Library`, and `/Users/Shared`, then
downloads and launches a fresh **Battle.net-only** installer. Shared launcher
state affects other Blizzard games' discovery and other accounts. It preserves
other games' installations and their own settings.

“Forever” means permanent local deletion, without Trash or an automatic backup.
It does not cancel a subscription, delete a Blizzard account, erase remote
characters, prevent future manual installation, or purge snapshots/backups.

## Workflow

1. Run the default preview and show the actual deletion scope. The home directory
   comes from the account database, not an overridden `HOME`. Default game paths
   are `/Applications/World of Warcraft` and `~/Applications/World of Warcraft`.
   Ask about custom/external installations if the user's context does not already
   identify them. Add those paths explicitly; never search-and-delete by name.
2. Resolve any symlink, running-process or permission errors before applying.
   Quit all Blizzard games, Battle.net, and Blizzard Agent in Activity Monitor.
   Do not kill an unrelated process just because its name is `Agent`.
3. Apply only when the user has authorized permanent removal of the displayed
   scope. If that authorization already exists, use `--apply --yes`; do not ask
   again. A request to create or edit this skill is not authorization to reset
   the machine. Without prior authorization, present the preview and obtain it.
4. The script downloads, checks the Blizzard signature and Gatekeeper assessment,
   and checks that the installer executable exists before deletion. It stops on
   any failure. Never bypass those checks, remove quarantine, broaden the paths,
   or edit permission configuration to force a run through.
5. Have the user complete the installer GUI and any Apple Rosetta prompt. Install
   **only Battle.net** and leave World of Warcraft uninstalled. Opening the
   installer is a pending handoff, not successful reinstallation.
6. Run `--verify` with the same custom paths after GUI completion. Also obtain
   user confirmation that Battle.net launches and signs in. Report selected WoW
   roots absent, Battle.net signature checked, and any remaining limitations.

## Commands

From this repository's root (else resolve the script from this skill's location):

```sh
# Preview only: no download, sudo, process termination, or deletion.
python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py

# Execute; prompts for the phrase DELETE WOW and administrator credentials.
python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py --apply

# Add a custom WoW root. Repeat for multiple installations.
python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py \
  --wow-path "/Volumes/Games/World of Warcraft"

# Retry installation after a failure, without deleting again.
python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py --install-only

# After the installer finishes, check selected WoW absence and Battle.net.
python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py --verify
```

Append `--apply` to the custom-path preview when authorized. Custom paths must be
absolute and name `World of Warcraft` or, for `--battle-net-path`, `Battle.net.app`.
Existing custom directories must have recognizable game markers or the launcher
bundle identity. A missing custom path is harmless. Supply the same path arguments
for apply and verification; the script does not store them. Nonstandard directory
names, symlinked installations and volume roots require manual inspection.

No arguments and `--dry-run` are equivalent. `--apply --yes` is the explicitly
acknowledged noninteractive mode; sudo still needs usable admin credentials.
`--install-only` installs into the location the user selects in the GUI, so include
that location with `--battle-net-path` when verifying a custom installation.

The downloaded installer stays in the private staging directory printed by the
script so asynchronous setup can finish. Delete that directory in Finder only
after the installer has fully quit. Deletion has no automatic rollback; local
WoW settings can be recovered only from a backup the user already made.

Read [cleanup scope and recovery](references/cleanup-scope.md) for path provenance,
shared-data exclusions, nonstandard installations, or failure diagnosis.
