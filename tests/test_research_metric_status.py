import pytest

from research.auto_analysis import analyze
from src.analytics_ui import APP_METRICS, APP_STATUS_MESSAGES
from src.research_store import RULE_CHANNEL_METRIC, RULE_CHANNELS


@pytest.mark.parametrize("sample,status,published_n", [(0, "no_sample", 0), (4, "insufficient", None), (5, "ready", 5)])
def test_dynamic_sample_status_and_visible_count(sample, status, published_n):
    result = analyze(["core"] * sample, [], {})
    assert result["coverage"] == {"status": status, "n": published_n}
    if sample == 5:
        titles = {title for group in APP_METRICS.values() for title in group}
        assert set(result["metric_status"]) == titles
        assert set(result["metric_status"].values()) == {"no_answers"}


@pytest.mark.parametrize("size,split,status", [(3, False, "insufficient"), (5, True, "privacy_protected"), (5, False, "ready")])
def test_channel_status_preserves_suppression(size, split, status):
    rows = [dict(participant=str(i), kind="achievement", state="active",
                 rule_channels=[RULE_CHANNELS[1 if split and i == 0 else 0]]) for i in range(size)]
    result = analyze(["core"] * 5, rows, {})
    assert result["metric_status"][RULE_CHANNEL_METRIC] == status
    assert (RULE_CHANNEL_METRIC in result["metrics"]) == (status == "ready")
    assert set(APP_STATUS_MESSAGES) == {"no_sample", "no_answers", "insufficient", "privacy_protected", "error"}
