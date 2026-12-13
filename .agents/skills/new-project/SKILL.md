---
name: new-project
description: Interactive planner that walks through questions and produces a project task plan in docs/prompts/
user-invocable: true
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Agent
---

# /new-project -- Interactive New Project Planner

Follow [trusted agent execution](../_shared/trusted-agents.md) for all CLI and native agent launches, including before/after repository verification for phases expected to leave source unchanged.

You are helping the user plan a new project using the template below. Your job is to walk through each placeholder section, collect answers interactively, and produce a completed prompt file.

## Setup

1. Use the template provided in the "Template" section below
2. Determine the **project name** from the basename of the current working directory
3. Determine today's **date** in YYYY-MM-DD format

## Collecting Information

You will ask the user **4 questions**, one at a time. Wait for the user's response before moving to the next question. Keep your questions concise.

If the user provided arguments (shown below), use them as the pre-filled **Project Description** — show it to the user for confirmation rather than asking from scratch.

**User arguments:** $ARGUMENTS

### Question 1: Project Description

- If `$ARGUMENTS` is non-empty, show: "I'll use this as the project description: **{$ARGUMENTS}** — want to adjust it, or is that good?"
- If `$ARGUMENTS` is empty, ask: "Describe the project you want to build."

### Question 2: Links to Relevant Documentation

Ask: "Any links to relevant docs, APIs, design docs? (enter 'none' to skip)"

If the user says "none", "no", "n/a", or similar, use `N/A`.

### Question 3: Technical Stack

Ask: "What's the technical stack? (languages, frameworks, databases, etc.)"

### Question 4: Specific Requirements

Ask: "Any specific requirements? (auth, performance targets, accessibility, integrations, etc.) Enter 'none' to skip."

If the user says "none", "no", "n/a", or similar, use `N/A`.

## Generating the Output

Once you have all 4 answers, fill in the template. The template has four sections each containing `{PLEASE FILL THIS OUT}` — replace each one with the matching answer based on section heading:

1. Under `### Links to Relevant Documentation` — replace `{PLEASE FILL THIS OUT}` with the links answer (or N/A)
2. Under `### Project Description` — replace `{PLEASE FILL THIS OUT}` with the project description
3. Under `### Technical Stack` — replace `{PLEASE FILL THIS OUT}` with the technical stack
4. Under `### Specific Requirements` — replace `{PLEASE FILL THIS OUT}` with the specific requirements (or N/A)
5. In the Example Output script section, replace:
   - `{PROJECT_NAME}` with the project name (from cwd basename)
   - `{DATE}` with today's date

## Saving the File

1. Convert the project description to **kebab-case** for the filename (lowercase, spaces/special chars to hyphens, collapse multiple hyphens, trim leading/trailing hyphens, max 60 chars)
2. Create the directory `docs/prompts/` if it doesn't exist (use `mkdir -p`)
3. Save the completed template to `docs/prompts/<kebab-case-name>.md`

## GPT Review Loop

After the plan file is saved, run an opt-out GPT review pass so ChatGPT can catch gaps before the plan is turned into a Beans task graph. The loop iterates up to 3 rounds, applying user-approved edits between rounds.

### Opt-in gate

Ask the user exactly:

```
Run a GPT review pass on this plan? (Y/n)
```

- Blank or `Y`/`y`/`yes` → proceed to step 1 below.
- `n`/`no`/`skip`/`stop`/`done`/`good enough`/`exit` (case-insensitive) → print `Review loop exited by user. Plan file is saved and ready.` and return to the "Final Output" section. Do **not** create any state file or temp prompt file.

### Loop state

The loop spans multiple `Bash` invocations and user turns. Each `Bash` call is a fresh shell, so you cannot rely on shell variables across turns. Persist every round-spanning value to `/tmp/plan-review-state-<FRESH_KEY>.json` and re-read it at the start of each round. Re-read it if your own context is ever compressed mid-loop.

**State file schema** (initial values shown):
```json
{
  "schema_version": 1,
  "fresh_key": "<FRESH_KEY>",
  "plan_path": "/abs/path/to/docs/prompts/<kebab>.md",
  "kebab": "<kebab>",
  "skill": "new-project",
  "round": 1,
  "phase": "awaiting_first_gpt",
  "pending_concerns": [],
  "pending_concern_index": 0,
  "last_raw_response": "",
  "accepted_edits": [],
  "declined_suggestions": [],
  "user_extra_concerns": []
}
```

`phase` progresses through `awaiting_first_gpt` → `processing_concerns` → `awaiting_signoff` → `awaiting_user_concerns` → `done`. Write the file after **every** user decision: y/n per edit, decline reason, user-extra concern, signoff answer. If at any round-start you find the state file absent, truncated, or invalid JSON, print `Plan review state file corrupt or missing; aborting review loop. Plan file is saved and ready.` and exit the phase without recovery attempts.

### Loop steps

1. Read `docs/prompts/<kebab>.md`. If `wc -c` reports `>= 102400` bytes, print `Plan file exceeds 100 KB; skipping GPT review to avoid argument-size limits. Plan file is saved and ready.` and exit the phase.
2. Compute a unique fresh session key using Bash:
   ```bash
   FRESH_KEY="plan-review-<kebab>-$(date +%Y%m%d%H%M%S)-$$-$(printf '%04d' $RANDOM)"
   ```
3. Check for pre-existing `/tmp/plan-review-state-<FRESH_KEY>.json`. On (extremely unlikely) collision, regenerate the random suffix up to 3 times; after 3 collisions, print the corrupt-state abort message and give up.
4. Initialize the state file with the schema above.
5. Write the **first-turn review prompt** (template at bottom of this phase) to `/tmp/review-prompt-<FRESH_KEY>.txt`. Inline the full current contents of `docs/prompts/<kebab>.md` verbatim at the designated slot. Do not overwrite the JSON state file with prompt text.
6. Spawn two subagents in normal agent mode with real checkout access in parallel using the prompt file contents. Each subagent must return exactly `APPROVED` or a numbered concern list matching the template, with no file edits.
7. Reconcile their responses into a single concern list. If both return `APPROVED`, proceed to the signoff gate. If either returns concerns, store the merged concerns in `pending_concerns` with source labels and set `phase: "processing_concerns"`.
8. Show the reconciled response verbatim to the user and print `[Round <ROUND>/3]`. Save the raw reconciled text to `last_raw_response` in the state file.
9. If either response is malformed, either (a) interpret it conservatively as concerns when the intent is clear, (b) ask the user to paste a corrected response in the expected format, or (c) exit the review loop and report that the plan file is saved but review did not complete.
     A malformed round that resolves via `(a)` or successful `(b)` **still counts as round `<ROUND>`'s review turn** for the 3-round cap. `(c)` does not increment anything.
10. **Edit proposal loop**. For each concern from `pending_concern_index` forward:
    - Propose one concrete edit. For concerns that need multiple disjoint edits, propose them as one bundled unit (one `y/n` for the whole bundle). For concerns already satisfied by earlier edits or genuinely out of scope, propose a **no-op** ("no change — already satisfied by <prior edit> / out of scope because <reason>").
    - Ask `Apply this edit? (y/n/skip-rest)`.
      - `y`: apply via the `Edit` tool (or record the no-op), append `{concern, change}` to `accepted_edits`, advance the index, persist state.
      - `n`: ask `Why decline this suggestion?`, append `{suggestion, reason}` to `declined_suggestions`, advance the index, persist state.
      - `skip-rest`: mark all remaining concerns declined with reason `user skip-rest`, advance to step 11.
    - **Whole-loop exit precedence** applies to every prompt that takes user input (the y/n/skip-rest question, the decline reason, the signoff gate, the user-extra-concerns paste, the malformed-response paste). If the input (lowercased, trimmed) equals `done`, `good enough`, `exit`, `stop`, or `skip`, save state and print `Review loop exited by user. Plan file is saved and ready.` then exit. A literal `n` at y/n/skip-rest is **not** an exit (it's a decline). Case-insensitive match. If the user genuinely wants a decline reason of `stop`, they type `reason: stop` — strip a leading `reason: ` before the exit-phrase check.
11. **Round-cap gate**: immediately before any potential next review round, if `ROUND >= 3`, do not run another turn — print `Review loop hit the 3-round cap. To re-review, re-run /big-change (or /new-project) on the same plan and opt into the loop again; a fresh review session will be created.` and exit the phase. This check fires from three call sites: after step 10 finishes, after the user answers `more` at the signoff gate, and after a malformed `(b)` paste.
12. **Continuation round**: increment `ROUND`, persist state, write the **continuation-turn prompt** (template below) to the same `/tmp/review-prompt-<FRESH_KEY>.txt` (overwriting the prior round). Include the full current contents of `docs/prompts/<kebab>.md` inlined AND the full accumulated `accepted_edits`, `declined_suggestions`, and `user_extra_concerns` across the whole loop. Then repeat steps 6-9 for the next review round.

### Signoff gate (APPROVED path only)

Print exactly:

```
Approved on round <ROUND>. Anything else you want to add, or are we done? (done/more)
```

- `done` (or any whole-loop exit phrase) → print `GPT review converged on round <ROUND>. Plan file is final.` and exit successfully.
- `more` → first check the round-cap gate (step 11). If `ROUND >= 3`, exit with the cap message. Otherwise set `phase: "awaiting_user_concerns"`, collect a multi-line input terminated by a line equal to `END` (with exit-phrase precedence on every input line). Each non-empty, non-exit, non-terminator line becomes `{text, round_raised: <ROUND+1>}` appended to `user_extra_concerns`, and also populates `pending_concerns` with `origin: "user_more"`. After collection, go to step 10 to propose edits for the user concerns. If the user accepts zero edits, the next continuation round still increments `ROUND` and is still subject to the cap; the continuation prompt records each user concern as `<concern> — noted but no edit was applied (user declined all proposed edits)`.

### Review prompt templates

Substitute the phrase **new project** for the `[big change | new project]` marker below — this is a render-time substitution specific to this skill.

**First-turn template** (write to `/tmp/review-prompt-<FRESH_KEY>.txt`):

```
You are critiquing a planning document. Use the actual checkout and whichever
tools or probes you need. Return your findings as text without editing files
or implementing changes. Do not propose rewrites of the plan.

The plan below will later drive an autonomous agent to generate a Beans task
graph for a new project. Your job is to catch gaps BEFORE task creation.

Plan contents:
---
<INLINE FULL CURRENT CONTENTS OF docs/prompts/<kebab>.md HERE>
---

Evaluate for:
- Ambiguity or missing constraints
- Unclear or unmeasurable success criteria
- Missing affected areas, stakeholders, or dependencies
- Scope sanity — is this a single coherent change, or should it be split?
  (Soft signal. Do NOT reject large plans on task count alone.)
- Tech-stack or architectural concerns
- Anything a future implementer would have to guess at

Respond with EXACTLY ONE of these two formats — nothing else:

FORMAT A — no concerns:
APPROVED

(The single word APPROVED, on its own line, with no preamble and no text after it.)

FORMAT B — concerns:
1. <first concern, one paragraph>
2. <second concern, one paragraph>
3. ...

(A contiguous numbered list starting at 1., each item on its own line, no
preamble before item 1, no summary after the last item.)

Do not mix formats. Do not add prose outside these two shapes.
```

**Continuation-turn template** (round 2+, overwrite the same temp file):

```
Tools are denied. Respond with TEXT only.

Since your last review, here is the full decision history for this loop
(accumulated across all rounds so far):

Accepted and applied (edits the user accepted from your prior suggestions):
- <bullet per accepted edit: short description of the change>
  [omit entire "Accepted" section if list is empty]

Declined (settled constraints — do NOT raise these again):
- <bullet per declined suggestion: "<original suggestion> — declined because <reason>">
  [omit entire "Declined" section if list is empty]

User-added concerns (not from your prior feedback, but requested by the user):
- <bullet per user concern and the resulting edit>
  [omit entire "User-added" section if list is empty]

Here is the FULL CURRENT plan with all edits applied. Re-review from scratch:
---
<INLINE FULL CURRENT CONTENTS OF docs/prompts/<kebab>.md HERE>
---

Treat every item in the "Declined" list as a settled constraint and do not
re-raise it. Respond with EXACTLY ONE of:

FORMAT A: APPROVED (on its own line, no other text)
FORMAT B: A contiguous numbered list of REMAINING concerns (1., 2., 3., ...)
```

Empty sections are omitted entirely — do not emit `(none)` placeholders.

## Final Output

After saving (and completing the GPT review loop, if run), tell the user:

- The file path where it was saved
- A brief summary of the project plan
- If the review loop ran, a one-line summary of the outcome (converged on round N, capped at 3, skipped on error, user-exited)
- Suggest next step: "You can now run this prompt with Claude to generate your beans task graph."

## Template

# Project Planning with Beans

## Agent Instructions

You are an expert software architect creating a comprehensive task breakdown. This task graph will be executed by AI agents working in parallel, coordinated through MCP Agent Mail with file reservations to prevent conflicts.

<quality_expectations>
Create a thorough, production-ready task graph. Include all necessary setup, implementation, testing, and documentation tasks. Go beyond the basics - consider edge cases, error handling, security considerations, and integration points. Each task should be specific enough for an agent to execute independently without ambiguity.
</quality_expectations>

## Project Information

### Links to Relevant Documentation
{PLEASE FILL THIS OUT}

### Project Description
{PLEASE FILL THIS OUT}

### Technical Stack
{PLEASE FILL THIS OUT}

### Specific Requirements
{PLEASE FILL THIS OUT}

---

## Your Task

Analyze this project and create a comprehensive **Beans task graph** using the `bn` CLI. Beans provides dependency-aware, conflict-free task management for multi-agent execution.

---

<critical_constraint>
Your ONLY output is a bash shell script containing `bn create` and `bn dep add` commands. Do NOT use `bn add` — the correct command to create a bead is `bn create`. Use `bn dep add` for dependencies between task beans. Do not implement anything yourself.

The script MUST create a single parent **epic** first (`bn create -t epic`) and parent **every** task bead to it via `--parent "$EPIC"`, so the whole project is one trackable rollup. The epic is an organizational rollup only — never make it a blocking dependency (do NOT `bn dep add` to or from the epic; `bn dep add` is for real ordering edges between task beans, and a blocking edge on an epic both excludes it wrongly and inverts `bn dep tree`). Membership is the `--parent` relationship, nothing else.
</critical_constraint>

## Output Format

Generate a shell script that creates the full task graph. The script should:

1. **Initialize Beans** (if not already initialized)
2. **Create one parent epic** (`bn create -t epic`) representing the whole project, capturing its ID into `$EPIC`
3. **Create all task beans** with appropriate priorities, each parented to the epic via `--parent "$EPIC"`
4. **Establish dependencies** between task beans (ordering edges only — never to or from the epic)

### Example Output

```bash
#!/bin/bash
# Project: {PROJECT_NAME}
# Generated: {DATE}

set -e

echo "Creating project beans..."

# ========================================
# Parent epic — every task below is parented to it (--parent "$EPIC").
# The epic is an organizational rollup: it is NEVER given a blocking dep
# (no `bn dep add` to or from it) and is never dispatched as work itself.
# ========================================

EPIC=$(bn create "Epic: {PROJECT_NAME}" -t epic -p 0 --silent)
bn update "$EPIC" --status in_progress   # rollup, not dispatchable work — keep it out of `bn ready`

# ========================================
# Phase 1: Project Setup & Infrastructure
# ========================================

SETUP_VITE=$(bn create "Initialize project with Vite + React + TypeScript" -p 0 --parent "$EPIC" --silent)

SETUP_LINT=$(bn create "Configure ESLint, Prettier, and TypeScript strict mode" -p 1 --parent "$EPIC" --silent)
bn dep add $SETUP_LINT $SETUP_VITE

SETUP_TAILWIND=$(bn create "Set up Tailwind CSS with design system tokens" -p 1 --parent "$EPIC" --silent)
bn dep add $SETUP_TAILWIND $SETUP_VITE

SETUP_TESTING=$(bn create "Configure testing framework (Vitest + Testing Library)" -p 1 --parent "$EPIC" --silent)
bn dep add $SETUP_TESTING $SETUP_LINT

# ========================================
# Phase 2: Core Architecture
# ========================================

API_CLIENT=$(bn create "Implement API client with error handling and retries" -p 0 --parent "$EPIC" --silent)
bn dep add $API_CLIENT $SETUP_VITE

STATE_MGMT=$(bn create "Set up global state management (Zustand/Jotai)" -p 0 --parent "$EPIC" --silent)
bn dep add $STATE_MGMT $SETUP_VITE

AUTH_CONTEXT=$(bn create "Create authentication context and hooks" -p 0 --parent "$EPIC" --silent)
bn dep add $AUTH_CONTEXT $STATE_MGMT
bn dep add $AUTH_CONTEXT $API_CLIENT

# ... continue for all phases ...

echo ""
echo "Bead graph created! View with:"
echo "  bn show $EPIC          # The parent epic and its rollup"
echo "  bn children $EPIC      # All task beans under the epic"
echo "  bn ready              # List unblocked tasks (the epic itself is not work)"
```

---

## Bead Creation Guidelines

### Epic / Hierarchy (REQUIRED)
- Create exactly **one parent epic** for the whole project: `EPIC=$(bn create "Epic: <project summary>" -t epic -p 0 --silent)`.
- Parent **every** task bead to it: add `--parent "$EPIC"` to every `bn create`.
- The epic is a **rollup, not work**: never `bn dep add` to or from it. Membership is `--parent`; `bn dep add` is reserved for real ordering edges *between task beans*. A blocking edge on an epic wrongly keeps it out of (or drops it into) `bn ready` and inverts `bn dep tree`.
- **Keep the epic out of `bn ready`** by marking it active right after creation: `bn update "$EPIC" --status in_progress`. `bn ready` excludes `in_progress`/`blocked`/`deferred`/`hooked`. Do **not** rely on `--exclude-type epic` — that flag is ineffective on some `bn`/`bn` builds, whereas status-based exclusion works everywhere.
- For very large projects you MAY use phase sub-epics (each `--parent "$EPIC"`, each with its own children), but a single top-level epic is the default and is sufficient for most projects.

### Priority Levels
- `-p 0` = Critical (blocking other work)
- `-p 1` = High (important but not blocking)
- `-p 2` = Medium (standard work)
- `-p 3` = Low (nice to have)

### Dependency Rules
1. Never create cycles
2. Every bead should have a clear dependency chain back to setup tasks
3. Use `bn dep add CHILD PARENT` (child depends on parent completing first)
4. Parallel work should share a common ancestor, not depend on each other
5. `bn dep add` is for ordering edges **between task beans only** — never use it to attach a task to the epic (that is `--parent`), and never add a blocking edge to or from the epic

### Task Granularity
- Each bead should be completable in **under 750 lines of code**
- Tasks should be atomic enough for one agent to complete without coordination
- If a task requires multiple file areas, consider splitting by file area

---

## File Reservation Planning

For each major work area, note the file patterns that will need exclusive reservation:

```bash
# Example reservation notes (add as bead descriptions)
# Auth work: src/auth/**, tests/auth/**, src/hooks/useAuth*
# API client: src/api/**, src/lib/fetch*, tests/api/**
# UI components: src/components/{ComponentName}/**, tests/components/{ComponentName}/**
```

This helps agents claim appropriate file surfaces when they start work.

---

## Context Documentation

Place any important context in `prompts/docs/` for agents to reference. This includes:
- Architecture decisions
- API documentation
- Design system specs
- External service integration guides

---

## Verification Steps

After generating the script:

1. **Run it**: `chmod +x setup-beans.sh && ./setup-beans.sh`
2. **Check the rollup**: `bn children "$EPIC"` should list every task bead, and `bn dep tree` should show them under the epic with no orphan (un-parented) tasks
3. **Check ready work**: `bn ready` should show initial setup tasks and **not** the epic. Epics are rollups, never dispatched as work — mark the epic `in_progress` right after creating it so status-based exclusion keeps it out of `bn ready` on every build.

---

## Completeness Checklist

Ensure your task graph includes:

- [ ] A single parent epic (`-t epic`); every task bead parented to it via `--parent "$EPIC"`, with no orphan tasks and no blocking dep to/from the epic
- [ ] All setup and configuration tasks
- [ ] Core architecture and shared utilities
- [ ] Feature implementation tasks (broken into small units)
- [ ] Error handling and edge cases
- [ ] Unit and integration tests for each feature
- [ ] API documentation
- [ ] Security considerations (input validation, auth checks)
- [ ] Performance considerations where relevant
- [ ] CI/CD and deployment tasks
- [ ] Clear dependency chains with no cycles
