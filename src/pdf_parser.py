# -*- coding: utf-8 -*-
"""PDF 文本提取模块（仅做提取，不开发网页，不生成任何规则）。

使用 PyMuPDF(fitz) 逐页提取文本，保留页码，记录每页字符数并识别
扫描件 / 图片型页面 / 文字异常。每页文本单独保存，不跨页混合。

运行：
    python src/pdf_parser.py
或：
    python src/pdf_parser.py --pdf data/raw/推免细则.pdf
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# PyMuPDF 新版本推荐 import pymupdf；用别名 fitz 保持常见写法兼容
try:
    import pymupdf as fitz
except ImportError:  # 旧版本 PyMuPDF 只有 fitz 模块
    import fitz  # type: ignore[no-redef]

# 低于该字符数视为「文字极少，提取可能不完整」
MIN_TEXT_CHARS = 20

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PDF = PROJECT_ROOT / "data" / "raw" / "推免细则.pdf"
DEFAULT_TEXT_OUT = PROJECT_ROOT / "data" / "processed" / "extracted_text.txt"
DEFAULT_JSON_OUT = PROJECT_ROOT / "data" / "processed" / "extracted_text.json"

TABLE_NOTE = (
    "表格提取说明：本模块仅使用 PDF 的纯文本层逐页抽取文字，"
    "不重建表格结构；表格单元格的跨页合并、列对齐和换行关系可能丢失，"
    "涉及表格内容的加分规则必须人工核对原文，不得据此直接生成规则。"
)


@dataclass
class PageExtraction:
    """单页提取结果。一页一个对象，页码从 1 开始。"""

    page_number: int
    text: str
    char_count: int
    has_text: bool
    image_count: int
    is_probably_scanned: bool
    has_table: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "char_count": self.char_count,
            "has_text": self.has_text,
            "image_count": self.image_count,
            "is_probably_scanned": self.is_probably_scanned,
            "has_table": self.has_table,
            "warnings": list(self.warnings),
            "text": self.text,
        }


def _looks_like_table(text: str) -> bool:
    """纯文本层面的表格线索：多空格对齐、制表符或竖线分隔符。"""
    for line in text.splitlines():
        if "\t" in line or "|" in line:
            return True
        # 一行里出现两处以上连续空格，通常是 PDF 表格的列对齐残留
        parts = [p for p in line.split("  ") if p]
        if len(parts) >= 3 and len(line.strip()) >= 8:
            return True
    return False


def _detect_table(page: fitz.Page, text: str) -> bool:
    """优先用 PyMuPDF 的表格识别，不可用时退化为文本线索判断。"""
    finder = getattr(page, "find_tables", None)
    if callable(finder):
        try:
            return len(finder().tables) > 0
        except Exception:
            pass
    return _looks_like_table(text)


def extract_pages(pdf_path: Path | str) -> list[PageExtraction]:
    """逐页提取文本。返回按页码升序排列的结果，绝不合并不同页。"""
    path = Path(pdf_path)
    if not path.is_file():
        raise FileNotFoundError(f"PDF 文件不存在：{path}")
    if path.suffix.lower() != ".pdf":
        raise ValueError(f"文件不是 PDF：{path}")

    pages: list[PageExtraction] = []

    # fitz 支持上下文管理器，关闭时释放文件句柄
    with fitz.open(path) as doc:
        total = doc.page_count
        if total <= 0:
            raise ValueError(f"PDF 没有可读取的页面：{path}")

        for index, page in enumerate(doc, start=1):
            # sort=True 尽量按阅读顺序排列，避免栏位错乱
            raw_text = page.get_text("text", sort=True) or ""
            text = raw_text.rstrip()
            char_count = len(text.strip())
            has_text = char_count > 0
            image_count = len(page.get_images(full=True))
            is_scanned = (not has_text) and image_count > 0
            has_table = _detect_table(page, text) if has_text else False

            warnings: list[str] = []
            if not has_text:
                if image_count > 0:
                    warnings.append("未提取到文字，且页面含图片：疑似扫描件 / 图片型页面")
                else:
                    warnings.append("未提取到文字，且未发现图片：文本提取异常，请人工检查")
            elif char_count < MIN_TEXT_CHARS:
                warnings.append(
                    f"仅提取到 {char_count} 个字符（阈值 {MIN_TEXT_CHARS}）：文字过少，提取可能不完整"
                )
            if has_table:
                warnings.append("检测到表格：纯文本提取不保留表格结构，请人工核对原文")

            pages.append(
                PageExtraction(
                    page_number=index,
                    text=text,
                    char_count=char_count,
                    has_text=has_text,
                    image_count=image_count,
                    is_probably_scanned=is_scanned,
                    has_table=has_table,
                    warnings=warnings,
                )
            )

    return pages


def build_report(pdf_path: Path | str, pages: list[PageExtraction]) -> dict[str, Any]:
    """汇总质检信息；不添加原文中不存在的任何规则内容。"""
    total = len(pages)
    empty_pages = [p.page_number for p in pages if not p.has_text]
    scanned_pages = [p.page_number for p in pages if p.is_probably_scanned]
    low_text_pages = [
        p.page_number for p in pages if p.has_text and p.char_count < MIN_TEXT_CHARS
    ]
    table_pages = [p.page_number for p in pages if p.has_table]

    return {
        "source": str(Path(pdf_path)),
        "total_pages": total,
        "pages": [p.to_dict() for p in pages],
        "summary": {
            "pages_with_text": total - len(empty_pages),
            "empty_pages": empty_pages,
            "probably_scanned_pages": scanned_pages,
            "low_text_pages": low_text_pages,
            "table_pages": table_pages,
            "total_characters": sum(p.char_count for p in pages),
            "all_pages_have_text": len(empty_pages) == 0,
            "extraction_status": "ok" if len(empty_pages) == 0 else "needs_review",
        },
        "table_extraction_note": TABLE_NOTE,
    }


def write_text_report(pages: list[PageExtraction], output_path: Path | str) -> None:
    """按页写入纯文本。每页有独立页眉与元数据，页与页之间不留歧义。"""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    blocks: list[str] = []
    for p in pages:
        header = f"===== 第 {p.page_number} 页 ====="
        meta = (
            f"字符数: {p.char_count} | 提取到文字: {'是' if p.has_text else '否'} | "
            f"图片数: {p.image_count} | 疑似扫描件: {'是' if p.is_probably_scanned else '否'}"
        )
        lines = [header, meta]
        if p.warnings:
            lines.append("警告: " + "；".join(p.warnings))
        lines.append("")  # 元数据与正文之间空一行
        lines.append(p.text if p.text else "（本页未提取到文字）")
        blocks.append("\n".join(lines))

    out.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def write_json_report(report: dict[str, Any], output_path: Path | str) -> None:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def run(
    pdf_path: Path | str | None = None,
    text_out: Path | str | None = None,
    json_out: Path | str | None = None,
) -> dict[str, Any]:
    """主流程：读取 -> 逐页提取 -> 写 txt 与 json -> 返回质检报告。"""
    pdf = Path(pdf_path) if pdf_path else DEFAULT_PDF
    txt = Path(text_out) if text_out else DEFAULT_TEXT_OUT
    js = Path(json_out) if json_out else DEFAULT_JSON_OUT

    pages = extract_pages(pdf)
    report = build_report(pdf, pages)
    write_text_report(pages, txt)
    write_json_report(report, js)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="逐页提取推免细则 PDF 文本")
    parser.add_argument("--pdf", default=str(DEFAULT_PDF), help="PDF 路径")
    parser.add_argument("--text-out", default=str(DEFAULT_TEXT_OUT), help="文本输出路径")
    parser.add_argument("--json-out", default=str(DEFAULT_JSON_OUT), help="JSON 输出路径")
    args = parser.parse_args()

    report = run(args.pdf, args.text_out, args.json_out)
    s = report["summary"]
    print(f"PDF: {report['source']}")
    print(f"总页数: {report['total_pages']}；提取到文字: {s['pages_with_text']}")
    print(f"每页字符数: {[p['char_count'] for p in report['pages']]}")
    print(f"空白 / 疑似扫描页: {s['empty_pages']} / {s['probably_scanned_pages']}")
    print(f"文字过少页: {s['low_text_pages']}")
    print(f"含表格页: {s['table_pages']}")
    print(TABLE_NOTE)
    print(f"已写入: {args.text_out}")
    print(f"已写入: {args.json_out}")


if __name__ == "__main__":
    main()
