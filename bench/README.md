# bench

- [`review_change/`](review_change/): thirteen cases for the `review-change` sub-agent, run by hand with the real model
  (`python3 bench/review_change/run.py`; it needs a `claude` login and uses your allowance, 39 model runs by default).
  The model runs are not part of
  the unit tests or of CI; `tests/test_bench.py` checks that the cases build and that the grader can fail.

Planned: a repository without real data and about fifteen PRs with injected defects, to prove each guardrail blocks what
it should.
