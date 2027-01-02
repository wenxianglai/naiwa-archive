import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from scripts.restore_guard import edge_label, protect, secondary_label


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


@pytest.mark.parametrize("corner", [np.s_[10:38, 6:73], np.s_[488:505, 414:500]])
def test_pale_label_needs_smooth_edges_and_internal_strokes(corner):
    gradient = np.linspace(.97, 1, 512, dtype=np.float32)
    ref = np.broadcast_to(gradient[None, :, None], (512, 512, 3)).copy()
    mask = np.zeros((512, 512), np.float32)
    mask[corner] = 1
    assert edge_label(ref, mask) is None
    image = ref.copy()
    image[corner][3:-3, 2::4] -= .06
    box, restored = edge_label(image, mask)
    np.testing.assert_allclose(restored, ref[box], atol=1/255)
    image[:, corner[1].start + 8] = .25
    assert edge_label(image, mask) is None


def test_stacked_corner_label_does_not_erase_single_caption():
    image = np.full((500, 500, 3), .4, np.float32)
    mask = np.zeros((500, 500), np.float32)
    mask[460:490, 440:488] = 1
    image[476:488, 440:488:2] = .8
    assert edge_label(image, mask) is None
    image[462:474, 450:478:2] = .8
    _, restored = edge_label(image, mask)
    np.testing.assert_allclose(restored, .4, atol=.001)


def test_center_caption_without_music_note_is_preserved():
    image = np.full((500, 500, 3), .4, np.float32)
    mask = np.zeros((500, 500), np.float32)
    mask[460:486, 146:354] = 1
    image[463:482, 146:354:5] = .9
    assert edge_label(image, mask) is None


def test_account_on_black_bar_requires_at_sign_and_empty_background():
    image = np.zeros((1200, 1000), np.float32)
    mask = np.zeros_like(image)
    mask[1150:1187, 780:926] = 1
    cv2.putText(image, "ABC", (828, 1183), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 1, 2)
    assert edge_label(np.repeat(image[..., None], 3, axis=2), mask) is None
    cv2.ellipse(image, (800, 1168), (16, 16), 0, 75, 367, 1, 2)
    cv2.ellipse(image, (800, 1168), (7, 8), 0, 0, 360, 1, 2)
    cv2.line(image, (807, 1175), (815, 1169), 1, 2)
    rgb = np.repeat(image[..., None], 3, axis=2)
    box, patch = edge_label(rgb, mask)
    assert rgb[box].max() == 1 and not patch.any()
    rgb[1180, 210:245] = 1
    assert edge_label(rgb, mask) is None


def test_diagonal_secondary_account_preserves_shadow_and_horizontal_text():
    y, x = np.indices((480, 480))
    ground = np.repeat((.7 - .09*(y > 444))[..., None], 3, axis=2).astype(np.float32)
    line = np.zeros_like(x, dtype=np.uint8)
    cv2.line(line, (16, 407), (71, 379), 1, 10)
    marked = ground.copy()
    marked[(line == 1) & (x % 4 == 0)] += .04
    box, repaired = secondary_label(marked, line, ground)
    marked[box] = repaired
    assert np.max(np.abs(marked - ground)) < .01
    line[:] = 0
    line[360:388, 23:74] = 1
    assert secondary_label(ground, line, ground) is None


def test_textured_floor_preserves_grain_between_account_digits():
    rgb = np.random.default_rng(1729).uniform(.02, .15, (400, 400, 3)).astype(np.float32)
    mask = np.zeros(rgb.shape[:2], np.float32)
    mask[370:392, 112:288] = 1
    marked = rgb.copy()
    cv2.circle(marked, (119, 384), 4, (1.,)*3, 2)
    cv2.line(marked, (123, 384), (123, 372), (1.,)*3, 2)
    cv2.line(marked, (123, 373), (128, 376), (1.,)*3, 2)
    for x in range(135, 280, 11):
        cv2.line(marked, (x, 375), (x, 388), (1.,)*3, 2)
    box, patch = edge_label(marked, mask)
    marked[box] = patch
    np.testing.assert_array_equal(marked[375:389, 140:142], rgb[375:389, 140:142])
    assert marked[375:389, 135].max() < .25


def test_clipped_edge_letters_do_not_replace_a_crossing_line():
    image = np.full((400, 400, 3), .38, np.float32)
    mask = np.zeros((400, 400), np.float32)
    mask[-12:, 328:388] = 1
    image[-10:, 328:388:3] = 1
    _, repaired = edge_label(image, mask, image)
    np.testing.assert_allclose(repaired, .38, atol=.001)
    image[-20:, 345:350] = 0
    assert edge_label(image, mask, image) is None


def test_two_line_icon_needs_both_colors_before_extending_the_mask():
    source = np.full((400, 400, 3), .94, np.float32)
    mask = np.zeros((400, 400), np.float32)
    mask[-43:-3, 300:398] = 1
    source[-43:-3, 300:398:4] = .65
    source[-39:-5, 265:300] = (.1, .7, .75)
    assert edge_label(source, mask, source) is None
    source[-32:-16, 272:293] = (.99, .4, .18)
    box, repaired = edge_label(source, mask, source)
    assert box[1].start <= 265
    np.testing.assert_allclose(repaired, .94, atol=.001)


def test_account_with_gap_follows_sloping_edges_and_preserves_caption():
    y, x = np.indices((400, 400))
    dist = np.abs(x - 200) + (y - 367) * .35
    floor = .42 + np.clip((73-dist) * .03, 0, .12)
    base = np.repeat(floor[..., None], 3, axis=2).astype(np.float32)
    mask = np.zeros_like(floor)
    mask[370:392, 112:288] = 1
    marked = base.copy()
    for col in [135, 144, 153, 162, 171, *range(202, 282, 9)]:
        cv2.line(marked, (col, 375), (col, 388), (1.,)*3, 2)
    assert edge_label(marked, mask) is None
    cv2.circle(marked, (119, 384), 4, (1.,)*3, 2)
    cv2.line(marked, (123, 384), (123, 372), (1.,)*3, 2)
    cv2.line(marked, (123, 373), (128, 376), (1.,)*3, 2)
    box, patch = edge_label(marked, mask)
    np.testing.assert_array_equal(patch[:, [0, -1]], marked[box][:, [0, -1]])
    marked[box] = patch
    assert np.abs(marked - base).max() < .05
    assert edge_label(marked, mask) is None
