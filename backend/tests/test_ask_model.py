"""scripts/ask_model.py without the models: what it does with the files and with the answers."""
import json
import sys
from hashlib import sha256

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
