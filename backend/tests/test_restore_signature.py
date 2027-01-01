import pytest
from scripts.restore_signature import (
    _edge,
    _logo,
    _strokes,
    repair_signature,
    signature,
)

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")


def sample():
    rgb = np.full((512, 512, 3), .4, np.float32)
    rgb[35:61, 31:65] += _logo()[..., None] * .4
    text = np.zeros((512, 512), np.uint8)
    cv2.putText(text, "Name", (67, 53), cv2.FONT_HERSHEY_SIMPLEX, .5, 1)
    rgb[text > 0] = .61
    rgb[320:360, 240:270] = 1
    return rgb


def test_signature_position_and_orientation():
    rgb = sample()
    assert signature(rgb)
    assert signature(np.rot90(rgb))
    assert not signature(np.roll(rgb, (160, 160), (0, 1)))
    assert not signature(rgb[:32, :32])


def test_only_repair_signature_with_letter_mask():
    class Detector:
        letters = False

        def look(self, strip):
            mask = np.zeros(strip.shape[:2], np.float32)
            mask[42:88, 290:350] = 1
            if self.letters:
                mask[42:88, 350:456] = 1
            return strip, mask

    model = Detector()
    original = sample()
    original[46:48, 134:147] = .96
    assert np.array_equal(repair_signature(model, original, original), original)
    model.letters = True
    repaired = repair_signature(model, original, original)
    assert signature(original)
    assert not signature(repaired)
    assert np.array_equal(repaired[80:], original[80:])
    assert np.array_equal(repaired[:, 130:], original[:, 130:])
    assert np.array_equal(repaired[46:48, 134:147], original[46:48, 134:147])


@pytest.mark.parametrize("rounded,tilt,side", [
    (True, None, 720), (False, None, 1254), (True, 7, 656), (True, 1, 664),
])
def test_broken_strokes_survive_enlargement_but_not_repair(rounded, tilt, side):
    class Detector:
        def look(self, strip):
            mask = np.zeros(strip.shape[:2], np.float32)
            mask[40:90, 290:350] = 1
            if rounded:
                mask[44:84, 350:525] = 1
            else:
                mask[44:84, 75:290] = 1
            return strip, mask

    rgb = np.full((side, side, 3), .38, np.float32)
    horizontal = tilt is not None
    strokes, _, _ = _strokes(rounded, horizontal, tilt)
    h, w = strokes.shape
    # 只画亮线，跳过几行模拟压缩后不闭合的头像。
    y, x = (side * 2 // 5, 9) if horizontal else (side - h - 18, side - w - 24)
    ink = np.maximum(strokes, 0) * .25
    ink[::9] = 0
    rgb[y:y + h, x:x + w] += ink[..., None]
    assert signature(rgb)
    assert signature(cv2.resize(rgb, (2048, 2048), interpolation=cv2.INTER_CUBIC))
    if horizontal:
        assert signature(cv2.resize(rgb, (320, 320), interpolation=cv2.INTER_AREA))
    repaired = repair_signature(Detector(), rgb, rgb)
    assert not signature(repaired)
    assert np.array_equal(repaired[:y - 16], rgb[:y - 16])
    if horizontal:
        assert np.array_equal(repaired[y + h + 16:], rgb[y + h + 16:])
    else:
        assert np.array_equal(repaired[:, :x - 16], rgb[:, :x - 16])
    assert np.abs(repaired - .38).sum() < .1 * np.abs(rgb - .38).sum()


def test_busy_background_or_overlapping_label_are_left_intact():
    class Detector:
        def look(self, strip):
            mask = np.zeros(strip.shape[:2], np.float32)
            mask[42:88, 290:456] = 1
            return strip, mask

    for label in (False, True):
        rgb = sample()
        if label:
            rgb[62:76, 99:130] = .95
        else:
            rgb[22:33:2, 50:115] = .08
        assert signature(rgb)
        assert repair_signature(Detector(), rgb, rgb) is rgb


def test_faint_serif_below_caption_preserves_dark_letters():
    rgb = np.full((880, 880, 3), .55, np.float32)
    rgb[809:830, 730:850:12] = .08
    strokes, _, _ = _strokes(False, True, 0)
    h, w = strokes.shape
    ink = np.maximum(strokes, 0) * .14
    # 单独的首字母不足以认定署名。
    rgb[838:838 + h, 720:750] += ink[:, :30, None]
    assert not signature(rgb)
    rgb[838:838 + h, 750:720 + w] += ink[:, 30:, None]
    assert signature(rgb)
    repaired = repair_signature(None, rgb, rgb)
    assert not signature(repaired)
    assert np.array_equal(repaired[:830], rgb[:830])
    assert np.max(abs(repaired[838:] - .55)) < np.max(abs(rgb[838:] - .55)) * .5


def test_overlapping_badge_reconnects_only_a_smooth_edge():
    matrix = np.eye(2, 3, dtype=np.float32)
    rgb = np.full((220, 640, 3), .22, np.float32)
    assert _edge(rgb, matrix) is rgb
    y, x = np.indices(rgb.shape[:2])
    rgb[y > 100 + ((x - 400) / 45) ** 2] = (.9, .71, .2)
    damaged = rgb.copy()
    damaged[95:115, 440:478] = .22
    repaired = _edge(damaged, matrix)
    assert np.array_equal(repaired[:, :360], rgb[:, :360])
    assert np.array_equal(repaired[:, 560:], rgb[:, 560:])
    # 按前后景中间亮度比较弧线位置，容许插值带来的抗锯齿。
    contour = np.argmax(repaired[:, 400:520, 0] > .55, axis=0)
    expected = np.argmax(rgb[:, 400:520, 0] > .55, axis=0)
    assert np.max(abs(contour - expected)) <= 2
    assert np.abs(repaired - rgb).sum() < np.abs(damaged - rgb).sum()


def test_slanted_serif_on_glass_preserves_reflection_and_bright_edge():
    side = 710
    center = (.12 * side, .60 * side)
    matrix = cv2.getRotationMatrix2D(center, -9, 1)
    matrix[:, 2] += (116 - center[0], 70 - center[1])
    panel = np.full((140, 232, 3), .08, np.float32)
    panel[:, 60:160] += np.linspace(0, .06, 100)[None, :, None]
    panel[102:110] = .7

    def rotate():
        return cv2.warpAffine(panel, matrix, (side, side), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REPLICATE)

    original = rotate()
    assert not signature(original)
    strokes, _, _ = _strokes(False, True, 0)
    h, w = strokes.shape
    panel[66:66 + h, 39:39 + w] += np.maximum(strokes, 0)[..., None] * .24
    marked = rotate()
    assert signature(marked)
    repaired = repair_signature(None, marked, marked)
    assert not signature(repaired)
    assert np.array_equal(repaired[original > .5], original[original > .5])
    assert np.abs(repaired - original).sum() < .4 * np.abs(marked - original).sum()
