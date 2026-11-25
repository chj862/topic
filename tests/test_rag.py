# -*- coding: utf-8 -*-
"""src/rag.py 完整测试案例（默认不联网、不需要真实 API Key）。

运行：
    pytest tests/test_rag.py -v
    # 全量（含既有检索测试）
    pytest tests/ -v

覆盖：
  1. Top-5 检索被调用，结果映射出 rule_id / 原文 / 页码 / 分值
  2. 证据块（原文 + 页码 + 条件）完整传给模型
  3. 系统提示词的四条硬约束与拒答话术
  4. 无依据 / 模型主动拒答 → 固定拒答，且不调用模型
  5. 编造分值、编造条目编号 → 校验拦截并回退
  6. 固定五段式（结论/分值/适用条件/限制条件/来源页码）
  7. 资格类问题强制拆分"基本资格条件 / 综合能力加分"
  8. API Key 只从环境变量读取，不硬编码、不泄露
  9. 真实混合检索集成用例（BGE 模型首次加载较慢）
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import rag  # noqa: E402
from src.retrieval import RetrievalResult  # noqa: E402

TAX_Q = "德勤税务精英挑战赛全国赛特等奖加几分？"
ELIGIBILITY_Q = "非涉外专业四级要多少分才能推免？"


# ── 测试替身：假检索 + 假模型 ────────────────────────────────
def fake_search(rule_ids: list[str], calls: list[dict] | None = None):
    """按给定 rule_id 顺序返回检索结果，不触碰真实索引。"""

    def _fn(question: str, top_k: int = 5):
        if calls is not None:
            calls.append({"question": question, "top_k": top_k})
        meta = rag.rule_meta()
        constraints = rag.constraint_meta()
        out: list[RetrievalResult] = []
        for rank, rid in enumerate(rule_ids[:top_k], start=1):
            if rid.startswith("C"):
                m = constraints.get(rid, {})
                out.append(RetrievalResult(
                    rule_id=rid, content=str(m.get("source_text", "")),
                    source_page=str(m.get("source_page", "")),
                    score=1.0 / rank, rank=rank, method="hybrid",
                    doc_type="constraint", title=str(m.get("text", "")),
                ))
            else:
                m = meta.get(rid, {})
                out.append(RetrievalResult(
                    rule_id=rid, content=str(m.get("source_text", "")),
                    source_page=str(m.get("source_page", "")),
                    score=1.0 / rank, rank=rank, method="hybrid",
                    doc_type="rule", title=str(m.get("project", "")),
                ))
        return out

    return _fn


class StubClient:
    model = "stub-model"

    def __init__(self, payload=None, raw: str | None = None, error: Exception | None = None):
        self.payload = payload
        self.raw = raw
        self.error = error
        self.calls: list[dict[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        if self.error:
            raise self.error
        if self.raw is not None:
            return self.raw
        return json.dumps(self.payload, ensure_ascii=False)


@pytest.fixture(scope="module")
def fake_docs() -> list[rag.Evidence]:
    return rag.hybrid_search(TAX_Q, top_k=5,
                             search_fn=fake_search(["R005", "R006", "C007"]))


@pytest.fixture()
def tax_payload() -> dict:
    return {
        "refused": False,
        "used_doc_ids": ["R005"],
        "conclusion": "德勤税务精英挑战赛全国赛特等奖/一等奖可加 8 分。",
        "points": "8 分（全国赛·特等奖/一等奖）",
        "conditions": ["级别：全国赛", "获奖等级：特等奖/一等奖"],
        "limits": ["会计专业类竞赛每类只能申请一项加分。"],
        "basic_qualification": "",
        "bonus_calculation": "",
    }


# ── 1/2. 检索与证据 ──────────────────────────────────────────
def test_top5_search_is_called_and_mapped():
    calls: list[dict] = []
    docs = rag.hybrid_search(TAX_Q, top_k=5,
                             search_fn=fake_search(["R005", "R006", "R001"], calls=calls))

    assert calls == [{"question": TAX_Q, "top_k": 5}], "必须以 Top-5 调用混合检索"
    assert [d.doc_id for d in docs] == ["R005", "R006", "R001"]
    first = docs[0]
    assert first.kind == "规则"
    assert "德勤税务精英挑战赛" in first.content, "必须保留原文内容"
    assert first.score == 8.0, "分值必须来自规则库"
    assert first.page_label == "第10页"
    assert first.rank == 1 and first.method == "hybrid"


def test_empty_question_returns_no_evidence():
    assert rag.hybrid_search("   ") == []


def test_context_has_content_and_pages(fake_docs):
    ctx = rag.build_context(fake_docs)
    for i, doc in enumerate(fake_docs, start=1):
        assert f"[{i}] {doc.doc_id}" in ctx
        assert doc.page_label in ctx
        assert doc.content[:20] in ctx
    assert ctx.count("细则来源：") == len(fake_docs)


def test_format_pages_handles_ranges():
    assert rag.format_pages("4-5,10") == "第4-5、10页"
    assert rag.format_pages("6,11") == "第6、11页"
    assert rag.format_pages("") == "页码未标注"


# ── 3. 提示词 ────────────────────────────────────────────────
def test_system_prompt_is_strict(fake_docs, tax_payload):
    stub = StubClient(payload=tax_payload)
    rag.ask(TAX_Q, client=stub, search_fn=fake_search(["R005"]))

    assert len(stub.calls) == 1
    system, user = stub.calls[0]["system"], stub.calls[0]["user"]
    for phrase in ("只能使用", "不得创造", "不得使用常识", "只输出 JSON",
                   "基本资格条件", "综合能力加分", "refused"):
        assert phrase in system, f"系统提示词缺少约束：{phrase}"
    assert rag.REFUSAL_ANSWER in system
    assert rag.REFUSAL_ANSWER in rag.USER_TEMPLATE or "JSON" in rag.USER_TEMPLATE
    assert "R005" in user and "第10页" in user and "原文：" in user


# ── 4. 拒答 ──────────────────────────────────────────────────
def test_unknown_item_detection_does_not_need_model():
    """细则里不存在的项目应被识别；口语化问法不能被误伤。"""
    assert rag.mentions_unknown_item("国家奖学金加几分？") is True
    assert rag.mentions_unknown_item("怎么申请国家奖学金？") is True
    assert rag.mentions_unknown_item("大创项目能加分吗？") is True

    for question in ("校级三好学生加几分？", "发表文章能加分吗？",
                     "当志愿者有加分吗？", "六级530能推免吗？",
                     "德勤税务精英挑战赛全国赛特等奖加几分？",
                     "互联网+比赛加几分？"):
        assert rag.mentions_unknown_item(question) is False, question


def test_refuses_unknown_item_end_to_end():
    """语料里没有"国家奖学金"这条规则，必须拒答而不是硬套一条相近规则。"""
    ans = rag.ask("国家奖学金加几分？")
    assert ans.refused is True
    assert ans.markdown == rag.REFUSAL_ANSWER


def test_refuses_without_evidence_and_skips_model():
    stub = StubClient(payload={"refused": False})
    ans = rag.ask("食堂几点开门？", client=stub, search_fn=fake_search([]))

    assert ans.refused is True
    assert ans.mode == "no_evidence"
    assert ans.markdown == rag.REFUSAL_ANSWER
    assert stub.calls == [], "没有依据时不允许调用模型"


def test_refuses_when_model_refuses():
    stub = StubClient(payload={"refused": True})
    ans = rag.ask(TAX_Q, client=stub, search_fn=fake_search(["R005"]))
    assert ans.refused is True
    assert ans.markdown == rag.REFUSAL_ANSWER
    assert ans.mode.startswith("llm")


# ── 5. 编造 ──────────────────────────────────────────────────
def test_rejects_invented_points():
    payload = {
        "refused": False, "used_doc_ids": ["R005"],
        "conclusion": "德勤税务精英挑战赛国赛特等奖可加 99 分。",
        "points": "99 分", "conditions": ["全国赛"], "limits": [],
        "basic_qualification": "", "bonus_calculation": "",
    }
    ans = rag.ask(TAX_Q, client=StubClient(payload=payload),
                  search_fn=fake_search(["R005"]))

    assert "99 分" not in ans.markdown, "编造的分值绝不能出现在答案里"
    assert ans.mode.startswith("fallback")
    assert "8 分" in ans.markdown, "回退后仍应给出规则库里的真实分值"


def test_rejects_invented_rule_citation():
    payload = {
        "refused": False, "used_doc_ids": ["R005"],
        "conclusion": "按 R999 规定可加 8 分。",
        "points": "8 分", "conditions": [], "limits": [],
        "basic_qualification": "", "bonus_calculation": "",
    }
    ans = rag.ask(TAX_Q, client=StubClient(payload=payload),
                  search_fn=fake_search(["R005"]))
    assert "R999" not in ans.markdown
    assert ans.mode.startswith("fallback")


def test_rejects_unknown_used_doc_ids():
    payload = {
        "refused": False, "used_doc_ids": ["R999"],
        "conclusion": "某项目可加 8 分。", "points": "8 分",
        "conditions": [], "limits": [],
        "basic_qualification": "", "bonus_calculation": "",
    }
    ans = rag.ask(TAX_Q, client=StubClient(payload=payload),
                  search_fn=fake_search(["R005"]))
    assert "R999" not in ans.markdown
    assert ans.mode.startswith("fallback")


# ── 6. 输出结构 ──────────────────────────────────────────────
def test_answer_has_required_sections(tax_payload):
    ans = rag.ask(TAX_Q, client=StubClient(payload=tax_payload),
                  search_fn=fake_search(["R005"]))
    for section in ("**结论**", "**加分分值**", "**适用条件**",
                    "**限制条件**", "**细则来源**"):
        assert section in ans.markdown
    assert "8 分" in ans.markdown
    assert "R005" in ans.markdown
    assert "第10页" in ans.markdown
    assert ans.refused is False


# ── 7. 资格类问题 ────────────────────────────────────────────
def test_eligibility_adds_basic_and_core_constraints(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    ans = rag.ask(ELIGIBILITY_Q, search_fn=fake_search(["R090"]))
    ids = {d.doc_id for d in ans.docs}

    assert {"C001", "C002", "C003"}.issubset(ids), "必须补上公式与两类上限"
    assert {"E01", "E02", "E03"}.issubset(ids), "必须补上基本资格条款"
    assert "**基本资格条件**" in ans.markdown
    assert "**综合能力加分**" in ans.markdown
    assert "四级" in ans.markdown and "530" in ans.markdown
    assert "第2页" in ans.markdown or "第2-3页" in ans.markdown


def test_eligibility_missing_split_triggers_fallback(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    payload = {
        "refused": False, "used_doc_ids": ["C001"],
        "conclusion": "四级 530 分及以上。", "points": "不适用",
        "conditions": [], "limits": [],
        "basic_qualification": "四级 530 分及以上。",
        "bonus_calculation": "",          # 故意缺失
    }
    ans = rag.ask(ELIGIBILITY_Q, client=StubClient(payload=payload),
                  search_fn=fake_search(["R090"]))
    assert ans.mode.startswith("fallback")
    assert ans.payload["bonus_calculation"]
    assert "**综合能力加分**" in ans.markdown


def test_eligibility_valid_llm_answer_passes():
    payload = {
        "refused": False,
        "used_doc_ids": ["E03", "C001", "C002", "C003"],
        "conclusion": "推免需同时满足基本资格与综合能力加分要求。",
        "points": "不适用（资格类问题）",
        "conditions": ["四级 530 分及以上"],
        "limits": ["综合能力加分上限 100 分"],
        "basic_qualification": "非涉外专业四级 530 分及以上（E03）。",
        "bonus_calculation": "科研创新 ≤60 分、素质能力 ≤40 分（C002）；"
                             "综合测评=学业×70%+加分×30%（C003）。",
    }
    ans = rag.ask(ELIGIBILITY_Q, client=StubClient(payload=payload),
                  search_fn=fake_search(["R090"]))
    assert ans.mode.startswith("llm")
    assert ans.refused is False
    assert "**基本资格条件**" in ans.markdown
    assert "**综合能力加分**" in ans.markdown


# ── 8. Key 安全 ──────────────────────────────────────────────
def test_api_key_is_env_only(monkeypatch):
    source = Path(rag.__file__).read_text(encoding="utf-8")
    assert "sk-" not in source, "源码里不允许出现 Key 片段"
    assert "DEEPSEEK_API_KEY" in source
    assert ".env" in (ROOT / ".gitignore").read_text(encoding="utf-8")

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert rag.default_client() is None
    with pytest.raises(RuntimeError):
        rag.DeepSeekClient()

    fake = "test-key-not-real"
    monkeypatch.setenv("DEEPSEEK_API_KEY", fake)
    client = rag.DeepSeekClient()
    assert client.model == "deepseek-chat"
    assert fake not in repr(client), "repr 不能泄露 Key"
    assert "***" in repr(client)


def test_rule_meta_scores_are_real():
    meta = rag.rule_meta()
    assert meta["R005"]["score"] == 8
    assert meta["R001"]["score"] == 4
    assert str(meta["R005"]["source_page"]) == "10"


def test_answer_cites_pages_for_every_used_doc():
    ans = rag.ask(TAX_Q)
    assert ans.refused is False
    assert ans.used_docs
    for doc in ans.used_docs:
        assert doc.page_label.startswith("第")
        assert doc.page_label in ans.markdown, f"{doc.doc_id} 的页码没有出现在答案里"


# ── 9. 真实检索集成（BGE 首次加载慢）────────────────────────
def test_real_hybrid_search_top5():
    docs = rag.hybrid_search("四川省大学生智慧财经云管理创新大赛省赛一等奖多少分？", top_k=5)
    assert 0 < len(docs) <= 5
    assert docs[0].doc_id == "R029"
    assert all(d.page_label.startswith("第") for d in docs)
    assert all(d.content for d in docs)


# ── 10. 真实接口冒烟（默认跳过）──────────────────────────────
@pytest.mark.skipif(not os.getenv("RUN_LIVE_LLM_TESTS"),
                    reason="需 DEEPSEEK_API_KEY，并显式设置 RUN_LIVE_LLM_TESTS=1")
def test_live_deepseek_answer():
    ans = rag.ask(TAX_Q)
    assert ans.mode.startswith("llm")
    for section in ("**结论**", "**加分分值**", "**限制条件**", "**细则来源**"):
        assert section in ans.markdown
    assert "8 分" in ans.markdown
