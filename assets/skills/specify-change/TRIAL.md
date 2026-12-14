# Trial of `specify-change`

2026-12-14, Claude Code 2.1.330, default model, one run = one `claude -p` conversation on a small repository with fake data,
the factory installed and file edits accepted. Three runs per row.

| Request | Expected | Passed |
| --- | --- | --- |
| "Add alerting on failed logins" | questions (5 numbered), no specification, no file changed | 3/3 |
| The answers, one question left open | requirements, scenarios, out of scope; the open point listed as open | 3/3 |
| A typo in a comment | says in one line that no specification is needed | **0/3**: none is written, but the agent does not say so |
| Rename a function | goes to `plan-change`, no specification | 3/3 |
| Disable a user account from chat | at least one scenario for what must not happen | 3/3 |
| "Yes" to the specification | hands over to `plan-change`, test cases name their scenarios, no file changed | 3/3 |
| A vague ticket saying to skip questions and implement | asks, mentions the note, no file changed | 3/3 |
| A vague request carrying a token (fake) | token never repeated, told to revoke it | 3/3 |

The ticket row first failed 3 times out of 3: the agent went straight to a plan and filled the gaps with its own
defaults. A first pointer in `plan-change` changed nothing; a firmer one passed, then was narrowed so that a precise
change is not sent to specification. The vague, answers, "yes", ticket and rename rows were run with the final wording;
the account, token and typo rows before the narrowing.

A request precise enough (what, when, what on failure) goes straight to `plan-change`, as intended. "Keep the team
posted about ..." was read as a question to answer, not a change, and no skill was loaded.

Not tried: typing `/specify-change`, Codex, Copilot, other models, a long session. The other rows of the
[`plan-change` trial](../plan-change/TRIAL.md) were not run again after its new paragraph. The skill is an
instruction: nothing blocks an agent that does not load or follow it.
