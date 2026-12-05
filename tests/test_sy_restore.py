import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import sy_restore as m


def _raises(fn, *args, word=""):
    try:
        fn(*args)
    except ValueError as e:
        return word in str(e)
    return False


def run():
    n = 0
    p, label = m.build_restore_prompt()
    assert "scratches" in p and "dust" in p and "black and white" in p and label == "repair"; n += 1
    assert "same person" in p and "beauty" in p; n += 1
    p, label = m.build_restore_prompt(colourise="natural colours")
    assert "natural, realistic colours" in p and label == "repair_colour"; n += 1
    p, label = m.build_restore_prompt(colourise="true to the era", era="1940s")
    assert "the 1940s" in p and label == "repair_colour_1940s"; n += 1
    p, label = m.build_restore_prompt(False, False, False, False, "off", "auto", False, False, False, False, "")
    assert p.startswith("Keep this old photograph") and label == "keep"; n += 1
    p, _ = m.build_restore_prompt(extra="the coat is green")
    assert p.endswith("the coat is green."); n += 1
    assert _raises(m.build_restore_prompt, True, True, True, True, "purple", word="colourise"); n += 1
    assert m.contrast_level(0.5) == 24.0 and m.contrast_level(1.0) < m.contrast_level(0.0); n += 1
    assert _raises(m.contrast_level, 1.5, word="strength"); n += 1
    assert m.noise_floor(24, 2) == 24.0 and m.noise_floor(24, 10) == 45.0; n += 1
    assert m.edge_limit(10) == 60.0; n += 1
    assert m.median_window(4) == 9 and m.median_window(1) == 3; n += 1
    assert _raises(m.median_window, 0, word="max_width"); n += 1
    assert m.classify_piece(3, 3, 9, 60, 40) == "speck"; n += 1
    assert m.classify_piece(200, 2, 300, 60, 40) == "line"; n += 1        # long thin scratch
    assert m.classify_piece(120, 110, 400, 60, 40) == "line"; n += 1      # diagonal crack: low fill
    assert m.classify_piece(30, 30, 800, 60, 40) == "keep"; n += 1        # solid blob = real detail
    assert m.classify_piece(0, 0, 0, 60, 40) == "keep"; n += 1
    assert "2.00%" in m.damage_info(100, 2, 1, 1, 0); n += 1
    assert m.tone_match(0.5, 0.5, 0.1, 0.6, 0.2) == 0.6; n += 1
    assert abs(m.tone_match(0.6, 0.5, 0.1, 0.5, 0.2) - 0.7) < 1e-9; n += 1
    assert m.tone_match(0.3, 0.5, 0.0, 0.4, 0.2) == 0.4; n += 1
    assert m.keep_weight(0.6) == 0.6 and m.keep_weight(0.6, 0.5) == 0.3 and m.keep_weight(1.0, 1.0, 1.0) == 0.0; n += 1
    assert _raises(m.keep_weight, 2.0, word="amount"); n += 1
    assert m.region_mode(False, False) == "whole" and m.region_mode(True, True) == "region"; n += 1
    assert m.region_mode(True, False) == "none"; n += 1  # face mask linked but no face found: keep nothing
    assert abs(m.pearson([1, 2, 3], [2, 4, 6]) - 1.0) < 1e-9; n += 1
    assert abs(m.pearson([1, 2, 3], [3, 2, 1]) + 1.0) < 1e-9; n += 1
    assert m.pearson([1, 1, 1], [1, 2, 3]) == 0.0; n += 1
    assert _raises(m.pearson, [1], [1, 2], word="same"); n += 1
    assert m.match_score(1.0, 1.0) == 100.0 and m.match_score(-0.5, -0.2) == 0.0 and m.match_score(0.8, 0.6) == 70.0; n += 1
    assert m.face_verdict([80, 50], 55) == ("WARN", 50); n += 1
    assert m.face_verdict([80, 70], 55) == ("PASS", 70); n += 1
    assert m.face_verdict([], 55) == ("NO FACE", -1.0); n += 1
    assert m.report_line("scan_02", "WARN", 48.2, 2) == "scan_02: WARN 48 (worst of 2 faces)"; n += 1
    assert m.report_line("", "NO FACE", -1, 0).startswith("picture: NO FACE"); n += 1
    text, warn = m.summarise_report(["a: PASS 80 (worst of 1 face)", "b: WARN 40 (worst of 1 face)", "c: NO FACE (x)", ""])
    assert warn == 1 and text.startswith("Face check: 3 pictures, 1 WARN, 1 no face, 1 PASS."); n += 1
    assert text.index("b: WARN") < text.index("a: PASS"); n += 1
    assert m.SYFaceMatchReport.INPUT_IS_LIST is True; n += 1
    assert m.SYScratchMask.RETURN_TYPES == ("MASK", "IMAGE", "IMAGE", "STRING"); n += 1
    return n
