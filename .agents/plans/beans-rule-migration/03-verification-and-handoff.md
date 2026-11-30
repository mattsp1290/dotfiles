# Verification and execution handoff

## Ordered work packages

1. Complete [rules and installer reconciliation](01-rules-and-installer.md) work package 1: add the Beans rule and remove obsolete repository rule copies.
2. Complete work package 2: make `link_children` converge installer-owned stale links and validate it in a temporary home.
3. Complete [shared skill migration](02-shared-skills.md) work packages 3 through 5. These three may run in parallel only after the rule terminology is settled; merge and inspect them together.
4. Run the integration gates below and correct only migration-related failures.
5. Write the request response at `$HOME/.agents/projects/dotfiles/responses/2026-09-13-replace-global-beads-rule-with-bn.md`. State completion only after all gates pass; otherwise record the exact blocker and remediation owner.

## Verification gates

Run these from the dotfiles repository after implementation:

1. Static legacy scan: `rg -ni '\\bbd\\b|\\bbv\\b|\\.beads|dolt|beads|--append-notes' .agents/rules .agents/skills/big-change/SKILL.md .agents/skills/new-project/SKILL.md .agents/skills/bead-swarm/SKILL.md .agents/skills/handoff/SKILL.md .agents/skills/ralph/SKILL.md .agents/skills/learning-loop/SKILL.md`. Expected result: no matches.
2. Beans recovery-surface scan: inspect each changed `bead-swarm` claim, release, blocked, partial-work, no-push, close, and show/list snippet against `bn update --help`, `bn note --help`, `bn reopen --help`, and `bn prime`. Exercise the snippets in a disposable Beans fixture, including a simulated exit-code-4 hub-lock response. Expected result: no unsupported flag or status, no manual hub commit/push, and a bounded recovery instruction for each case.
3. Beans surface review: compare every `bn` invocation in the new rule and six skills with a fresh `bn prime`/`bn --help` output. Resolve an unsupported command, option, status, or JSON field before merging.
4. Installer fixture: run `sh tests/test_setup_agent_tools.sh`. The new isolated test sets temporary `HOME` and `DOTFILES_AGENT_ROOT`, sources the installer, overrides its two network installer functions before `setup_agent_tools`, and proves both a clean installation (stale installer-owned links, external-link and regular-file sentinels, then exact targets/removals after two runs), same-name external `beans.md` collision preservation with a warning, and external-symlink/regular-file target-directory collisions that fail without mutation.
5. Ralph hierarchy fixture: in a disposable Beans hub, create a parent epic, nested sub-epic, ready grandchild, blocked descendant, and an epic with no ready descendants. Run the migrated selector and prove it selects only the ready grandchild, reports the empty set without falling back to global ready work, and uses only documented JSON fields.
6. Required owner-scoped global install and fresh-session evidence: after gates 1–5 pass, run the repository's setup entry point or `setup_agent_tools` against the real `$HOME`. Verify that `$HOME/.claude/rules/beans.md` and `$HOME/.codex/rules/beans.md` resolve to `.agents/rules/beans.md` and neither target directory has `beads.md`. Open a fresh Claude Code session rooted at `~/git/eino-agent`, inspect its loaded user-global instructions, and confirm Beans is present and no `bd` rule is loaded. This is the required user-visible acceptance gate; do not substitute file inspection alone. If the owner declines or this install cannot run, describe repository changes as complete but the request response as pending; do not write a completion response.

## Rollback and recovery

The user confirmed no backward-compatibility requirement. If the installer fixture exposes unsafe pruning, revert only the installer reconciliation change and retain the new rule/skill edits while revising the cleanup logic. If a real global installation has unexpected rule links, restore it by rerunning the previously committed setup script or manually recreating only the known source-linked rule; do not delete the whole `$HOME/.claude/rules` or `$HOME/.codex/rules` directory. If a Beans command is unavailable, stop before tracker mutation and use `bn doctor`/`bn sync` evidence to diagnose it.

## Definition of done

- `.agents/rules/beans.md` is the only shared tracker rule, and `.agents/rules/beads.md` no longer exists.
- A setup rerun removes stale installer-owned `beads.md` symlinks and adds `beans.md` links for Claude Code and Codex without touching unrelated user files.
- Each named `.agents` skill is Beans-native and has no runnable or default `bd` path.
- The documented static scans, command-surface review, fixture, and fresh Claude session acceptance gate pass.
- The response document records the results, links to the implementing revision, and preserves the request's non-blocking `eino-agent` impact statement.

## Deferred work

Project-local tracker overrides in `eino-agent` and other repositories are owned by those repositories. Removing or uninstalling the `bd` binary is intentionally deferred and out of scope.
