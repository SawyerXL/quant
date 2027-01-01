**No P0/P1 findings.** Did not modify files; only read `scripts/desk_brief.py`.

- **`expected_date` (L71–76): P2** — It uses truthy fallbacks (`last_trading_day` → `latest_bar` → `market_date`), then converts the selected value via `str(...)[:10]`. If `latest_bar` is not a plain date string (e.g., dict, number, or timestamp format), the expected date will be malformed, silently false-triggering or suppressing freshness alerts. Reproduction: call `build()` with `latest_bar` set to a non-ISO value.

- **`pipeline_pending` stage (L56–62): P2** — Any truthy `decision` excludes a hypothesis, even if code uses `"pending"`. Stage is inferred only from truthiness of `runs`/`registration`; completed or failed runs still show `"testing"`. Reproduction: provide state with `decision: "pending"` or a finished `runs` list.

- **Writes/orders (L152–163): OK** — No order APIs; writes only `reports/desk/`. **Unverified:** side effects of `load_builtin_snapshot`, `load_state`, and exact state schema.
