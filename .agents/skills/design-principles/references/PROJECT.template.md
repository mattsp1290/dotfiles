# PROJECT.md

Repo-specific decision material for the design-principles, project-goals, and empirical-research skills. Keep it at the repo root. The skills are generic; this file holds what is specific to this repo.

Everything marked EXAMPLE is a worked example for a card-collection scanner app (webcam scan, OCR of name, set, and collector number, Scryfall lookup, pricing, inventory). The example values are invented to show the format. Replace them.

## Approval policy

Agents change principles, hard rules, targets, and target states only with the owner's approval. Agents may update Current and Status, add Decision log rows, add Data ledger rows and validation and holdout looks, and append research log entries without asking, and list those updates in their report.

A docs-only change to the principles or goals skips review, not the owner's approval.

## Design principles

### Hard rules

<!-- EXAMPLE START -->

- EXAMPLE: Never record a proxy or custom card as a real card.

<!-- EXAMPLE END -->

### Direction

Settled decisions. Not ranked. Each has a date and a source.

<!-- EXAMPLE START -->

- EXAMPLE DP-4. Resolve set codes and printings from Scryfall, not OCR guesses. 2027-01-02, owner decision.
- EXAMPLE DP-5. Scanning works offline; prices and other enrichment can refresh later. 2027-01-03, owner decision.

<!-- EXAMPLE END -->

### Tie-breakers

Ranked from highest to lowest priority. When two conflict, the higher one wins unless its counter-case applies.

<!-- EXAMPLE START -->

#### DP-1. A wrong card in inventory is worse than asking the user

- **Why.** A wrong entry corrupts collection value and is hard to find later. A question costs one answer.
- **Settled.** EXAMPLE 2027-01-02: the scanner kept a low-confidence match and logged the wrong printing. Changed to hold the scan for confirmation.
- **Does not apply when.** Bulk import from a file the user already reviewed.

#### DP-2. Scanning speed over infrastructure cost

- **Why.** People scan many cards in one sitting.
- **Settled.** EXAMPLE 2027-01-03: chose a preloaded index over reading reference data on every scan.

<!-- EXAMPLE END -->

### Existing tools

Tools and libraries to check before building something custom.

- EXAMPLE: Scryfall for Magic card data.

### Decision log

Choices made without a principle, kept so a decision that gets re-argued can become a principle.

| Date | Decision | Choice | Times re-argued | Principle proposed |
| --- | --- | --- | --- | --- |
| EXAMPLE 2027-01-05 | Store scans as images or crops only | Crops only | 1 | none yet |

## Project goals

Status is one of `met`, `not met`, `unmeasured`, `unmeasurable`. Target state is `CONFIRMED` (set or approved by the owner) or `PROPOSED` (suggested by an agent, waiting on the owner). Only confirmed targets are binding. A confirmed target is fixed before work starts and changes only with the owner's approval, recorded in Target history.

### Measurement rules

<!-- EXAMPLE START -->

- EXAMPLE: Report correct, ask, and wrong as separate counts with the denominator.
- EXAMPLE: Report results separately per game and per capture path. Do not hide a weak group in a combined average.
- EXAMPLE: Time runs from card presentation to a reviewable result. Record human review time separately.

<!-- EXAMPLE END -->

### Project-wide

| ID | Goal | Metric | Measured by | Baseline | Current | Target | Target state | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE G-1 | Correct printing identified from a scan | Correct / ask / wrong on the labeled scan set | `<command that scores the labeled set>` | unmeasured | unmeasured | EXAMPLE >= 95% correct, wrong counted as failures | CONFIRMED, EXAMPLE 2027-01-02 | unmeasured |
| EXAMPLE G-2 | Wrong cards accepted without asking | Wrong accepts per 100 scans | `<command>` | unmeasured | unmeasured | EXAMPLE <= 1 | PROPOSED, EXAMPLE 2027-01-04 | unmeasured |
| EXAMPLE G-3 | Scanning feels instant | p95 time from card presentation to reviewable result | `<benchmark command>`, report runs and spread | unmeasured | unmeasured | EXAMPLE <= 1500 ms | CONFIRMED, EXAMPLE 2027-01-02 | unmeasured |

### Subsystems

#### Capture (EXAMPLE)

| ID | Goal | Metric | Measured by | Baseline | Current | Target | Target state | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE G-C1 | Blurry frames are skipped | Share of blurry frames passed to OCR | `<command>` | unmeasured | unmeasured | EXAMPLE <= 2% | PROPOSED, EXAMPLE 2027-01-04 | unmeasured |

#### OCR (EXAMPLE)

| ID | Goal | Metric | Measured by | Baseline | Current | Target | Target state | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE G-O1 | Collector number read correctly | Exact-match rate on the labeled set | `<command>` | unmeasured | unmeasured | EXAMPLE >= 90% before lookup | PROPOSED, EXAMPLE 2027-01-04 | unmeasured |

#### Lookup (EXAMPLE)

| ID | Goal | Metric | Measured by | Baseline | Current | Target | Target state | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE G-L1 | Stay within Scryfall rate limits | HTTP 429 responses per run | `<command>` | unmeasured | unmeasured | 0 | CONFIRMED, EXAMPLE 2027-01-02 | unmeasured |

#### Pricing (EXAMPLE)

| ID | Goal | Metric | Measured by | Baseline | Current | Target | Target state | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE G-P1 | Prices are fresh | Age of cached price | `<command>` | unmeasured | unmeasured | EXAMPLE <= 24 h | PROPOSED, EXAMPLE 2027-01-04 | unmeasured |

#### Inventory (EXAMPLE)

| ID | Goal | Metric | Measured by | Baseline | Current | Target | Target state | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE G-I1 | Collection feels trustworthy | Owner's judgment after a review session | Owner review | n/a | n/a | Owner signs off | CONFIRMED, EXAMPLE 2027-01-02 | unmeasurable |

### Target history

| Date | Goal | Change | Reason | Approved by |
| --- | --- | --- | --- | --- |

## Data ledger

Each dataset's role is `unused`, `dev`, `tuning`, `validation`, or `holdout`. Count every evaluation of a validation or holdout set, including one that runs only controls. Keep past holdout and validation look counts when a dataset changes role. A holdout that has been looked at more than once, or used for tuning, is spent: say so, and do not present later results on it as fresh holdout evidence. A validation set scored repeatedly is likewise not fresh evidence. Splitting a dataset inherits its parents' history.

| Dataset | Role | Source | Size | Labels made by | Holdout looks | Validation looks | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| EXAMPLE dev-photos | dev | EXAMPLE phone stills, 2027-01-03 | EXAMPLE 20 | EXAMPLE agent, not confirmed | n/a | n/a | |
| EXAMPLE validation-a | validation | EXAMPLE split of dev-photos, seed 123 | EXAMPLE 10 | EXAMPLE agent, not confirmed | 0 | EXAMPLE 2: 2027-01-06 R-1; 2027-01-07 R-2 | |
| EXAMPLE holdout-a | holdout | EXAMPLE phone stills, 2027-01-06 | EXAMPLE 58 | EXAMPLE two agents, blind to scanner output, pending owner confirmation | EXAMPLE 2: 2027-01-06 first look; 2027-01-07 second look | 0 | EXAMPLE spent after the second look |

### Role history

Append each role change, including changes to a parent dataset that are inherited by its splits.

| Dataset | Date | Old role | New role | Decided by |
| --- | --- | --- | --- | --- |
| EXAMPLE holdout-b | EXAMPLE 2027-01-08 | holdout | dev | EXAMPLE owner |

### Open items

List gaps in the data, or write "None".

- EXAMPLE: No clean holdout. Collect new labeled data before making a holdout claim.

## Empirical research log

Verdict is one of `adopt`, `reject`, `revisit`. Keep long reports in `docs/research/<date>-<slug>.md`, and add one short row for each report here.

| ID | Date | Report | Dataset and looks | Result | Verdict |
| --- | --- | --- | --- | --- | --- |
| EXAMPLE R-1 | EXAMPLE 2027-01-06 | [Crop before OCR](docs/research/2027-01-06-crop-before-ocr.md) | EXAMPLE dev-photos (dev) | EXAMPLE retest on real camera frames | revisit |

<!-- Use the full entry below only for an experiment without a separate report. Remove the unused form from the project's file. -->

<!-- EXAMPLE START -->

### EXAMPLE R-1. Crop the collector-number strip before OCR

- **Date.** EXAMPLE 2027-01-06
- **Hypothesis.** If the strip is cropped and enlarged 2x, collector-number exact matches rise by at least 5 points on the labeled set, with no added p95 over 100 ms.
- **Checked against.** DP-1, G-O1, G-3.
- **Existing tools.** EXAMPLE the OCR library's built-in crop option.
- **Dataset.** EXAMPLE dev-photos (dev).
- **Frozen SHA.** EXAMPLE abc1234.
- **Experiment.** Run OCR on the set with and without the crop. Command: `<command>`. Adopt if gain >= 5 points and added p95 <= 100 ms. Reject if gain < 2 points.
- **Timing boundaries.** EXAMPLE from image decode to OCR output; excludes capture.
- **Expected.** EXAMPLE +5 points or more.
- **Observed.** EXAMPLE correct / ask / wrong, values not measured.
- **Controls.** EXAMPLE not applicable; if applicable, report every arm, including the baseline.
- **Evidence.** EXAMPLE path to the run output.
- **Verdict.** EXAMPLE revisit.
- **Feedback.** None proposed.

<!-- EXAMPLE END -->
