import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import sy_load_folder_list as lf


def _raises(fn, *args, word=""):
    try:
        fn(*args)
    except ValueError as e:
        return word in str(e)
    return False


def run():
    n = 0
    e = [("b.png", 2.0), ("A.jpg", 3.0), ("c.png", 1.0)]
    assert lf.pick_names(e, "name", 0, 0) == ["A.jpg", "b.png", "c.png"]; n += 1
    assert lf.pick_names(e, "newest", 0, 2) == ["A.jpg", "b.png"]; n += 1
    assert lf.pick_names(e, "oldest", 1, 0) == ["b.png", "A.jpg"]; n += 1
    assert _raises(lf.pick_names, e, "size", 0, 0, word="sort_by"); n += 1
    assert lf.stem("sub/scan_02.jpg") == "scan_02" and lf.stem("noext") == "noext"; n += 1
    assert lf.SYLoadFolderAsList.OUTPUT_IS_LIST == (True, True, False); n += 1
    return n
