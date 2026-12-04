import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import sy_video_patch as m


def _raises(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return True
    return False


def run():
    n = 0
    # pure helpers
    assert m.frame_counts_text(10, 10) == "10 frames."; n += 1
    assert "8 frames used" in m.frame_counts_text(8, 12); n += 1
    assert m.coverage_words(0) == "the mask is empty"; n += 1
    assert "12.5%" in m.coverage_words(12.5); n += 1
    assert "complete" in m.plate_info(48, 0.0, 5.0, m.PLATE_METHODS[0]); n += 1
    assert "filled smoothly" in m.plate_info(48, 2.0, 5.0, m.PLATE_METHODS[0]); n += 1
    assert "Few frames" in m.plate_info(4, 0.0, 5.0, m.PLATE_METHODS[1]); n += 1
    assert m.best_shift({(0, 0): 1.0, (1, 0): 0.5, (0, 2): 0.5}) == (1, 0); n += 1
    assert m.best_shift({(0, 0): 0.5, (1, 0): 0.5}) == (0, 0); n += 1
    assert m.best_shift({}) == (0, 0); n += 1
    assert m.shift_words(0, 0) == "none needed" and m.shift_words(2, -1) == "moved 2 px down and 1 px left"; n += 1
    assert _raises(m.check_choice, "x", m.ALIGN_MODES, "align"); n += 1
    # node shapes
    for cls, ins in ((m.SYMaskColourFill, {"images", "mask", "colour", "hard_edge"}),
                     (m.SYCleanPlate, {"images", "mask", "method", "frame"}),
                     (m.SYVideoPatchPaste, {"original", "patch", "mask", "grow", "feather", "colour_match", "grain"})):
        assert set(cls.INPUT_TYPES()["required"]) == ins, cls; n += 1
    assert m.NODE_DISPLAY_NAME_MAPPINGS["SYVideoPatchPaste"] == "Video Patch Paste SY"; n += 1
    assert m.NODE_DISPLAY_NAME_MAPPINGS["SYCleanPlate"] == "Clean Plate SY"; n += 1
    assert m.NODE_DISPLAY_NAME_MAPPINGS["SYMaskColourFill"] == "Mask Colour Fill SY"; n += 1
    try:
        import torch
    except ImportError:
        return n
    # a fake clip: a textured background, a dark square walks from left to right
    g = torch.Generator().manual_seed(1)
    bg = torch.rand(1, 64, 96, 3, generator=g) * 0.6 + 0.2
    frames, masks = [], []
    for i in range(12):
        f = bg.clone()[0]
        mk = torch.zeros(64, 96)
        x = 4 + i * 7
        f[20:44, x:x + 14] = 0.05
        mk[18:46, x - 2:x + 16] = 1.0
        frames.append(f)
        masks.append(mk)
    vid = torch.stack(frames)
    msk = torch.stack(masks)
    # colour fill
    out, info = m.SYMaskColourFill().run(vid, msk, "#00ff00", True)
    assert out.shape == vid.shape and torch.allclose(out[0, 30, 10], torch.tensor([0.0, 1.0, 0.0])); n += 1
    assert torch.equal(out[0, 0, 90], vid[0, 0, 90]) and "12 frames" in info; n += 1
    assert _raises(m.SYMaskColourFill().run, vid, msk, "green", True); n += 1
    # clean plate: the square walked away, so the background comes back exactly
    clean, plate, holes, info = m.SYCleanPlate().run(vid, msk, m.PLATE_METHODS[0], 0, 0)
    assert clean.shape == (1, 64, 96, 3) and plate.shape == (1, 64, 96, 3) and holes.shape == (1, 64, 96); n += 1
    assert float((clean[0] - bg[0]).abs().max()) < 1e-5, float((clean[0] - bg[0]).abs().max()); n += 1
    assert float(holes.sum()) == 0 and "complete" in info; n += 1
    still = msk.clone(); still[:] = msk[0]
    _, plate2, holes2, info2 = m.SYCleanPlate().run(vid, still, m.PLATE_METHODS[1], 0, 0)
    assert float(holes2.sum()) > 0 and "filled smoothly" in info2; n += 1
    assert float(plate2.min()) >= 0.0 and float(plate2.max()) <= 1.0; n += 1
    # paste back: patch is the clean background, moved 3 px down and 2 px left, a bit brighter
    patch = m._shift(bg.repeat(12, 1, 1, 1), 3, -2) + 0.08
    res, edge, info = m.SYVideoPatchPaste().run(vid, patch.clamp(0, 1), msk, 2, 2, 1.0, 0.0, "auto shift", 8, 0, 0)
    assert "moved 3 px up and 2 px right" in info, info; n += 1
    far = 1.0 - m.mm.t_dilate(msk, 6)
    assert float(((res - vid).abs() * far[..., None]).max()) < 1e-6; n += 1  # outside the mask: original pixels
    inside = (msk[3] > 0.5)
    err = float((res[3][inside] - bg[0][inside]).abs().mean())
    assert err < 0.03, err; n += 1  # inside: the background, colours matched back
    assert edge.shape == res.shape; n += 1
    # empty mask: unchanged
    res2, _, info2 = m.SYVideoPatchPaste().run(vid, patch.clamp(0, 1), torch.zeros(64, 96), 2, 2, 1.0, 1.0)
    assert torch.equal(res2, vid) and "empty" in info2; n += 1
    # different sizes and lengths, grain and steady edge
    small = torch.nn.functional.interpolate(bg.movedim(-1, 1), size=(32, 48)).movedim(1, -1).repeat(10, 1, 1, 1)
    res3, _, info3 = m.SYVideoPatchPaste().run(vid, small, msk, 4, 6, 0.5, 1.0, "off", 0, 2, 5)
    assert res3.shape == (10, 64, 96, 3) and "resized" in info3 and "10 frames used" in info3; n += 1
    return n
