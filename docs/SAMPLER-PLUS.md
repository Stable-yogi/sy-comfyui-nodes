# SamplerPlus SY (DRAFT, not yet tested on real pictures)

One sampler node with presets for Krea 2 and MOSS. Pick the model in `preset`, plug in model, prompts and
latent, and run. Under `mode = my settings below` you can switch on extra parts one at a time.

| Part | What it does | Setting |
|---|---|---|
| Steps | euler = plain steps; 2m = smoother steps that lean on the last step | `solver` |
| Fresh noise | adds a little new noise each step, only while the noise level is high, for grain and skin texture | `fresh_noise`, `noise_below_off`, `noise_full_above` |
| Detail nudge | tells the model a slightly lower noise level than the real one, so it draws finer detail | `detail_nudge` |
| Restart | when the noise level reaches `restart_at`, jumps back up to `restart_to` once and runs a few steps again | `restart_at`, `restart_to`, `restart_steps` |
| Guidance window | cfg works only in the middle of the run; at the start and end it is 1 | `cfg_from`, `cfg_to` |
| Calmer start | makes the starting noise a little weaker (full denoise only) | `start_noise` |

The node also adds `sy_sampler` and `sy_sampler_clean` to the sampler list of the normal KSampler nodes.

## Credits

The code is written from scratch by Stable Yogi. The ideas come from these published works:

- Karras, Aittala, Aila, Laine (2022). *Elucidating the Design Space of Diffusion-Based Generative Models* (EDM):
  the plain Euler step and the idea of adding fresh noise only inside a noise window.
- Lu, Zhou, Bao, Chen, Li, Zhu (2022). *DPM-Solver++*: the 2nd order multistep step in data form (`2m`).
- Xu, Deng, Kuang, Wang, Tegmark, Jaakkola (2023). *Restart Sampling for Improving Generative Processes*.
- Kynkäänniemi, Aittala, Karras, Laine, Aila, Lehtinen (2024). *Applying Guidance in a Limited Interval
  Improves Sample and Distribution Quality in Diffusion Models*.
- The "Detail Daemon" idea (muerrilla): telling the model a lower noise level for more detail.
- Esser et al. (2024). *Scaling Rectified Flow Transformers* (SD3): the flow model form the presets assume.
