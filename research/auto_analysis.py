"""Generate shareable research statistics from coded, de-identified observations."""
import pandas as pd
from scipy.stats import mannwhitneyu, spearmanr

from src.calculator import load_rules
from src.research_store import GROWTH_NOTE_METRIC, GROWTH_THEME_METRIC, RULE_CHANNEL_METRIC, RULE_CHANNELS

GROWTH = {"professional": "专业知识", "research": "科研能力", "practice": "实践能力",
          "teamwork": "团队协作", "innovation": "创新能力"}
MIN_CELL = 5
MIN_COMPARE = 10
STATUS_VERSION = 1


def metric_status(valid_people, published):
    if published:
        return "ready"
    if valid_people == 0:
        return "no_answers"
    if valid_people < MIN_CELL:
        return "insufficient"
    return "privacy_protected"


def visible_count(n):
    return n if n >= MIN_CELL else None


def distribution(series, bins=None):
    """Use complete cases and suppress the entire table if any cell is small."""
    valid = series.dropna()
    if bins is not None:
        valid = pd.cut(valid.astype(float), bins=bins, include_lowest=True)
    counts = valid.value_counts()
    counts = counts[counts > 0]
    if counts.empty or counts.min() < MIN_CELL:
        return None
    return {"n": len(valid), "values": {str(k): int(v) for k, v in counts.items()}}


def achievement_question_metrics(achievements, core_count):
    metrics = {}
    channels_by_person = {}
    growth_people = set()
    for row in achievements:
        person = row["participant"]
        channels_by_person.setdefault(person, set()).update(row.get("rule_channels", []))
        if row.get("growth_reported"):
            growth_people.add(person)
    signatures = {}
    for channels in channels_by_person.values():
        # An explicit report of no channel contributes when no channel was reported elsewhere.
        if len(channels) > 1:
            channels.discard(RULE_CHANNELS[-1])
        if channels:
            signature = frozenset(channels)
            signatures[signature] = signatures.get(signature, 0) + 1
    n_channels = sum(signatures.values())
    if signatures and min(signatures.values()) >= MIN_CELL and core_count - n_channels not in range(1, MIN_CELL):
        values = {option: sum(n for signature, n in signatures.items() if option in signature)
                  for option in RULE_CHANNELS if any(option in signature for signature in signatures)}
        metrics[RULE_CHANNEL_METRIC] = {"n": n_channels, "values": values}
    n_with_achievement = len(channels_by_person)
    n_growth = len(growth_people)
    if (n_growth >= MIN_CELL and n_with_achievement - n_growth not in range(1, MIN_CELL)
            and core_count - n_with_achievement not in range(1, MIN_CELL)):
        metrics[GROWTH_NOTE_METRIC] = {"n": n_with_achievement, "values": {"填写成长价值": n_growth}}
    return metrics


def achievement_breakdowns(achievements, core_count):
    """Publish exact preset slices only if their combined participant patterns are large enough."""
    categories = {rule.rule_id: rule.category for rule in load_rules()}
    slices = {"项目类型": {}, "信息渠道": {}, "登记季度": {}}
    profiles = {}
    for row in achievements:
        channels = tuple(row.get("rule_channels", ()))
        growth_reported = bool(row.get("growth_reported"))
        category = categories.get(row.get("rule"))
        quarter = row.get("quarter")
        person = row["participant"]
        profiles.setdefault(person, set()).add((category, quarter, channels, growth_reported))
        if category:
            slices["项目类型"].setdefault(category, []).append(row)
        if quarter:
            slices["登记季度"].setdefault(quarter, []).append(row)
        for channel in channels:
            slices["信息渠道"].setdefault(channel, []).append(row)
    signatures = {}
    for profile in profiles.values():
        signature = frozenset(profile)
        signatures[signature] = signatures.get(signature, 0) + 1
    if not signatures or min(signatures.values()) < MIN_CELL:
        return {}
    return {
        axis: {label: metrics for label, rows in sorted(groups.items())
               if (metrics := achievement_question_metrics(rows, core_count))}
        for axis, groups in slices.items()
    }


def analyze(cohorts, observations, quality):
    counts = {cohort: cohorts.count(cohort) for cohort in ("core", "other", "unconfirmed")}
    starts = {cohort: visible_count(n) for cohort, n in counts.items()}
    starts["all"] = None if any(0 < n < MIN_CELL for n in counts.values()) else visible_count(len(cohorts))
    core = counts["core"]
    coverage = {"status": "no_sample" if core == 0 else "insufficient" if core < MIN_CELL else "ready",
                "n": 0 if core == 0 else visible_count(core)}
    result = {"counts": starts, "metrics": {}, "comparisons": {},
              "status_version": STATUS_VERSION, "coverage": coverage, "metric_status": {},
              "quality": {key: visible_count(value) for key, value in quality.items()}}
    if core < MIN_CELL:
        return result

    achievement = [r for r in observations if r["kind"] == "achievement" and r["state"] == "active"]
    activities = [r for r in observations if r["kind"] == "activity" and r["state"] == "active"]
    active_entities = {r["entity"] for r in activities}
    projects = [r for r in observations if r["kind"] == "project" and r["activity"] in active_entities]
    # First aggregate project answers per pseudonymous student.
    numbers = ["hours", "awarded", "resource", "incentive", *GROWTH]
    project = pd.DataFrame(projects, columns=["participant", "completed", *numbers])
    project[numbers] = project[numbers].apply(pd.to_numeric)
    participant = project.groupby("participant")[numbers].mean()
    participant["resource"] = project.groupby("participant")["resource"].max()
    participant["incentive"] = project.groupby("participant")["incentive"].max()
    participant["completed"] = project.groupby("participant")["completed"].max()
    metrics = result["metrics"]
    metrics.update(achievement_question_metrics(achievement, counts["core"]))
    result["achievement_breakdowns"] = achievement_breakdowns(achievement, counts["core"])
    themes_by_person = {}
    for row in achievement:
        themes_by_person.setdefault(row["participant"], set()).update(row.get("growth_themes", ()))
    theme_signatures = {}
    for themes in themes_by_person.values():
        if themes:
            signature = frozenset(themes)
            theme_signatures[signature] = theme_signatures.get(signature, 0) + 1
    n_themes = sum(theme_signatures.values())
    if (theme_signatures and min(theme_signatures.values()) >= MIN_CELL
            and counts["core"] - n_themes not in range(1, MIN_CELL)):
        metrics[GROWTH_THEME_METRIC] = {"n": n_themes, "values": {
            label: sum(n for signature, n in theme_signatures.items() if label in signature)
            for label in sorted(set().union(*theme_signatures))}}
    n_achievement = len({r["participant"] for r in achievement})
    if n_achievement >= MIN_CELL and counts["core"] - n_achievement not in range(1, MIN_CELL):
        metrics["有效成果记录数"] = {"n": n_achievement, "values": {"成果记录": len(achievement)}}
    by_category = {}
    for r in activities:
        by_category.setdefault(r["category"], set()).add(r["participant"])
    signatures = {}
    for person in {r["participant"] for r in activities}:
        signature = tuple(sorted(key for key, people in by_category.items() if person in people))
        signatures[signature] = signatures.get(signature, 0) + 1
    if signatures and min(signatures.values()) >= MIN_CELL and counts["core"] - sum(signatures.values()) not in range(1, MIN_CELL):
        metrics["项目类型 · 登记人数"] = {"n": len(set().union(*by_category.values())),
            "values": {key: len(people) for key, people in by_category.items()}}
    for key, title, bins in (
        ("hours", "项目平均投入 · 小时", [0, 10, 30, 60, 120, 10000]),
        ("awarded", "每项目平均实际认定分 · 学生自报", [0, 2, 5, 10, 20, 100]),
        ("resource", "至少一个项目获得资源支持", None),
        *((key, f"{label}自评 · 1–5 分", [1, 2, 3, 4, 5]) for key, label in GROWTH.items()),
        ("incentive", "至少一个项目受加分激励", None),
        ("completed", "至少完成一项自报活动", None),
    ):
        value = distribution(participant[key], bins)
        if value and (counts["core"] - value["n"] == 0 or counts["core"] - value["n"] >= MIN_CELL):
            metrics[title] = value

        result["metric_status"][title] = metric_status(int(participant[key].notna().sum()), title in metrics)

    for title, valid in {
        "有效成果记录数": n_achievement,
        "项目类型 · 登记人数": sum(signatures.values()),
        RULE_CHANNEL_METRIC: len({row["participant"] for row in achievement if row.get("rule_channels")}),
        GROWTH_NOTE_METRIC: len({row["participant"] for row in achievement if row.get("growth_reported")}),
        GROWTH_THEME_METRIC: n_themes,
    }.items():
        result["metric_status"][title] = metric_status(valid, title in metrics)

    hours_and_awarded = participant[["hours", "awarded"]].dropna()
    if len(hours_and_awarded) >= 2 * MIN_COMPARE and hours_and_awarded.nunique().min() >= 3:
        rho, p = spearmanr(hours_and_awarded["hours"], hours_and_awarded["awarded"])
        result["comparisons"]["投入与自报认定分 Spearman"] = {
            "n": len(hours_and_awarded), "rho": round(float(rho), 2), "p": round(float(p), 4)}
    participant["growth"] = participant[list(GROWTH)].mean(axis=1, skipna=False)
    support = participant[["resource", "growth"]].dropna()
    no = support.loc[support["resource"] == 0, "growth"]
    yes = support.loc[support["resource"] == 1, "growth"]
    if min(len(no), len(yes)) >= MIN_COMPARE and support["growth"].nunique() >= 3:
        u, p = mannwhitneyu(yes, no, alternative="two-sided")
        result["comparisons"]["资源支持组与未支持组成长自评 Mann–Whitney"] = {
            "n_support": len(yes), "n_no_support": len(no), "p": round(float(p), 4),
            "rank_biserial": round(2 * float(u) / (len(yes) * len(no)) - 1, 2)}
    return result
