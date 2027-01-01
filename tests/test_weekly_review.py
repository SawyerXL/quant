from datetime import date

from scripts.desk_weekly_review import week_market, render_md


def test_week_market_uses_prior_close_for_week_return(tmp_path):
    p = tmp_path / "study.csv"
    p.write_text(
        "date,sh000001_close,sh000001_pct,sh000001_ma200_dist_pct,"
        "sh000001_vol20_ann,csi800_close,csi800_ma200_dist_pct,"
        "star50_close,star50_ma200_dist_pct,breadth_up_pct,"
        "breadth_median_pct,breadth_lt_neg1_pct,up_limit,down_limit,"
        "up_limit_nonst,down_limit_nonst\n"
        "2026-12-25,3500,0,-8,10,4200,-13,1200,-20,20,0,50,30,20,25,15\n"
        "2026-12-28,3520,0.5,-7,9,4250,-12,1210,-19,60,1,20,60,30,50,20\n"
        "2026-12-31,3600,1,-6,8,4400,-11,1250,-18,80,1.5,8,90,38,77,16\n",
        encoding="utf-8")
    m = week_market(p, asof=date(2027, 1, 1))
    assert m["status"] == "ok"
    assert m["week_start"] == "2026-12-28"
    assert m["week_end"] == "2026-12-31"
    assert m["n_trading_days"] == 2
    assert m["sh_week_pct"] == round((3600 / 3500 - 1) * 100, 2)
    assert m["csi800_week_pct"] == round((4400 / 4200 - 1) * 100, 2)
    assert m["last_up_limit"] == 90


def test_weekly_render_handles_missing_sections():
    md = render_md({
        "report_date": "2027-01-02", "generated_at": "2027-01-02T10:00:00",
        "market_week": {"status": "missing"},
        "portfolio": {}, "health": {"alerts": []},
        "research": {"pending": [], "review_pack": {}},
        "data_quality": {}, "lineage": {}, "news_coverage": {},
        "calendar": {}, "next_trade_days": [],
    })
    assert "周末交易台复盘" in md
    assert "市场数据缺失" in md
    assert "健康行告警" in md
