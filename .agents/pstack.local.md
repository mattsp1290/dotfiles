# Set up pstack

## Install on a new machine

Clone this repo into `~/git/dotfiles`. Run `./setup.sh` on macOS or
`./setup-linux.sh` on Linux. Both scripts call `scripts/setup-agent-tools.sh`.

The helper links `~/.agents/pstack` to this checkout's complete plugin source.
It also links the core skills into `~/.agents/skills`, `~/.claude/skills`, and
`~/.codex/skills`. The checked-in skill links are relative, so the repo can move
between machines without changing them.

## Link an existing installation

To update agent links without running package installers, run:

```sh
cd "$HOME/git/dotfiles"
. ./scripts/setup-agent-tools.sh
link_shared_agent_config && link_claude_agent_config && link_codex_agent_config
```

The helper preserves real files and directories at link destinations and
reports collisions. Resolve the reported collision, then rerun the command.
Repeated runs preserve unrelated content.

If `~/.agents` already points to this checkout's `.agents`, the helper leaves
the source directories intact. If it points to another checkout, the helper
stops before writing through it. Choose which dotfiles checkout owns that
machine's agent configuration before replacing an existing root link.

On a Datadog machine, use the Datadog dotfiles setup to retain work skills and
running program state. This personal copy is independent and needs no work
checkout or Datadog credentials.

## Start a task

Start a new agent session after installation. In Codex, select the imported
`pstack:poteto-help` or `pstack:poteto-mode` skill. For example:

```text
Use $pstack:poteto-mode to implement this feature and verify its behavior.
```

The local skill directory is `~/.agents/skills/poteto-mode`. This repo has no
legacy mode loader, so that link points directly to the upstream mode.

For Cursor's native plugin installation and model setup, follow the
[upstream setup guide](pstack/docs/guide/01-setup.md). For Claude Code's native
plugin installation, use the same guide and its
[Claude Code adapter](pstack/docs/harness/claude-code.md).
Avoid loading both a native plugin and these loose skill links in the same
tool if that creates duplicate commands.

The links expose skills and supporting files. They do not register native
plugin agents, configure model roles, or enable cloud agents and automations.
This upstream snapshot has no Codex adapter. Its Cursor tool names, model
defaults, and separate `cursor-team-kit` dependencies remain as shipped.
Use each tool's available capabilities when you run the skills.

## Customize the source

Edit files under `.agents/pstack/` and commit the changes in this repo.
Keep host-specific installation code in `scripts/setup-agent-tools.sh`.
Preserve the upstream license.

`pstack.upstream.json` records the imported `cursor/plugins` version, revision,
subtree, file hashes, modes, and core discovery links. It describes pristine
upstream even when the local tree contains customizations.
Benny automation skills remain in the plugin source and are not
global discovery links.

To check the imported tree and core skill count after staging, run:

```sh
git write-tree --prefix=.agents/pstack/
find .agents/pstack/skills -name SKILL.md | wc -l
```

## Update pstack

Invoke `$update-pstack` to fetch current upstream and merge it with the local
tree. Ask for a preview to inspect an update without applying it. The skill
stages all changes before touching the live tree and interviews you about
conflicting edits, discovery links, and concrete workflow preferences.
Clean changes proceed without an extra confirmation.

The updater preserves local-only files, generated dependencies, model settings,
and unrelated skills. It advances `pstack.upstream.json` from pristine upstream
and keeps local resolutions visible to subsequent updates. Accepted discovery
choices persist independently of completed-session cleanup.

Sessions and recovery journals live under `$HOME/.local/state/update-pstack/`,
outside the checkout. If an update stops, inspect its status and follow
[the session contract](skills/update-pstack/references/session-contract.md).
Rollback restores journaled changes only while their current state still
matches the applied result. It preserves later edits and reports a conflict
instead of overwriting them.

Start a new agent session after adding or removing skills so discovery refreshes.
Setup does not update pstack automatically. The updater neither commits nor
pushes changes and does not manage native Cursor plugin installations.

## Trusted agent execution

Preserve [the shared agent execution policy](skills/_shared/trusted-agents.md)
when updating upstream skills, with two exceptions. Keep the upstream read-only
agent for `/how` and the read-only cross-judge for `/arena`. Arena requires a
different vendor for judging and skips the judge if none is available.
`inherit-parent` and `auto` are ineligible for that role.

All other CLI agents and native subagents keep normal
tools and real checkout access. Claude uses `--dangerously-skip-permissions`,
Codex uses `--dangerously-bypass-approvals-and-sandbox` (`--yolo`), and Grok uses
`--permission-mode bypassPermissions --sandbox disabled`. Native agents use
normal agent mode (`readonly: false` where supported). Planning/review task
instructions can require no source edits; verify that afterward with the shared
repository state helper. Do not reintroduce read-only modes, stripped tool or
MCP configuration, or special source bundles. Preserve these local preferences
through semantic review even when an upstream textual merge is clean.
