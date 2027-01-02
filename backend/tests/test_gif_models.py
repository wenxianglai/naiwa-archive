"""Unsupported animation formats must not reach static-only model input."""
from hashlib import sha256
from io import BytesIO
import json
import sys
from unittest.mock import MagicMock, Mock, call, patch

from PIL import Image
import pytest

from admin import inbox
from admin.auto_review import AutoReview
from admin.light_review import LightReview
from scripts import ask_model, crawl_web, model_worker, restore_images
from tests.gif_samples import gif_bytes
from tests.test_gif_covers import single_frame_apng
from tests.stores import record_scan
from tests.test_ingest import sample
from tests.test_model_review import API, SUGGESTION, claim, finish, poll, site, start


@pytest.mark.parametrize("scan_only", [True, False])
@pytest.mark.parametrize("light", [True, False])
def test_restore_refuses_single_frame_apng_before_running_detector(tmp_path, scan_only, light):
    detect, enlarge = Mock(return_value=None), Mock(side_effect=lambda image: image)
    with pytest.raises(ValueError, match="静图"):
        restore_images.process(single_frame_apng(), tmp_path, detect, enlarge, scan_only, light=light)
    detect.assert_not_called()
    enlarge.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_renamed_gif_does_not_use_up_restore_limit(tmp_path, monkeypatch):
    (tmp_path / "0.jpg").write_bytes(gif_bytes())
    still = sample((64, 64))
    (tmp_path / "1.png").write_bytes(still)
    output = tmp_path / "reports"
    monkeypatch.setattr(sys, "argv", ["restore_images", "--source", str(tmp_path), "--out", str(output),
                                       "--limit", "1", "--scan-only"])
    detect = Mock(return_value=None)
    with patch.object(restore_images, "load", return_value=(detect, None)):
        assert restore_images.main() == 0
    detect.assert_called_once()
    assert list(output.iterdir()) == [output / f"{sha256(still).hexdigest()}.json"]


@pytest.fixture(params=[1, 2])
def apng(request):
    if request.param == 1:
        return single_frame_apng()
    raw = BytesIO()
    with Image.new("RGB", (32, 32), "red") as first, Image.new("RGB", (32, 32), "blue") as second:
        first.save(raw, "PNG", save_all=True, append_images=[second])
    return raw.getvalue()


def test_model_worker_rejects_apng_without_calling_predict(tmp_path, monkeypatch, apng):
    (tmp_path / "picture").write_bytes(apng)
    pipe = MagicMock()
    pipe.recv_bytes.side_effect = [b"PNG", EOFError]
    predict = Mock()
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    with patch.object(model_worker, "load", return_value=("stand-in", predict)):
        model_worker.serve(tmp_path, tmp_path, pipe)
    predict.assert_not_called()
    assert pipe.send_bytes.call_args_list == [call(b"ready"), call(b"null")]


def test_model_index_skips_apng_even_under_jpeg_suffix(tmp_path, apng):
    (tmp_path / "0.jpg").write_bytes(apng)
    (tmp_path / "1.png").write_bytes(apng)
    still = sample()
    valid = tmp_path / "2.png"
    valid.write_bytes(still)
    assert ask_model.pictures_in(tmp_path) == {sha256(still).hexdigest(): [valid]}


def test_external_apng_never_reaches_review_or_repair_models(tmp_path, apng):
    unsupported = sha256(apng).hexdigest()
    still = sample()
    digest = sha256(still).hexdigest()
    folder = tmp_path / "inbox"
    folder.mkdir()
    invalid = folder / "0.png"
    invalid.write_bytes(apng)
    valid = folder / "1.png"
    valid.write_bytes(still)
    (folder / inbox.REJECTED / "带广告").mkdir(parents=True)
    (folder / inbox.REJECTED / "带广告" / "2.png").write_bytes(sample((90, 90)))
    path = f"/inbox/{unsupported}"
    assert inbox.inspect_picture(apng) == (None, 0, 0)
    assert unsupported not in crawl_web.library(tmp_path, folder)[0]
    record_scan(tmp_path, unsupported, ["watermark"])
    (folder / ".model.jsonl").write_text(json.dumps({"digest": unsupported, "answer": "yes"}))
    with site(tmp_path, cloud=False) as client:
        engine = client.app.state.engine
        row = client.get("/inbox").json()["pictures"][0]
        assert row["width"] == 0 and row["model"] is None and "restore_issues" not in row
        assert client.get(path + "/image").status_code == 422
        assert client.post(path + "/accept", json={}).status_code == 422
        assert client.post(path + "/accept?bulk=true", json={}).status_code == 422
        with patch("admin.analysis.Analyzer.request", side_effect=AssertionError), \
                patch("admin.restore._command", side_effect=AssertionError):
            assert client.post(path + "/analyze").status_code == 422
            assert client.post(path + "/restore").status_code == 422
        with patch("admin.restore.Jobs.start", return_value={"total": 1}) as repair:
            assert client.post("/inbox/restore-jobs", json={"digests": [unsupported]}).status_code == 422
            assert client.post("/inbox/restore-jobs", json={"digests": [unsupported, digest]}).status_code == 200
            repair.assert_called_once_with({digest: valid})
        assert list(LightReview(tmp_path, folder, tmp_path, engine)._pending()) == [digest]
        model = Mock()
        model.request.return_value = {"status": "unavailable"}
        auto = AutoReview(tmp_path, folder, engine, model)
        auto.marker.parent.mkdir(exist_ok=True)
        auto.marker.touch()
        auto.model.write_text("{}")
        auto._poll()
        model.request.assert_called_once_with(digest, valid, background=True)

    # Legacy advice must not turn an unsupported file into an eligible model input.
    target = folder / ".model-review" / f"{unsupported}.json"
    target.parent.mkdir()
    target.write_text(json.dumps(SUGGESTION))
    with site(tmp_path) as client:
        assert client.get(API).json()["results"] == {}
        assert "suggestion" not in client.get("/inbox").json()["pictures"][0]
        assert poll(client).status_code == 204
        assert start(client, unsupported, digest).json() == {"queued": 1, "skipped": 1}
        assert finish(client, digest, claim(client, digest)).status_code == 204
        assert poll(client).status_code == 204
        assert client.put(path, json={"reason": "带广告"}).json()["state"] == "rejected"
