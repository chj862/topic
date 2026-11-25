# -*- coding: utf-8 -*-
"""src/pdf_parser.py 的单元测试。

覆盖：PDF 是否成功读取、页码是否正确、文本是否非空，
以及输出文件是否按页保存且 JSON 页码与文本对应。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # 旧版本 PyMuPDF 只有 fitz 模块
    import fitz  # type: ignore[no-redef]

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.pdf_parser import (  # noqa: E402
    build_report,
    extract_pages,
    run,
    write_json_report,
    write_text_report,
)

PDF_PATH = PROJECT_ROOT / "data" / "raw" / "推免细则.pdf"


@pytest.fixture(scope="module")
def pdf_path() -> Path:
    assert PDF_PATH.is_file(), f"找不到测试用 PDF：{PDF_PATH}"
    return PDF_PATH


@pytest.fixture(scope="module")
def pages(pdf_path: Path):
    return extract_pages(pdf_path)


def test_pdf_can_be_opened(pdf_path: Path, pages) -> None:
    """PDF 能被 PyMuPDF 打开，且提取页数与文档页数一致。"""
    with fitz.open(pdf_path) as doc:
        assert doc.page_count > 0
        assert doc.page_count == len(pages)


def test_page_numbers_are_correct(pages) -> None:
    """页码从 1 开始、连续、唯一，不重复不跳号。"""
    numbers = [p.page_number for p in pages]
    assert numbers == list(range(1, len(pages) + 1))
    assert len(numbers) == len(set(numbers))


def test_page_text_is_not_empty(pages) -> None:
    """至少有一页提取到非空文本，且总字符数大于 0。"""
    assert any(p.has_text for p in pages), "所有页面都没有提取到文字"
    assert sum(p.char_count for p in pages) > 0
    for p in pages:
        assert isinstance(p.text, str)
        assert p.char_count == len(p.text.strip())


def test_report_tracks_problems(pdf_path: Path, pages) -> None:
    """质检报告逐页保留字符数、扫描件判断与表格提示。"""
    report = build_report(pdf_path, pages)
    assert report["total_pages"] == len(pages)
    assert len(report["pages"]) == len(pages)
    for row in report["pages"]:
        assert row["char_count"] >= 0
        assert isinstance(row["is_probably_scanned"], bool)
        assert isinstance(row["warnings"], list)
    assert "表格" in report["table_extraction_note"]


def test_outputs_are_written_by_page(pdf_path: Path, pages, tmp_path: Path) -> None:
    """txt 按页分节且 json 的页码/文本与提取结果一一对应。"""
    txt_path = tmp_path / "extracted_text.txt"
    json_path = tmp_path / "extracted_text.json"

    report = run(pdf_path, txt_path, json_path)

    assert txt_path.is_file() and json_path.is_file()
    text_content = txt_path.read_text(encoding="utf-8")
    for p in pages:
        assert f"===== 第 {p.page_number} 页 =====" in text_content

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["total_pages"] == len(pages)
    assert [row["page_number"] for row in data["pages"]] == [
        p.page_number for p in pages
    ]
    assert [row["text"] for row in data["pages"]] == [p.text for p in pages]
    assert data["summary"]["pages_with_text"] >= 1
    assert report["source"] == str(pdf_path)


def test_writer_functions_create_parent_dirs(pages, tmp_path: Path) -> None:
    """输出目录不存在时也能自动创建。"""
    nested_txt = tmp_path / "a" / "b" / "out.txt"
    nested_json = tmp_path / "a" / "b" / "out.json"
    write_text_report(pages, nested_txt)
    write_json_report(build_report(PDF_PATH, pages), nested_json)
    assert nested_txt.is_file() and nested_json.is_file()
