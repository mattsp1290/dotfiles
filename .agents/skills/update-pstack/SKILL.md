---
name: update-pstack
description: Update the local vendored pstack from cursor/plugins, preserve local customizations, and interview the user about conflicting edits or workflow choices. Use for pstack upgrades and upgrade previews, not native plugin installation or model setup.
---

# Update local pstack

Use Python 3 and Git. Resolve [the helper](scripts/update_pstack.py) relative to this skill, including when invoked through an installed link. It fetches `https://github.com/cursor/plugins.git`, subdirectory `pstack`, and pins `main` once per session.

## Prepare

Resolve `$HOME/.agents/pstack` to its owning Git checkout. Confirm the target is that checkout's `.agents/pstack` and read its `AGENTS.md`, `.agents/pstack.local.md`, and `.agents/pstack.upstream.json`. An explicit user-selected checkout must pass the same ownership checks. The current working directory does not select the owner.

Read [the session contract](references/session-contract.md) for command arguments, JSON records, exit codes, and recovery. Use a fresh private session outside the owner checkout under `$HOME/.local/state/update-pstack/sessions/`.

Run the helper's `prepare`, then `status`. Report old and target version/revision, changed areas, preserved local files, and conflicts. Read the prepared diff and relevant staged instructions. Do not run fetched scripts, install dependencies, activate automations, select model roles, commit, or push as part of an update.

For a preview request, stop here. Leave the session available and report its path. A normal updater invocation authorizes applying the complete resolved update. It needs no extra confirmation for clean changes.

## Review and interview

Review changed workflow instructions against local customizations, `.agents/pstack.local.md`, and `.agents/rules/pstack-models.md` when present. Read task-relevant files only. Register semantic conflicts through `review` when a clean textual merge contradicts a concrete local preference, such as a retained shipping rule or chosen model role. A default change is not automatically a conflict if the local override still takes precedence.

Use actual base, local, and upstream evidence. Keep each question focused on behavior, not merge mechanics. Ask at most three related questions at once. For each conflict:

- Identify the file or skill and explain what changes for the user.
- Show a short diff or excerpt and link the full prepared files.
- Recommend a resolution with its consequence.
- Offer keep local, take upstream, or combine when those choices make sense. Describe deletion and discovery collisions explicitly.

An upstream addition that overlaps a local-only file needs an ownership decision even when the bytes match. Explain that taking upstream adopts its future changes and deletions. Keeping local preserves local ownership and can require another decision when relevant upstream evidence changes.

Wait for an explicit answer. Silence, unrelated input, and a preselected suggestion are not answers. Record bulk decisions only for the group actually shown. Continue independent session review while waiting, but apply no live subset. If a free-text answer leaves a material ambiguity, ask one focused follow-up.

Submit answers through `resolve`. For combined edits, write a candidate inside the session and show the result when the answer did not determine it precisely. Check dependent references and helpers together. If the result contradicts another retained instruction, explain the conflict and resolve it before continuing.

After all decisions, review the final staged digest and record completion through `review`. Do not edit `session.json` or invent user answers to bypass a pending conflict. An unchanged durable discovery decision can be reused only while its recorded evidence matches.

## Apply and verify

Run `apply` for the reviewed session. If an input changed after preparation, prepare afresh and reconsider affected decisions. Never silently apply stale answers against a newer upstream commit.

The helper preserves generated dependencies and local-only files, advances pristine upstream metadata, reconciles owned core discovery links, and journals live writes. Shared discovery may physically equal the source skills directory. Do not replace its source aliases with links to themselves. Keep dormant automation skills undiscovered.

Read back `status` and the live manifest, affected files, executable modes, and discovery links. Report the actual old/new revision and version, relevant user decisions, preserved customizations, verification, and session path. Mention when a new agent session is needed to refresh skill discovery.

On failure, inspect `status` and use the contract's recovery procedure. Rollback refuses to overwrite edits made after application. Keep sessions pending when a conflict or recovery decision remains. Never report success while a journal is incomplete.
