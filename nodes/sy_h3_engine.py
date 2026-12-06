"""H3 Engine SY: one switch that renders a MiniMax H3 video job with ComfyUI (as before) or with a Tela server.

Put it between the H3 video (CreateVideo) and Save Video. Engine ComfyUI: the video passes through unchanged.
Engine Tela: the node reads the same job from the graph (model, LoRAs, shift, sampler, steps, seed, prompt, size,
length, first and last frame, or the reference pictures), sends it to a warm `tela serve` on this computer and returns Tela's video with sound.
Jobs with a guide video still render with ComfyUI (Tela did not match them in our tests).
The ComfyUI sampling branch then never runs. When Tela is not running or the job holds something Tela cannot copy,
the node runs the normal ComfyUI branch and says why in `info`.
"""
import os
import time
import uuid

try:
    from ._sy_common import category, register, safe_join
    from . import _sy_tela_plan as P
    from . import _sy_tela_client as C
except ImportError:  # run as a plain file by the selftest
    from _sy_common import category, register, safe_join
    import _sy_tela_plan as P
    import _sy_tela_client as C

ENGINES = ("ComfyUI", "Tela")
DEFAULT_ADDRESS = "127.0.0.1:8765"


def pick_lazy(engine, have_video, tela_ready):
    """Pure function. Which lazy inputs to ask ComfyUI for. The ComfyUI branch runs only when it is needed."""
    if engine not in ENGINES:
        raise ValueError("engine must be one of: %s" % ", ".join(ENGINES))
    if engine == "Tela" and tela_ready:
        return []
    return [] if have_video else ["video"]


def _getter(dynprompt):
    def get_node(nid):
        try:
            return dynprompt.get_node(nid)
        except Exception:  # node not in the graph (removed or hidden by a switch)
            return None
    return get_node


PICTURE_KEYS = ("first_frame", "last_frame", "ref_image_1", "ref_image_2", "ref_image_3")


def _overrides(prompt, width, height, length, seed, pictures, ref_video):
    out = {"prompt": prompt, "width": width, "height": height, "length": length, "seed": seed, "ref_video": ref_video}
    for key in PICTURE_KEYS:
        name = key + "_image" if key in ("first_frame", "last_frame") else key
        out[name] = pictures.get(key)
    return out


def _save_frame(image, path):
    import numpy as np
    from PIL import Image
    arr = image[0].cpu().numpy() if hasattr(image, "cpu") else np.asarray(image[0])
    Image.fromarray((arr.clip(0, 1) * 255.0 + 0.5).astype("uint8")[..., :3]).save(path)
    return path


class SYH3Engine:
    DESCRIPTION = ("Renders a MiniMax H3 video with ComfyUI or with Tela, a fast engine you install yourself. "
                   "Place it between the video and Save Video. ComfyUI: the video passes through unchanged. "
                   "Tela: the same job (model, LoRAs, steps, seed, prompt, size, frames, first and last frame or "
                   "reference pictures) goes to "
                   "a running `tela serve` on this computer and comes back with sound; the ComfyUI sampler is skipped. "
                   "If Tela is not running, or the job has a guide video, ComfyUI renders as usual and the info output says why.")
    CATEGORY = category("Utility")
    FUNCTION = "run"
    RETURN_TYPES = ("VIDEO", "STRING")
    RETURN_NAMES = ("video", "info")
    SY_NO_PREVIEW = True

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "engine": (list(ENGINES), {"default": "ComfyUI", "tooltip": "ComfyUI = render as before. Tela = send the same job to a running Tela server (much faster per step)."}),
                "tela_address": ("STRING", {"default": DEFAULT_ADDRESS, "tooltip": "Where `tela serve` listens on this computer. Only 127.0.0.1 or localhost is allowed."}),
                "spark": ("BOOLEAN", {"default": True, "tooltip": "Tela's sparse attention. On is faster; in our tests the clip looked the same."}),
                "free_after": ("BOOLEAN", {"default": False, "tooltip": "Ask Tela to give its card memory back after the render (it reloads in about half a second next time)."}),
            },
            "optional": {
                "video": ("VIDEO", {"lazy": True, "tooltip": "The normal ComfyUI H3 video (from Create Video). Used as is with engine ComfyUI, or when Tela cannot run."}),
                "prompt": ("STRING", {"forceInput": True, "tooltip": "Optional. Link the prompt here when it is built by another node."}),
                "width": ("INT", {"forceInput": True, "tooltip": "Optional. Link the width here when another node works it out."}),
                "height": ("INT", {"forceInput": True, "tooltip": "Optional. Link the height here when another node works it out."}),
                "length": ("INT", {"forceInput": True, "tooltip": "Optional. Link the frame count here when another node works it out."}),
                "seed": ("INT", {"forceInput": True, "tooltip": "Optional. Link the seed here when another node works it out."}),
                "first_frame": ("IMAGE", {"tooltip": "Optional. Link the first-frame picture here when it does not come straight from Load Image."}),
                "last_frame": ("IMAGE", {"tooltip": "Optional. Link the last-frame picture here when it does not come straight from Load Image."}),
                "ref_image_1": ("IMAGE", {"tooltip": "Optional. Reference picture 1, when it does not come straight from Load Image."}),
                "ref_image_2": ("IMAGE", {"tooltip": "Optional. Reference picture 2, when it does not come straight from Load Image."}),
                "ref_image_3": ("IMAGE", {"tooltip": "Optional. Reference picture 3, when it does not come straight from Load Image."}),
                "ref_video": ("VIDEO", {"tooltip": "Optional. The guide video (Load Video output). Jobs with a guide video render with ComfyUI for now."}),
            },
            "hidden": {"dynprompt": "DYNPROMPT", "unique_id": "UNIQUE_ID"},
        }

    def _prepare(self, engine, tela_address, overrides, dynprompt, unique_id):
        """Return (plan, reason). plan is None when Tela is not used; reason says why in plain words."""
        if engine != "Tela":
            return None, ""
        if dynprompt is None or unique_id is None:
            return None, "the graph could not be read"
        get_node = _getter(dynprompt)
        me = get_node(unique_id) or {}
        try:
            plan = P.plan_from_graph(get_node, (me.get("inputs") or {}).get("video"))
            if plan.get("ref_video"):
                # tested 2026-12-06: Tela returned the guide and the swapped person side by side, not a swap
                raise P.PlanError("jobs with a guide video do not match ComfyUI on Tela yet, so ComfyUI renders this one")
            plan = P.finish_plan(get_node, plan, overrides)
            missing = P.missing_links(plan, overrides)
            if missing:
                raise P.PlanError(" ".join(missing))
            plan["health"] = C.health(tela_address)
        except (P.PlanError, C.TelaError) as e:
            return None, str(e)
        return plan, ""

    def check_lazy_status(self, engine, tela_address, spark, free_after, video=None, prompt=None, width=None, height=None,
                          length=None, seed=None, first_frame=None, last_frame=None, ref_image_1=None, ref_image_2=None,
                          ref_image_3=None, ref_video=None, dynprompt=None, unique_id=None):
        pictures = {"first_frame": first_frame, "last_frame": last_frame, "ref_image_1": ref_image_1,
                    "ref_image_2": ref_image_2, "ref_image_3": ref_image_3}
        overrides = _overrides(prompt, width, height, length, seed, pictures, ref_video)
        state = getattr(self, "_state", None)  # None after a finished run: ComfyUI reuses the node object
        if state is None or state[0] != (engine, unique_id) or video is None:
            self._state = ((engine, unique_id),) + self._prepare(engine, tela_address, overrides, dynprompt, unique_id)
        return pick_lazy(engine, video is not None, self._state[1] is not None)

    def run(self, engine, tela_address, spark, free_after, video=None, prompt=None, width=None, height=None,
            length=None, seed=None, first_frame=None, last_frame=None, ref_image_1=None, ref_image_2=None,
                          ref_image_3=None, ref_video=None, dynprompt=None, unique_id=None):
        pictures = {"first_frame": first_frame, "last_frame": last_frame, "ref_image_1": ref_image_1,
                    "ref_image_2": ref_image_2, "ref_image_3": ref_image_3}
        state = getattr(self, "_state", None)
        if state is None or state[0] != (engine, unique_id):
            overrides = _overrides(prompt, width, height, length, seed, pictures, ref_video)
            state = ((engine, unique_id),) + self._prepare(engine, tela_address, overrides, dynprompt, unique_id)
        self._state = None
        plan, reason = state[1], state[2]
        if plan is None:
            if video is None:
                raise ValueError("H3 Engine SY: link the ComfyUI video (from Create Video) to the video input."
                                 + (" Tela was not used: %s" % reason if reason else ""))
            info = "engine: ComfyUI" if engine == "ComfyUI" else "engine: ComfyUI (Tela not used: %s)" % reason
            print("[H3 Engine SY] " + info)
            return (video, info)
        return self._render_tela(plan, tela_address, spark, free_after, pictures, ref_video)

    def _render_tela(self, plan, tela_address, spark, free_after, pictures, ref_video):
        import folder_paths
        from comfy_api.input_impl import VideoFromFile
        work = safe_join(folder_paths.get_temp_directory(), "sy_tela")
        os.makedirs(work, exist_ok=True)
        tag = uuid.uuid4().hex[:12]
        paths = {}
        for key in ("first_frame", "last_frame"):
            src = plan.get(key)
            if pictures.get(key) is not None:
                paths[key] = _save_frame(pictures[key], safe_join(work, "%s_%s.png" % (tag, key)))
            elif src and src[0] == "file":
                paths[key] = folder_paths.get_annotated_filepath(src[1])
        refs = []
        size_tag = P.ref_size(plan)
        for i, src in enumerate(plan.get("ref_images") or []):
            key = "ref_image_%d" % (i + 1)
            if pictures.get(key) is not None:
                refs.append(_save_frame(pictures[key], safe_join(work, "%s_%s.png" % (tag, key))) + size_tag)
            elif src and src[0] == "file":
                refs.append(folder_paths.get_annotated_filepath(src[1]) + size_tag)
        src = plan.get("ref_video")
        if src:
            refs.append(self._video_path(src, ref_video, work, tag, folder_paths))
        for src in plan.get("ref_audios") or []:
            refs.append(folder_paths.get_annotated_filepath(src[1]))
        out = safe_join(work, "%s.mp4" % tag)
        req = P.build_request(plan, paths.get("first_frame"), paths.get("last_frame"), out, spark=spark, ref_paths=refs)
        t0 = time.time()
        try:
            res = C.render(tela_address, req)
        except C.TelaError as e:
            raise RuntimeError("H3 Engine SY: %s\nTip: the matching server line is: %s\n"
                               "Or set engine to ComfyUI." % (e, P.serve_command(plan, tela_address)))
        finally:
            if free_after:
                try:
                    C.free(tela_address)
                except C.TelaError as e:
                    print("[H3 Engine SY] Tela free failed: %s" % e)
        wall = time.time() - t0
        steps = max(1, len(plan["knots"]) - 1)
        dit = float(res.get("dit_ms") or 0) / 1000.0
        info = "engine: Tela\n%s\nTela: %.1f s total, %.1f s sampling (%.2f s/step)" % (
            P.summary(plan), wall, dit, dit / steps)
        print("[H3 Engine SY] " + info.replace("\n", " | "))
        return (VideoFromFile(res.get("out") or out), info)

    @staticmethod
    def _video_path(src, ref_video, work, tag, folder_paths):
        """A file path for the guide video: the Load Video file, or the linked video saved to the temp folder."""
        if ref_video is None:
            return folder_paths.get_annotated_filepath(src[1])
        stream = ref_video.get_stream_source() if hasattr(ref_video, "get_stream_source") else None
        if isinstance(stream, str) and os.path.isfile(stream):
            return stream
        path = safe_join(work, "%s_guide.mp4" % tag)
        ref_video.save_to(path)
        return path


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "H3Engine", SYH3Engine)
NODE_DISPLAY_NAME_MAPPINGS["SYH3Engine"] = "H3 Engine SY"
