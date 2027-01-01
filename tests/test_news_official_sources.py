import json
from datetime import date, datetime, timedelta

import pandas as pd

import scripts.news_capture as nc
import scripts.news_precheck as npc
import scripts.prediction_preflight as pp


def test_pub_time_normalization_handles_cctv_and_official_dates():
    assert nc._norm_pub_time("20261231") == "2026-12-31 00:00:00"
    assert nc._norm_pub_time("2026-12-31 10:00:00") == "2026-12-31 10:00:00"
    assert npc._norm_pub_time("20270101") == "2027-01-01 00:00:00"
    assert nc._date_from_text("12-31", ref=date(2027, 1, 1)) == "2026-12-31"
    assert nc._date_from_text("01-01", ref=date(2027, 1, 1)) == "2027-01-01"
    assert nc._date_from_text("t20261231_624611.html") == "2026-12-31"


def test_official_parse_rows_keeps_reform_headline():
    html = """
    <div class="item"><ul>
      <li><a href="https://www.gov.cn/a.htm" title="国务院关于完善资本市场基础制度的通知">x</a>
          <span>2026-12-31</span></li>
    </ul></div>"""
    rows = nc._parse_rows(html, "gov_cn", [("li", True, "span")])
    assert len(rows) == 1
    assert rows[0]["source"] == "gov_cn"
    assert rows[0]["pub_time"] == "2026-12-31 00:00:00"
    assert "资本市场" in rows[0]["title"]


def test_precheck_catches_reform_and_requires_source_coverage(tmp_path, monkeypatch):
    feed = tmp_path / "feed.csv"
    pd.DataFrame({
        "source": ["csrc", "cctv"],
        "pub_time": ["2026-12-31 00:00:00", "20261231"],
        "title": ["中国证监会发布《证券市场先行赔付指导意见》",
                  "全国人大常委会通过金融法 2027年4月1日施行"],
    }).to_csv(feed, index=False)
    monkeypatch.setattr(npc, "FEED", feed)
    state = tmp_path / "state.json"
    fresh = datetime.now().isoformat(timespec="seconds")
    state.write_text(json.dumps({
        "ts": fresh,
        "sources": {s: {"ok": True, "error": None, "last_success_at": fresh}
                    for s in npc.REQUIRED_SOURCES}}), encoding="utf-8")
    monkeypatch.setattr(npc, "CAPTURE_STATE", state)
    out = npc.scan(["2026-12-31", "2027-01-01"])
    assert out["feed_incomplete"] is False
    titles = [r["title"] for r in out["material"]]
    assert any("先行赔付" in t for t in titles)
    assert any("金融法" in t for t in titles)
    assert out["n_policy_hit"] >= 2
    assert any("先行赔付" in r["title"] for r in out["official_highlights"])
    assert any("金融法" in r["title"] for r in out["policy_focus"])

    state.write_text(json.dumps({
        "ts": fresh,
        "sources": {"sina_global": {"ok": True, "last_success_at": fresh},
                    "csrc": {"ok": False, "error": "timeout"}}}), encoding="utf-8")
    out2 = npc.scan(["2026-12-31", "2027-01-01"])
    assert out2["feed_incomplete"] is True
    assert any("csrc" in e for e in out2["coverage_errors"])


def test_effective_lookback_expands_to_weekly_minimum(monkeypatch):
    monkeypatch.setattr(npc, "_previous_trading_day", lambda d: date(2026, 12, 31))
    assert npc.effective_lookback(date(2027, 1, 3), 1) == 7
    assert npc.effective_lookback(date(2027, 1, 4), 1) == 7


def test_preflight_fails_on_feed_incomplete(tmp_path):
    p = tmp_path / "news_precheck_20261101.json"
    p.write_text(json.dumps({
        "no_data": False, "feed_stale": False, "feed_incomplete": True,
        "coverage_errors": ["csrc: timeout"], "material": [], "policy_hits": [],
    }, ensure_ascii=False), encoding="utf-8")
    res = pp.check("2026-11-02", logs_dir=tmp_path)
    assert res["status"] == "fail"
    assert any("FEED_INCOMPLETE" in x for x in res["fails"])


def test_precheck_fails_on_stale_capture_state(tmp_path, monkeypatch):
    feed = tmp_path / "feed.csv"
    pd.DataFrame({
        "source": ["csrc"], "pub_time": ["2026-12-31 00:00:00"],
        "title": ["中国证监会发布《证券市场先行赔付指导意见》"],
    }).to_csv(feed, index=False)
    monkeypatch.setattr(npc, "FEED", feed)
    state = tmp_path / "state.json"
    old = (datetime.now() - timedelta(hours=20)).isoformat(timespec="seconds")
    state.write_text(json.dumps({
        "ts": old,
        "sources": {s: {"ok": True, "error": None, "last_success_at": old}
                    for s in npc.REQUIRED_SOURCES}}), encoding="utf-8")
    monkeypatch.setattr(npc, "CAPTURE_STATE", state)
    out = npc.scan(["2026-12-31"])
    assert out["feed_incomplete"] is True
    assert any("stale" in e for e in out["coverage_errors"])
