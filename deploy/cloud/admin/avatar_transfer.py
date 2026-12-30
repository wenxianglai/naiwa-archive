import hashlib
import hmac
import os
import re
import time

import httpx


def fetch(name):
    service = os.environ["AVATAR_API_SERVICE"]
    if not re.fullmatch("[a-z0-9-]+", service):
        raise ValueError("invalid API service")
    stamp = str(int(time.time()))
    path = "/_archive_backup/" + name
    sig = hmac.new(
        os.environ["AVATAR_BACKUP_KEY"].encode(), (stamp + "\n" + path).encode(), hashlib.sha256
    ).hexdigest()
    r = httpx.get(
        "http://" + service + ".railway.internal:8000" + path,
        headers={"X-Timestamp": stamp, "X-Auth": sig},
        trust_env=False,
        follow_redirects=False,
        timeout=12,
    )
    r.raise_for_status()
    return r.content
