#!/bin/sh
set -eu
test "$NAIWA_STORAGE" = /data/gallery
test ! -L "$NAIWA_STORAGE"
if [ "$(id -u)" = 0 ]; then
    install -d -m 0700 -o 65534 -g 65534 "$NAIWA_STORAGE"
    exec setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs python -m supervise
fi
test -w "$NAIWA_STORAGE"
exec python -m supervise
