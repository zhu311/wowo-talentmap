"""布局的单元测试。

布局是唯一能「用断言代替肉眼看」的部分：画出来的东西没法自动检查，
但坐标可以。这里只测三条铁律：

  1. 节点之间不能重叠（圆心距 ≥ 两半径之和）
  2. 节点不能超出画布
  3. 同一个人/公司只出现一次（分组重复会让图上看不出是同一个）
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph_layout as L


def _nodes(*specs):
    return [{"id": f"n{i}", "label": f"节点{i}", "group": g}
            for i, g in enumerate(specs)]


def _no_overlap(nodes):
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i], nodes[j]
            d = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            if d < a["r"] + b["r"]:
                return False, (a["id"], b["id"], round(d, 1))
    return True, None


def test_empty():
    r = L.layout([])
    assert r["width"] == 0 and r["height"] == 0 and r["nodes"] == []


def test_single_node():
    r = L.layout(_nodes("A"))
    assert len(r["nodes"]) == 1
    assert r["nodes"][0]["x"] > 0 and r["nodes"][0]["y"] > 0


def test_single_group_no_overlap():
    r = L.layout(_nodes(*["口腔"] * 7))
    ok, bad = _no_overlap(r["nodes"])
    assert ok, f"节点重叠：{bad}"


def test_multi_group_no_overlap():
    r = L.layout(_nodes(*(["口腔"] * 7 + ["样本库"] * 3 + ["中药"] * 4)))
    ok, bad = _no_overlap(r["nodes"])
    assert ok, f"节点重叠：{bad}"


def test_nodes_in_canvas():
    r = L.layout(_nodes(*(["A"] * 5 + ["B"] * 4 + ["C"] * 3 + ["D"] * 6)))
    for n in r["nodes"]:
        assert 0 <= n["x"] - n["r"], f"{n['id']} 左边出界"
        assert n["x"] + n["r"] <= r["width"], f"{n['id']} 右边出界"
        assert 0 <= n["y"] - n["r"], f"{n['id']} 上边出界"
        assert n["y"] + n["r"] <= r["height"], f"{n['id']} 下边出界"


def test_groups_in_canvas():
    r = L.layout(_nodes(*(["A"] * 5 + ["B"] * 4)))
    for g in r["groups"]:
        assert g["x"] >= 0 and g["y"] >= 0
        assert g["x"] + g["w"] <= r["width"] + 0.5


def test_deterministic():
    """同样的输入必须给同样的坐标。

    力导向布局有随机初始化，同一份数据两次打开位置不同，顾问会以为数据变了。
    这里锁死这条性质。
    """
    spec = ["口腔"] * 7 + ["样本库"] * 3
    a = L.layout(_nodes(*spec))
    b = L.layout(_nodes(*spec))
    assert a == b


def test_duplicate_ids_kept():
    """两个不同的人同名，不能因为 label 一样就被合并。"""
    nodes = [
        {"id": "p1", "label": "张伟", "group": "A"},
        {"id": "p2", "label": "张伟", "group": "A"},
    ]
    r = L.layout(nodes)
    assert len(r["nodes"]) == 2
    assert {n["id"] for n in r["nodes"]} == {"p1", "p2"}


def test_no_group_falls_back():
    r = L.layout([{"id": "x", "label": "野节点"}])
    assert r["groups"][0]["name"] == "未分组"


def test_wrap_on_max_width():
    """组太多要换行，不能一路往右拉成一条线。"""
    spec = [f"G{i}" for i in range(12) for _ in range(3)]
    r = L.layout(_nodes(*spec), max_width=800)
    ys = {n["y"] for n in r["nodes"]}
    assert len(ys) > 1, "12 组塞进 800 宽，必须换行"
    ok, bad = _no_overlap(r["nodes"])
    assert ok, f"换行后重叠：{bad}"


def test_many_nodes_scale():
    """一次渲染几百个节点不能炸，也不能重叠。"""
    spec = []
    for g in range(10):
        spec += [f"G{g}"] * 20
    r = L.layout(_nodes(*spec))
    assert len(r["nodes"]) == 200
    ok, bad = _no_overlap(r["nodes"])
    assert ok, f"200 节点重叠：{bad}"


def test_group_count_matches():
    spec = ["A"] * 5 + ["B"] * 2
    r = L.layout(_nodes(*spec))
    assert {g["name"]: g["count"] for g in r["groups"]} == {"A": 5, "B": 2}


# ---------- 边 ----------

def test_edges_trimmed_outside_nodes():
    """边不能插进圆里：端点必须离圆心至少一个半径。"""
    r = L.layout(_nodes("A", "A"))
    es = L.link_edges(r, [{"a": "n0", "b": "n1", "kind": "x"}])
    assert len(es) == 1
    e = es[0]
    a = [n for n in r["nodes"] if n["id"] == "n0"][0]
    d = math.hypot(e["x1"] - a["x"], e["y1"] - a["y"])
    assert d >= a["r"] - 0.1, f"端点插进圆里了：{d} < {a['r']}"


def test_edges_drop_missing_endpoint():
    """边指向不存在的节点必须丢掉，不能画一条连到原点的线。"""
    r = L.layout(_nodes("A", "A"))
    es = L.link_edges(r, [
        {"a": "n0", "b": "不存在"},
        {"a": "n0", "b": "n1"},
    ])
    assert len(es) == 1


def test_edges_drop_self_loop():
    """自己连自己画出来是个点，没有信息量且会让图出现异常。"""
    r = L.layout(_nodes("A"))
    assert L.link_edges(r, [{"a": "n0", "b": "n0"}]) == []


def test_edges_empty_when_no_nodes():
    assert L.link_edges(L.layout([]), [{"a": "x", "b": "y"}]) == []


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  PASS {name}")
        except AssertionError as e:
            fails += 1
            print(f"  FAIL {name}: {e}")
    total = sum(1 for n in globals() if n.startswith("test_"))
    print(f"\n{total - fails}/{total} 通过")
    sys.exit(1 if fails else 0)
