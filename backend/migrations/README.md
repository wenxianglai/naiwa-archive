# Alembic

在 `backend/` 运行 `python -m alembic upgrade head`。连接项目根目录 `.env` 配置的 PostgreSQL。参见 [PostgreSQL 指南](../../docs/POSTGRES.md)。

[![Alembic 检查 PostgreSQL 连接，拿到迁移锁后按版本顺序执行尚未应用的迁移。其他类型的数据库会被拒绝。](../../docs/diagrams/migrations.svg)](../../docs/diagrams/migrations.svg)

同时启动 API 和本机后台时，两个任务都可能请求升级。先拿到迁移锁的任务先执行，另一个等待。轮到第二个任务时，如果数据库已经是最新版本，就没有脚本需要重复执行。

`postgresql/` 自 `pg_0001` 开始独立的 PostgreSQL migration history。旧 SQLite revisions 保存在 `versions/` 供回顾，当前 alembic.ini 只加载 `postgresql/`。此操作不会读取或转换旧图片和 SQLite 文件。

模型变更后，在本机开发库上运行 `python -m alembic revision --autogenerate -m "描述"`，审阅生成的 upgrade 和 downgrade，先在独立测试库验证，再执行 upgrade。不要对有数据的库试跑 downgrade。用 `python -m alembic check` 检查 schema 和 SQLAlchemy models 是否一致。
