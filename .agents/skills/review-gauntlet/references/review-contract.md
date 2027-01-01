# Review contract

The lead puts the pass name and rubric in the packet. Every selected seat
reviews the whole scope; seats are independent witnesses rather than exclusive
owners of particular categories.

**Correctness:** behavior against intent; validation at boundaries; state
transitions, concurrency, retries and partial failure; data integrity; security
at real boundaries; regressions at callers; observable coverage. Name a concrete
triggering scenario instead of speculating about future requirements.

**Maintainability:** unnecessary layers, one-caller wrappers, duplicated
decisions, invalid states types could exclude, compatibility code without a
remaining caller, sprawling mutable state, conditions hiding a domain model.
A large file alone is not a finding. Show a concrete reader or change task
made difficult, exact code path, and smallest simplification. Avoid speculative
abstractions, style preferences, broad rewrites, and implementation-shaped tests.

For a GitHub PR, the lead publishes each finding with your seat, model and
severity and replies during fixes. Give a precise diff line where possible
(new file numbering unless identifying a deletion, which you should flag in
the evidence). Do not post comments or read other reviewers’ PR feedback.

Return one JSON object, without a Markdown fence:

```json
{
  "request_id": "echo the exact REQUEST_ID at the start of this request",
  "findings": [
    {
      "severity": "important",
      "path": "relative/path.py",
      "line": 42,
      "problem": "Trigger, failure, and violated requirement",
      "evidence": "Exact checkout code or actual command output supporting the claim",
      "proposed_check": "Repro command/probe and its actual result if run, or precise static check",
      "remedy": "Smallest root-cause correction"
    }
  ],
  "coverage_gaps": []
}
```

Severities: `critical` (data loss, exploitation, core failure), `important`
(real bug or concrete costly maintenance burden), `minor` (bounded issue).
No findings: return the request_id with empty findings and coverage_gaps arrays. List missing source or
evidence preventing meaningful review in `coverage_gaps` after investigating
the real checkout with available tools. Run probes when useful and distinguish
actual results from checks proposed for the lead. Never claim execution you did
not perform. All finding fields except `line` are required; `line` may be omitted or null for a file-level
or missing-file finding. Use normal tools, checkout access, and tests as needed.
Return findings without implementing fixes or changing repository files. Do not
read other seats' reports or recursively invoke the enclosing review panel.
The lead verifies repository state after the panel and independently validates
findings before applying fixes.
