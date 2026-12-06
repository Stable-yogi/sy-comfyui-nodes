import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import sy_h3_engine as m
import _sy_tela_plan as P
import _sy_tela_client as C

BENCH_KNOTS = [1.0, 0.976744, 0.947368, 0.909091, 0.857143, 0.782609, 0.666667, 0.461538, 0.0]


def take_graph(sampler="res_multistep", sigmas=None, lora=False, shift=True):
    """The shape of a plain H3 first/last-frame take, as ComfyUI's API format writes it."""
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl.safetensors", "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "v.safetensors"}},
        "5": {"class_type": "LoadImage", "inputs": {"image": "start.png"}},
        "6": {"class_type": "LoadImage", "inputs": {"image": "end.png"}},
        "20": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "slow natural motion"}},
        "21": {"class_type": "PrimitiveInt", "inputs": {"value": 1344}},
        "22": {"class_type": "PrimitiveInt", "inputs": {"value": 768}},
        "7": {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": ["1", 0], "shift_video": 12.0, "shift_audio": 3.0}},
        "8": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "first_frame": ["5", 0], "prompt": ["20", 0],
                                                                "width": ["21", 0], "height": ["22", 0], "length": 124, "last_frame": ["6", 0]}},
        "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": 7}},
        "10": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": sampler}},
        "11": {"class_type": "BasicScheduler", "inputs": {"model": ["7", 0], "scheduler": "simple", "steps": 20, "denoise": 1.0}},
        "12": {"class_type": "BasicGuider", "inputs": {"model": ["7", 0], "conditioning": ["8", 0]}},
        "13": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["12", 0], "sampler": ["10", 0], "sigmas": ["11", 0], "latent_image": ["8", 1]}},
        "14": {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["3", 0]}},
        "15": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["13", 1]}},
        "16": {"class_type": "CreateVideo", "inputs": {"images": ["14", 0], "audio": ["15", 0], "fps": 24.0}},
        "30": {"class_type": "SYH3Engine", "inputs": {"engine": "Tela", "video": ["16", 0]}},
    }
    if sigmas is not None:
        g["11"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": sigmas}}
    if lora:
        g["40"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "turbo_8step.safetensors", "strength_model": 1.0}}
        g["7"]["inputs"]["model"] = ["40", 0]
    if not shift:
        g["12"]["inputs"]["model"] = ["1", 0]
    return g


def recast_graph(pictures=1, picture_node="SYRefImageSize", keep_sound=True):
    """The shape of the Recast suite job: reference pictures + guide video, turbo LoRA switch, beta scheduler."""
    g = {
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_ref2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "8": {"class_type": "PrimitiveBoolean", "inputs": {"value": True}},
        "9": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["4", 0], "lora_name": "turbo_4step.safetensors", "strength_model": 1.0}},
        "10": {"class_type": "ComfySwitchNode", "inputs": {"switch": ["8", 0], "on_false": ["4", 0], "on_true": ["9", 0]}},
        "11": {"class_type": "SYIfElseNumber", "inputs": {"condition": ["8", 0], "if_true": 6.0, "if_false": 20.0, "rounding": "nearest"}},
        "13": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["10", 0], "lora_name": "h3_character_swap_v1.5.safetensors", "strength_model": 0.8}},
        "15": {"class_type": "SYH3LowVRAM", "inputs": {"model": ["13", 0]}},
        "16": {"class_type": "SYH3ForecastSpeedUp", "inputs": {"model": ["15", 0]}},
        "18": {"class_type": "LoadVideo", "inputs": {"file": "clip.mp4"}},
        "19": {"class_type": "GetVideoComponents", "inputs": {"video": ["18", 0]}},
        "22": {"class_type": "SYH3Length", "inputs": {"seconds": 5.0}},
        "23": {"class_type": "GetImageSize", "inputs": {"image": ["19", 0]}},
        "24": {"class_type": "LoadImage", "inputs": {"image": "face.png"}},
        "25": {"class_type": picture_node, "inputs": {"image": ["24", 0]}},
        "26": {"class_type": "SYH3SwapPrompt", "inputs": {"who": "x"}},
        "28": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
            "prompt": ["26", 0], "width": ["23", 0], "height": ["23", 1], "length": ["22", 0], "ref_image_size": "match",
            "ref_images.ref_image_0": ["25", 0], "ref_videos.ref_video_0": ["19", 0],
            "ref_video_audios.ref_video_audio_0": ["19", 2]}},
        "29": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "er_sde"}},
        "30": {"class_type": "BasicScheduler", "inputs": {"model": ["16", 0], "scheduler": "beta", "steps": ["11", 1], "denoise": 1.0}},
        "31": {"class_type": "RandomNoise", "inputs": {"noise_seed": 7}},
        "32": {"class_type": "BasicGuider", "inputs": {"model": ["16", 0], "conditioning": ["28", 0]}},
        "33": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["31", 0], "guider": ["32", 0], "sampler": ["29", 0], "sigmas": ["30", 0], "latent_image": ["28", 1]}},
        "34": {"class_type": "VAEDecode", "inputs": {"samples": ["33", 0]}},
        "35": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["33", 1]}},
        "41": {"class_type": "PrimitiveBoolean", "inputs": {"value": keep_sound}},
        "42": {"class_type": "ComfySwitchNode", "inputs": {"switch": ["41", 0], "on_false": ["35", 0], "on_true": ["19", 2]}},
        "36": {"class_type": "CreateVideo", "inputs": {"images": ["34", 0], "audio": ["42", 0], "fps": 24.0}},
        "50": {"class_type": "SYH3Engine", "inputs": {"engine": "Tela", "video": ["36", 0]}},
    }
    for i in range(1, pictures):
        g["6%d" % i] = {"class_type": "LoadImage", "inputs": {"image": "side%d.png" % i}}
        g["28"]["inputs"]["ref_images.ref_image_%d" % i] = ["6%d" % i, 0]
    return g


def run():
    n = 0
    # knots: ComfyUI simple scheduler, 8 steps, shift 6 = the bench's hand-written list
    k = P.schedule_knots("simple", 8, 6.0)
    assert len(k) == 9 and all(abs(a - b) < 1e-5 for a, b in zip(k, BENCH_KNOTS)), k; n += 1
    assert P.schedule_knots("simple", 20, 12.0)[0] == 1.0 and P.schedule_knots("simple", 20, 12.0)[-1] == 0.0; n += 1
    assert P.knots_text([1.0, 0.976744, 0.0]) == "1.0,0.976744,0.0"; n += 1
    assert P.parse_manual_sigmas("1.0, 0.5") == [1.0, 0.5, 0.0]; n += 1
    for bad in (("karras", 8, 6.0), ("simple", 0, 6.0)):
        try:
            P.schedule_knots(*bad)
        except P.PlanError:
            n += 1
        else:
            raise AssertionError("expected PlanError for %r" % (bad,))
    try:
        P.schedule_knots("simple", 8, 6.0, denoise=0.5)
    except P.PlanError:
        n += 1
    assert P.snap_frames(124) == 124 and P.snap_frames(120) == 124 and P.snap_frames(1) == 5; n += 1
    assert P.lora_mode("x_int8_convrot.safetensors") == "fold" and P.lora_mode("minimax-h3-fl2va-nvfp4.safetensors") == "branch"; n += 1

    # the plain take: everything is read from the graph
    g = take_graph()
    plan = P.finish_plan(g.get, P.plan_from_graph(g.get, ["16", 0]), {})
    assert plan["checkpoint"] == "minimax_h3_fl2va_pruned_int8_convrot.safetensors"; n += 1
    assert plan["prompt"] == "slow natural motion" and plan["width"] == 1344 and plan["height"] == 768; n += 1
    assert plan["frames"] == 124 and plan["seed"] == 7 and plan["cfg"] == 1.0; n += 1
    assert plan["sampler"] == "euler" and any("res_multistep" in x for x in plan["notes"]); n += 1
    assert plan["first_frame"] == ("file", "start.png") and plan["last_frame"] == ("file", "end.png"); n += 1
    assert (plan["shift_video"], plan["shift_audio"]) == (12.0, 3.0) and len(plan["knots"]) == 21; n += 1
    req = P.build_request(plan, "C:/a/start.png", "C:/a/end.png", "C:/t/out.mp4", spark=False)
    assert req["frames"] == 124 and req["first_frame"] == "C:/a/start.png" and "spark=off" in req["options"]; n += 1
    assert "shift=12/3" in req["options"] and all(isinstance(o, str) for o in req["options"]) and req["audio"] == "generate"; n += 1

    # the bench job: turbo LoRA + manual sigmas + euler
    g = take_graph(sampler="euler", sigmas=", ".join(str(x) for x in BENCH_KNOTS), lora=True)
    plan = P.finish_plan(g.get, P.plan_from_graph(g.get, ["16", 0]), {"prompt": "linked prompt", "seed": 42})
    assert plan["loras"] == [("turbo_8step.safetensors", 1.0)] and plan["sampler"] == "euler" and not plan["notes"]; n += 1
    assert plan["prompt"] == "linked prompt" and plan["seed"] == 42 and len(plan["knots"]) == 9; n += 1
    cmd = P.serve_command(plan)
    assert "--checkpoint minimax_h3_fl2va_pruned_int8_convrot.safetensors" in cmd and "turbo_8step.safetensors:1" in cmd and ":branch" not in cmd; n += 1
    assert "8 steps" in P.summary(plan); n += 1
    g["16"]["inputs"].pop("audio")
    assert P.plan_from_graph(g.get, ["16", 0])["audio"] == "none"; n += 1

    # no shift node = the model's own 12/3
    g = take_graph(shift=False)
    g["11"]["inputs"]["model"] = ["1", 0]
    plan = P.plan_from_graph(g.get, ["16", 0])
    assert (plan["shift_video"], plan["shift_audio"]) == (12.0, 3.0); n += 1

    # values worked out by other nodes: a clear reason, and the linked input fixes it
    g = take_graph()
    g["21"] = {"class_type": "SYResolutionPick", "inputs": {"preset": "x"}}
    plan = P.plan_from_graph(g.get, ["16", 0])
    try:
        P.finish_plan(g.get, plan, {})
    except P.PlanError as e:
        assert "SYResolutionPick" in str(e) and "Link" in str(e); n += 1
    assert P.finish_plan(g.get, plan, {"width": 1280})["width"] == 1280; n += 1
    try:
        P.finish_plan(g.get, plan, {"width": 1300})
    except P.PlanError as e:
        assert "32" in str(e); n += 1

    # a switch picks the branch
    g = take_graph()
    g["50"] = {"class_type": "PrimitiveBoolean", "inputs": {"value": True}}
    g["51"] = {"class_type": "ComfySwitchNode", "inputs": {"switch": ["50", 0], "on_true": ["21", 0], "on_false": 99}}
    g["8"]["inputs"]["width"] = ["51", 0]
    assert P.finish_plan(g.get, P.plan_from_graph(g.get, ["16", 0]), {})["width"] == 1344; n += 1

    # jobs this version does not copy say so
    for change in ("ref", "nosampler", "nolink"):
        g = take_graph()
        link = ["16", 0]
        if change == "ref":
            g["8"]["class_type"] = "SomeOtherConditioning"
        elif change == "nosampler":
            g["14"]["inputs"]["samples"] = None
            g["15"]["inputs"]["samples"] = None
        else:
            link = None
        try:
            P.plan_from_graph(g.get, link)
        except P.PlanError:
            n += 1
        else:
            raise AssertionError("expected PlanError for %s" % change)

    # beta scheduler = ComfyUI's (scipy) numbers, checked against ComfyUI 2026-12-06
    for steps, shift, want in ((4, 6.0, [1.0, 0.965625, 0.857632, 0.563395, 0.0]),
                               (6, 12.0, [1.0, 0.991727, 0.969359, 0.92336, 0.820614, 0.548708, 0.0])):
        got = P.schedule_knots("beta", steps, shift)
        assert len(got) == len(want) and all(abs(a - b) < 1e-5 for a, b in zip(got, want)), got; n += 1
    assert abs(P.beta_ppf(0.5, 0.6, 0.6) - 0.5) < 1e-9 and P.beta_ppf(1.0, 0.6, 0.6) == 1.0; n += 1

    # the Recast job: reference picture (made by another node) + guide video from Load Video
    g = recast_graph()
    plan = P.plan_from_graph(g.get, ["36", 0])
    assert plan["mode"] == "reference" and plan["checkpoint"] == "minimax_h3_ref2va_pruned_int8_convrot.safetensors"; n += 1
    assert plan["loras"] == [("turbo_4step.safetensors", 1.0), ("h3_character_swap_v1.5.safetensors", 0.8)], plan["loras"]; n += 1
    assert len(plan["knots"]) == 7 and plan["sampler"] == "euler" and plan["audio"] == "forced"; n += 1
    assert plan["ref_video"] == ("file", "clip.mp4") and plan["ref_images"] == [("link", ["25", 0])]; n += 1
    assert set(plan["skipped_model_nodes"]) >= {"SYH3LowVRAM", "SYH3ForecastSpeedUp"}; n += 1
    try:
        P.finish_plan(g.get, plan, {})
    except P.PlanError as e:
        assert "SYH3SwapPrompt" in str(e); n += 1
    ov = {"prompt": "swap", "width": 1344, "height": 768, "length": 120}
    done = P.finish_plan(g.get, plan, ov)
    assert done["frames"] == 124 and P.missing_links(done, ov) and "ref_image_1" in P.missing_links(done, ov)[0]; n += 1
    ov["ref_image_1"] = object()
    assert P.missing_links(done, ov) == []; n += 1
    req = P.build_request(done, None, None, "C:/t/o.mp4", ref_paths=["C:/a/r1.png" + P.ref_size(done), "C:/a/clip.mp4"])
    assert req["refs"] == ["C:/a/r1.png:1.032mp", "C:/a/clip.mp4"] and req["audio"] == "forced" and req["size"] == "1344x768"; n += 1
    assert "first_frame" not in req and "references: 1 picture(s), 1 guide video; sound: forced" in P.summary(done); n += 1
    # turbo off: the switch drops the LoRA and the if/else gives 20 steps
    g["8"]["inputs"]["value"] = False
    plan = P.plan_from_graph(g.get, ["36", 0])
    assert plan["loras"] == [("h3_character_swap_v1.5.safetensors", 0.8)] and len(plan["knots"]) == 21; n += 1
    # pro: three pictures straight from Load Image, H3's own sound
    g = recast_graph(pictures=3, picture_node="LoadImage", keep_sound=False)
    g["25"] = {"class_type": "LoadImage", "inputs": {"image": "face.png"}}
    plan = P.plan_from_graph(g.get, ["36", 0])
    assert plan["ref_images"] == [("file", "face.png"), ("file", "side1.png"), ("file", "side2.png")] and plan["audio"] == "generate"; n += 1
    plan["ref_image_size"] = "max"
    assert P.ref_size(plan) == ""; n += 1
    # refusals: two guide videos, a soundtrack from somewhere else
    for change in ("twovideos", "othersound"):
        g = recast_graph()
        if change == "twovideos":
            g["28"]["inputs"]["ref_videos.ref_video_1"] = ["19", 0]
        else:
            g["70"] = {"class_type": "LoadAudio", "inputs": {"audio": "v.wav"}}
            g["28"]["inputs"]["ref_video_audios.ref_video_audio_0"] = ["70", 0]
        try:
            P.plan_from_graph(g.get, ["36", 0])
        except P.PlanError:
            n += 1
        else:
            raise AssertionError("expected PlanError for %s" % change)
    # standalone reference sound from Load Audio is copied
    g = recast_graph()
    g["70"] = {"class_type": "LoadAudio", "inputs": {"audio": "voice.wav"}}
    g["28"]["inputs"]["ref_audios.ref_audio_0"] = ["70", 0]
    assert P.plan_from_graph(g.get, ["36", 0])["ref_audios"] == [("file", "voice.wav")]; n += 1
    # the whole-number output of If/Else rounds
    g = {"1": {"class_type": "SYIfElseNumber", "inputs": {"condition": False, "if_true": 1.0, "if_false": 2.5, "rounding": "floor"}}}
    assert P.resolve(g.get, ["1", 1], "x") == 2 and P.resolve(g.get, ["1", 0], "x") == 2.5; n += 1

    # lazy choice: the ComfyUI branch runs only when it is needed
    assert m.pick_lazy("ComfyUI", False, True) == ["video"] and m.pick_lazy("ComfyUI", True, True) == []; n += 1
    assert m.pick_lazy("Tela", False, True) == [] and m.pick_lazy("Tela", False, False) == ["video"]; n += 1
    try:
        m.pick_lazy("Other", False, False)
    except ValueError:
        n += 1

    # Tela address: this computer only
    assert C.base_url("127.0.0.1:8765") == "http://127.0.0.1:8765" and C.base_url("http://localhost:9000/") == "http://localhost:9000"; n += 1
    for bad in ("example.com:8765", "192.168.0.5:8765", "127.0.0.1", "127.0.0.1:abc"):
        try:
            C.base_url(bad)
        except C.TelaError:
            n += 1
        else:
            raise AssertionError("expected TelaError for %r" % bad)
    try:
        C.health("127.0.0.1:1")  # nothing listens on port 1
    except C.TelaError as e:
        assert "tela serve" in str(e); n += 1

    # engine ComfyUI passes the video through untouched, with no graph needed
    node = m.SYH3Engine()
    assert node.check_lazy_status("ComfyUI", "127.0.0.1:8765", True, False) == ["video"]; n += 1
    sentinel = object()
    out = node.run("ComfyUI", "127.0.0.1:8765", True, False, video=sentinel)
    assert out[0] is sentinel and out[1] == "engine: ComfyUI"; n += 1
    assert m.SYH3Engine.RETURN_TYPES == ("VIDEO", "STRING"); n += 1
    # a reused node object after a finished run (state None) must not crash the lazy check (GPU test 2026-12-06)
    node = m.SYH3Engine(); node._state = None
    assert node.check_lazy_status("ComfyUI", "127.0.0.1:8765", True, False, video=object()) == []; n += 1
    node._state = None
    assert node.check_lazy_status("Tela", "127.0.0.1:8765", True, False, video=object()) == []; n += 1
    node._state = None
    assert node.check_lazy_status("Tela", "127.0.0.1:8765", True, False, video=None) == ["video"]; n += 1
    # a job with a guide video stays on ComfyUI (GPU test 2026-12-06: Tela gave a split frame), before Tela is asked
    g = recast_graph()
    g["900"] = {"class_type": "SYH3Engine", "inputs": {"video": ["36", 0]}}

    class _Dyn:
        def get_node(self, nid):
            return g[nid]
    plan, reason = m.SYH3Engine()._prepare("Tela", "127.0.0.1:1", m._overrides(None, None, None, None, None, {}, None), _Dyn(), "900")
    assert plan is None and "guide video" in reason, reason; n += 1
    return n
