#!/usr/bin/env python3
# coding: utf-8
"""Build QMT basket CSVs from strategy signal JSON.

Why the sentinel: QMT's load_stk_vol_list returns no usable distinction between
a missing file and a legitimately empty target in our tests so far.  A bear
stock signal is a valid empty target and must liquidate; a missing/corrupt
basket must abort.  Every generated basket therefore starts with
511990.SH,<target_count+1>; the QMT model filters that code out and checks the
encoded count (empty target => qty 1).

No order is placed by this script.  It only writes CSV + a manifest.
`--check-only` is the pre-execution freshness gate: it rebuilds into a temp
dir and fails if the existing CSV/manifest does not match the current signals.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qmt_builtin.p2_risk import (  # noqa: E402
    is_cb_code,
    lot_size,
    norm_code,
    to_market_code,
)

DEFAULT_SIGNAL_DIR = Path("/data/quant_data_store/meta")
DEFAULT_OUT_DIR = ROOT / "qmt_builtin" / "baskets_staging"
SENTINEL_CODE = "511990.SH"
SENTINEL_BASE = 1  # sentinel qty = target count + base
DATE_META_CODE = "511991.SH"  # qty = YYYYMMDD; execution models fail closed if stale
STOCK_FILES = (("target_a_g0.csv", "signal_a_g0.json", "g0"),
               ("target_a_g1.csv", "signal_a_g1.json", "g1"))
CB_FILE = ("target_cb.csv", "signal_cb_latest.json")
INDUSTRY_FILE = "industry_code.csv"
STOCK_INFO_PATH = ROOT / "data_store" / "meta" / "stock_info_full.parquet"
BLACKLIST_PATH = ROOT / "data_store" / "meta" / "price_blacklist.json"


class BasketError(ValueError):
    pass


def _read_json(path: Path) -> Tuple[dict, str]:
    if not path.exists():
        raise BasketError("signal file missing: %s" % path)
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise BasketError("signal json invalid %s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise BasketError("signal json not object: %s" % path)
    return data, hashlib.sha256(raw).hexdigest()


def _parse_date(value: str, label: str) -> date:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except Exception:
        raise BasketError("%s has invalid signal_date: %r" % (label, value))


def _check_freshness(dates: Dict[str, date], as_of: date, max_age_days: int,
                     require_same_date: bool = True) -> None:
    if not dates:
        raise BasketError("no signal dates")
    newest = max(dates.values())
    oldest = min(dates.values())
    if newest > as_of:
        raise BasketError("signal date %s is in the future (as_of=%s)" % (newest, as_of))
    if (as_of - newest).days > max_age_days:
        raise BasketError("newest signal %s is %d days old (>%d)" %
                          (newest, (as_of - newest).days, max_age_days))
    if (as_of - oldest).days > max_age_days:
        raise BasketError("oldest signal %s is %d days old (>%d)" %
                          (oldest, (as_of - oldest).days, max_age_days))
    if require_same_date and len(set(dates.values())) > 1:
        raise BasketError("signal dates differ: %s" %
                          {k: v.isoformat() for k, v in dates.items()})


def _stock_entries(signal: dict, label: str) -> Tuple[List[Tuple[str, int]], dict]:
    holdings = signal.get("holdings") or []
    shares = signal.get("shares") or {}
    if not isinstance(holdings, list):
        raise BasketError("%s holdings is not a list" % label)
    if not isinstance(shares, dict):
        raise BasketError("%s shares is not an object" % label)
    capital = float(signal.get("effective_capital") or 0)
    regime = str(signal.get("regime") or "").lower()

    entries: List[Tuple[str, int]] = []
    if not holdings:
        # Bear/cash is the only legitimate empty stock target.  A truncated
        # signal with capital > 0 must never be read as "sell everything".
        if capital > 0:
            raise BasketError("%s empty holdings but effective_capital=%.0f" %
                              (label, capital))
        if regime not in ("bear", "cash", "flat"):
            raise BasketError("%s empty holdings but regime=%r" % (label, regime))
        return entries, {"empty_reason": "regime=%s capital=0" % (regime or "?")}

    if capital <= 0:
        raise BasketError("%s has holdings but effective_capital=0" % label)
    seen = set()
    for raw in holdings:
        c = norm_code(raw)
        if not c or c in seen:
            raise BasketError("%s duplicate/invalid holding %r" % (label, raw))
        seen.add(c)
        if c == norm_code(SENTINEL_CODE) or is_cb_code(c):
            raise BasketError("%s stock basket contains CB/sentinel %s" % (label, c))
        qty = shares.get(c, shares.get(raw))
        try:
            q = int(qty)
        except Exception:
            raise BasketError("%s missing/invalid shares for %s" % (label, c))
        lot = lot_size(c)
        if q <= 0 or q % lot != 0:
            raise BasketError("%s %s qty=%s is not a positive multiple of %d" %
                              (label, c, q, lot))
        entries.append((to_market_code(c), q))
    entries.sort(key=lambda x: x[0])
    return entries, {"target_count": len(entries), "target_shares": sum(q for _, q in entries)}


def _cb_entries(signal: dict, label: str) -> Tuple[List[Tuple[str, int]], dict]:
    holdings = signal.get("holdings") or []
    shares = signal.get("shares") or {}
    if not isinstance(holdings, list) or not isinstance(shares, dict):
        raise BasketError("%s holdings/shares has invalid type" % label)
    capital = float(signal.get("capital") or 0)
    if not holdings:
        # An empty CB list with capital is ambiguous; fail closed until the
        # signal carries an explicit empty_reason.
        if capital > 0:
            raise BasketError("%s empty holdings but capital=%.0f" % (label, capital))
        return [], {"empty_reason": "capital=0"}
    entries: List[Tuple[str, int]] = []
    seen = set()
    for raw in holdings:
        c = norm_code(raw)
        if not c or c in seen:
            raise BasketError("%s duplicate/invalid holding %r" % (label, raw))
        seen.add(c)
        if not is_cb_code(c):
            raise BasketError("%s non-CB code in CB basket: %s" % (label, c))
        try:
            q = int(shares.get(c, shares.get(raw)))
        except Exception:
            raise BasketError("%s missing/invalid shares for %s" % (label, c))
        if q <= 0 or q % lot_size(c) != 0:
            raise BasketError("%s %s qty=%s is not a positive multiple of %d" %
                              (label, c, q, lot_size(c)))
        entries.append((to_market_code(c), q))
    entries.sort(key=lambda x: x[0])
    return entries, {"target_count": len(entries), "target_shares": sum(q for _, q in entries)}


def _with_sentinel(entries: List[Tuple[str, int]],
                   as_of: date | None = None) -> List[Tuple[str, int]]:
    if any(norm_code(c) in (norm_code(SENTINEL_CODE), norm_code(DATE_META_CODE))
           for c, _ in entries):
        raise BasketError("target collides with sentinel/meta code")
    # Quantity encodes expected count so a truncated file is detectable.
    out = [(SENTINEL_CODE, SENTINEL_BASE + len(entries))]
    if as_of is not None:
        out.append((DATE_META_CODE, int(as_of.strftime("%Y%m%d"))))
    return out + entries


def _write_csv(path: Path, entries: List[Tuple[str, int]]) -> str:
    if not entries:
        raise BasketError("refusing to write empty basket: %s" % path)
    text = "".join("%s,%d," % (code, qty) for code, qty in entries) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="ascii")
    os.replace(str(tmp), str(path))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _compliance_check(codes: List[str], label: str) -> None:
    """Pre-trade compliance: blacklist and ST names are fail-closed."""
    if not BLACKLIST_PATH.exists():
        raise BasketError("price_blacklist missing: %s" % BLACKLIST_PATH)
    try:
        bl_data = json.loads(BLACKLIST_PATH.read_text(encoding="utf-8"))
        bl = {str(c).zfill(6) for c in (bl_data.get("codes") or [])}
    except Exception as exc:
        raise BasketError("price_blacklist unreadable: %s" % exc)
    hit = sorted(set(codes) & bl)
    if hit:
        raise BasketError("%s contains price_blacklist codes: %s" % (label, hit))
    if not STOCK_INFO_PATH.exists():
        raise BasketError("stock_info_full missing: %s" % STOCK_INFO_PATH)
    try:
        df = pd.read_parquet(STOCK_INFO_PATH, columns=["code", "is_st"])
    except Exception as exc:
        raise BasketError("stock_info_full unreadable: %s" % exc)
    st = set()
    for row in df.itertuples(index=False):
        v = getattr(row, "is_st", None)
        if str(v).strip().lower() in ("1", "true", "yes", "y", "1.0"):
            st.add(str(getattr(row, "code", "")).strip().zfill(6))
    st_hit = sorted(set(codes) & st)
    if st_hit:
        raise BasketError("%s contains ST codes: %s" % (label, st_hit))


def _industry_codes() -> Dict[str, int]:
    """Stable integer L1 industry code per stock (QMT basket parser takes ints)."""
    if not STOCK_INFO_PATH.exists():
        raise BasketError("stock_info_full missing: %s" % STOCK_INFO_PATH)
    try:
        df = pd.read_parquet(STOCK_INFO_PATH, columns=["code", "industry_l1"])
    except Exception as exc:
        raise BasketError("stock_info_full unreadable: %s" % exc)
    names = sorted({str(x).strip() for x in df["industry_l1"].dropna()
                    if str(x).strip()})
    cmap = {name: i + 1 for i, name in enumerate(names)}
    out: Dict[str, int] = {}
    for row in df.itertuples(index=False):
        code = str(getattr(row, "code", "")).strip().zfill(6)
        ind = str(getattr(row, "industry_l1", "") or "").strip()
        if code and ind in cmap:
            out[code] = cmap[ind]
    if not out:
        raise BasketError("industry map empty in %s" % STOCK_INFO_PATH)
    return out


def build(signal_dir: Path, out_dir: Path, as_of: date, max_age_days: int,
          require_same_date: bool = True) -> dict:
    signals = {}
    hashes = {}
    dates = {}
    for _, name, label in STOCK_FILES:
        data, digest = _read_json(signal_dir / name)
        signals[label] = data
        hashes[name] = digest
        dates[label] = _parse_date(data.get("signal_date"), name)
    cb_data, cb_digest = _read_json(signal_dir / CB_FILE[1])
    signals["cb"] = cb_data
    hashes[CB_FILE[1]] = cb_digest
    dates["cb"] = _parse_date(cb_data.get("signal_date"), CB_FILE[1])
    _check_freshness(dates, as_of, max_age_days, require_same_date)

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "signal_dates": {k: v.isoformat() for k, v in dates.items()},
        "signal_files": {k: str(signal_dir / k) for k in hashes},
        "signal_sha256": hashes,
        "sentinel": {"code": SENTINEL_CODE, "base": SENTINEL_BASE,
                     "rule": "qty = target_count + base"},
        "date_meta": {"code": DATE_META_CODE,
                      "value": int(as_of.strftime("%Y%m%d"))},
        "baskets": {},
        "source": "scripts/build_qmt_baskets.py",
    }
    for filename, name, label in STOCK_FILES:
        signal = signals[label]
        entries, meta = _stock_entries(signal, label)
        _compliance_check([norm_code(c) for c, _ in entries], label)
        full = _with_sentinel(entries, as_of)
        digest = _write_csv(out_dir / filename, full)
        manifest["baskets"][filename] = {
            "group": label,
            "regime": signal.get("regime"),
            "signal_date": signal.get("signal_date"),
            "target_count": len(entries),
            "sentinel_qty": SENTINEL_BASE + len(entries),
            "target_shares": sum(q for _, q in entries),
            "entries": len(full),
            "sha256": digest,
            "empty_target": not entries,
            "complete": True,
            "meta": meta,
        }
    entries, meta = _cb_entries(cb_data, "cb")
    full = _with_sentinel(entries, as_of)
    digest = _write_csv(out_dir / CB_FILE[0], full)
    manifest["baskets"][CB_FILE[0]] = {
        "group": "cb",
        "signal_date": cb_data.get("signal_date"),
        "target_count": len(entries),
        "sentinel_qty": SENTINEL_BASE + len(entries),
        "target_shares": sum(q for _, q in entries),
        "entries": len(full),
        "sha256": digest,
        "empty_target": not entries,
        "complete": True,
        "meta": meta,
    }
    ind_codes = _industry_codes()
    ind_entries = [(SENTINEL_CODE, 1)] + [
        (to_market_code(c), int(v)) for c, v in sorted(ind_codes.items())]
    ind_digest = _write_csv(out_dir / INDUSTRY_FILE, ind_entries)
    manifest["industry"] = {
        "file": INDUSTRY_FILE,
        "count": len(ind_entries),
        "sentinel_qty": 1,
        "sha256": ind_digest,
    }
    manifest_path = out_dir / "manifest.json"
    tmp = manifest_path.with_name(manifest_path.name + ".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(str(tmp), str(manifest_path))
    return manifest


def check_existing(signal_dir: Path, out_dir: Path, as_of: date,
                   max_age_days: int, require_same_date: bool = True) -> dict:
    """Rebuild into a temp dir and compare the artifacts used by QMT.

    Why: a stale basket that still parses is more dangerous than a missing one.
    generated_at is intentionally ignored; signal_dates/hashes/CSV bytes are
    the contract.  No file in out_dir is modified.
    """
    if not out_dir.exists():
        return {"ok": False, "reason": "out_dir_missing", "out_dir": str(out_dir)}
    with tempfile.TemporaryDirectory() as td:
        fresh = build(signal_dir, Path(td), as_of, max_age_days,
                      require_same_date)
        files = [f for f, _, _ in STOCK_FILES] + [CB_FILE[0], INDUSTRY_FILE]
        for name in files:
            old_path = out_dir / name
            new_path = Path(td) / name
            if not old_path.exists():
                return {"ok": False, "reason": "missing_%s" % name}
            if old_path.read_bytes() != new_path.read_bytes():
                return {"ok": False, "reason": "csv_diff_%s" % name}
        manifest_path = out_dir / "manifest.json"
        if not manifest_path.exists():
            return {"ok": False, "reason": "manifest_missing"}
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key in ("signal_dates", "signal_sha256", "sentinel", "source"):
            if old.get(key) != fresh.get(key):
                return {"ok": False, "reason": "manifest_diff_%s" % key}
        for name, info in fresh["baskets"].items():
            old_info = (old.get("baskets") or {}).get(name, {})
            for key in ("sha256", "target_count", "sentinel_qty", "complete"):
                if old_info.get(key) != info.get(key):
                    return {"ok": False, "reason": "basket_diff_%s_%s" % (name, key)}
        if (old.get("industry") or {}).get("sha256") != \
                (fresh.get("industry") or {}).get("sha256"):
            return {"ok": False, "reason": "manifest_diff_industry"}
    return {"ok": True, "reason": "fresh",
            "signal_dates": fresh["signal_dates"],
            "baskets": {k: v["sha256"] for k, v in fresh["baskets"].items()}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--signal-dir", default=str(DEFAULT_SIGNAL_DIR))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--as-of", default=date.today().isoformat())
    parser.add_argument("--max-age-days", type=int, default=3)
    parser.add_argument("--allow-different-dates", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    require_same = not args.allow_different_dates
    try:
        as_of = date.fromisoformat(args.as_of)
        if args.check_only:
            result = check_existing(Path(args.signal_dir), Path(args.out_dir),
                                    as_of, args.max_age_days, require_same)
            if result["ok"]:
                logger.info("BASKET_FRESH PASS signal_dates={} baskets={}",
                            result.get("signal_dates"), result.get("baskets"))
                return 0
            logger.error("BASKET_STALE FAIL reason={}", result.get("reason"))
            return 3
        manifest = build(Path(args.signal_dir), Path(args.out_dir), as_of,
                         args.max_age_days, require_same)
    except BasketError as exc:
        logger.error("basket build failed: {}", exc)
        return 2
    for name, info in manifest["baskets"].items():
        logger.info("wrote {} target_count={} empty={} sha256={}",
                    name, info["target_count"], info["empty_target"],
                    info["sha256"][:12])
    logger.info("manifest {}", Path(args.out_dir) / "manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
