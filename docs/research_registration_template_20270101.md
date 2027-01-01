# 研究预注册模板（2027-01-01 版）

复制到 `docs/research_registration_<slug>_<date>.json/.md`，先通过
`scripts/research_pipeline.py propose/register`（人类 actor + 已知数据范围）；
新增可选 `statistical_gates` 块（推荐所有新假设使用；旧登记不追溯）：

```json
{
  "statistical_gates": {
    "dsr_min": 0.95,
    "walk_forward_positive_min": 0.70,
    "min_trades": 30,
    "parameter_plateau": true,
    "notes": "门槛可有更严，不得低于 GOALS.md 下限"
  }
}
```

`research_gate.validate_registration` 会拒绝低于下限的
dsr_min<0.95 / walk_forward_positive_min<0.70 / min_trades<30 /
parameter_plateau=false。

必填字段沿用旧模板：hypothesis_id, title, mechanism, institutional_root,
data_sources, universe, signal_time, entry_time, horizon, cost_assumption,
mde, criteria, oos_plan, multiple_testing_n, kill_criteria；登记必须带
known_data（登记时点+已知数据范围）且 actor 必须人类；OOS 只用一次。
