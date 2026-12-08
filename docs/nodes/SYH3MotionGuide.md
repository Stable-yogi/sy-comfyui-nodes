# H3 Motion Guide SY (`SYH3MotionGuide`)

Source: `nodes/sy_h3_long_motion.py`

**What it does:** Makes the guide video for H3 Long Motion. The old person is hidden behind a grey depth shape, so the model sees the moves and not the old face or clothes. Keep the scene: the real background stays. Redraw the scene: the whole frame becomes depth. Moves only: the shape on black.

## Inputs

| Input | Type | Required | What it does | Range / options |
|---|---|---|---|---|
| images | IMAGE | yes | The frames of your video, at 24 frames per second. | picture batch [B,H,W,3] |
| geometry | DA3_GEOMETRY | yes | From Run Depth Anything 3, made from the same frames. |  |
| mask | MASK | yes | The person to replace, one mask per frame. | mask [B,H,W] |
| mode | COMBO | yes | What stays of your video besides the moves. | one of: keep the scene, redraw the scene, moves only |
| extra_words | STRING | yes | Optional. Added to the end of the prompt, for example the new place. | default '', multiline |
| grow | INT | no | Pixels around the person that are hidden too. More hides loose clothes and hair. | 0 to 128, default 16 |
| feather | INT | no | Soft edge of the hidden area, in pixels. | 0 to 64, default 4 |
| smooth_frames | INT | no | Frames on each side used to keep the grey steady. 0 is off. | 0 to 120, default 12 |

Outputs: `IMAGE`, `STRING`
