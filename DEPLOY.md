# Streamlit 课程展示部署

应用入口为 `app.py`，渲染首页和六个功能模块。用 `requirements.txt` 安装运行依赖，Streamlit 1.67 及以上，Neon 使用 Psycopg。独立测试环境可安装 `requirements-dev.txt`。

## 候选包

按 `docs/release-file-manifest.txt` 的精确路径审查候选包。数据中心依赖四份汇总 CSV，政策中心依赖政策索引、项目族目录及既有规则。原始答卷、个体调查数据、正式数据库、数据库备份与本机凭据留在本地。

## 后端配置

本地 SQLite 使用独立的 `APP_DB_PATH` 并确保 `DATABASE_URL` 为空。本地 Neon 测试连接只放在 Git 忽略的 `.env`。当前测试目标对应 Round 1B 项目，发布审批应单独确认线上授权目标和账号。

Cloud 的应用设置以顶层 Secrets 键 `DATABASE_URL` 注入获准的 PostgreSQL 连接串，保留提供方的 TLS 参数。可选的 `DEEPSEEK_API_KEY` 也放在 Secrets。机器资源有限时可设 `DISABLE_SEMANTIC=1` 使用 BM25。配置缺失时应用会落入 SQLite。上线前核查后端标签，避免把回退模式当成云端持久化。

PostgreSQL 首次连接会在事务中幂等建表。登录流程可能创建账号、档案及活动示例。正式库切换前先在独立目标验收账号隔离、归档恢复、持久化及回滚。

本文件描述拟发布配置。现网部署分支、入口及数据库目标须经管理界面核对后方可发布。
