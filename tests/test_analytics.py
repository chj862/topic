"""Checks the published counts and chart data without reading respondent rows."""
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import analytics as data
from src.analytics_ui import DIMENSIONS, figure


def test_all_four_dimensions_reuse_valid_materialized_chart_data():
    selections = {item for metrics in DIMENSIONS.values() for item in metrics}
    for item in selections:
        chart = (data.growth_chart() if item == "growth" else data.policy_chart() if item == "policy"
                 else data.question_chart(item))
        assert chart.source and chart.method
        assert len(chart.frame) > 0
        assert not chart.frame.isna().any().any()
        bars = figure(chart).data[0]
        assert list(bars.x) == chart.frame["value"].tolist()
        assert len(bars.customdata) == len(chart.frame)
        if chart.unit == "%":
            assert chart.frame["n"].eq(25).all()
            assert chart.frame["value"].between(0, 100).all()


def test_survey_scope_and_percentage_denominators():
    time = data.question_chart(7)
    assert "逐份答卷" in time.source and "缺失 0" in time.method
    row = time.frame.set_index("label").loc["2小时至不足5小时"]
    assert (row["count"], row["n"], row["value"]) == (8, 25, 32)
    assert time.frame["count"].sum() == 25
    resources = data.question_chart(13)
    assert "问卷星默认报告汇总" in resources.source
    assert "合计可超过 100%" in resources.method
    assert resources.frame["value"].sum() > 100
    assert "曾因缺少资源而放弃者" in data.question_chart(15).method


def test_growth_does_not_impute_missing_agreement_or_split_combined_option():
    chart = data.growth_chart()
    assert "Q19–Q23" in chart.source
    assert chart.frame["value"].tolist() == [76, 72, 64, 72, 64]
    values = data.question_chart(25)
    assert values.frame["label"].tolist() == list(data.GROWTH_VALUE_OPTIONS)
    assert "合并" not in values.method or "科研" in values.method
    assert "科研和创新为同一选项" in values.method


def test_policy_count_uses_rule_rows_and_keeps_unscored_category_out_of_plot():
    chart = data.policy_chart()
    assert chart.unit == "分"
    assert chart.frame["n"].sum() == 111
    assert "大学生服兵役" not in chart.frame["label"].tolist()
    assert "大学生服兵役" in chart.method and "实际获分" in chart.method
    assert chart.frame.set_index("label").loc["科研成果类", "value"] == 20


def test_missing_and_inconsistent_counts_are_rejected(monkeypatch):
    full = pd.DataFrame({"q_no": [7, 7], "option": ["甲", "乙"], "n": [10, 10],
                         "denominator": [20, 20], "pct": [50, 50]})
    monkeypatch.setattr(data, "_read", lambda _: full)
    assert "缺失 5" in data.question_chart(7).method
    full.loc[0, "n"] = 9
    with pytest.raises(ValueError):
        data.question_chart(7)
    full.loc[0, "n"] = None
    with pytest.raises(ValueError):
        data.question_chart(7)
