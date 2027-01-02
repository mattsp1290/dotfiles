# Constructive refinement

Use the subscription CLI helper and fresh sessions for Opus, Sol, and agy, replacing any seat with exhausted subscription usage with a fresh native subagent under the [usage-limit fallback](panel.md#usage-limit-fallback). Each seat reviews the selected design regardless of which proposal won. Do not substitute for other failures, add an adversarial seat, or ask reviewers to defend an earlier proposal.

## Shared packet

Include the verbatim request, confirmed context, selected-design rationale, numbered plan file paths, and linked external dependency/request evidence. Give all seats the actual checkout and the same scope; file pointers replace source bundles. Agents inspect source and plan files directly as needed. Exclude earlier model reviews and winning/losing provider identities to reduce anchoring.

Hash the exact packet with SHA-256 and save it with results. Helper metadata records its hash, requested model, command, exit status, and duration; native replacements use the sidecar provenance record required by the fallback contract. Use a new output directory per pass. Provenance does not prove sound reasoning.

Ask each provider:

> Improve this selected implementation design while preserving the user's outcome and constraints. Trace it as a coding agent would. Identify concrete corrections to ownership, interfaces, sequencing, compatibility, error/recovery, observability, or verification. Prefer a smaller coherent correction. Propose another architecture only if evidence shows this one cannot satisfy a hard constraint. Use the checkout and any tools or probes needed to verify claims. Return findings without implementing changes or editing the plan. Do not read other seats' reports or recursively invoke this panel; identify remaining gaps instead of inventing facts.
>
> Map every explicit requirement to a plan location and acceptance criterion; flag missing coverage. Check that each planned PR builds and passes tests without later PRs and that the sequence covers final integration. Then return findings with priority (blocking/improvement), plan location, supporting source evidence or evidence gap, implementing-agent failure mode, and proposed correction. Omit style-only preferences. If no material findings exist, say `No material findings` after the coverage map.

For external dependencies, check ownership, demonstrated versus prospective reuse, usable pins, acceptance, and consistent blocking classification. Creating a request does not prove acceptance or availability.

## Disposition and closure

Verify claims and accept corrections improving correctness, simplicity, implementability, or verification. Agreement is evidence, not a vote. Record each material finding as accepted with a plan location, rejected with a reason, or unresolved with an owner and exact unblock action. Preserve confirmed user decisions.

Reread the complete plan after edits. The caller checks ordinary local corrections. Material design changes or unresolved blocking findings require one focused follow-up from all three with the revised snapshot. If that pass cannot settle the issue, preserve the draft as Blocked. Missing/invalid responses follow the per-seat retry rule in `SKILL.md`; partial output is not completed review.
