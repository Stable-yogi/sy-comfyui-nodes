"""Two nodes that give a new character the moves of a real video, at any length the computer's memory can hold.
H3 Motion Guide SY hides the old person behind a grey depth shape. H3 Long Motion SY draws the video in windows of the same
size, so card memory stays flat. Each window opens on the kept latent end of the window before it."""
try:
    from ._sy_common import category, register
    from . import _sy_h3chain_engine as engine
    from ._sy_h3_logic import require_h3_model
    from ._sy_h3chain_common import FPS, SEED_PRIME, SEED_MOD, generation_length
except ImportError:  # run as a plain file by the selftest
    from _sy_common import category, register
    import _sy_h3chain_engine as engine
    from _sy_h3_logic import require_h3_model
    from _sy_h3chain_common import FPS, SEED_PRIME, SEED_MOD, generation_length

KEEP = "keep the scene"
REDRAW = "redraw the scene"
MOVES = "moves only"
MODES = (KEEP, REDRAW, MOVES)
OVERLAPS = (5, 22, 39)
NEAR, FAR = 1.0, 0.12
PROMPTS = {
    KEEP: ("<Video 1> is a real scene in which one person is hidden behind a grey depth shape. Replace the grey shape with the "
           "person from <Picture 1>: the same face, hair, body and clothes. The person makes exactly the moves of the grey shape, "
           "with the same timing, size and place. Keep the background, the camera and the light of <Video 1>."),
    REDRAW: ("<Video 1> is a depth map of a scene with one person. Film it as a real video. The person is the one from "
             "<Picture 1>: the same face, hair, body and clothes, with exactly the moves, timing and place of <Video 1>. "
             "Keep the camera and the layout of <Video 1>."),
    MOVES: ("<Video 1> is a grey depth shape of one moving person on black. The person from <Picture 1>, with the same face, "
            "hair, body and clothes, makes exactly the moves of the shape, with the same timing, size and place."),
}


def fade_join(old, new):
    """Pure function. The same frames from two windows, [n, h, w, c]: goes from the old window to the new one, so the join does not show."""
    import torch
    n = old.shape[0]
    part = (torch.arange(n, dtype=old.dtype, device=old.device) + 1.0) / (n + 1.0)
    return old + (new - old) * part.view(n, 1, 1, 1)


def plan_windows(total, window, overlap):
    """Pure function. Returns [(first frame, overlap with the window before)]. All windows have the same size. The last one is
    moved back in steps of 17 frames so it is full; its overlap grows and stays a length the video model accepts."""
    if total < 1:
        raise ValueError("the guide has no frames")
    if overlap not in OVERLAPS:
        raise ValueError("overlap must be one of %s frames, got %r" % (OVERLAPS, overlap))
    if window % 17 != 5 or window < overlap + 17:
        raise ValueError("a window of %d frames does not work with an overlap of %d" % (window, overlap))
    out = [(0, 0)]
    while out[-1][0] + window < total:
        first = out[-1][0] + window - overlap
        back = max(0, (first + window - total) // 17)
        back = min(back, (window - 17 - overlap) // 17)
        out.append((first - back * 17, overlap + back * 17))
    return out


def smooth_range(lows, highs, radius):
    """Pure function. Moving average of the per-frame near and far limits, so the grey shape does not flicker."""
    n = len(lows)
    out = []
    for i in range(n):
        a, b = max(0, i - radius), min(n, i + radius + 1)
        out.append((sum(lows[a:b]) / (b - a), sum(highs[a:b]) / (b - a)))
    return out


TALK_WORDS = ("The person is talking. The lips and the jaw form every word of the voice that is heard, and rest only when the voice rests.")


def build_prompt(mode, extra):
    """Pure function. The fixed instruction for the mode, then the user's own words."""
    if mode not in PROMPTS:
        raise ValueError("mode must be one of: %s" % ", ".join(MODES))
    return (PROMPTS[mode] + " " + " ".join(str(extra or "").split())).strip()


def _grow(mask, pixels):
    import torch.nn.functional as F
    m = mask.unsqueeze(1)
    while pixels > 0:
        r = min(pixels, 12)
        m = F.max_pool2d(m, (1, 2 * r + 1), 1, (0, r))  # two thin passes: the same result as one square, much faster
        m = F.max_pool2d(m, (2 * r + 1, 1), 1, (r, 0))
        pixels -= r
    return m.squeeze(1)


def _soften(x, r):
    import torch.nn.functional as F
    if r < 1:
        return x
    return F.avg_pool2d(x.unsqueeze(1), 2 * r + 1, 1, r, count_include_pad=False).squeeze(1)


def _fit(x, h, w):
    import torch.nn.functional as F
    if tuple(x.shape[-2:]) == (h, w):
        return x
    return F.interpolate(x.unsqueeze(1), size=(h, w), mode="bilinear", align_corners=False).squeeze(1)


def make_guide(images, depth, mask, mode, grow, feather, smooth_frames):
    """images [n,h,w,3]; depth [n,h,w], a big number is far; mask [n,h,w], 1 is the person. Returns the guide frames."""
    import torch
    if mode not in MODES:
        raise ValueError("mode must be one of: %s" % ", ".join(MODES))
    n, h, w = images.shape[:3]
    if depth.shape[0] != n or mask.shape[0] != n:
        raise ValueError("images, depth and mask need the same frame count, got %d, %d and %d" % (n, depth.shape[0], mask.shape[0]))
    if float(mask.max()) < 0.5:
        raise ValueError("the mask is empty: the person was not found. Change the words that describe the person")
    lows, highs = [], []
    for i in range(n):
        d = _fit(depth[i:i + 1].float(), h, w)[0]
        person = _fit(mask[i:i + 1].float(), h, w)[0] > 0.5
        part = d if mode == REDRAW else d[person]
        if part.numel() < 64:
            lows.append(None)
            highs.append(None)
            continue
        part = part.flatten()
        part = part[::max(1, part.numel() // 100000)]
        lows.append(float(torch.quantile(part, 0.02)))
        highs.append(float(torch.quantile(part, 0.98)))
    known = [i for i in range(n) if lows[i] is not None]
    for i in range(n):  # frames without the person use the nearest frame that has one
        if lows[i] is None:
            j = min(known, key=lambda k: abs(k - i))
            lows[i], highs[i] = lows[j], highs[j]
    limits = smooth_range(lows, highs, smooth_frames)
    out = torch.empty((n, h, w, 3), dtype=torch.float32)
    for i in range(n):
        d = _fit(depth[i:i + 1].float(), h, w)
        lo, hi = limits[i]
        grey = NEAR - (NEAR - FAR) * ((d - lo) / max(1e-6, hi - lo)).clamp(0.0, 1.0)
        if mode == REDRAW:
            out[i] = grey[0, ..., None]
            continue
        person = (_fit(mask[i:i + 1].float(), h, w) > 0.5).float()
        if mode == MOVES:
            soft = _soften(person, 1)[0, ..., None]
            out[i] = grey[0, ..., None] * soft
            continue
        soft = _soften(_grow(person, grow), feather)[0, ..., None]
        out[i] = grey[0, ..., None] * soft + images[i, ..., :3].float() * (1.0 - soft)
    return out


class SYH3MotionGuide:
    DESCRIPTION = ("Makes the guide video for H3 Long Motion. The old person is hidden behind a grey depth shape, so the model sees "
                   "the moves and not the old face or clothes. Keep the scene: the real background stays. Redraw the scene: the whole "
                   "frame becomes depth. Moves only: the shape on black.")
    CATEGORY = category("Utility")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("guide", "prompt")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE", {"tooltip": "The frames of your video, at 24 frames per second."}),
                "geometry": ("DA3_GEOMETRY", {"tooltip": "From Run Depth Anything 3, made from the same frames."}),
                "mask": ("MASK", {"tooltip": "The person to replace, one mask per frame."}),
                "mode": (list(MODES), {"default": KEEP, "tooltip": "What stays of your video besides the moves."}),
                "extra_words": ("STRING", {"multiline": True, "default": "", "tooltip": "Optional. Added to the end of the prompt, for example the new place."}),
            },
            "optional": {
                "grow": ("INT", {"default": 16, "min": 0, "max": 128, "tooltip": "Pixels around the person that are hidden too. More hides loose clothes and hair."}),
                "feather": ("INT", {"default": 4, "min": 0, "max": 64, "tooltip": "Soft edge of the hidden area, in pixels."}),
                "smooth_frames": ("INT", {"default": 12, "min": 0, "max": 120, "tooltip": "Frames on each side used to keep the grey steady. 0 is off."}),
            },
        }

    def run(self, images, geometry, mask, mode, extra_words, grow=16, feather=4, smooth_frames=12):
        depth = geometry["depth"]
        guide = make_guide(images, depth, mask, mode, grow, feather, smooth_frames)
        return (guide, build_prompt(mode, extra_words))


def _sound_part(audio, first, frames):
    """The sound under these frames, filled with silence past the end."""
    import torch
    rate = int(audio["sample_rate"])
    start, want = int(round(first * rate / float(FPS))), int(round(frames * rate / float(FPS)))
    cut = audio["waveform"][..., start:start + want]
    if cut.shape[-1] < want:
        cut = torch.cat([cut, cut.new_zeros(cut.shape[:-1] + (want - cut.shape[-1],))], dim=-1)
    return {"waveform": cut.contiguous(), "sample_rate": rate}


def render_window(settings, segment, anchor, sound, end_anchor=None):
    """Draws one window. end_anchor is the kept opening of the window after it, used when one window is drawn again.
    Returns (frames on the processor, sampled latent)."""
    from comfy_extras.nodes_custom_sampler import Guider_Basic, Noise_RandomNoise, SamplerCustomAdvanced
    positive, latent = engine._reference_conditioning(settings, segment)
    if anchor is not None:
        if sound is not None:
            anchor = engine.picture_only(anchor)
        positive = engine._pin(settings, positive, latent, anchor, 0)
    if end_anchor is not None:
        positive = engine._pin(settings, positive, latent, engine.picture_only(end_anchor), segment["length"] - engine.anchor_frames(end_anchor))
    if sound is not None:
        positive = engine.core().AddGuide.execute(positive=positive, latent=latent, frame_idx=0,
                                                  audio_vae=settings["audio_vae"], audio=sound)[0]
    guider = Guider_Basic(settings["model"])
    guider.set_conds(positive)
    samples = SamplerCustomAdvanced.execute(noise=Noise_RandomNoise(segment["resolved_seed"]), guider=guider,
                                            sampler=settings["sampler"], sigmas=settings["sigmas"], latent_image=latent)[0]["samples"]
    video = samples.unbind()[0] if samples.is_nested else samples
    frames = settings["vae"].decode(video)
    return frames.reshape(-1, *frames.shape[-3:]).float().cpu(), samples


class SYH3LongMotion:
    DESCRIPTION = ("Draws a long H3 video that follows a guide video. The work is cut into windows of the same size, so a longer video "
                   "takes more time but not more card memory. Every window sees your character image again and opens on the real "
                   "end of the window before it.")
    CATEGORY = category("Utility")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("images", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("MODEL", {"tooltip": "The H3 reference model with its LoRAs."}),
                "clip": ("CLIP", {"tooltip": "The H3 text encoder."}),
                "vae": ("VAE", {"tooltip": "The H3 video VAE."}),
                "audio_vae": ("VAE", {"tooltip": "The H3 audio VAE."}),
                "sampler": ("SAMPLER", {"tooltip": "The sampler used for every window."}),
                "sigmas": ("SIGMAS", {"tooltip": "The step plan used for every window."}),
                "guide": ("IMAGE", {"tooltip": "The guide frames at 24 per second. They become <Video 1>. The video gets the same length."}),
                "character": ("IMAGE", {"tooltip": "The new person, <Picture 1> in the prompt. A full-body image works best."}),
                "prompt": ("STRING", {"multiline": True, "default": "", "tooltip": "Link the prompt of H3 Motion Guide here, or write your own."}),
                "width": ("INT", {"default": 864, "min": 64, "max": 4096, "step": 32, "tooltip": "Video width."}),
                "height": ("INT", {"default": 480, "min": 64, "max": 4096, "step": 32, "tooltip": "Video height."}),
                "seed": ("INT", {"default": 7, "min": 0, "max": 0xffffffffffffffff, "tooltip": "The seed. Each window gets its own from this one."}),
            },
            "optional": {
                "image_2": ("IMAGE", {"tooltip": "Optional. <Picture 2>: another view of the person, or the empty place."}),
                "image_3": ("IMAGE", {"tooltip": "Optional. <Picture 3>: one more view."}),
                "sound": ("AUDIO", {"tooltip": "Optional. The sound of your video, when the person speaks. The mouth then follows the words. Leave it empty for music."}),
                "window_frames": (["73", "124"], {"default": "124", "tooltip": "73 follows fast moves better and needs less memory. 124 has fewer joins."}),
                "overlap_frames": ([str(o) for o in OVERLAPS], {"default": "5", "tooltip": "Frames each window keeps from the one before. More is smoother and slower."}),
                "colour_hold": ("FLOAT", {"default": 0.5, "min": 0.0, "max": 1.0, "step": 0.05, "tooltip": "Pulls the colour of each window back to the first one. 0 is off."}),
                "ref_image_size": (["match", "max"], {"default": "match", "tooltip": "max keeps more of the face from a big image, and is slower."}),
            },
        }

    def run(self, model, clip, vae, audio_vae, sampler, sigmas, guide, character, prompt, width, height, seed, image_2=None,
            image_3=None, sound=None, window_frames="124", overlap_frames="5", colour_hold=0.5, ref_image_size="match"):
        import time
        import comfy.utils
        import torch
        require_h3_model(type(model.get_model_object("diffusion_model")).__name__, "H3 Long Motion SY")
        total, window, overlap = int(guide.shape[0]), int(window_frames), int(overlap_frames)
        if total <= window:
            window = generation_length(total)
        plan = plan_windows(total, window, overlap) if total > window else [(0, 0)]
        settings = {"model": model, "clip": clip, "vae": vae, "audio_vae": audio_vae, "sampler": sampler, "sigmas": sigmas,
                    "width": width, "height": height, "ref_image_size": ref_image_size}
        pictures = [p for p in (character, image_2, image_3) if p is not None]
        if sound is not None:  # without these words the mouth stops following the voice after the first window
            prompt = (prompt.strip() + " " + TALK_WORDS).strip()
        bar = comfy.utils.ProgressBar(len(plan))
        images = torch.empty((total, height, width, 3), dtype=torch.float32)
        anchor = first_look = None
        lines = ["%d windows of %d frames, %.1f s of video" % (len(plan), window, total / float(FPS))]
        for k, (first, shared) in enumerate(plan):
            t0 = time.time()
            part = guide[first:first + window]
            if part.shape[0] < window:
                part = torch.cat([part, part[-1:].expand(window - part.shape[0], -1, -1, -1)], dim=0)
            segment = {"prompt": prompt, "length": window, "images": pictures, "videos": [(0, part)], "video_audios": [], "audios": [],
                       "resolved_seed": (int(seed) + k * SEED_PRIME) % SEED_MOD}
            frames, samples = render_window(settings, segment, anchor, None if sound is None else _sound_part(sound, first, window))
            end = min(total, first + window)
            before = images[first:first + shared].clone()
            images[first:end] = frames[:end - first]
            if shared:
                images[first:first + shared] = fade_join(before, images[first:first + shared])
            look = engine.latent_signature(samples)
            first_look = first_look or look
            if k + 1 < len(plan):
                anchor = engine.arrest_drift(engine.latent_tail(samples, plan[k + 1][1]), first_look, look, colour_hold)
            lines.append("window %d: from %.2f s, %d shared frames, %.0f s" % (k + 1, first / float(FPS), shared, time.time() - t0))
            engine.push_preview(bar, frames[-1].clone(), k + 1, len(plan))
            del frames, samples, part, segment
            engine.free_between_segments(False)
        return (images, "\n".join(lines))


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "H3MotionGuide", SYH3MotionGuide)
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "H3LongMotion", SYH3LongMotion)
NODE_DISPLAY_NAME_MAPPINGS["SYH3MotionGuide"] = "H3 Motion Guide SY"
NODE_DISPLAY_NAME_MAPPINGS["SYH3LongMotion"] = "H3 Long Motion SY"
