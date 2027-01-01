- `qmt_builtin/model_p3_stock_execute_ready.py:14` — `EXEC_ENABLED = False`; `:15` — `RUN_DATE = "AUTO"` (weekday gate `:313-317`). `passorder` (`:329-330`) is reachable via `_send` (`:320`, called `:387`, `:392`) only after the `EXEC_ENABLED` guard (`:379-381`), so not reachable while false.
- `qmt_builtin/model_p2_cb_execute_ready.py:18` — `EXEC_ENABLED = False`; `:19` — `EXEC_DATE = "AUTO"` (weekday gate `:379-383`). `passorder` (`:574-575`) is after the `EXEC_ENABLED` guard (`:553-555`), so not reachable while false.

No P0 findings. No files modified.