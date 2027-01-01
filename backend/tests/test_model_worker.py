"""Only synthetic images, tiny stand-in models, and a scripted HTTPS connection."""
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
import pytest

from scripts import ask_model
from scripts import model_worker as worker

KEY = "ab" * 32
TOKEN = "synthetic.access.token"
LEASE = "cd" * 16
ORIGIN = "https://admin.naiwa-archive.com"


def picture(kind="PNG", size=(2, 3)):
    buf = BytesIO()
    with Image.new("RGB", size, "red") as source:
        source.save(buf, kind)
    return buf.getvalue()


class Response(BytesIO):
    def __init__(self, status, data=b"", *, mime="image/png", lease=LEASE, digest=None):
        super().__init__(data)
        self.status = status
        self.headers = Message()
        self.headers["Content-Type"] = mime
        self.headers["X-Naiwa-Digest"] = digest if digest is not None else sha256(data).hexdigest()
        self.headers["X-Naiwa-Lease"] = lease
        self.headers["Location"] = "https://elsewhere.invalid/"
        self.headers["Content-Disposition"] = 'attachment; filename="../../escape.png"'

    def getheader(self, name):
        return self.headers.get(name)


@pytest.fixture()
def https(monkeypatch):
    requests = []
    replies: list[Response] = []

    class Connection:
        def __init__(self, host, timeout):
            assert host == "admin.naiwa-archive.com" and 0 < timeout <= 30
            self.timeout = timeout

        def request(self, method, path, body, headers):
            assert method == "POST"
            if path == "/model-review/heartbeat":
                assert self.timeout == 5
            requests.append((path, body, headers))

        def getresponse(self):
            if not replies:
                raise KeyboardInterrupt
            return replies.pop(0)

        def close(self):
            pass

    monkeypatch.setattr(worker, "HTTPSConnection", Connection)
    return requests, replies


@pytest.fixture()
def models(tmp_path):
    """Exercise the real spawn boundary and classifier helper without importing ML libraries."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (tmp_path / "model").mkdir()
    for name in worker.FILES:
        (tmp_path / "model" / name).write_bytes(name.encode())
    (scripts / "torch.py").write_text("")
    (scripts / "gallery_check.py").write_text("""
import os
from pathlib import Path
from PIL import Image
assert 'NAIWA_MODEL_WORKER_KEY' not in os.environ
assert os.environ['HF_HUB_OFFLINE'] == '1'
assert os.environ['YOLO_OFFLINE'] == 'true'
class Checker:
    def check(self, path):
        assert path.name == 'picture'
        (Path(__file__).parent / 'seen').write_text(str(path))
        with Image.open(path) as image:
            if image.width == 1:
                raise ValueError('private model error')
            return dict(answer='yes' if image.format == 'PNG' else 'no', score=0.95)
""")
    (scripts / "tag.py").write_text("""
encode = None
class Tagger:
    device = 'cpu'
    def __init__(self, checker, people):
        assert not people.exists()
        self.people = people
    def tag(self, path):
        assert path.parent == self.people.parent
        return dict(tag=['表情', '大笑', '表情'], unsure=['未知'])
""", encoding="utf-8")
    (scripts / "collect.py").write_text("""
class Collector:
    def __init__(self, tagger):
        pass
    def collect(self, path):
        return dict(title='抽象梗图')
""", encoding="utf-8")
    return tmp_path


def test_worker_only_posts_suggestions_and_retries_the_same_lease(models, https, monkeypatch, capsys):
    requests, replies = https
    png, jpg = picture(), picture("JPEG")
    replies.extend([
        Response(204),
        Response(200, png), Response(503), Response(204),
        Response(200, jpg, mime="image/jpeg"), Response(409),
        Response(200, picture(size=(1, 2))), Response(204),
        Response(200, png, digest="0" * 64), Response(204),
        Response(200, png, mime="image/jpeg"), Response(204),
        Response(200, b"not an image"), Response(204),
        Response(200, png + b"a" * 1025), Response(204),
    ])
    monkeypatch.setattr(worker, "LIMIT", 1024)
    sleeps: list[int] = []
    monkeypatch.setattr(worker, "time", SimpleNamespace(sleep=sleeps.append, monotonic=time.monotonic))

    def cloudflared(command, **options):
        assert command == ["cloudflared", "access", "token", "--app=" + ORIGIN]
        assert worker.KEY not in options.get("env", os.environ)
        return SimpleNamespace(stdout=(TOKEN + "\n").encode())

    monkeypatch.setattr(worker.subprocess, "run", cloudflared)
    monkeypatch.setattr(sys, "argv", ["model_worker.py", "--models", str(models)])
    monkeypatch.setenv(worker.KEY, KEY)
    assert worker.main() == 130
    assert sleeps == [5, 5]
    results = []
    for path, body, headers in requests:
        assert headers["Origin"] == ORIGIN and headers["X-Naiwa-Admin"] == "1"
        assert headers["X-Naiwa-Model-Key"] == KEY and headers["CF-Access-Token"] == TOKEN
        if path == "/model-review/claim":
            assert body is None
        else:
            assert path == "/model-review/result" and headers["Content-Type"] == "application/json"
            results.append(json.loads(body))
    version = ask_model.version_of(models, worker.FILES)
    assert results[0] == results[1] == dict(
        digest=sha256(png).hexdigest(), lease=LEASE,
        suggestion=dict(answer="yes", tag=["表情", "大笑"], series="抽象梗图", name="表情 · 大笑", version=version),
    )
    assert results[2]["suggestion"]["answer"] == "no" and results[2]["suggestion"]["name"] is None
    assert len(results) == 8 and all(result["suggestion"] is None for result in results[3:])
    assert not Path((models / "scripts" / "seen").read_text()).parent.exists()
    captured = capsys.readouterr()
    for private in (KEY, LEASE, TOKEN, str(models), "private model error"):
        assert private not in captured.out + captured.err


def test_slow_job_sends_authenticated_heartbeats_without_claiming_again(https, monkeypatch):
    requests, replies = https
    replies.extend([Response(200, picture()), Response(503), Response(204), Response(204)])
    monkeypatch.setattr(worker, "access_token", lambda: TOKEN)
    now = 0.0
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: now))

    def poll(wait):
        nonlocal now
        now = min(28, now + wait)
        return now == 28

    def infer(job, heartbeat):
        pipe = Mock()
        pipe.poll.side_effect = poll
        pipe.recv_bytes.return_value = b"null"
        return json.loads(worker.receive(pipe, 240, heartbeat))

    with pytest.raises(KeyboardInterrupt):
        worker.run(KEY, infer, lambda: True)
    assert [path for path, _, _ in requests] == [
        "/model-review/claim", "/model-review/heartbeat", "/model-review/heartbeat",
        "/model-review/result", "/model-review/claim",
    ]
    for _, body, headers in requests[1:3]:
        assert body is None and headers == requests[0][2]


def test_heartbeat_time_counts_towards_model_timeout(monkeypatch):
    now = 0.0
    beats = []
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: now))

    def poll(wait):
        nonlocal now
        now += wait
        return False

    def heartbeat():
        nonlocal now
        beats.append(now)
        now += 5

    pipe = Mock()
    pipe.poll.side_effect = poll
    with pytest.raises(worker.WorkerError):
        worker.receive(pipe, 35, heartbeat)
    assert now == 35 and beats == [12, 24]


def exit_after_ready(models, folder, pipe):
    with pipe:
        pipe.send_bytes(b"ready")


def test_child_exited_after_ready_never_claims(tmp_path, https, monkeypatch, capsys):
    requests, _ = https
    monkeypatch.setattr(worker, "serve", exit_after_ready)
    monkeypatch.setattr(worker, "access_token", lambda: pytest.fail("unexpected login"))
    with worker.local_model(tmp_path) as (infer, process):
        process.join(timeout=5)
        assert process.exitcode == 0
        with pytest.raises(worker.ModelUnavailable, match="重启"):
            worker.run(KEY, infer, process.is_alive)
    assert not requests and "模型已就绪" not in capsys.readouterr().out


@pytest.mark.parametrize("status", [204, 503])
def test_child_exit_while_idle_stops_polling(status, https, monkeypatch):
    requests, replies = https
    replies.append(Response(status))
    monkeypatch.setattr(worker, "access_token", lambda: TOKEN)
    alive = True

    def sleep(delay):
        nonlocal alive
        assert delay == 5
        alive = False

    monkeypatch.setattr(worker, "time", SimpleNamespace(sleep=sleep))
    with pytest.raises(worker.ModelUnavailable, match="重启"):
        worker.run(KEY, Mock(), lambda: alive)
    assert [path for path, _, _ in requests] == ["/model-review/claim"]


def test_dead_model_reports_failure_without_heartbeat_or_another_claim(https, monkeypatch):
    requests, replies = https
    raw = picture()
    replies.extend([Response(200, raw), Response(204)])
    monkeypatch.setattr(worker, "access_token", lambda: TOKEN)
    alive = True

    def infer(job, heartbeat):
        nonlocal alive
        alive = False
        heartbeat()

    with pytest.raises(worker.ModelUnavailable, match="重启"):
        worker.run(KEY, infer, lambda: alive)
    assert [path for path, _, _ in requests] == ["/model-review/claim", "/model-review/result"]
    assert json.loads(requests[1][1]) == dict(digest=sha256(raw).hexdigest(), lease=LEASE, suggestion=None)


@pytest.mark.parametrize("status", [204, 409])
def test_child_exit_preserves_ready_result_for_retry_until_accepted_or_stale(status, https, monkeypatch):
    requests, replies = https
    raw = picture()
    replies.extend([Response(200, raw), Response(503), Response(status)])
    monkeypatch.setattr(worker, "access_token", lambda: TOKEN)
    sleeps: list[int] = []
    monkeypatch.setattr(worker, "time", SimpleNamespace(sleep=sleeps.append))
    alive = True
    suggestion = dict(answer="yes", tag=["表情"], series=None, name="表情", version="a" * 12)

    def infer(job, heartbeat):
        nonlocal alive
        alive = False
        return suggestion

    with pytest.raises(worker.ModelUnavailable, match="重启"):
        worker.run(KEY, infer, lambda: alive)
    assert sleeps == [5]
    assert [path for path, _, _ in requests] == ["/model-review/claim", "/model-review/result", "/model-review/result"]
    assert requests[1] == requests[2]
    assert json.loads(requests[1][1]) == dict(digest=sha256(raw).hexdigest(), lease=LEASE, suggestion=suggestion)


@pytest.mark.parametrize("response", [
    Response(302), Response(401), Response(403), Response(200, lease="../bad"), Response(200, digest="A" * 64),
])
def test_reject_redirects_auth_failures_and_malformed_claims(https, response):
    requests, replies = https
    replies.append(response)
    with pytest.raises(worker.WorkerError):
        worker.post({})
    assert len(requests) == 1


def test_prepare_never_contacts_admin_or_loads_a_similarity_index(models, monkeypatch):
    prepared = []

    def load(path, *, people):
        assert worker.KEY not in os.environ and not people.exists()
        prepared.append(path)
        return None, None, None

    monkeypatch.setattr(ask_model, "load_classifier", load)
    monkeypatch.setattr(worker, "access_token", lambda: pytest.fail("unexpected login"))
    monkeypatch.setattr(sys, "argv", ["model_worker.py", "--prepare"])
    monkeypatch.setenv("NAIWA_YOLO_MODELS", str(models))
    monkeypatch.setenv(worker.KEY, KEY)
    monkeypatch.setenv("YOLO_OFFLINE", "true")
    assert worker.main() == 0 and prepared == [models.resolve()]


@pytest.mark.parametrize("key", ["", "A" * 64, KEY])
def test_missing_model_or_bad_key_never_claims_work(key, tmp_path, monkeypatch, https):
    requests, _ = https
    monkeypatch.setattr(sys, "argv", ["model_worker.py", "--models", str(tmp_path)])
    monkeypatch.setattr(worker, "access_token", lambda: pytest.fail("unexpected login"))
    monkeypatch.setenv(worker.KEY, key)
    assert worker.main() == 1 and not requests


def test_invalid_access_token_is_not_forwarded_or_logged(monkeypatch):
    monkeypatch.setattr(worker.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=b"private\nheader"))
    with pytest.raises(worker.WorkerError) as error:
        worker.access_token()
    assert "private" not in str(error.value)


def test_names_are_short_and_based_on_positive_tagged_results_only():
    first = "长" * 40
    row = dict(answer="yes", score=0.99, series=None, tag=[first, *(str(i) for i in range(40))])
    result = worker.suggestion(row, "0" * 12)
    assert result["name"] == first and len(result["tag"]) == 32
    changes: dict
    for changes in (dict(tag=[]), dict(answer="unsure"), dict(answer="no")):
        assert worker.suggestion({**row, **changes}, "0" * 12)["name"] is None
    for changes in (dict(score=None), dict(tag=["bad\0tag"]), dict(series=first + "a")):
        with pytest.raises(ValueError):
            worker.suggestion({**row, **changes}, "0" * 12)
