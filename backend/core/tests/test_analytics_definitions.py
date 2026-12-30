"""Every analytics figure is documented (SP-21's exit criterion): `docs/analytics/metrics.md`
names each metric, funnel stage and KPI the catalogue defines, with the catalogue's own words."""

from __future__ import annotations

import re
from pathlib import Path

from hirevion_core.analytics.catalogue import (
    ADVERSE_IMPACT,
    ANALYTICS,
    FUNNEL,
    KPIS,
    SCORE_RESULTS,
    SCORE_VALIDITY,
)

DOC = Path(__file__).resolve().parents[3] / "docs" / "analytics" / "metrics.md"


def test_every_metric_is_in_the_definitions_page_word_for_word() -> None:
    text = DOC.read_text(encoding="utf-8")
    for metric in (*ANALYTICS, *KPIS):
        assert f"`{metric.key}` ({metric.unit}): {metric.definition}" in text, metric.key
    for key, definition in (*FUNNEL, *SCORE_RESULTS):
        assert f"`{key}`: {definition}" in text, key
    assert ADVERSE_IMPACT in text
    assert SCORE_VALIDITY in text


def test_the_page_never_points_at_our_own_papers() -> None:
    shown = [m.definition for m in (*ANALYTICS, *KPIS)]
    shown += [words for _, words in (*FUNNEL, *SCORE_RESULTS)]
    ours = re.compile(r"PRD|ADR-\d|SP-\d")
    assert not [words for words in (*shown, ADVERSE_IMPACT, SCORE_VALIDITY) if ours.search(words)]


def test_there_are_twelve_analytics_nine_stages_and_twenty_kpis() -> None:
    assert len(ANALYTICS) == 12
    assert len(FUNNEL) == 9
    assert len(KPIS) == 20
    assert len({m.key for m in KPIS}) == 20
