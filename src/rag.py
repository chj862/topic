# -*- coding: utf-8 -*-
"""RAG 层：把 src/retrieval.py 的混合检索接到大模型。

数据流
------
问题 ──► hybrid_search(top_k=5)
          ├─ BM25（专名精确匹配）
          ├─ BGE 中文向量（语义匹配）
          └─ RRF 融合
       ──► 证据块（rule_id + 原文 + 来源页码）
       ──► 严格系统提示词 ──► 大模型（JSON）
       ──► 程序校验：引用真实、分值不编造、资格问题拆分
       ──► 固定五段式答案（结论/分值/适用条件/限制条件/来源页码）

三条安全底线
------------
1. 检索不到依据：直接回答“当前细则中没有找到足够依据，建议咨询学院。”，不调用模型。
2. 模型编造分值或引用不存在的条目：整段回退到“按检索条目拼装”的确定性答案。
3. 没有 API Key：同样走确定性答案，功能不中断，也不产生编造内容。

API Key 只从环境变量读取（DEEPSEEK_API_KEY），不写进代码、不落盘、不打印。
部署时在 Streamlit Cloud 的 Secrets 或本地 .env 中配置；.env 已在 .gitignore。

命令行：
    python -m src.rag "德勤税务精英挑战赛全国赛特等奖加几分？"
    python -m src.rag "非涉外专业四级要多少分才能推免？" --json
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

try:  # 作为包导入（pytest / app）
    from .calculator import CURRENT_QUALIFICATION_POLICY
    from .policy_center import policy_source_label
    from .retrieval import (RetrievalResult, get_index, hybrid_search as _default_hybrid,
                            load_policy_pages, tokenize)
except ImportError:  # python src/rag.py
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from calculator import CURRENT_QUALIFICATION_POLICY
    from policy_center import policy_source_label
    from retrieval import (RetrievalResult, get_index, hybrid_search as _default_hybrid,
                           load_policy_pages, tokenize)

ROOT = Path(__file__).resolve().parents[1]
RULES_JSON = ROOT / "data" / "processed" / "rules.json"

TOP_K = 5
MIN_SEMANTIC_SCORE = 0.45        # 词法零命中时的语义兜底门槛（BGE 余弦）
REFUSAL_ANSWER = "当前细则中没有找到足够依据，建议咨询学院。"

ELIGIBILITY_HINTS = (
    "推免资格", "能不能推免", "够不够资格", "有没有资格", "基本条件", "资格条件",
    "四级", "六级", "雅思", "托福", "gre", "学分", "加权平均", "成绩条件",
    "挂科", "处分", "排名", "名额", "递补",
)

# 语料里几乎处处都有的通用词：判断"问的是不是细则里存在的项目"时不看它们
GENERIC_TERMS = frozenset(
    "加分 加几分 多少 多少分 几分 分值 分数 推免 细则 规定 办法 学院 会计学院 "
    "可以 能否 能不能 怎么 如何 什么 哪些 申请 报名 获得 参加 拿到 项目 奖项 奖励 "
    "活动 条件 要求 标准 政策 国家 全国 全省 省级 省部级 校级 院级 市级 国家级 "
    "一等奖 二等奖 三等奖 特等奖 冠军 亚军 季军 单项 团体 学生 同学 请问 一下".split()
)

# 同学常用说法 → 语料里的写法（只用于判断"有没有必要拒答"，不改检索结果）
COVERAGE_ALIASES = {
    "保研": ("推免",),
    "文章": ("论文",),
    "发文章": ("论文",),
    "核心期刊": ("期刊",),
    "互联网": ("创新",),
    "互联网+": ("创新",),
    "六级": ("六级", "大学英语六级"),
    "四级": ("四级", "大学英语四级"),
    "gpa": ("加权平均",),
    "绩点": ("加权平均",),
}

_COVERAGE_TERMS: set[str] | None = None

SYSTEM_PROMPT = """你是西南财经大学会计学院推免细则问答助手。你的唯一知识来源是用户提供的【检索到的细则条目】。

必须遵守以下规则：
1. 只能使用【检索到的细则条目】中的事实作答。条目里没有写的内容，一律写“细则未写明”，
   不得使用常识、其他学校的规定、往年经验或自己的推测补充。
2. 不得创造、改写或推测加分项目名称、获奖等级、分值。分值必须与条目中的数字完全一致；
   没有把握就少写，不要凑数。
3. 每个结论都要引用来源条目编号（R001–R112、C001–C012、E01–E03），
   最终答案会由程序附上条目对应的细则页码。
4. 如果条目不足以回答问题（例如问的是其他学院、其他年份，或与推免加分无关），
   必须只回答：“%s”，并把 refused 置为 true。
5. 涉及“能不能推免 / 够不够资格”的问题，必须拆成两部分：
   · basic_qualification：基本资格条件（学分、成绩、外语、纪律等，来自细则第三条）；
   · bonus_calculation：综合能力加分（科研创新 / 素质能力的规则与上限）。
   不得把加分规则当成推荐资格的全部条件，也不得把基本资格条件说成加分项。
6. 只输出 JSON，不要输出 JSON 以外的任何文字。JSON 结构：
{
  "refused": false,
  "used_doc_ids": ["R005"],
  "conclusion": "一句话结论",
  "points": "8 分（全国赛·特等奖/一等奖）" 或 "不适用",
  "conditions": ["适用条件1", "适用条件2"],
  "limits": ["限制条件1"],
  "basic_qualification": "资格类问题填写，否则为空字符串",
  "bonus_calculation": "资格类问题填写，否则为空字符串"
}
""" % REFUSAL_ANSWER

USER_TEMPLATE = """【检索到的细则条目】
{context}

【问题】
{question}

请严格依据以上条目作答，只输出 JSON。"""


# ══════════════════════════════════════════════════════════════
# 证据
# ══════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Evidence:
    """一条证据：可能是加分规则（R）、约束条款（C）或基本资格条款（E）。"""

    doc_id: str
    kind: str                    # 规则 / 约束 / 基本条件
    title: str
    content: str                 # 原文（rules.json 的 source_text）
    score: float | None          # 加分分值；None = 不适用或待认定
    score_detail: str
    conditions: str
    limits: str
    source_page: str
    retrieval_score: float = 0.0
    rank: int = 0
    method: str = ""

    @property
    def page_label(self) -> str:
        return format_pages(self.source_page)

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id, "kind": self.kind, "title": self.title,
            "content": self.content, "score": self.score,
            "source_page": self.source_page, "page_label": self.page_label,
            "retrieval_score": round(float(self.retrieval_score), 6),
            "rank": self.rank, "method": self.method,
        }


def format_pages(source_page: str) -> str:
    """'4-5,10' → '第4-5、10页'；空值 → '页码未标注'。"""
    raw = str(source_page or "").strip()
    if not raw:
        return "页码未标注"
    parts = [p.strip() for p in re.split(r"[,，;；]", raw) if p.strip()]
    return f"第{'、'.join(parts)}页"


_RULE_META: dict[str, dict] | None = None
_CONSTRAINT_META: dict[str, dict] | None = None


def _load_rules_json() -> dict:
    return json.loads(RULES_JSON.read_text(encoding="utf-8"))


def rule_meta() -> dict[str, dict]:
    """规则 id → 完整字段（分值、适用条件、限制条件、页码）。"""
    global _RULE_META, _CONSTRAINT_META
    if _RULE_META is None:
        payload = _load_rules_json()
        _RULE_META = {str(r["rule_id"]): r for r in payload.get("rules", [])}
        _CONSTRAINT_META = {str(c["id"]): c for c in payload.get("constraints", [])}
    return _RULE_META


def constraint_meta() -> dict[str, dict]:
    rule_meta()
    return _CONSTRAINT_META or {}


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean_title(text: str) -> str:
    """去掉规则库里的排版说明与序号前缀，便于模型和用户阅读。"""
    text = re.sub(r"（第[^）]*共用分值行）", "", str(text or ""))
    text = re.sub(r"^\d+[.、]\s*", "", text.strip())
    return text.strip()


def _join_sentences(*parts: str) -> str:
    cleaned = [str(p).strip().rstrip("。；;") for p in parts if p]
    return "；".join(x for x in cleaned if x)


def _to_evidence(result: RetrievalResult) -> Evidence:
    """把检索结果补全成带分值/条件/页码的证据。"""
    rid = result.rule_id
    if result.doc_type == "constraint":
        meta = constraint_meta().get(rid, {})
        return Evidence(
            doc_id=rid, kind="约束", title=result.title or str(meta.get("text", "")),
            content=result.content or str(meta.get("source_text", "")),
            score=None, score_detail="",
            conditions="", limits=result.content or str(meta.get("text", "")),
            source_page=result.source_page, retrieval_score=result.score,
            rank=result.rank, method=result.method,
        )

    meta = rule_meta().get(rid, {})
    score = _as_float(meta.get("score"))
    level = str(meta.get("competition_level", "") or "")
    award = str(meta.get("award_level", "") or "")
    title_bits = [b for b in (level, award) if b and b not in {"—", "-"}]
    title = _clean_title(result.title or str(meta.get("project", "")
                                            or meta.get("competition_name", "")))
    if title_bits:
        title = f"{title}（{'·'.join(title_bits)}）"
    return Evidence(
        doc_id=rid, kind="规则", title=title,
        content=result.content or str(meta.get("source_text", "")),
        score=score, score_detail=str(meta.get("score_detail", "") or ""),
        conditions=str(meta.get("applicable_conditions", "") or ""),
        limits=_join_sentences(str(meta.get("count_limit", "") or ""),
                               str(meta.get("category_cap", "") or "")),
        source_page=result.source_page, retrieval_score=result.score,
        rank=result.rank, method=result.method,
    )


SearchFn = Callable[..., list[RetrievalResult]]


def _coverage_terms() -> set[str]:
    """语料（规则 + 约束 + 基本资格条款）里出现过的词，用于判断问题是否跑题。"""
    global _COVERAGE_TERMS
    if _COVERAGE_TERMS is None:
        terms: set[str] = set()
        for doc in get_index().documents:
            terms.update(tokenize(doc.search_text))
        for item in load_basic_qualification():
            terms.update(tokenize(item.content))
        _COVERAGE_TERMS = terms
    return _COVERAGE_TERMS


def _term_covered(term: str) -> bool:
    terms = _coverage_terms()
    if term in terms:
        return True
    for alias in COVERAGE_ALIASES.get(term, ()):
        if alias in terms or any(t.startswith(alias[:2]) for t in terms):
            return True
    # "志愿者" vs "志愿"：允许两字前缀命中，避免把口语化问法误判为跑题
    return len(term) >= 3 and any(t.startswith(term[:2]) for t in terms)


def mentions_unknown_item(question: str) -> bool:
    """问题里是否只在问语料中不存在的项目（如"国家奖学金""大创"）。

    注意：它只用于"该不该拒答"，不改变检索排序；只要有一个实词在语料中出现过，
    就交给后续证据判断，避免误伤"发文章能加分吗"这类口语问法。
    """
    keys = [t for t in tokenize(question)
            if len(t) >= 2 and t not in GENERIC_TERMS and not t.isdigit()]
    return bool(keys) and not any(_term_covered(t) for t in keys)


def _has_evidence(question: str, results: list[RetrievalResult]) -> bool:
    """两层门槛：① 问的项目压根不在细则里 → 拒答；② 词法/语义都无依据 → 拒答。"""
    if not results:
        return False
    if mentions_unknown_item(question):
        return False
    try:
        idx = get_index()
        top_bm25 = float(max(idx.bm25.scores(tokenize(question))))
    except Exception:
        return True
    if top_bm25 > 0:
        return True
    try:
        top_vec = float(max(idx.bge.scores(question)))
    except Exception:
        return True          # 模型不可用时不阻断，交给模型自己判断
    return top_vec >= MIN_SEMANTIC_SCORE


def hybrid_search(question: str, top_k: int = TOP_K,
                  search_fn: SearchFn | None = None) -> list[Evidence]:
    """调用 src/retrieval.hybrid_search 取 Top-k，并补全分值/条件/页码。

    返回空列表 = 没有依据，调用方必须直接拒答。
    """
    question = (question or "").strip()
    if not question:
        return []
    fn = search_fn or _default_hybrid
    results = fn(question, top_k=top_k)
    # 只在真实检索时做“有没有依据”的门槛判断；注入的 search_fn 由调用方负责
    if search_fn is None and not _has_evidence(question, results):
        return []
    return [_to_evidence(r) for r in results[:top_k]]


# ── 基本资格条款（第三条），资格类问题专用 ──────────────────────
_BASIC: list[Evidence] | None = None


def _clean(text: str) -> str:
    return re.sub(r"\s+", "", text or "").strip()


def _slice(text: str, start: str, end: str | None) -> str:
    """取 start 之后、end 之前的片段（start 本身是标题，不重复输出）。"""
    i = text.find(start) if start else 0
    if i < 0:
        return ""
    body_start = i + len(start)
    j = text.find(end, body_start) if end else -1
    return text[body_start:j if j > 0 else None]


def load_basic_qualification() -> list[Evidence]:
    """从 extracted_text.txt 第 2–3 页抽第三条的基本资格条款。"""
    global _BASIC
    if _BASIC is not None:
        return _BASIC

    try:
        pages = load_policy_pages()
    except Exception:
        _BASIC = []
        return _BASIC

    p2 = pages.get(2, "")
    p3 = pages.get(3, "")
    credit = _clean(_slice(p2, "1.学分条件", "2. 成绩条件"))
    policy = CURRENT_QUALIFICATION_POLICY
    grade = f"{policy.cohort}：{policy.grade_requirement}。来源：{policy.source}。"
    foreign = _clean(_slice(p2, "3. 外语条件", None) + _slice(p3, "", "大学英语等级考试成绩"))

    raw = [
        ("E01", "学分条件（基本资格）", "2", credit),
        ("E02", "成绩条件（基本资格）", "", grade),
        ("E03", "外语条件（基本资格）", "2-3", foreign),
    ]
    _BASIC = [
        Evidence(doc_id=doc_id, kind="基本条件", title=title, content=body,
                 score=None, score_detail="", conditions="", limits="",
                 source_page=page)
        for doc_id, title, page, body in raw if body
    ]
    return _BASIC


CORE_CONSTRAINT_IDS = ("C001", "C002", "C003")


def _with_core_constraints(docs: list[Evidence]) -> list[Evidence]:
    """资格类问题：补上“综合测评公式 + 两类加分上限”，否则无法区分资格与加分。"""
    have = {d.doc_id for d in docs}
    extra: list[Evidence] = []
    meta = constraint_meta()
    for cid in CORE_CONSTRAINT_IDS:
        if cid in have or cid not in meta:
            continue
        c = meta[cid]
        extra.append(Evidence(
            doc_id=cid, kind="约束", title=str(c.get("text", "")),
            content=str(c.get("source_text", "")), score=None, score_detail="",
            conditions="", limits=str(c.get("text", "")),
            source_page=str(c.get("source_page", "")),
        ))
    return docs + extra


# ══════════════════════════════════════════════════════════════
# 提示词上下文
# ══════════════════════════════════════════════════════════════

def build_context(docs: list[Evidence]) -> str:
    blocks: list[str] = []
    for i, d in enumerate(docs, start=1):
        if d.kind == "规则":
            pts = "待认定" if d.score is None else f"{d.score:g} 分"
            head = (f"[{i}] {d.doc_id}｜{d.title}\n"
                    f"加分：{pts}"
                    + (f"（{d.score_detail}）" if d.score_detail else ""))
        else:
            head = f"[{i}] {d.doc_id}｜{d.title}"
        block = f"{head}\n细则来源：{d.page_label}\n原文：{d.content}"
        if d.conditions:
            block += f"\n适用条件：{d.conditions}"
        if d.limits:
            block += f"\n限制条件：{d.limits}"
        blocks.append(block)
    return "\n\n".join(blocks)


def build_user_prompt(question: str, docs: list[Evidence]) -> str:
    return USER_TEMPLATE.format(context=build_context(docs), question=question.strip())


def is_eligibility_question(question: str) -> bool:
    q = (question or "").lower()
    return any(h in q for h in ELIGIBILITY_HINTS)


# ══════════════════════════════════════════════════════════════
# 大模型客户端（Key 只从环境变量读）
# ══════════════════════════════════════════════════════════════

class LLMClient(Protocol):
    model: str

    def complete(self, system: str, user: str) -> str: ...


class DeepSeekClient:
    """DeepSeek（OpenAI 兼容）。Key 只从参数或 DEEPSEEK_API_KEY 读取。"""

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, timeout: float = 60.0) -> None:
        key = api_key or os.getenv("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError(
                "未找到 DEEPSEEK_API_KEY。请在环境变量中配置；"
                "没有 Key 时 rag.ask() 会自动使用离线的“按条目拼装”模式。"
            )
        self._api_key = key
        self.base_url = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        self.model = model or os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
        self.timeout = timeout
        self._client = None

    def complete(self, system: str, user: str) -> str:
        from openai import OpenAI

        if self._client is None:
            self._client = OpenAI(api_key=self._api_key, base_url=self.base_url,
                                  timeout=self.timeout)
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            temperature=0.0,
            max_tokens=800,
            response_format={"type": "json_object"},
        )
        return (resp.choices[0].message.content or "").strip()

    def __repr__(self) -> str:  # 不把 Key 打进日志
        return f"DeepSeekClient(model={self.model!r}, base_url={self.base_url!r}, key=***)"


def default_client() -> LLMClient | None:
    if not os.getenv("DEEPSEEK_API_KEY"):
        return None
    return DeepSeekClient()


# ══════════════════════════════════════════════════════════════
# 校验
# ══════════════════════════════════════════════════════════════

CITATION_RE = re.compile(r"(?<![A-Za-z0-9])([RCE]\d{3})(?![0-9])")


def _parse_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("模型没有返回 JSON")
        data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型返回的不是 JSON 对象")
    return data


def _as_list(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value)]


def _num(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _allowed_scores(docs: list[Evidence]) -> set[str]:
    allowed: set[str] = set()
    for d in docs:
        if d.score is not None:
            allowed.add(_num(d.score))
        for text in (d.content, d.conditions, d.limits, d.score_detail):
            for m in re.findall(r"(\d+(?:\.\d+)?)\s*分", text or ""):
                allowed.add(_num(float(m)))
    return allowed


def _validate(payload: dict[str, Any], docs: list[Evidence], question: str) -> dict[str, Any]:
    if payload.get("refused"):
        return {"refused": True}

    valid_ids = {d.doc_id for d in docs}
    used = [str(x) for x in _as_list(payload.get("used_doc_ids")) if str(x) in valid_ids]
    if not used:
        raise ValueError("模型引用了不存在的条目")
    payload["used_doc_ids"] = used

    conclusion = str(payload.get("conclusion", "")).strip()
    if not conclusion:
        raise ValueError("缺少结论")

    text_fields = " ".join([
        conclusion, str(payload.get("points", "")),
        " ".join(_as_list(payload.get("conditions"))),
        " ".join(_as_list(payload.get("limits"))),
        str(payload.get("basic_qualification", "")),
        str(payload.get("bonus_calculation", "")),
    ])

    # 分值守卫：每个“N 分”都必须能在证据文本里找到出处
    allowed = _allowed_scores(docs)
    for num in re.findall(r"(\d+(?:\.\d+)?)\s*分", text_fields):
        if _num(float(num)) not in allowed:
            raise ValueError(f"模型编造了分值：{num} 分")

    # 引用守卫：正文里出现的条目编号必须真实存在于证据里
    for cited in CITATION_RE.findall(text_fields):
        if cited not in valid_ids:
            raise ValueError(f"模型引用了不存在的条目：{cited}")

    if is_eligibility_question(question):
        if not str(payload.get("basic_qualification", "")).strip() or \
                not str(payload.get("bonus_calculation", "")).strip():
            raise ValueError("资格类问题未区分基本资格与综合能力加分")

    return payload


# ══════════════════════════════════════════════════════════════
# 兜底答案（无 Key / 校验失败）
# ══════════════════════════════════════════════════════════════

def _short(text: str, limit: int = 48) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


def _fallback_payload(question: str, docs: list[Evidence]) -> dict[str, Any]:
    if is_eligibility_question(question):
        basic = [d for d in docs if d.kind == "基本条件"] or load_basic_qualification()
        bonus = [d for d in docs if d.doc_id in {"C001", "C002", "C003"}]
        used = [d.doc_id for d in basic + bonus]
        basic_text = "；".join(f"{d.doc_id}：{d.content}" for d in basic) \
            or "当前检索片段未包含细则第三条的基本资格条件，建议咨询学院。"
        bonus_text = "；".join(f"{d.doc_id}：{d.content}" for d in bonus) \
            or "综合能力加分单独计算：科研创新 ≤60 分、素质能力 ≤40 分（见细则第五条）。"
        return {
            "refused": False,
            "used_doc_ids": used,
            "conclusion": "推免需同时满足基本资格条件与综合能力加分要求，二者不能互相替代。",
            "points": "不适用（资格类问题，加分另计）",
            "conditions": [f"{d.doc_id}：{_short(d.title)}" for d in basic] or ["见细则第三条"],
            "limits": ["基本资格条件与综合能力加分同时满足才具备推免资格。"],
            "basic_qualification": basic_text,
            "bonus_calculation": bonus_text,
        }

    primary = docs[0]
    if primary.kind == "规则":
        pts = "待认定（按《暂行办法》执行）" if primary.score is None \
            else f"{_num(primary.score)} 分"
        conclusion = f"{_short(primary.title, 60)} 可加 {pts}。"
        points = pts + (f"（{primary.score_detail}）" if primary.score_detail else "")
        conditions = [primary.conditions] if primary.conditions else \
            [f"项目：{primary.title}"]
        limits = [x for x in (primary.limits, primary.conditions) if x][:1]
        used_ids = [primary.doc_id]
    else:
        conclusion = _short(primary.content or primary.title, 140)
        points = "不适用"
        conditions = []
        limits = [primary.limits or primary.content]
        used_ids = [primary.doc_id]

    # 同时检索到的约束条款补进限制条件
    for d in docs:
        if d.kind == "约束":
            limits.append(f"{d.doc_id} {d.title}：{_short(d.content, 100)}")
            used_ids.append(d.doc_id)

    return {
        "refused": False,
        "used_doc_ids": list(dict.fromkeys(used_ids)),
        "conclusion": conclusion,
        "points": points,
        "conditions": conditions,
        "limits": limits or ["细则未写明额外限制。"],
        "basic_qualification": "",
        "bonus_calculation": "",
    }


# ══════════════════════════════════════════════════════════════
# 渲染
# ══════════════════════════════════════════════════════════════

def render_answer(payload: dict[str, Any], docs: list[Evidence]) -> str:
    if payload.get("refused"):
        return REFUSAL_ANSWER

    used_ids = set(payload.get("used_doc_ids", []))
    used = [d for d in docs if d.doc_id in used_ids]
    sources = "；".join(dict.fromkeys(
        f"{d.doc_id}（{policy_source_label(d.doc_id)}，{d.page_label}）" for d in used)) or "细则未写明"

    lines = [f"**结论**：{str(payload.get('conclusion', '')).strip()}"]
    if payload.get("basic_qualification") or payload.get("bonus_calculation"):
        lines += [
            "",
            f"**基本资格条件**：{payload.get('basic_qualification') or '细则未写明'}",
            "",
            f"**综合能力加分**：{payload.get('bonus_calculation') or '细则未写明'}",
        ]
    lines += [
        "",
        f"**加分分值**：{payload.get('points') or '不适用'}",
        "",
        "**适用条件**：",
    ]
    conditions = _as_list(payload.get("conditions"))
    lines += [f"- {c}" for c in conditions] if conditions else ["- 细则未写明"]
    lines += ["", "**限制条件**："]
    limits = _as_list(payload.get("limits"))
    lines += [f"- {x}" for x in limits] if limits else ["- 细则未写明"]
    lines += ["", f"**细则来源**：{sources}"]
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════
# 对外入口
# ══════════════════════════════════════════════════════════════

@dataclass
class RagAnswer:
    question: str
    markdown: str
    refused: bool
    mode: str                      # llm / fallback / no_evidence
    docs: list[Evidence] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def used_docs(self) -> list[Evidence]:
        used = set(self.payload.get("used_doc_ids", []))
        return [d for d in self.docs if d.doc_id in used]

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question, "answer": self.markdown,
            "refused": self.refused, "mode": self.mode,
            "used_doc_ids": self.payload.get("used_doc_ids", []),
            "evidence": [d.to_dict() for d in self.docs],
        }


def ask(question: str, top_k: int = TOP_K, client: LLMClient | None = None,
        search_fn: SearchFn | None = None) -> RagAnswer:
    """检索 Top-k → 严格提示词作答；任何异常都回退到确定性答案。"""
    question = (question or "").strip()
    if re.search(r"202[34]\s*级|202[34]\s*年.{0,8}修订|2026\s*年.{0,6}(?:正式|修订)|正式(?:修订|版本|版|政策)|西财大办.{0,10}49\s*号", question):
        return RagAnswer(
            question, "当前问答语料无法确认该政策版本。请在「政策与规则中心」核对发布文件及适用年级。",
            True, "version_out_of_scope",
        )
    metadata = rule_meta() if question else {}
    explicit_ids = re.findall(r"(?i)(?<![A-Z0-9])R\d{3}(?!\d)", question)
    explicit_pending = next((rid.upper() for rid in explicit_ids
                             if metadata.get(rid.upper(), {}).get("needs_review")), None)
    if explicit_pending:
        rule = metadata[explicit_pending]
        docs = [_to_evidence(RetrievalResult(
            explicit_pending, rule["source_text"], str(rule["source_page"]),
            0.0, 1, "rule_id", "rule",
        ))]
    else:
        docs = hybrid_search(question, top_k=top_k, search_fn=search_fn) if question else []
    pending = [doc for doc in docs if metadata.get(doc.doc_id, {}).get("needs_review")]
    claimed_pending = docs[0] if docs and docs[0] in pending else None
    if claimed_pending:
        return RagAnswer(
            question,
            f"**无法确认加分。** {claimed_pending.doc_id} 待复核，当前不计分。"
            f"来源为{policy_source_label(claimed_pending.doc_id)}（{claimed_pending.page_label}）。",
            True, "pending_review", [claimed_pending], {"used_doc_ids": [claimed_pending.doc_id]},
        )
    docs = [doc for doc in docs if doc not in pending]
    if docs and is_eligibility_question(question):
        docs = _with_core_constraints(docs)
        have = {d.doc_id for d in docs}
        docs += [d for d in load_basic_qualification() if d.doc_id not in have]

    if not docs:
        return RagAnswer(question, REFUSAL_ANSWER, True, "no_evidence", [],
                         {"refused": True, "used_doc_ids": []})

    if client is None:
        client = default_client()

    if client is None:
        payload = _fallback_payload(question, docs)
        mode = "fallback（未配置 DEEPSEEK_API_KEY，按检索条目拼装）"
    else:
        try:
            raw = client.complete(SYSTEM_PROMPT, build_user_prompt(question, docs))
            payload = _validate(_parse_json(raw), docs, question)
            mode = f"llm（{getattr(client, 'model', type(client).__name__)}）"
        except Exception as exc:
            payload = _fallback_payload(question, docs)
            mode = f"fallback（LLM 未通过校验：{type(exc).__name__}）"

    return RagAnswer(
        question=question,
        markdown=render_answer(payload, docs),
        refused=bool(payload.get("refused")),
        mode=mode,
        docs=docs,
        payload=payload,
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="问会计学院推免细则（RAG）")
    parser.add_argument("question", help="要问的问题")
    parser.add_argument("--top-k", type=int, default=TOP_K)
    parser.add_argument("--json", action="store_true", help="附带结构化输出")
    args = parser.parse_args(argv)

    ans = ask(args.question, top_k=args.top_k)
    print(ans.markdown)
    print(f"\n[模式] {ans.mode}")
    if ans.docs:
        print("[证据] " + " > ".join(f"{d.doc_id}({d.page_label})" for d in ans.docs))
    if args.json:
        print("\n[结构化输出]\n" + json.dumps(ans.to_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
