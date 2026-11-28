# 西财推免加分追踪看板

> 课程选题项目
> 选题论证见 [`topic.md`](./topic.md)，阶段说明见 [`初步成果说明.md`](./初步成果说明.md)
> 全面测试结果见 [`TEST_REPORT.md`](./TEST_REPORT.md)

**一句话**：给准备推免的同学一个网页看板——把会计学院细则变成可勾选的加分项，
算清综合能力加分与综合测评成绩，管住个人成果和活动截止日，再用 RAG 回答
「XX 比赛加几分 / 我够不够资格」，答案只依据本院细则并附原文页码。

---

## 四个模块

| 模块 | 能做什么 |
|---|---|
| ① 个人推免进度 | 综合能力加分 / 科研创新能力 / 素质能力 / 综合测评成绩；资格条件逐项检查（符合 / 不符合 / 待审核）；进度仪表盘与分项加分图 |
| ② 加分项目管理 | 新增 / 修改 / 删除个人成果；状态「已获得 / 进行中 / 待审核」；**进行中与未审核成果不计分**；材料说明仅本人可见 |
| ③ 活动时间轴 | 手动维护活动、报名状态与截止日；Plotly 时间轴，自动标出可报名 / 14 天内截止 / 已报名 / 已截止 |
| ④ AI 智能助手 | 调用 `src/rag.py` 的混合检索 + 大模型，固定五段式回答，并展示命中的细则原文与页码 |

分数不是简单相加。计分全部复用 `src/calculator.py`：

- 每类只能申请一项 → 同类取最高，并提示"暂定，需学院确认"；
- 科研创新 ≤ 60 分、素质能力 ≤ 40 分；
- 校级/院级奖励：科研 ≤ 9 分、素质 ≤ 6 分；
- 综合测评成绩 = 学业成绩 × 70% + 综合能力加分 × 30%；
- 资格检查与综合测评**严格分离**：加分再高也不能替代基本资格。

---

## 运行（本地）

```bash
cd topic
python -m venv .venv
.\.venv\Scripts\activate          # Windows
pip install -r requirements-dev.txt

copy .env.example .env            # 按需填入 DEEPSEEK_API_KEY
streamlit run app.py
```

浏览器打开 `http://localhost:8501`，首次输入 **学号 + 昵称 + 访问密码（≥4 位）** 即注册；
之后凭同一密码进入。侧栏可退出、切换账号。

**环境变量**（详见 `.env.example` / `config.py`）：

| 变量 | 必填 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 否 | 不配 → AI 用离线拼装，不中断 |
| `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` | 否 | 默认官方 DeepSeek |
| `HF_ENDPOINT` / `BGE_MODEL_NAME` | 否 | 国内镜像与 BGE 模型名 |
| `DISABLE_SEMANTIC` | 否 | `1` = 只用 BM25，省内存 |
| `APP_DB_PATH` | 否 | SQLite 路径 |

## 规则来源与复现

两套规则均以 **会计学院2025级推免细则修订草案** 为基准。项目根目录草案 PDF 与 `data/raw/推免细则.pdf` 字节一致。草案第 2 页的成绩门槛为 **75 分**。两套规则的字段、粒度及编号分别维护。

| 产物 | 生成器与原始文件 | 生成日期与审核状态 |
|---|---|---|
| `data/rules.csv`（60 条） | `build_rules.py` 将草案正文第五条及第 10–12 页附表整理成常量，以根目录同名 Markdown 转录作校验。 | 2026-11-25（现存产物的文件时间）。已做结构与数值校验，表内无逐条审核状态。 |
| `data/processed/rules.csv` 和 `rules.json`（112 条） | `src/build_rules_db.py` 写出已编码的规则，依据 `data/raw/推免细则.pdf` 第 10–12 页附表。 | 2026-11-25（现存产物的文件时间）。结构校验通过，7 条规则待人工复核，另有 2 项原文或外部来源问题。 |

两套产物都在 Git 提交 `1cb1650` 首次入库。现存产物的历史生成环境没有单独保存运行日志，表中的日期由文件时间与提交记录佐证。

从项目根目录运行。开发依赖见 `requirements-dev.txt`，它包含运行依赖里的 pandas，以及 PDF 核对用的 PyMuPDF、pypdf 和测试用的 pytest。

```powershell
python -m pip install -r requirements-dev.txt

# 逐页提取草案 PDF，输出文本和 JSON
python src/pdf_parser.py --pdf "data/raw/推免细则.pdf"

# 写出 112 条已编码规则并校验
python src/build_rules_db.py
python src/validate_rules.py
```

`--pdf` 属于 `pdf_parser.py`。该脚本还支持 `--text-out` 和 `--json-out` 指定输出。生成器读取的是脚本维护的规则常量，换 PDF 后须重新核对并维护常量。校验器会生成 `validation_report.md` 与 `needs_review.csv`。

如需单独复现旧版 60 条、政策条款及问答评测数据，执行：

```powershell
python build_rules.py
```

这些命令会覆盖对应的数据产物。要做一致性核验，可先在临时项目副本中运行，再对比输出。数据库文件无需纳入副本。


---

## 线上部署（Streamlit Cloud）

完整步骤、密钥配置、故障速查见 **[`DEPLOY.md`](./DEPLOY.md)**。摘要：

1. 推送仓库（确认无 `.env` / `data/app.db`）
2. <https://share.streamlit.io/> → New app → Main file = `app.py`
3. Settings → Secrets 写入 `DEEPSEEK_API_KEY` 等（TOML）
4. 等待构建；若 torch/BGE 装不上，Secrets 设 `DISABLE_SEMANTIC = "1"`

线上依赖用 `requirements.txt`；本地开发用 `requirements-dev.txt`。

---

## 数据与隐私

- 用户数据存放在 `data/app.db`（SQLite），已加入 `.gitignore`；
- 所有读写都带 `student_id` 条件，包括按主键更新/删除（`WHERE id = ? AND student_id = ?`），
  避免"猜到 id 就能改别人数据"；登录需要口令（PBKDF2 加盐哈希），不同学号互不可见；
- 证明材料只保存**文字说明 / 文件名**，不存文件本体；列表中只显示"已登记（仅本人可见）"，
  不对外展示，也不会进入 AI 问答上下文；
- API Key **只**来自环境变量 / `.env` / Streamlit Secrets，代码与仓库中无真实 Key；
- 扫码/借手机给同学演示时，请先退出登录。

> 这是课程项目：口令只用于本机数据隔离，不是校园统一身份认证；请勿使用常用密码。

### SQLite 持久化限制（云端）

Streamlit Community Cloud **重启/休眠后本地文件可能清空**，`app.db` 不适合当长期多人生产库。
云端适合演示；个人长期数据请在本地跑，或自行改接托管数据库（见 `DEPLOY.md` 第 4 节）。

---

## 目录结构

```
topic/   （产品结构名 recommendation-tracker）
├── app.py                     Streamlit 主程序（四个模块）
├── config.py                  环境变量 / Secrets 统一入口
├── requirements.txt           线上运行依赖
├── requirements-dev.txt       本地开发 + 测试 + PDF 解析
├── DEPLOY.md                  Streamlit Cloud 部署全流程
├── .env.example               Key 配置模板（复制为 .env，勿提交）
├── src/
│   ├── calculator.py          计分引擎
│   ├── progress.py            DB → calculator 映射
│   ├── db.py                  SQLite（按学号隔离）
│   ├── rag.py / retrieval.py  混合检索 + RAG
│   ├── pdf_parser.py          PDF 逐页抽取 TXT 与 JSON
│   └── build_rules_db.py      已核对规则 → rules.csv 与 rules.json
├── data/
│   ├── raw/推免细则.pdf
│   ├── processed/rules.csv|json
│   └── app.db                 运行时生成，已 gitignore
└── tests/
```

---

## 复用关系（不重复写计算）

```
app.py
 ├─ src/progress.py ──► src/db.py（取该用户的成果与档案）
 │                 └─► src/calculator.py（计分 + 资格检查）
 └─ src/rag.py ──────► src/retrieval.py（BM25 + BGE + RRF）
```

页面只负责展示与录入。新增一条成果时，app 只写 SQLite；
首页每次重新调用 `compute_progress()`，由 calculator 决定它计不计分、计几分。

---

## 测试

```bash
pytest tests/ -q          # 全量
pytest tests/test_app.py -v
```

当前结果：**105 passed, 1 skipped**（跳过的是需要真实 Key 的在线 LLM 冒烟测试）。

| 关键用例 | 期望 |
|---|---|
| 新增"进行中"成果 | 综合能力加分不变，列表标"不计分" |
| 已获得但未过学院审核 / 无材料 | 按待审核，0 分 |
| 同类两项（德勤 8 分 + 智慧财经 4 分） | 只计 8 分，提示同类冲突 |
| 学业 88 + 加分 12 | 综合测评 65.20 |
| 用户 B 访问用户 A 的成果 | 读不到、改不了、删不掉 |
| 问"校级院级上限" | 五段式回答 + 原文与页码 |
| 问"食堂几点开门" | 直接拒答，不调用模型 |

---

## 已知限制

1. 只覆盖会计学院 2025 级细则；换学院需核对原文并维护适用的规则集。
2. 活动日期以学院通知为准，页面只做提醒，不代报名。
3. 校园网/离线首次使用语义检索时，需下载一次 BGE 模型（约 100 MB）。
4. 口令是本地演示级认证，不替代学校统一身份认证。
5. 综合测评成绩只用于排序，最终资格以学院工作小组审核为准。



