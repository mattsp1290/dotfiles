# dotfiles
dotfiles, but competent this time.

## Agent tooling

This repo supports Claude Code and Codex during migration. Shared agent content lives in `.agents/`; setup scripts link it into `~/.agents`, `~/.claude`, and `~/.codex`.

Run `./setup.sh` on macOS or `./setup-linux.sh` on Linux to install and link the supported tools.

Both scripts expose the complete pstack plugin source under `.agents/pstack/`. The imported upstream version and core skill inventory are recorded in [`.agents/pstack.upstream.json`](.agents/pstack.upstream.json).
Follow [Set up pstack](.agents/pstack.local.md) to link an existing machine, start poteto mode, and customize the local copy.

## agent-run

`scripts/agent-run <task> --repo <path> --prompt-file <file>` launches one agent task on the right CLI and model, so nobody has to name a model or a harness. It routes across the Claude, Codex and agy (Antigravity) subscriptions from one file, fails over when a CLI reports a limit, and logs every call.

Nothing is installed by merging this. `scripts/install-agent-run.sh` links it into $HOME when you run it (`--dry-run` shows what it would do).

### Routing

[config/spark-agents/routing.toml](config/spark-agents/routing.toml) holds the one alias table (`fable`, `opus`, `sonnet`, `sol`, `astra`, `neon`) and the task types. A repo can override any key in `<repo>/.agents/routing.toml` (aliases per alias, tasks per field, `[limits]` per CLI, `[privacy]`). Unknown keys and wrong shapes are an error that names the file (so `[privacy] alow = ["none"]` cannot silently do nothing), bad TOML, regexes and durations fail before anything starts, and a sub-directory override can only narrow the repository root's `[privacy] allow`, never widen it. A task override that changes `order` must also set `rotate = []` if the shipped rotation no longer fits.

| Task | Order (primary, then fallbacks) |
|---|---|
| research | astra, fable, neon (Astra with live web search; Fable read-only) |
| cross-review | astra, fable, neon; `--writer <alias>` skips the writer's CLI |
| design | fable, astra, neon |
| implement, fix | Sol and Neon take turns as primary (round robin per task); Astra is a fallback |
| test-gen | sonnet, sol, neon |
| bulk-audit | sol, neon, sonnet |
| write | Neon and Fable take turns; Astra is a fallback |
| review | `--seat` (opus, sol or agy): the seat's own model only, never another family |

Rules agent-run enforces when it loads the config: Fable, Opus and Sonnet run only in `claude`, Sol and Astra only in `codex`, Neon only in `agy` (`gemini-4-neon-high`, flags before `-p`). No Grok CLI and no opencode can appear in any chain. There are no caps: a limit hit only logs, sets a cooldown and fails over.

### What every run does

- **Timeout and stall watchdog.** The run has a wall-clock budget (per task; `--timeout 45m`, failovers included). It is killed as stalled only when nothing has moved for the stall time (`--stall 20m`): no growth in `run.log`/`run.err`, no CPU ticks in the process group, and no change in a content digest of `git` (HEAD plus size and mtime of changed and untracked files), so a silent but busy agent and edits to an already-dirty file both count as progress. Kills go SIGTERM then SIGKILL to the whole process group, and leftovers are reaped after every attempt. Claude runs use `--output-format stream-json --verbose` so they emit events while working; the final `result` event is written to `last.md`.
- **Test-timeout shim.** The child's PATH starts with `<out>/shims`, which wraps `godot`, `pytest` and the `test` subcommand of cargo, go, npm, yarn, pnpm and bun (global options such as `cargo +nightly test` and `go -C x test` are handled) in `timeout --foreground -k 10` (900 s from `[defaults] test_timeout`, at least 1; agent-run sets `AGENT_RUN_TEST_TIMEOUT` itself, so change the routing file, not the environment). A repo can add commands in `[shims] wrap_all`. Shim names are validated and a real file is never replaced. The prompt also ends with a rule to use `timeout`.
- **Environment.** Claude runs drop `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_CUSTOM_HEADERS`, `ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `CLAUDE_CODE_USE_*` and `CLAUDECODE` so the subscription login is used; codex drops `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `CODEX_API_KEY`, `CODEX_THREAD_ID` and uses `forced_login_method="chatgpt"`; agy drops its Gemini and Google overrides. Every child gets `DD_INSTRUMENT_SERVICE_WITH_APM=false`.
- **Limit detection.** Patterns in `[limits]` are matched against the last 1 MiB of stderr and the tail of stdout only, and are specific phrases (`usage limit`, `RESOURCE_EXHAUSTED`, ...), so a test log that mentions "429" is not a limit. The wording for codex and agy is unverified against the live CLIs; tune `[limits]` after the first real hit shows up in `limits.jsonl`.
- **Signals.** SIGTERM, SIGHUP and SIGINT kill the child group and still write `.end` (exit 143), including while waiting for a reset or during a config error. A stale `.end` from an earlier run in the same `--out` is removed at start (also by `--tmux` before it returns). A second termination signal during teardown is held back until the SIGKILL stage has finished.
- **Run markers (for watchdogs).** Every child gets `AGENT_RUN=1`, `AGENT_RUN_ID=<run id>`, `AGENT_RUN_EXPECTED_SECONDS=<the run's timeout in seconds>`, plus `AGENT_RUN_TASK`, `AGENT_RUN_CLI`, `AGENT_BOT`. A process watchdog can skip runs that carry `AGENT_RUN_EXPECTED_SECONDS` until that time has passed.
- **tmux.** `--tmux` starts a detached session named `agentrun-<repo>-<task>-<run id>` and prints it as JSON. agent-run never lists, attaches to or kills any other session. Without `--tmux` it runs in the foreground, so a lead's own tmux session or script can wait on it.
- **Output.** In `--out` (default `~/.local/state/agent-run/runs/<id>`; a reused dir is cleaned of the previous run's `.end`, `last.md` and `run.*` files at start): `prompt.md`, `run.log`, `run.err` (the current attempt), `STATUS.md` (heartbeat), `run.<n>.<alias>.log|err|last.md` (a copy for every attempt, successful or not), `last.md` (the final answer, only when the final CLI produced one: codex via `-o`, claude via the stream `result` event; agy writes none, so read `run.log`), and `.end`. `.end` line 1 is `EXIT=<rc> CLI=<cli> MODEL=<id>`, line 2 is `DONE`, `BLOCKED` or `STOP`, and an optional line 3 is `reset_at=` or `reason=`; it is written even when arguments or config are bad, as long as `--out` was given.
- **Exit codes.** 0 done; 1 stop (stall or missing CLI exhausted every candidate, or the CLI failed: a CLI exit code that collides with one of ours, 2, 75, 78, 124 or 143, is reported as 1 and the real one is `cli_exit=<n>` in `.end`); other CLI codes pass through; 2 bad usage or config, including `--cli`/`--writer` removing every candidate; 75 every CLI is at its limit (`.end` line 3 is `reset_at=`); 78 `[privacy]` leaves no model; 124 timeout; 143 terminated by a signal; 128+N when the CLI dies from signal N.

### Logs and cooldowns

All under `~/.local/state/agent-run/` (override with `AGENT_RUN_STATE_DIR`):

- `limits.jsonl`: one line per limit hit (ts, bot, task, cli, model, repo, run_id, exit_code, reset_at, reset_guess, matched_text).
- `runs.jsonl`: one line per attempt (bot, task, cli, alias, model, exit_code, duration_s, result = ok, limit, stall, timeout, error or missing).
- `cooldown/<cli>.json`: the reset time. Every launch skips a CLI that is cooling down, and waits for the earliest reset when all of them are (`--no-wait` exits 75 instead; `--max-wait` caps it).

### Bare CLI defaults

`config/codex/{sol,astra}.config.toml` give `codex -p sol` and `codex -p astra`. `scripts/install-agent-run.sh --set-codex-default` changes the top `model` line of `~/.codex/config.toml` from `gpt-6.1-sol` to `gpt-6.2-sol` (opt-in, backed up). `config/shims/agy` makes a bare `agy` use Neon when `~/.local/shims` is ahead of the real agy in PATH. Claude already defaults to Fable.

Not covered by any test or by this PR: whether the agent's own test commands are all wrapped (the prompt footer asks for plain `timeout 900`, which puts the test in its own process group; the launcher's end-of-attempt group kill cannot reach it).

Tests: `python3 -m unittest tests.test_agent_run` (stub CLIs, no model calls).
