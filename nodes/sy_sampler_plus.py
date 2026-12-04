"""SamplerPlus SY: one sampler node with model presets. Pick the model, plug in prompt and latent, run.
Extra parts (fresh-noise window, detail nudge, restart, guidance window, calmer start noise) can be
switched on one by one under 'my settings'. Engine: _sy_sampler_engine.py. Credits: docs/SAMPLER-PLUS.md."""
try:
    from ._sy_common import category, register
    from . import _sy_sampler_engine as eng
except ImportError:  # run as a plain file by the selftest
    from _sy_common import category, register
    import _sy_sampler_engine as eng

# DRAFT defaults, not yet GPU tested (2026-11-28). Every row: steps, cfg, scheduler + engine parts.
_OFF = dict(solver="euler", eta=0.0, noise_lo=0.1, noise_hi=0.4, nudge=0.0, nudge_lo=0.15, nudge_hi=0.95,
            restart_at=0.0, restart_to=0.0, restart_steps=0, start_noise=1.0, cfg_lo=0.0, cfg_hi=1000.0)
PRESETS = {
    "Krea 2 Turbo": dict(_OFF, steps=8, cfg=1.0, scheduler="simple"),
    "Krea 2": dict(_OFF, steps=12, cfg=1.5, scheduler="beta", eta=0.5),
    "MOSS": dict(_OFF, steps=25, cfg=4.0, scheduler="simple", eta=0.5),
    "MOSS + turbo LoRA": dict(_OFF, steps=8, cfg=1.0, scheduler="simple"),
    "MOSS + 4-step LoRA": dict(_OFF, steps=4, cfg=1.0, scheduler="simple"),
}
NOTES = {
    "Krea 2 Turbo": "8 steps, cfg 1, as in the official Turbo example.",
    "Krea 2": "For Krea 2 checkpoints: 12 steps, cfg 1.5, a little fresh noise early on for skin grain.",
    "MOSS": "The normal MOSS model: 25 steps, cfg 4, a little fresh noise early on. Set the model shift to 5 as usual.",
    "MOSS + turbo LoRA": "8 steps and cfg 1 with the MOSS turbo LoRA.",
    "MOSS + 4-step LoRA": "4 steps and cfg 1 with the MOSS 4-step LoRA at strength 1.0.",
}
MODES = ("preset settings", "my settings below")
SCHEDULERS = ("simple", "normal", "beta", "sgm_uniform", "karras", "exponential")

# Two names for the KSampler sampler list. DRAFT names: the owner approves public words first.
DROPDOWN = {
    "sy_sampler": dict(solver="euler", eta=0.5, noise_lo=0.1, noise_hi=0.4),
    "sy_sampler_clean": dict(solver="2m"),
}


def resolve(preset, mode, steps, cfg, mine):
    """Pure function. Returns the full settings dict for one run.
    steps 0 / cfg 0 keep the preset's value. In 'my settings below' every engine part comes from `mine`."""
    if preset not in PRESETS:
        raise ValueError("unknown preset %r. Pick one of: %s" % (preset, ", ".join(PRESETS)))
    if mode not in MODES:
        raise ValueError("mode must be one of: %s" % ", ".join(MODES))
    out = dict(PRESETS[preset])
    if mode == MODES[1]:
        for k in _OFF:
            if k in mine:
                out[k] = mine[k]
        if mine.get("scheduler"):
            out["scheduler"] = mine["scheduler"]
    if int(steps) < 0 or float(cfg) < 0:
        raise ValueError("steps and cfg must be 0 or more (0 keeps the preset)")
    if int(steps) > 0:
        out["steps"] = int(steps)
    if float(cfg) > 0:
        out["cfg"] = float(cfg)
    if out["solver"] not in eng.SOLVERS:
        raise ValueError("solver must be one of: %s" % ", ".join(eng.SOLVERS))
    if not 0.5 <= float(out["start_noise"]) <= 1.0:
        raise ValueError("start_noise must be between 0.5 and 1.0")
    return out


def info_text(preset, s, n_calls):
    """Pure function. The plain-words line shown after a run."""
    parts = ["%s: %d steps, cfg %g, %s, %s" % (preset, s["steps"], s["cfg"], s["scheduler"], s["solver"])]
    if s["eta"] > 0:
        parts.append("fresh noise %g above %g" % (s["eta"], s["noise_lo"]))
    if s["nudge"] > 0:
        parts.append("detail nudge %g" % s["nudge"])
    if s["restart_steps"] > 0 and s["restart_to"] > s["restart_at"]:
        parts.append("restart %g to %g, %d steps" % (s["restart_at"], s["restart_to"], s["restart_steps"]))
    if s["start_noise"] < 1.0:
        parts.append("start noise %g" % s["start_noise"])
    if s["cfg"] > 1.0 and (s["cfg_lo"] > 0.0 or s["cfg_hi"] < 1000.0):
        parts.append("cfg only between %g and %g" % (s["cfg_lo"], s["cfg_hi"]))
    text = ", ".join(parts) + ". %d model calls." % n_calls
    note = NOTES.get(preset, "")
    return text + (" " + note if note else "")


def cfg_window(cfg, lo, hi):
    """A sampler cfg function: full cfg while sigma is inside [lo, hi], plain cond (cfg 1) outside."""
    def fn(args):
        sig = float(args["sigma"].flatten()[0])
        scale = cfg if lo <= sig <= hi else 1.0
        return args["uncond"] + (args["cond"] - args["uncond"]) * scale
    return fn


class SYSamplerPlus:
    DESCRIPTION = ("One sampler node with presets for Krea 2 and MOSS. Pick the model, plug in model, prompts and latent, run. "
                   "Under 'my settings below' you can switch on extra parts one by one: fresh noise, detail nudge, restart, "
                   "a guidance window and a calmer start noise.")
    CATEGORY = category("Utility")
    FUNCTION = "run"
    RETURN_TYPES = ("LATENT", "STRING")
    RETURN_NAMES = ("latent", "info")

    @classmethod
    def INPUT_TYPES(cls):
        f = lambda d, lo, hi, st, tip: ("FLOAT", {"default": d, "min": lo, "max": hi, "step": st, "tooltip": tip})
        return {"required": {
            "model": ("MODEL", {"tooltip": "The model, after any LoRA and shift nodes."}),
            "positive": ("CONDITIONING", {"tooltip": "The prompt."}),
            "negative": ("CONDITIONING", {"tooltip": "The negative prompt. Only used when cfg is above 1."}),
            "latent": ("LATENT", {"tooltip": "The empty latent (or a picture latent with denoise below 1)."}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xffffffffffffffff, "control_after_generate": True, "tooltip": "Same seed, same picture."}),
            "preset": (list(PRESETS.keys()), {"tooltip": "The model you use. Sets steps, cfg and scheduler."}),
            "mode": (list(MODES), {"tooltip": "preset settings = the tested preset. my settings below = use the values below."}),
            "steps": ("INT", {"default": 0, "min": 0, "max": 200, "tooltip": "0 keeps the preset's steps."}),
            "cfg": f(0.0, 0.0, 30.0, 0.1, "0 keeps the preset's cfg."),
            "denoise": f(1.0, 0.0, 1.0, 0.01, "1 = a new picture. Lower keeps more of the input latent."),
            "scheduler": (list(SCHEDULERS), {"tooltip": "my settings only: the noise curve."}),
            "solver": (list(eng.SOLVERS), {"tooltip": "my settings only: euler = plain steps, 2m = smoother steps that lean on the last step."}),
            "fresh_noise": f(0.0, 0.0, 1.0, 0.05, "my settings only: fresh noise added each step (0 = none). Brings back grain."),
            "noise_below_off": f(0.1, 0.0, 1.0, 0.01, "my settings only: no fresh noise at or below this noise level."),
            "noise_full_above": f(0.4, 0.0, 1.0, 0.01, "my settings only: full fresh noise at or above this level."),
            "detail_nudge": f(0.0, 0.0, 0.3, 0.01, "my settings only: tells the model a slightly lower noise level so it draws finer detail. 0 = off."),
            "restart_at": f(0.0, 0.0, 1.0, 0.01, "my settings only: when the noise level reaches this, jump back up once. 0 = off."),
            "restart_to": f(0.0, 0.0, 1.0, 0.01, "my settings only: the noise level to jump back up to."),
            "restart_steps": ("INT", {"default": 0, "min": 0, "max": 10, "tooltip": "my settings only: steps run again after the jump (each costs one model call)."}),
            "start_noise": f(1.0, 0.5, 1.0, 0.01, "my settings only: below 1 calms the starting noise a little. Only with denoise 1."),
            "cfg_from": f(0.0, 0.0, 1000.0, 0.01, "my settings only: cfg works only while the noise level is between cfg_from and cfg_to."),
            "cfg_to": f(1000.0, 0.0, 1000.0, 0.01, "my settings only: see cfg_from. Outside the window cfg is 1 (faster look, less push)."),
        }}

    def run(self, model, positive, negative, latent, seed, preset, mode, steps, cfg, denoise, scheduler, solver,
            fresh_noise, noise_below_off, noise_full_above, detail_nudge, restart_at, restart_to, restart_steps,
            start_noise, cfg_from, cfg_to):
        import comfy.sample
        import comfy.samplers
        import latent_preview
        mine = dict(scheduler=scheduler, solver=solver, eta=fresh_noise, noise_lo=noise_below_off, noise_hi=noise_full_above,
                    nudge=detail_nudge, restart_at=restart_at, restart_to=restart_to, restart_steps=restart_steps,
                    start_noise=start_noise, cfg_lo=cfg_from, cfg_hi=cfg_to)
        s = resolve(preset, mode, steps, cfg, mine)
        if denoise <= 0.0:
            return (latent, "denoise 0: latent passed through unchanged.")
        ms = model.get_model_object("model_sampling")
        total = s["steps"] if denoise >= 0.9999 else int(s["steps"] / denoise)
        sigmas = comfy.samplers.calculate_sigmas(ms, s["scheduler"], total).cpu()
        sigmas = sigmas[-(s["steps"] + 1):]
        sig = eng.restart_sigmas(sigmas.tolist(), s["restart_at"], s["restart_to"], s["restart_steps"])
        import torch
        sig_t = torch.FloatTensor(sig)
        work = model
        if s["cfg"] > 1.0 and (s["cfg_lo"] > 0.0 or s["cfg_hi"] < 1000.0):
            work = model.clone()
            work.set_model_sampler_cfg_function(cfg_window(s["cfg"], s["cfg_lo"], s["cfg_hi"]))
        opts = {k: s[k] for k in ("solver", "eta", "noise_lo", "noise_hi", "nudge", "nudge_lo", "nudge_hi")}
        sampler = comfy.samplers.KSAMPLER(eng.make_ksampler_function(opts, name="sy_node"))
        lat = latent["samples"]
        lat = comfy.sample.fix_empty_latent_channels(work, lat, latent.get("downscale_ratio_spacial", None))
        noise = comfy.sample.prepare_noise(lat, seed, latent.get("batch_index", None))
        if denoise >= 0.9999 and s["start_noise"] < 1.0:
            noise = noise * float(s["start_noise"])
        callback = latent_preview.prepare_callback(work, len(sig) - 1)
        out = comfy.sample.sample_custom(work, noise, s["cfg"], sampler, sig_t, positive, negative, lat,
                                         noise_mask=latent.get("noise_mask", None), callback=callback, seed=seed)
        res = latent.copy()
        res.pop("downscale_ratio_spacial", None)
        res["samples"] = out
        return (res, info_text(preset, s, eng.extra_calls(sig)))


def _register_dropdown():
    """Adds the DROPDOWN names to ComfyUI's KSampler sampler list. Quiet no-op outside ComfyUI."""
    try:
        import comfy.samplers as cs
        import comfy.k_diffusion.sampling as kds
    except Exception:
        return []
    added = []
    for name, opts in DROPDOWN.items():
        setattr(kds, "sample_%s" % name, eng.make_ksampler_function(opts, name=name))
        for lst in (cs.KSAMPLER_NAMES, cs.SAMPLER_NAMES):
            if name not in lst:
                lst.append(name)
        added.append(name)
    try:
        cs.KSampler.SAMPLERS = cs.SAMPLER_NAMES
    except Exception:
        pass
    return added


_register_dropdown()

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "SamplerPlus", SYSamplerPlus)
