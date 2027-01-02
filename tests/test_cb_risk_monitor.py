"""CB risk monitor builds a read-only report from built-in snapshot."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import cb_risk_monitor as crm


def test_cb_risk_monitor_report_shape():
    r = crm.build()
    assert r["cb_positions_n"] >= 1
    assert len(r["positions"]) == r["cb_positions_n"]
    assert "concentration" in r and "industry_weights" in r
    assert isinstance(r["flags"], list)
    assert "snapshot_source_snapshot_date" in r
