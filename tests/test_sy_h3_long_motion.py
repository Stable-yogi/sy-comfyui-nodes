import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nodes"))
import sy_h3_long_motion as m


def _raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


def run():
    n = 0
    for window in (73, 124):
        for overlap in m.OVERLAPS:
            for total in list(range(window + 1, window * 4, 7)) + [1440, 5000]:
                plan = m.plan_windows(total, window, overlap)
                assert plan[0] == (0, 0)
                for (a, _), (b, shared) in zip(plan, plan[1:]):
                    assert b > a and a + window - b == shared and shared % 17 == 5 and shared >= overlap
                last = plan[-1][0] + window
                assert last >= total and (last - total < 17 or plan[-1][1] + 17 > window - 17)
                assert plan[-1][0] + plan[-1][1] < total
                n += 1
    assert m.plan_windows(124, 124, 5) == [(0, 0)]; n += 1
    assert _raises(m.plan_windows, 0, 124, 5) and _raises(m.plan_windows, 200, 120, 5) and _raises(m.plan_windows, 200, 124, 6); n += 3
    assert m.smooth_range([1.0, 3.0], [2.0, 4.0], 0) == [(1.0, 2.0), (3.0, 4.0)]; n += 1
    assert m.smooth_range([1.0, 3.0], [2.0, 4.0], 5) == [(2.0, 3.0), (2.0, 3.0)]; n += 1
    for mode in m.MODES:
        p = m.build_prompt(mode, "  in a  forest ")
        assert "<Video 1>" in p and "<Picture 1>" in p and p.endswith(" in a forest"); n += 1
    assert _raises(m.build_prompt, "other", ""); n += 1
    try:
        import torch
    except ImportError:
        return n
    f = m.fade_join(torch.zeros(5, 2, 2, 3), torch.ones(5, 2, 2, 3))[:, 0, 0, 0]
    assert torch.allclose(f, torch.arange(1, 6) / 6.0); n += 1
    img = torch.full((4, 32, 48, 3), 0.5)
    img[..., 0] = 0.9
    mask = torch.zeros(4, 32, 48)
    mask[:3, 8:24, 16:32] = 1.0
    depth = torch.linspace(1, 5, 48).repeat(4, 32, 1)
    g = m.make_guide(img, depth, mask, m.KEEP, 0, 0, 2)
    assert torch.equal(g[0, 0, 0], img[0, 0, 0]) and torch.equal(g[3], img[3]); n += 2
    inside = g[0, 16, 16:32]
    assert torch.allclose(inside[:, 0], inside[:, 2]) and inside[0, 0] > inside[-1, 0]; n += 2
    g = m.make_guide(img, depth, mask, m.MOVES, 0, 0, 2)
    assert float(g[0, 0, 0].max()) == 0.0 and float(g[0, 16, 18, 0]) > 0.1; n += 2
    g = m.make_guide(img, depth, mask, m.REDRAW, 0, 0, 2)
    assert torch.allclose(g[..., 0], g[..., 1]) and g[0, 0, 0, 0] > g[0, 0, -1, 0]; n += 2
    assert _raises(m.make_guide, img, depth, mask * 0, m.KEEP, 0, 0, 2); n += 1
    assert _raises(m.make_guide, img, depth[:2], mask, m.KEEP, 0, 0, 2); n += 1
    return n


if __name__ == "__main__":
    print("PASS", run())
