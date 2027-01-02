# 真双低 vs 价格单因子（2026-12-14）

- 预登记：`logs/research_registration_cb_true_doublelow_20261214.md`；Tushare premium 95 个快照日 / 37081 行。
- A=price-only；B=price+cb_over_rate；同过滤/top25/月度/30/70。

| 组合 | 年化 | Sharpe | 最大回撤 | CB腿年化 | CB腿DD |
|---|---:|---:|---:|---:|---:|
| A_price | 9.1% | 1.15 | -15.91% | 12.78% | -22.06% |
| B_true_doublelow | 12.08% | 1.122 | -11.46% | 17.18% | -17.36% |

- 配对 B−A：{'ann_delta_pp': 2.793, 't': 1.188, 'ci95_pp': [-1.815, 7.402], 'mde80_pp': 6.588, 'n_months': 92}

## OOS 2024+

| 组合 | 年化 | Sharpe | 最大回撤 |
|---|---:|---:|---:|
| A_price | 7.59% | 0.79 | -15.91% |
| B_true_doublelow | 4.23% | 0.448 | -9.84% |

## 判读（按预登记）

- B 需年化≥A+0.5pp、Sharpe≥A、DD不差、OOS≥A；否则 FAIL/仅风险 overlay。
- 不调 topN/其他过滤；累计约 116 次检验；不接策略、不下单。
