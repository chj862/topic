from types import SimpleNamespace

from src import analytics_ui, db, research_store as store


def test_live_metrics_follow_shared_answer_and_record_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_DB_PATH", str(tmp_path / "live.sqlite"))
    monkeypatch.setenv("ENABLE_DYNAMIC_RESEARCH", "1")
    db.init_db()
    with store.connect_app() as conn:
        store.setup(conn)

    first, second = store.RULE_CHANNELS[:2]
    items = {}
    for index in range(5):
        account = f"research-test-{index}"
        db.get_or_create_user(account, "虚构测试", "temporary-test-password")
        store.grant(account)
        store.confirm(account, "core")
        answer = ([first], "通过测试练习了团队协作")
        item = db.add_achievement(account, "虚构测试成果", "R001", "进行中",
                                  business_answers=answer, research_answers=answer)
        assert db.achievement_answers(account, item)["growth_note"] == answer[1]
        items[account] = item

    for account in ("private-test", "DEMO-test"):
        db.get_or_create_user(account, "虚构对照", "temporary-test-password")
        answer = ([second], "科研")
        db.add_achievement(account, "虚构对照成果", "R001", "进行中",
                           business_answers=answer, research_answers=answer)

    charts, notices = [], []
    monkeypatch.setattr(analytics_ui, "st", SimpleNamespace(
        plotly_chart=lambda figure, **kwargs: charts.append(figure),
        info=notices.append, warning=notices.append, caption=lambda message: None,
        selectbox=lambda label, options, **kwargs: options[0],
    ))

    def render(dimension, metric):
        charts.clear()
        notices.clear()
        analytics_ui.render_app_metric(dimension, metric)
        return charts[0].data[0] if charts else None

    def channel_bars():
        return render("资源与机会公平", store.RULE_CHANNEL_METRIC)

    assert list(channel_bars().y) == [first]
    assert list(channel_bars().x) == [5]
    first_account, first_item = next(iter(items.items()))
    updated = ([second], "通过测试练习了科研")
    db.update_achievement(first_account, first_item, business_answers=updated, research_answers=updated)
    assert channel_bars() is None
    assert any("隐私发布门槛" in message for message in notices)

    for account, item in items.items():
        db.update_achievement(account, item, business_answers=updated, research_answers=updated)
        assert db.achievement_answers(account, item)["rule_channels"] == [second]
    assert list(channel_bars().y) == [second]
    assert list(channel_bars().x) == [5]

    def theme_bars():
        return render("长期成长价值", store.GROWTH_THEME_METRIC)

    themes = theme_bars()
    assert list(themes.y) == ["科研能力"]
    assert list(themes.x) == [5]
    assert "通过测试练习了科研" not in str(themes)

    for account, item in items.items():
        db.archive_achievements(account, [item])
    assert theme_bars() is None
    for account in items:
        db.restore_archived_achievements(account)
    assert list(theme_bars().x) == [5]
    for account, item in items.items():
        db.delete_achievement(account, item)
    assert theme_bars() is None
