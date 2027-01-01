import json
from datetime import datetime, timezone

from scripts.review_pack import build_pack, render_markdown, _hypothesis_summary


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def test_hypothesis_summary_lists_failed_criteria():
    h = {
        "id": "H1", "title": "t", "stage": "testing", "decision": None,
        "registration": {"criteria": ["c1"], "mde": "x"},
        "runs": [{"result": {"criteria_eval": {"a": True, "b": False},
                             "multiple_testing_n": 7, "data_as_of": "2026-01-01"},
                  "artifact": "a.parquet", "artifact_sha256": "deadbeef"}],
    }
    s = _hypothesis_summary(h)
    assert s["decision"] is None
    assert s["criteria_failed"] == ["b"]
    assert s["criteria_passed"] == ["a"]
    assert s["multiple_testing_n"] == 7


def test_build_pack_read_only_and_counts(tmp_path):
    logs = tmp_path / "logs"
    _write(logs / "evolution_ledger.jsonl", {})  # overwritten below
    rows = [
        {"event": "candidate", "candidate_id": "EV-1", "ts": "t1",
         "data": {"priority": "P1", "layer": "data", "title": "x",
                  "evidence": ["e"]}},
        {"event": "accepted", "candidate_id": "EV-2", "ts": "t2",
         "data": {"priority": "P1", "layer": "data", "title": "y"}},
    ]
    (logs / "evolution_ledger.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    _write(logs / "conclusion_dependencies.json", {
        "conclusions": [{"id": "c1", "title": "C1", "status": "待复核"}]})
    _write(logs / "conclusion_review_state.json", {
        "c1": {"needs_review": True, "reasons": [
            {"scope_ts": "2026-01-01 00:00:00", "source": "s",
             "scope_range": ["2026-01-01", "2026-01-02"], "dep": "d"}]}})
    _write(logs / "daily_health_line.json", {
        "ts": "2026-01-03 00:00:00", "tunnel": "up",
        "alerts": ["a1"], "daily_recon": {"ok": False},
        "basket_sync": {"ok": True}})
    _write(logs / "weekly_data_quality_20260102.json", {
        "as_of": "2026-01-02", "domains": [
            {"domain": "行情", "items": [
                {"check": "x", "ok": True},
                {"check": "y", "ok": False, "detail": "bad"}]}]})

    pack = build_pack(tmp_path, now=datetime(2026, 1, 3, tzinfo=timezone.utc))
    assert pack["read_only"] is True and pack["human_decision_required"] is True
    assert pack["pending_hypotheses"] == []
    assert [c["id"] for c in pack["evolution_candidates"]] == ["EV-1"]
    assert pack["conclusions_needs_review"][0]["id"] == "c1"
    assert len(pack["current_signals"]["weekly_quality_fails"]) == 1

    pack["pending_hypotheses"] = [_hypothesis_summary({
        "id": "H1", "title": "t", "stage": "testing", "decision": None,
        "runs": [{"result": {"criteria_eval": {"b": False}}}]})]
    md = render_markdown(pack)
    assert "只读汇编" in md
    assert "--verdict <passed|failed|closed|suggestive|underpowered>" in md
    assert "判据未通过项: b" in md
    # Render must not mutate the serialized data used for JSON output.
    assert len(pack["pending_hypotheses"]) == 1
