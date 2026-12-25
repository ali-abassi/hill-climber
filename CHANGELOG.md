# Changelog

## Unreleased

- Noise no longer passes as a gain. With `--repeats` or `--holdout-repeats`
  above 1 a gain must also hold up pair by pair, otherwise it is rejected as
  `within_noise`. A change that does nothing was promoted in about 3 of 10 runs
  at three repeats; now it is about 1 in 20. A noisy gain that used to be
  promoted can now be rejected: add repeats to prove a small one.
- A gate that the incumbent reported and the candidate did not now rejects the
  candidate as `gate_missing`. It used to count as passed.
- `--mutable '!path'` now takes that file or folder away from the other patterns.
  It used to open every other file in the repository.
- A run warns when `--mutable` covers the script that `--eval` runs directly, because a
  candidate could write its own development score there.
- Files that are not UTF-8 are applied byte for byte. A changed Latin-1 line used
  to be damaged, or the winner could not be applied at all.
- Processes an evaluator leaves in its process group are stopped once it has
  exited and closed its output, so they cannot answer for the next candidate.
- With `--json`, a rejected request prints its error as JSON too.
- A kill or power cut at any moment leaves an experiment that `resume` can
  finish. In one spot it used to be unreadable for ever, best version included.
- A holdout command that fails before the winner is graded can be repaired and
  resumed; it used to throw the winner away. A round winner that is not promoted
  is kept as `unpromoted.patch`.
- When the winner itself breaks the holdout evaluator, the run ends `retained`
  with the reason `holdout_evaluator_failed` instead of an error.
- A full disk, or anything else that keeps evidence from being saved, stops the
  run with `E_SAVE` instead of blaming the candidate.
- `resume` no longer waits for ever on a lock whose process number now belongs
  to another program, or on an empty lock left by a power cut.
- Closing the terminal saves a checkpoint, `nohup` outlives it, and a climb no
  longer dies when nobody reads its progress (`| head`).
- `--eval` and `--holdout-eval` commands that do not exist are refused before the
  first model turn, without creating the experiment folder.
- Ctrl-C and SIGTERM now stop evaluators, checkpoint and release the lock. The
  Python wrapper used to kill the controller 0.25 seconds after Ctrl-C.
- Personal Git settings (`diff.noprefix`, `diff.external`, `color.diff`), file
  listings over 2 MiB and paths with spaces in printed commands no longer break
  a run. Running before `npm ci` says so.
- `npm ci` no longer downloads the SDK's 280 MB copy of Codex; runs use the
  `codex` on your PATH. `npm ci --include=optional` brings the copy back.
- Worktree commands run in turn, so parallel candidates can no longer be lost
  to Git's own bookkeeping, and `status`, `inspect` and `stop` wait for a live
  checkpoint instead of reporting damaged evidence.
- `python3 -m tests` runs the suite several tests at once.
- Upgraded `minimatch` to 11.0.22 for two advisories; Node 20 is now the floor.
- Errors found before the controller starts, wrong arguments included, exit 2 and
  with `--json` print the same JSON error document as every other error. A missing
  `--env` variable used to exit 1, which means "no better version found".
- A wrong `--details-file` or path is named instead of blaming Node, scores such
  as `nan` are refused, and an `--env` name that is not set is given by its
  position, because `--env $TOKEN` typed for `--env TOKEN` printed the token.
- Climbs started in the same second get their own default folders, and an empty
  `XDG_STATE_HOME` no longer puts evidence inside the repository.

- Added `hill-climber ui`: a local workbench with adaptive planning for six
  artifact types, bounded no-apply command preparation, downloadable briefs,
  verified result/candidate views, responsive charts, a task guide and a genuine
  no-model demo. It never launches real model turns from the browser.
- Reworked assistant and candidate instructions around evaluator validation,
  small pilots, task-specific checks, development feedback and truthful
  acceptance. Added six worked task recipes and delivery/command/integrity
  regression checks; real-model cross-domain quality remains unmeasured.

- Added opt-in `--evaluation-parallel` (1–8, default 1) for independent
  development graders, with isolated worktrees, paired sequential repeats,
  deterministic selection, and serial holdout evaluation. Added a no-model
  controller throughput benchmark; keep grading serial for timing metrics.
- Made worktree creation/removal asynchronous and skipped redundant pruning
  after successful removal. Subprocess output now accumulates bounded chunks
  and concatenates once, preserving split UTF-8 and the 2 MiB per-stream cap.
- Drain all in-flight workers before releasing the writer lock on failure or
  interruption. Resume validates candidate artifacts against the ledger,
  never resurrects failed evaluations, restores completed holdout promotion,
  and refuses fresh model turns after a stop request or exhausted budgets.
- Account for reported SDK usage at generation rather than successful grading
  in new experiments; preserve traces and known usage on malformed or failed
  streams. Keep legacy experiment accounting compatible on resume.
- Supply baseline diagnostics to the first round and prioritize recent
  development evidence when the reflection budget fills.
- Updated the locked `brace-expansion` dependency from 2.1.4 to 2.1.7, fixing
  the production dependency audit. Added deterministic lifecycle coverage for
  throughput, buffering, recovery, artifact integrity, and token accounting.

- Added `benchmarks/prompt`, the first disclosed non-code climb. The mutable
  artifact is a Markdown routing prompt; a pinned DeepSeek Flash evaluator with
  medium reasoning and host-enforced structured output scores exact queue
  accuracy over private labeled examples. Two real Codex rounds improved
  development accuracy from 0.611 to 1.000 and independent holdout accuracy
  from 0.704 to 1.000, then stopped on `target_achieved`. Two earlier evaluator
  designs were rejected rather than
  published: one measured output formatting instead of semantics, and one was
  too sparse around a `$50` policy boundary, allowing a wrong `$100` policy to
  score 0.933. The hardened evaluator adds dense boundary and prompt-injection
  coverage; the wrong policy then falls to 0.833 while the true policy remains
  1.000. Reasoning level was measured rather than assumed: medium reached
  1.000 with zero observed variance, versus 0.967 for non-reasoning inference.
- Repositioned the project around measurable file-backed artifacts rather than
  code alone. Code, prompts, designs, configs, and other artifacts use the same
  isolated-candidate, external-score, private-holdout contract.
- Added `benchmarks/iteration`, a disclosed controlled experiment on whether
  rounds actually help. Every previous disclosed run was single-round, and the
  only multi-round evidence used a deterministic generator, so the premise the
  project is named after was untested with a real model. At an identical
  16-candidate budget, multi-round (4x4) produced a promoted patch 6.8% faster
  than one-shot (16x1) -- Mann-Whitney n=25 per arm, p=0.000003 -- for 71% more
  tokens. Rounds 3 and 4 found nothing, so `--rounds 2` was the efficient
  setting on that task. Includes `verify_task_suitability.py`, which rejected
  the first candidate task because a single O(n^2) fix captured 93.6% of the
  achievable gain, before any tokens were spent.
- Refused a holdout evaluator tracked inside the source repository with
  `E_HOLDOUT_EXPOSED`, before any candidate is generated. Every candidate
  worktree is a full clone, so a tracked holdout was readable by every
  candidate while the receipt still reported an independent promotion. Other
  tracked paths matching `holdout` now raise a warning.
- Recorded `promotion.holdout_independent` in the receipt, and warned at
  launch, when `--eval` and `--holdout-eval` are the same command. Such a run
  cannot detect overfitting, so it must not read as independently verified.
- Warned when `--repeats` or `--holdout-repeats` is 1, because the
  repeat-robustness gate compares `low` values that collapse to the single
  score, letting measurement noise be promoted on a noisy metric. Documented
  noise floors, repeats, and `--min-gain` in README and SKILL.md.
- Added multi-file coverage: a candidate spanning two declared-mutable files is
  promoted as one patch, while a candidate that also writes outside every glob
  is still refused. Previously every test and benchmark was single-file.
- Documented that evaluator output written into the workspace makes it dirty and
  stops the next run with `E_DIRTY`.
- Added repeatable `--env KEY` / `--env KEY=VAL` so setup, evaluator, and
  holdout-evaluator commands can receive exactly the extra variables they need.
  `KEY` inherits from the caller without placing its value in argv; durable
  manifests store names only, never values; resume rehydrates from the current
  environment. Reserved `HILL_CLIMBER_*` keys cannot be overridden, and
  candidate shells still receive only the fixed sanitized environment. This
  replaces an initial implementation that incorrectly persisted literal env
  values in `manifest.json`; the flaw was caught before any secret-bearing
  artifact was committed or pushed.

## 0.4.0 — 2026-08-24

- Added bounded actionable evaluator feedback and preserved per-repeat metrics
  as development evidence for later rounds.
- Added reflective candidate memory containing strategy, mechanism,
  hypothesis, diagnostics, and keep/reject decisions without exposing holdout
  evidence.
- Added accepted and rejected lineage edges to every score report so the chart
  shows the actual routes attempted from each incumbent.
- Added a source-level GEPA/DSPy/GEPA Viz survey with an explicit steal-now,
  defer, and avoid decision record.

## 0.3.0 — 2026-08-24

- Replaced the one-jump README hero with a disclosed four-round protocol
  receipt that plots 20 candidates, four strict keeps, rejected routes, and the
  verified incumbent staircase from `0 → 5 → 10 → 15 → 20`.
- Added a calibrated LLM-judge contract for hill-climbing logos and other
  subjective artifacts without presenting a single model verdict as truth.
- Replaced the abstract route mark with a generated human rock-climber emblem,
  delivered as a real transparent PNG and validated on light and dark surfaces
  from 32 to 144 pixels.
- Rebuilt every generated run report around an empirical score trajectory:
  candidate results, round incumbents, selected patch, holdout verdict, usage,
  and application state.
- Added a disclosed real-Codex smoke benchmark with its frozen task, evaluator,
  manifest, hash-chained ledger, winner patch, receipt, and rendered report.
- Fixed `--no-apply` so promoted runs always save `winner.patch` while leaving
  the source checkout untouched.
- Documented the round-boundary token-budget overshoot and benchmark evidence
  limits instead of presenting them as stronger guarantees.

## 0.2.0 — 2026-08-24

- Renamed the project, repository, package, CLI, skill, schemas, and local state
  namespace to Hill Climber.
- Added an original two-color summit-route logo and a rendered GitHub hero that
  explains five-candidate selection and private-holdout promotion.
- Rebuilt the README around a verified quickstart, real receipts, progressive
  disclosure, honest alternatives, and explicit security boundaries.
- Added an automatic graphical `report.svg` to every completed experiment,
  including baseline-retained and holdout-reverted outcomes.

## 0.1.0 — 2026-08-24

- Initial standalone public release.
- Five isolated Codex SDK candidates per round with deterministic ranking.
- Detached development grading and one-time private-holdout promotion.
- Mutable-path enforcement, finite budgets, hash-chained evidence, durable
  resume, graceful stop, and apply-after-promotion behavior.
- ChatGPT subscription authentication through the cached Codex CLI session.
- Agent operating contract in `SKILL.md` and deterministic lifecycle suite.
