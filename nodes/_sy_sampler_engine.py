"""Sampler SY engine: one sampling loop with parts you can switch on and off.

Written by Stable Yogi. The ideas come from published research; credits in docs/SAMPLER-PLUS.md:
  - Euler and 2M steps in data form: Karras et al. 2022 (EDM), Lu et al. 2022 (DPM-Solver++).
  - fresh noise only inside a noise window: Karras et al. 2022 (the S_tmin / S_tmax window).
  - restart (jump back up, run a few steps again): Xu et al. 2023, "Restart Sampling".
  - telling the model a slightly lower noise level for more fine detail: the "Detail Daemon" idea.
  - guidance only in a middle window: Kynkaanniemi et al. 2024 (see sy_sampler_plus.py).

The loop is plain Python over numbers that support + - * (torch tensors in ComfyUI, floats in the
selftest), so every part can be checked without a graphics card.

A sigma list may hold an UPWARD jump (next sigma higher than the current one). The loop then adds
fresh noise to reach the higher level and runs on: that is how restart is done.
"""
import math

FLOW = "flow"   # x = (1 - s) * picture + s * noise   (Krea 2, MOSS, Flux, SD3 ...)
VE = "ve"       # x = picture + s * noise              (SDXL, SD 1.5 and other eps / v models)

SOLVERS = ("euler", "2m")


def smooth_window(s, lo, hi):
    """Pure function. 0 outside (lo, hi), rises to 1 in the middle and back to 0 (sin squared)."""
    if hi <= lo or s <= lo or s >= hi:
        return 0.0
    u = (s - lo) / (hi - lo)
    return math.sin(math.pi * u) ** 2


def smooth_ramp(s, lo, hi):
    """Pure function. 0 at or below lo, 1 at or above hi, a soft S curve between."""
    if s <= lo:
        return 0.0
    if s >= hi or hi <= lo:
        return 1.0
    u = (s - lo) / (hi - lo)
    return u * u * (3.0 - 2.0 * u)


def renoise_coeffs(kind, s_from, s_to):
    """Pure function. Moves a sample from noise level s_from UP to s_to: x_to = a * x + b * noise.
    Keeps the picture part and the noise part at the right size for the model kind."""
    if s_to <= s_from:
        return 1.0, 0.0
    if kind == FLOW:
        s_from = min(s_from, 1.0 - 1e-6)
        s_to = min(s_to, 1.0)
        a = (1.0 - s_to) / (1.0 - s_from)
        b2 = s_to * s_to - (a * s_from) ** 2
    else:
        a = 1.0
        b2 = s_to * s_to - s_from * s_from
    return a, math.sqrt(max(b2, 0.0))


def step_target(kind, s, t, eta):
    """Pure function. Where the plain step should land before fresh noise lifts it back to t.
    eta 0 = land on t (no noise). eta 1 = full ancestral step."""
    if eta <= 0.0 or t <= 0.0 or t >= s:
        return t
    eta = min(float(eta), 1.0)
    if kind == FLOW:
        return t * (1.0 - eta * (1.0 - t / s))
    up = eta * math.sqrt(max(t * t * (s * s - t * t) / (s * s), 0.0))
    up = min(up, t)
    return math.sqrt(max(t * t - up * up, 0.0))


def model_sigma(s, t, nudge, lo, hi):
    """Pure function. The noise level we TELL the model. A small nudge below the true level makes
    it draw finer detail. Never on the last step (t == 0) and never below t."""
    if nudge <= 0.0 or t <= 0.0:
        return s
    told = s * (1.0 - nudge * smooth_window(s, lo, hi))
    return max(told, t)


def restart_sigmas(sigmas, at, to, steps):
    """Pure function. Adds one restart to a falling sigma list: when the list first reaches `at`
    or lower, jump up to `to`, run `steps` steps back down to that point, then go on.
    Returns the new list (floats). No restart when the numbers do not make sense."""
    sig = [float(v) for v in sigmas]
    steps = int(steps)
    if steps < 1 or to <= at or len(sig) < 3:
        return sig
    j = None
    for i in range(1, len(sig) - 1):
        if 0.0 < sig[i] <= at:
            j = i
            break
    if j is None or to <= sig[j]:
        return sig
    low = sig[j]
    seg = [to * (low / to) ** (k / steps) for k in range(1, steps + 1)]
    seg[-1] = low
    return sig[:j + 1] + [to] + seg + sig[j + 1:]


def extra_calls(sigmas):
    """Pure function. How many model calls a sigma list costs (one per falling step)."""
    sig = [float(v) for v in sigmas]
    return sum(1 for i in range(len(sig) - 1) if sig[i + 1] < sig[i])


def _euler(x, s, t, d, state):
    if t <= 0.0:
        return d
    r = t / s
    return x * r + d * (1.0 - r)


def _two_m(x, s, t, d, state):
    """2nd order multistep in data form (DPM-Solver++ 2M idea): leans on the last step's guess."""
    if t <= 0.0:
        state["prev"] = None
        return d
    h = math.log(s / t)
    prev = state.get("prev")
    dd = d
    if prev is not None and prev[1] > 0.0 and h > 0.0:
        r = prev[1] / h
        dd = d + (d - prev[0]) * (1.0 / (2.0 * r))
    state["prev"] = (d, h)
    r_t = t / s
    return x * r_t + dd * (1.0 - r_t)


STEP_FUNCS = {"euler": _euler, "2m": _two_m}


def run_loop(call, x, sigmas, kind, noise, opts=None, step_fn=None, on_step=None):
    """The Sampler SY loop. Plain Python, no torch.

    call(x, told_sigma) -> denoised guess.   noise(s, t) -> fresh unit noise like x.
    opts: solver ('euler' | '2m'), eta (0..1 fresh noise per step), noise_lo / noise_hi (the
    window where fresh noise is used: off at or below noise_lo, full at or above noise_hi),
    nudge (0..0.3), nudge_lo / nudge_hi (the window where the nudge works), noise_scale.
    step_fn(x, s, t, d, state, call) may replace the solver (the Pro build passes its own).
    on_step(i, x, s, d) is called after each model call.
    """
    o = dict(opts or {})
    solver = o.get("solver", "euler")
    if step_fn is None:
        if solver not in STEP_FUNCS:
            raise ValueError("unknown solver %r. Pick one of: %s" % (solver, ", ".join(SOLVERS)))
        base = STEP_FUNCS[solver]
        step_fn = lambda x_, s_, t_, d_, st_, call_: base(x_, s_, t_, d_, st_)
    eta = float(o.get("eta", 0.0))
    n_lo, n_hi = float(o.get("noise_lo", 0.0)), float(o.get("noise_hi", 0.0))
    nudge = float(o.get("nudge", 0.0))
    u_lo, u_hi = float(o.get("nudge_lo", 0.15)), float(o.get("nudge_hi", 0.95))
    ns = float(o.get("noise_scale", 1.0))
    sig = [float(v) for v in sigmas]
    state = {}
    for i in range(len(sig) - 1):
        s, t = sig[i], sig[i + 1]
        if t > s:  # upward jump: restart
            a, b = renoise_coeffs(kind, s, t)
            x = x * a + noise(s, t) * (b * ns)
            state = {}
            continue
        if t == s:
            continue
        d = call(x, model_sigma(s, t, nudge, u_lo, u_hi))
        if on_step is not None:
            on_step(i, x, s, d)
        e = eta * smooth_ramp(s, n_lo, n_hi) if n_hi > n_lo else eta
        target = step_target(kind, s, t, e)
        x = step_fn(x, s, target, d, state, call)
        if target < t:
            a, b = renoise_coeffs(kind, target, t)
            x = x * a + noise(target, t) * (b * ns)
            state["prev"] = None  # the history no longer matches after fresh noise
    return x


def model_kind(model_sampling):
    """FLOW when the model mixes picture and noise as (1-s)*x + s*noise, else VE."""
    try:
        import comfy.model_sampling as cms
        if isinstance(model_sampling, cms.CONST):
            return FLOW
    except Exception:
        pass
    return FLOW if type(model_sampling).__name__.startswith("CONST") else VE


def make_ksampler_function(opts, step_fn=None, name="sy"):
    """A ComfyUI k-diffusion sampler function around run_loop (torch is imported here, not at top)."""
    def fn(model, x, sigmas, extra_args=None, callback=None, disable=None):
        import torch
        from comfy.k_diffusion.sampling import default_noise_sampler
        extra_args = {} if extra_args is None else extra_args
        ms = model.inner_model.model_patcher.get_model_object("model_sampling")
        kind = model_kind(ms)
        o = dict(opts)
        o["noise_scale"] = float(o.get("noise_scale", 1.0)) * float(getattr(ms, "noise_scale", 1.0))
        sampler = default_noise_sampler(x, seed=extra_args.get("seed", None))
        s_in = x.new_ones([x.shape[0]])

        def call(x_, told):
            return model(x_, s_in * told, **extra_args)

        def noise(s, t):
            return sampler(sigmas[0] * 0 + s, sigmas[0] * 0 + t)

        def on_step(i, x_, s, d):
            if callback is not None:
                callback({"x": x_, "i": i, "sigma": sigmas[i], "sigma_hat": sigmas[i], "denoised": d})

        with torch.no_grad():
            return run_loop(call, x, sigmas, kind, noise, o, step_fn, on_step)

    fn.__name__ = "sample_%s" % name
    return fn
