# Steppe Latent Upscale SY (`SYSteppeUpscale`)

Source: `nodes/sy_steppe_upscale.py` (model code in `nodes/_sy_steppe/`, MIT, see NOTICE.md)

**What it does:** Makes the latent from your sampler 2x or 4x bigger in one step, before VAE Decode. No prompt and no second sampling pass. It reads the latent and picks the right model file by itself: 16 channels (Krea 2, Qwen-Image, Wan) or 128 channels (MOSS-Image, FLUX.2, Klein). Says what it did and how long it took.

**Inputs:** latent; size (2x = one pass, 4x = two passes); hff (fine detail of the first pass, 0.9); hff_second (fine detail of the 4x second pass, 0.6 keeps skin calm); model (auto, or a steppe_* file); seed.

**Outputs:** latent (the bigger one), info (one line of text).

**Needs:** `steppe_wan_2_1_200M_1step.safetensors` and/or `steppe_flux_2_200M_1step.safetensors` in `models/latent_upscale_models`. The node checks each file against its released checksum.

**Best on:** Krea 2 (tested: colours stay as they were). On MOSS-Image the FLUX.2 file makes skin warmer and stronger in colour (tested at every hff value), so for MOSS-Image a trained-model upscale is the better pick for now.

**Tip:** after 4x use VAE Decode (Tiled); a 4x latent is too big for the plain VAE Decode on most cards.

**Refuses:** a latent with another channel count (SD 1.5, SDXL, FLUX.1), a model file of the wrong family, a missing or damaged file. Each with a plain message.
