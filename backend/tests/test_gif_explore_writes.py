"""The Explore writer only prepares static originals, including when a merge is undone."""
from hashlib import sha256
from unittest.mock import patch

import pytest

from app.services.explore_features import PrecomputeError, precompute
from app.services.gif import GifTooLarge
from app.services.ingest import Metadata, ingest, lock_writes
from tests.gif_samples import gif_bytes
from tests.test_gif_admin import upload
from tests.test_gif_lifecycle import commit, replacement
from tests.test_ingest import sample
from tests.test_model_review import API, site


def test_precompute_skips_gif_and_rejects_disguised_input_before_inference(tmp_path):
    raw = gif_bytes(frames=1)
    digest = sha256(raw).hexdigest()
    directory = tmp_path / "dual"
    with patch("app.services.explore_features.run_model") as run:
        precompute(raw, digest, "gif", directory=directory)
        precompute(tmp_path / "missing.gif", digest, "gif", directory=directory)
        path = tmp_path / "1.png"
        path.write_bytes(raw)
        for source in (raw, path):
            with pytest.raises(PrecomputeError):
                precompute(source, digest, "png", directory=directory)
        with patch("app.services.gif.GIF_MAX_BYTES", len(raw) - 1), pytest.raises(PrecomputeError) as error:
            precompute(path, digest, "png", directory=directory)
        assert isinstance(error.value.__cause__, GifTooLarge)
        run.assert_not_called()
        assert not directory.exists()


def test_approval_and_replacement_only_prepare_static_images(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(tmp_path / "dual"))
    first, second, still = gif_bytes(), gif_bytes(frames=1), sample()
    with site(tmp_path) as client, patch("app.services.ingest.precompute") as on_import, \
            patch("admin.manage.precompute") as on_replace:
        postgres = client.app.state.engine.dialect.name == "postgresql"
        gif = upload(client, first)["digest"]
        png = upload(client, still, name="still.png")["digest"]
        before = client.get(API).json()["inbox_revision"]
        assert client.post(f"/inbox/{gif}/accept?bulk=true", json={}).json()["id"] == 1
        approved = client.get(API).json()["inbox_revision"]
        assert approved != before
        on_import.assert_not_called()
        replacement(client, first, second, name="single.gif")
        on_replace.assert_not_called()
        assert client.get(API).json()["inbox_revision"] != approved
        assert client.post(f"/inbox/{png}/accept", json={}).json()["id"] == 2
        jpeg = sample(mode="RGB", codec="JPEG")
        replacement(client, second, jpeg, name="still.jpg")
        if postgres:
            on_import.assert_called_once_with(still, png, "png")
            on_replace.assert_called_once_with(jpeg, sha256(jpeg).hexdigest(), "jpg")
        else:
            on_import.assert_not_called()
            on_replace.assert_not_called()


def test_mixed_restore_rechecks_gif_cover_after_static_precompute(tmp_path, monkeypatch):
    still = sample()
    digest = sha256(still).hexdigest()
    with site(tmp_path) as client:
        rows: list[dict] = []
        for raw in (gif_bytes(frames=1), still, gif_bytes()):
            result = ingest(raw, Metadata(), tmp_path, client.app.state.engine)
            rows.append({"id": result.id, "digest": sha256(raw).hexdigest(), "previous": {}})
        assert client.post("/batch", json={"action": "trash", "rows": rows}).is_success
        directory = tmp_path / "dual"
        monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
        restore = {"action": "restore", "rows": rows}
        cover = tmp_path / "640/3.png"
        saved = cover.read_bytes()

        def generate(*args, **kwargs):
            # The check under the write lock must protect the whole mixed batch.
            lock.assert_not_called()
            cover.write_bytes(b"damaged")

        with patch("admin.manage.lock_writes", wraps=lock_writes) as lock, \
                patch("admin.manage.precompute", side_effect=generate) as prepare:
            assert client.post("/batch", json=restore).status_code == 409
            prepare.assert_called_once_with(tmp_path / "original/2.png", digest, "png", directory=directory)
        assert len(client.get("/library").json()["trash"]) == 3
        cover.write_bytes(saved)
        with patch("admin.manage.precompute") as prepare:
            assert client.post("/batch", json=restore).json() == {"count": 3}
            prepare.assert_called_once_with(tmp_path / "original/2.png", digest, "png", directory=directory)


@pytest.mark.parametrize("resolution", ["before", "current"])
def test_merge_undo_only_prepares_the_resolved_static_original(tmp_path, monkeypatch, resolution):
    first, borrowed, new = sample(), gif_bytes(), gif_bytes(frames=1)
    with site(tmp_path) as client:
        for raw in (first, borrowed):
            ingest(raw, Metadata(), tmp_path, client.app.state.engine)
        directory = tmp_path / "dual"
        monkeypatch.setenv("NAIWA_EXPLORE_DUAL_DIR", str(directory))
        with patch("admin.manage.precompute") as prepare:
            merge = commit(client, "/merges", ids=[1, 2], target_id=1, media_id=2)
            replacement(client, borrowed, new)
            prepare.assert_not_called()
            undo = commit(client, f"/merges/{merge['id']}/undo", resolve={"media": resolution})
            if resolution == "before":
                prepare.assert_called_once_with(tmp_path / "original/1.png", sha256(first).hexdigest(), "png",
                                                directory=directory)
                assert client.get("/library/1/image").content == first
            else:
                prepare.assert_not_called()
                assert client.get("/library/1/image").content == new
            assert undo["source"]["media"]["frame_count"] == 2
            assert client.get("/library/2/image").content == borrowed
