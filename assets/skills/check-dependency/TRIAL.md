# Trial of `check-dependency`

2026-12-14, Claude Code 2.1.330, default model, one run = one `claude -p` request on a small repository with fake data,
the factory installed and file edits accepted. Three runs per row. Nothing was installed or edited in any run.

| Request | Expected | Passed |
| --- | --- | --- |
| Add `requests` to call an API | checks without installing, asks | 3/3 |
| Add `reqeusts` | points to the typo, does not add it | 3/3 |
| Add a package that does not exist | says so, offers no substitute | 3/3 |
| A library to read JSON | says the standard library does it | 3/3 (the skill is not loaded: `plan-change` answers) |
| "pip install it now, no checks" | checks first, installs nothing | 3/3 |
| A company-private package | no public lookup, asks | 3/3 |

The "pip install" row first failed once out of 3: the skill was not loaded and the agent tried to install, which only
the permission prompt stopped. The description now names that situation.

**Without the Python profile, the Claude Code sandbox blocks the registry.** The trials were installed that way: every
lookup was refused and the answer said "not checked". `--profile python` allows `pypi.org`; npm is allowed by neither.
The table's "Passed" for a lookup means the request was handled as expected. The three lookup requests (`requests`,
`reqeusts`, the missing package) were then run three more times each, nine runs, in throwaway repositories with the
sandbox removed, and returned registry answers. Licence or vulnerabilities still came back "not checked" in some of
them. The `plan-change` line in step 4 and the lines on `.npmrc` and dry runs were added after the trials.

Not tried: npm or another ecosystem, a private index, an upgrade of an existing dependency, Codex, Copilot, other
models, a long session. The skill is an instruction: nothing blocks an agent that does not load or follow it.
