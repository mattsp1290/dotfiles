# Cleanup scope and recovery

Checked 2026-09-24. The script's `LIBRARY_PATHS` tuple is the exact maintained
allowlist, applied to both `/Library` and the invoking account's `~/Library`.
The preview prints every candidate, including absent ones. There are no vendor
wildcards, recursive name searches, account deletion, or Trash-emptying steps.

## Provenance

- [Blizzard: deleting Battle.net files](https://us.support.blizzard.com/en/article/34719)
  identifies the Mac agent data in `/Users/Shared/Battle.net`. Resetting it can make
  the launcher forget other games' locations; use **Locate this game** afterward.
- [Blizzard: uninstalling games](https://us.support.blizzard.com/en/article/Uninstalling-Games-with-the-Battle-net-App)
  describes manual removal of an installed game's directory. Server-side player
  progress is separate from local files.
- [Homebrew's Battle.net cask](https://github.com/Homebrew/homebrew-cask/blob/master/Casks/b/battle-net.rb)
  corroborates `/Applications/Battle.net.app`, shared data, several `net.battle`
  preferences/cache paths, the official download ZIP URL, executable permission
  repair, a manual installer, and a Rosetta requirement. Homebrew is not required
  or invoked. Its receipts are not modified.
- [Official Battle.net downloads](https://download.battle.net/en-us/desktop)
  is the recovery source if the endpoint or installer format changes.

Local read-only inspection confirmed `net.battle.app.plist`, launcher bundle ID
`net.battle.app`, and Developer ID team `G847MC6JZ5` for Blizzard Entertainment,
Inc. The script pins that team through codesign and separately asks Gatekeeper to
assess the installer. If Blizzard rotates signing teams, verify the replacement
publisher independently before updating this constant; never skip verification.

Other `/Library` candidates and product-specific Library paths are conservative
exact locations, not a claim that each exists on every Mac. The inaccessible
Blizzard uninstall article 30304 was not used to invent further deletion paths.

## Deliberate boundaries

Default installation targets include system/user Applications, both
`Battle.net.app` and legacy `Battle.net` directories, and `World of Warcraft`.
All editions underneath each WoW root are removed together. Custom/external
roots must be supplied explicitly. Mounted descendants, symlink ancestors or
targets, and broad parent directories are rejected. Symlink entries **inside**
a selected tree are unlinked by rm without following their destinations.

Shared cleanup targets `/Users/Shared/Battle.net` and
`/Users/Shared/Blizzard/Battle.net`. It preserves the enclosing `Blizzard`
directory and any sibling product data. Generic vendor state such as
`Blizzard Entertainment/ClientSdk`, `Blizzard/Telemetry`, error-reporting
preferences, and other games' Library folders stays because ownership is shared
or uncertain. The script does not claim to erase all vendor traces.

It does not inspect other users' private homes, Keychain, third-party addon
managers, arbitrary Downloads folders, backups or snapshots. Known paths plus
explicit custom roots are the scope of verification. A successful `--verify`
alone does not prove this script performed a reset or that login/network issues
are fixed; validate Battle.net launch/sign-in too.

## Failures

| Failure | Action |
| --- | --- |
| Python 3 missing | Install Python 3 using your normal tooling, then rerun preview. |
| Running processes | Quit listed processes in Activity Monitor; rerun. Generic Agent processes are not killed. |
| Symlink, unusual root or mounted descendant | Inspect the installation manually. Do not substitute a broad parent or remove path guards. |
| Download, signature, executable or Gatekeeper failure | Existing installation files have not yet been deleted. Use the official download page or diagnose the reported validation failure. |
| Permission error before cleanup | Resolve access/admin credentials. The script fails closed rather than assuming inaccessible paths are absent. |
| Deletion failure or process reappears | Some targets may already be gone. No rollback occurs. Quit Blizzard software, resolve the cause, preview again, then rerun apply. |
| Installer cannot launch or GUI fails | Use `--install-only` or the official page; no further cleanup is needed just to retry installation. |
| Verification says pending | Finish setup, check the chosen install directory, then rerun `--verify` with any custom launcher path. |

The mutation lock prevents simultaneous script runs, and processes are checked
before staging, immediately before deletion, and after deletion. Keep other
installers, user sessions and file-management tools from changing these trees
during cleanup; this is a personal maintenance script, not an adversarial
filesystem transaction. The retained lock file is normal and does not indicate
an active lock after the process exits.
