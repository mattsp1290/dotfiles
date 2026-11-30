# Pstack update sessions

## Commands

Run `python3 <skill>/scripts/update_pstack.py --help` for the installed interface. Resolve `<skill>` from this skill's real directory. The production helper fixes upstream to `https://github.com/cursor/plugins.git` and fetches `main` once during preparation. Test fixtures inject their own source and home through the Python API, never a production remote override.

| Command | Arguments | Result |
| --- | --- | --- |
| `prepare` | `--dotfiles-root ROOT --session-dir NEW_DIR` | Snapshot and stage a pinned update without live changes. |
| `status` | `--session-dir DIR` | Read session pins, digests, changed paths, conflicts, and phase. |
| `review` | `--session-dir DIR --review-file FILE` | Register semantic conflicts or acknowledge review of the current staged result. |
| `resolve` | `--session-dir DIR --decisions FILE` | Record actual user answers and revise staged results. |
| `apply` | `--session-dir DIR` | Validate and apply the reviewed result through the journal. |
| `rollback` | `--session-dir DIR` | Restore journaled before states conservatively. |

Pass paths as separate quoted arguments. `NEW_DIR` must not exist. Choose a unique child of `$HOME/.local/state/update-pstack/sessions/`. Runtime state must resolve outside the entire owning checkout. This remains true when `$HOME/.agents` links into dotfiles.

Successful commands print JSON to standard output. Operational errors print JSON to standard error. Exit 0 means the command completed, exit 2 means invalid input or stale evidence, exit 3 means a lock or recovery gate blocked progress, and exit 1 means an operational failure. Argument-parser errors use ordinary usage text and exit 2. A successful `prepare` can contain pending conflicts. Its exit code alone does not permit application. Read `pending_conflicts` and complete review first.

The current status record supplies `session_id`, `input_digest`, `staged_digest`, `phase`, base and target pins, `changed_paths`, and `pending_conflicts`. Copy identifiers from that current result. Never invent or reuse digests from another session.

## Review records

Submit an agent-authored JSON file through `review`. A completion record has this shape:

```json
{
  "session_id": "copy from current status",
  "input_digest": "copy from current status",
  "staged_digest": "copy from current status",
  "reviewed_paths": ["skills/example/SKILL.md"],
  "complete": true,
  "conflicts": []
}
```

`reviewed_paths` must cover the current `changed_paths` before completion. Review the actual staged behavior and dependent references before acknowledging them. Completion is accepted only after all conflicts have answers. It binds to the exact staged digest, including modes and deletions.

To register a semantic conflict, set `complete` to false and supply a declaration:

```json
{
  "session_id": "copy from current status",
  "input_digest": "copy from current status",
  "staged_digest": "copy from current status",
  "reviewed_paths": ["skills/example/SKILL.md"],
  "complete": false,
  "conflicts": [
    {
      "paths": ["skills/example/SKILL.md"],
      "message": "Describe the concrete contradiction between local and upstream behavior.",
      "evidence": [
        {
          "path": ".agents/rules/pstack-models.md",
          "sha256": "SHA-256 of the reviewed local file"
        }
      ]
    }
  ]
}
```

Conflict paths are plugin-relative and identify the base, local, and target snapshots to compare. The `evidence` list names prepared owner-relative `.agents/pstack.local.md` and `.agents/rules/pstack-models.md` files. The helper guards the observed evidence against later changes. Do not read auth or environment files to find preferences.

Register a semantic conflict before asking the user about it. Use the returned conflict ID in the answer record. Review declarations cannot choose live write destinations or mutate staged files.

## Decision records

Submit a JSON file through `resolve`:

```json
{
  "session_id": "copy from current status",
  "input_digest": "copy from current status",
  "staged_digest": "copy from current status",
  "decisions": [
    {
      "id": "copy from pending_conflicts",
      "choice": "local",
      "answer": "The user's actual answer, scoped to this conflict."
    }
  ]
}
```

Choices are `local`, `upstream`, `delete`, or `combined`, subject to the conflict's permitted operations. Partial batches are valid. Unknown, duplicate, stale, or wrong-session decisions are rejected. A missing answer stays pending and blocks `apply`.

Replacing a structural obstruction or a real discovery directory can require relocating that exact local entry and preparing again. The helper reports this before live writes. It never recursively replaces a local directory. Explain the bounded repair instead of treating an unsupported upstream choice as an applied resolution.

For `combined`, put the candidate inside the session and add a `files` map:

```json
{
  "skills/example/SKILL.md": {
    "file": "candidates/example-SKILL.md",
    "mode": "100644"
  }
}
```

The map belongs in the decision object's `files` field. Keys are affected plugin-relative paths. Candidate paths are session-relative and must stay inside the session. The supported regular-file modes are `100644` and `100755`. A combined file is not permission to change another path or overwrite a foreign discovery entry.

After resolutions change the staged result, obtain fresh status, inspect the result, and submit a matching completion record. A prior review cannot authorize revised bytes. Resolved decisions remain in history and do not become unanswered just because their chosen result is reviewed again.

## State and ownership

Version-1 sessions contain `session.json`, private raw file snapshots, staged files, and, after application starts, `journal.json`. The authoritative `session.json` is one atomically replaced envelope with `document` and `sha256` fields. Its checksum covers the canonical document bytes. No separate checksum file must agree after a crash. Treat the helper as the only writer of its control records. Use `review` and `resolve` instead of editing `session.json`.

The session records pristine base and target commits, Git trees, versions, file modes and hashes, original manifest bytes, local input fingerprints, staged selections, conflicts, answers, and final review. The live manifest always describes pristine target upstream. A retained local customization therefore remains recognizable during the next update.

Durable owner state under `$HOME/.local/state/update-pstack/owners/` contains the updater lock, recovery pointer, and `local-resolutions.json`. Accepted discovery suppressions, retained local-alias ownership, and local-file ownership decisions survive session cleanup. The optional `protected` map records local/upstream file images by plugin path. Decisions are reused only while relevant local, installed, and upstream evidence matches. Upstream changes elsewhere do not invalidate an unchanged choice. A local-only file colliding with an upstream addition requires an ownership decision even when its bytes and mode match upstream. Keeping local must not silently surrender it to a later upstream deletion.

The helper validates physical discovery directories and deduplicates them. If installed discovery physically equals the source `.agents/skills/`, it performs source operations once and creates no link back to itself. Real local skills and foreign links require an explicit conflict decision.

## Recovery

The phase sequence is `prepared`, `applying`, and `applied`. Rollback uses `rolling-back` and `rolled-back`. Unanswered conflicts remain in `prepared`. State changes and live operations are guarded by locks. A durable active-session pointer blocks another update while application or rollback is incomplete.

A journal saved while the phase is still `prepared` records intent only. No live write starts before the `applying` phase is durable. Rolling back that prepared intent retires it without restoring live files, so it cannot undo a later completed update.

The complete ordered operation list and before-state snapshots are durable before live mutation. Each write has an expected before state and intended after state. Live temporary names and their intended contents are recorded before creation, so rollback can identify its own residue after process termination. Recovery preserves unrelated or altered residue and reports the exact obstruction. The helper reads back the live result before recording success. Multiple files can become visible at different times, so avoid updating while another agent is executing pstack helpers.

After a failure, run `status` on the reported session. Run `rollback` to restore the journaled before states. A current path matching its before state is already restored. A current path matching its after state can be restored. A third state indicates a later edit, and rollback stops at that path without overwriting it. Resolve that divergence explicitly, then rerun rollback.

Keep an incomplete session and its snapshots. Never remove its recovery pointer to bypass the gate. A completed session may be removed after its result is no longer needed. Preserve durable owner resolution state. No automatic cleanup or scheduler runs.
