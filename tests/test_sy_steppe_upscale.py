"""Steppe Latent Upscale SY: model pick by latent channels, the 2x/4x pass plan, refusals (no torch needed)."""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import sy_steppe_upscale as m

WAN, FLUX = m.DEFAULT_FILES[16], m.DEFAULT_FILES[128]


def _raises(exc, fn, *a):
    try:
        fn(*a)
    except exc:
        return 1
    raise AssertionError("expected %s" % exc.__name__)


def run():
    n = 0
    both = {WAN, FLUX}
    assert m.pick_file(16, m.AUTO, both) == WAN; n += 1
    assert m.pick_file(128, m.AUTO, both) == FLUX; n += 1
    assert m.pick_file(16, WAN, both) == WAN; n += 1
    n += _raises(ValueError, m.pick_file, 48, m.AUTO, both)      # Wan 2.2 5B VAE: not supported
    n += _raises(ValueError, m.pick_file, 4, m.AUTO, both)       # SDXL latent
    n += _raises(ValueError, m.pick_file, 16, FLUX, both)        # wrong family picked by hand
    n += _raises(FileNotFoundError, m.pick_file, 128, m.AUTO, {WAN})
    assert m.pass_plan("2x", 0.9, 0.6) == [0.9]; n += 1
    assert m.pass_plan("4x", 0.9, 0.6) == [0.9, 0.6]; n += 1
    assert m.pass_plan("4x", -1, 0.6) == [None, 0.6]; n += 1
    n += _raises(ValueError, m.pass_plan, "8x", 0.9, 0.6)
    line = m.info_line(16, WAN, [0.9, 0.6], "120x80", "480x320", 3.04)
    assert line.startswith("Steppe 4x") and "hff 0.9, 0.6" in line and "3.0 s" in line, line; n += 1
    spec = m.SYSteppeUpscale.INPUT_TYPES()["required"]
    assert spec["model"][0][0] == m.AUTO and spec["size"][1]["default"] == "2x"; n += 1
    assert m.NODE_DISPLAY_NAME_MAPPINGS["SYSteppeUpscale"] == "Steppe Latent Upscale SY"; n += 1
    return n


if __name__ == "__main__":
    print("steppe checks: %d PASS" % run())
