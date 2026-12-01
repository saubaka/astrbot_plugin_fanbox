import json

from fanbox_stats import LOG_LIMIT, Stats

H = 3600
NOW = 1_800_000_000.0  # 整点附近的固定时间，方便算窗口


def test_checks_pushes_and_periods():
    st = Stats()
    for i in range(30):  # 过去 30 小时，每小时一次检查
        st.record_check("a", "ok", 100, NOW - i * H, name="作者A", latest={"id": "1"})
    st.record_check("a", "blocked", 50, NOW - 10, message="HTTP 403")
    st.record_push(
        "a",
        name="作者A",
        post_id="9",
        title="t",
        post_url="u",
        umo="p:GroupMessage:1",
        style="text",
        ok=True,
        now=NOW - 2 * H,
    )
    st.record_push(
        "a",
        name="作者A",
        post_id="8",
        title="t",
        post_url="u",
        umo="p:GroupMessage:1",
        style="card",
        ok=False,
        error="找不到会话",
        now=NOW - 5 * H,
    )
    s = st.summary(NOW)
    assert s["series"]["checks"]["periods"]["day"] == 25
    assert s["series"]["checks"]["periods"]["total"] == 31
    assert s["series"]["pushes"]["periods"] == {
        "hour": 0,
        "day": 1,
        "week": 1,
        "total": 1,
    }
    assert s["series"]["push_failures"]["periods"]["day"] == 1
    assert len(s["series"]["checks"]["hourly"]) == 24
    c = s["creators"]["a"]
    assert (
        c["name"] == "作者A"
        and c["last_outcome"] == "blocked"
        and c["last_error"] == "HTTP 403"
    )
    assert c["outcomes_day"] == {"ok": 24, "not_found": 0, "blocked": 1, "error": 0}
    assert c["pushes"]["day"] == 1 and c["counts"]["push_failures"] == 1
    assert sum(c["hourly_pushes"]) == 1
    assert [p["post_id"] for p in s["pushes"]] == ["8", "9"]  # 新的在前


def test_round_trip_through_json():
    st = Stats()
    st.record_check("a", "ok", 120, NOW, name="A")
    st.record_error("card_failed", "no font", creator="a", now=NOW)
    st.record_card(True, 300)
    st.record_card(False, 0)
    again = Stats(json.loads(json.dumps(st.to_dict())))
    s1, s2 = st.summary(NOW), again.summary(NOW)
    assert s1 == s2
    assert s2["card"] == {"renders": 2, "failures": 1, "avg_ms": 300}


def test_bad_data_is_ignored():
    st = Stats(
        {
            "series": {"checks": {"x": 1, "5": "y"}},
            "creators": {"a": "nope"},
            "pushes": [1, None],
            "totals": {"checks": "z"},
        }
    )
    assert st.summary(NOW)["series"]["checks"]["periods"]["total"] == 0
    assert st.creators == {} and st.pushes == []


def test_prune_and_log_limits():
    st = Stats()
    for i in range(LOG_LIMIT + 10):
        st.record_error("blocked", f"e{i}", creator="a", now=NOW - i)
    assert len(st.errors) == LOG_LIMIT
    st.record_error("list_failed", "old", now=NOW - 40 * 86400)
    st.record_check("a", "ok", 1, NOW - 100 * 86400)
    st.prune(NOW)
    assert all(e["message"] != "old" for e in st.errors)
    assert st.series["checks"] == {}
    assert st.creators["a"]["hourly"]["checks"] == {}


def test_unknown_kinds_are_normalised():
    st = Stats()
    st.record_check("a", "weird", 1, NOW)
    st.record_error("weird", "x", now=NOW)
    assert st.creators["a"]["last_outcome"] == "error"
    assert st.errors[0]["kind"] == "list_failed"


def test_forget_creator():
    st = Stats()
    st.record_check("a", "ok", 1, NOW)
    st.forget_creator("a")
    assert "a" not in st.summary(NOW)["creators"]


def test_push_record_keeps_card_fields_and_limits_them():
    st = Stats()
    card = {
        "cover_url": "https://pixiv.pximg.net/c/x.jpeg",
        "icon_url": "https://pixiv.pximg.net/i.jpeg",
        "fee": "500",
        "adult": 1,
        "excerpt": "あ" * 500,
        "like_count": 12,
        "published": "2026-11-13T21:12:00+09:00",
        "tags": ["a"] * 20,
        "unknown": "dropped",
    }
    st.record_push(
        "a",
        name="A",
        post_id="1",
        title="t",
        post_url="u",
        umo="p:GroupMessage:1",
        style="card",
        ok=True,
        now=NOW,
        card=card,
    )
    p = Stats(json.loads(json.dumps(st.to_dict()))).summary(NOW)["pushes"][0]
    assert p["cover_url"].endswith("x.jpeg") and p["icon_url"].endswith("i.jpeg")
    assert p["fee"] == 500 and p["adult"] is True and p["like_count"] == 12
    assert len(p["excerpt"]) == 200 and len(p["tags"]) == 6
    assert "unknown" not in p
    # 没有卡片信息的旧记录也照常工作
    st.record_push(
        "a",
        name="A",
        post_id="2",
        title="t",
        post_url="u",
        umo="p:GroupMessage:1",
        style="text",
        ok=True,
        now=NOW,
    )
    assert "cover_url" not in st.pushes[0]


def test_test_push_is_logged_but_not_counted():
    st = Stats()
    st.record_push(
        "a",
        name="A",
        post_id="1",
        title="t",
        post_url="u",
        umo="p:FriendMessage:1",
        style="card",
        ok=True,
        now=NOW,
        test=True,
    )
    s = st.summary(NOW)
    assert s["series"]["pushes"]["periods"]["total"] == 0
    assert "a" not in s["creators"]
    assert s["pushes"][0]["test"] is True and s["pushes"][0]["ok"] is True


def _push_with_card(st, post_id, cover, icon="https://x/icon-old.jpeg", cid="a"):
    st.record_push(
        cid,
        name="A",
        post_id=post_id,
        title="t",
        post_url="u",
        umo="p:GroupMessage:1",
        style="card",
        ok=True,
        now=NOW,
        card={"cover_url": cover, "icon_url": icon, "fee": 0},
    )


def test_refresh_posts_replaces_stale_cover_and_icon_links():
    st = Stats()
    _push_with_card(st, "1", "https://x/post/1/cover/old.jpeg")
    _push_with_card(
        st, "2", "https://x/creator/9/cover/page.jpeg"
    )  # 帖子没封面，用的主页封面
    _push_with_card(st, "1", "https://x/post/1/cover/old.jpeg", cid="b")  # 别的创作者
    st.record_push(  # 没有卡片信息的旧记录
        "a",
        name="A",
        post_id="1",
        title="t",
        post_url="u",
        umo="p:GroupMessage:1",
        style="text",
        ok=True,
        now=NOW,
    )
    covers = {"1": "https://x/post/1/cover/new.jpeg", "2": ""}
    assert st.refresh_posts("a", covers, "https://x/icon-new.jpeg") is True
    by = {(p["creator"], p["post_id"], "cover_url" in p): p for p in st.pushes}
    assert by[("a", "1", True)]["cover_url"].endswith("new.jpeg")
    assert by[("a", "1", True)]["icon_url"].endswith("icon-new.jpeg")
    assert by[("a", "2", True)]["cover_url"].endswith("page.jpeg")  # 仍没封面：不动
    assert by[("a", "2", True)]["icon_url"].endswith("icon-new.jpeg")
    assert by[("b", "1", True)]["cover_url"].endswith("old.jpeg")
    assert "icon_url" not in by[("a", "1", False)]
    # 已经是最新的：不算改动；改动能存进 KV 再读回来
    assert st.refresh_posts("a", covers, "https://x/icon-new.jpeg") is False
    again = Stats(json.loads(json.dumps(st.to_dict()))).summary(NOW)["pushes"]
    assert (
        sum(p["cover_url"].endswith("new.jpeg") for p in again if "cover_url" in p) == 1
    )
