# 部署指南：西财推免加分追踪看板（recommendation-tracker）

本仓库根目录即应用根目录（历史上叫 `topic/`，产品结构对齐 `recommendation-tracker/`）。
主入口：`app.py`。

---

## 1. 依赖清单（已整理）

| 文件 | 用途 |
|---|---|
| `requirements.txt` | **线上 / Streamlit Cloud**：streamlit、pandas、plotly、jieba、openai、dotenv、sentence-transformers |
| `requirements-dev.txt` | 本地开发：在运行依赖之上加 PyMuPDF、pytest、matplotlib、scikit-learn |

### 模块依赖对照

| 模块 | 运行时依赖 | 说明 |
|---|---|---|
| `app.py` | streamlit, pandas, plotly, config | 四个业务页 |
| `config.py` | python-dotenv（可选 streamlit.secrets） | 环境变量入口 |
| `src/db.py` | 标准库 sqlite3 | 用户数据 |
| `src/calculator.py` / `progress.py` | 标准库 | 计分 |
| `src/retrieval.py` | jieba, numpy, sentence-transformers（惰性） | BM25 必装；BGE 可选 |
| `src/rag.py` | openai（有 Key 时） | 无 Key → 离线拼装 |
| `src/pdf_parser.py` | PyMuPDF | **仅重建规则库**，云端不需要 |
| `tests/*` | pytest | 本地测试 |

未使用、不必装：`faiss-cpu`、`rank-bm25`（BM25 已在 `src/retrieval.py` 自实现）。

---

## 2. 环境变量与 API Key

模板：`.env.example` → 复制为 `.env`（本地）或写入 Streamlit Secrets（云端）。

| 变量 | 必填 | 作用 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 否 | 有则调用 DeepSeek；无则离线拼装 |
| `DEEPSEEK_BASE_URL` | 否 | 默认 `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | 否 | 默认 `deepseek-chat` |
| `HF_ENDPOINT` | 否 | 国内镜像，如 `https://hf-mirror.com` |
| `BGE_MODEL_NAME` | 否 | 默认 `BAAI/bge-small-zh-v1.5` |
| `DISABLE_SEMANTIC` | 否 | `1` = 只用 BM25，跳过 BGE（省内存） |
| `APP_DB_PATH` | 否 | SQLite 路径，默认 `data/app.db` |

`app.py` 启动时调用 `config.load()`：先读 `.env`，再读 Streamlit Secrets，**不覆盖已有环境变量**。

---

## 3. 隐私与密钥检查（部署前必做）

| 检查项 | 现状 | 处理 |
|---|---|---|
| `.env` 真实 Key | 已在 `.gitignore` | 永不 `git add .env` |
| `data/app.db` | 已在 `.gitignore` | 含口令哈希与个人成果，不上传 |
| 代码内硬编码 `sk-…` | 扫描未见真实 Key | README 示例用 `sk-xxx` 占位，可保留 |
| 证明材料 | 只存文字说明，不存文件 | 保持现状 |
| PDF 细则原文 | `data/raw/`、`processed/` 可公开课程用途 | 勿混入私人成绩单 |

部署前本地自检：

```bash
git status
# 确认未出现 .env / data/app.db
git grep -n "sk-" -- "*.py" "*.json" "*.csv" || echo "无疑似 Key"
```

---

## 4. SQLite 在云端的限制（重要）

Streamlit Community Cloud 的容器**文件系统非持久**：

1. **重启 / 休眠 / 重新部署后，`data/app.db` 可能被清空**——用户注册、成果、活动会丢。
2. 多副本之间**不共享**本地 SQLite（免费版通常单实例，但仍不可靠）。
3. 因此云端适合：**演示计分、RAG 问细则、展示示例数据**；不适合作为长期多人生产库。

可选缓解（课程演示级）：

- 每次演示前用侧栏「载入示例成果」；
- 或把 `APP_DB_PATH` 指到你可控的外置存储（需自行改造，本 MVP 未接云数据库）；
- 长期方案：换成 Postgres / Supabase 等托管库（超出本实验范围）。

本地运行无此限制：`data/app.db` 一直留在你的电脑上。

---

## 5. 本地运行

```bash
cd topic          # 或你的 recommendation-tracker 目录
python -m venv .venv
# Windows:
.\.venv\Scripts\activate
pip install -r requirements-dev.txt

copy .env.example .env
# 编辑 .env，按需填入 DEEPSEEK_API_KEY

streamlit run app.py
```

打开 `http://localhost:8501`。首次用「学号 + 昵称 + 密码」注册。

可选测试：

```bash
pytest tests/ -q
```

---

## 6. Streamlit Cloud 部署步骤

### 6.1 推送仓库

确认 `.env`、`data/app.db`、`.venv/` **不在**提交中，然后：

```bash
git add requirements.txt requirements-dev.txt config.py app.py .env.example .gitignore README.md DEPLOY.md src data/processed data/raw data/activities.csv tests
git status   # 再看一眼有没有密钥
git commit -m "准备 Streamlit Cloud 部署"
git push
```

仓库建议 **Public**（Streamlit 免费版读 Private 需额外授权）。

### 6.2 新建应用

1. 打开 <https://share.streamlit.io/> → **Sign in with GitHub**
2. **New app**
3. 填写：
   - **Repository**：`你的用户名/topic`（或改名后的 recommendation-tracker）
   - **Branch**：`main`
   - **Main file path**：`app.py`
   - **App URL**（可选）：如 `chj862-recommendation-tracker`

### 6.3 配置 Secrets

App → **Settings → Secrets**，粘贴（TOML）：

```toml
DEEPSEEK_API_KEY = "你的真实key"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"
HF_ENDPOINT = "https://hf-mirror.com"
BGE_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
# 若构建内存不够或首次拉模型太慢，打开下一行：
# DISABLE_SEMANTIC = "1"
```

保存后点 **Reboot**。

### 6.4 等待构建

首次因 `sentence-transformers`/`torch` 可能要 **数分钟**。若报内存或超时：

1. Secrets 里设 `DISABLE_SEMANTIC = "1"`，只用 BM25；
2. 或临时从 `requirements.txt` 去掉 `sentence-transformers` 再推送。

### 6.5 验收

- 打开公网 URL，能登录并看到四个标签页；
- 未配 Key 时 AI 页提示离线拼装；配 Key 后能归纳回答且带页码；
- **不要**把真实 Key 截进作业/群聊。

---

## 7. 目录对照（产品名 recommendation-tracker）

```
recommendation-tracker/          ← 概念结构
topic/                           ← 本仓库实际目录
├── app.py
├── config.py
├── requirements.txt
├── requirements-dev.txt
├── DEPLOY.md
├── README.md
├── data/
│   ├── raw/推免细则.pdf
│   ├── processed/rules.csv | rules.json
│   └── users/                 ← 预留；真实用户在 SQLite app.db
├── src/
│   ├── pdf_parser.py
│   ├── calculator.py          ← 计分（对应结构中的 calculator）
│   ├── db.py                  ← 对应 database.py
│   ├── retrieval.py
│   ├── rag.py
│   ├── progress.py
│   └── …                      ← rule_extractor / visualization 逻辑已并入
│                                build_rules_db / app 图表
└── tests/
```

---

## 8. 故障速查

| 现象 | 处理 |
|---|---|
| Error installing requirements | 检查是否误把整课 `.venv` freeze 进去；应用本仓库精简版 `requirements.txt` |
| ModuleNotFoundError: sentence_transformers | 云端构建失败或未装；设 `DISABLE_SEMANTIC=1` 或修好依赖 |
| missing apiKey / 无 LLM | 在 Secrets 配 `DEEPSEEK_API_KEY`；不配也能离线答 |
| 重启后用户数据没了 | SQLite 云端不持久，见第 4 节 |
| 首次 AI 很慢 | 在下载 BGE；或关闭语义检索 |
