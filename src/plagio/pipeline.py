"""Running a comparison plan over every pair of submissions (decision D13).

Stages run in order. Each one computes its criterion only for the pairs still
alive and keeps those that pass its cutoff, so an expensive criterion placed
after a cheap one only runs on the few pairs the cheap one let through. The
criteria the final order needs are then computed for the survivors.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import combinations

from plagio.analysis import Threshold, relative_threshold
from plagio.criteria import CRITERIA
from plagio.plan import WEIGHTED, Cutoff, Plan, Stage
from plagio.similarity import Comparison, IndexedComparison
from plagio.submissions import Submission
from plagio.units import Unit

# Called as ``progress(criterion title, pairs done, pairs to do)``.
Progress = Callable[[str, int, int], None]

# Below this many pairs, starting worker processes costs more than it saves.
_MIN_PAIRS_FOR_WORKERS = 32


@dataclass(slots=True)
class PairOutcome:
    """A pair of submissions and what the plan found about it."""

    a: Submission
    b: Submission
    comparisons: dict[str, Comparison] = field(default_factory=dict)
    stages_passed: int = 0
    score: float | None = None
    flagged: bool = False

    def metric(self, criterion: str, metric: str) -> float:
        comparison = self.comparisons[criterion]
        if metric == "similitud":
            return comparison.similarity
        return max(comparison.coverage_a, comparison.coverage_b)


@dataclass(frozen=True, slots=True)
class StageSummary:
    stage: Stage
    before: int
    after: int
    # The score a pair had to reach (``None`` without a cutoff), and for a
    # relative cutoff, the mean and deviation it came from.
    threshold: float | None
    statistics: Threshold | None


@dataclass(frozen=True, slots=True)
class PlanResult:
    plan: Plan
    submissions: tuple[Submission, ...]
    pairs: tuple[PairOutcome, ...]  # Final order: survivors first.
    stages: tuple[StageSummary, ...]

    def eligible_units(self, submission: Submission, criterion: str) -> list[Unit]:
        return eligible_units(submission, criterion, self.plan.min_size)


def eligible_units(submission: Submission, criterion: str, min_size: int) -> list[Unit]:
    """Units of a submission large enough to be compared with ``criterion``."""
    size = CRITERIA[criterion].size
    return [unit for unit in submission.units if size(unit) >= min_size]


def run_plan(
    submissions: Sequence[Submission],
    plan: Plan,
    progress: Progress | None = None,
    workers: int = 1,
) -> PlanResult:
    """Run ``plan`` over every pair; ``workers`` > 1 (or 0 for all CPUs) uses processes."""
    pairs = [PairOutcome(a, b) for a, b in combinations(submissions, 2)]
    engine = _Engine(submissions, plan.min_size, workers or os.cpu_count() or 1)
    summaries: list[StageSummary] = []
    try:
        alive = pairs
        for number, stage in enumerate(plan.stages, start=1):
            engine.compute(stage.criterion, alive, progress)
            scores = [pair.metric(stage.criterion, stage.metric) for pair in alive]
            kept, threshold, statistics = _apply(stage.cutoff, scores)
            summaries.append(StageSummary(stage, len(alive), len(kept), threshold, statistics))
            alive = [alive[k] for k in kept]
            for pair in alive:
                pair.stages_passed = number
        for criterion in plan.ranking.criteria():
            engine.compute(criterion, alive, progress)
    finally:
        engine.close()

    for pair in pairs:
        pair.score = _score(pair, plan)
        pair.flagged = plan.filters and pair.stages_passed == len(plan.stages)
    index = {id(submission): k for k, submission in enumerate(submissions)}
    ordered = sorted(
        pairs,
        key=lambda pair: (
            -pair.stages_passed,
            -(pair.score if pair.score is not None else -1.0),
            -_last_stage_metric(pair, plan),
            index[id(pair.a)],
            index[id(pair.b)],
        ),
    )
    return PlanResult(plan, tuple(submissions), tuple(ordered), tuple(summaries))


def _apply(cutoff: Cutoff, scores: list[float]) -> tuple[list[int], float | None, Threshold | None]:
    """Indices of the scores that pass, the threshold used, and its statistics."""
    if cutoff.kind == "absoluto":
        return [k for k, s in enumerate(scores) if s >= cutoff.value], cutoff.value, None
    if cutoff.kind == "relativo":
        threshold = relative_threshold(scores, cutoff.value)
        kept = [k for k, s in enumerate(scores) if threshold.exceeded_by(s)]
        return kept, threshold.value, threshold
    if cutoff.kind == "mejores":
        best = sorted(range(len(scores)), key=lambda k: -scores[k])[: int(cutoff.value)]
        return sorted(best), (scores[best[-1]] if best else None), None
    return list(range(len(scores))), None, None


def _score(pair: PairOutcome, plan: Plan) -> float | None:
    ranking = plan.ranking
    if ranking.by != WEIGHTED:
        if ranking.by not in pair.comparisons:
            return None
        return pair.metric(ranking.by, ranking.metric)
    if not all(key in pair.comparisons for key in ranking.weights):
        return None
    total = sum(ranking.weights.values())
    return sum(w * pair.metric(key, ranking.metric) for key, w in ranking.weights.items()) / total


def _last_stage_metric(pair: PairOutcome, plan: Plan) -> float:
    """Metric of the last stage the pair went through, to order those left behind."""
    if not plan.stages:
        return 0.0
    stage = plan.stages[min(pair.stages_passed, len(plan.stages) - 1)]
    if stage.criterion not in pair.comparisons:
        return 0.0
    return pair.metric(stage.criterion, stage.metric)


class _Engine:
    """Computes comparisons for a criterion, in this process or in workers."""

    def __init__(self, submissions: Sequence[Submission], min_size: int, workers: int) -> None:
        self._submissions = list(submissions)
        self._index = {id(submission): k for k, submission in enumerate(submissions)}
        self._min_size = min_size
        self._workers = workers
        self._pool: Executor | None = None
        self._eligible: dict[tuple[str, int], list[Unit]] = {}

    def units(self, criterion: str, k: int) -> list[Unit]:
        key = (criterion, k)
        if key not in self._eligible:
            self._eligible[key] = eligible_units(self._submissions[k], criterion, self._min_size)
        return self._eligible[key]

    def compare(self, criterion: str, i: int, j: int) -> IndexedComparison:
        return CRITERIA[criterion].compare(self.units(criterion, i), self.units(criterion, j))

    def compute(
        self, criterion: str, pairs: Sequence[PairOutcome], progress: Progress | None
    ) -> None:
        todo = [pair for pair in pairs if criterion not in pair.comparisons]
        if not todo:
            return
        tasks = [(criterion, self._index[id(p.a)], self._index[id(p.b)]) for p in todo]
        if self._workers > 1 and len(tasks) >= _MIN_PAIRS_FOR_WORKERS:
            chunk = max(1, len(tasks) // (self._workers * 8))
            results = self._executor().map(_worker_compare, tasks, chunksize=chunk)
        else:
            results = (self.compare(*task) for task in tasks)

        title = CRITERIA[criterion].title
        for done, (pair, (_, i, j), indexed) in enumerate(
            zip(todo, tasks, results, strict=True), start=1
        ):
            pair.comparisons[criterion] = indexed.resolve(
                self.units(criterion, i), self.units(criterion, j)
            )
            if progress is not None:
                progress(title, done, len(todo))

    def _executor(self) -> Executor:
        if self._pool is None:
            self._pool = ProcessPoolExecutor(
                self._workers,
                initializer=_init_worker,
                initargs=(self._submissions, self._min_size),
            )
        return self._pool

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown()
            self._pool = None


# Worker processes get the submissions once, then only indices.
_worker_engine: _Engine | None = None


def _init_worker(submissions: list[Submission], min_size: int) -> None:
    global _worker_engine
    _worker_engine = _Engine(submissions, min_size, 1)


def _worker_compare(task: tuple[str, int, int]) -> IndexedComparison:
    assert _worker_engine is not None
    return _worker_engine.compare(*task)
