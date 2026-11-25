# -*- coding: utf-8 -*-
"""从已核对的 PDF 表格文本构建结构化规则库。

数据来源：
- data/processed/extracted_text.txt（纯文本层）
- data/raw/推免细则.pdf 第 10—12 页表格（用 PyMuPDF find_tables 逐格核对）

本脚本只转录原文中确实存在的加分项；不推断、不补档、不修改分值。
任一跨页合并单元格或原文未给出的分值均标记 needs_review。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "processed"

GROUP_RESEARCH = "科研创新能力加分"
GROUP_QUALITY = "素质能力加分"

CAP_RESEARCH = 60
CAP_QUALITY = 40
CAP_TOTAL = 100
CAP_SCHOOL_RESEARCH = 9
CAP_SCHOOL_QUALITY = 6

FIELDS = [
    "rule_id",
    "group",
    "category",
    "project",
    "competition_name",
    "competition_level",
    "award_level",
    "score",
    "score_detail",
    "applicable_conditions",
    "count_limit",
    "category_cap",
    "source_page",
    "source_text",
    "needs_review",
    "review_reason",
]

RULES: list[dict] = []


def add(
    *,
    group: str,
    category: str,
    project: str,
    score: int | None,
    competition_name: str = "",
    competition_level: str = "—",
    award_level: str = "—",
    score_detail: str = "",
    conditions: str = "",
    count_limit: str = "",
    category_cap: str,
    source_page: str,
    source_text: str,
    needs_review: bool = False,
    review_reason: str = "",
) -> None:
    RULES.append(
        {
            "rule_id": f"R{len(RULES) + 1:03d}",
            "group": group,
            "category": category,
            "project": project,
            "competition_name": competition_name,
            "competition_level": competition_level,
            "award_level": award_level,
            "score": score,
            "score_detail": score_detail,
            "applicable_conditions": conditions,
            "count_limit": count_limit,
            "category_cap": category_cap,
            "source_page": source_page,
            "source_text": source_text,
            "needs_review": needs_review,
            "review_reason": review_reason,
        }
    )


CAP_R = f"{GROUP_RESEARCH}最高{CAP_RESEARCH}分"
CAP_Q = f"{GROUP_QUALITY}最高{CAP_QUALITY}分"

RESEARCH_COND = (
    "文章内容必须与本专业相关；只认可独立作者或第一作者；须提交期刊原件及复印件，"
    "用稿通知不予认可；期刊等级按《西南财经大学教师教学科研社会服务成果认定办法"
    "（2025年修订）》认定；未列示期刊由学院工作小组认定；与直系亲属或学历、职称、"
    "职务明显高于本人者合作的科研成果仅作参考，不加分。"
)
RESEARCH_COUNT = (
    "科研成果类加分申请者只能申请一项加分；学院组织答辩，答辩未通过不予加分。"
)
COMPETITION_NOTE = (
    "学科竞赛类若设置特等奖，则特等奖认定为一等奖，一等奖认定为二等奖，"
    "二等奖认定为三等奖；团体获奖所有成员加分一致。"
)

# ---------------------------------------------------------------- 科研成果类
for name, journal, score in [
    ("第一档", "C级期刊", 4),
    ("第二档", "B级期刊", 8),
    ("第三档", "A级期刊", 12),
    ("第四档", "A+级期刊", 20),
]:
    add(
        group=GROUP_RESEARCH,
        category="科研成果类",
        project=f"{name}：在{journal}上公开发表专业学术论文一篇",
        score=score,
        competition_level="—",
        award_level="—",
        conditions=RESEARCH_COND,
        count_limit=RESEARCH_COUNT,
        category_cap=CAP_R,
        source_page="4-5,10",
        source_text=f"{name} 在{journal}上公开发表专业学术论文一篇。— — {score}分",
    )

# ---------------------------------------------------------- 学科竞赛类（表 10—11 页）
ACCOUNTING_C1_6 = [
    "1.德勤税务精英挑战赛",
    "2.德勤数字化创新精英挑战赛",
    "3.ERP沙盘模拟经营比赛（包括“用友新道杯”全国大学生沙盘模拟经营大赛、“学创杯”全国大学生创业综合模拟大赛等）",
    "4.海峡两岸大学生会计辩论赛",
    "5.CIMA商业精英挑战赛",
    "6.IMA校园管理会计案例大赛",
]
for comp in ACCOUNTING_C1_6:
    for level, award, score in [
        ("全国赛", "特/一等奖", 8),
        ("全国赛", "一/二等奖", 5),
        ("全国赛", "二/三等奖", 3),
        ("省赛", "最高奖项（特/一等奖）", 2),
    ]:
        add(
            group=GROUP_RESEARCH,
            category="学科竞赛类／会计专业类",
            project="会计专业类竞赛（第1—6项共用分值行）",
            competition_name=comp,
            competition_level=level,
            award_level=award,
            score=score,
            conditions=COMPETITION_NOTE,
            count_limit="会计专业类竞赛每类只能申请一项加分。",
            category_cap=CAP_R,
            source_page="10",
            source_text=(
                f"会计专业类：{comp}；全国赛 特/一等奖8分、一/二等奖5分、二/三等奖3分；"
                "省赛 最高奖项（特/一等奖）2分"
            ),
        )

for level, award, score in [
    ("省赛", "一等奖", 4),
    ("校赛", "一等奖", 3),
    ("校赛", "二等奖", 1),
]:
    add(
        group=GROUP_RESEARCH,
        category="学科竞赛类／会计专业类",
        project="7.四川省大学生智慧财经云管理创新大赛",
        competition_name="四川省大学生智慧财经云管理创新大赛",
        competition_level=level,
        award_level=award,
        score=score,
        conditions=COMPETITION_NOTE,
        count_limit="会计专业类竞赛每类只能申请一项加分。",
        category_cap=CAP_R,
        source_page="10",
        source_text=f"7.四川省大学生智慧财经云管理创新大赛；{level} {award} {score}分",
    )

add(
    group=GROUP_RESEARCH,
    category="学科竞赛类／会计专业类",
    project="8.“天健杯”西南财经大学会计知识地图大赛",
    competition_name="“天健杯”西南财经大学会计知识地图大赛",
    competition_level="院赛",
    award_level="一等奖",
    score=1,
    conditions=COMPETITION_NOTE,
    count_limit="会计专业类竞赛每类只能申请一项加分。",
    category_cap=CAP_R,
    source_page="10",
    source_text="8.“天健杯”西南财经大学会计知识地图大赛；院赛 一等奖 1分",
)

FOREIGN_LANG = [
    "1.“外研社杯”全国大学生英语辩论赛",
    "2.“CCTV杯”全国英语演讲大赛",
    "3.“CCTV”国际大专辩论赛",
]
for comp in FOREIGN_LANG:
    for level, award, score in [
        ("国家级", "特/一等奖", 15),
        ("国家级", "一/二等奖", 12),
        ("国家级", "二/三等奖", 8),
        ("省（部）级", "最高奖项（特/一等奖）", 6),
    ]:
        add(
            group=GROUP_RESEARCH,
            category="学科竞赛类／外语类",
            project="外语类竞赛（第1—3项共用分值行）",
            competition_name=comp,
            competition_level=level,
            award_level=award,
            score=score,
            conditions=COMPETITION_NOTE,
            count_limit="外语类竞赛每类只能申请一项加分。",
            category_cap=CAP_R,
            source_page="10",
            source_text=f"外语类：{comp}；{level} {award} {score}分",
        )

MATH = ["1.全国大学生数学建模竞赛", "2.全国大学生数学竞赛"]
for comp in MATH:
    for level, award, score in [
        ("国家级", "特/一等奖", 15),
        ("国家级", "一/二等奖", 12),
        ("国家级", "二/三等奖", 8),
        ("省（部）级", "最高奖项（特/一等奖）", 6),
    ]:
        add(
            group=GROUP_RESEARCH,
            category="学科竞赛类／数学类",
            project="数学类竞赛（第1—2项共用分值行）",
            competition_name=comp,
            competition_level=level,
            award_level=award,
            score=score,
            conditions=COMPETITION_NOTE,
            count_limit="数学类竞赛每类只能申请一项加分。",
            category_cap=CAP_R,
            source_page="10",
            source_text=f"数学类：{comp}；{level} {award} {score}分",
        )

add(
    group=GROUP_RESEARCH,
    category="学科竞赛类／数学类",
    project="3.西南财经大学数学荣誉证书（II类课程）",
    competition_name="西南财经大学数学荣誉证书（II类课程）",
    competition_level="校级",
    award_level="—",
    score=2,
    conditions=COMPETITION_NOTE,
    count_limit="数学类竞赛每类只能申请一项加分。",
    category_cap=CAP_R,
    source_page="10",
    source_text="3.西南财经大学数学荣誉证书（II类课程）；校级 — 2分",
)

INNOVATION = [
    "1.“挑战杯”全国大学生课外学术科技作品竞赛（不含专项赛）",
    "2.“挑战杯”中国大学生创业计划竞赛（不含专项赛）",
    "3.“创青春”全国大学生创业大赛",
    "4.中国国际大学生创新大赛",
]
for comp in INNOVATION:
    rows = [
        ("国家级", "特/一等奖", 15),
        ("国家级", "一/二等奖", 12),
        ("国家级", "二/三等奖", 8),
        ("省（部）级", "特/一等奖", 6),
        ("省（部）级", "一/二等奖", 5),
        ("省（部）级", "二/三等奖", 4),
    ]
    for level, award, score in rows:
        cross_page = comp.startswith("4.")
        add(
            group=GROUP_RESEARCH,
            category="学科竞赛类／创新创业类",
            project="创新创业类竞赛（第1—4项共用分值行）",
            competition_name=comp,
            competition_level=level,
            award_level=award,
            score=score,
            conditions=COMPETITION_NOTE,
            count_limit="创新创业类竞赛每类只能申请一项加分。",
            category_cap=CAP_R,
            source_page="10-11" if cross_page else "10",
            source_text=f"创新创业类：{comp}；{level} {award} {score}分",
            needs_review=cross_page,
            review_reason=(
                "跨页合并单元格：第4项竞赛名称出现在第11页“二/三等奖4分”行，"
                "其与国家级、省（部）级各档分值的共用关系需人工核对原表格。"
                if cross_page
                else ""
            ),
        )

for award, score in [("一等奖", 3), ("二等奖", 2)]:
    add(
        group=GROUP_RESEARCH,
        category="学科竞赛类／创新创业类",
        project="5.西南财经大学“光华创业大赛”",
        competition_name="西南财经大学“光华创业大赛”",
        competition_level="校级",
        award_level=award,
        score=score,
        conditions=COMPETITION_NOTE,
        count_limit="创新创业类竞赛每类只能申请一项加分。",
        category_cap=CAP_R,
        source_page="11",
        source_text=f"5.西南财经大学“光华创业大赛”；校级 {award} {score}分",
    )

OTHER_COMP = "1.全国大学生职业规划大赛"
for level, award, score in [
    ("国家级", "特/一等奖", 15),
    ("国家级", "一/二等奖", 12),
    ("国家级", "二/三等奖", 8),
    ("省部级", "特/一等奖", 6),
    ("省部级", "一/二等奖", 5),
    ("省部级", "二/三等奖", 4),
    ("校级", "一等奖", 3),
    ("校级", "二等奖", 2),
]:
    add(
        group=GROUP_RESEARCH,
        category="学科竞赛类／其他类",
        project=OTHER_COMP,
        competition_name="全国大学生职业规划大赛",
        competition_level=level,
        award_level=award,
        score=score,
        conditions=COMPETITION_NOTE,
        count_limit="其他类竞赛每类只能申请一项加分。",
        category_cap=CAP_R,
        source_page="11",
        source_text=f"其他类：{OTHER_COMP}；{level} {award} {score}分",
    )

# ---------------------------------------------------------------- 素质能力加分
HONORS = (
    "1.三好学生；2.优秀学生干部；3.优秀共产党员；4.优秀共青团员；"
    "5.优秀共青团干部；6.志愿服务类荣誉称号；7.社会实践类荣誉称号；8.见义勇为先进个人"
)
for level, score in [("省（部）级", 15), ("市级", 5), ("校级", 3)]:
    add(
        group=GROUP_QUALITY,
        category="个人荣誉称号",
        project=HONORS,
        competition_level=level,
        award_level="—",
        score=score,
        conditions="荣誉称号须经学院专家审核小组审核鉴定；",
        count_limit="此项目只能申请一项加分。",
        category_cap=CAP_Q,
        source_page="6,11",
        source_text=f"个人荣誉称号：{HONORS}；{level} — {score}分",
    )

add(
    group=GROUP_QUALITY,
    category="大学生服兵役",
    project="在校期间完成服兵役",
    score=None,
    competition_level="—",
    award_level="—",
    conditions="分值不在本细则中，按《西南财经大学推免生综合测评成绩评定暂行办法》规定执行。",
    count_limit="此项目只能申请一项加分。",
    category_cap=CAP_Q,
    source_page="6,11",
    source_text="大学生服兵役：按照《西南财经大学推免生综合测评成绩评定暂行办法》规定执行；表内分值为“—”",
    needs_review=True,
    review_reason="原始 PDF 未给出具体分值，引用外部暂行办法，不能自行推断。",
)

INTL_COUNT = "本条所列国际组织实习和参会不重复加分，且只能申请1项加分，按最高级别计。"
add(
    group=GROUP_QUALITY,
    category="国际组织相关活动",
    project="1.参加国际组织实习",
    score=15,
    competition_level="—",
    award_level="—",
    conditions=(
        "截止当年学校推免生工作通知确定的时间前，取得我国教育部所列国际组织的实习录用通知书"
        "或工作录用通知书，并实质性参加实习3个月及以上；原则上通过公开渠道招募，且应为实地实习。"
    ),
    count_limit=INTL_COUNT,
    category_cap=CAP_Q,
    source_page="6,11",
    source_text="1.参加国际组织实习……实质性参加实习3个月及以上……加15分",
)
add(
    group=GROUP_QUALITY,
    category="国际组织相关活动",
    project="2.参加国际组织会议",
    score=15,
    competition_level="—",
    award_level="—",
    conditions=(
        "受邀实地参加我国教育部所列国际组织主办或承办的国际性主会议或分会议，"
        "并在会议中进行主题发言或做报告1次及以上；教育部国际组织清单网址：https://gj.ncss.cn/gjzzjs.html"
    ),
    count_limit=INTL_COUNT,
    category_cap=CAP_Q,
    source_page="6,11",
    source_text="2.参加国际组织会议……主题发言或做报告1次及以上，加15分",
)

SPORTS_COUNT = "此项目只能申请一项加分。"
SPORTS_NOTE = "团体获奖所有成员加分一致。"
for project, comp_name in [
    (
        "1.西南财经大学“光华杯”系列比赛（足球、篮球、排球、网球、羽毛球、乒乓球、台球、游泳、健康活力大赛）",
        "西南财经大学“光华杯”系列比赛",
    ),
    ("2.西南财经大学秋季运动会田径赛", "西南财经大学秋季运动会田径赛"),
]:
    for award, score, detail in [
        ("冠军/一等奖", 3, "单项3分，团体3分"),
        ("亚军/二等奖", 1, "单项1分，团体1分"),
    ]:
        add(
            group=GROUP_QUALITY,
            category="体育类",
            project=project,
            competition_name=comp_name,
            competition_level="校级",
            award_level=award,
            score=score,
            score_detail=detail,
            conditions=SPORTS_NOTE,
            count_limit=SPORTS_COUNT,
            category_cap=CAP_Q,
            source_page="11-12",
            source_text=f"{project}；校级 {award} {detail}",
        )
add(
    group=GROUP_QUALITY,
    category="体育类",
    project="3.西南财经大学秋季运动会开幕式方阵、团体操等，以及其他趣味运动项目",
    competition_name="西南财经大学秋季运动会开幕式方阵、团体操等及其他趣味运动项目",
    competition_level="校级",
    award_level="冠军/一等奖",
    score=1,
    score_detail="团体1分",
    conditions=SPORTS_NOTE,
    count_limit=SPORTS_COUNT,
    category_cap=CAP_Q,
    source_page="12",
    source_text="3.西南财经大学秋季运动会开幕式方阵、团体操等，以及其他趣味运动项目；校级 冠军/一等奖 团体1分",
)

ARTS_COUNT = "此项目只能申请一项加分。"
for level, entries in [
    ("国家级", [("一等奖", 8), ("二等奖", 6), ("三等奖", 5)]),
    ("省（部）级", [("一等奖", 4), ("二等奖", 3), ("三等奖", 2)]),
]:
    for award, score in entries:
        add(
            group=GROUP_QUALITY,
            category="美育类",
            project="全国（省）大学生艺术展演和教育部（厅）、文化和旅游部（厅）举办的全国性艺术比赛",
            competition_level=level,
            award_level=award,
            score=score,
            count_limit=ARTS_COUNT,
            category_cap=CAP_Q,
            source_page="12",
            source_text=(
                "全国（省）大学生艺术展演和教育部（厅）、文化和旅游部（厅）举办的全国性艺术比赛；"
                f"{level} {award} {score}分"
            ),
        )
for project in ["西南财经大学大学生艺术节", "西南财经大学“舞动西财”大赛"]:
    add(
        group=GROUP_QUALITY,
        category="美育类",
        project=project,
        competition_level="校级",
        award_level="一等奖",
        score=2,
        count_limit=ARTS_COUNT,
        category_cap=CAP_Q,
        source_page="12",
        source_text=f"{project}；校级 一等奖 2分",
    )

LABOR_COUNT = "此项目只能申请一项加分。"
LABOR_COND = "奖励级别须经学校学生工作领导小组认定。"
for level, entries in [
    ("国家级", [("二等奖", 6), ("三等奖", 5)]),
    ("省（部）级", [("一等奖", 4), ("二等奖", 3), ("三等奖", 2)]),
]:
    for award, score in entries:
        add(
            group=GROUP_QUALITY,
            category="劳动教育类",
            project="劳动技能方面国家（省）级奖励及竞赛（奖励级别须经学校学生工作领导小组认定）",
            competition_level=level,
            award_level=award,
            score=score,
            conditions=LABOR_COND,
            count_limit=LABOR_COUNT,
            category_cap=CAP_Q,
            source_page="12",
            source_text=(
                "劳动技能方面国家（省）级奖励及竞赛（奖励级别须经学校学生工作领导小组认定）；"
                f"{level} {award} {score}分"
            ),
        )
add(
    group=GROUP_QUALITY,
    category="劳动教育类",
    project="西南财经大学“寝室之星”",
    competition_level="校级",
    award_level="一等奖",
    score=1,
    count_limit=LABOR_COUNT,
    category_cap=CAP_Q,
    source_page="12",
    source_text="西南财经大学“寝室之星”；校级 一等奖 1分",
)

CONSTRAINTS = [
    {
        "id": "C001",
        "text": "综合测评成绩包括学业成绩和综合能力加分；学业成绩满分100分，综合能力加分上限100分。",
        "source_page": "4",
        "source_text": "综合能力加分上限为100分",
    },
    {
        "id": "C002",
        "text": "综合能力加分包括科研创新能力加分和素质能力加分，最高加分分别为60分和40分，且必须在本科学习期间获得。",
        "source_page": "4",
        "source_text": "最高加分分别为60分和40分，且必须在本科学习期间获得",
    },
    {
        "id": "C003",
        "text": "综合测评成绩=学业成绩×70%+综合能力加分（含拔尖项目加分）×30%。",
        "source_page": "4",
        "source_text": "综合测评成绩=学业成绩×70%+综合能力加分（含拔尖项目加分）×30%",
    },
    {
        "id": "C004",
        "text": "科研成果类加分申请者只能申请一项加分；学院组织答辩，答辩未通过不予加分。",
        "source_page": "4",
        "source_text": "科研成果类加分申请者只能申请一项加分。学院将对科研成果类加分的同学进行答辩，答辩未通过不予加分。",
    },
    {
        "id": "C005",
        "text": "会计专业类、外语类、数学类、创新创业类、其他类竞赛每类只能申请一项加分。",
        "source_page": "6",
        "source_text": "会计专业类、外语类、数学类、创新创业类、其他类竞赛每类只能申请一项加分。",
    },
    {
        "id": "C006",
        "text": "个人荣誉称号、服兵役、体育类、美育类、劳动教育类项目各只能申请一项加分；国际组织实习和参会不重复加分且只能申请1项，按最高级别计。",
        "source_page": "6-7",
        "source_text": "此项目只能申请一项加分（第（四）节1、2、4、5、6项）；本条所列国际组织实习和参会不重复加分，且只能申请1项加分，按最高级别计。",
    },
    {
        "id": "C007",
        "text": "科研创新能力和素质能力两个部分中，校级和院级奖励加分总数均不超过满分的15%，即科研创新能力中校级和院级奖励加分不超过9分，素质能力中校级和院级奖励加分不超过6分。",
        "source_page": "7",
        "source_text": "校级和院级奖励加分总数均应不超过满分的15%，即科研创新能力加分中校级和院级奖励加分应不超过9分，素质能力加分中校级和院级奖励加分应不超过6分。",
    },
    {
        "id": "C008",
        "text": "专家审核小组对科研成果、论文、个人荣誉称号、竞赛获奖奖项及内容审核鉴定并组织公开答辩；未通过审核鉴定或答辩的，不纳入推免遴选综合评价成绩。",
        "source_page": "7",
        "source_text": "答辩结果应公开公示，未通过审核鉴定或答辩的，不纳入推免遴选综合评价成绩计算体系。",
    },
    {
        "id": "C009",
        "text": "拔尖项目加分按照《西南财经大学推免生综合测评成绩评定暂行办法》规定执行；本细则未列明具体分值。",
        "source_page": "7,12",
        "source_text": "第六条拔尖项目加分按照《西南财经大学推免生综合测评成绩评定暂行办法》规定执行。",
        "needs_review": True,
        "review_reason": "引用外部文件，原文未给出分值。",
    },
    {
        "id": "C010",
        "text": "本细则未列项目由学生提交申请，会计学院工作小组核定后予以级别认定并相应评分。",
        "source_page": "7",
        "source_text": "第七条其它 本细则未列项目由学生提交申请，会计学院工作小组核定后予以级别认定并相应评分。",
    },
    {
        "id": "C011",
        "text": "学科竞赛类若设置特等奖，则特等奖认定为一等奖，一等奖认定为二等奖，二等奖认定为三等奖。",
        "source_page": "12",
        "source_text": "注：1.学科竞赛类若设置特等奖，则特等奖认定为一等奖，一等奖认定为二等奖，二等奖认定为三等奖。",
    },
    {
        "id": "C012",
        "text": "学科竞赛团体获奖所有成员加分一致。",
        "source_page": "12",
        "source_text": "2.学科竞赛团体获奖所有成员加分一致。",
    },
]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    json_rules = []
    for r in RULES:
        item = dict(r)
        item["score"] = r["score"]
        json_rules.append(item)

    payload = {
        "document": "西南财经大学会计学院推荐免试研究生工作实施细则（2026年修订）",
        "applicable_to": "2025级学生",
        "source_pdf": "data/raw/推免细则.pdf",
        "source_text": "data/processed/extracted_text.txt",
        "verification": "第10—12页表格已用 PyMuPDF find_tables 逐格核对；未对原文分值作任何修改。",
        "groups": {
            GROUP_RESEARCH: {"max_score": CAP_RESEARCH, "school_college_max": CAP_SCHOOL_RESEARCH},
            GROUP_QUALITY: {"max_score": CAP_QUALITY, "school_college_max": CAP_SCHOOL_QUALITY},
        },
        "overall_max_score": CAP_TOTAL,
        "constraints": CONSTRAINTS,
        "rule_count": len(RULES),
        "rules": json_rules,
    }

    (OUT_DIR / "rules.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    with (OUT_DIR / "rules.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for r in RULES:
            row = dict(r)
            row["score"] = "" if r["score"] is None else r["score"]
            row["needs_review"] = "true" if r["needs_review"] else "false"
            writer.writerow(row)

    print(f"rules: {len(RULES)}")
    print(f"needs_review rules: {sum(1 for r in RULES if r['needs_review'])}")
    print("wrote data/processed/rules.csv")
    print("wrote data/processed/rules.json")


if __name__ == "__main__":
    main()
