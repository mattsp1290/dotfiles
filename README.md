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

[config/spark-agents/routing.toml](config/spark-agents/routing.toml) holds the one alias table (`fable`, `opus`, `sonnet`, `sol`, `astra`, `neon`) and the task types. A repo can override any key in `<repo>/.agents/routing.toml` (aliases per alias, tasks per field, `[limits]` per CLI, `[privacy]`).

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

- **Timeout and stall watchdog.** The run has a wall-clock budget (per task; `--timeout 45m`, failovers included). If the log and `git status` do not change for the stall time (`--stall 20m`), the process group is killed and the run fails over.
- **Test-timeout shim.** The child's PATH starts with `<out>/shims`, which wraps `godot`, `pytest`, `cargo test`, `go test`, `npm test` and similar in `timeout` (900 s, `AGENT_RUN_TEST_TIMEOUT`). The prompt also ends with a rule to use `timeout`.
- **Environment.** Claude runs drop `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` so the subscription login is used; codex drops `OPENAI_API_KEY`, `CODEX_API_KEY` and uses `forced_login_method="chatgpt"`; agy drops its Gemini and Google overrides. Every child gets `DD_INSTRUMENT_SERVICE_WITH_APM=false`.
- **Run markers (for watchdogs).** Every child gets `AGENT_RUN=1`, `AGENT_RUN_ID=<run id>`, `AGENT_RUN_EXPECTED_SECONDS=<the run's timeout in seconds>`, plus `AGENT_RUN_TASK`, `AGENT_RUN_CLI`, `AGENT_BOT`. A process watchdog can skip runs that carry `AGENT_RUN_EXPECTED_SECONDS` until that time has passed.
- **tmux.** `--tmux` starts a detached session named `agentrun-<repo>-<task>-<run id>` and prints it as JSON. agent-run never lists, attaches to or kills any other session. Without `--tmux` it runs in the foreground, so a lead's own tmux session or script can wait on it.
- **Output.** In `--out` (default `~/.local/state/agent-run/runs/<id>`): `prompt.md`, `run.log`, `run.err`, `STATUS.md` (heartbeat), per-attempt `run.<n>.<alias>.log|err`, `last.md` (codex), and `.end`, whose first line is `EXIT=<rc> CLI=<cli> MODEL=<id>` and second line is `DONE`, `BLOCKED` or `STOP`.
- **Exit codes.** 0 done, 1 or the CLI's code on failure, 2 bad usage or config, 75 every CLI is at its limit (the reset time is in `.end`), 78 privacy blocks every model, 124 timeout.

### Logs and cooldowns

All under `~/.local/state/agent-run/` (override with `AGENT_RUN_STATE_DIR`):

- `limits.jsonl`: one line per limit hit (ts, bot, task, cli, model, repo, run_id, exit_code, reset_at, reset_guess, matched_text).
- `runs.jsonl`: one line per attempt (bot, task, cli, alias, model, exit_code, duration_s, result = ok, limit, stall, timeout, error or missing).
- `cooldown/<cli>.json`: the reset time. Every launch skips a CLI that is cooling down, and waits for the earliest reset when all of them are (`--no-wait` exits 75 instead; `--max-wait` caps it).

### Bare CLI defaults

`config/codex/{sol,astra}.config.toml` give `codex -p sol` and `codex -p astra`. `scripts/install-agent-run.sh --set-codex-default` changes the top `model` line of `~/.codex/config.toml` from `gpt-6.1-sol` to `gpt-6.2-sol` (opt-in, backed up). `config/shims/agy` makes a bare `agy` use Neon when `~/.local/shims` is ahead of the real agy in PATH. Claude already defaults to Fable.

Tests: `python3 -m unittest tests.test_agent_run` (stub CLIs, no model calls).
