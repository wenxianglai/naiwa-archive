"""scripts/ask_model.py without the models: what it does with the files and with the answers."""
import json
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event

import pytest

from scripts import ask_model


@pytest.fixture()
def inbox(tmp_path):
    folder = tmp_path / "inbox"
    folder.mkdir()
    for name in ("cat", "fog", "frog"):
        (folder / f"{name}.jpg").write_bytes(name.encode())
    return folder


@pytest.fixture()
def ask(tmp_path, inbox, monkeypatch):
    """Runs the script with models that give these answers, and returns the pictures that they saw. An answer can also
    be a function of the file. Where an answer is missing, somebody stops the script."""
    models = tmp_path / "models"
    (models / "model").mkdir(parents=True)

    def run(version, **answers):
        for name in ask_model.MODELS:
            (models / "model" / name).write_text(version)
        seen = []

        def look(digest, path, known):
            if path.stem not in answers:
                raise KeyboardInterrupt
            seen.append(path.stem)
            answer = answers[path.stem]
            return {"answer": answer(path) if callable(answer) else answer}

        monkeypatch.setattr(ask_model, "load", lambda *_: (lambda digest, path: None, look))
        monkeypatch.setattr(sys, "argv", ["ask_model.py", "--models", str(models), "--inbox", str(inbox),
                                          "--library", str(tmp_path / "library")])
        ask_model.main()
        return seen
    return run


def waiting(inbox):
    return sorted(path.stem for path in inbox.glob("*.jpg"))


def test_a_clear_no_moves_to_the_returned_pictures_only_once(inbox, ask):
    returned = inbox / "退回" / "不是奶蛙"
    returned.mkdir(parents=True)
    (returned / "cat.jpg").write_bytes(b"another cat")

    assert ask("1", cat="no", fog="unsure", frog="yes") == ["cat", "fog", "frog"]
    assert waiting(inbox) == ["fog", "frog"]
    assert (returned / "cat.jpg").read_bytes() == b"another cat"
    [moved] = [path for path in returned.iterdir() if path.name != "cat.jpg"]
    assert moved.read_bytes() == b"cat"

    moved.rename(inbox / "cat.jpg")  # 重新审核
    assert ask("1", cat="no") == []
    assert ask("2", cat="no", fog="no", frog="yes") == ["cat", "fog", "frog"]
    assert waiting(inbox) == ["cat", "frog"]
    assert (returned / "fog.jpg").read_bytes() == b"fog"


def test_return_keeps_both_preexisting_files(inbox):
    target = inbox / ask_model.RETURNED
    target.mkdir(parents=True)
    digest = sha256(b"cat").hexdigest()
    prefix = f"cat-{digest[:8]}"
    (target / "cat.jpg").write_bytes(b"first")
    (target / f"{prefix}.jpg").write_bytes(b"second")
    assert ask_model.send_back([inbox / "cat.jpg"], digest)
    assert {p.name: p.read_bytes() for p in target.iterdir()} == {
        "cat.jpg": b"first", f"{prefix}.jpg": b"second", f"{prefix}-2.jpg": b"cat"}
    assert not (inbox / "cat.jpg").exists()


def test_model_reviews_identical_files_once_and_returns_every_copy(inbox, ask, capsys):
    (inbox / "cat-copy.jpg").write_bytes(b"cat")
    older = inbox / "退回" / "太模糊" / "earlier.jpg"
    older.parent.mkdir(parents=True)
    older.write_bytes(b"cat")
    seen = ask("1", cat="no", fog="unsure", frog="yes", **{"cat-copy": "no"})
    assert len(seen) == 3
    assert waiting(inbox) == ["fog", "frog"]
    assert older.read_bytes() == b"cat"
    returned = inbox / ask_model.RETURNED
    assert {p.name: p.read_bytes() for p in returned.iterdir()} == {"cat.jpg": b"cat", "cat-copy.jpg": b"cat"}
    assert "1 张已经退回" in capsys.readouterr().out


def test_model_does_not_return_a_replaced_copy(inbox, ask, capsys):
    copy = inbox / "copy.jpg"
    copy.write_bytes(b"cat")

    def replace_other(path):
        other = copy if path.name == "cat.jpg" else inbox / "cat.jpg"
        other.write_bytes(b"new")
        return "no"

    ask("1", cat=replace_other, copy=replace_other, fog="yes", frog="yes")
    assert {copy.read_bytes(), (inbox / "cat.jpg").read_bytes()} == {b"cat", b"new"}
    assert "已经退回" not in capsys.readouterr().out


def test_model_does_not_count_a_picture_that_still_waits(inbox, ask, capsys):
    def new_copy(path):
        (inbox / "later.jpg").write_bytes(path.read_bytes())
        return "no"

    ask("1", cat=new_copy, fog="no", frog="yes")
    assert waiting(inbox) == ["frog", "later"]
    assert "1 张已经退回" in capsys.readouterr().out


def test_an_acceptance_during_inference_takes_priority(tmp_path, inbox, ask, capsys):
    def accept_elsewhere(path):
        originals = tmp_path / "library" / "original"
        originals.mkdir(parents=True)
        (originals / "1.jpg").write_bytes(path.read_bytes())
        return "no"

    ask("1", cat=accept_elsewhere, fog="no", frog="yes")
    assert waiting(inbox) == ["cat", "frog"]
    assert "1 张已经退回" in capsys.readouterr().out
    assert (inbox / ask_model.RETURNED / "fog.jpg").read_bytes() == b"fog"


def test_a_run_that_was_stopped_goes_on(inbox, ask, capsys):
    results = inbox / ask_model.RESULTS
    assert ask("1", cat="no") == ["cat"]
    assert "1 张已经退回" in capsys.readouterr().out  # The next run counts only its own.
    with results.open("ab") as file:
        file.write('{"tag": ["奶'.encode()[:-1])  # Cut off within a character.
    assert ask("1", fog="unsure", frog="yes") == ["fog", "frog"]
    assert ask("1") == []
    assert [json.loads(line)["answer"] for line in results.read_bytes().splitlines()
            if line.endswith(b"}")] == ["no", "unsure", "yes"]


def test_a_picture_that_somebody_moves_meanwhile_gets_no_answer(inbox, ask):
    elsewhere = inbox.parent / "cat.jpg"

    def is_returned(path):
        path.rename(elsewhere)
        return path.read_bytes()

    def is_another_picture_now(path):
        path.write_bytes(b"new")
        return "no"

    assert ask("1", cat=is_returned, fog=is_another_picture_now, frog="yes") == ["cat", "fog", "frog"]
    assert waiting(inbox) == ["fog", "frog"]
    elsewhere.rename(inbox / "cat.jpg")
    assert ask("1", cat="yes", fog="yes") == ["cat", "fog"]


@pytest.fixture()
def worker(tmp_path, inbox, monkeypatch):
    models, library = tmp_path / "models", tmp_path / "library"
    (models / "model").mkdir(parents=True)
    (library / "original").mkdir(parents=True)
    for name in ask_model.MODELS:
        (models / "model" / name).write_text("1")
    seen = []

    def load(folder, cache, indexed):
        assert folder == models and cache == inbox / ".similar.db"
        print("加载进度")
        seen.append("load")

        def remember(digest, path):
            assert ask_model.digest_of(path) == digest
            seen.append(path.name)

        def review(digest, path, known):
            assert digest not in known
            seen.append(f"ask {path.name}")
            if path.stem == "changed":
                path.write_bytes(b"changed")
            if path.stem == "failed":
                raise ValueError(str(path))
            return {"answer": "no", "score": 0.01, "tag": ["奶蛙"], "series": "经典原图",
                    "copy_of": next((key for key in known if key in indexed), None)}

        return remember, review

    monkeypatch.setattr(ask_model, "load", load)
    return models, inbox, library, seen


def request_for(path):
    return {"path": str(path), "digest": ask_model.digest_of(path)}


def test_serve_only_replies_without_returning_or_publishing(worker, capsys):
    models, inbox, library, seen = worker
    path = inbox / "中文名.png"
    path.write_bytes(b"picture")
    requests = [request_for(path), request_for(inbox / "cat.jpg")]
    source = BytesIO(b"bad json\n" + b"".join((json.dumps(row, ensure_ascii=False) + "\n").encode() for row in requests))
    output = BytesIO()
    assert ask_model.serve(models, inbox, library, source, output) == 0
    bad, first, second = map(json.loads, output.getvalue().splitlines())
    assert bad == {"error": "审核请求格式不正确"}
    assert first["digest"] == requests[0]["digest"]
    assert first["model"] == first["version"] == ask_model.version_of(models)
    assert first["tag"] == ["奶蛙"] and first["series"] == "经典原图"
    assert first["copy_of"] in {ask_model.digest_of(p) for p in inbox.glob("*.jpg")}
    assert first["answer"] == second["answer"] == "no"
    assert second["digest"] == requests[1]["digest"]
    assert seen.count("load") == 1
    assert "加载进度" in capsys.readouterr().err
    assert not (inbox / ask_model.RESULTS).exists()
    assert path.read_bytes() == b"picture" and waiting(inbox) == ["cat", "fog", "frog"]
    assert not (inbox / "退回").exists() and not list((library / "original").iterdir())


def test_serve_does_not_wait_for_entire_index_and_ignores_removed_candidates(worker):
    models, inbox, library, seen = worker
    reviewer = ask_model.Reviewer(models, inbox, library)
    request = request_for(inbox / "cat.jpg")
    originals = library / "original"
    for i in range(8):
        (originals / f"{i}.jpg").write_bytes(str(i).encode())
    first = reviewer.review(request)
    assert first["indexing"] and first["copy_of"] in {ask_model.digest_of(p) for p in originals.iterdir()}
    assert len(seen) < 8
    while reviewer.pending:
        reviewer.index_one()
    assert not reviewer.review(request)["indexing"]
    assert {"fog.jpg", "frog.jpg"}.issubset(seen)
    for path in originals.iterdir():
        path.unlink()
    assert reviewer.review(request)["copy_of"] in {ask_model.digest_of(inbox / f"{stem}.jpg") for stem in ("frog", "fog")}
    (originals / "9.jpg").write_bytes(b"cat")
    assert "error" in reviewer.review(request)


def test_serve_checks_content_and_rejects_outside_paths(worker):
    models, inbox, library, seen = worker
    reviewer = ask_model.Reviewer(models, inbox, library)
    path = inbox / "changed.jpg"
    path.write_bytes(b"before")
    request = request_for(path)
    outside = inbox.parent / "outside.jpg"
    outside.write_bytes(b"outside")
    assert "error" in reviewer.review(request_for(outside))
    assert "error" in reviewer.review({**request, "digest": "0" * 64})
    assert seen == ["load"]
    assert "error" in reviewer.review(request)
    assert path.read_bytes() == b"changed"


def test_serve_error_does_not_leak_paths_or_break_next_request(worker):
    models, inbox, library, _ = worker
    path = inbox / "failed.jpg"
    path.write_bytes(b"failed")
    source = BytesIO((json.dumps(request_for(path)) + "\n" + json.dumps(request_for(inbox / "cat.jpg")) + "\n").encode())
    output = BytesIO()
    ask_model.serve(models, inbox, library, source, output)
    failure, success = map(json.loads, output.getvalue().splitlines())
    assert failure == {"error": "模型推理失败，请稍后重试"}
    assert success["answer"] == "no"


def test_serve_indexes_remaining_pictures_while_waiting_for_input(worker, monkeypatch):
    models, inbox, library, _ = worker
    for i in range(6):
        (inbox / f"other-{i}.jpg").write_bytes(str(i).encode())
    output = BytesIO()
    ready = Event()
    index_one = ask_model.Reviewer.index_one

    def track(reviewer):
        index_one(reviewer)
        if not reviewer.pending:
            ready.set()

    monkeypatch.setattr(ask_model.Reviewer, "index_one", track)
    line = (json.dumps(request_for(inbox / "cat.jpg")) + "\n").encode()

    class Input(BytesIO):
        def __iter__(self):
            yield line
            ready.wait(timeout=5)
            yield line

    ask_model.serve(models, inbox, library, Input(), output)
    first, final = map(json.loads, output.getvalue().splitlines())
    assert first["indexing"] is True and final["indexing"] is False
    assert first["digest"] == final["digest"]


def test_serve_loads_before_waiting_on_next_request(worker):
    models, inbox, library, seen = worker
    line = (json.dumps(request_for(inbox / "cat.jpg")) + "\n").encode()
    loaded = []

    class Input(BytesIO):
        def __iter__(self):
            yield line
            loaded.append("ask cat.jpg" in seen)

    assert ask_model.serve(models, inbox, library, Input(), BytesIO()) == 0
    assert loaded == [True]


def test_prepare_never_scans_inbox(monkeypatch, inbox):
    monkeypatch.setattr(sys, "argv", ["ask_model.py", "--prepare", "--inbox", str(inbox)])
    calls = []
    monkeypatch.setattr(ask_model, "load", lambda models, cache: calls.append(cache))
    assert ask_model.main() == 0
    assert len(calls) == 1 and calls[0].parent != inbox
    assert not (inbox / ask_model.RESULTS).exists()


def test_light_mode_cannot_run_batch(monkeypatch, inbox):
    args = ["ask_model.py", "--light", "--models", str(inbox.parent), "--inbox", str(inbox)]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as error:
        ask_model.main()
    assert error.value.code == 2
    loaded: list[Path] = []
    monkeypatch.setattr(ask_model, "load_light", loaded.append)
    args.append("--prepare")
    assert ask_model.main() == 0
    assert loaded == [inbox.parent.resolve()]
    assert sorted(p.name for p in inbox.iterdir()) == ["cat.jpg", "fog.jpg", "frog.jpg"]
