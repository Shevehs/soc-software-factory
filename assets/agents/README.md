# assets/agents

Sub-agents, one file each, installed for Claude Code into `.claude/agents/` and for Copilot, unchanged, into `.github/agents/*.agent.md`. A Codex adapter is not written.

**Adding a sub-agent ships it to target repositories.** In the same pull request, add it to the list below and add its
installed path to the list in `test_install_claude_code` (`tests/test_factory.py`), which fails until you do.

- `review-change.md`: read-only review of a change before its pull request; never edits or approves.
