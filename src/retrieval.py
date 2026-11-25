# -*- coding: utf-8 -*-
"""推免细则混合检索系统：BM25 + BGE 中文语义向量 + RRF 融合。

数据源
------
- ``data/processed/rules.json``：112 条规则（R001–R112）+ 12 条约束（C001–C012）
- ``data/processed/extracted_text.txt``：按页保存的细则原文，用于补充每条规则的原文上下文

设计原则
--------
1. 只做检索，不生成答案。返回的每条结果都是规则库/原文中确实存在的条目。
2. BM25 负责专名精确匹配（如「德勤税务精英挑战赛」「寝室之星」）。
3. BGE 中文向量负责语义匹配（如「发表核心论文能加多少」命中期刊档次规则）。
4. RRF（Reciprocal Rank Fusion）只看名次、不看原始分数，无需跨通道调权。
5. 每个结果都保留 ``rule_id``、``content``（原文内容）、``source_page``（来源页码）。

常用 BGE 模型（国内建议设置镜像）：

    $env:HF_ENDPOINT = "https://hf-mirror.com"
    $env:BGE_MODEL_NAME = "BAAI/bge-small-zh-v1.5"   # 可换成 bge-base-zh-v1.5

运行示例见文件末尾 ``main()``，或：

    python src/retrieval.py
"""
from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import jieba
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RULES_JSON = ROOT / "data" / "processed" / "rules.json"
DEFAULT_POLICY_TXT = ROOT / "data" / "processed" / "extracted_text.txt"

DEFAULT_MODEL = os.getenv("BGE_MODEL_NAME", "BAAI/bge-small-zh-v1.5")
# BGE 官方推荐的检索式查询前缀（v1.5）
QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："

STOP_WORDS = frozenset(
    "的 了 和 与 及 是 在 有 我 你 他 吗 呢 啊 多少 几分 分 能 可以 怎么 如何 什么 "
    "请问 一下 这个 那个 哪些 需要 要求 规定 细则".split()
)
PUNCT = re.compile(r"[\s，。；：、（）()\[\]【】|/\\\-—_.,!?！？]")

# 受控同义扩展，依据细则原文的两条对应关系：
#   1) 学科竞赛「若设置特等奖，则特等奖认定为一等奖」→ 特/一等奖 与 特等奖 对齐
#   2) 表格级别两套写法并存 → 全国赛/国家级、省赛/省（部）级、校赛/校级、院赛/院级
# 只用于关键词检索的分词，不改规则原文和分值。
SYNONYMS = {
    "特等奖": ("特", "一等奖"),
    "国赛": ("全国赛", "国家级"),
    "全国赛": ("国家级",),
    "国家级": ("全国赛",),
    "省赛": ("省部级",),
    "省级": ("省部级", "省赛"),
    "省部级": ("省赛",),
    "校赛": ("校级",),
    "校级": ("校赛",),
    "院赛": ("院级",),
    "院级": ("院赛",),
    "市级": (),
}


# --------------------------------------------------------------------------- #
# 分词
# --------------------------------------------------------------------------- #
_DOMAIN_WORDS = (
    "德勤税务精英挑战赛", "德勤数字化创新精英挑战赛", "智慧财经云管理创新大赛",
    "天健杯", "光华杯", "光华创业大赛", "寝室之星", "舞动西财",
    "创青春", "挑战杯", "外研社杯", "国际组织", "科研成果", "学科竞赛",
    "综合素质", "推免", "加分", "特等奖", "一等奖", "二等奖", "三等奖",
    "校级", "院级", "国家级", "省部级", "全国赛", "省赛", "校赛", "院赛",
)


def _ensure_jieba_words() -> None:
    for word in _DOMAIN_WORDS:
        jieba.add_word(word, freq=1000)


_ensure_jieba_words()


def tokenize(text: str) -> list[str]:
    """中文分词：jieba + 停用词/标点过滤 + 受控同义扩展。"""
    tokens: list[str] = []
    for tok in jieba.cut(str(text)):
        tok = tok.strip().lower()
        if not tok or tok in STOP_WORDS or PUNCT.fullmatch(tok):
            continue
        tokens.append(tok)
        # 同义扩展只追加，不替换原词，保证原文词面仍可命中
        for extra in SYNONYMS.get(tok, ()):
            if extra not in tokens:
                tokens.append(extra)
    return tokens


# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #
@dataclass
class Document:
    """检索语料中的一条规则/约束。"""

    rule_id: str
    doc_type: str            # rule / constraint
    content: str             # 原文内容（来自 rules.json 的 source_text / 约束原文）
    source_page: str         # 来源页码
    title: str
    category: str
    search_text: str         # 用于向量化与 BM25 的扩展文本（含原文节选）
    policy_excerpt: str = "" # 来自 extracted_text.txt 的上下文节选
    metadata: dict = field(default_factory=dict)


@dataclass
class RetrievalResult:
    """单条检索结果。必含 rule_id、原文内容、来源页码。"""

    rule_id: str
    content: str
    source_page: str
    score: float
    rank: int
    method: str
    doc_type: str
    title: str = ""
    category: str = ""
    policy_excerpt: str = ""
    backend: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "rank": self.rank,
            "rule_id": self.rule_id,
            "content": self.content,
            "source_page": self.source_page,
            "score": round(float(self.score), 6),
            "method": self.method,
            "doc_type": self.doc_type,
            "title": self.title,
            "category": self.category,
            "policy_excerpt": self.policy_excerpt,
            "backend": self.backend,
        }


# --------------------------------------------------------------------------- #
# 语料构建
# --------------------------------------------------------------------------- #
_PAGE_HEADER = re.compile(r"^=====\s*第\s*(\d+)\s*页\s*=====\s*$", re.MULTILINE)


def load_policy_pages(path: str | Path = DEFAULT_POLICY_TXT) -> dict[int, str]:
    """按页读取 extracted_text.txt，返回 {页码: 该页原文}，不跨页混合。"""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    matches = list(_PAGE_HEADER.finditer(text))
    pages: dict[int, str] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[match.end():end]
        lines = [
            ln.strip() for ln in body.splitlines()
            if ln.strip() and not ln.startswith(("字符数:", "警告:"))
        ]
        pages[int(match.group(1))] = "\n".join(lines)
    return pages


def _page_numbers(source_page: str) -> list[int]:
    nums: list[int] = []
    for part in re.split(r"[,，;；]", source_page or ""):
        part = part.strip()
        m = re.fullmatch(r"(\d+)\s*[-—~至]\s*(\d+)", part)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if 0 < lo <= hi <= 100:
                nums.extend(range(lo, hi + 1))
            continue
        if part.isdigit():
            nums.append(int(part))
    return nums


def _build_page_lines(pages: dict[int, str]) -> dict[int, list[tuple[str, set[str]]]]:
    return {
        page: [(line, set(tokenize(line))) for line in text.splitlines() if line.strip()]
        for page, text in pages.items()
    }


def _excerpt_for(
    source_page: str,
    hint_text: str,
    page_lines: dict[int, list[tuple[str, set[str]]]],
    max_chars: int = 300,
) -> str:
    """从来源页挑出与规则最相关的原文行，作为规则检索的上下文。"""
    hints = set(tokenize(hint_text))
    candidates: list[tuple[int, str]] = []
    for page in _page_numbers(source_page):
        for line, toks in page_lines.get(page, []):
            overlap = len(hints & toks)
            if overlap:
                candidates.append((overlap, line))
    candidates.sort(key=lambda x: -x[0])
    chosen: list[str] = []
    seen: set[str] = set()
    for _, line in candidates:
        if line in seen:
            continue
        seen.add(line)
        chosen.append(line)
        if sum(len(c) for c in chosen) >= max_chars:
            break
    return " ".join(chosen)[:max_chars]


def build_corpus(
    rules_path: str | Path = DEFAULT_RULES_JSON,
    policy_path: str | Path = DEFAULT_POLICY_TXT,
) -> list[Document]:
    """构建检索语料：规则 + 约束，并用 extracted_text.txt 补充原文上下文。"""
    payload = json.loads(Path(rules_path).read_text(encoding="utf-8"))
    pages = load_policy_pages(policy_path)
    page_lines = _build_page_lines(pages)

    docs: list[Document] = []
    for r in payload.get("rules", []):
        content = str(r.get("source_text", "") or "").strip()
        # 规则检索文本：项目名、竞赛信息、级别、等级、分值、条件、次数限制、原文
        parts = [
            r.get("project", ""), r.get("competition_name", ""),
            r.get("category", ""), r.get("competition_level", ""),
            r.get("award_level", ""),
            (f"{r.get('score')}分" if r.get("score") is not None else "分值待认定"),
            content, r.get("applicable_conditions", ""), r.get("count_limit", ""),
        ]
        hint = " ".join(str(p) for p in parts if p)
        excerpt = _excerpt_for(str(r.get("source_page", "")), hint, page_lines)
        search_text = hint + ("\n细则原文节选：" + excerpt if excerpt else "")
        docs.append(
            Document(
                rule_id=r["rule_id"], doc_type="rule", content=content,
                source_page=str(r.get("source_page", "")),
                title=str(r.get("project", "") or r.get("competition_name", "")),
                category=str(r.get("category", "")),
                search_text=search_text, policy_excerpt=excerpt,
                metadata={"score": r.get("score"), "needs_review": r.get("needs_review", False)},
            )
        )

    for c in payload.get("constraints", []):
        content = str(c.get("source_text", "") or "").strip()
        hint = f"{c.get('text', '')} {content}"
        excerpt = _excerpt_for(str(c.get("source_page", "")), hint, page_lines)
        docs.append(
            Document(
                rule_id=c["id"], doc_type="constraint", content=content,
                source_page=str(c.get("source_page", "")),
                title=str(c.get("text", "")), category="约束条款",
                search_text=hint + ("\n细则原文节选：" + excerpt if excerpt else ""),
                policy_excerpt=excerpt,
            )
        )
    return docs


# --------------------------------------------------------------------------- #
# BM25
# --------------------------------------------------------------------------- #
class BM25Index:
    """Okapi BM25，k1=1.5、b=0.75。"""

    def __init__(self, token_lists: Sequence[Sequence[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(token_lists)
        self.doc_len = np.array([len(t) for t in token_lists], dtype=float)
        self.avg_len = float(self.doc_len.mean()) if self.n else 0.0
        self.tf: list[dict[str, int]] = []
        df: dict[str, int] = defaultdict(int)
        for tokens in token_lists:
            counter: dict[str, int] = defaultdict(int)
            for tok in tokens:
                counter[tok] += 1
            self.tf.append(dict(counter))
            for tok in counter:
                df[tok] += 1
        self.idf = {
            tok: float(np.log(1 + (self.n - freq + 0.5) / (freq + 0.5)))
            for tok, freq in df.items()
        }

    def scores(self, query_tokens: Sequence[str]) -> np.ndarray:
        out = np.zeros(self.n, dtype=float)
        if not self.avg_len:
            return out
        for i, counter in enumerate(self.tf):
            norm = self.k1 * (1 - self.b + self.b * self.doc_len[i] / self.avg_len)
            total = 0.0
            for tok in query_tokens:
                freq = counter.get(tok)
                if freq:
                    total += self.idf.get(tok, 0.0) * freq * (self.k1 + 1) / (freq + norm)
            out[i] = total
        return out


# --------------------------------------------------------------------------- #
# BGE 向量
# --------------------------------------------------------------------------- #
class BGEIndex:
    """BGE 中文向量模型（bge-small-zh-v1.5 默认），余弦相似度检索。"""

    def __init__(self, texts: Sequence[str], model_name: str = DEFAULT_MODEL):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确指引
            raise RuntimeError(
                "语义检索需要 sentence-transformers："
                "python -m pip install sentence-transformers"
            ) from exc

        self.model_name = model_name
        try:
            self.model = SentenceTransformer(model_name)
        except Exception as exc:
            raise RuntimeError(
                f"无法加载 BGE 模型 {model_name}。国内网络可设置镜像后重试："
                '$env:HF_ENDPOINT = "https://hf-mirror.com"；'
                "默认模型为 BAAI/bge-small-zh-v1.5。"
            ) from exc

        self.emb = np.asarray(
            self.model.encode(list(texts), batch_size=32, normalize_embeddings=True,
                              show_progress_bar=False),
            dtype=np.float32,
        )

    def scores(self, query: str) -> np.ndarray:
        q = np.asarray(
            self.model.encode([QUERY_INSTRUCTION + query], normalize_embeddings=True,
                              show_progress_bar=False),
            dtype=np.float32,
        )
        return (self.emb @ q.T).ravel()


# --------------------------------------------------------------------------- #
# 索引封装
# --------------------------------------------------------------------------- #
class RetrievalIndex:
    """统一索引：BM25 立即构建，BGE 首次使用时惰性构建。"""

    def __init__(
        self,
        documents: Sequence[Document] | None = None,
        *,
        rules_path: str | Path = DEFAULT_RULES_JSON,
        policy_path: str | Path = DEFAULT_POLICY_TXT,
        model_name: str = DEFAULT_MODEL,
    ):
        self.documents = list(documents) if documents is not None else build_corpus(rules_path, policy_path)
        self.doc_ids = [d.rule_id for d in self.documents]
        self.bm25 = BM25Index([tokenize(d.search_text) for d in self.documents])
        self.model_name = model_name
        self._bge: BGEIndex | None = None

    @property
    def bge(self) -> BGEIndex:
        if self._bge is None:
            self._bge = BGEIndex([d.search_text for d in self.documents], self.model_name)
        return self._bge

    @property
    def backend(self) -> str:
        return self.model_name if self._bge is not None else "未加载（BM25 可用）"


_INDEX: RetrievalIndex | None = None


def get_index(**kwargs) -> RetrievalIndex:
    """进程内缓存索引，避免重复读取规则与重复编码语料。"""
    global _INDEX
    if _INDEX is None or kwargs:
        index = RetrievalIndex(**kwargs)
        if not kwargs:
            _INDEX = index
        return index
    return _INDEX


# --------------------------------------------------------------------------- #
# 结果构造与 RRF
# --------------------------------------------------------------------------- #
def _make_result(doc: Document, score: float, rank: int, method: str, backend: str = "") -> RetrievalResult:
    return RetrievalResult(
        rule_id=doc.rule_id, content=doc.content, source_page=doc.source_page,
        score=float(score), rank=rank, method=method, doc_type=doc.doc_type,
        title=doc.title, category=doc.category, policy_excerpt=doc.policy_excerpt,
        backend=backend,
    )


def rrf_fuse(
    rankings: Sequence[Sequence[RetrievalResult]],
    rrf_k: int = 60,
) -> list[RetrievalResult]:
    """Reciprocal Rank Fusion：score = Σ 1/(k + rank)，只看排名，不看原始分数。"""
    scores: dict[str, float] = defaultdict(float)
    best: dict[str, RetrievalResult] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item.rule_id] += 1.0 / (rrf_k + rank)
            if item.rule_id not in best:
                best[item.rule_id] = item
    ordered = sorted(scores, key=lambda rid: (-scores[rid], rid))
    out: list[RetrievalResult] = []
    for rank, rid in enumerate(ordered, start=1):
        item = best[rid]
        out.append(
            RetrievalResult(
                rule_id=item.rule_id, content=item.content, source_page=item.source_page,
                score=scores[rid], rank=rank, method="hybrid", doc_type=item.doc_type,
                title=item.title, category=item.category,
                policy_excerpt=item.policy_excerpt, backend=item.backend,
            )
        )
    return out


# --------------------------------------------------------------------------- #
# 三个独立检索函数
# --------------------------------------------------------------------------- #
def bm25_search(
    query: str, top_k: int = 5, index: RetrievalIndex | None = None
) -> list[RetrievalResult]:
    """BM25 关键词检索：适合竞赛专名、期刊等级、具体分值等精确词面查询。

    Returns
    -------
    list[RetrievalResult]
        按 BM25 分数降序的 Top ``top_k`` 条，每条保留 rule_id / 原文 / 页码。
    """
    idx = index or get_index()
    scores = idx.bm25.scores(tokenize(query))
    order = np.argsort(-scores)[:min(top_k, len(idx.documents))]
    return [
        _make_result(idx.documents[i], scores[i], rank, "bm25")
        for rank, i in enumerate(order, start=1)
        if scores[i] > 0
    ]


def vector_search(
    query: str, top_k: int = 5, index: RetrievalIndex | None = None
) -> list[RetrievalResult]:
    """BGE 中文向量语义检索：适合「发论文能加分吗」这类未出现原文专名的查询。

    Returns
    -------
    list[RetrievalResult]
        按余弦相似度降序的 Top ``top_k`` 条，每条保留 rule_id / 原文 / 页码。
    """
    idx = index or get_index()
    scores = idx.bge.scores(query)
    order = np.argsort(-scores)[:min(top_k, len(idx.documents))]
    return [
        _make_result(idx.documents[i], scores[i], rank, "vector", idx.model_name)
        for rank, i in enumerate(order, start=1)
    ]


def hybrid_search(
    query: str, top_k: int = 5, index: RetrievalIndex | None = None, rrf_k: int = 60
) -> list[RetrievalResult]:
    """RRF 混合检索：融合 BM25 与 BGE 两路排名，返回 Top ``top_k`` 条。

    若环境变量 ``DISABLE_SEMANTIC=1``，或 BGE 模型不可用，则退化为纯 BM25，
    保证 Streamlit Cloud / 无 GPU 环境仍可回答。

    Returns
    -------
    list[RetrievalResult]
        RRF 分数降序，每条保留 rule_id / 原文 / 页码。
    """
    idx = index or get_index()
    if os.getenv("DISABLE_SEMANTIC", "").strip().lower() in {"1", "true", "yes", "on"}:
        return bm25_search(query, top_k, idx)

    candidate_n = min(len(idx.documents), max(top_k * 5, 30))
    try:
        vector_hits = vector_search(query, candidate_n, idx)
    except Exception:
        return bm25_search(query, top_k, idx)

    rankings = [
        bm25_search(query, candidate_n, idx),
        vector_hits,
    ]
    return rrf_fuse(rankings, rrf_k=rrf_k)[:top_k]


def format_results(results: Iterable[RetrievalResult]) -> str:
    """把检索结果格式化为可读文本（仅展示原文，不做任何归纳或回答）。"""
    lines: list[str] = []
    for item in results:
        lines.append(
            f"[{item.rank}] {item.rule_id}（{item.doc_type}，第{item.source_page}页）"
            f" score={item.score:.4f} method={item.method}"
        )
        lines.append(f"    原文：{item.content}")
    return "\n".join(lines)


def main() -> None:
    index = get_index()
    print(f"语料：{len(index.documents)} 条（规则 "
          f"{sum(d.doc_type == 'rule' for d in index.documents)} / 约束 "
          f"{sum(d.doc_type == 'constraint' for d in index.documents)}）")
    for query in [
        "德勤税务精英挑战赛全国赛特等奖加几分？",
        "校级三好学生荣誉称号可以加多少分？",
        "发表A+级期刊论文加分",
    ]:
        print("\n查询：", query)
        for name, fn in [("BM25", bm25_search), ("BGE向量", vector_search), ("混合RRF", hybrid_search)]:
            print(f"--- {name} ---")
            print(format_results(fn(query, 5, index)))


if __name__ == "__main__":
    main()
