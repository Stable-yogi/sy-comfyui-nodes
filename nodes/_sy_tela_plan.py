"""Pure logic for H3 Engine SY: read a MiniMax H3 job from the ComfyUI graph and turn it into one Tela render request.

No ComfyUI import, no network, no file access. Every function takes plain data and returns plain data, so the
tests run without ComfyUI. The node file (`sy_h3_engine.py`) feeds it the graph and does the talking.

How the job is found: start at the link that goes into the node's `video` input and walk upstream until the H3
sampler (SamplerCustomAdvanced or SamplerCustom). From there read the noise seed, the sampler name, the sigmas,
the model chain (diffusion model, LoRAs, sigma shift) and the H3 conditioning node (prompt, size, length,
first and last frame). A value that comes from another node is read only when that node is a plain value node;
otherwise the plan says which value it could not read, and the node can take it from its own linked inputs.
"""

TELA_SAMPLERS = ("euler", "lcm")
SAMPLER_NODES = ("SamplerCustomAdvanced", "SamplerCustom")
I2V_NODES = ("MiniMaxH3ImageToVideo",)
REF_NODES = ("MiniMaxH3ReferenceToVideo",)
MAX_REF_IMAGES = 3  # how many linked reference pictures the node can take in
GEN_AUDIO_NODES = ("VAEDecodeAudio",)
GUIDE_AUDIO_NODES = ("GetVideoComponents", "LoadAudio")
VALUE_NODES = ("PrimitiveInt", "PrimitiveFloat", "PrimitiveString", "PrimitiveStringMultiline",
               "PrimitiveBoolean", "PrimitiveNode")
FPS = 24
GRID_STEP = 17
GRID_OFFSET = 5
DEFAULT_SHIFT_VIDEO = 12.0  # the model's own default when no sigma shift node is used
DEFAULT_SHIFT_AUDIO = 3.0
MAX_WALK = 400


class PlanError(ValueError):
    """The graph holds something the Tela path cannot copy. The message says what, in plain words."""


def is_link(value):
    return isinstance(value, (list, tuple)) and len(value) == 2 and isinstance(value[0], str) and isinstance(value[1], int)


def resolve(get_node, value, what):
    """Return a plain value. Follows links through plain value nodes and simple switches. Raises PlanError."""
    seen = 0
    while is_link(value):
        seen += 1
        if seen > 50:
            raise PlanError("%s: the value goes round in a loop." % what)
        node = get_node(value[0]) or {}
        ctype = node.get("class_type", "?")
        inputs = node.get("inputs", {})
        if ctype in VALUE_NODES and "value" in inputs:
            value = inputs["value"]
        elif ctype == "ComfySwitchNode":
            side = "on_true" if resolve(get_node, inputs.get("switch"), what + " (switch)") else "on_false"
            value = inputs.get(side)
        elif ctype == "SYIfElseNumber":
            pick = inputs.get("if_true") if resolve(get_node, inputs.get("condition"), what + " (if/else)") else inputs.get("if_false")
            pick = float(resolve(get_node, pick, what))
            if value[1] == 1:  # the whole-number output
                pick = _to_whole(pick, resolve(get_node, inputs.get("rounding", "nearest"), what + " (rounding)"))
            value = pick
        else:
            raise PlanError("%s comes from a '%s' node, which is worked out while the graph runs. "
                            "Link that value to the matching input of this node too." % (what, ctype))
    return value


def _to_whole(value, rounding):
    import math
    if rounding == "floor":
        return int(math.floor(value))
    if rounding == "ceil":
        return int(math.ceil(value))
    if rounding == "toward zero":
        return int(value)
    return int(math.floor(abs(value) + 0.5)) * (1 if value >= 0 else -1)


def _betacf(a, b, x):
    """Continued fraction for the regularized incomplete beta function (Lentz)."""
    tiny, qab, qap, qam = 1e-300, a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return h


def beta_cdf(x, a, b):
    import math
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


def beta_ppf(q, a, b):
    """Inverse of beta_cdf by bisection (what ComfyUI's beta scheduler gets from scipy)."""
    if q <= 0.0:
        return 0.0
    if q >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if beta_cdf(mid, a, b) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def snap_frames(length):
    """ComfyUI snaps the H3 length up to 17k+5. Tela wants the same count."""
    length = int(length)
    if length < GRID_OFFSET:
        return GRID_OFFSET
    k = -(-(length - GRID_OFFSET) // GRID_STEP)
    return k * GRID_STEP + GRID_OFFSET


def _shift_sigma(shift, t):
    if shift == 1.0:
        return t
    return shift * t / (1 + (shift - 1) * t)


def schedule_knots(scheduler, steps, shift, denoise=1.0, timesteps=1000):
    """Sigmas ComfyUI's BasicScheduler makes for a flow model with this shift (simple and normal only)."""
    steps = int(steps)
    if steps < 1:
        raise PlanError("steps must be at least 1.")
    if float(denoise) != 1.0:
        raise PlanError("the scheduler denoise is %s; the Tela path only copies a full render (denoise 1.0)." % denoise)
    table = [_shift_sigma(float(shift), i / float(timesteps)) for i in range(1, timesteps + 1)]
    if scheduler == "simple":
        ss = len(table) / float(steps)
        sig = [table[-(1 + int(x * ss))] for x in range(steps)]
    elif scheduler == "beta":
        # ComfyUI beta scheduler (alpha = beta = 0.6) over the shifted sigma table
        total = len(table) - 1
        sig, last = [], -1
        for i in range(steps):
            q = 1.0 - i / float(steps)
            t = int(round(beta_ppf(q, 0.6, 0.6) * total))
            if t != last:
                sig.append(table[t])
            last = t
    elif scheduler == "normal":
        # ComfyUI normal: evenly spaced timesteps from sigma_max to sigma_min, then 0
        hi, lo = float(timesteps), 1.0
        ts = [hi + (lo - hi) * i / float(steps) for i in range(steps)] if steps > 1 else [hi]
        sig = [_shift_sigma(float(shift), t / float(timesteps)) for t in ts]
    else:
        raise PlanError("scheduler '%s' has no Tela copy (simple, normal and beta do). Use one of those, "
                        "or ManualSigmas." % scheduler)
    return sig + [0.0]


def parse_manual_sigmas(text):
    try:
        vals = [float(x) for x in str(text).replace("[", " ").replace("]", " ").replace(",", " ").split()]
    except ValueError:
        raise PlanError("ManualSigmas text is not a list of numbers: %r" % text)
    if len(vals) < 2:
        raise PlanError("ManualSigmas needs at least two numbers.")
    if vals[-1] != 0.0:
        vals.append(0.0)
    return vals


def knots_text(knots):
    return ",".join(("%.6f" % k).rstrip("0").rstrip(".") if k not in (0.0, 1.0) else ("%.1f" % k) for k in knots)


def lora_mode(checkpoint):
    """INT8 and BF16 files take a folded LoRA; pre-quantized 4-bit files need the branch mode."""
    name = str(checkpoint).lower()
    if "nvfp4" in name or "int4" in name or "w4a" in name:
        return "branch"
    return "fold"


def _upstream_links(node):
    for v in (node.get("inputs") or {}).values():
        if is_link(v):
            yield v[0]


def find_sampler(get_node, start_id):
    """Breadth-first walk upstream from start_id to the nearest H3 sampler node. Returns its id or raises."""
    todo, seen = [start_id], set()
    while todo and len(seen) < MAX_WALK:
        nid = todo.pop(0)
        if nid in seen:
            continue
        seen.add(nid)
        node = get_node(nid) or {}
        if node.get("class_type") in SAMPLER_NODES:
            return nid
        todo.extend(_upstream_links(node))
    raise PlanError("no SamplerCustomAdvanced or SamplerCustom feeds the video input, so there is no H3 job to copy.")


def _walk_model(get_node, link, plan):
    seen = 0
    while is_link(link):
        seen += 1
        if seen > 60:
            raise PlanError("the model chain goes round in a loop.")
        nid = link[0]
        node = get_node(nid) or {}
        ctype = node.get("class_type", "?")
        inputs = node.get("inputs", {})
        if ctype == "UNETLoader":
            plan["checkpoint"] = resolve(get_node, inputs.get("unet_name"), "the diffusion model name")
            return
        if ctype == "MiniMaxH3SigmaShift":
            if plan["shift_video"] is None:
                plan["shift_video"] = float(resolve(get_node, inputs.get("shift_video"), "shift_video"))
                plan["shift_audio"] = float(resolve(get_node, inputs.get("shift_audio"), "shift_audio"))
        elif ctype in ("LoraLoaderModelOnly", "LoraLoader"):
            name = resolve(get_node, inputs.get("lora_name"), "the LoRA name")
            strength = float(resolve(get_node, inputs.get("strength_model"), "the LoRA strength"))
            if strength != 0.0:
                plan["loras"].insert(0, (name, strength))
        elif ctype == "ComfySwitchNode":
            side = "on_true" if resolve(get_node, inputs.get("switch"), "a model switch") else "on_false"
            link = inputs.get(side)
            continue
        else:
            plan["skipped_model_nodes"].append(ctype)
        nxt = inputs.get("model")
        if not is_link(nxt):
            raise PlanError("the model chain stops at a '%s' node that has no model input." % ctype)
        link = nxt
    if plan["checkpoint"] is None:
        raise PlanError("no UNETLoader found in the model chain, so the diffusion model is unknown.")


def _image_source(get_node, value):
    """('file', name) for a LoadImage node, ('link', link) for anything else, None when empty."""
    if value is None:
        return None
    if is_link(value):
        node = get_node(value[0]) or {}
        if node.get("class_type") == "LoadImage":
            return ("file", resolve(get_node, node.get("inputs", {}).get("image"), "the picture name"))
        return ("link", value)
    return None


def _ref_index(key, prefix):
    """'ref_images.ref_image_0' or 'ref_image_0' -> 0 for prefix 'ref_image_'; None for other keys."""
    tail = key.rsplit(".", 1)[-1]
    if tail.startswith(prefix) and tail[len(prefix):].isdigit():
        return int(tail[len(prefix):])
    return None


def _grouped(inputs, prefix):
    found = []
    for key, value in inputs.items():
        idx = _ref_index(key, prefix)
        if idx is not None and value is not None:
            found.append((idx, value))
    return [v for _, v in sorted(found, key=lambda kv: kv[0])]


def _video_source(get_node, value):
    """('file', name) when the frames come straight from Load Video, else ('link', link)."""
    node = (get_node(value[0]) or {}) if is_link(value) else {}
    if node.get("class_type") == "GetVideoComponents" and is_link(node.get("inputs", {}).get("video")):
        src = get_node(node["inputs"]["video"][0]) or {}
        if src.get("class_type") == "LoadVideo":
            return ("file", resolve(get_node, src.get("inputs", {}).get("file"), "the video name"))
    return ("link", value)


def _reference_plan(get_node, ci, plan):
    """Read a Reference to Video node: pictures, one guide video (with its own sound) and standalone sound."""
    size_mode = resolve(get_node, ci.get("ref_image_size", "match"), "the reference picture size")
    images = [_image_source(get_node, v) for v in _grouped(ci, "ref_image_")]
    if len(images) > MAX_REF_IMAGES and any(src[0] == "link" for src in images[MAX_REF_IMAGES:]):
        raise PlanError("this node takes up to %d linked reference pictures; the job has %d." % (MAX_REF_IMAGES, len(images)))
    videos = _grouped(ci, "ref_video_")
    if len(videos) > 1:
        raise PlanError("Tela takes one guide video per job; this job has %d." % len(videos))
    plan["ref_images"] = images
    plan["ref_image_size"] = size_mode
    plan["ref_video"] = _video_source(get_node, videos[0]) if videos else None
    soundtracks = _grouped(ci, "ref_video_audio_")
    if soundtracks:
        if not videos or not is_link(soundtracks[0]) or not is_link(videos[0]) or soundtracks[0][0] != videos[0][0]:
            raise PlanError("the guide video's soundtrack comes from another node; Tela reads the sound from the video file itself.")
    audios = []
    for value in _grouped(ci, "ref_audio_"):
        node = (get_node(value[0]) or {}) if is_link(value) else {}
        if node.get("class_type") != "LoadAudio":
            raise PlanError("a reference sound comes from a '%s' node; Tela reads Load Audio files only." % node.get("class_type"))
        audios.append(("file", resolve(get_node, node.get("inputs", {}).get("audio"), "the sound name")))
    plan["ref_audios"] = audios
    if not images and not videos and not audios:
        plan["notes"].append("no references are linked: Tela renders from the prompt alone")


def find_output_audio(get_node, video_link):
    """How the saved video gets its sound: 'generate' (H3 makes it), 'forced' (the guide's sound) or 'none'."""
    todo, seen = [video_link[0]], set()
    while todo and len(seen) < MAX_WALK:
        nid = todo.pop(0)
        if nid in seen:
            continue
        seen.add(nid)
        node = get_node(nid) or {}
        if node.get("class_type") == "CreateVideo":
            audio = node.get("inputs", {}).get("audio")
            hops = 0
            while is_link(audio) and hops < 20:
                hops += 1
                src = get_node(audio[0]) or {}
                stype, si = src.get("class_type"), src.get("inputs", {})
                if stype == "ComfySwitchNode":
                    audio = si.get("on_true") if resolve(get_node, si.get("switch"), "the sound switch") else si.get("on_false")
                    continue
                if stype in GEN_AUDIO_NODES:
                    return "generate"
                if stype in GUIDE_AUDIO_NODES:
                    return "forced"
                raise PlanError("the video's sound comes from a '%s' node; Tela copies H3 sound or the guide video's sound." % stype)
            return "none" if audio is None else "generate"
        if node.get("class_type") in SAMPLER_NODES:
            break
        todo.extend(_upstream_links(node))
    return "generate"


def plan_from_graph(get_node, video_link):
    """Read the H3 job that makes the video on `video_link`. Returns a plan dict; raises PlanError with a plain reason."""
    if not is_link(video_link):
        raise PlanError("the video input has no link, so there is no ComfyUI job to copy.")
    plan = {"checkpoint": None, "loras": [], "shift_video": None, "shift_audio": None, "skipped_model_nodes": [],
            "notes": []}
    sid = find_sampler(get_node, video_link[0])
    s = get_node(sid)
    si = s.get("inputs", {})
    if s.get("class_type") == "SamplerCustomAdvanced":
        noise = get_node(si["noise"][0]) if is_link(si.get("noise")) else {}
        if noise.get("class_type") != "RandomNoise":
            raise PlanError("the noise comes from a '%s' node; the Tela path copies RandomNoise only." % noise.get("class_type"))
        plan["seed"] = int(resolve(get_node, noise["inputs"].get("noise_seed"), "the seed"))
        guider = get_node(si["guider"][0]) if is_link(si.get("guider")) else {}
        gtype = guider.get("class_type")
        gi = guider.get("inputs", {})
        if gtype == "BasicGuider":
            plan["cfg"] = 1.0
            cond_link, model_link = gi.get("conditioning"), gi.get("model")
        elif gtype == "CFGGuider":
            plan["cfg"] = float(resolve(get_node, gi.get("cfg"), "cfg"))
            cond_link, model_link = gi.get("positive"), gi.get("model")
        else:
            raise PlanError("the guider is a '%s' node; the Tela path copies BasicGuider and CFGGuider." % gtype)
    else:  # SamplerCustom
        plan["seed"] = int(resolve(get_node, si.get("noise_seed"), "the seed"))
        plan["cfg"] = float(resolve(get_node, si.get("cfg"), "cfg"))
        cond_link, model_link = si.get("positive"), si.get("model")
    if plan["cfg"] != 1.0:
        plan["notes"].append("cfg %.2f with an empty negative prompt" % plan["cfg"])
    _walk_model(get_node, model_link, plan)
    if plan["shift_video"] is None:
        plan["shift_video"], plan["shift_audio"] = DEFAULT_SHIFT_VIDEO, DEFAULT_SHIFT_AUDIO

    smp = get_node(si["sampler"][0]) if is_link(si.get("sampler")) else {}
    if smp.get("class_type") != "KSamplerSelect":
        raise PlanError("the sampler comes from a '%s' node; the Tela path reads KSamplerSelect." % smp.get("class_type"))
    name = resolve(get_node, smp["inputs"].get("sampler_name"), "the sampler name")
    if name not in TELA_SAMPLERS:
        plan["notes"].append("sampler '%s' has no Tela copy, Tela uses euler (the clip will differ a little)" % name)
        name = "euler"
    plan["sampler"] = name

    sg = get_node(si["sigmas"][0]) if is_link(si.get("sigmas")) else {}
    stype, sgi = sg.get("class_type"), sg.get("inputs", {})
    if stype == "ManualSigmas":
        plan["knots"] = parse_manual_sigmas(resolve(get_node, sgi.get("sigmas"), "the sigmas"))
    elif stype == "BasicScheduler":
        plan["knots"] = schedule_knots(resolve(get_node, sgi.get("scheduler"), "the scheduler"),
                                       resolve(get_node, sgi.get("steps"), "the steps"), plan["shift_video"],
                                       resolve(get_node, sgi.get("denoise", 1.0), "the denoise"))
    else:
        raise PlanError("the sigmas come from a '%s' node; the Tela path reads ManualSigmas and BasicScheduler." % stype)

    cond = get_node(cond_link[0]) if is_link(cond_link) else {}
    ctype, ci = cond.get("class_type"), cond.get("inputs", {})
    plan["ref_images"], plan["ref_video"], plan["ref_audios"] = [], None, []
    plan["first_frame"] = plan["last_frame"] = None
    if ctype in I2V_NODES:
        plan["mode"] = "frames"
        plan["first_frame"] = _image_source(get_node, ci.get("first_frame"))
        plan["last_frame"] = _image_source(get_node, ci.get("last_frame"))
    elif ctype in REF_NODES:
        plan["mode"] = "reference"
        _reference_plan(get_node, ci, plan)
    else:
        raise PlanError("the conditioning comes from a '%s' node; Tela copies MiniMax H3 Image to Video and "
                        "Reference to Video jobs." % ctype)
    plan["prompt_raw"] = ci.get("prompt")
    plan["width_raw"], plan["height_raw"], plan["length_raw"] = ci.get("width"), ci.get("height"), ci.get("length")
    plan["audio"] = find_output_audio(get_node, video_link)
    if plan["audio"] == "forced" and not plan["ref_video"] and not plan["ref_audios"]:
        raise PlanError("the video keeps an outside sound but the job has no guide video or sound for Tela to copy it from.")
    return plan


def missing_links(plan, overrides):
    """Pictures the plan needs from the node's own inputs (they are made by other nodes). Returns plain reasons."""
    out = []
    for key in ("first_frame", "last_frame"):
        src = plan.get(key)
        if src and src[0] == "link" and overrides.get(key + "_image") is None:
            out.append("the %s picture comes from another node; link it to this node's %s input too." % (key.replace("_", " "), key))
    for i, src in enumerate(plan.get("ref_images") or []):
        if src and src[0] == "link" and overrides.get("ref_image_%d" % (i + 1)) is None:
            out.append("reference picture %d comes from another node; link it to this node's ref_image_%d input too." % (i + 1, i + 1))
    src = plan.get("ref_video")
    if src and src[0] == "link" and overrides.get("ref_video") is None:
        out.append("the guide video comes from another node; link the video (from Load Video) to this node's ref_video input.")
    return out


def ref_size(plan):
    """Tela's size tag for reference pictures: 'match' = the render's pixel area, 'max' = Tela's own default."""
    if plan.get("ref_image_size", "match") == "max":
        return ""
    return ":%.4gmp" % (plan["width"] * plan["height"] / 1e6)


def finish_plan(get_node, plan, overrides):
    """Fill prompt, size, length and seed: a linked override input wins, else the graph value. Raises PlanError."""
    out = dict(plan)
    for key, what in (("prompt", "the prompt"), ("width", "the width"), ("height", "the height"), ("length", "the length")):
        if overrides.get(key) is not None:
            out[key] = overrides[key]
        else:
            out[key] = resolve(get_node, plan.get(key + "_raw"), what)
    if overrides.get("seed") is not None:
        out["seed"] = int(overrides["seed"])
    out["width"], out["height"] = int(out["width"]), int(out["height"])
    if out["width"] % 32 or out["height"] % 32:
        raise PlanError("width and height must be multiples of 32 for Tela (got %dx%d)." % (out["width"], out["height"]))
    out["frames"] = snap_frames(out["length"])
    if not str(out["prompt"]).strip():
        raise PlanError("the prompt is empty.")
    return out


def build_request(plan, first_path, last_path, out_path, spark=True, crf=16, ref_paths=None):
    """The JSON body for POST /render. ref_paths: picture files, then the guide video, then sound files."""
    req = {
        "prompt": str(plan["prompt"]),
        "size": "%dx%d" % (plan["width"], plan["height"]), "frames": plan["frames"],
        "seed": int(plan["seed"]) & 0x7FFFFFFF,
        "sampler": plan["sampler"], "cfg": float(plan["cfg"]),
        "audio": plan.get("audio", "generate"), "crf": int(crf), "out": out_path,
        # Tela takes per-request options as preset lines: ["key=value", ...]
        "options": ["knots=" + knots_text(plan["knots"]),
                    "shift=%g/%g" % (plan["shift_video"], plan["shift_audio"]),
                    "spark=" + ("on" if spark else "off")],
    }
    if ref_paths:
        req["refs"] = list(ref_paths)
    if first_path:
        req["first_frame"] = first_path
    if last_path:
        req["last_frame"] = last_path
    return req


def serve_command(plan, listen="127.0.0.1:8765"):
    """The one line a user runs to start a matching warm Tela server (models folder = ComfyUI's models)."""
    mode = lora_mode(plan["checkpoint"])
    parts = ["tela serve", "--checkpoint %s" % plan["checkpoint"], "--lora none"]
    for name, strength in plan["loras"]:
        parts.append("--lora %s:%g%s" % (name, strength, ":branch" if mode == "branch" else ""))
    parts.append("--listen %s" % listen)
    return " ".join(parts)


def summary(plan):
    lines = ["model %s" % plan["checkpoint"]]
    for name, strength in plan["loras"]:
        lines.append("LoRA %s at %g" % (name, strength))
    lines.append("%dx%d, %d frames, seed %d, %s, %d steps, shift %g/%g" % (
        plan["width"], plan["height"], plan["frames"], plan["seed"], plan["sampler"], len(plan["knots"]) - 1,
        plan["shift_video"], plan["shift_audio"]))
    if plan.get("mode") == "reference":
        lines.append("references: %d picture(s)%s%s; sound: %s" % (
            len(plan.get("ref_images") or []), ", 1 guide video" if plan.get("ref_video") else "",
            ", %d sound(s)" % len(plan["ref_audios"]) if plan.get("ref_audios") else "", plan.get("audio", "generate")))
    if plan["skipped_model_nodes"]:
        lines.append("not copied (ComfyUI-only model patches): %s" % ", ".join(sorted(set(plan["skipped_model_nodes"]))))
    lines.extend(plan["notes"])
    return "\n".join(lines)
