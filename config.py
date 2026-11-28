# -*- coding: utf-8 -*-
"""集中读取环境变量与路径配置。

用法：
    import config
    config.load()                 # app 启动时调用一次
    config.DEEPSEEK_API_KEY       # 读取（可能为空）

密钥只来自环境变量 / .env / Streamlit Secrets，不写死在代码里。
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ── 路径 ──────────────────────────────────────────────────────
DATA_DIR = ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
RAW_DIR = DATA_DIR / "raw"
RULES_JSON = PROCESSED_DIR / "rules.json"
RULES_CSV = PROCESSED_DIR / "rules.csv"
POLICY_TXT = PROCESSED_DIR / "extracted_text.txt"
ACTIVITIES_CSV = DATA_DIR / "activities.csv"
DEFAULT_DB_PATH = DATA_DIR / "app.db"

# ── 运行时变量（load() 之后才可靠） ────────────────────────────
DEEPSEEK_API_KEY: str = ""
DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
DEEPSEEK_MODEL: str = "deepseek-chat"
BGE_MODEL_NAME: str = "BAAI/bge-small-zh-v1.5"
HF_ENDPOINT: str = ""
APP_DB_PATH: str = str(DEFAULT_DB_PATH)
DISABLE_SEMANTIC: bool = False

_LOADED = False


def _from_streamlit_secrets() -> None:
    """Streamlit Cloud：把 Secrets 同步进 os.environ（不覆盖已有环境变量）。"""
    try:
        import streamlit as st
    except ImportError:
        return
    try:
        secrets = st.secrets
    except Exception:
        return
    for key in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "DEEPSEEK_MODEL",
        "BGE_MODEL_NAME",
        "HF_ENDPOINT",
        "APP_DB_PATH",
        "DATABASE_URL",
        "DISABLE_SEMANTIC",
    ):
        if key in os.environ and (key == "DATABASE_URL" or os.environ[key]):
            continue
        try:
            value = secrets.get(key)  # type: ignore[attr-defined]
        except Exception:
            value = None
        if value:
            os.environ[key] = str(value)


def load(dotenv_path: Path | None = None) -> None:
    """加载 .env →（可选）Streamlit Secrets → 刷新本模块常量。可重复调用。"""
    global DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL
    global BGE_MODEL_NAME, HF_ENDPOINT, APP_DB_PATH, DISABLE_SEMANTIC, _LOADED

    try:
        from dotenv import load_dotenv
    except ImportError:
        load_dotenv = None  # type: ignore[assignment]

    if load_dotenv is not None:
        path = dotenv_path or (ROOT / ".env")
        if path.exists():
            load_dotenv(path, override=False)
        else:
            load_dotenv(override=False)

    _from_streamlit_secrets()

    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
    DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
    DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()
    BGE_MODEL_NAME = os.getenv("BGE_MODEL_NAME", "BAAI/bge-small-zh-v1.5").strip()
    HF_ENDPOINT = os.getenv("HF_ENDPOINT", "").strip()
    APP_DB_PATH = os.getenv("APP_DB_PATH", str(DEFAULT_DB_PATH)).strip()
    DISABLE_SEMANTIC = os.getenv("DISABLE_SEMANTIC", "").strip().lower() in {
        "1", "true", "yes", "on",
    }

    if HF_ENDPOINT and not os.getenv("HF_ENDPOINT"):
        os.environ["HF_ENDPOINT"] = HF_ENDPOINT
    if BGE_MODEL_NAME:
        os.environ.setdefault("BGE_MODEL_NAME", BGE_MODEL_NAME)
    if APP_DB_PATH:
        os.environ.setdefault("APP_DB_PATH", APP_DB_PATH)
    if DISABLE_SEMANTIC:
        os.environ["DISABLE_SEMANTIC"] = "1"

    _LOADED = True


def has_llm_key() -> bool:
    if not _LOADED:
        load()
    return bool(DEEPSEEK_API_KEY)


def summary() -> dict[str, str]:
    """给诊断用：不回传真实 Key。"""
    if not _LOADED:
        load()
    return {
        "DEEPSEEK_API_KEY": "已配置" if DEEPSEEK_API_KEY else "未配置（离线拼装）",
        "DEEPSEEK_BASE_URL": DEEPSEEK_BASE_URL,
        "DEEPSEEK_MODEL": DEEPSEEK_MODEL,
        "BGE_MODEL_NAME": BGE_MODEL_NAME,
        "HF_ENDPOINT": HF_ENDPOINT or "(默认 Hugging Face)",
        "APP_DB_PATH": APP_DB_PATH,
        "DISABLE_SEMANTIC": str(DISABLE_SEMANTIC),
    }
