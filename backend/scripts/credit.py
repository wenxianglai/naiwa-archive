"""核对投稿来源后，由本机管理员登记已收录图片的投稿人。"""
import argparse

from sqlalchemy.orm import Session

from app.database import check_schema, database
from app.models import ArchiveItem
from app.services.accounts import get_user
from app.services.ingest import lock_writes


def credit(db: Session, picture: int, user_id: int | None) -> None:
    lock_writes(db)
    item = db.get(ArchiveItem, picture)
    if not item or item.deleted_at is not None or item.merged_into_id is not None:
        raise ValueError("请使用当前可见的收录编号")
    if user_id is not None:
        if not get_user(db, user_id):
            raise ValueError("用户不存在或已注销")
        if item.contributor_id not in (None, user_id):
            raise ValueError("已有其他投稿人，请先核实并移除原归属")
    item.contributor_id = user_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("picture", type=int, help="收录编号")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--user", type=int, help="投稿人数字编号")
    group.add_argument("--clear", action="store_true", help="移除归属")
    args = parser.parse_args()
    engine = database()
    try:
        check_schema(engine)
        with Session(engine) as db, db.begin():
            credit(db, args.picture, args.user)
        print("已更新投稿归属")
    except ValueError as exc:
        parser.error(str(exc))
    finally:
        engine.dispose()
