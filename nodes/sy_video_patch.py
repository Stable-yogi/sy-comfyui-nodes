"""Video patch nodes SY: fill a masked area with a flat colour on every frame (Mask Colour Fill SY), build a clean
background from the clip itself (Clean Plate SY) and put a generated patch back onto the original frames only inside
the mask (Video Patch Paste SY). Together they remove a person or object from a video while the rest of every frame
stays the original footage."""
try:
    from ._sy_common import category, register
    from ._sy_hexcolour import parse_hex
    from . import _sy_mask_math as mm
except ImportError:  # run as a plain file by the selftest
    from _sy_common import category, register
    from _sy_hexcolour import parse_hex
    import _sy_mask_math as mm

PLATE_METHODS = ("median (best for people walking through)", "average (smoother, may ghost)")
ALIGN_MODES = ("off", "auto shift")
MAX_SHIFT = 64
MAX_EDGE_FRAMES = 4


# ---------------------------------------------------------------- pure helpers (no torch)

def frame_counts_text(n_orig, n_patch):
    """Pure function. Info about how the two frame counts were matched."""
    if n_orig == n_patch:
        return "%d frames." % n_orig
    n = min(n_orig, n_patch)
    return ("%d frames used: the original has %d and the patch has %d, so the longer one was cut to the shorter."
            % (n, n_orig, n_patch))


def coverage_words(pct):
    """Pure function. Plain words for how much of the picture a mask covers (0..100)."""
    if pct <= 0.0:
        return "the mask is empty"
    if pct < 0.1:
        return "the mask covers less than 0.1% of the picture"
    return "the mask covers %.1f%% of the picture" % pct


def plate_info(n_frames, hole_pct, cover_pct, method):
    """Pure function. One plain text for Clean Plate SY."""
    text = "CLEAN PLATE\n%d frames, %s, %s. " % (n_frames, method.split(" (")[0], coverage_words(cover_pct))
    if hole_pct <= 0.0:
        text += "Every masked pixel was seen free in another frame, so the plate is complete."
    else:
        text += ("%.1f%% of the picture was covered in every frame; that part was filled smoothly from its edges "
                 "(see the holes mask). The video model redraws it." % hole_pct)
    if n_frames < 8:
        text += " Few frames: the plate works best with 2 seconds or more of video."
    return text


def check_choice(value, choices, field):
    if value not in choices:
        raise ValueError("%s must be one of: %s, got %r" % (field, ", ".join(choices), value))


def shift_words(dy, dx):
    """Pure function. (dy, dx) in pixels -> plain words, e.g. 'moved 3 px up and 2 px right'."""
    parts = []
    if dy:
        parts.append("%d px %s" % (abs(dy), "down" if dy > 0 else "up"))
    if dx:
        parts.append("%d px %s" % (abs(dx), "right" if dx > 0 else "left"))
    return "none needed" if not parts else "moved " + " and ".join(parts)


def best_shift(scores):
    """Pure function. scores: dict (dy, dx) -> error. Returns the shift with the smallest error; ties keep (0, 0) first,
    then the smallest move."""
    if not scores:
        return (0, 0)
    return min(scores, key=lambda k: (scores[k], abs(k[0]) + abs(k[1]), k))


# ---------------------------------------------------------------- torch helpers

def _masks_for(mask, n, h, w):
    m = mm.t_mask3(mask)
    m = mm.t_resize_mask(m, h, w) if (m.shape[1] != h or m.shape[2] != w) else m
    return mm.t_match_batch(m, n).clamp(0.0, 1.0)


def _resize_images(images, h, w):
    import torch.nn.functional as F
    if images.shape[1] == h and images.shape[2] == w:
        return images
    x = images.movedim(-1, 1)
    x = F.interpolate(x, size=(h, w), mode="bilinear", align_corners=False)
    return x.movedim(1, -1).clamp(0.0, 1.0)


def fill_holes_smooth(img, hole, levels=8):
    """img [H,W,C], hole [H,W] (1 = unknown). Fills unknown pixels from the known ones around them
    (coarse-to-fine push-pull). Known pixels stay exactly as they are."""
    import torch
    import torch.nn.functional as F
    known = (hole < 0.5).float()
    if float(known.sum()) == 0:
        return img
    x = (img * known[..., None]).movedim(-1, 0)[None]
    k = known[None, None]
    pyr = [(x, k)]
    for _ in range(levels):
        if min(x.shape[2], x.shape[3]) < 4:
            break
        x = F.avg_pool2d(x, 2, ceil_mode=True)
        k = F.avg_pool2d(k, 2, ceil_mode=True)
        pyr.append((x, k))
    fx, fk = pyr[-1]
    filled = fx / fk.clamp(min=1e-6)
    for x, k in reversed(pyr[:-1]):
        up = F.interpolate(filled, size=x.shape[2:], mode="bilinear", align_corners=False)
        own = x / k.clamp(min=1e-6)
        filled = torch.where(k > 0.999, own, own * k + up * (1.0 - k))
    out = filled[0].movedim(0, -1)
    return torch.where(known[..., None] > 0.5, img, out)


def clean_plate(images, masks, method, threshold=0.5, rows_per_step=64):
    """images [N,H,W,C], masks [N,H,W]. Per pixel, the median (or average) of the frames where the mask is off.
    Returns (plate [H,W,C], holes [H,W]). Works in strips of rows to keep memory low."""
    import torch
    h, w, c = images.shape[1:]
    plate = torch.zeros(h, w, c, dtype=images.dtype, device=images.device)
    holes = torch.zeros(h, w, dtype=images.dtype, device=images.device)
    free_all = masks < threshold
    for y0 in range(0, h, rows_per_step):
        y1 = min(h, y0 + rows_per_step)
        px = images[:, y0:y1].float()
        free = free_all[:, y0:y1]
        seen = free.any(dim=0)
        if method.startswith("median"):
            vals = px.masked_fill(~free[..., None], float("nan"))
            strip = torch.nanmedian(vals, dim=0).values
        else:
            wgt = free[..., None].float()
            strip = (px * wgt).sum(0) / wgt.sum(0).clamp(min=1.0)
        strip = torch.nan_to_num(strip, nan=0.0)
        plate[y0:y1] = strip.to(images.dtype)
        holes[y0:y1] = (~seen).to(images.dtype)
    if float(holes.sum()) > 0:
        plate = fill_holes_smooth(plate, holes)
    return plate, holes


def _ring(mask_bin, inner, outer):
    """Band around the mask: grown by `outer` minus grown by `inner` (pixels)."""
    a = mm.t_dilate(mask_bin, int(outer)) if outer > 0 else mask_bin
    b = mm.t_dilate(mask_bin, int(inner)) if inner > 0 else mask_bin
    return (a - b).clamp(0.0, 1.0)


def _shift(images, dy, dx):
    """Moves frames by whole pixels; the edge pixels repeat into the gap."""
    import torch.nn.functional as F
    if dy == 0 and dx == 0:
        return images
    x = images.movedim(-1, 1)
    p = max(abs(dy), abs(dx))
    x = F.pad(x, (p, p, p, p), mode="replicate")
    h, w = images.shape[1], images.shape[2]
    x = x[:, :, p - dy: p - dy + h, p - dx: p - dx + w]
    return x.movedim(1, -1)


def find_shift(orig, patch, masks, max_shift):
    """One (dy, dx) for the whole clip: the move of the patch frames that best lines them up with the original
    outside the mask. Measured on up to 8 frames, at a smaller size, then refined at full size."""
    import torch
    import torch.nn.functional as F
    n = orig.shape[0]
    idx = sorted(set(int(round(i * (n - 1) / 7.0)) for i in range(8))) if n > 1 else [0]
    o = orig[idx].mean(-1, keepdim=True)
    p = patch[idx].mean(-1, keepdim=True)
    keep = (1.0 - mm.t_dilate((masks[idx] > 0.01).float(), 8))[..., None]
    scale = 4 if min(o.shape[1], o.shape[2]) >= 256 else 1

    def down(t):
        if scale == 1:
            return t
        x = t.movedim(-1, 1)
        return F.avg_pool2d(x, scale).movedim(1, -1)

    od, pd, kd = down(o), down(p), down(keep)
    r = max(1, max_shift // scale)
    scores = {}
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            sp = _shift(pd, dy, dx)
            scores[(dy, dx)] = float((((sp - od) ** 2) * kd).sum() / kd.sum().clamp(min=1.0))
    cy, cx = best_shift(scores)
    cy, cx = cy * scale, cx * scale
    if scale == 1:
        return (cy, cx)
    scores = {}
    for dy in range(cy - scale, cy + scale + 1):
        for dx in range(cx - scale, cx + scale + 1):
            if abs(dy) > max_shift or abs(dx) > max_shift:
                continue
            sp = _shift(p, dy, dx)
            scores[(dy, dx)] = float((((sp - o) ** 2) * keep).sum() / keep.sum().clamp(min=1.0))
    return best_shift(scores)


def _smooth_over_time(stats, radius):
    """stats [N, ...]: each frame becomes the average of its neighbours within `radius` frames."""
    import torch
    if radius <= 0 or stats.shape[0] < 2:
        return stats
    out = torch.empty_like(stats)
    n = stats.shape[0]
    for i in range(n):
        out[i] = stats[max(0, i - radius): min(n, i + radius + 1)].mean(0)
    return out


def colour_match_patch(orig, patch, ring, strength):
    """Per frame, shift the patch's colours so that the band around the mask matches the original
    (mean and spread per channel), steadied over 5 frames so it does not flicker."""
    if strength <= 0:
        return patch
    w = ring[..., None]
    cnt = w.sum(dim=(1, 2)).clamp(min=1.0)
    mo = (orig * w).sum(dim=(1, 2)) / cnt
    mp = (patch * w).sum(dim=(1, 2)) / cnt
    so = (((orig - mo[:, None, None]) ** 2 * w).sum(dim=(1, 2)) / cnt).sqrt()
    sp = (((patch - mp[:, None, None]) ** 2 * w).sum(dim=(1, 2)) / cnt).sqrt()
    mo, mp, so, sp = (_smooth_over_time(t, 2) for t in (mo, mp, so, sp))
    gain = (so / sp.clamp(min=1e-3)).clamp(0.5, 2.0)
    matched = (patch - mp[:, None, None]) * gain[:, None, None] + mo[:, None, None]
    has_ring = (ring.sum(dim=(1, 2)) > 16).float()[:, None, None, None]
    out = patch + (matched - patch) * strength * has_ring
    return out.clamp(0.0, 1.0)


def _fine_detail(images):
    """images minus a 2-pixel blur: the grain and fine noise."""
    import torch.nn.functional as F  # noqa: F811
    x = images.movedim(-1, 1)
    b = F.avg_pool2d(F.pad(x, (2, 2, 2, 2), mode="replicate"), 5, stride=1)
    return (x - b).movedim(1, -1)


def grain_gap(orig, patch, ring):
    """How much more grain (std of fine detail) the original has than the patch in the band around the mask."""
    w = ring[..., None]
    cnt = (w.sum() * orig.shape[-1]).clamp(min=1.0)
    go = ((_fine_detail(orig) ** 2) * w).sum() / cnt
    gp = ((_fine_detail(patch) ** 2) * w).sum() / cnt
    return float((go - gp).clamp(min=0.0).sqrt())


def add_grain(patch, amount, seed):
    import torch
    if amount <= 0:
        return patch
    g = torch.Generator(device="cpu").manual_seed(int(seed) & 0xFFFFFFFF)
    noise = torch.randn(patch.shape[:3] + (1,), generator=g).to(patch.device, patch.dtype)
    return (patch + noise * amount).clamp(0.0, 1.0)


def steady_edge(patch, alpha, frames):
    """Calms flicker at the soft edge of the patch: there the patch becomes the average of nearby frames."""
    if frames <= 0 or patch.shape[0] < 2:
        return patch
    avg = _smooth_over_time(patch, frames)
    band = (alpha * (1.0 - alpha) * 4.0).clamp(0.0, 1.0)[..., None]
    return patch * (1.0 - band) + avg * band


def edge_view(result, mask_bin, colour=(1.0, 0.1, 0.1)):
    """Result frames with the mask outline drawn on top, to check the edge."""
    import torch
    line = (mm.t_dilate(mask_bin, 2) - mask_bin).clamp(0.0, 1.0)[..., None]
    c = torch.tensor(colour, dtype=result.dtype, device=result.device)
    return result[..., :3] * (1.0 - line) + c * line


# ---------------------------------------------------------------- nodes

class SYMaskColourFill:
    DESCRIPTION = ("Fills the masked area of every frame with one flat colour, for example green to mark what a video "
                   "model should replace. One mask for all frames, or one mask per frame.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("images", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
                    "images": ("IMAGE", {"tooltip": "The frames (a video as a batch of images) or one picture."}),
                    "mask": ("MASK", {"tooltip": "White = fill with the colour. One mask for all frames, or one per frame."}),
                    "colour": ("STRING", {"default": "#" + "00ff00", "tooltip": "The fill colour as a web colour. The default is pure green."}),
                    "hard_edge": ("BOOLEAN", {"default": True, "tooltip": "On: a hard edge, every masked pixel gets the full colour. Off: a soft mask blends the colour in."}),
                },
                "optional": {
                    "threshold": ("FLOAT", {"default": 0.5, "min": 0.01, "max": 1.0, "step": 0.01, "tooltip": "With a hard edge: how bright a mask pixel must be to get filled."}),
                }}

    def run(self, images, mask, colour, hard_edge, threshold=0.5):
        import torch
        rgb = parse_hex(colour, "colour")
        n, h, w, c = images.shape
        m = _masks_for(mask, n, h, w)
        a = (m >= threshold).to(images.dtype) if hard_edge else m.to(images.dtype)
        fill = torch.tensor(list(rgb) + [1.0] * (c - 3), dtype=images.dtype, device=images.device)
        out = images * (1.0 - a[..., None]) + fill * a[..., None]
        pct = 100.0 * float(a.mean())
        info = "Filled with %s on %d frame%s; %s." % (colour.strip(), n, "" if n == 1 else "s", coverage_words(pct))
        return (out.clamp(0.0, 1.0), info)


class SYCleanPlate:
    DESCRIPTION = ("Builds a clean background from the clip itself: for every pixel it takes the frames where the mask "
                   "is off (where the person was not standing). Gives the chosen frame with the masked area filled in "
                   "(a clean first frame for the video model), the whole clean background, and a mask of the spots that "
                   "were covered in every frame. Best with a still or steady camera.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "IMAGE", "MASK", "STRING")
    RETURN_NAMES = ("clean_frame", "plate", "holes", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
                    "images": ("IMAGE", {"tooltip": "The video frames."}),
                    "mask": ("MASK", {"tooltip": "White = the person or thing to remove, one mask per frame. Grow it a little first."}),
                    "method": (list(PLATE_METHODS), {"default": PLATE_METHODS[0], "tooltip": "median: ignores people passing by. average: smoother, but a passer-by can leave a faint ghost."}),
                    "frame": ("INT", {"default": 0, "min": 0, "max": 100000, "tooltip": "Which frame to clean for the clean_frame output. 0 = the first frame."}),
                },
                "optional": {
                    "feather": ("INT", {"default": 4, "min": 0, "max": 64, "tooltip": "Soft edge in pixels where the clean background meets the frame."}),
                }}

    def run(self, images, mask, method, frame, feather=4):
        check_choice(method, PLATE_METHODS, "method")
        n, h, w = images.shape[:3]
        m = _masks_for(mask, n, h, w)
        plate, holes = clean_plate(images[..., :3], m, method)
        f = min(int(frame), n - 1)
        a = (m[f:f + 1] >= 0.5).float()
        if feather:
            a = mm.t_blur(mm.t_dilate(a, int(feather)), int(feather)).clamp(0.0, 1.0)
        a = a[0][..., None].to(images.dtype)
        clean = images[f, ..., :3] * (1.0 - a) + plate * a
        info = plate_info(n, 100.0 * float(holes.mean()), 100.0 * float((m >= 0.5).float().mean()), method)
        if int(frame) > n - 1:
            info += " Frame %d does not exist; frame %d (the last) was used." % (int(frame), n - 1)
        return (clean[None].clamp(0.0, 1.0), plate[None].clamp(0.0, 1.0), holes[None], info)


class SYVideoPatchPaste:
    DESCRIPTION = ("Puts a generated video back onto the original frames ONLY inside the mask, so the rest of every "
                   "frame stays the original footage, sharp and in its true colours. Lines the patch up, matches its "
                   "colours and grain to the original around the mask, and softens the edge. Also gives an edge check "
                   "view with the mask outline drawn in red.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("images", "edge_check", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
                    "original": ("IMAGE", {"tooltip": "The original video frames."}),
                    "patch": ("IMAGE", {"tooltip": "The generated frames (for example the video model's result). Resized to the original size by itself."}),
                    "mask": ("MASK", {"tooltip": "White = take the patch here. One mask per frame, or one for all."}),
                    "grow": ("INT", {"default": 8, "min": 0, "max": 128, "tooltip": "Grow the mask by this many pixels first, so shadows and hair edges are covered."}),
                    "feather": ("INT", {"default": 12, "min": 0, "max": 128, "tooltip": "Soft edge in pixels between the patch and the original."}),
                    "colour_match": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0, "step": 0.05, "tooltip": "Match the patch colours to the original around the mask. 0 = off, 1 = full."}),
                    "grain": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 2.0, "step": 0.05, "tooltip": "Add grain to the patch so it matches the original's grain. 1 = measured amount, 0 = none."}),
                },
                "optional": {
                    "align": (list(ALIGN_MODES), {"default": "auto shift", "tooltip": "auto shift: finds a small move that lines the patch up with the original outside the mask."}),
                    "max_shift": ("INT", {"default": 16, "min": 0, "max": MAX_SHIFT, "tooltip": "Largest move in pixels that auto shift may try."}),
                    "steady_edge_frames": ("INT", {"default": 0, "min": 0, "max": MAX_EDGE_FRAMES, "tooltip": "Calms flicker at the soft edge by averaging this many frames on each side. 0 = off."}),
                    "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF, "tooltip": "Seed of the grain. The same seed gives the same grain."}),
                }}

    def run(self, original, patch, mask, grow, feather, colour_match, grain, align="auto shift", max_shift=16,
            steady_edge_frames=0, seed=0):
        import torch
        check_choice(align, ALIGN_MODES, "align")
        n = min(original.shape[0], patch.shape[0])
        notes = [frame_counts_text(original.shape[0], patch.shape[0])]
        h, w = original.shape[1], original.shape[2]
        orig = original[:n, ..., :3].float()
        pat = _resize_images(patch[:n, ..., :3].float(), h, w)
        if patch.shape[1] != h or patch.shape[2] != w:
            notes.append("Patch resized from %dx%d to %dx%d." % (patch.shape[2], patch.shape[1], w, h))
        m = _masks_for(mask, n, h, w)
        mb = (m >= 0.5).float()
        if float(mb.sum()) == 0:
            notes.append("The mask is empty, so the original frames come out unchanged.")
            return (original[:n], edge_view(original[:n, ..., :3], mb), "VIDEO PATCH PASTE\n" + " ".join(notes))
        if align == "auto shift" and max_shift > 0:
            dy, dx = find_shift(orig, pat, mb, int(max_shift))
            pat = _shift(pat, dy, dx)
            notes.append("Auto shift: %s." % shift_words(dy, dx))
        grown = mm.t_dilate(mb, int(grow)) if grow else mb
        ring = _ring(grown, int(feather) + 2, int(feather) + 24)
        pat = colour_match_patch(orig, pat, ring, float(colour_match))
        if grain > 0:
            amount = grain_gap(orig, pat, ring) * float(grain)
            pat = add_grain(pat, amount, seed)
            notes.append("Grain added: %.4f." % amount)
        alpha = mm.t_blur(grown, int(feather)).clamp(0.0, 1.0) if feather else grown
        alpha = torch.maximum(alpha, mb)
        pat = steady_edge(pat, alpha, int(steady_edge_frames))
        out = orig * (1.0 - alpha[..., None]) + pat * alpha[..., None]
        notes.append("Patch used on %.1f%% of the picture; everything else is the original." % (100.0 * float(alpha.mean())))
        if original.shape[-1] > 3:
            out = torch.cat([out, original[:n, ..., 3:].float()], dim=-1)
        out = out.clamp(0.0, 1.0).to(original.dtype)
        return (out, edge_view(out[..., :3], grown).clamp(0.0, 1.0), "VIDEO PATCH PASTE\n" + " ".join(notes))


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "MaskColourFill", SYMaskColourFill)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "CleanPlate", SYCleanPlate)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "VideoPatchPaste", SYVideoPatchPaste)
NODE_DISPLAY_NAME_MAPPINGS["SYMaskColourFill"] = "Mask Colour Fill SY"
NODE_DISPLAY_NAME_MAPPINGS["SYCleanPlate"] = "Clean Plate SY"
NODE_DISPLAY_NAME_MAPPINGS["SYVideoPatchPaste"] = "Video Patch Paste SY"
