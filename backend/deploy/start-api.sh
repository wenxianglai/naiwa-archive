#!/bin/sh
set -eu

# Railway 新卷归 root。只初始化用户头像目录，不递归修改媒体或模型权限。
if [ "$(id -u)" = 0 ]; then
    [ "${NAIWA_STORAGE}" = /data ]
    [ ! -L /data/user_avatars ]
    mkdir -p /data/user_avatars
    chown -h 65534:65534 /data/user_avatars
    # libpq 按 HOME 查找客户端证书。降权后不能继续访问 /root。
    export HOME=/srv/backend
    exec setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs sh "$0"
fi

mkdir -p "$NAIWA_STORAGE/user_avatars"
test -w "$NAIWA_STORAGE/user_avatars"
exec python -m uvicorn app.production:create_production --factory \
    --host 0.0.0.0 --port "${PORT:-8000}" --workers 1 --no-proxy-headers --no-access-log \
    --timeout-keep-alive 5 --timeout-graceful-shutdown 20 --limit-concurrency 64
