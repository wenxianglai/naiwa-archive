import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from scripts.restore_guard import protect


@pytest.mark.parametrize("corner", [np.s_[5:17, 6:54], np.s_[235:247, 200:248]])
def test_keep_caption_and_remove_separate_corner_mark(corner):
    background = np.full((256, 256, 3), .4, np.float32)
    original = background.copy()
    caption = np.s_[185:208, 96:160]
    original[caption][::2] = 0
    original[corner][:, ::3] = .9
    expected = original.copy()
    expected[corner] = background[corner]
    mask = np.zeros(original.shape[:2], np.float32)
    mask[caption] = mask[corner] = 1
    mask[caption][0] = mask[corner][0] = .25
    clean = background.copy()
    clean[0, 0] = 0
    result = protect(original, clean, mask)
    np.testing.assert_array_equal(result, expected)
    assert original[corner][0, 0, 0] > .8
    assert clean[caption][0, 0, 0] > .3


@pytest.mark.parametrize("risk", ["line", "frame", "faint", "subject", "empty"])
def test_unsafe_erasure_returns_original(risk):
    original = np.full((512, 512, 3), .8, np.float32)
    mask = np.zeros(original.shape[:2], np.float32)
    if risk == "line":
        original[:, 450:452] = .1
    box = np.s_[470:494, 397:493]
    if risk == "frame":
        box = np.s_[509:512, 397:493]
    if risk == "subject":
        box = np.s_[230:254, 200:296]
    clean = original.copy()
    clean[box] = .8
    original[box][:, ::3] = .79 if risk == "faint" else .2
    if risk != "empty":
        mask[box] = 1
    assert protect(original, clean, mask) is original


def test_corner_on_gradient_does_not_leave_a_step():
    clean = np.full((512, 512, 3), .5, np.float32)
    clean[-64:] += np.linspace(0, .075, 64, dtype=np.float32)[:, None, None]
    clean += np.arange(512)[None, :, None] * .0003
    clean = np.round(clean * 255) / 255
    original = clean.copy()
    box = np.s_[-40:-16, -120:-16]
    original[box][:, ::3] = .9
    mask = np.zeros(original.shape[:2], np.float32)
    mask[box] = 1
    repaired = protect(original, clean, mask)
    assert abs(repaired[box] - clean[box]).max() < .025
    assert abs(np.diff(repaired[box], axis=0)).max() < 3 / 255


def test_faint_checkerboard_is_not_a_flat_background():
    y, x = np.indices((512, 512))
    pattern = ((x // 10 + y // 10) % 2).astype(np.float32)
    original = np.repeat((.9 + .04 * pattern)[..., None], 3, axis=2)
    mask = np.zeros(original.shape[:2], np.float32)
    mask[10:30, 12:92] = 1
    clean = original.copy()
    clean[mask > 0] = .92
    original[12:28:3, 12:92] = .7
    assert protect(original, clean, mask) is original


def test_line_just_outside_badge_survives_padding():
    clean = np.full((1024, 1024, 3), .6, np.float32)
    clean[914:916, 830:870] = .4
    original = clean.copy()
    original[922:973:2, 820:990] = .95
    mask = np.zeros(original.shape[:2], np.float32)
    mask[922:973, 820:990] = 1
    np.testing.assert_array_equal(protect(original, clean, mask)[:922], original[:922])


def test_faint_print_on_shadow_is_not_filled_as_a_flat_rectangle():
    y, _ = np.indices((512, 512))
    shadow = .93 - .09 * np.exp(-((y - 458) / 24) ** 2)
    source = np.repeat(shadow[..., None], 3, axis=2).astype(np.float32)
    mask = np.zeros(source.shape[:2], np.float32)
    mask[444:479, 366:494] = 1
    source[455:469, 381:480:4] += .024
    clean = source.copy()
    clean[mask > 0] = .94
    assert protect(source, clean, mask) is source


def test_wide_account_block_does_not_replace_the_floor_shadow():
    y, _ = np.indices((512, 512))
    gray = .7 - .09 * np.exp(-((y - 458) / 24) ** 2)
    source = np.repeat(gray[..., None], 3, axis=2).astype(np.float32)
    mask = np.zeros(source.shape[:2], np.float32)
    mask[443:482, 364:496] = 1
    clean = source.copy()
    clean[mask > 0] = .7
    source[452:470, 370:482:4] = .98
    assert protect(source, clean, mask) is source


@pytest.mark.parametrize("start,end", [(.6, .76), (.97, 1.)])
def test_narrow_mark_across_shadow_keeps_the_shading(start, end):
    background = np.full((512, 512, 3), start, dtype=np.float32)
    background[-64:] = np.linspace(start, end, 64)[:, None, None]
    original = background.copy()
    region = np.s_[-45:-16, -108:-20]
    original[region][:, ::3] = .27
    mask = np.zeros(original.shape[:2], np.float32)
    mask[region] = 1
    assert protect(original, background, mask) is original
