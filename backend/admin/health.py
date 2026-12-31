"""只读检查后台可直接观察的状态，不把队列为空当作发布器在线。"""
import os
from pathlib import Path
from shutil import disk_usage
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.services.duplicates import configured_adapter


class Check(BaseModel):
    name: str
    state: Literal["ok", "slow", "down", "skip"]
    detail: str
    ms: float | None = None


def database_checks(engine: Engine, cloud: bool) -> list[Check]:
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "postgresql":
                conn.exec_driver_sql("SET LOCAL statement_timeout = '3000ms'")
            conn.exec_driver_sql("SELECT id FROM memes LIMIT 1").first()
            version = "SQLite"
            if engine.dialect.name == "postgresql":
                try:
                    version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
                except SQLAlchemyError:
                    # 运行账号可能只获授权读取业务表。
                    version = "版本不可读"
    except SQLAlchemyError:
        return [Check(name="数据库", state="down", detail="无法读取图库，请检查连接和权限")]

    results = [Check(name="数据库", state="ok", detail=f"图库可读 · {version}")]
    if cloud:
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SET LOCAL statement_timeout = '3000ms'")
                count, overdue = conn.exec_driver_sql(
                    "SELECT count(*), count(*) FILTER (WHERE queued_at < now() - interval '15 minutes') "
                    "FROM naiwa_ops.publish"
                ).one()
            if overdue:
                results.append(Check(name="发布队列", state="slow", detail=f"{count} 项待处理，{overdue} 项超过 15 分钟"))
            else:
                results.append(Check(name="发布队列", state="ok", detail=f"{count} 项待处理 · 未检查进程心跳"))
        except SQLAlchemyError:
            results.append(Check(name="发布队列", state="skip", detail="无法读取队列，请核对表和只读权限"))
    return results


def local_checks(root: Path, inbox: Path, model_files: tuple[Path, ...]) -> list[Check]:
    results = []
    for label, directory in (("图库存储", root), ("收件箱", inbox)):
        try:
            with os.scandir(directory) as entries:
                next(entries, None)
            free = disk_usage(directory).free
            detail = f"可读 · 可用 {free / 1024**3:.1f} GiB"
            results.append(Check(name=label, state="ok" if free >= 1024**3 else "slow", detail=detail))
        except OSError:
            results.append(Check(name=label, state="down", detail="目录不存在或无法读取"))
    if not model_files:
        results.append(Check(name="审核模型", state="skip", detail="云端不运行审核模型，仍可人工审核"))
    elif all(path.is_file() for path in model_files):
        results.append(Check(name="审核模型", state="ok", detail="模型文件齐全 · 未执行推理"))
    else:
        results.append(Check(name="审核模型", state="skip", detail="模型文件不全，仍可人工审核"))
    try:
        configured_adapter(False)
    except (ValueError, OSError, RuntimeError):
        results.append(Check(name="查重模型", state="skip", detail="未配置或找不到运行文件"))
    else:
        results.append(Check(name="查重模型", state="ok", detail="运行文件已配置 · 未执行推理"))
    return results
