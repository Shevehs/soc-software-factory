# bench

- [`review_change/`](review_change/): eleven cases for the `review-change` sub-agent, run by hand with the real model
  (`python3 bench/review_change/run.py`). Not part of the unit tests or of CI.

Planned: a repository without real data and about fifteen PRs with injected defects, to prove each guardrail blocks what
it should.
