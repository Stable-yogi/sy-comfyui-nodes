import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import _sy_sampler_engine as eng
import sy_sampler_plus as m


def _raises(fn, *args, text=""):
    try:
        fn(*args)
    except ValueError as e:
        assert text in str(e), str(e)
        return
    raise SystemExit("expected ValueError")


def _close(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


class _Sig:  # stands in for a torch tensor in cfg_window
    def __init__(self, v):
        self.v = v

    def flatten(self):
        return [self.v]


def run():
    n = 0
    # windows
    assert eng.smooth_window(0.5, 0.0, 1.0) == 1.0; n += 1
    assert eng.smooth_window(0.0, 0.0, 1.0) == 0.0 and eng.smooth_window(1.2, 0.0, 1.0) == 0.0; n += 1
    assert eng.smooth_window(0.5, 1.0, 0.0) == 0.0; n += 1
    assert eng.smooth_ramp(0.05, 0.1, 0.4) == 0.0 and eng.smooth_ramp(0.5, 0.1, 0.4) == 1.0; n += 1
    assert _close(eng.smooth_ramp(0.25, 0.1, 0.4), 0.5); n += 1

    # renoise keeps the picture part and gives the right noise size (flow and ve)
    for s_from, s_to in ((0.2, 0.5), (0.05, 0.9), (0.4, 0.41)):
        a, b = eng.renoise_coeffs(eng.FLOW, s_from, s_to)
        assert _close(a * (1 - s_from), 1 - s_to); n += 1
        assert _close((a * s_from) ** 2 + b * b, s_to * s_to); n += 1
        a, b = eng.renoise_coeffs(eng.VE, s_from, s_to)
        assert a == 1.0 and _close(s_from ** 2 + b * b, s_to ** 2); n += 1
    assert eng.renoise_coeffs(eng.FLOW, 0.5, 0.3) == (1.0, 0.0); n += 1

    # step target
    assert eng.step_target(eng.FLOW, 0.8, 0.6, 0.0) == 0.6; n += 1
    assert eng.step_target(eng.FLOW, 0.8, 0.0, 1.0) == 0.0; n += 1
    tg = eng.step_target(eng.FLOW, 0.8, 0.6, 1.0)
    assert 0.0 < tg < 0.6 and _close(tg, 0.6 * 0.6 / 0.8); n += 1
    tv = eng.step_target(eng.VE, 10.0, 5.0, 1.0)
    assert 0.0 < tv < 5.0; n += 1

    # detail nudge
    assert eng.model_sigma(0.5, 0.4, 0.0, 0.15, 0.95) == 0.5; n += 1
    assert eng.model_sigma(0.5, 0.0, 0.2, 0.15, 0.95) == 0.5; n += 1
    ms = eng.model_sigma(0.55, 0.3, 0.2, 0.15, 0.95)
    assert _close(ms, 0.55 * 0.8); n += 1
    assert eng.model_sigma(0.55, 0.5, 0.2, 0.15, 0.95) == 0.5; n += 1  # never below t

    # restart list
    base = [1.0, 0.8, 0.6, 0.4, 0.2, 0.0]
    assert eng.restart_sigmas(base, 0.0, 0.0, 0) == base; n += 1
    assert eng.restart_sigmas(base, 0.5, 0.4, 2) == base; n += 1  # to <= at
    r = eng.restart_sigmas(base, 0.45, 0.7, 3)
    assert r[:4] == [1.0, 0.8, 0.6, 0.4] and r[4] == 0.7; n += 1
    assert r[7] == 0.4 and r[8:] == [0.2, 0.0]; n += 1
    assert all(r[i + 1] < r[i] for i in range(4, 7)); n += 1
    assert eng.extra_calls(base) == 5 and eng.extra_calls(r) == 8; n += 1

    # the loop on floats: a model that always guesses the same picture c ends exactly on c
    c, n0 = 0.37, 1.3
    sig = [1.0, 0.75, 0.5, 0.3, 0.12, 0.0]
    noise = lambda s, t: 0.9 if t > 0.4 else -0.6
    call = lambda x, told: c
    for solver in eng.SOLVERS:
        for opts in ({}, {"eta": 1.0, "noise_lo": 0.1, "noise_hi": 0.4}, {"nudge": 0.2}):
            o = dict(opts, solver=solver)
            out = eng.run_loop(call, n0, eng.restart_sigmas(sig, 0.35, 0.6, 2), eng.FLOW, noise, o)
            assert _close(out, c), (solver, opts, out); n += 1

    # plain euler on a flow model stays on the straight line (1-s)*c + s*noise at every step
    seen = []
    eng.run_loop(call, n0, sig, eng.FLOW, noise, {"solver": "euler"}, on_step=lambda i, x, s, d: seen.append((x, s)))
    assert len(seen) == 5; n += 1
    for x, s in seen:
        assert _close(x, (1 - s) * c + s * n0); n += 1

    # the model is told the nudged sigma
    told = []
    eng.run_loop(lambda x, t: told.append(t) or c, n0, sig, eng.FLOW, noise, {"nudge": 0.2})
    assert told[0] == 1.0 and told[-1] == 0.12 and told[2] < 0.5; n += 1
    _raises(eng.run_loop, call, n0, sig, eng.FLOW, noise, {"solver": "bogus"}, text="unknown solver")

    n += 1

    # node: resolve
    s = m.resolve("Krea 2 Turbo", m.MODES[0], 0, 0.0, {})
    assert s["steps"] == 8 and s["cfg"] == 1.0 and s["scheduler"] == "simple" and s["eta"] == 0.0; n += 1
    s = m.resolve("MOSS", m.MODES[0], 30, 5.0, {"eta": 0.9})
    assert s["steps"] == 30 and s["cfg"] == 5.0 and s["eta"] == 0.5; n += 1  # mine ignored in preset mode
    s = m.resolve("MOSS", m.MODES[1], 0, 0.0, {"eta": 0.9, "scheduler": "beta", "solver": "2m"})
    assert s["eta"] == 0.9 and s["scheduler"] == "beta" and s["solver"] == "2m" and s["steps"] == 25; n += 1
    _raises(m.resolve, "nope", m.MODES[0], 0, 0.0, {}, text="unknown preset"); n += 1
    _raises(m.resolve, "MOSS", "x", 0, 0.0, {}, text="mode"); n += 1
    _raises(m.resolve, "MOSS", m.MODES[1], 0, 0.0, {"solver": "x"}, text="solver"); n += 1
    _raises(m.resolve, "MOSS", m.MODES[1], 0, 0.0, {"start_noise": 0.2}, text="start_noise"); n += 1
    _raises(m.resolve, "MOSS", m.MODES[0], -1, 0.0, {}, text="0 or more"); n += 1
    for p in m.PRESETS:
        assert p in m.NOTES; n += 1
        assert m.PRESETS[p]["scheduler"] in m.SCHEDULERS; n += 1

    # info text
    t = m.info_text("Krea 2 Turbo", m.resolve("Krea 2 Turbo", m.MODES[0], 0, 0.0, {}), 8)
    assert t.startswith("Krea 2 Turbo: 8 steps, cfg 1, simple, euler. 8 model calls."); n += 1
    mine = {"eta": 0.5, "nudge": 0.1, "restart_at": 0.3, "restart_to": 0.6, "restart_steps": 2,
            "start_noise": 0.9, "cfg_lo": 0.2, "cfg_hi": 0.8}
    t = m.info_text("MOSS", m.resolve("MOSS", m.MODES[1], 0, 0.0, mine), 27)
    for part in ("fresh noise 0.5", "detail nudge 0.1", "restart 0.3 to 0.6", "start noise 0.9", "cfg only between 0.2 and 0.8"):
        assert part in t, t; n += 1

    # guidance window
    fn = m.cfg_window(4.0, 0.2, 0.8)
    assert _close(fn({"sigma": _Sig(0.5), "cond": 2.0, "uncond": 1.0}), 5.0); n += 1
    assert _close(fn({"sigma": _Sig(0.9), "cond": 2.0, "uncond": 1.0}), 2.0); n += 1

    # dropdown names: draft list, no ComfyUI here, so registration is a quiet no-op
    assert set(m.DROPDOWN) == {"sy_sampler", "sy_sampler_clean"}; n += 1
    assert m._register_dropdown() == []; n += 1
    assert eng.make_ksampler_function({}, name="x").__name__ == "sample_x"; n += 1
    return n


if __name__ == "__main__":
    print("checks:", run())
