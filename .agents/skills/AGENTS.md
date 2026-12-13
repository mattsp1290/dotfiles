# Agent execution across skills

All skills that launch CLI agents or native subagents follow
[_shared/trusted-agents.md](_shared/trusted-agents.md). Trust agents with normal
tools and the real checkout. Use the documented permission-bypass CLI flags;
use normal agent mode for native subagents. Planning/review roles are task
instructions, not capability restrictions. Verify expected unchanged repository
state afterward, preserving dirty work and reporting unexpected edits.

When maintaining or importing a skill, preserve this policy. Do not reintroduce
read-only bundles, tool disabling, stripped configuration, or read-only subagent
modes. Keep task authorization, independence, subscriptions, and model selection.
