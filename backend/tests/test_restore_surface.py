import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from scripts.restore_surface import finish


def test_restore_grain_inside_mark_without_copying_white_letters():
    grain = np.random.default_rng(129).normal(0.42, 0.035, size=(150, 210, 1))
    source = np.repeat(grain.astype(np.float32), 3, axis=2)
    mask = np.zeros(source.shape[:2], bool)
    mask[65:94, 83:139] = True
    source[mask] = 1
    patch = source.copy()
    patch[mask] = 0.42
    finish(source, patch, mask, None, 1)
    np.testing.assert_array_equal(patch[~mask], source[~mask])
    assert 0.012 < patch[mask].std() < 0.05
    assert abs(patch[mask].mean() - 0.42) < 0.012
    assert patch[mask].max() < 0.65


@pytest.mark.parametrize("halo", [0.97, 0.954])
def test_remove_compression_halo_without_moving_nearby_text(halo):
    source = np.full((130, 190, 3), 0.98, np.float32)
    mask = np.zeros(source.shape[:2], bool)
    mask[67:90, 53:104] = True
    source[66:91, 52:105] = halo
    # 初次修补使用带有五像素留白的掩膜。
    source[72:85, 58:99] = 0.6
    source[55:57, 44:112:2] = 0.09
    patch = source.copy()
    patch[mask] = halo
    finish(source, patch, mask, None, 1)
    np.testing.assert_allclose(patch[66:91, 52:105], 0.98, atol=1 / 255)
    np.testing.assert_array_equal(patch[:65], source[:65])
