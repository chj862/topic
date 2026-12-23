from streamlit.testing.v1 import AppTest
from src.competition_survey_ui import load,profile,NAMES

def test_reviewed_profile_coverage():
    data=load()
    assert list(NAMES)==list(range(1,9))
    for number in NAMES:
        row,q2,table=profile(data,number)
        assert len(table)>25 and int(q2["实际有效样本量n"])>=int(row["实际有效样本量n"])
        assert table["口径样本量N"].astype(int).eq(int(row["实际有效样本量n"])).all()
        assert "Q7累计有效工时-档位分布" in table.index
def test_eight_competitions_switch():
    app=AppTest.from_string("from src.analytics_ui import render\nrender()",default_timeout=90).run()
    assert len(app.radio[0].options)==5
    app.radio[0].set_value("专项竞赛问卷").run()
    for number in NAMES:
        app.radio[1].set_value(number).run()
        assert not app.exception
        assert any(h.value==NAMES[number] for h in app.header)
        assert len(app.get("plotly_chart"))>=5
        assert len(app.radio)==2
