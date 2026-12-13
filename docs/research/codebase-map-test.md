# Does a written map of the codebase help an agent plan a change?

> Test note, 2026-12-13, behind [ADR 0007](../adr/0007-codebase-map.md). One model, one coding agent: run it again before
> relying on it for another.

## Answer

**Not on these tests.** Over six repositories of 18,000 to 671,000 lines, neither of two maps helped the agent find the
files a change affects. The first, a short written overview, made planning cost more. The second, a complete catalogue
of the source files (see [below](#second-map-a-complete-catalogue)), cost about the same as no map and found no more.

| The first map, all 31 requests, 93 runs per arm | No map | Map |
| --- | --- | --- |
| Changed files that the plan named (recall) | 72% | 69% |
| Named files that were changed (precision) | 78% | 73% |
| Tokens per plan | 78k | 95k |
| Cost per plan, API list price | $0.084 | $0.100 |

With the map, tokens went up on 26 requests and down on 5. Recall went up on 5, down on 4 and stayed the same on 22.

The more useful finding: **without a map, the agent still missed on average more than one changed file in four**: from one in
ten (capa, IntelOwl) to one in two (wazuh). That gap is real, and this kind of map does not close it.

## Method

- **Agent:** Claude Code 2.1.330, `claude-sonnet-5-5`, planning only, with `Read`, `Grep` and `Glob`. No shell, no Git
  history. Each run works on an export of the commit just before the real change.
- **Requests:** changes already merged in the repository, chosen among recent ones touching two to seven source files.
  Six in capa and five in each of the other five. Each description was rewritten by the agent running the test as a
  request without file names, given below word for word.
- **Expected answer:** the source files the real change touched, without tests, documentation and generated files.
- **Arms:** no map; a map drafted once by an agent from a commit older than or equal to every request's starting point,
  never corrected by a person. In the map arm, a `CLAUDE.md` told the agent to read the map before looking for files.
  All 93 map runs read it.
- **Runs:** three per request and arm: 186 with no map or the first map, and 93 more with the second. Each ended with a list of files. No run was dropped.
- **Isolation:** agent instruction files of the tested repositories (`CLAUDE.md`, `AGENTS.md`, `.claude/`) were removed
  from the copies of pySigma and MISP, and user settings and MCP servers were off.

## Repositories

Sizes are lines of source without tests, counted on the commit the map was drafted from (capa: on the latest commit).

| Project | Source lines | Language | Map drafted (lines, cost) |
| --- | --- | --- | --- |
| [pySigma](https://github.com/SigmaHQ/pySigma) | 18,000 | Python | 170, $0.23 |
| [IntelOwl](https://github.com/intelowlproject/IntelOwl) | 67,000 | Python, web front end | 130, $0.40 |
| [capa](https://github.com/mandiant/capa) | 76,000 | Python, web front end | 120, $0.18 |
| [velociraptor](https://github.com/Velocidex/velociraptor) | 273,000 | Go, web front end | 120, $0.37 |
| [wazuh](https://github.com/wazuh/wazuh) | 645,000 | C, C++, Python | 86, $0.35 |
| [MISP](https://github.com/MISP/MISP) | 671,000 | PHP | 108, $0.41 |

## Results by repository

Each cell is "no map / map".

| Project | Recall, no map / map | Precision | Tokens | Cost per plan |
| --- | --- | --- | --- | --- |
| pySigma | 67% / 61% | 82% / 73% | 61k / 86k | $0.078 / $0.094 |
| IntelOwl | 89% / 91% | 84% / 81% | 50k / 70k | $0.069 / $0.086 |
| capa | 91% / 94% | 82% / 84% | 45k / 67k | $0.061 / $0.082 |
| velociraptor | 66% / 60% | 86% / 93% | 71k / 86k | $0.076 / $0.090 |
| wazuh | 52% / 52% | 70% / 62% | 164k / 145k | $0.129 / $0.126 |
| MISP | 62% / 53% | 64% / 45% | 85k / 122k | $0.098 / $0.128 |
| **All 31 requests** | 72% / 69% | 78% / 73% | 78k / 95k | $0.084 / $0.100 |

## Results by request

### pySigma

| Change (date) | Files | Recall, no map / map | Precision | Tokens | Request given to the agent |
| --- | --- | --- | --- | --- | --- |
| [7609bd7](https://github.com/SigmaHQ/pySigma/commit/7609bd7ee) (2026-12-04) | 2 | 67% / 67% | 12% / 13% | 129k / 91k | Untrusted rules can blow up memory and time while being loaded or processed. Add configurable limits to the security policy on how much a rule collection may expand, how many condition nodes, how long a correlation query and how much modifiers may grow a value. Apply them wherever these grow. |
| [2574d90](https://github.com/SigmaHQ/pySigma/commit/2574d904c) (2026-12-03) | 2 | 100% / 67% | 100% / 67% | 89k / 147k | Bug: when matching events, correlation rules that reference other rules by id never fire. Only references by name work. |
| [503bce2](https://github.com/SigmaHQ/pySigma/commit/503bce258) (2026-12-03) | 4 | 25% / 25% | 100% / 100% | 27k / 59k | Bug: in event matching, references from one field to another field are compared case-sensitively although they should be case-insensitive like other values. |
| [5b59cdf](https://github.com/SigmaHQ/pySigma/commit/5b59cdf93) (2026-12-03) | 3 | 44% / 44% | 100% / 83% | 34k / 75k | One faulty rule aborts the whole event matcher, at creation or while matching an event, so no other rule is evaluated. Add an option that collects the errors per rule and carries on. |
| [704d658](https://github.com/SigmaHQ/pySigma/commit/704d6586d) (2026-10-14) | 2 | 100% / 100% | 100% / 100% | 26k / 60k | Bug: loading processing pipelines modifies the finalizer configuration that was passed in, so loading it a second time behaves differently. |

### IntelOwl

| Change (date) | Files | Recall, no map / map | Precision | Tokens | Request given to the agent |
| --- | --- | --- | --- | --- | --- |
| [479ac0f](https://github.com/intelowlproject/IntelOwl/commit/479ac0ff7) (2026-08-11) | 2 | 100% / 100% | 100% / 100% | 22k / 42k | The chatbot queue name setting is assigned twice, once from the environment and once as a literal, and which one wins depends on import order. Keep a single environment-driven definition. |
| [af8d583](https://github.com/intelowlproject/IntelOwl/commit/af8d583a3) (2026-05-30) | 3 | 44% / 56% | 67% / 67% | 39k / 52k | Add a configurable retention time for chat messages: a periodic task deletes chat sessions without recent activity. |
| [a232bf5](https://github.com/intelowlproject/IntelOwl/commit/a232bf5ff) (2026-03-30) | 2 | 100% / 100% | 78% / 67% | 50k / 120k | Security: after a user changes their password, their API token and other sessions stay valid. Invalidate them, keep the current session working, and make the web page behave correctly afterwards. |
| [534c7d5](https://github.com/intelowlproject/IntelOwl/commit/534c7d53c) (2026-04-03) | 7 | 100% / 100% | 100% / 96% | 60k / 67k | With Werkzeug 3, large form submissions to the analyzer service containers are rejected because of new default limits. Fix it in every service affected, and handle invalid JSON responses on the client side. |
| [c2e1062](https://github.com/intelowlproject/IntelOwl/commit/c2e1062b6) (2026-03-31) | 3 | 100% / 100% | 75% / 75% | 75k / 68k | The JA4 database analyzer only supports one fingerprint type. Support all the JA4 fingerprint types of the database and store the entries in our own database. |

### capa

| Change (date) | Files | Recall, no map / map | Precision | Tokens | Request given to the agent |
| --- | --- | --- | --- | --- | --- |
| [309231f](https://github.com/mandiant/capa/commit/309231f26) (2026-05-08) | 2 | 100% / 100% | 78% / 78% | 40k / 56k | Bug: two of the analysis backends yield virtual addresses for file-scope string features, while all the other backends yield file offsets. Make them consistent. |
| [d32492d](https://github.com/mandiant/capa/commit/d32492d20) (2026-05-08) | 5 | 100% / 100% | 83% / 83% | 27k / 69k | Bug: with several backends the file format feature is emitted twice (once as a global feature and once by a file handler), which inflates feature counts. It must be emitted only once, in every affected backend. |
| [7090aa9](https://github.com/mandiant/capa/commit/7090aa9c3) (2026-03-18) | 3 | 100% / 100% | 100% / 100% | 23k / 47k | Bug: the sentinel used for an unbounded maximum in range statements is computed wrongly because of operator precedence. Fix it everywhere it occurs. |
| [8c138e3](https://github.com/mandiant/capa/commit/8c138e3d2) (2026-03-10) | 3 | 44% / 67% | 56% / 52% | 50k / 76k | Bug: when .NET metadata is truncated or invalid, a struct.error escapes and crashes the tool. Raise the tool's corrupt-file error with a clear message instead, wherever .NET files are loaded. |
| [073760f](https://github.com/mandiant/capa/commit/073760f27) (2026-01-22) | 2 | 100% / 100% | 78% / 89% | 52k / 74k | The rule linter should not use the rule cache: disable rule caching while linting. |
| [bbe0504](https://github.com/mandiant/capa/commit/bbe050437) (2026-05-15) | 6 | 100% / 100% | 100% / 100% | 78k / 80k | Clean-up: the metadata collection function of the loader takes an operating system argument it does not need, and the command line code has a redundant limitation check. Remove both and update every caller. |

### velociraptor

| Change (date) | Files | Recall, no map / map | Precision | Tokens | Request given to the agent |
| --- | --- | --- | --- | --- | --- |
| [c1ee351](https://github.com/Velocidex/velociraptor/commit/c1ee3517b) (2026-12-13) | 2 | 100% / 100% | 89% / 100% | 42k / 68k | Sigma rules that use the utf16le, utf16be or utf16 modifiers fail with an unknown modifier error. Support them. |
| [ce16525](https://github.com/Velocidex/velociraptor/commit/ce1652581) (2026-12-04) | 5 | 53% / 60% | 72% / 81% | 58k / 97k | The darwin and freebsd builds fail since the netstat, users and SID lookup plugins were split into shared and per-platform parts. Make them build again. |
| [22730c4](https://github.com/Velocidex/velociraptor/commit/22730c481) (2026-10-22) | 4 | 25% / 25% | 67% / 83% | 183k / 141k | Exporting flows with very many rows never frees memory when extra fields are added to each JSON line. Append the extra fields without re-encoding the lines. |
| [70c156e](https://github.com/Velocidex/velociraptor/commit/70c156e52) (2026-10-30) | 2 | 50% / 50% | 100% / 100% | 48k / 71k | Bug: the timeout of server artifacts is only checked after a row is returned, so queries that produce no rows for a long time are never stopped. |
| [ed5acb3](https://github.com/Velocidex/velociraptor/commit/ed5acb363) (2026-11-27) | 2 | 100% / 67% | 100% / 100% | 23k / 52k | On Windows, console log messages go to standard output instead of standard error, which corrupts the output of commands. |

### wazuh

| Change (date) | Files | Recall, no map / map | Precision | Tokens | Request given to the agent |
| --- | --- | --- | --- | --- | --- |
| [39d1865](https://github.com/wazuh/wazuh/commit/39d186512) (2026-12-03) | 2 | 100% / 100% | 100% / 100% | 177k / 117k | The MITRE API cannot select the current (not deprecated or revoked) objects: the query filter does not accept true, false or null. |
| [0737e26](https://github.com/wazuh/wazuh/commit/0737e26d6) (2026-12-04) | 2 | 83% / 100% | 83% / 78% | 85k / 116k | Some error responses of the API, such as 400 errors written by the web server itself, lack the security headers. |
| [8d5508d](https://github.com/wazuh/wazuh/commit/8d5508db4) (2026-12-03) | 2 | 50% / 50% | 100% / 100% | 33k / 98k | The modules daemon can hang on SIGTERM because the whole shutdown runs inside the signal handler. Run it on the main thread. |
| [a6dc821](https://github.com/wazuh/wazuh/commit/a6dc821c7) (2026-12-03) | 2 | 17% / 0% | 33% / 0% | 199k / 229k | In a cluster, when an agent moves from one worker to another, the master can end up with the old node name for it, because a disconnected block from the previous worker is applied after the new one. |
| [9111170](https://github.com/wazuh/wazuh/commit/91111704c) (2026-12-04) | 3 | 11% / 11% | 33% / 33% | 325k / 165k | When the service stops during a content download, it logs a warning that announces a retry which will never happen. Log it at debug level. |

### MISP

| Change (date) | Files | Recall, no map / map | Precision | Tokens | Request given to the agent |
| --- | --- | --- | --- | --- | --- |
| [b346380](https://github.com/MISP/MISP/commit/b346380df) (2026-12-10) | 2 | 100% / 100% | 100% / 100% | 58k / 99k | Security: one-time password attempts are limited per source address, so many addresses can guess a code. Limit them per account. |
| [572a2cf](https://github.com/MISP/MISP/commit/572a2cfbd) (2026-12-10) | 2 | 67% / 0% | 78% / 0% | 86k / 147k | Security: on some upgraded installs, password reset links use the host name of the incoming request. Use only the saved base URL. |
| [d020f9f](https://github.com/MISP/MISP/commit/d020f9fc0) (2026-12-10) | 2 | 100% / 100% | 89% / 83% | 85k / 125k | Security: a synchronisation account can overwrite notes, opinions, relationships and collections that it is not allowed to see, by sending their identifier. |
| [429e515](https://github.com/MISP/MISP/commit/429e51581) (2026-12-10) | 3 | 44% / 67% | 54% / 42% | 136k / 166k | Security: when external authentication is configured, an organisation admin can pre-create an account or set the external identifier so that another person's first login lands on it. Prevent it. |
| [9b54910](https://github.com/MISP/MISP/commit/9b5491051) (2026-12-10) | 3 | 0% / 0% | 0% / 0% | 60k / 73k | After a code update the web server keeps serving stale framework caches. Clear them once after the code changes. |

## What goes wrong without or with a map

- **The request leaves out the fact that matters.** On the MISP password-reset change, the cause was that a
  configuration file copied before an earlier fix lacks a flag. The request did not say so. With the map, all three runs
  concluded that the code was already fixed and named no file.
- **The real change chose another design.** On MISP's stale cache, all nine runs put the fix in the update command; the
  merged change checks a fingerprint on the next web request. Both are defensible, and the score counts only the second.
- **The change spans several modules or languages.** wazuh's stale node name and content-download warning were among
  the worst cases (0% to 17% recall without a map and
  with the overview): the plan missed most or all of the places.

## Limits

- Two kinds of map were tested. Not tested: one curated by the team, one organised by task ("to add a detection
  modifier, look here"), and a call graph.
- The expected answer is one valid design, not the only one, so recall understates some good plans.
- Three runs per cell: a difference of a few points on one repository means little.
- The requests are rewritings of the real descriptions; a user's request is often vaguer.
- Recent changes are not proof against training data. Those of capa and part of IntelOwl date from before the model's
  knowledge cutoff (June 2026); the others are later.
- Differences between repositories mix size, language and how hard the chosen changes are. Do not read them as the
  effect of size alone.
- One run tried to search from the root of the file system; it was refused.

## Second map: a complete catalogue

The first map was weak: of the 89 files the real changes touched, it wrote out the full path of
13 and mentioned the file name of 46, some of them ambiguous. So a second one was built,
with one entry for **every** source file, in text files that the agent searches:

- a description of at most 35 words, written by `claude-sonnet-5-5` from the path, the names defined and the first
  1,800 characters;
- the functions and classes it defines, found by a script;
- the files that changed with it in earlier commits. All clones but IntelOwl's were shallow, so this part was often
  thin: 8% of the entries for capa and 5% for velociraptor had any.

The script reads no request. Building the six catalogues cost $24.47 at list price (7,101 files, 2.5 MB of text). The
agent was told to search the catalogue and to look up related files before answering; it did in 90 of 93 runs. Same
requests, three runs each.

| Recall | No map | Overview | Catalogue |
| --- | --- | --- | --- |
| pySigma | 67% | 61% | 51% |
| IntelOwl | 89% | 91% | 93% |
| capa | 91% | 94% | 87% |
| velociraptor | 66% | 60% | 66% |
| wazuh | 52% | 52% | 52% |
| MISP | 62% | 53% | 63% |
| **All 93 runs** | **72%** | **69%** | **69%** |
| Precision | 78% | 73% | 73% |
| Tokens per plan | 78k | 95k | 78k |
| Cost per plan | $0.084 | $0.100 | $0.079 |

Recall went up against no map on 4 requests, down on 6 and stayed the same on 21.

**A flaw of the setup, and why it does not change the result.** Both maps were built from the oldest starting point of
each repository, so they were out of date for the later requests: 13 of the 86 expected files that existed before the
change did not exist when the maps were built. (Three more expected files were created by the change itself, so no plan
could name them.) On the 23 requests whose files were all in the maps, recall is still 78% with no map, 76% with the
overview and 76% with the catalogue. Most of pySigma's drop with the catalogue comes from
one request touching code added after it was built: an out-of-date map may hurt, which this test was not designed to
show.

## What it means for the factory

- Do not build a written map or a file catalogue as a default step.
- The thing to improve is recall on large repositories. Candidates, to test the same way before adopting one: a call
  graph; a planning instruction that asks for the callers and the other layers to be checked;
  a second agent that looks for what the plan forgot.
