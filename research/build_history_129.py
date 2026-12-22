"""python research/build_history_129.py path/to/original.txt"""

from pathlib import Path
import csv, sys, json
from collections import Counter
from datetime import datetime

root = Path(__file__).parent
with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
    head, *rows = csv.reader(f, delimiter="\t")
assert len(rows) == 129 and len({r[0] for r in rows}) == 129
assert all(head[i + 5].startswith(str(i) + "、") for i in range(1, 36))
assert all(len(r) >= 41 and all(r[6:41]) for r in rows)
assert Counter(
    datetime.strptime(r[1], "%Y/%m/%d %H:%M:%S").date().isoformat() for r in rows
) == {"2026-11-26": 25, "2026-12-22": 104}
D = [[""] + r[6:41] for r in rows]
flags = {
    3: "没有了解过任何渠道",
    5: "过去一年没有参加上述项目",
    9: "基本没有额外支出",
    32: "暂未发现明显问题",
}


def bad(q, r):
    return q in flags and flags[q] in r[q] and "┋" in r[q]




def table(q):
    x = [r[q] for r in D if not bad(q, r) and (q != 15 or r[14] != "从未")]
    c = Counter(v for s in x for v in set(s.split("┋")))
    return [
        head[q + 5].replace("（）", ""),
        len(x),
        sorted(c.items(), key=lambda a: (-a[1], a[0])),
        any("┋" in s for s in x),
    ]


T = [table(i) for i in range(1, 36)]
agree = lambda x: x in ["同意", "非常同意"]
worth = lambda r: r[10] in ["非常划算", "比较划算"]
grow = lambda r: agree(r[23])
known = lambda r: r[10] != "不清楚具体加分情况"
yes = lambda x: x in ["比较愿意", "非常愿意"]


def grid(x, a, b):
    return [
        sum(a(r) == i and b(r) == j for r in x)
        for i, j in [(True, True), (True, False), (False, True), (False, False)]
    ]


def pct(x, f):
    return [sum(map(f, x)), len(x)]


def groups(q, keys, f, keep=lambda r: True):
    return [[k, *pct([r for r in D if r[q] == k and keep(r)], f)] for k in keys]


G = grid(list(filter(known, D)), worth, grow)
W = grid(D, lambda r: yes(r[26]), lambda r: yes(r[29]))
hours = groups(
    7,
    [
        "少于2小时",
        "2小时至不足5小时",
        "5小时至不足10小时",
        "10小时至不足15小时",
        "15小时及以上",
    ],
    worth,
    known,
)
mot = [
    [
        k,
        *pct(
            [r for r in D if ("增加保研或升学竞争力" in r[27]) == v],
            lambda r: yes(r[26]),
        ),
    ]
    for k, v in [("勾选升学动机", True), ("未勾选", False)]
]
grade = groups(
    1,
    ["大一", "大二", "大三", "大四", "其他"],
    lambda r: r[30] in ["非常明显", "比较明显"],
)
res = []
for k in ["非常容易", "比较容易", "一般", "比较困难", "非常困难"]:
    x = [r for r in D if r[12] == k and r[14] != "从未"]
    res.append(
        [
            k,
            len(x),
            *[
                sum(v in r[15] for r in x)
                for v in [
                    "教师指导",
                    "团队成员",
                    "经费",
                    "时间",
                    "专业技能",
                    "信息获取",
                ]
            ],
        ]
    )
assert G == [58, 23, 28, 15] and W == [74, 21, 12, 22]
assert (
    sum(G) == sum(z[2] for z in hours) == 124
    and sum(W) == sum(z[1] for z in res) + 14 == 129
)
assert [T[i - 1][1] for i in (3, 5, 9, 15, 32)] == [121, 122, 52, 115, 122]
seen = set()
U = []
for r in D:
    if tuple(r) not in seen:
        U.append(r)
    seen.add(tuple(r))
assert len(U) == 127
data = dict(
    T=T,
    G=G,
    W=W,
    hours=hours,
    mot=mot,
    grade=grade,
    res=res,
    sens=pct(U, lambda r: yes(r[26]) and yes(r[29])),
    growth=[
        [k, *pct(D, lambda r: agree(r[i]))]
        for i, k in enumerate(
            [
                "专业知识（待核）",
                "实践解题",
                "沟通协作",
                "自主学习与管理",
                "就业或升学成果",
                "长期成长价值",
            ],
            18,
        )
    ],
)
(root.parent / "src/history_129.json").write_text(
    json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
