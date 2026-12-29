"""仅用于本地采集任务。逐跳检查公开地址，不继承代理、认证或站点 Cookie。"""
import ipaddress
import socket
import time
import zlib
from email.utils import parsedate_to_datetime
from fnmatch import fnmatchcase
from urllib.parse import unquote

import httpx

AGENT = "NaiwaArchiveDownloader"
MIB = 1024**2


def limited_body(response, limit):
    # 部分站点忽略 Accept-Encoding。对压缩体和解压后数据分别限长。
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    if encoding not in ("gzip", "identity"):
        raise ValueError("不支持的压缩格式")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip" else None
    data = bytearray()
    received = 0
    chunks = response.iter_raw(65536) if decoder else response.iter_bytes(65536)
    for chunk in chunks:
        received += len(chunk)
        if received > limit:
            raise ValueError("超过下载大小限制")
        if decoder:
            try:
                chunk = decoder.decompress(chunk, limit + 1 - len(data))
            except zlib.error as exc:
                raise ValueError("压缩响应损坏") from exc
        data.extend(chunk)
        if len(data) > limit:
            raise ValueError("超过下载大小限制")
    if decoder and (not decoder.eof or decoder.unused_data):
        raise ValueError("压缩响应不完整或含额外数据")
    return bytes(data)


def robots(body):
    # 合并同一爬虫的多个规则组。Python 3.11 的 RobotFileParser 会丢弃第二个通配组。
    groups: dict[str, list[tuple[str, str]]] = {}
    agents: set[str] = set()
    started = False
    for line in body.decode("utf-8-sig", "replace").splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if started:
                agents.clear()
                started = False
            agents.add(value.lower())
        elif key in ("allow", "disallow", "crawl-delay") and agents:
            started = True
            for name in agents:
                groups.setdefault(name, []).append((key, value))
    rules = groups.get(AGENT.lower(), groups.get("*", []))
    delay = 1.0
    paths = []
    for key, value in rules:
        if key == "crawl-delay":
            delay = max(delay, float(value))
        elif value:
            paths.append((unquote(value), key == "allow"))
    return paths, delay


def permitted(paths, target):
    path = unquote(target.raw_path.decode("ascii"))
    matches = []
    for pattern, allow in paths:
        glob = pattern[:-1] if pattern.endswith("$") else pattern + "*"
        if fnmatchcase(path, glob.replace("[", "[[]").replace("?", "[?]")):
            matches.append((len(pattern), allow))
    return max(matches, default=(0, True))[1]


def public_url(url: str) -> httpx.URL:
    if len(url) > 4096 or "\\" in url or any(ord(c) < 32 for c in url):
        raise ValueError("网址无效")
    target = httpx.URL(url)
    if (target.scheme != "https" or not target.host or target.port is not None
            or target.userinfo or "%" in target.host or "." not in target.host):
        raise ValueError("只支持公开 HTTPS 地址")
    return target.copy_with(fragment=None)


def address(host: str) -> str:
    # 连接到刚刚验证的 IP，避免重新解析域名或在不同域名间复用同一条连接。
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(str(row[4][0])) for row in answers]
    for ip in ips:
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified
                or (isinstance(ip, ipaddress.IPv6Address)
                    and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            raise ValueError("跳过非公网地址")
    if not ips:
        raise ValueError("域名没有可用地址")
    return str(min(ips, key=lambda ip: ip.version))


class Web:
    def __init__(self, client: httpx.Client, progress=lambda message="": None, db=None):
        self.client = client
        self.progress = progress
        self.rules: dict[str, tuple[list[tuple[str, bool]], float]] = {}
        self.blocked: set[str] = set()
        self.db = db
        if db is not None:
            self.blocked.update(r[0] for r in db.execute("SELECT host FROM pauses WHERE resume_at>?", (time.time(),)))
        self.last: dict[str, float] = {}

    def _pause(self, host, headers):
        self.blocked.add(host)
        if self.db is None:
            return
        now = int(time.time())
        until = now + 3600
        retry = headers.get("retry-after", "")
        if retry:
            try:
                wait_until = now + int(retry) if retry.isdecimal() else int(parsedate_to_datetime(retry).timestamp())
                until = max(until, wait_until)
            except (TypeError, ValueError, OverflowError, OSError):
                pass
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO pauses VALUES(?,?)", (host, min(until, 2**63 - 1)))

    def _request(self, target, limit, delay, referer=None):
        self.progress()
        host = target.host
        if host in self.blocked:
            raise ValueError("本站已暂停")
        ip = address(host)
        if host in self.last:
            time.sleep(max(0, self.last[host] + delay - time.monotonic()))
        self.last[host] = time.monotonic()
        headers = {"User-Agent": AGENT + "/1.0", "Host": target.raw_host.decode(),
                   "Accept-Encoding": "identity", "Connection": "close"}
        if referer:
            headers["Referer"] = referer
        self.client.cookies.clear()
        with self.client.stream("GET", target.copy_with(host=ip), headers=headers,
                                extensions={"sni_hostname": headers["Host"]},
                                follow_redirects=False) as response:
            if response.status_code in (401, 403, 429):
                self._pause(host, response.headers)
            if response.is_redirect:
                return response.status_code, response.headers.get("location"), b""
            if response.status_code not in (404, 410):
                response.raise_for_status()
            if response.status_code != 200:
                return response.status_code, None, b""
            return 200, None, limited_body(response, limit)

    def _delay(self, target):
        host = target.host
        if host not in self.rules:
            rules_url = target.copy_with(path="/robots.txt", query=None)
            status, _, body = self._request(rules_url, MIB, 1)
            if status not in (200, 404, 410) or b"<html" in body[:1024].lower():
                self.blocked.add(host)
                raise ValueError("无法确认网站抓取规则")
            self.rules[host] = robots(body)
        paths, delay = self.rules[host]
        if not permitted(paths, target):
            raise ValueError("网站不允许采集此路径")
        if delay > 60:
            raise ValueError("站点要求更长的抓取间隔")
        return delay

    def get(self, url, *, image=False, referer=None):
        target = public_url(url)
        for _ in range(5):
            if target.host in self.blocked:
                raise ValueError("本站已暂停")
            status, location, body = self._request(target, (25 if image else 5) * MIB,
                                                  self._delay(target), referer)
            if status == 200:
                return str(target), body
            if not location:
                raise ValueError(f"站点返回 {status}")
            target = public_url(str(target.join(location)))
            referer = None
        raise ValueError("重定向次数过多")
