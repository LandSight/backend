"""LLM-backed interpretation grader.

Adapted from the Explingo paper: every explanation is graded on four metrics
with fixed numeric rubrics — accuracy (``0..1``), completeness (``0..2``),
fluency (``0..4``) and conciseness (``0..4``) — and the pass decision is a
threshold on the weighted total score, not free-form reviewer text. The three
language metrics are assessed by independent model calls (each its own chat,
sharing no context with the generator or with the other metrics), while
conciseness is computed deterministically from the word count.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from app.module.interpretation.domain.value_object import (
    GradeVerdict,
    NarrativeAccuracy,
    NarrativeCompleteness,
    NarrativeConciseness,
    NarrativeFluency,
)
from app.platform.logging import get_logger


if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.module.interpretation.domain.value_object import Prompt
    from app.module.interpretation.infrastructure.llm.llm_client import LLMClient
    from app.module.interpretation.infrastructure.llm.prompt_builder import LlmPromptBuilder


class LlmGrader:
    """Grades an explanation on the Explingo metrics with independent passes.

    Every metric is assessed in its own chat — an independent assessor that
    shares no context with the generator or with the other metrics. Following
    the paper, each language metric is sampled several times and averaged, and
    a disagreement warning is logged when the samples do not mostly agree. The
    samples of one metric run one after another: the llama.cpp server is the
    bottleneck (``--parallel`` slots), so issuing them concurrently would only
    pile requests up in its queue. The conciseness grade is computed from the
    word count. When the weighted score does not reach the threshold the
    verdict is rejected and carries remediation remarks; the grader never
    rewrites the text itself.
    """

    # Guardrail threshold on the normalized (0..1) weighted grade of
    # :class:`GradeVerdict`: a text below it is rejected and regenerated once
    # with remediation remarks. 0.8125 means the text keeps at most 3 of the
    # 16 weighted rubric points lost, so a fully failed metric — accuracy,
    # completeness or conciseness at zero — always rejects the text.
    _PASS_THRESHOLD: Final = 0.8125

    # Longest ideal number of words of an explanation per listed fact item;
    # the deterministic conciseness grade scales linearly from a full 4 at
    # this limit down to 0 at twice the limit.
    _WORDS_PER_ITEM: Final = 40.0
    _MAX_CONCISENESS: Final = 4.0

    # The paper grades every narrative five times and averages the grades,
    # alerting when fewer than four of the five samples agree. The number of
    # samples is configurable for cheaper local runs.
    _SAMPLES: Final = 5
    _AGREEMENT_MIN: Final = 4

    # Neutral grades accepted when a grader call returns an unparseable
    # answer: an unmeasurable metric must not reject a good text.
    _ACCURACY_FALLBACK: Final = 1.0
    _COMPLETENESS_FALLBACK: Final = 2.0
    _FLUENCY_FALLBACK: Final = 4.0

    # Rubric bounds of the LLM-graded metrics.
    _ACCURACY_BOUNDS: Final = (0.0, 1.0)
    _COMPLETENESS_BOUNDS: Final = (0.0, 2.0)
    _FLUENCY_BOUNDS: Final = (0.0, 4.0)

    _NUMBER: Final = re.compile(r"[-+]?\d+(?:\.\d+)?")

    def __init__(
        self,
        llm_client: LLMClient,
        prompt_builder: LlmPromptBuilder,
        samples: int = _SAMPLES,
    ) -> None:
        if samples < 1:
            message = f"Grader samples must be positive, got {samples}."
            raise ValueError(message)
        self._llm_client = llm_client
        self._prompt_builder = prompt_builder
        self._samples = samples
        self._logger = get_logger("app.interpretation.grader")

    async def grade(self, facts: str, explanation: str, item_count: int) -> GradeVerdict:
        """Grade ``explanation`` against ``facts``.

        ``item_count`` is the number of fact items (metrics, aspects or
        restrictions) the explanation was written from; it feeds the
        deterministic conciseness grade.
        """
        accuracy, completeness, fluency = await asyncio.gather(
            self._assess(
                self._prompt_builder.accuracy_prompt(facts, explanation),
                self._ACCURACY_BOUNDS,
                self._ACCURACY_FALLBACK,
                "accuracy",
            ),
            self._assess(
                self._prompt_builder.completeness_prompt(facts, explanation),
                self._COMPLETENESS_BOUNDS,
                self._COMPLETENESS_FALLBACK,
                "completeness",
            ),
            self._assess(
                self._prompt_builder.fluency_prompt(facts, explanation),
                self._FLUENCY_BOUNDS,
                self._FLUENCY_FALLBACK,
                "fluency",
            ),
        )
        verdict = GradeVerdict(
            accuracy=NarrativeAccuracy(accuracy),
            completeness=NarrativeCompleteness(completeness),
            fluency=NarrativeFluency(fluency),
            conciseness=NarrativeConciseness(self._conciseness(len(explanation.split()), item_count)),
        )
        if not self.passes(verdict):
            verdict = replace(verdict, issues=verdict.remediation())
        self._logger.info(
            "Graded explanation: score %.4f, ok=%s (accuracy=%g, completeness=%g, fluency=%g, conciseness=%g)",
            verdict.weighted_score,
            self.passes(verdict),
            accuracy,
            completeness,
            fluency,
            verdict.conciseness.unwrap(),
        )
        return verdict

    @classmethod
    def passes(cls, verdict: GradeVerdict) -> bool:
        """Whether a graded explanation reaches the guardrail threshold."""
        return verdict.weighted_score >= cls._PASS_THRESHOLD

    async def _assess(self, prompt: Prompt, bounds: tuple[float, float], fallback: float, metric: str) -> float:
        """Sample one metric sequentially and average its grades."""
        graded: list[float] = []
        for _ in range(self._samples):
            sample = await self._sample(prompt, bounds, metric)
            if sample is not None:
                graded.append(sample)
        if not graded:
            self._logger.warning("Grader %s returned no parsable grade; taking the neutral grade", metric)
            return fallback
        self._warn_on_disagreement(metric, graded)
        return sum(graded) / len(graded)

    async def _sample(self, prompt: Prompt, bounds: tuple[float, float], metric: str) -> float | None:
        """Run one grader pass and parse the rubric number; ``None`` when unparseable."""
        completion = await self._llm_client.complete(prompt)
        match = self._NUMBER.search(completion.unwrap())
        if match is None:
            self._logger.warning("Grader %s answer is not a number: %r", metric, completion.unwrap()[:200])
            return None
        low, high = bounds
        return min(max(float(match.group()), low), high)

    def _warn_on_disagreement(self, metric: str, graded: Sequence[float]) -> None:
        """Warn like the paper when the samples of a metric do not mostly agree."""
        if len(graded) < self._AGREEMENT_MIN:
            return
        agreed = max(Counter(graded).values())
        if agreed < self._AGREEMENT_MIN:
            self._logger.warning(
                "Grader %s samples disagree: %s (only %s of %s agree, expected %s)",
                metric,
                graded,
                agreed,
                len(graded),
                self._AGREEMENT_MIN,
            )

    @classmethod
    def _conciseness(cls, words: int, item_count: int) -> float:
        """Compute the deterministic word-count grade of the conciseness metric."""
        limit = item_count * cls._WORDS_PER_ITEM
        if limit <= 0:
            return cls._MAX_CONCISENESS
        if words <= limit:
            return cls._MAX_CONCISENESS
        if words >= 2 * limit:
            return 0.0
        return cls._MAX_CONCISENESS * (2.0 - words / limit)


__all__ = ("LlmGrader",)
