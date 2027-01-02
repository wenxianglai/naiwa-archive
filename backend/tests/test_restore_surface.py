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


def test_preserve_fine_grain_across_overlapping_lines():
    # 两行叠字盖住浅颗粒背景。网络只预测出渐变，原图可提供相同材质。
    rng = np.random.default_rng(257)
    base = np.broadcast_to(np.linspace(.25, .55, 260), (160, 260)).astype(np.float32)
    grain = rng.normal(0, .006, base.shape).astype(np.float32)
    source = np.repeat((base + grain)[..., None], 3, axis=2)
    account = np.zeros(base.shape, bool)
    account[81:121, 65:208] = True
    source[account] = 1
    patch = source.copy()
    patch[account] = base[account, None]
    finish(source, patch, np.zeros_like(account), account, 1)
    np.testing.assert_array_equal(patch[~account], source[~account])
    # 相邻像素的一阶差分去掉缓慢变化的底色。
    delta = np.diff(patch[88:114, 72:200, 0], axis=0)
    assert .003 < delta.std() < .012
    assert np.max(np.abs(patch[account, 0] - base[account])) < .05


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


def test_account_retains_grass_at_margin_without_restoring_letters():
    rng = np.random.default_rng(403)
    grass = rng.uniform(.36, .46, (130, 240, 1)).astype(np.float32)
    source = np.repeat(grass, 3, axis=2)
    account = np.zeros(source.shape[:2], bool)
    account[69:96, 35:192] = True
    source[75:90, 41:186:3] = 1
    patch = source.copy()
    patch[account] = .41
    finish(source, patch, np.zeros_like(account), account, 1)
    np.testing.assert_array_equal(patch[~account], source[~account])
    assert np.mean(abs(patch[69:71, 45:182] - source[69:71, 45:182])) < .002
    assert .018 < patch[75:90, 41:186].std() < .05
    assert patch[account].max() < .6


def test_remove_colored_compression_noise_on_gradient():
    y, x = np.mgrid[:130, :210]
    base = np.repeat((.38 + x * .0007).astype(np.float32)[..., None], 3, axis=2)
    source = base.copy()
    mask = np.zeros(source.shape[:2], bool)
    mask[57:84, 54:168] = True
    # 模拟角标周围的压缩色斑，外圈仍是干净的渐变。
    source[54:87, 51:171, 1] += (((x + y) % 2 - .5) * .04)[54:87, 51:171]
    source[mask] = 1
    patch = source.copy()
    patch[mask] = base[mask]
    finish(source, patch, mask, None, 1)
    np.testing.assert_allclose(patch[54:87, 51:171], base[54:87, 51:171], atol=.012)
    np.testing.assert_array_equal(patch[:50], source[:50])
