# Trusted agent execution

Launch agents with their normal tools and direct access to the target checkout.
Use `claude --dangerously-skip-permissions`,
`codex exec --dangerously-bypass-approvals-and-sandbox` (alias `--yolo`), and
`grok --permission-mode bypassPermissions --sandbox disabled`.
For native subagents use normal agent mode (`readonly: false` when supported).
Preserve user configuration, MCPs, web access, and tool availability. Do not
create restricted source bundles, temporary source copies, empty workspaces,
tool allowlists/denylists, or read-only sandboxes for planning or review.
Agents choose which tools, tests, and probes their task needs. A task can still
require a review or proposal without implementation; communicate that as an
instruction rather than removing capabilities. Independent reviewers must not
read each other's reports or recursively run the enclosing panel.

Give every seat the same request, repository path, revision, scope, and relevant
file pointers. A concise brief is useful orientation, not a substitute for the
checkout or a requirement to embed every source file. Keep subscription routing
and model requirements. CLI flags do not override the calling host's policies.

For a planning, research, or review phase expected to leave source unchanged,
record state before launching and verify it after **all** agents finish, before
the lead edits anything. Resolve this shared directory through the installed
skill's real path. For example:

```sh
python3 <shared-dir>/repository_state.py snapshot --repo /absolute/repo \
  --out /outside/repo/before.json --exclude /absolute/repo/reviews/this-run
python3 <shared-dir>/repository_state.py verify \
  --before /outside/repo/before.json --out /outside/repo/verification.json
```

Exclude only declared report/artifact paths. The helper hashes tracked and
nonignored untracked contents, modes, symlinks and submodule state, plus branch,
HEAD and index entries. It preserves existing dirty state and detects further
edits even when `git status` has the same filenames. No source is copied.
Ignored build/cache outputs and external services are outside this check; use
task-specific checks for those when needed. This is before/after verification,
not an audit of transient edits. Keep output files outside the checkout or in
the declared artifact path. Quiesce other writers during the phase.

If verification fails, preserve reports and changes, mark the phase incomplete,
and report the changed paths or verification error. Do not automatically reset,
stash, clean, commit, or hide the changes. Review them before continuing.
For implementation/fix agents, inspect their actual diff against the assigned
scope and run appropriate checks; expected edits are their deliverable.
