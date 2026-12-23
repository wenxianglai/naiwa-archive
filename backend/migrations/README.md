# Alembic

从 `backend/` 运行 `python -m alembic upgrade head`。默认 SQLite 文件在 `storage/archive.sqlite3`，可通过 `NAIWA_STORAGE` 指向其他 archive。见 [Phase 1](../../docs/IMPORT.md)。

修改 SQLAlchemy model 后，可用 `python -m alembic revision --autogenerate -m "description"` 生成 migration 草稿，检查后再执行。用 `python -m alembic check` 检查 schema drift。迁移只操作 database，不同步图片。降级至 base 会删除全部档案记录，切勿对实际图库执行。
