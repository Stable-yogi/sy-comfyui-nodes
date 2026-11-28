"""Steppe Latent Upscale SY: 2x or 4x latent upscale in one node, between the sampler and VAE Decode, no second
sampling pass. It picks the right Steppe model from the latent itself (16 channels = Wan 2.1 VAE: Krea 2, Qwen-Image,
Wan; 128 channels = FLUX.2 VAE: MOSS-Image, FLUX.2, Klein). The model math is a copy of ComfyUI-Steppe by
TensorForger (MIT), in nodes/_sy_steppe; licence copy: third_party/ComfyUI-Steppe/LICENSE. Weights are not included:
put steppe_wan_2_1_200M_1step.safetensors and steppe_flux_2_200M_1step.safetensors in models/latent_upscale_models."""
try:
    from ._sy_common import category, register
except ImportError:  # run as a plain file by the selftest
    from _sy_common import category, register

MODEL_FOLDER = "latent_upscale_models"
DEFAULT_FILES = {16: "steppe_wan_2_1_200M_1step.safetensors", 128: "steppe_flux_2_200M_1step.safetensors"}
FAMILY = {16: "Wan 2.1 VAE (Krea 2, Qwen-Image, Wan)", 128: "FLUX.2 VAE (MOSS-Image, FLUX.2, Klein)"}
SIZES = ("2x", "4x")
AUTO = "auto (from the latent)"


def pick_file(channels, choice, present):
    """Pure. Which model file to load for a latent with `channels` channels.
    choice = AUTO or a file name; present = file names found in models/latent_upscale_models."""
    if channels not in DEFAULT_FILES:
        raise ValueError("Steppe upscales Wan 2.1 VAE latents (16 channels) or FLUX.2 VAE latents (128 channels); "
                         "this latent has %d channels. Use another upscaler for this model." % channels)
    want = DEFAULT_FILES[channels] if choice == AUTO else choice
    family = "wan_2_1" if channels == 16 else "flux_2"
    if choice != AUTO and family not in want:
        raise ValueError("%s does not fit this latent: it is a %s latent, pick a steppe_%s_* file or auto."
                         % (want, FAMILY[channels], family))
    if want not in present:
        raise FileNotFoundError("%s is missing: put it in models/%s (download from TensorForger on Hugging Face)."
                                % (want, MODEL_FOLDER))
    return want


def pass_plan(size, hff, hff_second):
    """Pure. One hff value per 2x pass. 4x = two passes; the second one gets its own (softer) hff.
    hff below 0 = let the model decide (None)."""
    if size not in SIZES:
        raise ValueError("size must be 2x or 4x")
    norm = lambda v: None if v < 0 else round(float(v), 3)
    plan = [norm(hff)]
    if size == "4x":
        plan.append(norm(hff_second))
    return plan


def info_line(channels, file_name, plan, shape_in, shape_out, seconds):
    """Pure. The text the node returns."""
    hffs = ", ".join("auto" if h is None else "%g" % h for h in plan)
    return "Steppe %dx on a %s latent with %s (hff %s): %s -> %s in %.1f s." % (
        2 ** len(plan), FAMILY.get(channels, "?"), file_name, hffs, shape_in, shape_out, seconds)


_CACHE = {}


def _load(path, file_name):
    """Load once per file; ComfyUI's memory manager moves it between GPU and RAM."""
    import torch
    import comfy.model_management as mm
    import comfy.model_patcher
    try:
        from ._sy_steppe.catalog import CATALOG_BY_FILE_NAME
        from ._sy_steppe.model import load_upscaler_file
    except ImportError:
        from _sy_steppe.catalog import CATALOG_BY_FILE_NAME
        from _sy_steppe.model import load_upscaler_file
    if path in _CACHE:
        return _CACHE[path]
    entry = CATALOG_BY_FILE_NAME.get(file_name)
    if entry is not None and entry.sha256:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(16 * 1024 * 1024), b""):
                h.update(block)
        if h.hexdigest() != entry.sha256:
            raise ValueError("%s is damaged or not the released file (SHA-256 does not match). Download it again."
                             % file_name)
    dev = mm.get_torch_device()
    try:
        bf16 = mm.should_use_bf16(dev)
    except Exception:  # older ComfyUI: ask torch directly
        bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    up = load_upscaler_file(path, torch.bfloat16 if bf16 else torch.float32)
    patcher = comfy.model_patcher.ModelPatcher(up.model, load_device=dev, offload_device=mm.unet_offload_device())
    _CACHE.clear()  # keep one model in memory, not both
    _CACHE[path] = (up, patcher)
    return _CACHE[path]


def _model_list():
    try:
        import folder_paths
        _register_folder(folder_paths)
        files = [f for f in folder_paths.get_filename_list(MODEL_FOLDER) if f.startswith("steppe_")]
    except Exception:  # selftest without ComfyUI
        files = []
    return [AUTO] + sorted(files)


def _register_folder(folder_paths):
    import os
    if MODEL_FOLDER not in folder_paths.folder_names_and_paths:
        folder_paths.folder_names_and_paths[MODEL_FOLDER] = (
            [os.path.join(folder_paths.models_dir, MODEL_FOLDER)], {".safetensors"})


class SYSteppeUpscale:
    DESCRIPTION = ("2x or 4x latent upscale in one step, placed between the sampler and VAE Decode. No second "
                   "sampling pass and no prompt. Picks the Wan 2.1 or FLUX.2 model from the latent by itself.")
    CATEGORY = category("Resize")
    FUNCTION = "run"
    RETURN_TYPES = ("LATENT", "STRING")
    RETURN_NAMES = ("latent", "info")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "latent": ("LATENT", {"tooltip": "The latent from your sampler (Krea 2, Qwen, Wan, MOSS-Image, FLUX.2)."}),
            "size": (list(SIZES), {"default": "2x", "tooltip": "2x = one pass (seconds). 4x = two passes; decode with VAE Decode (Tiled)."}),
            "hff": ("FLOAT", {"default": 0.9, "min": -1.0, "max": 1.0, "step": 0.01,
                              "tooltip": "Fine detail of the first pass, 0 to 1. -1 = the model decides."}),
            "hff_second": ("FLOAT", {"default": 0.6, "min": -1.0, "max": 1.0, "step": 0.01,
                                     "tooltip": "Fine detail of the 4x second pass. 0.6 keeps skin and drawings calm."}),
            "model": (_model_list(), {"default": AUTO, "tooltip": "auto picks the file that fits the latent. Files live in models/latent_upscale_models."}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF,
                             "tooltip": "Noise seed of the upscaler. Same seed = same result."}),
        }}

    def run(self, latent, size, hff, hff_second, model, seed):
        import time
        import torch
        import comfy.model_management as mm
        import comfy.utils
        import folder_paths
        try:
            from ._sy_steppe.sampling import UpscaleSettings
        except ImportError:
            from _sy_steppe.sampling import UpscaleSettings
        _register_folder(folder_paths)
        t0 = time.time()
        samples = latent["samples"]
        channels = int(samples.shape[1])
        present = set(folder_paths.get_filename_list(MODEL_FOLDER))
        file_name = pick_file(channels, model, present)
        up, patcher = _load(folder_paths.get_full_path(MODEL_FOLDER, file_name), file_name)
        plan = pass_plan(size, hff, hff_second)
        shape_in = "x".join(str(int(v)) for v in samples.shape[-2:])
        bar = comfy.utils.ProgressBar(len(plan))
        x = samples
        for i, h in enumerate(plan):
            settings = up.resolve_settings(UpscaleSettings(spatial=True, temporal=False, hff=h, guidance=1.0,
                                                           steps=None, seed=int(seed) + i))
            mm.load_models_gpu([patcher])
            x = up.upscale(x, settings, patcher.load_device, mm.throw_exception_if_processing_interrupted)
            bar.update(1)
        out = {k: v for k, v in latent.items() if k != "noise_mask"}
        out["samples"] = x.to(mm.intermediate_device())
        shape_out = "x".join(str(int(v)) for v in x.shape[-2:])
        return (out, info_line(channels, file_name, plan, shape_in, shape_out, time.time() - t0))


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "SteppeUpscale", SYSteppeUpscale)
NODE_DISPLAY_NAME_MAPPINGS["SYSteppeUpscale"] = "Steppe Latent Upscale SY"
