from streamlit.testing.v1 import AppTest
from src.competition_survey_ui import load, metrics, chart, SECTIONS
def test_public_summary_and_charts():
    d=load()
    assert metrics(d)==dict(total=50,consistent=13,conflict=36,general=7,recommendation=6)
    for key in {k for section in SECTIONS.values() for k in section}:
        f,caption=chart(d,key)
        assert f.data and "n=" in caption
def test_eight_s3_profiles():
    a=AppTest.from_string("from src.competition_survey_ui import render\nrender()",default_timeout=60).run()
    a.radio[0].set_value("7 八类竞赛综合评价").run()
    assert not a.exception and len(a.selectbox[0].options)==8
    for i in range(8):
        a.selectbox[0].select_index(i).run()
        assert not a.exception and a.get("plotly_chart")
        assert any(m.label=="S3模型均分" for m in a.metric)
