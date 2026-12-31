#!/bin/sh
# Start a private cluster for one rehearsal. Keep its reports after shutdown.
set -eu
umask 077
if [ -n "${PGHOSTADDR:-}${PGSERVICE:-}" ] || [ "${NAIWA_PRODUCTION:-}" = 1 ]; then
  echo '请在本机开发环境运行，勿设置 PGHOSTADDR、PGSERVICE 或 Production。' >&2
  exit 1
fi
if [ -x /Library/PostgreSQL/18/bin/initdb ]; then
  bin=/Library/PostgreSQL/18/bin
else
  bin=$(pg_config --bindir)
fi
base=$(cd /tmp && pwd -P)
work=$(mktemp -d "$base/naiwa-c2.XXXXXXXX")
echo "本地演练目录 $work"
"$bin/initdb" -D "$work/cluster" -U fixture --locale=C --encoding=UTF8 \
  --auth-local=trust --auth-host=reject >"$work/init.log"
"$bin/pg_ctl" -D "$work/cluster" -w -l "$work/postgres.log" \
  -o "-c listen_addresses='' -c unix_socket_directories='$work' -p 55519" start
trap '"$bin/pg_ctl" -D "$work/cluster" -m fast -w stop' EXIT
"$bin/createdb" -h "$work" -p 55519 -U fixture naiwa_migration_test
(
  cd backend
  ../.venv/bin/python - "$work" <<'PY'
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from scripts.migration_import import sandbox

with sandbox(Path(sys.argv[1])) as engine, engine.connect() as connection:
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
PY
)
echo "在第二个 Terminal 运行以下命令指定演练目录"
echo "work='$work'"
echo "完成后在此按 Enter 停止测试实例。临时目录保留，系统可能定期清理。"
read -r answer || true
