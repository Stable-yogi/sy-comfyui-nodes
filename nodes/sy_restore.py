"""Old photo restore nodes: Restore Prompt SY, Scratch Mask SY, Keep Original Detail SY, Face Match Check SY,
Face Match Report SY. Chain: Scratch Mask SY (cleaned) -> edit model with Restore Prompt SY -> Keep Original Detail SY
-> Face Match Check SY. Pure functions hold the rules; the picture work runs inside run()."""
try:
    from ._sy_common import category, register
except ImportError:  # run as a plain file by the selftest
    from _sy_common import category, register

COLOURISE = ("off", "natural colours", "true to the era")
ERAS = ("auto", "1900s", "1910s", "1920s", "1930s", "1940s", "1950s", "1960s", "1970s")
OUTPUT_SIZES = ("AI result size", "original size")
FILL_METHODS = ("smooth fill", "off")
MARKS = ("both", "light marks", "dark marks")
VERDICTS = ("PASS", "WARN", "NO FACE")
NEED_CV2 = ("this node needs the opencv package; add it with python -m pip install "
            "opencv-python-headless using the python of your ComfyUI")


def check_choice(value, choices, field):
    if value not in choices:
        raise ValueError("%s must be one of: %s, got %r" % (field, ", ".join(choices), value))
    return value


def check_range(value, lo, hi, field):
    v = float(value)
    if v < lo or v > hi:
        raise ValueError("%s must be from %s to %s, got %s" % (field, lo, hi, value))
    return v


# ---------------------------------------------------------------- Restore Prompt SY

def build_restore_prompt(repair=True, dust=True, fading=True, blur=True, colourise="off", era="auto",
                         keep_face=True, keep_clothes=True, no_new_things=True, no_retouch=True, extra=""):
    """Pure function. Returns (prompt, label). The prompt is plain instruction text for an image edit model;
    the label is a short file name part like 'repair_colour'."""
    check_choice(colourise, COLOURISE, "colourise")
    check_choice(era, ERAS, "era")
    fixes = []
    if repair:
        fixes.append("repair the scratches, cracks, tears and folds")
    if dust:
        fixes.append("remove the dust spots and specks")
    if fading:
        fixes.append("bring back the faded contrast and tones")
    if blur:
        fixes.append("make the soft, blurry parts sharp and clear")
    parts = []
    if fixes:
        parts.append("Restore this old photograph: " + ", ".join(fixes) + ".")
    else:
        parts.append("Keep this old photograph as it is.")
    if colourise == "natural colours":
        parts.append("Colourise it with natural, realistic colours: true skin tones, real fabric and sky colours.")
    elif colourise == "true to the era":
        when = "its time" if era == "auto" else "the " + era
        parts.append("Colourise it with colours true to %s: the clothes, dyes and colour film look of that period, "
                     "with true skin tones." % when)
    else:
        parts.append("Keep it black and white (or its own tint); do not add colour.")
    keeps = []
    if keep_face:
        keeps.append("keep every face, its features and its expression exactly the same person")
    if keep_clothes:
        keeps.append("keep the clothes, hair and background the same")
    if no_new_things:
        keeps.append("do not add or remove any objects or people")
    if no_retouch:
        keeps.append("no beauty retouching, keep the natural skin texture and age")
    if keeps:
        sentence = "; ".join(keeps)
        parts.append(sentence[0].upper() + sentence[1:] + ".")
    extra = (extra or "").strip()
    if extra:
        parts.append(extra if extra.endswith((".", "!", "?")) else extra + ".")
    label_bits = []
    if fixes:
        label_bits.append("repair")
    if colourise != "off":
        label_bits.append("colour" if colourise == "natural colours" else "colour_" + (era if era != "auto" else "era"))
    label = "_".join(label_bits) or "keep"
    return " ".join(parts), label


class SYRestorePrompt:
    DESCRIPTION = ("Builds the instruction text for restoring an old photo with an image edit model. Tick what to fix, "
                   "pick colour or black and white. Gives the prompt and a short label for the file name.")
    CATEGORY = category("Text")
    FUNCTION = "run"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("prompt", "label")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "repair_damage": ("BOOLEAN", {"default": True, "tooltip": "Fix scratches, cracks, tears and folds."}),
                "remove_dust": ("BOOLEAN", {"default": True, "tooltip": "Remove dust spots and small specks."}),
                "fix_fading": ("BOOLEAN", {"default": True, "tooltip": "Bring back contrast and tones that faded."}),
                "sharpen_blur": ("BOOLEAN", {"default": True, "tooltip": "Ask for soft, blurry parts to become clear."}),
                "colourise": (list(COLOURISE), {"default": "off", "tooltip": "off keeps black and white. natural = real-life colours. true to the era = colours of that period."}),
                "era": (list(ERAS), {"default": "auto", "tooltip": "Only for 'true to the era': the decade the photo comes from."}),
                "keep_face": ("BOOLEAN", {"default": True, "tooltip": "Tell the model to keep each face the same person with the same expression."}),
                "keep_clothes_background": ("BOOLEAN", {"default": True, "tooltip": "Tell the model to keep clothes, hair and background."}),
                "no_new_things": ("BOOLEAN", {"default": True, "tooltip": "Tell the model not to add or remove objects or people."}),
                "no_beauty_retouch": ("BOOLEAN", {"default": True, "tooltip": "Tell the model to keep skin texture and age, no smoothing."}),
            },
            "optional": {
                "extra": ("STRING", {"default": "", "multiline": True, "tooltip": "Your own words added at the end, for example 'the coat is dark green'."}),
            },
        }

    def run(self, repair_damage, remove_dust, fix_fading, sharpen_blur, colourise, era, keep_face,
            keep_clothes_background, no_new_things, no_beauty_retouch, extra=""):
        return build_restore_prompt(repair_damage, remove_dust, fix_fading, sharpen_blur, colourise, era, keep_face,
                                    keep_clothes_background, no_new_things, no_beauty_retouch, extra)


# ---------------------------------------------------------------- Scratch Mask SY

def contrast_level(strength):
    """Pure function. Strength 0..1 -> how much brighter or darker than its neighbours (0..255) a pixel must be.
    0.5 gives 24; higher strength finds fainter damage."""
    s = check_range(strength, 0.0, 1.0, "strength")
    return round(60.0 - 72.0 * s, 2)


def noise_floor(level, noise_sigma):
    """Pure function. Grainy scans need a higher bar: never below 4.5 times the grain's own spread."""
    return round(max(float(level), 4.5 * float(noise_sigma)), 2)


def edge_limit(level):
    """Pure function. Where the smoothed picture changes faster than this, it is real detail (an outline), not damage."""
    return 6.0 * float(level)


def median_window(max_width):
    """Pure function. Width of the damage in pixels -> odd median window that is wider than the damage."""
    w = int(max_width)
    if w < 1 or w > 64:
        raise ValueError("max_width must be from 1 to 64 pixels, got %s" % max_width)
    k = 2 * w + 1
    return k if k % 2 == 1 else k + 1


def classify_piece(width, height, area, max_speck, min_line):
    """Pure function. One connected piece of the found pixels -> 'speck', 'line' or 'keep' (real picture detail).
    A speck is small. A line is long and thin: long side >= min_line and it fills under a third of its box."""
    if area <= 0:
        return "keep"
    long_side = max(width, height)
    fill = area / float(max(1, width * height))
    if area <= max_speck:
        return "speck"
    if long_side >= min_line and (fill < 0.34 or min(width, height) <= 3):
        return "line"
    return "keep"


def damage_info(total_px, damaged_px, specks, lines, torn):
    """Pure function. A short line about what was found."""
    pct = 100.0 * damaged_px / float(max(1, total_px))
    return "Damage %.2f%% of the picture: %d specks, %d lines, %d torn edge parts." % (pct, specks, lines, torn)


def _work_scale(h, w, max_side=2048):
    m = max(h, w)
    return 1.0 if m <= max_side else max_side / float(m)


def find_damage(gray, strength, max_width, min_line, max_speck, torn_edges, cv2, np, marks="both"):
    """gray: uint8 array (H, W). Returns (mask float32 0/1 at the same size, specks, lines, torn).
    Light marks = brighter than what a wider brush would leave (top-hat), dark marks the same way round."""
    check_choice(marks, MARKS, "marks")
    h, w = gray.shape
    sc = _work_scale(h, w)
    small = gray if sc >= 1.0 else cv2.resize(gray, (max(1, int(w * sc)), max(1, int(h * sc))), interpolation=cv2.INTER_AREA)
    k = median_window(max(1, int(round(max_width * sc))))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    grain = float(np.median(np.abs(small.astype(np.int16) - cv2.medianBlur(small, 3).astype(np.int16)))) * 1.4826
    level = noise_floor(contrast_level(strength), grain)
    base = cv2.morphologyEx(cv2.morphologyEx(small, cv2.MORPH_OPEN, ker), cv2.MORPH_CLOSE, ker)
    smooth = cv2.GaussianBlur(base, (0, 0), 2.0).astype(np.float32)
    edges = np.abs(cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3)) + np.abs(cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3))
    flat = cv2.dilate(edges, np.ones((3, 3), np.uint8)) < edge_limit(level)
    hits = np.zeros(small.shape, dtype=np.uint8)
    if marks in ("both", "light marks"):
        hits |= (cv2.morphologyEx(small, cv2.MORPH_TOPHAT, ker) > level).astype(np.uint8)
    if marks in ("both", "dark marks"):
        hits |= (cv2.morphologyEx(small, cv2.MORPH_BLACKHAT, ker) > level * 1.25).astype(np.uint8)
    hits = hits & flat.astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(hits, connectivity=8)
    means = np.bincount(labels.ravel(), weights=small.ravel().astype(np.float64), minlength=n) / np.maximum(1, stats[:, 4])
    bright = float(np.percentile(small, 90))
    keep = np.zeros(n, dtype=np.uint8)
    specks = lines = 0
    ml = max(4, int(round(min_line * sc)))
    msp = max(1, int(round(max_speck * sc * sc)))
    for i in range(1, n):
        kind = classify_piece(int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4]), msp, ml)
        if kind == "keep" and marks != "dark marks" and means[i] >= bright:
            kind = "speck"  # a white flake: wider than a speck but as bright as bare paper
        if kind == "speck":
            specks += 1
            keep[i] = 1
        elif kind == "line":
            lines += 1
            keep[i] = 1
    mask = keep[labels]
    torn = 0
    if torn_edges:
        white = (small >= 235).astype(np.uint8)
        n2, lab2, st2, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
        sh, sw = small.shape
        min_area = max(16, int(0.0005 * sh * sw))
        for i in range(1, n2):
            x, y, bw, bh, area = [int(v) for v in st2[i]]
            touches = x == 0 or y == 0 or x + bw >= sw or y + bh >= sh
            if touches and area >= min_area:
                mask[lab2 == i] = 1
                torn += 1
    if sc < 1.0:
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    return mask.astype(np.float32), specks, lines, torn


def find_changes(gray, restored_gray, strength, cv2, np):
    """Damage from what the edit model repaired: places where the fine light pattern of the original differs from the
    restored picture. Both uint8 (H, W), same size. Broad changes (colour, fading fixed) are ignored."""
    o = gray.astype(np.float32)
    r = restored_gray.astype(np.float32)
    o = tone_match(o, float(o.mean()), float(o.std()), float(r.mean()), float(r.std()))
    side = max(gray.shape)
    sig = max(2.0, side / 400.0)
    fine_o = cv2.GaussianBlur(o, (0, 0), 0.8) - cv2.GaussianBlur(o, (0, 0), sig * 4)
    fine_r = cv2.GaussianBlur(r, (0, 0), 0.8) - cv2.GaussianBlur(r, (0, 0), sig * 4)
    d = np.abs(fine_o - fine_r)
    grain = float(np.median(d)) * 1.4826
    level = noise_floor(contrast_level(strength), grain)
    hits = (d > level).astype(np.uint8)
    hits = cv2.morphologyEx(hits, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(hits, connectivity=8)
    keep = (stats[:, 4] >= max(4, int(side / 600))).astype(np.uint8)
    keep[0] = 0
    return keep[labels].astype(np.float32), int(keep.sum())


class SYScratchMask:
    DESCRIPTION = ("Finds thin scratches, cracks, dust specks and torn white corners on an old photo scan. Gives a mask, "
                   "a red preview of the damage and a cleaned picture with the damage filled from its surroundings.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("MASK", "IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("mask", "preview", "cleaned", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE", {"tooltip": "The scanned photo (or a batch)."}),
                "strength": ("FLOAT", {"default": 0.3, "min": 0.0, "max": 1.0, "step": 0.05, "tooltip": "Higher finds fainter damage but may also mark fine real detail."}),
                "marks": (list(MARKS), {"default": "light marks", "tooltip": "light marks = white scratches, dust and flakes (most prints). dark marks = dark dust and hairs."}),
                "max_width": ("INT", {"default": 6, "min": 1, "max": 64, "tooltip": "Widest scratch or speck to find, in pixels."}),
                "min_line_length": ("INT", {"default": 40, "min": 4, "max": 4096, "tooltip": "A thin mark at least this long (pixels) counts as a scratch."}),
                "max_speck_area": ("INT", {"default": 60, "min": 1, "max": 10000, "tooltip": "Spots up to this many pixels count as dust."}),
                "torn_edges": ("BOOLEAN", {"default": True, "tooltip": "Also mark white torn or missing parts that touch the picture edge."}),
                "grow": ("INT", {"default": 2, "min": 0, "max": 64, "tooltip": "Pixels added around every found mark."}),
                "fill": (list(FILL_METHODS), {"default": "smooth fill", "tooltip": "smooth fill paints the marks from their surroundings for the cleaned output. off returns the picture unchanged."}),
            },
            "optional": {
                "restored": ("IMAGE", {"tooltip": "Optional: the AI-restored picture. Then the mask shows what the AI repaired (more reliable than the scan alone)."}),
            },
        }

    def run(self, image, strength, marks, max_width, min_line_length, max_speck_area, torn_edges, grow, fill, restored=None):
        import torch
        try:
            import cv2
            import numpy as np
        except ImportError:
            raise ValueError(NEED_CV2)
        check_choice(fill, FILL_METHODS, "fill")
        check_choice(marks, MARKS, "marks")
        contrast_level(strength)
        median_window(max_width)
        masks, previews, cleaned, infos = [], [], [], []
        for n in range(int(image.shape[0])):
            rgb = (image[n, :, :, :3].detach().cpu().clamp(0, 1) * 255.0).round().to(torch.uint8).numpy()
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            if restored is not None:
                rr = (restored[n % int(restored.shape[0]), :, :, :3].detach().cpu().clamp(0, 1) * 255.0).round().to(torch.uint8).numpy()
                rg = cv2.cvtColor(rr, cv2.COLOR_RGB2GRAY)
                if rg.shape != gray.shape:
                    rg = cv2.resize(rg, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_AREA)
                mask, sp = find_changes(gray, rg, strength, cv2, np)
                li = to = 0
            else:
                mask, sp, li, to = find_damage(gray, strength, max_width, min_line_length, max_speck_area, torn_edges, cv2, np, marks)
            if grow > 0:
                k = 2 * int(grow) + 1
                mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
            m8 = (mask > 0.5).astype(np.uint8)
            if fill == "smooth fill" and m8.any():
                fixed = cv2.inpaint(np.ascontiguousarray(rgb), m8, 5, cv2.INPAINT_TELEA)
            else:
                fixed = rgb
            red = rgb.astype(np.float32).copy()
            red[m8 > 0] = red[m8 > 0] * 0.35 + np.array([255.0, 30.0, 30.0], dtype=np.float32) * 0.65
            masks.append(torch.from_numpy(mask.astype(np.float32)))
            previews.append(torch.from_numpy(red / 255.0))
            cleaned.append(torch.from_numpy(fixed.astype(np.float32) / 255.0))
            infos.append(damage_info(m8.size, int(m8.sum()), sp, li, to))
        return (torch.stack(masks), torch.stack(previews).to(image.dtype), torch.stack(cleaned).to(image.dtype),
                "\n".join(infos))


# ---------------------------------------------------------------- Keep Original Detail SY

def tone_match(value, mean_from, std_from, mean_to, std_to):
    """Pure function. Moves a value from one brightness spread to another (mean and spread copied)."""
    if std_from <= 1e-6:
        return mean_to
    return (value - mean_from) * (std_to / std_from) + mean_to


def region_mode(connected, has_marks):
    """Pure function. Not connected = whole picture; connected but empty (no face found) = nothing; else the region."""
    if not connected:
        return "whole"
    return "region" if has_marks else "none"


def keep_weight(amount, region=1.0, damage=0.0):
    """Pure function. How much of the original's light to use at one pixel: amount inside the region, never on damage."""
    a = check_range(amount, 0.0, 1.0, "amount")
    return a * max(0.0, min(1.0, region)) * (1.0 - max(0.0, min(1.0, damage)))


def _to_ycc(t):
    r, g, b = t[..., 0], t[..., 1], t[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return y, (b - y) * 0.564, (r - y) * 0.713


def _from_ycc(y, cb, cr):
    import torch
    r = y + 1.403 * cr
    b = y + 1.773 * cb
    g = (y - 0.299 * r - 0.114 * b) / 0.587
    return torch.stack([r, g, b], dim=-1).clamp(0.0, 1.0)


def _resize(t, h, w):
    import torch.nn.functional as F
    if t.shape[1] == h and t.shape[2] == w:
        return t
    x = t.permute(0, 3, 1, 2)
    return F.interpolate(x, size=(h, w), mode="bicubic", align_corners=False).clamp(0, 1).permute(0, 2, 3, 1)


def _resize_mask(m, h, w):
    import torch.nn.functional as F
    if m.dim() == 2:
        m = m.unsqueeze(0)
    if m.shape[1] == h and m.shape[2] == w:
        return m
    return F.interpolate(m.unsqueeze(1).float(), size=(h, w), mode="bilinear", align_corners=False).squeeze(1)


def _soften(m, px):
    import torch.nn.functional as F
    if px <= 0:
        return m
    k = 2 * int(px) + 1
    x = m.unsqueeze(1)
    x = F.avg_pool2d(F.pad(x, (px, px, px, px), mode="replicate"), k, stride=1)
    x = F.avg_pool2d(F.pad(x, (px, px, px, px), mode="replicate"), k, stride=1)
    return x.squeeze(1)


class SYKeepOriginalDetail:
    DESCRIPTION = ("Takes the light and fine detail from the original photo and the colour from the AI result, so faces "
                   "stay the same person while still getting colour. Can work only inside a face mask.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "original": ("IMAGE", {"tooltip": "The old photo, best after cleaning (Scratch Mask SY cleaned output)."}),
                "ai_result": ("IMAGE", {"tooltip": "The restored or colourised picture from the edit model."}),
                "amount": ("FLOAT", {"default": 0.6, "min": 0.0, "max": 1.0, "step": 0.05, "tooltip": "0 keeps the AI light. 1 uses the original's light fully."}),
                "match_tones": ("BOOLEAN", {"default": True, "tooltip": "On: the original's light is first brought to the AI's brightness and contrast, so fading stays fixed."}),
                "output_size": (list(OUTPUT_SIZES), {"default": "AI result size", "tooltip": "original size keeps the scan's full pixels (colour is stretched to fit)."}),
                "feather": ("INT", {"default": 12, "min": 0, "max": 256, "tooltip": "Soft edge in pixels for the region and damage masks."}),
            },
            "optional": {
                "region": ("MASK", {"tooltip": "Only use the original's light here, e.g. a face mask from Face Detect SY. Not linked = whole picture; empty = none."}),
                "damage": ("MASK", {"tooltip": "Never take the original's light here, for example the Scratch Mask SY mask."}),
            },
        }

    def run(self, original, ai_result, amount, match_tones, output_size, feather, region=None, damage=None):
        import torch
        check_choice(output_size, OUTPUT_SIZES, "output_size")
        keep_weight(amount)
        n = max(int(original.shape[0]), int(ai_result.shape[0]))
        if output_size == "AI result size":
            h, w = int(ai_result.shape[1]), int(ai_result.shape[2])
        else:
            h, w = int(original.shape[1]), int(original.shape[2])
        orig = _resize(original[..., :3].float(), h, w)
        ai = _resize(ai_result[..., :3].float(), h, w)
        weight = torch.full((n, h, w), float(amount))
        mode = region_mode(region is not None, region is not None and float(region.max()) > 0.0)
        if mode == "none":
            weight = weight * 0.0
        elif mode == "region":
            r = _soften(_resize_mask(region, h, w).clamp(0, 1), feather)
            weight = weight * r[torch.arange(n) % r.shape[0]]
        if damage is not None and float(damage.max()) > 0.0:
            d = _soften(_resize_mask(damage, h, w).clamp(0, 1), max(1, feather // 3))
            weight = weight * (1.0 - d[torch.arange(n) % d.shape[0]])
        out = []
        for i in range(n):
            yo, _, _ = _to_ycc(orig[i % orig.shape[0]])
            ya, cb, cr = _to_ycc(ai[i % ai.shape[0]])
            if match_tones:
                yo = tone_match(yo, float(yo.mean()), float(yo.std()), float(ya.mean()), float(ya.std()))
            y = ya + (yo - ya) * weight[i]
            out.append(_from_ycc(y.clamp(0, 1), cb, cr))
        if mode == "none":
            info = "The region is empty (for example no face found): the AI result is kept as it is, at %dx%d." % (w, h)
        else:
            info = "Kept %d%% of the original light%s at %dx%d%s." % (
                round(amount * 100), " inside the region" if mode == "region" else "", w, h,
                ", tones matched to the AI result" if match_tones else "")
        return (torch.stack(out).to(ai_result.dtype), info)


# ---------------------------------------------------------------- Face Match Check SY

def pearson(a, b):
    """Pure function. Correlation of two equal-length number lists, -1..1 (0 if one list is flat)."""
    if len(a) != len(b) or not a:
        raise ValueError("pearson needs two lists of the same, non-zero length (%d and %d)" % (len(a), len(b)))
    ma = sum(a) / len(a)
    mb = sum(b) / len(b)
    sab = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    saa = sum((x - ma) ** 2 for x in a)
    sbb = sum((y - mb) ** 2 for y in b)
    if saa <= 1e-12 or sbb <= 1e-12:
        return 0.0
    return sab / (saa * sbb) ** 0.5


def match_score(shape_corr, edge_corr):
    """Pure function. Two correlations (-1..1) -> one score 0..100. Shape = blurred light pattern, edge = outline pattern."""
    s = 0.5 * max(0.0, shape_corr) + 0.5 * max(0.0, edge_corr)
    return round(100.0 * min(1.0, s), 1)


def face_verdict(scores, threshold):
    """Pure function. Scores of every face -> (verdict, worst score). No faces = 'NO FACE' and -1."""
    check_range(threshold, 0, 100, "threshold")
    if not scores:
        return "NO FACE", -1.0
    worst = min(scores)
    return ("PASS" if worst >= threshold else "WARN"), worst


def report_line(name, verdict, worst, faces):
    """Pure function. One line for the batch list."""
    check_choice(verdict, VERDICTS, "verdict")
    name = (name or "picture").strip() or "picture"
    if verdict == "NO FACE":
        return "%s: NO FACE (no face found to compare)" % name
    return "%s: %s %.0f (worst of %d face%s)" % (name, verdict, worst, faces, "" if faces == 1 else "s")


def summarise_report(lines):
    """Pure function. Lines from Face Match Check SY -> (text, warn_count). WARN lines come first."""
    lines = [str(x).strip() for x in lines if str(x).strip()]
    warn = [x for x in lines if ": WARN" in x]
    noface = [x for x in lines if ": NO FACE" in x]
    ok = [x for x in lines if x not in warn and x not in noface]
    head = "Face check: %d picture%s, %d WARN, %d no face, %d PASS." % (len(lines), "" if len(lines) == 1 else "s", len(warn), len(noface), len(ok))
    body = []
    if warn:
        body += ["", "CHECK THESE (the person may have changed):"] + warn
    if noface:
        body += ["", "No face found:"] + noface
    if ok:
        body += ["", "PASS:"] + ok
    return "\n".join([head] + body), len(warn)


def _face_vectors(crop, cv2, np):
    """crop: uint8 gray. -> (shape vector, edge vector) as float lists, size-free."""
    g = cv2.resize(crop, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    g = (g - g.mean()) / (g.std() + 1e-6)
    shape = cv2.GaussianBlur(g, (0, 0), 2.0)
    gx = cv2.Sobel(cv2.GaussianBlur(g, (0, 0), 1.0), cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(cv2.GaussianBlur(g, (0, 0), 1.0), cv2.CV_32F, 0, 1, ksize=3)
    edge = np.sqrt(gx * gx + gy * gy)
    return shape.ravel(), edge.ravel()


def _corr(a, b, np):
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return 0.0 if d <= 1e-9 else float((a * b).sum() / d)


class SYFaceMatchCheck:
    DESCRIPTION = ("Finds the faces in the before picture and compares each one with the same place in the after "
                   "picture. Gives a likeness score 0-100 and PASS or WARN, so a batch can flag photos where the person changed.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("FLOAT", "STRING", "STRING", "IMAGE")
    RETURN_NAMES = ("score", "verdict", "report_line", "faces")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "before": ("IMAGE", {"tooltip": "The original photo."}),
                "after": ("IMAGE", {"tooltip": "The restored photo. Same framing as before (any size)."}),
                "threshold": ("FLOAT", {"default": 55.0, "min": 0.0, "max": 100.0, "step": 1.0, "tooltip": "Faces scoring under this give WARN."}),
                "min_face": ("INT", {"default": 40, "min": 8, "max": 1024, "tooltip": "Faces smaller than this (pixels, in the before picture) are skipped."}),
                "max_faces": ("INT", {"default": 12, "min": 1, "max": 64, "tooltip": "Compare at most this many faces (biggest first)."}),
            },
            "optional": {
                "name": ("STRING", {"default": "", "tooltip": "Picture name for the report line, for example the file name."}),
            },
        }

    def run(self, before, after, threshold, min_face, max_faces, name=""):
        import torch
        try:
            import cv2
            import numpy as np
        except ImportError:
            raise ValueError(NEED_CV2)
        try:
            from .sy_face_detect import detect_haar
        except ImportError:
            from sy_face_detect import detect_haar
        check_range(threshold, 0, 100, "threshold")
        b = (before[0, :, :, :3].detach().cpu().clamp(0, 1) * 255.0).round().to(torch.uint8).numpy()
        a = (after[0, :, :, :3].detach().cpu().clamp(0, 1) * 255.0).round().to(torch.uint8).numpy()
        bh, bw = b.shape[:2]
        a = cv2.resize(a, (bw, bh), interpolation=cv2.INTER_AREA) if a.shape[:2] != (bh, bw) else a
        gb = cv2.cvtColor(b, cv2.COLOR_RGB2GRAY)
        ga = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
        boxes, _ = detect_haar(cv2, np.ascontiguousarray(b[:, :, ::-1]), 0.5, int(min_face))
        boxes = [tuple(int(round(v)) for v in bx) for bx in boxes]
        boxes = [bx for bx in boxes if min(bx[2] - bx[0], bx[3] - bx[1]) >= min_face]
        boxes = sorted(boxes, key=lambda bx: -(bx[2] - bx[0]) * (bx[3] - bx[1]))[:int(max_faces)]
        scores, tiles = [], []
        for (x0, y0, x1, y1) in boxes:
            cb, ca = gb[y0:y1, x0:x1], ga[y0:y1, x0:x1]
            if cb.size == 0:
                continue
            sb, eb = _face_vectors(cb, cv2, np)
            sa, ea = _face_vectors(ca, cv2, np)
            scores.append(match_score(_corr(sb, sa, np), _corr(eb, ea, np)))
            pair = np.concatenate([cv2.resize(b[y0:y1, x0:x1], (128, 128)), cv2.resize(a[y0:y1, x0:x1], (128, 128))], axis=1)
            tiles.append(pair)
        verdict, worst = face_verdict(scores, threshold)
        line = report_line(name, verdict, worst, len(scores))
        if tiles:
            strip = np.concatenate(tiles[:6], axis=0)
        else:
            strip = np.zeros((128, 256, 3), dtype=np.uint8)
        faces = torch.from_numpy(strip.astype(np.float32) / 255.0)[None, ...]
        return (float(worst), verdict, line, faces)


class SYFaceMatchReport:
    DESCRIPTION = ("Collects the report lines of Face Match Check SY from a whole folder run into one list, "
                   "WARN pictures first. Connect the text to Save Text SY to keep it.")
    CATEGORY = category("Text")
    FUNCTION = "run"
    RETURN_TYPES = ("STRING", "INT")
    RETURN_NAMES = ("report", "warn_count")
    INPUT_IS_LIST = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"report_lines": ("STRING", {"forceInput": True, "tooltip": "The report_line output of Face Match Check SY."})}}

    def run(self, report_lines):
        items = report_lines if isinstance(report_lines, (list, tuple)) else [report_lines]
        flat = []
        for x in items:
            flat.extend(str(x).splitlines())
        text, warn = summarise_report(flat)
        return (text, warn)


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "RestorePrompt", SYRestorePrompt)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "ScratchMask", SYScratchMask)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "KeepOriginalDetail", SYKeepOriginalDetail)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "FaceMatchCheck", SYFaceMatchCheck)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "FaceMatchReport", SYFaceMatchReport)
NODE_DISPLAY_NAME_MAPPINGS["SYRestorePrompt"] = "Restore Prompt SY"
NODE_DISPLAY_NAME_MAPPINGS["SYScratchMask"] = "Scratch Mask SY"
NODE_DISPLAY_NAME_MAPPINGS["SYKeepOriginalDetail"] = "Keep Original Detail SY"
NODE_DISPLAY_NAME_MAPPINGS["SYFaceMatchCheck"] = "Face Match Check SY"
NODE_DISPLAY_NAME_MAPPINGS["SYFaceMatchReport"] = "Face Match Report SY"
