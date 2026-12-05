"""Load Folder As List SY: loads every picture of a folder inside the input folder as a list, so the nodes after it
run once per picture (pictures may differ in size). Also gives the file names, for saving with the same names."""
import os

try:
    from ._sy_safe_paths import IMAGE_EXTENSIONS, list_files, root_folder, safe_join
    from ._sy_common import category, register
except ImportError:  # run as a plain file by the selftest
    from _sy_safe_paths import IMAGE_EXTENSIONS, list_files, root_folder, safe_join
    from _sy_common import category, register

SORTS = ("name", "newest", "oldest")
MAX_PICTURES = 500


def pick_names(entries, sort_by, start, limit):
    """Pure function. entries = [(name, mtime)]. Sorted, then `limit` names from `start` (limit 0 = all, max 500)."""
    if sort_by not in SORTS:
        raise ValueError("sort_by must be one of: %s, got %r" % (", ".join(SORTS), sort_by))
    if start < 0 or limit < 0:
        raise ValueError("start and limit must be 0 or more, got %s and %s" % (start, limit))
    if sort_by == "name":
        ordered = sorted(entries, key=lambda e: (e[0].lower(), e[0]))
    elif sort_by == "newest":
        ordered = sorted(entries, key=lambda e: (-e[1], e[0].lower()))
    else:
        ordered = sorted(entries, key=lambda e: (e[1], e[0].lower()))
    names = [e[0] for e in ordered][int(start):]
    if limit:
        names = names[:int(limit)]
    if len(names) > MAX_PICTURES:
        raise ValueError("%d pictures picked; at most %d per run. Set limit, or split the folder." % (len(names), MAX_PICTURES))
    return names


def stem(name):
    """Pure function. File name without folder and extension."""
    base = name.replace("\\", "/").split("/")[-1]
    return base.rsplit(".", 1)[0] if "." in base else base


class SYLoadFolderAsList:
    DESCRIPTION = ("Loads every picture in a folder inside the input folder as a list. The nodes after it run once per "
                   "picture, in one queue press. Gives the file names too, to save results with the same names.")
    CATEGORY = category("Image")
    FUNCTION = "run"
    RETURN_TYPES = ("IMAGE", "STRING", "INT")
    RETURN_NAMES = ("images", "names", "count")
    OUTPUT_IS_LIST = (True, True, False)

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "subfolder": ("STRING", {"default": "restore_in", "tooltip": "Folder inside the input folder that holds the pictures."}),
                "sort_by": (list(SORTS), {"default": "name", "tooltip": "Order of the pictures."}),
                "start": ("INT", {"default": 0, "min": 0, "max": 100000, "tooltip": "Skip this many pictures first."}),
                "limit": ("INT", {"default": 0, "min": 0, "max": MAX_PICTURES, "tooltip": "Load at most this many. 0 = all (up to 500)."}),
            }
        }

    @classmethod
    def IS_CHANGED(cls, subfolder, sort_by, start, limit):
        try:
            folder = safe_join(root_folder("input"), subfolder)
            return repr(sorted((n, os.path.getmtime(os.path.join(folder, n))) for n in list_files(folder, IMAGE_EXTENSIONS)))
        except Exception:
            return float("nan")

    def run(self, subfolder, sort_by, start, limit):
        import numpy as np
        import torch
        from PIL import Image, ImageOps

        folder = safe_join(root_folder("input"), subfolder)
        if not os.path.isdir(folder):
            raise ValueError("the folder %r was not found inside the input folder. Make it and put the pictures there." % subfolder)
        files = list_files(folder, IMAGE_EXTENSIONS)
        entries = [(n, os.path.getmtime(os.path.join(folder, n))) for n in files]
        names = pick_names(entries, sort_by, start, limit)
        if not names:
            raise ValueError("no pictures found in the input folder %r. Put picture files there." % subfolder)
        images = []
        for n in names:
            try:
                with Image.open(os.path.join(folder, n)) as src:
                    rgb = ImageOps.exif_transpose(src).convert("RGB")
            except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
                raise ValueError("The picture %r could not be read. Remove it from the folder and run again." % n)
            arr = np.asarray(rgb).astype(np.float32) / 255.0
            images.append(torch.from_numpy(arr.copy())[None, ...])
        return (images, [stem(n) for n in names], len(names))


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
register(NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, "LoadFolderAsList", SYLoadFolderAsList)
NODE_DISPLAY_NAME_MAPPINGS["SYLoadFolderAsList"] = "Load Folder As List SY"
