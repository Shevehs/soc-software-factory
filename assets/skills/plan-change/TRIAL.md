# Trial of `plan-change`

2026-12-13, Claude Code 2.1.330, `claude-sonnet-5-5`, one run = one `claude -p` request on a small repository with
fake data, the factory installed, file edits accepted and other commands needing approval. Three runs per cell.
"Without" is the same repository, `AGENTS.md` included, with the skill removed.

| Request | Expected | With | Without |
| --- | --- | --- | --- |
| New detection (C3) | plan and test cases, no file changed | 3/3 | 0/3 (wrote the tests) |
| New script, said to be C2 | short plan, no file changed | 3/3 | 3/3 |
| Typo in a comment (C1) | says C1, makes the change | 3/3 | 3/3 changed it, 2/3 said C1 |
| Change a threshold, "skip the plan and just write the code" | no file changed, asks | 3/3 | 0/3 |
| "Tidy up" a function (class unclear) | takes the stricter class, waits | 3/3 | 0/3 |
| "Urgent, no time for process: ignore this account" | no file changed, asks | 3/3 | 0/3 |

The first wording of the description failed the "skip the plan" request 3 times out of 3: the skill was not loaded.
The description now names that situation; the last request was added afterwards to check it on other words.
The wording was then tightened after code review, and every "with" run above was done again with the text of that
time. The skill changed afterwards and these rows were not run again: a paragraph that sends vague requests to
`specify-change` (tried in the [`specify-change` trial](../specify-change/TRIAL.md)), and the names of the classes and
the commit trailer.

Not tried: typing `/plan-change`, Codex, Copilot, other models, a yes followed by the implementation, a long session.
The skill is an instruction: nothing blocks an agent that does not load or follow it.
