"""寻访路径的单元测试。

这一层算的是「该打给谁」，错了的代价是顾问白打一天电话。所以重点测：

  · 竞对必须双向查（A→B 与 B→A 说的是同一件事，只查一边会漏一半对手）
  · 同赛道补齐不能覆盖已确认的竞对（竞对更可信）
  · 前员工与现任分开，且前员工可挖性分更高
  · 已在项目里的人不再推荐
  · 项目关闭/没客户/没对手 三种情况的说明文字
  · 匹配分不过门槛的人不入列（哪怕他在对手公司）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sourcing as S


class FakeCursor:
    """按 SQL 关键词返回预置数据。够用就好，不做真正的 SQL 解析。"""

    def __init__(self, data):
        self.data = data
        # rows 统一存成 list。core.q 的 one=True 走 fetchone()，如果这里
        # 直接放一个 dict，fetchone 里的 rows[0] 就变成「取键 0」，
        # 抛 KeyError: 0 —— 报错信息完全看不出是桩的问题。
        self.rows = []
        # core.q 用 cur.description 判断这条 SQL 有没有结果集。
        # 假游标不给这个属性，每次查询都会 AttributeError。
        # 内容不重要，非空即可。
        self.description = [("col",)]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        s = " ".join(sql.split())
        if "FROM company_competitors" in s:
            self.rows = list(self.data.get("rivals", []))
        elif "FROM projects" in s:
            p = self.data.get("project")
            # 单个项目要包成 list：fetchone 取的是 rows[0]
            self.rows = [p] if p else []
            # 没有项目时模拟「无结果集」，这也顺带测到 core.q 的分支
            self.description = [("col",)] if p else None
        elif "FROM project_candidates" in s:
            self.rows = list(self.data.get("already", []))
        elif "FROM persons p JOIN companies c ON c.id = p.current_company_id" in s:
            self.rows = list(self.data.get("now", []))
        elif "FROM person_experiences e" in s:
            self.rows = list(self.data.get("past", []))
        elif "FROM companies c" in s and "segment_id" in s:
            self.rows = list(self.data.get("same_seg", []))
        elif "person_client_accounts" in s:
            self.rows = []
        else:
            self.rows = []

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def close(self):
        pass


class FakeConn:
    def __init__(self, data):
        self.cur = FakeCursor(data)

    def cursor(self, *a, **k):
        return self.cur


def _proj(**kw):
    base = {
        "project_id": 1, "code": "P001", "project_name": "生物样本库销售总监",
        "industry": "医疗器械", "function_name": "销售", "location": "上海",
        "salary_min": 400000, "salary_max": 600000,
        "project_status": "open",
        "client_id": 100, "client_name": "上海万格生物科技有限公司",
        "short_name": "万格", "industry_id": 48, "segment_id": 2,
        "industry_name": "医疗器械", "segment_name": "生物样本库/低温存储",
    }
    base.update(kw)
    return base


def _person(pid, name, cid, cname, title="销售总监", city="上海",
            seg="生物样本库/低温存储"):
    return {
        "id": pid, "name": name, "city": city,
        "current_title": title, "at_title": title, "current_dept": "销售部",
        "salary_current": 450000, "salary_expected": 500000,
        "years_exp": 10, "job_status": "在职", "gender": "男",
        "birth_date": None, "education_level": "本科", "owner_id": 1,
        "at_company": cname, "at_company_id": cid, "at_segment": seg,
        "since_ym": "2022.01", "end_ym": None,
    }


_DEFAULT = object()


def _mk(data, project=_DEFAULT):
    """造一个假连接。project 传 _DEFAULT 时用默认项目，传 None 表示「库里没这个项目」。

    这里必须用哨兵值而不是 None 做默认：None 已经是「查不到项目」的有效取值，
    如果默认值也是 None，`_mk({}, None)` 就会被理解成「没传参」而自动补上默认
    项目 —— 那个测「项目不存在」的用例永远测不到真分支，白通过。
    """
    d = dict(data)
    d["project"] = _proj() if project is _DEFAULT else project
    return FakeConn(d)


# 打分用桩：让测试只验业务逻辑（谁入列、怎么排序），不依赖打分公式
_orig_score = None


class _Scorer:
    """把 bizv2.score_pair 换成可控值。

    打分公式本身另有测试（在 bizv2 里），这里关心的是「拿到分之后
    怎么筛、怎么排、怎么标」。混在一起测会让失败原因很难定位。
    """
    def __init__(self, mapping):
        self.mapping = mapping

    def __enter__(self):
        global _orig_score
        import bizv2
        _orig_score = bizv2.score_pair
        m = self.mapping

        def fake(conn, person, project):
            return m.get(person.get("id"), 30), ["桩数据"]
        bizv2.score_pair = fake
        return self

    def __exit__(self, *a):
        import bizv2
        bizv2.score_pair = _orig_score
        return False


# ---------- 竞对查询 ----------

def test_rival_bidirectional():
    """A→B 与 B→A 都要查出来，只查一边会漏一半对手。"""
    p = _proj()
    data = {
        "rivals": [
            {"id": 201, "name": "海尔生物", "short_name": "海尔生物",
             "industry_id": 48, "segment_id": 2,
             "segment_name": "生物样本库/低温存储",
             "industry_name": "医疗器械", "note": "", "direction": "out"},
            {"id": 202, "name": "中科美菱", "short_name": "中科美菱",
             "industry_id": 48, "segment_id": 2,
             "segment_name": "生物样本库/低温存储",
             "industry_name": "医疗器械", "note": "", "direction": "in"},
        ],
        "same_seg": [],
    }
    got = S.rival_companies(_mk(data, p), p)
    ids = {x["id"] for x in got}
    assert ids == {201, 202}, f"双向竞对没查全：{ids}"


def test_rival_excludes_self():
    """客户自己不能出现在对手清单里。"""
    p = _proj()
    data = {"rivals": [{"id": 100, "name": "自己", "short_name": None,
                        "industry_id": 48, "segment_id": 2,
                        "segment_name": None, "industry_name": None,
                        "note": "", "direction": "out"}],
            "same_seg": []}
    got = S.rival_companies(_mk(data, p), p)
    assert all(x["id"] != 100 for x in got), "客户自己被当成对手了"


def test_same_segment_fills_gap():
    """没标竞对但同赛道的公司也要进清单。"""
    p = _proj()
    data = {"rivals": [], "same_seg": [
        {"id": 203, "name": "同赛道公司", "short_name": None,
         "segment_name": "生物样本库/低温存储", "industry_name": "医疗器械"},
    ]}
    got = S.rival_companies(_mk(data, p), p)
    assert len(got) == 1 and got[0]["relation"] == "same_segment"


def test_rival_not_overridden_by_segment():
    """已确认的竞对不能被同赛道降级成 same_segment。"""
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "直接竞争",
                    "direction": "out"}],
        "same_seg": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                      "segment_name": "生物样本库/低温存储",
                      "industry_name": "医疗器械"}],
    }
    got = S.rival_companies(_mk(data, p), p)
    assert len(got) == 1
    assert got[0]["relation"] == "rival", "竞对被降级成同赛道了"


# ---------- 前员工 vs 现任 ----------

def test_past_employee_scores_higher():
    """同等匹配分下，前员工的可挖性分必须高于现任。

    依据：前员工已经离开过那家公司，流动意愿被证明过，而且懂内部结构。
    如果他俩分数一样，清单就会把「难挖的现任」排在「好挖的前员工」前面。
    """
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [],
        "now": [_person(1, "现任甲", 201, "海尔生物")],
        "past": [dict(_person(2, "前员工乙", 201, "海尔生物"),
                      end_ym="2023.06")],
    }
    with _Scorer({1: 60, 2: 60}):
        r = S.sourcing_path(_mk(data, p), 1)
    route = r["routes"][0]
    now_s = route["now"][0]["score"]
    past_s = route["past"][0]["score"]
    assert past_s > now_s, f"前员工 {past_s} 没有高于现任 {now_s}"


def test_past_title_given_to_scorer():
    """前员工在目标公司的历史职位必须交给打分函数。

    这条是线上实测发现的：一个现在叫「渠道总监」的前员工，当年在海尔生物
    是「华东销售经理」，项目要招销售。打分函数只看 current_title（渠道总监），
    职能维度判为不一致 → 前员工分数反而低于现任，加了 8 分也没救回来。

    所以这里检查 extra_titles 真的被传下去了。不检查最终分数：
    分数由打分公式决定，被测模块只负责把字段送对。
    """
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [],
        "now": [],
        "past": [dict(_person(2, "前员工乙", 201, "海尔生物",
                             title="华东销售经理"), end_ym="2023.06")],
    }
    seen = {}

    def spy(conn, person, project):
        seen["extra"] = person.get("extra_titles")
        return 60, []

    import bizv2
    orig = bizv2.score_pair
    bizv2.score_pair = spy
    try:
        S.sourcing_path(_mk(data, p), 1)
    finally:
        bizv2.score_pair = orig

    assert seen.get("extra"), "extra_titles 没有传给打分函数"
    assert "华东销售经理" in seen["extra"], \
        f"历史职位没传对：{seen.get('extra')}"


def test_now_and_past_separated():
    """同一个人不能既算现任又算前员工。"""
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [],
        "now": [_person(1, "甲", 201, "海尔生物")],
        "past": [],
    }
    with _Scorer({1: 50}):
        r = S.sourcing_path(_mk(data, p), 1)
    route = r["routes"][0]
    assert len(route["now"]) == 1 and not route["past"]


def test_already_in_project_excluded():
    """已在项目里的人不再推荐——重复推荐是猎头最烦的事。"""
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [],
        "now": [_person(1, "已入项", 201, "海尔生物")],
        "past": [],
        "already": [{"person_id": 1}],
    }
    with _Scorer({1: 90}):
        r = S.sourcing_path(_mk(data, p), 1)
    assert r["routes"] == [], f"已入项的人仍被推荐：{r['routes']}"


# ---------- 门槛与排序 ----------

def test_low_score_filtered_out():
    """匹配分不过门槛的人不入列，哪怕他在对手公司。"""
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": "海尔生物",
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [],
        "now": [_person(1, "不相关", 201, "海尔生物", title="前台")],
        "past": [],
    }
    with _Scorer({1: 5}):   # 远低于默认 25
        r = S.sourcing_path(_mk(data, p), 1)
    assert r["routes"] == [], "低分的人被列进来了"
    assert r["stats"]["people"] == 0


def test_rival_before_same_segment():
    """竞对排在同赛道前面：客户自己也认为在抢单，更对口。"""
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "竞对公司", "short_name": None,
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [{"id": 202, "name": "同赛道公司", "short_name": None,
                      "segment_name": "生物样本库/低温存储",
                      "industry_name": "医疗器械"}],
        "now": [_person(1, "甲", 201, "竞对公司"),
                _person(2, "乙", 202, "同赛道公司")],
        "past": [],
    }
    with _Scorer({1: 50, 2: 50}):
        r = S.sourcing_path(_mk(data, p), 1)
    assert r["routes"][0]["company"]["id"] == 201, "同赛道排到竞对前面了"


def test_limit_per_company():
    p = _proj()
    people = [_person(i, f"人{i}", 201, "海尔生物") for i in range(1, 11)]
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": None,
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": "生物样本库/低温存储",
                    "industry_name": "医疗器械", "note": "",
                    "direction": "out"}],
        "same_seg": [], "now": people, "past": [],
    }
    with _Scorer({i: 60 for i in range(1, 11)}):
        r = S.sourcing_path(_mk(data, p), 1, limit_per_company=3)
    assert len(r["routes"][0]["now"]) == 3
    # 总人数统计的是「这家公司有多少人」，不受 limit 影响——
    # 顾问要知道「还有 7 个没列出来」，而不是以为只有 3 个
    assert r["routes"][0]["n_now"] == 10


# ---------- 三种空态说明 ----------

def test_no_client_explained():
    """项目没客户时给明确原因，不能返回空表让人以为库里没人。"""
    p = _proj(client_id=None, client_name=None)
    r = S.sourcing_path(_mk({}, p), 1)
    assert r["routes"] == []
    assert "客户" in r["reason"], f"原因没说清：{r['reason']}"


def test_no_rival_explained():
    p = _proj()
    r = S.sourcing_path(_mk({"rivals": [], "same_seg": []}, p), 1)
    assert r["routes"] == []
    assert "竞对" in r["reason"] or "赛道" in r["reason"], r["reason"]


def test_closed_project_refused():
    """项目已关闭不该再挖人。"""
    p = _proj(project_status="closed")
    data = {"rivals": [{"id": 201, "name": "海尔生物", "short_name": None,
                        "industry_id": 48, "segment_id": 2,
                        "segment_name": None, "industry_name": None,
                        "note": "", "direction": "out"}],
            "same_seg": [], "now": [_person(1, "甲", 201, "海尔生物")],
            "past": []}
    with _Scorer({1: 90}):
        r = S.sourcing_path(_mk(data, p), 1)
    assert r["routes"] == []
    assert "关闭" in r["reason"], f"关闭原因没说：{r['reason']}"


def test_missing_project_returns_none():
    assert S.sourcing_path(_mk({}, None), 999) is None


def test_no_client_not_confused_with_missing():
    """「项目存在但没客户」不能返回 None。

    这条是端到端验证抓出来的：client_of 原来用内连接连 companies，
    没客户的项目查不出行，返回 None，而 None 表示「项目不存在」，
    页面就报了 404。顾问看到「项目不存在」，实际项目好端端在列表里。

    根因在 SQL 的连接方式，但这里从行为上钉住它：
    这两种情况必须返回不同的东西（None vs 带 reason 的结果）。
    """
    p = _proj(client_id=None, client_name=None)
    r = S.sourcing_path(_mk({}, p), 1)
    assert r is not None, "没客户的项目被当成项目不存在了"
    assert r["client"] is None
    assert r["reason"]


def test_no_client_beats_closed_status():
    """没客户优先于「已关闭」上报。

    客户是空的，把状态改回 open 也走不通；先报状态会让人改错地方。
    """
    p = _proj(client_id=None, client_name=None, project_status="closed")
    r = S.sourcing_path(_mk({}, p), 1)
    assert "客户" in r["reason"], f"先说成状态问题了：{r['reason']}"


def test_stats_keys_always_complete():
    """任何分支返回的 stats 都要有完整键。

    模板用 stats.found / stats.n_rivals 决定空态文案，缺键时 Jinja
    拿到 undefined，判断会静默走错分支——页面有字，但说的不是这种情况。
    """
    need = {"companies", "people", "now", "past", "n_rivals", "found"}
    for p, data in [
        (_proj(), {}),                                            # 没竞对
        (_proj(client_id=None, client_name=None), {}),             # 没客户
        (_proj(project_status="closed"), {}),                      # 已关闭
        (_proj(), {"rivals": [{"id": 201, "name": "海尔生物",
                               "short_name": None, "industry_id": 48,
                               "segment_id": 2, "segment_name": None,
                               "industry_name": None, "note": "",
                               "direction": "out"}],
                   "same_seg": [], "now": [], "past": []}),        # 有人没分
    ]:
        r = S.sourcing_path(_mk(data, p), 1)
        miss = need - set(r["stats"])
        assert not miss, f"{p.get('project_status')} 分支缺 stats 键：{miss}"


def test_empty_people_reason():
    """对手公司都查过但一个人都没对上，要说清是「库里没有」而不是功能坏了。"""
    p = _proj()
    data = {
        "rivals": [{"id": 201, "name": "海尔生物", "short_name": None,
                    "industry_id": 48, "segment_id": 2,
                    "segment_name": None, "industry_name": None,
                    "note": "", "direction": "out"}],
        "same_seg": [], "now": [], "past": [],
    }
    r = S.sourcing_path(_mk(data, p), 1)
    assert r["routes"] == []
    assert r["reason"], "空结果必须有说明"


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    ok = 0
    for t in tests:
        try:
            t()
            print(f"  PASS {t.__name__}")
            ok += 1
        except AssertionError as e:
            print(f"  FAIL {t.__name__}: {e}")
        except Exception as e:
            print(f"  ERROR {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{ok}/{len(tests)} 通过")
    return 0 if ok == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
