"""Unsupported animation formats must not reach static-only model input."""
from hashlib import sha256
import sys
from unittest.mock import Mock, patch

import pytest

from scripts import restore_images
from tests.gif_samples import gif_bytes
from tests.test_gif_covers import single_frame_apng
from tests.test_ingest import sample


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
