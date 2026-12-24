# Alembic

在 `backend/` 运行 `python -m alembic upgrade head`。连接项目根目录 `.env` 配置的 PostgreSQL。参见 [PostgreSQL 指南](../../docs/POSTGRES.md)。

`postgresql/` 自 `pg_0001` 开始独立的 PostgreSQL migration history。旧 SQLite revisions 保存在 `versions/` 供回顾，当前 alembic.ini 只加载 `postgresql/`。此操作不会读取或转换旧图片和 SQLite 文件。

模型变更后，在本机开发库上运行 `python -m alembic revision --autogenerate -m "描述"`，审阅生成的 upgrade 和 downgrade，先在独立测试库验证，再执行 upgrade。不要对有数据的库试跑 downgrade。用 `python -m alembic check` 检查 schema 和 SQLAlchemy models 是否一致。
