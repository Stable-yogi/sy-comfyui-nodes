# H3 Long Motion SY (`SYH3LongMotion`)

Source: `nodes/sy_h3_long_motion.py`

**What it does:** Draws a long H3 video that follows a guide video. The work is cut into windows of the same size, so a longer video takes more time but not more card memory. Every window sees your character image again and opens on the real end of the window before it.

## Inputs

| Input | Type | Required | What it does | Range / options |
|---|---|---|---|---|
| model | MODEL | yes | The H3 reference model with its LoRAs. |  |
| clip | CLIP | yes | The H3 text encoder. |  |
| vae | VAE | yes | The H3 video VAE. |  |
| audio_vae | VAE | yes | The H3 audio VAE. |  |
| sampler | SAMPLER | yes | The sampler used for every window. |  |
| sigmas | SIGMAS | yes | The step plan used for every window. |  |
| guide | IMAGE | yes | The guide frames at 24 per second. They become <Video 1>. The video gets the same length. | picture batch [B,H,W,3] |
| character | IMAGE | yes | The new person, <Picture 1> in the prompt. A full-body image works best. | picture batch [B,H,W,3] |
| prompt | STRING | yes | Link the prompt of H3 Motion Guide here, or write your own. | default '', multiline |
| width | INT | yes | Video width. | 64 to 4096, step 32, default 864 |
| height | INT | yes | Video height. | 64 to 4096, step 32, default 480 |
| seed | INT | yes | The seed. Each window gets its own from this one. | 0 to 18446744073709551615, default 7 |
| image_2 | IMAGE | no | Optional. <Picture 2>: another view of the person, or the empty place. | picture batch [B,H,W,3] |
| image_3 | IMAGE | no | Optional. <Picture 3>: one more view. | picture batch [B,H,W,3] |
| sound | AUDIO | no | Optional. The sound of your video, when the person speaks. The mouth then follows the words. Leave it empty for music. |  |
| window_frames | COMBO | no | 73 follows fast moves better and needs less memory. 124 has fewer joins. | one of: 73, 124 |
| overlap_frames | COMBO | no | Frames each window keeps from the one before. More is smoother and slower. | one of: 5, 22, 39 |
| colour_hold | FLOAT | no | Pulls the colour of each window back to the first one. 0 is off. | 0.0 to 1.0, step 0.05, default 0.5 |
| ref_image_size | COMBO | no | max keeps more of the face from a big image, and is slower. | one of: match, max |

Outputs: `IMAGE`, `STRING`
