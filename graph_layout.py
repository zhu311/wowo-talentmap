"""图谱布局 · 在服务端算坐标

为什么不把布局丢给前端：

1. **前端零依赖。** 这个项目连 D3 都没引，力导向要自己写一遍；而力导向
   有随机初始位置，同一份数据刷新两次位置就不一样，顾问第二次打开会以为
   图变了、数据变了。

2. **坐标能测。** 布局是纯函数，可以断言「节点不重叠」「不出画布」「边不
   超界」。画在 canvas 上的东西测不了，错了只能靠眼睛发现。

3. **确定性比好看重要。** 这里的算法是「分组圆 + 组间按行平铺」：同组的人
   排在一个圆上，组和组左右排开。看着不如力导向自然，但每一次渲染位置
   完全一致，组长扫一眼就知道「左边那块是我的人，右边那块是对手」。
   关系图的价值在结构，不在像不像蜘蛛网。

节点用圆形而不是矩形卡片：圆的包围盒好算，圆周排布不会互相压字；
文字放圆下方，超长截断，hover 出全称。
"""
import math
from collections import OrderedDict

# 尺寸常量。改这里就能整体调疏密，不用碰算法。
NODE_R = 22             # 节点圆半径
LABEL_H = 18            # 节点下方文字占高
MIN_ARC = 68            # 同组相邻节点圆心的最小弧长（保证不压标签）
GROUP_PAD = 28          # 组内四周留白
GROUP_GAP = 40          # 组与组之间
MARGIN = 24             # 画布内边距
TITLE_H = 22            # 组标题占高
DEFAULT_MAX_W = 1180    # 超过这个宽度就换行


def _fmt(v):
    """坐标统一保留 1 位小数。整数位够用，浮点尾巴只会让 SVG 变长。"""
    return round(float(v), 1)


def _group_box(n):
    """算一组 n 个节点需要多大空间（不含组标题）。

    单节点和双节点不走圆周：1 个点没有圆，2 个点排在圆直径两端会离得太远，
    直接横排更好看。
    """
    if n <= 0:
        return (0.0, 0.0, 0.0)
    if n == 1:
        r = 0.0
    elif n == 2:
        r = MIN_ARC / 2.0
    else:
        # 周长 = n * 最小弧长 → 反解半径
        r = max(MIN_ARC / 2.0, (n * MIN_ARC) / (2 * math.pi))

    w = 2 * r + 2 * NODE_R + 2 * GROUP_PAD
    h = 2 * r + 2 * NODE_R + 2 * GROUP_PAD + LABEL_H
    return (w, h, r)


def _place_in_group(n, cx, cy, r):
    """组内 n 个节点的圆心坐标。从正上方开始顺时针排，读起来像钟面。"""
    if n <= 0:
        return []
    if n == 1:
        return [(cx, cy)]
    if n == 2:
        return [(cx - r, cy), (cx + r, cy)]
    out = []
    for i in range(n):
        # -pi/2 是正上方，这样第一个节点总在顶，位置稳定
        ang = -math.pi / 2 + 2 * math.pi * i / n
        out.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return out


def layout(nodes, edges=None, max_width=DEFAULT_MAX_W):
    """把节点按 group 分组排布，返回可直接渲染的坐标。

    nodes 每项可有：
        id       必填，边的引用键
        label    显示文字（超长由调用方截断，这里不管）
        group    分组名。为空归到「未分组」，排在最后
        kind     业务类型，前端据此上色（person / company / ...）
        sub      副标题（hover 用）
        radius   覆盖默认半径

    edges 每项可有：
        a, b     节点 id
        kind     关系类型（teammate / peer / rival / flow）
        strength 强度分档，前端据此定线宽

    返回 {width, height, nodes, groups}。nodes 里带 x/y/r，
    边不在这里算坐标——前端拿到节点坐标自己连线更省事，
    也省得布局模块关心线怎么画。
    """
    nodes = list(nodes or [])
    if not nodes:
        return {"width": 0, "height": 0, "nodes": [], "groups": []}

    # 分组。用 OrderedDict 保持调用方给的顺序：调用方按赛道 id 排过，
    # 这个顺序对使用者有意义（比如口腔种植体总在生物样本库前面）。
    groups = OrderedDict()
    for n in nodes:
        key = (n.get("group") or "").strip() or "未分组"
        groups.setdefault(key, []).append(n)

    # 先算每组自己的尺寸，再决定怎么平铺
    boxes = {}
    for key, items in groups.items():
        boxes[key] = _group_box(len(items))

    # 组间按行平铺：从左往右摆，摆不下就换行。
    # 行高取该行最高的那组——不同组人数不同，高度会差很多。
    placed = []          # [(key, x, y, w, h, r)]  x/y 是组的左上角
    cursor_x, cursor_y = 0.0, 0.0
    row_h = 0.0
    for key, items in groups.items():
        w, h, r = boxes[key]
        if cursor_x > 0 and cursor_x + w > max_width:
            cursor_x = 0.0
            cursor_y += row_h + GROUP_GAP
            row_h = 0.0
        placed.append((key, cursor_x, cursor_y, w, h, r))
        cursor_x += w + GROUP_GAP
        row_h = max(row_h, h)

    total_w = 0.0
    total_h = 0.0
    for _, x, y, w, h, _r in placed:
        total_w = max(total_w, x + w)
        total_h = max(total_h, y + h)

    # 补上标题与内边距。组标题画在组框上方，所以每行要往上让 TITLE_H，
    # 简单做法是整个画布顶部多留一条。
    total_w += MARGIN * 2
    total_h += MARGIN * 2 + TITLE_H

    out_nodes = []
    out_groups = []
    idx = {n["id"]: n for n in nodes}

    for key, gx, gy, gw, gh, r in placed:
        # 组的圆心：水平居中，垂直方向让出标题和标签的位置
        cx = gx + gw / 2.0
        cy = gy + TITLE_H + (gh - TITLE_H) / 2.0
        positions = _place_in_group(len(groups[key]), cx, cy, r)

        out_groups.append({
            "name": key,
            "x": _fmt(gx),
            "y": _fmt(gy),
            "w": _fmt(gw),
            "h": _fmt(gh),
            "count": len(groups[key]),
        })

        for item, (px, py) in zip(groups[key], positions):
            out_nodes.append({
                "id": item["id"],
                "label": item.get("label") or "",
                "sub": item.get("sub") or "",
                "kind": item.get("kind") or "",
                "group": key,
                "link": item.get("link") or "",
                "r": _fmt(item.get("radius") or NODE_R),
                "x": _fmt(px),
                "y": _fmt(py),
            })

    # 所有坐标整体平移，让最小坐标落在 MARGIN 而不是负数。
    # 平移的边界要同时看节点和组框：组框左上角比组内节点还往外让了
    # GROUP_PAD，只按节点算平移量会让组框跑到负坐标去（框被裁掉一截）。
    min_x = min([n["x"] - n["r"] for n in out_nodes] +
                [gr["x"] for gr in out_groups])
    min_y = min([n["y"] - n["r"] for n in out_nodes] +
                [gr["y"] for gr in out_groups])
    dx = MARGIN - min_x
    dy = MARGIN - min_y
    for n in out_nodes:
        n["x"] = _fmt(n["x"] + dx)
        n["y"] = _fmt(n["y"] + dy)
    for gr in out_groups:
        gr["x"] = _fmt(gr["x"] + dx)
        gr["y"] = _fmt(gr["y"] + dy)

    # 平移后重算画布尺寸，否则右边会被裁掉
    width = max([n["x"] + n["r"] for n in out_nodes] +
                [gr["x"] + gr["w"] for gr in out_groups]) + MARGIN
    height = max([n["y"] + n["r"] + LABEL_H for n in out_nodes] +
                 [gr["y"] + gr["h"] for gr in out_groups]) + MARGIN

    return {
        "width": _fmt(width),
        "height": _fmt(height),
        "nodes": out_nodes,
        "groups": out_groups,
    }


# ---------- 边 ----------

def link_edges(result, edges, trim=True):
    """给边补上两端坐标，端点缺失的边直接丢掉。

    坐标在这里算而不是在模板里：Jinja 里按 id 反查坐标要写两层循环和
    if，模板会变得没法读；而且「边指向一个不存在的节点」是数据错误，
    应该在服务端就丢掉，而不是在页面上画一条线连到 (0,0)。

    trim=True 时把边的两端各缩进一个半径，线不会插进圆里——
    圆有填充色，插进去的部分看不见，但箭头和端点的视觉位置会错。
    """
    pos = {n["id"]: n for n in result.get("nodes") or []}
    out = []
    for e in edges or []:
        a = pos.get(e.get("a"))
        b = pos.get(e.get("b"))
        if not a or not b or a is b:
            continue
        x1, y1 = a["x"], a["y"]
        x2, y2 = b["x"], b["y"]
        if trim:
            dx, dy = x2 - x1, y2 - y1
            d = math.hypot(dx, dy)
            if d <= 0:
                continue
            # 两头各退一个半径，两边半径不同就各退各的
            ux, uy = dx / d, dy / d
            x1, y1 = x1 + ux * a["r"], y1 + uy * a["r"]
            x2, y2 = x2 - ux * b["r"], y2 - uy * b["r"]
        out.append({
            "a": e["a"], "b": e["b"],
            "kind": e.get("kind") or "",
            "strength": e.get("strength") or "",
            "label": e.get("label") or "",
            "title": e.get("title") or "",
            "x1": _fmt(x1), "y1": _fmt(y1),
            "x2": _fmt(x2), "y2": _fmt(y2),
        })
    return out
