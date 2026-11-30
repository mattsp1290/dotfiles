# Replace the global Beads rule with a Beans rule

Status: Ready for implementation. Planning only; no implementation has occurred.

## Application context

```json
{
  "application_context": {
    "has_active_users": false,
    "backward_compatibility_required": false,
    "feature_flags": "not-applicable",
    "confirmation_digest": "05f2e4b356f50babd97f73197ec15e75905ac772ad6099b5d217d31899860612",
    "confirmed_at": "2026-09-13T14:42:01Z"
  }
}
```

The user confirmed that this dotfiles configuration has no active users or external consumers and does not require backward compatibility. No feature flag, migration compatibility path, or staged rollout is required.

## Outcome

Make `bn` the sole shared issue-tracker convention distributed from `.agents/` to the installed Claude Code and Codex rule directories. Remove default `bd` use from the six named shared skills. A subsequent `setup-agent-tools.sh` run must replace installed `beads.md` links with `beans.md` without deleting unrelated user-managed entries.

## Change classification and affected areas

This is a shared agent-instruction and installer reconciliation change. It affects:

- `.agents/rules/`, the source-of-truth rules distributed to user-global Claude Code and Codex directories.
- `scripts/setup-agent-tools.sh`, which links `.agents/rules/` into `$HOME/.claude/rules` and `$HOME/.codex/rules`.
- The six named source-of-truth skills in `.agents/skills/`.
- The tracked `.claude/` compatibility tree only to remove its obsolete `beads.md` duplicate. Repository inspection confirms the installer does not consume this duplicate, so no Claude-specific adapter is required.

## Scope and measurable success

In scope:

- Add `beans.md` with the documented `bn` command conventions and operational rules.
- Retire the global Beads rule and clean stale installer-managed symlinks during installation.
- Convert `big-change`, `new-project`, `bead-swarm`, `handoff`, `ralph`, and `learning-loop` from `bd`/Beads/Dolt semantics to `bn`/Beans semantics.
- Add repeatable static and isolated-installer verification.

Out of scope:

- Changing project-local `AGENTS.md` or `CLAUDE.md`, uninstalling `bd`, changing the Beans hub, or changing unrelated skills.
- Preserving a `.beads/` fallback. The requested target is a shared `bn` default, not runtime dual-tracker selection.

Success is proven when a clean temporary installation has a `beans.md` symlink and no `beads.md` symlink in both target rule directories, the resulting rule has no runnable `bd` instruction, all six source skills contain no whole-word `bd`, and their command examples use commands that `bn prime` documents.

## Repository-grounded findings

- `.agents/rules/beads.md` is the current `bd` source. The installed `$HOME/.claude/rules/beads.md` and `$HOME/.codex/rules/beads.md` are symlinks to it.
- `scripts/setup-agent-tools.sh` calls `link_children` for rules, skills, commands, and hooks. `link_children` adds or overwrites a source child but never removes a link for a deleted source child. Deleting only `.agents/rules/beads.md` would leave the installed conflicting symlinks.
- `link_children` skips non-symlink destination entries. That is the safety boundary that installer cleanup must retain.
- `.claude/rules/beads.md` is a tracked copy, while the actual installed Claude rule is sourced from `.agents/rules/`; this is stale compatibility content, not the global installer source.
- `bn prime` documents the required mappings: `bn dep add CHILD PARENT`, `bn dep tree`, `bn update --claim`, `bn close -r`, `bn children`, `bn status`, `bn sync`, and automatic hub commit/push for mutations. `bn init <remote>` initializes or clones the shared hub; it is not a per-project initializer. `bn` has no `dolt` command.
- The named skills contain `bd` commands and, in `bead-swarm` and `handoff`, embedded-Dolt assumptions. The `ralph` epic filter also parses Beads-specific JSON fields and needs a Beans-native selection approach rather than a word substitution.

## Design decisions

1. Create `.agents/rules/beans.md` as the active global rule and remove `.agents/rules/beads.md`; do not retain a legacy pointer in the globally loaded source tree because a fresh session must load no `bd` rule.
2. Make `link_children` reconcile stale symlinks only when they resolve inside the matching source directory and their source child no longer exists. Before replacing a same-name destination entry, preserve non-symlinks and symlinks outside that source directory, warn, and require owner remediation.
3. Convert the named skills fully to `bn`; do not gate `bd` behind `.beads/`, because that still distributes a default legacy path and fails the desired all-Beans shared behavior.
4. Treat Beans as hub-backed and self-pushing. Replace Dolt pull/push, tracked `.beads` state commits, and embedded-lock recovery with `bn` status/sync/doctor semantics.
5. Keep `.agents/` first. Remove the tracked Claude duplicate because repository inspection confirms the installer links `$HOME/.claude/rules` from `.agents/rules`; do not add a `.claude` copy of the Beans rule.

## Change model

```text
before: .agents/rules/beads.md ──installer──> $HOME/.claude|.codex/rules/beads.md
        shared skills ──default commands──> bd + .beads + embedded Dolt

after:  .agents/rules/beans.md ──reconciling installer──> $HOME/.claude|.codex/rules/beans.md
        shared skills ──default commands──> bn + ~/.beans/hub auto-commit/push
        stale installer-owned beads.md links ──installer──> removed
```

## External request map

The canonical request is `$HOME/.agents/projects/dotfiles/requests/2026-09-13-replace-global-beads-rule-with-bn.md`. Its owner is the dotfiles owner. It is a local dotfiles request, not a dependency on another repository. Demonstrated consumer: `eino-agent` sessions after its tracker cutover. Prospective consumers: the other projects in the Beans hub and the Beans repository. It is non-blocking for the requesting `eino-agent` plan. The response location is `$HOME/.agents/projects/dotfiles/responses/2026-09-13-replace-global-beads-rule-with-bn.md`; the implementation handoff specifies its completion evidence.

## Risks and gates

- Stop if a target rule directory is not a real directory, or if a candidate stale destination link resolves outside the source directory; leave it untouched and report it rather than deleting user-managed state.
- Stop if `bn prime` changes the command surface assumed by the skills; update the plan/implementation mapping from the current prime output before editing.
- The isolated installer test is the release gate because static source edits alone cannot prove removal of existing global symlinks.
- No design decisions remain. The request's external-consumer compatibility concerns are explicitly not applicable per the user-confirmed context. The only execution stop/go gate is the required owner-scoped global install and fresh-session observation after repository checks pass.

## Document map

- [01-rules-and-installer.md](01-rules-and-installer.md): active Beans rule, compatibility cleanup, and safe symlink reconciliation.
- [02-shared-skills.md](02-shared-skills.md): command and lifecycle migration for the six skills.
- [03-verification-and-handoff.md](03-verification-and-handoff.md): validation, response artifact, sequencing, and definition of done.
