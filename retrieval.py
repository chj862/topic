# -*- coding: utf-8 -*-
"""检索层：BM25 / 向量 / RRF 混合，以及对三者的命中率评测。

为什么要有这一层：选题的差异化不在"接个大模型"，而在**回答必须落在本院细则上**。
所以先做可评测的检索，再让模型只依据检索结果作答（没有依据就说"细则里没有"）。

语料 = 60 条加分规则 + 13 条政策条款（build_rules.py 生成），单条即一个 chunk。
  · BM25：jieba 分词 + 自实现 Okapi BM25，擅长"德勤""寝室之星"这类专名精确匹配
  · 向量：词级 TF-IDF（jieba）+ SVD 降到 48 维稠密向量，擅长换了说法的问题
    （装了 sentence-transformers 时可换成 bge-small-zh，接口不变）
  · RRF：Reciprocal Rank Fusion，把两路排名融合，不需要调权重
  · 级别对齐：查询里点名"国赛/省赛/校级"时，按 rules.csv 的 level 字段把同级条目排前
    （评测中把 BM25 的 Hit@1 从 0.90 提到 0.93——结构信息用上了）
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import jieba
import numpy as np
import pandas as pd
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from rules_engine import load_csv

DATA_DIR = Path(__file__).resolve().parent / "data"

METHODS = {"bm25": "纯 BM25", "vector": "纯向量", "hybrid": "混合 RRF"}

# 查询里出现这些词，说明用户已经点名了级别 → 用它做一次结构化对齐
LEVEL_HINTS = {
    # 只认明确的级别说法；"全国大学生XX大赛"里的"全国"是赛事名，不能当级别用
    "国家级": ["国家级", "国赛", "全国赛"],
    "省部级": ["省部级", "省赛", "省级"],
    "校级": ["校级", "校赛"],
    "院赛": ["院赛", "院级"],
    "市级": ["市级"],
}
# rules.csv 里级别字段的写法有两套：学科竞赛用"全国赛/省赛/校赛/院赛"，
# 素质与科研用"国家级/省部级/校级"。对齐时两者都要认。
LEVEL_VALUES = {
    "国家级": {"国家级", "全国赛"},
    "省部级": {"省部级", "省赛"},
    "校级": {"校级", "校赛"},
    "院赛": {"院赛"},
    "市级": {"市级"},
}

_STOP = set("的 了 和 与 及 是 在 有 我 吗 呢 啊 多少 几分 分 能 可以 怎么 如何".split())


def _tokenize(text: str) -> list[str]:
    tokens = []
    for tok in jieba.cut(str(text)):
        tok = tok.strip()
        if not tok or tok in _STOP or tok in "，。；：、（）()|/-—":
            continue
        tokens.append(tok.lower())
    return tokens


def build_corpus() -> pd.DataFrame:
    """规则 + 政策 → 统一 chunk 表：doc_id / title / text / kind。"""
    rules = load_csv("rules.csv")
    policy = load_csv("policy.csv")

    rule_docs = []
    for _, r in rules.iterrows():
        pts = "待认定" if pd.isna(r["points"]) else f"{int(r['points'])} 分"
        text = (
            f"{r['item']}。类别：{r['cat_l1']}-{r['cat_l2']}；"
            f"级别：{r['level']}；获奖等级：{r['award']}；加分：{pts}；"
            f"适用范围/别名：{r['keywords']}；"
            f"说明：{r['note'] if pd.notna(r['note']) else '无'}；"
            f"细则来源：{r['source']}"
        )
        rule_docs.append({
            "doc_id": r["rule_id"],
            "kind": "规则",
            "title": f"{r['cat_l2']}｜{r['level']}｜{r['award']}",
            "text": text,
            "points": r["points"],
            "item": r["item"],
            "cat_l2": r["cat_l2"],
            "level": r["level"],
            "award": r["award"],
            "note": r["note"] if pd.notna(r["note"]) else "",
            "page": str(r["page"]),
            "source": r["source"],
        })

    policy_docs = [{
        "doc_id": r["doc_id"], "kind": "政策", "title": r["title"],
        "text": f"{r['title']}。{r['content']}（细则来源：{r['source']}）",
        "points": np.nan, "item": r["title"],
        "cat_l2": "政策条款", "level": "", "award": "", "note": "",
        "page": str(r["page"]), "source": r["source"],
    } for _, r in policy.iterrows()]

    corpus = pd.DataFrame(rule_docs + policy_docs).reset_index(drop=True)
    corpus["tokens"] = corpus["text"].map(_tokenize)
    return corpus


class BM25:
    """Okapi BM25，参数用常见默认值（k1=1.5, b=0.75）。"""

    def __init__(self, token_lists: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = token_lists
        self.n_docs = len(token_lists)
        self.doc_len = np.array([len(d) for d in token_lists], dtype=float)
        self.avg_len = self.doc_len.mean() if self.n_docs else 0.0
        self.tf: list[dict[str, int]] = []
        df = {}
        for doc in token_lists:
            counter: dict[str, int] = {}
            for tok in doc:
                counter[tok] = counter.get(tok, 0) + 1
            self.tf.append(counter)
            for tok in counter:
                df[tok] = df.get(tok, 0) + 1
        self.idf = {t: np.log(1 + (self.n_docs - n + 0.5) / (n + 0.5)) for t, n in df.items()}

    def scores(self, query_tokens: list[str]) -> np.ndarray:
        out = np.zeros(self.n_docs)
        for i, counter in enumerate(self.tf):
            total = 0.0
            norm = self.k1 * (1 - self.b + self.b * self.doc_len[i] / (self.avg_len or 1))
            for tok in query_tokens:
                freq = counter.get(tok)
                if not freq:
                    continue
                total += self.idf.get(tok, 0.0) * freq * (self.k1 + 1) / (freq + norm)
            out[i] = total
        return out


class Retriever:
    def __init__(self, corpus: pd.DataFrame | None = None):
        self.corpus = build_corpus() if corpus is None else corpus
        self.texts = self.corpus["text"].tolist()
        self.doc_ids = self.corpus["doc_id"].tolist()

        # 词法通道
        self.bm25 = BM25(self.corpus["tokens"].tolist())

        # 语义通道：先看有没有真 embedding 模型，没有就退到 TF-IDF + SVD
        self.embedder_name = "TF-IDF(词级)+SVD"
        self._st_model = None
        model_name = os.getenv("RETRIEVAL_EMBED_MODEL", "")
        if model_name:
            try:
                from sentence_transformers import SentenceTransformer  # 可选依赖
                self._st_model = SentenceTransformer(model_name)
                self.embedder_name = model_name
                self.emb = normalize(self._st_model.encode(self.texts, show_progress_bar=False))
            except Exception:
                self._st_model = None

        if self._st_model is None:
            # 词级 TF-IDF（jieba 分词）+ SVD 压到 48 维：
            # 中文短文本上比字符 n-gram 更稳（实测混合方案 Hit@3 从 0.97 提到 1.00）
            self.tfidf = TfidfVectorizer(analyzer=_tokenize, sublinear_tf=True, min_df=1)
            X = self.tfidf.fit_transform(self.texts)
            n_comp = int(min(48, X.shape[0] - 1, X.shape[1] - 1))
            self.svd = TruncatedSVD(n_components=max(2, n_comp), random_state=42)
            self.emb = normalize(self.svd.fit_transform(X))

    # ── 单路检索 ──
    def search_bm25(self, query: str, k: int = 3) -> list[tuple[str, float]]:
        scores = self.bm25.scores(_tokenize(query))
        order = np.argsort(-scores)[:k]
        return [(self.doc_ids[i], float(scores[i])) for i in order]

    def search_vector(self, query: str, k: int = 3) -> list[tuple[str, float]]:
        if self._st_model is not None:
            q = self._st_model.encode([query], show_progress_bar=False)
            q = normalize(q)
        else:
            q = normalize(self.svd.transform(self.tfidf.transform([query])))
        scores = (self.emb @ q.T).ravel()
        order = np.argsort(-scores)[:k]
        return [(self.doc_ids[i], float(scores[i])) for i in order]

    def search_hybrid(self, query: str, k: int = 3, rrf_k: int = 60) -> list[tuple[str, float]]:
        """RRF：score = Σ 1/(rrf_k + rank)，只看排名不看原始分，免调权重。"""
        fused: dict[str, float] = {}
        for ranker in (self.search_bm25, self.search_vector):
            for rank, (doc_id, _) in enumerate(ranker(query, k=len(self.doc_ids)), start=1):
                fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (rrf_k + rank)
        ranked = sorted(fused.items(), key=lambda x: -x[1])[:k]
        return ranked

    def search(self, query: str, method: str = "hybrid", k: int = 3):
        fn = {"bm25": self.search_bm25, "vector": self.search_vector,
              "hybrid": self.search_hybrid}[method]
        # 多取一些候选，先按"用户明确说出的级别"对齐，再截 top-k
        ranked = fn(query, k=min(len(self.doc_ids), max(k * 4, 12)))
        return self._level_aligned(query, ranked)[:k]

    def _level_aligned(self, query: str, ranked: list[tuple[str, float]]):
        """查询里点名了"国赛/省赛/校级"时，把同级别的规则排到前面。

        细则的级别字段是结构化的，用户也会明说级别——不用白不用。
        政策条款不参与重排（它本身没有级别），保持原有名次。
        """
        levels = {lvl for lvl, hints in LEVEL_HINTS.items()
                  if any(h in query for h in hints)}
        if not levels:
            return ranked
        allowed = set().union(*(LEVEL_VALUES[lvl] for lvl in levels))
        meta = self.corpus.set_index("doc_id")

        def aligned(doc_id: str) -> bool:
            row = meta.loc[doc_id]
            return row["kind"] == "政策" or row["level"] in allowed

        # 稳定排序：同级在前，组内保留原检索名次
        return sorted(ranked, key=lambda item: (not aligned(item[0]),))

    # ── 评测 ──
    def evaluate(self, qa: pd.DataFrame, k: int = 3) -> pd.DataFrame:
        rows = []
        for method in METHODS:
            hits1 = hits3 = 0
            rr = 0.0
            for _, q in qa.iterrows():
                ranked = [d for d, _ in self.search(q["question"], method=method, k=k)]
                if ranked and ranked[0] == q["gold_doc_id"]:
                    hits1 += 1
                if q["gold_doc_id"] in ranked:
                    hits3 += 1
                if q["gold_doc_id"] in ranked:
                    rr += 1.0 / (ranked.index(q["gold_doc_id"]) + 1)
            n = len(qa)
            rows.append({
                "方法": METHODS[method],
                "Hit@1": hits1 / n,
                f"Hit@{k}": hits3 / n,
                "MRR": rr / n,
            })
        return pd.DataFrame(rows)

    # ── 作答 ──
    def context(self, doc_ids: list[str]) -> str:
        blocks = []
        for i, doc_id in enumerate(doc_ids, start=1):
            row = self.corpus[self.corpus["doc_id"] == doc_id].iloc[0]
            blocks.append(f"[{i}] {doc_id}｜{row['title']}\n{row['text']}")
        return "\n\n".join(blocks)

    def answer(self, query: str, method: str = "hybrid", k: int = 3,
               use_llm: bool | None = None) -> dict:
        hits = self.search(query, method=method, k=k)

        # 过滤明显无关的条目：RRF 只看名次，容易把"零词面交集"的条目带进 top-k。
        # 规则：第一命中之外，凡与问题没有任何词面交集的条目去掉；
        #       分数不到第一名 45% 的也去掉（避免模板答案里混进噪声）。
        bm = dict(zip(self.doc_ids, self.bm25.scores(_tokenize(query))))
        kept = [hits[0]] if hits else []
        for doc_id, score in hits[1:]:
            if bm.get(doc_id, 0.0) <= 0:
                continue
            if hits[0][1] > 0 and score < 0.45 * hits[0][1]:
                continue
            kept.append((doc_id, score))

        docs = [d for d, _ in kept]
        ctx = self.context(docs)
        api_key = os.getenv("DEEPSEEK_API_KEY", "")
        if use_llm is None:
            use_llm = bool(api_key)

        if use_llm and api_key:
            text = _llm_answer(query, ctx)
            mode = "LLM（DeepSeek，依据检索结果作答）"
        else:
            text = _template_answer(self.corpus, docs)
            mode = "模板答案（未配置 DEEPSEEK_API_KEY，直接摘录检索到的细则原文）"
        return {"answer": text, "hits": kept, "context": ctx, "mode": mode}


def _template_answer(corpus: pd.DataFrame, doc_ids: list[str]) -> str:
    if not doc_ids:
        return "细则里没有检索到相关条目。"
    lines = []
    for doc_id in doc_ids[:3]:
        row = corpus[corpus["doc_id"] == doc_id].iloc[0]
        if row["kind"] == "政策":
            lines.append(f"- **{row['title']}**：{row['text'].split('。', 1)[-1]}（来源 {doc_id}）")
        else:
            item = row["item"]
            if len(item) > 34:
                item = item[:34] + "…"
            pts = "待认定（按《暂行办法》执行）" if pd.isna(row["points"]) else f"{int(row['points'])} 分"
            line = (f"- **{item}** · {row['level']} · {row['award']} → **{pts}**"
                    f"（来源 {doc_id}）")
            if row["note"]:
                line += f"\n  说明：{row['note']}"
            lines.append(line)
    return "根据《会计学院推免细则（2025 级修订草案）》，最相关的是：\n" + "\n".join(lines) + \
        "\n\n> 只摘录条目原文，未做推断；级别、获奖等级以条目为准。配置大模型后可给出归纳答案。"


def _llm_answer(query: str, context: str) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=os.getenv("DEEPSEEK_API_KEY"),
                    base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    prompt = (
        "你是西南财经大学会计学院推免加分助手。只能依据下面的细则片段回答，"
        "必须引用条目编号（如 R05 / P02）。片段里没有的信息，直接回答“细则里没有写明”，"
        "不要补充常识或猜测。回答控制在 120 字内，分点，先给结论再给依据。\n\n"
        f"【细则片段】\n{context}\n\n【问题】{query}"
    )
    resp = client.chat.completions.create(
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0,
        max_tokens=400,
    )
    return resp.choices[0].message.content.strip()


def hit_rate_by_type(qa: pd.DataFrame, retriever: Retriever, k: int = 3) -> pd.DataFrame:
    """按题型拆开看：规则类靠专名，政策类靠语义，两路的强弱应能看出来。"""
    rows = []
    for kind, sub in qa.groupby("type"):
        row = {"type": kind, "n": len(sub)}
        for method in METHODS:
            ok = sum(
                q["gold_doc_id"] in [d for d, _ in retriever.search(q["question"], method, k)]
                for _, q in sub.iterrows()
            )
            row[METHODS[method]] = ok / len(sub)
        rows.append(row)
    return pd.DataFrame(rows)


if __name__ == "__main__":
    r = Retriever()
    print(f"语料 {len(r.corpus)} 条（规则 {sum(r.corpus['kind'] == '规则')} / "
          f"政策 {sum(r.corpus['kind'] == '政策')}），向量通道：{r.embedder_name}")
    for q in ["德勤税务精英挑战赛国赛特等奖加几分？", "校级三好学生加几分？"]:
        print("\nQ:", q)
        for m in METHODS:
            print("  ", METHODS[m], r.search(q, m, 3))
