# Execution handoff

Implementation has not occurred under this plan. User separately requested implementation after planning, so proceed once required reviews finish.

1. Implement Package 1's new script under `.agents/skills/reset-battle-net/scripts/`.
2. Implement Package 2's skill and cleanup provenance under that same new skill directory. No setup/compatibility changes or feature flags.
3. Implement Package 3's tests and run all gates. Tests can be authored alongside script but final contract must agree with documentation.

Commands from repository root:

- `python3 -m unittest discover -s .agents/skills/reset-battle-net/tests -v`
- `python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py --help`
- `python3 .agents/skills/reset-battle-net/scripts/reset_battle_net.py --dry-run`
- `sh tests/test_setup_agent_tools.sh`
- Skill-creator's `scripts/quick_validate.py .agents/skills/reset-battle-net` resolved relative to its installed skill directory.
- `git diff --check` and inspect only task files; leave unrelated untracked planning work untouched.

Done means the skill is discoverable via existing setup linking, script is executable, all offline gates pass, and the result identifies that live destructive cleanup/GUI installation were not run. Runtime verification remains a separate usage step, not a claim made by this coding task. No push or live uninstall is part of this work. Deferred: unknown custom paths, other users, addon managers, account actions, and enterprise deployment.
