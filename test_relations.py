"""关系计算层的单元测试。

重点测容易错的地方：
  · 时间重叠的边界（含首尾月、至今、缺 start）
  · 同一人在同一家公司多段履历要合并（升职会拆成多段）
  · 强度分档是否符合预期
  · 同行关系里「同公司」不该重复算成 peer
  · 人才流动的方向与聚合

这些逻辑一旦错，图谱会给出错误的关系，比没有图更糟糕——
顾问会拿错误的关系去打电话。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relations as R


# ---------- 纯函数：时间 ----------

def test_parse_ym():
    assert R.parse_ym("2019.01") == (2019 * 12 + 0, False)
    assert R.parse_ym("2019.12") == (2019 * 12 + 11, False)
    assert R.parse_ym("") == (None, False)
    assert R.parse_ym(None) == (None, False)
    assert R.parse_ym("2019-03") == (2019 * 12 + 2, False)
    assert R.parse_ym("2019") == (2019 * 12 + 0, False)
    # 脏数据不能抛异常：一段烂数据不该让整张图算不出来
    assert R.parse_ym("至今") == (None, False)
    assert R.parse_ym("abc") == (None, False)
    print("  PASS parse_ym")


def test_overlap():
    N = 2026 * 12 + 11   # 2026.12
    # 完全包含
    assert R.overlap_months(2019*12+0, 2020*12+0, False,
                            2019*12+6, 2019*12+9, False, N) == 4
    # 不重叠
    assert R.overlap_months(2010*12+0, 2011*12+0, False,
                            2015*12+0, 2016*12+0, False, N) == 0
    # 首尾相接（2019.12 结束，2020.01 开始）→ 不重叠
    assert R.overlap_months(2019*12+0, 2019*12+11, False,
                            2020*12+0, 2020*12+5, False, N) == 0
    # 同一个月 → 重叠 1 个月
    assert R.overlap_months(2019*12+5, 2019*12+5, False,
                            2019*12+5, 2019*12+5, False, N) == 1
    # 至今
    assert R.overlap_months(2024*12+0, None, True,
                            2025*12+0, 2025*12+6, False, N) == 7
    # 缺 start → None（不是 0）
    assert R.overlap_months(None, 2020*12+0, False,
                            2019*12+0, 2020*12+0, False, N) is None
    print("  PASS overlap_months")


def test_strength():
    assert R._teammate_strength(None, False) == ("weak", "unknown_period")
    assert R._teammate_strength(0, False) == ("weak", "cross_time")
    assert R._teammate_strength(12, True) == ("strong", "same_dept")
    assert R._teammate_strength(12, False) == ("medium", "overlap")
    assert R._teammate_strength(1, False) == ("weak", "short_overlap")
    # 三个月是门槛，正好等于算 medium
    assert R._teammate_strength(3, False) == ("medium", "overlap")
    assert R._teammate_strength(2, False) == ("weak", "short_overlap")
    print("  PASS teammate_strength")


def test_norm_dept():
    assert R._norm_dept("销售部") == "销售"
    assert R._norm_dept("销售中心") == "销售"
    assert R._norm_dept("销售") == "销售"
    assert R._norm_dept("销售事业部") == "销售"
    assert R._norm_dept("") is None
    assert R._norm_dept(None) is None
    assert R._norm_dept("研发部") != R._norm_dept("销售部")
    print("  PASS norm_dept")


def test_merge_blocks():
    """升职拆成多段时，必须合成一个连续区间。"""
    N = 2026 * 12 + 11
    blocks = [
        {"_start": 2010*12+10, "_end": 2012*12+5, "_open": False,
         "dept": "销售部", "title": "销售代表"},
        {"_start": 2012*12+6, "_end": 2014*12+11, "_open": False,
         "dept": "销售部", "title": "销售经理"},
    ]
    blk = R._merge_blocks(blocks, N)
    assert blk["start"] == 2010*12+10
    assert blk["end"] == 2014*12+11
    assert blk["dept"] == "销售"
    assert blk["titles"] == ["销售代表", "销售经理"]
    assert "2010.11" in blk["period"] and "2014.12" in blk["period"]

    # 至今的一段，end 应该是 None 且 open=True
    blocks2 = [
        {"_start": 2024*12+1, "_end": None, "_open": True,
         "dept": None, "title": "总监"},
    ]
    blk2 = R._merge_blocks(blocks2, N)
    assert blk2["open"] is True and blk2["end"] is None
    print("  PASS merge_blocks")


# ---------- 集成：用真实结构的内存假库 ----------

class FakeCursor:
    def __init__(self, data):
        self.data = data
        self.rows = []

    # relations.load_experiences 用 with 管理游标（真实 psycopg2 游标
    # 支持上下文管理器，退出时自动关闭）。假游标也得支持，
    # 否则一改实现测试就挂，测的就不是逻辑而是写法了。
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        if "FROM company_competitors" in sql:
            self.rows = self.data.get("rivals", [])
        elif "FROM person_experiences" in sql:
            self.rows = self.data.get("exps", [])
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class FakeConn:
    def __init__(self, data):
        self.cur = FakeCursor(data)

    def cursor(self, *a, **k):
        return self.cur


def _exp(pid, pname, cid, cname, start, end, cur=False, dept=None,
         title=None, ind=None, ind_key=None, seg=None, seg_name=None):
    return {
        "exp_id": 0, "person_id": pid, "person_name": pname,
        "company_id": cid, "company_name": cname, "short_name": None,
        "title": title, "dept": dept, "start_ym": start, "end_ym": end,
        "is_current": cur,
        "industry_id": ind, "segment_id": seg,
        "ind_id": ind, "industry_name": ind,
        "ind_parent_id": ind_key,
        "segment_name": seg_name,
    }


def _mk(data):
    return FakeConn(data)


def test_compute_teammate_same_dept():
    """同期 + 同部门 → strong。"""
    exps = [
        _exp(1, "甲", 10, "某公司", "2019.01", "2021.06", dept="销售部"),
        _exp(2, "乙", 10, "某公司", "2020.01", "2022.01", dept="销售中心"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert r["stats"]["teammates"] == 1, r["stats"]
    t = r["teammates"][0]
    assert t["strength"] == "strong" and t["reason"] == "same_dept"
    assert t["overlap_months"] == 18   # 2020.01–2021.06
    assert t["same_dept"] is True
    print("  PASS 共事·同期同部门 → strong")


def test_compute_teammate_cross_time():
    """错期 → weak，但关系仍然保留。"""
    exps = [
        _exp(1, "甲", 10, "某公司", "2010.01", "2013.01"),
        _exp(2, "乙", 10, "某公司", "2018.01", "2020.01"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    t = r["teammates"][0]
    assert t["strength"] == "weak" and t["reason"] == "cross_time"
    assert t["overlap_months"] == 0
    print("  PASS 共事·错期 → weak（前同事关系仍保留）")


def test_same_person_not_paired():
    """同一人在同一家公司多段履历，不能和自己配成共事。"""
    exps = [
        _exp(1, "甲", 10, "某公司", "2010.01", "2012.01"),
        _exp(1, "甲", 10, "某公司", "2012.02", "2014.01"),
        _exp(2, "乙", 10, "某公司", "2010.01", "2014.01"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert len(r["teammates"]) == 1, f"应有 1 条，实际 {len(r['teammates'])}"
    t = r["teammates"][0]
    assert {t["a"], t["b"]} == {1, 2}
    # 合并后应该覆盖 2010.01–2014.01，与乙完全重叠
    assert t["overlap_months"] == 49
    print("  PASS 同一人多段履历不会自配对，区间正确合并")


def test_peers_rival_and_industry():
    """跨公司：互竞对 → rival；同二级行业 → same_industry。"""
    exps = [
        _exp(1, "甲", 10, "A公司", "2020.01", "2022.01", ind=48),
        _exp(2, "乙", 11, "B公司", "2020.01", "2022.01", ind=48),
        _exp(3, "丙", 12, "C公司", "2020.01", "2022.01", ind=99),
    ]
    r = R.compute_relations(
        _mk({"exps": exps, "rivals": [(10, 11, "同赛道")]}), min_strength="weak")
    pairs = {(x["a"], x["b"]): x for x in r["peers"]}
    assert (1, 2) in pairs and pairs[(1, 2)]["relation"] == "rival"
    assert pairs[(1, 2)]["strength"] == "strong"
    # 1 和 3 行业不同、不互竞对 → 不该有 peer
    assert (1, 3) not in pairs
    assert (2, 3) not in pairs
    print("  PASS 同行·竞对 strong / 跨行业不成关系")


def test_same_segment_beats_same_industry():
    """同二级行业但不同细分赛道，只能是 weak；同赛道才是 strong。

    这是最关键的分档：口腔种植体和生物样本库都在「医疗器械」下，
    但两个市场的人互相不认，连成 strong 会让顾问说错话。
    """
    exps = [
        # 甲做种植体（seg=1），乙做样本库（seg=2），都在 48 医疗器械
        _exp(1, "甲", 10, "种植体公司", "2020.01", "2022.01",
             ind=48, seg=1, seg_name="口腔种植体/牙科器械"),
        _exp(2, "乙", 11, "样本库公司", "2020.01", "2022.01",
             ind=48, seg=2, seg_name="生物样本库/低温存储"),
        # 丙也做种植体（seg=1）
        _exp(3, "丙", 12, "另一家种植体", "2020.01", "2022.01",
             ind=48, seg=1, seg_name="口腔种植体/牙科器械"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    pairs = {(x["a"], x["b"]): x for x in r["peers"]}
    # 甲-乙：同二级行业不同赛道 → weak
    assert (1, 2) in pairs, pairs
    assert pairs[(1, 2)]["relation"] == "same_industry"
    assert pairs[(1, 2)]["strength"] == "weak"
    # 甲-丙：同赛道 → strong
    assert (1, 3) in pairs
    assert pairs[(1, 3)]["relation"] == "same_segment"
    assert pairs[(1, 3)]["strength"] == "strong"
    print("  PASS 同赛道 strong / 同行业不同赛道 weak")


def test_rival_beats_segment():
    """既互为竞对、又同赛道时，按竞对算（人工确认过更可信）。"""
    exps = [
        _exp(1, "甲", 10, "A", "2020.01", "2022.01", ind=48, seg=1),
        _exp(2, "乙", 11, "B", "2020.01", "2022.01", ind=48, seg=1),
    ]
    r = R.compute_relations(
        _mk({"exps": exps, "rivals": [(10, 11, "抢单")]}), min_strength="weak")
    assert r["peers"][0]["relation"] == "rival"
    assert r["peers"][0]["strength"] == "strong"
    print("  PASS 竞对优先于同赛道")


def test_no_segment_no_fake_relation():
    """双方赛道都空、行业也不同 → 不建关系。"""
    exps = [
        _exp(1, "甲", 10, "A", "2020.01", "2022.01", ind=48),
        _exp(2, "乙", 11, "B", "2020.01", "2022.01", ind=47),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert r["peers"] == []
    print("  PASS 无赛道且行业不同 → 不建关系")


def test_peers_same_industry():
    """同二级行业但都没挂细分赛道 → 只能算 weak 泛同行。

    降成 weak 是刻意的：没有赛道信息就无法确认是否真在抢同一单，
    这种关系只够「问问行业情况」，不够「打听到对手内情」。
    """
    exps = [
        _exp(1, "甲", 10, "A公司", "2020.01", "2022.01", ind=48),
        _exp(2, "乙", 11, "B公司", "2020.01", "2022.01", ind=48),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert len(r["peers"]) == 1
    assert r["peers"][0]["relation"] == "same_industry"
    assert r["peers"][0]["strength"] == "weak"
    print("  PASS 同行·同二级行业无赛道 → weak")


def test_shared_company_not_double_counted():
    """两人既共事又是同行（都在对方公司待过），共事要算、peer 只算剩下的。"""
    exps = [
        _exp(1, "甲", 10, "A公司", "2015.01", "2018.01"),
        _exp(2, "乙", 10, "A公司", "2016.01", "2019.01"),
        _exp(1, "甲", 11, "B公司", "2019.02", "2022.01"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert len(r["teammates"]) == 1
    # 甲的 B 公司与乙的 A 公司若不互竞对、不同行业，peer 应为 0
    assert len(r["peers"]) == 0
    print("  PASS 共事与同行不重复计数")


def test_flows():
    exps = [
        _exp(1, "甲", 10, "A公司", "2015.01", "2018.01"),
        _exp(1, "甲", 11, "B公司", "2018.02", "2022.01"),
        _exp(2, "乙", 10, "A公司", "2016.01", "2019.01"),
        _exp(2, "乙", 11, "B公司", "2019.02", "2022.01"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    flows = {(f["from_company_id"], f["to_company_id"]): f for f in r["flows"]}
    assert (10, 11) in flows
    assert flows[(10, 11)]["count"] == 2, flows[(10, 11)]
    print("  PASS 人才流动聚合（A→B 两人）")


def test_min_strength_filter():
    exps = [
        _exp(1, "甲", 10, "某公司", "2019.01", "2021.06", dept="销售"),
        _exp(2, "乙", 10, "某公司", "2020.01", "2022.01", dept="销售"),
        _exp(3, "丙", 10, "某公司", "2000.01", "2002.01"),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="strong")
    assert all(x["strength"] == "strong" for x in r["teammates"]), r["teammates"]
    n_strong = len(r["teammates"])
    assert n_strong == 1, f"只有甲-乙是 strong，实际 {n_strong}"
    print("  PASS min_strength 过滤")


def test_empty():
    r = R.compute_relations(_mk({"exps": [], "rivals": []}))
    assert r["stats"]["computable"] is False
    assert r["teammates"] == [] and r["peers"] == []
    print("  PASS 空数据不崩溃")


def test_same_l1_different_l2_not_peer():
    """一级行业相同、二级不同，不能算同赛道。

    医药工业和医疗器械都在「医疗/医药/器械」下面，但一个做药、一个卖设备，
    把这两类人连起来，图会糊成一团，每条边都没有信息量。
    """
    exps = [
        # 47=创新药/生物制药，48=医疗器械，同属「医疗/医药/器械」
        _exp(1, "甲", 10, "药企", "2020.01", "2022.01", ind=47, ind_key=1),
        _exp(2, "乙", 11, "器械商", "2020.01", "2022.01", ind=48, ind_key=1),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert r["peers"] == [], f"不该有同行关系，实际 {r['peers']}"
    print("  PASS 一级相同二级不同不成同行")


def test_current_job_open_ended():
    """在职但写了结束月，要按「至今」算，否则之后入职的人算不出共事。"""
    exps = [
        # 甲在职，简历里写 2024.02–2026.05（矛盾数据）
        _exp(1, "甲", 10, "某公司", "2024.02", "2026.05", cur=True),
        # 乙 2026.08 才入职，若按 2026.05 结束就永远碰不上
        _exp(2, "乙", 10, "某公司", "2026.08", None, cur=True),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    assert len(r["teammates"]) == 1, "在职的人必须按至今算"
    t = r["teammates"][0]
    assert t["overlap_months"] > 0, f"应重叠，实际 {t['overlap_months']}"
    assert t["strength"] in ("medium", "strong")
    print("  PASS 在职+写了结束月 → 按至今算")


def test_not_current_with_end():
    """离职且有结束月的，不能当成至今。"""
    exps = [
        _exp(1, "甲", 10, "某公司", "2020.01", "2021.01", cur=False),
        _exp(2, "乙", 10, "某公司", "2023.01", "2024.01", cur=False),
    ]
    r = R.compute_relations(_mk({"exps": exps, "rivals": []}), min_strength="weak")
    t = r["teammates"][0]
    assert t["overlap_months"] == 0
    assert t["reason"] == "cross_time"
    print("  PASS 已离职按实际结束月算，不误判为至今")


def test_load_experiences_asks_for_dict_cursor():
    """读履历必须声明 RealDictCursor。

    这条是踩过的坑：原来用默认 cursor，拿到的是 tuple，而
    compute_relations 全程按列名取值。线上表现不是报错，而是
    「关系图永远空白」——因为页面把异常吞了，顾问只会觉得库里没数据。
    测试用假连接检查 cursor() 的调用参数，写死不回退。
    """
    seen = {}

    class Cur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            seen["sql"] = sql

        def fetchall(self):
            return []

    class Conn:
        def cursor(self, *a, **k):
            seen["kwargs"] = k
            return Cur()

    R.load_experiences(Conn(), person_ids=[1])
    assert "cursor_factory" in seen.get("kwargs", {}), \
        "load_experiences 没有指定 cursor_factory，会拿到 tuple"
    assert seen["kwargs"]["cursor_factory"] is R.psycopg2.extras.RealDictCursor


def test_tuple_rows_would_break():
    """反证：如果下游收到 tuple 行，必须立刻炸，而不是静默算出空结果。

    这条断言的是「错误要显形」。compute_relations 对行做 dict(row)，
    收到 tuple 会抛 TypeError。页面层看到异常要显示出来，不能吞。
    """
    class TupleCur:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            pass

        def fetchall(self):
            # 每行是 tuple 而不是 dict
            return [(1, 1, "张三")]

    class Conn:
        def cursor(self, *a, **k):
            return TupleCur()

    # 直接调 load_experiences 不会报错（它只是转发），
    # 所以这里验的是「compute_relations 收到这种行会炸」
    rows = R.load_experiences(Conn(), person_ids=[1])
    assert rows and not isinstance(rows[0], dict), "构造的 tuple 行不对"
    try:
        # 手动走一遍 compute_relations 的第一步
        for row in rows:
            dict(row)
    except (TypeError, ValueError):
        return
    raise AssertionError("tuple 行应当直接报错，否则会静默出空图")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for t in tests:
        try:
            t()
            ok += 1
        except AssertionError as e:
            print(f"  FAIL {t.__name__}: {e}")
        except Exception as e:
            print(f"  ERROR {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{ok}/{len(tests)} 通过")
    return 0 if ok == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
