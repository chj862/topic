from src.competition_survey_ui import load, profile, NAMES

def test_phase18_s3_values_preserved():
    data=load()
    for number in NAMES:
        row, q2, desc=profile(data,number)
        assert row["实际有效样本量n"]==int(desc["口径样本量N"].iloc[0])
        assert int(q2["实际有效样本量n"])>0
        assert 0<=float(row[next(k for k in row.index if k.startswith("S3综合均分"))])<=100
