# Rules and installer reconciliation

## Goal and prerequisite

Replace the source-of-truth global rule and make the existing installer converge old installations. Start after reading the current `bn prime` output; it is the command contract for this work.

## Work package 1: active rule and compatibility tree

Change surface:

- `new .agents/rules/beans.md`, anchored in the existing `.agents/rules/` directory.
- `existing .agents/rules/beads.md`: remove.
- `existing .claude/rules/beads.md`: remove. `git ls-files` and the installer show it is an obsolete duplicate rather than a Claude-required adapter.

Write the Beans rule in the current Beads-rule shape, but use only documented `bn` behavior:

- Core daily commands: `ready`, `list`, `show`, `create`, `update --claim`, `close -r`, `delete`, `dep add/remove/tree/cycles`, `children`, `blocked`, `status`, `sync`, and `doctor`.
- Creation examples use short titles, details in `-d`, priority/type/label flags, and `--silent` for ID capture.
- State that `bn dep add CHILD PARENT` makes the child blocked until the parent closes, and prohibit cycles.
- Require serialized mutating `bn` operations because the hub has a lock. On lock or Git failure, use the documented exit status and `bn sync`/`bn doctor` recovery path; do not use raw hub Git writes as a substitute.
- State that mutations commit and push the hub themselves. Explain that `bn init <remote>` is only for creating or cloning the shared hub, never for initializing an individual project. Do not add `bd init`, `bn dolt`, manually commit hub state, or a `.beads/` workflow.
- Include `bn` project resolution and `--project` only where a skill needs a non-current project. Do not make every command override project resolution.

Acceptance:

- `rg -nw '\\bbd\\b' .agents/rules` returns no matches.
- The rule contains no `bd init`, `bd dolt`, `.beads`, or embedded-Dolt instruction.
- The rule accurately states the documented child/parent dependency direction and automatic hub-push lifecycle.

## Work package 2: installer convergence

Change surface: `existing scripts/setup-agent-tools.sh`, function `link_children` and the calls made by `link_claude_agent_config` and `link_codex_agent_config`.

Add `new tests/test_setup_agent_tools.sh`, anchored in the existing `tests/` directory, as the durable POSIX-shell regression test for this behavior. It must be executable directly and clean its temporary workspace with `trap`.

Change the existing creation and reconciliation flow in `link_children` so it handles destination ownership safely. Do not retain the current unconditional `rm` when `target_dir` is a symlink. A target directory must be an actual directory; if it is a symlink, regular file, or another non-directory entry, emit a warning, leave it intact, return failure, and propagate that failure through `link_claude_agent_config`, `link_codex_agent_config`, and `setup_agent_tools`. For every source child of a valid target directory, inspect a same-name destination entry before `ln -snf`: overwrite only an installer-owned link that resolves to the expected source child or another direct child of the same `source_dir`. If the same-name entry is a non-symlink or a symlink outside `source_dir`, emit a warning, leave it intact, and do not claim installation succeeded for that child. Then identify stale destination symlinks safely. For each direct child in `target_dir`:

1. Skip non-symlinks and preserve them.
2. Resolve the symlink target without following an absent final component ambiguously.
3. Only consider it installer-owned when its resolved target is a direct child of the current `source_dir`.
4. If that source child no longer exists, unlink the destination symlink. Otherwise leave it for the normal `ln -snf` pass.

Use portable shell tools compatible with the script's `/bin/sh` shebang. Do not recursively delete target directories, delete unknown symlinks, or change the default `$HOME/git/dotfiles/.agents` source-root behavior. This makes a future source removal, including `beads.md`, remove only its known installed link from `$HOME/.claude/rules` and `$HOME/.codex/rules` when `setup_agent_tools` runs.

Acceptance:

- The new test creates a temporary `HOME`, sets `DOTFILES_AGENT_ROOT` to a fixture source root, and sources `scripts/setup-agent-tools.sh` with POSIX `.`.
- Before invoking `setup_agent_tools`, the test overrides `install_claude_code` and `install_codex` with no-op shell functions. This prevents an installer test from reaching the network or changing the host toolchain.
- A clean fixture seeds installer-owned stale `beads.md` links in both target rule directories plus an unrelated external-target symlink and a regular-file sentinel. It asserts exact Beans-link targets, stale-link removal, and preservation of both sentinels after two `setup_agent_tools` runs.
- A collision fixture seeds a same-name external-target `beans.md` symlink in each target rule directory. It asserts preservation and the expected warning rather than an overwrite. This collision is a failed installation gate until the owner resolves it; it must not falsely pass as a Beans installation.
- Target-directory fixtures seed both an external-target `rules` symlink and a regular-file `rules` collision. They assert neither is altered, the installer reports failure, and no later setup function masks that failure.
- The test exits nonzero on any failed assertion and cleans every temporary path through its `trap`.

## Dependencies, risks, and exclusions

Work package 1 supplies the source tree that package 2 reconciles. Do not run the production setup script as verification because it mutates the developer's global configuration; run `sh tests/test_setup_agent_tools.sh` instead. The installer behavior applies to commands, hooks, rules, and skills because they all use `link_children`, so the fixture must also establish that no unrelated destination links are pruned.
