"""只发布通过 GitHub Actions 和独立构建验证的主分支。"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from http.client import HTTPException
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE if (BASE / "pack.py").is_file() else BASE.parent))
from pack import package


def configure():
    global ANCHOR, PROJECT, ENV, GH, REMOTE
    ANCHOR = (BASE / "anchor.txt").read_text().strip()
    PROJECT = os.environ["RELEASE_PROJECT_ID"]
    ENV = os.environ["RELEASE_ENVIRONMENT_ID"]
    GH = os.environ["RELEASE_REPOSITORY"]
    if not re.fullmatch("[a-f0-9]{40}", ANCHOR) or not re.fullmatch(
        r"[A-Za-z0-9_-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*", GH
    ):
        raise ValueError("发布基线或仓库名称无效")
    if not TOKEN_ID.fullmatch(PROJECT) or not TOKEN_ID.fullmatch(ENV):
        raise ValueError("项目或环境标识无效")
    REMOTE = "https://github.com/" + GH + ".git"


COMMON = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LC_ALL": "C.UTF-8",
    "CI": "true",
    "GIT_TERMINAL_PROMPT": "0",
    "WRANGLER_SEND_METRICS": "false",
}


def out(msg):
    print(time.strftime("%FT%TZ", time.gmtime()), msg, flush=True)


def run(cwd, *args, isolated=False, extra=None, limit=500):
    opts = {}
    e = COMMON | {"HOME": "/root"}
    if isolated:
        e["HOME"] = str(cwd)
        opts = {"user": 65534, "group": 65534, "extra_groups": []}
    p = subprocess.run(args, cwd=cwd, env=e | (extra or {}), capture_output=True, timeout=limit, **opts)
    if p.returncode != 0:
        raise RuntimeError("failed " + str(args[0]) + " " + str(args[1]) + " code " + str(p.returncode))
    return p.stdout.decode().strip()


def head():
    oid, ref = run(BASE, "git", "ls-remote", "--exit-code", REMOTE, "refs/heads/main").split()
    if ref != "refs/heads/main" or not re.fullmatch("[a-f0-9]{40}", oid):
        raise ValueError("unexpected head")
    return oid


def ci(sha):
    for workflow in ["ci.yml", "python.yml"]:
        url = f"https://api.github.com/repos/{GH}/actions/workflows/{workflow}/runs?branch=main&event=push&head_sha={sha}&per_page=1"
        req = urllib.request.Request(url, headers={"User-Agent": "Naiwa-release"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            records = json.load(resp)["workflow_runs"]
        if not records or records[0]["head_sha"] != sha or records[0]["conclusion"] != "success":
            return False
    return True


def release_label(repo: Path, sha: str) -> str:
    url = f"https://api.github.com/repos/{GH}/commits/{sha}/pulls"
    req = urllib.request.Request(url, headers={"User-Agent": "Naiwa-release"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            for pr in json.load(resp):
                if (
                    pr["merged_at"] and pr["base"]["ref"] == "main"
                    and pr["merge_commit_sha"] == sha and pr["title"]
                ):
                    return f"PR #{pr['number']} {pr['title']}"
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        out("PR lookup unavailable, using commit message")

    message = run(repo, "git", "show", "-s", "--format=%B", sha)
    subject, _, body = message.partition("\n")
    merge = re.fullmatch(r"Merge pull request #(\d+) from .+", subject)
    if merge and body.strip():
        return f"PR #{merge[1]} {body.strip().splitlines()[0]}"
    squash = re.fullmatch(r"(.+) \(#(\d+)\)", subject)
    if squash:
        return f"PR #{squash[2]} {squash[1]}"
    return f"main {subject}"


def deployment_message(label: str, name: str, sha: str) -> str:
    label = re.sub(r"[\s\x00-\x1f\x7f-\x9f]+", " ", label).strip()
    return f"{label} · {name} · {sha[:12]}"


def stamp_admin(folder: Path, sha: str) -> None:
    """Bind a railway up build to the exact checkout verified by build()."""
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("invalid source revision")
    marker = folder / "deploy" / "release-commit.txt"
    with marker.open("x", encoding="ascii", newline="\n") as stream:
        stream.write(sha + "\n")
    marker.chmod(0o444)


class ReviewRequired(RuntimeError):
    """A protected diff needs a reviewed release image, not another build retry."""


def build(root, sha, last):
    repo = root / "source"
    work = root / "work"
    work.mkdir()
    os.chmod(root, 0o711)
    os.chown(work, 65534, 65534)
    run(
        root,
        "git",
        "clone",
        "--no-checkout",
        "--single-branch",
        "--branch",
        "main",
        "--no-tags",
        REMOTE,
        str(repo),
    )

    def git(*args):
        return run(repo, "git", *args)

    if git("rev-parse", "HEAD") != sha:
        raise RuntimeError("main changed")
    git("merge-base", "--is-ancestor", last, sha)
    blocked = git(
        "diff",
        "--name-only",
        ANCHOR,
        sha,
        "--",
        "wrangler.toml",
        "backend/railway*.toml",
        "backend/migrations",
        "deploy",
        "backend/sql",
        "backend/admin/access.py",
        "backend/deploy",
        "backend/Dockerfile.railway",
        "backend/requirements*.txt",
    )
    if blocked:
        raise ReviewRequired("deployment configuration or migration needs review")
    git("checkout", "--detach", sha)
    if git("status", "--porcelain") or git("rev-parse", "HEAD") != sha:
        raise RuntimeError("dirty source")
    for p in repo.rglob("*"):
        if p.is_symlink():
            raise ValueError("symlinks prohibited")
    if (repo / "wrangler.toml").read_bytes() != (BASE / "worker-template.toml").read_bytes():
        raise ValueError("worker config")
    for part in ["frontend", "edge", "backend"]:
        shutil.copytree(repo / part, work / part)
    for p in work.rglob("*"):
        os.chown(p, 65534, 65534)
    api = work / "backend"
    web = work / "frontend"
    out("testing backend")
    run(
        api,
        "python",
        "-m",
        "pytest",
        "-q",
        "tests/test_access.py",
        "tests/test_production.py",
        "tests/test_admin.py",
        isolated=True,
    )
    key = os.environ["VITE_TURNSTILE_SITE_KEY"].strip()
    if not re.fullmatch(r"0x4[\w-]{21}", key):
        raise ValueError("public site key")
    out("building web and portal")
    run(web, "npm", "ci", "--ignore-scripts", "--no-fund", "--no-audit", isolated=True)
    run(web, "node", "--test", "tests/edge.test.mjs", isolated=True)
    for cmd in ("build", "build:admin"):
        run(web, "npm", "run", cmd, isolated=True, extra={"VITE_TURNSTILE_SITE_KEY": key})
    if not any(key in p.read_text() for p in (web / "dist/assets").glob("*.js")):
        raise ValueError("site key not built")
    worker = root / "worker"
    (worker / "frontend").mkdir(parents=True)
    shutil.copyfile(BASE / "worker-template.toml", worker / "wrangler.toml")
    for src, dest in [
        (repo / "edge", worker / "edge"),
        (web / "dist", worker / "frontend/dist"),
        (api / "admin/dist", repo / "backend/admin/dist"),
    ]:
        if src.is_symlink() or any(p.is_symlink() for p in src.rglob("*")):
            raise ValueError("unsafe asset path")
        shutil.copytree(src, dest, dirs_exist_ok=True)
    run(worker, "wrangler", "versions", "upload", "--dry-run", "--keep-vars")
    hashes = {svc: package(repo / "backend", root / svc, svc) for svc in ("api", "publisher", "admin")}
    if git("diff", "--name-only", "HEAD"):
        raise RuntimeError("tracked source changed during build")
    # Preserve the content digest for unchanged services. The marker identifies
    # the commit that built a deployed Admin, not the latest unrelated main change.
    stamp_admin(root / "admin", sha)
    out("verified " + " ".join(k + "=" + v[:12] for k, v in hashes.items()))
    return hashes


def test():
    sha = head()
    out("checking " + sha)
    if not ci(sha):
        raise RuntimeError("missing CI")
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp), sha, ANCHOR)


TOKEN_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def railway(svc, *args, **kw):
    return run(
        BASE,
        "railway",
        *args,
        "--project",
        PROJECT,
        "--environment",
        ENV,
        "--service",
        svc,
        "--json",
        extra={"RAILWAY_TOKEN": os.environ["DEPLOY_PROJECT_TOKEN"]},
        **kw,
    )


def rows(svc):
    return json.loads(railway(svc, "deployment", "list", "--limit", "6"))


def remember(data):
    value = json.dumps(data, separators=(",", ":"))
    railway(
        os.environ["RAILWAY_SERVICE_ID"], "variable", "set", "DEPLOY_STATE=" + value, "--skip-deploys"
    )


def origin(name):
    value = os.environ[name].rstrip("/")
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+", value):
        raise ValueError("仅支持 HTTPS 域名")
    return value


def healthy():
    import httpx

    api = origin("RELEASE_API_ORIGIN")
    access = origin("RELEASE_ACCESS_ORIGIN")
    for url, code in [
        (api + "/readyz", 200),
        (api + "/api/v1/memes", 403),
        (origin("RELEASE_SITE_ORIGIN") + "/api/v1/memes?limit=1", 200),
        (origin("RELEASE_ADMIN_ORIGIN") + "/", 302),
    ]:
        for _ in range(5):
            try:
                r = httpx.get(url, timeout=12, follow_redirects=False)
                if r.status_code == code:
                    if code == 302 and not r.headers.get("location", "").startswith(access + "/"):
                        raise RuntimeError("unexpected Access redirect")
                    break
            except httpx.HTTPError:
                pass
            time.sleep(5)
        else:
            raise RuntimeError("endpoint verification failed")


def service(name, folder, message):
    start = {d["id"] for d in rows(name)}
    result = railway(
        name,
        "up",
        str(folder),
        "--path-as-root",
        "--no-gitignore",
        "--detach",
        "--message",
        message,
    )
    ids = set(TOKEN_ID.findall(result)) - start
    for _ in range(105):
        time.sleep(10)
        for row in rows(name):
            if row["id"] not in ids:
                continue
            if row["status"] == "SUCCESS":
                out(name + " ready " + row["id"])
                return row["id"]
            if row["status"] in ("FAILED", "CANCELED", "REMOVED", "CRASHED", "SKIPPED"):
                raise RuntimeError(name + " failed")
    raise RuntimeError(name + " timeout")


def worker(folder, sha):
    config = {
        "CLOUDFLARE_ACCOUNT_ID": os.environ["CF_ACCOUNT"],
        "CLOUDFLARE_API_TOKEN": os.environ["CF_WORKER_TOKEN"],
    }
    output = run(
        folder,
        "wrangler",
        "versions",
        "upload",
        "--keep-vars",
        "--message",
        "Naiwa " + sha[:12],
        extra=config,
    )
    identifiers = {
        m for line in output.splitlines() if "version id" in line.lower() for m in TOKEN_ID.findall(line)
    }
    if len(identifiers) != 1:
        raise RuntimeError("unexpected Worker version")
    version = identifiers.pop()
    run(folder, "wrangler", "versions", "deploy", version + "@100%", "--yes", extra=config)
    out("Worker ready " + version)
    return version


def update(state):
    sha = head()
    if sha == state["sha"] and not state.get("initial_release"):
        out("main unchanged " + sha[:12])
        return
    if state.get("pending") == sha and "review_anchor" in state and state["review_anchor"] == ANCHOR:
        out(f"waiting for deployment review {sha[:12]} (baseline {ANCHOR[:12]})")
        return
    if state.get("pending") == sha and state.get("tries", 0) >= 3:
        out("needs review after 3 attempts " + sha[:12])
        return
    if not ci(sha):
        out("awaiting CI " + sha[:12])
        return
    if state.get("pending") != sha:
        state.update(pending=sha, tries=0)
    state.pop("review_anchor", None)
    state["tries"] += 1
    remember(state)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        try:
            hashes = build(root, sha, state["sha"])
        except ReviewRequired:
            # Keep real failures for this SHA. A protected diff is deterministic
            # until the reviewed baseline or the target commit changes.
            state["tries"] -= 1
            state["review_anchor"] = ANCHOR
            remember(state)
            out(f"deployment configuration or migration needs review {sha[:12]} (baseline {ANCHOR[:12]})")
            return
        if head() != sha:
            out("newer version queued")
            return
        label = release_label(root / "source", sha)
        out(deployment_message(label, "release", sha))
        healthy()
        for name, digest in hashes.items():
            if head() != sha:
                out("newer version queued")
                return
            prior = state.get(name, {})
            if prior.get("digest") == digest and any(
                r["id"] == prior.get("id") and r["status"] == "SUCCESS" for r in rows(name)
            ):
                continue
            ident = service(name, root / name, deployment_message(label, name, sha))
            state[name] = {"id": ident, "digest": digest}
            remember(state)
        healthy()
        if head() != sha:
            out("skipping superseded Worker version")
            return
        if state.get("worker_sha") != sha:
            state.update(worker=worker(root / "worker", sha), worker_sha=sha)
            remember(state)
        healthy()
        new = dict(state, sha=sha, pending=None, tries=0, initial_release=False)
        remember(new)
        state.update(new)
        out("release complete " + sha)


def merged_pulls(since):
    merged = {}
    page = 1
    while True:
        url = (f"https://api.github.com/repos/{GH}/pulls?state=closed&base=main"
               f"&sort=updated&direction=desc&per_page=100&page={page}")
        req = urllib.request.Request(url, headers={"User-Agent": "Naiwa-release"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            pulls = json.load(resp)
        for pr in pulls:
            if pr["merged_at"] and pr["merged_at"] >= since and pr["base"]["ref"] == "main":
                merged[pr["number"]] = pr
        if len(pulls) < 100 or pulls[-1]["updated_at"] < since:
            return sorted(merged.values(), key=lambda pr: (pr["merged_at"], pr["number"]))
        page += 1


def sync_merge_history(raw):
    history = json.loads(raw)
    since = history["since"]
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", since):
        raise ValueError("invalid history start")
    svc = os.environ["RAILWAY_SERVICE_ID"]
    cards = json.loads(railway(svc, "deployment", "list", "--limit", "100", limit=20))
    active = next((card for card in cards if card["status"] == "SUCCESS"), None)
    if not active or active["id"] != os.environ["RAILWAY_DEPLOYMENT_ID"]:
        return
    seen = set(history["seen"])
    for card in cards:
        if card["status"] not in ("SUCCESS", "REMOVED", "FAILED", "CANCELED", "SKIPPED", "CRASHED", "COMPLETED"):
            return
        if card["status"] in ("SUCCESS", "REMOVED"):
            message = (card.get("meta") or {}).get("cliMessage") or ""
            match = re.match(r"PR #(\d+)\b", message)
            if match:
                seen.add(int(match[1]))

    pulls = merged_pulls(since)
    pr = next((p for p in pulls if p["number"] not in seen), None)
    if not pr and len(pulls) >= 100:
        since = pulls[-50]["merged_at"]
    new = dict(since=since, seen=sorted(seen))
    if pr:
        number = pr["number"]
        retry = history.get("pending") == number
        attempts = history.get("attempts", 0) if retry else 0
        if attempts >= 2 or (retry and history.get("source") != active["id"]):
            out(f"merge history needs review for PR #{number}")
            return
        new.update(pending=number, attempts=attempts + 1, source=active["id"])
    if new != history:
        railway(svc, "variable", "set", "MERGE_HISTORY=" + json.dumps(new, separators=(",", ":")),
                "--skip-deploys", limit=20)
    if pr:
        message = deployment_message(
            f"PR #{pr['number']} {pr['title']}", "已合并 " + pr["merged_at"], pr["merge_commit_sha"]
        )
        railway(svc, "up", "/opt/release-source", "--path-as-root", "--no-gitignore",
                "--detach", "--message", message, limit=30)


def main():
    if os.getenv("RAILWAY_PROJECT_ID") != PROJECT or os.getenv("RAILWAY_ENVIRONMENT_ID") != ENV:
        raise RuntimeError("wrong project")
    if os.getenv("RAILWAY_SERVICE_NAME") != "release":
        raise RuntimeError("wrong service")
    while True:
        history = None
        try:
            current = json.loads(railway(os.environ["RAILWAY_SERVICE_ID"], "variable", "list"))
            history = current.get("MERGE_HISTORY")
            state = json.loads(current["DEPLOY_STATE"])
            if not re.fullmatch("[a-f0-9]{40}", state["sha"]):
                raise ValueError("invalid commit")
            out("watching verified main from " + state["sha"])
            update(state)
        except Exception as e:
            out("not released: " + (str(e) if type(e) is RuntimeError else type(e).__name__))
        if history:
            try:
                sync_merge_history(history)
            except Exception as e:
                out("merge history unavailable: " + type(e).__name__)
        time.sleep(300)


if __name__ == "__main__":
    configure()
    if os.environ.get("CHECK_ONLY", "1") == "1":
        test()
    elif os.environ["CHECK_ONLY"] == "0":
        main()
    else:
        raise ValueError("CHECK_ONLY 必须为 0 或 1")
