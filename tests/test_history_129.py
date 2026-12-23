from src import history_129 as history
from streamlit.testing.v1 import AppTest


def test_aggregate_snapshot():
    d = history.load()
    assert len(d["T"]) == 35
    for q in range(1, 36):
        frame = history.chart(d, q).frame
        n = {3: 121, 5: 122, 9: 52, 15: 115, 32: 122}.get(q, 129)
        assert frame.n.eq(n).all() and frame["count"].between(0, n).all()
        if not d["T"][q - 1][3]:
            assert frame["count"].sum() == n
    assert d["G"] == [58, 23, 28, 15] and d["W"] == [74, 21, 12, 22]
    assert sum(row[1] for row in d["res"]) == 115
    assert d["sens"] == [72, 127]


def test_history_navigation():
    app = AppTest.from_string(
        "from src.analytics_ui import render\nrender()", default_timeout=10
    ).run()
    assert not app.exception
    seen = set()
    for dimension in app.radio[0].options[:4]:
        app.radio[0].set_value(dimension).run()
        for i in range(len(app.selectbox[0].options)):
            app.selectbox[0].select_index(i).run()
            assert (
                not app.exception
                and not app.warning
                and len(app.get("plotly_chart")) == 1
            )
            seen.add(app.selectbox[0].value)
    assert set(range(1, 36)) | set(history.EXTRA) | {"policy"} <= seen
