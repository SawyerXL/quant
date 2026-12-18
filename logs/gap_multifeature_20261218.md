# 09:03/隔夜多特征 gap 模型（2026-12-18）

- 预登记：`logs/research_registration_gap_multifeature_20261218.md`；as_of=2026-12-17
- 样本：n=2093（IS 2018-05-07~2020-12-31 n=649；OOS 2021-01-04~2026-12-17 n=1444）。
- OOS 上涨率：39.4%；判据：**PASS_DEPLOY_CANDIDATE**

| 模型 | fixed OOS Brier | LogLoss | 命中 | 基准上涨率 | Brier vs coin (diff, t) | rolling OOS Brier |
|---|---:|---:|---:|---:|---|---:|
| full | 0.1931 | 0.5682 | 69.6% | 39.4% | -0.0569, t=-11.16 | 0.1891 |
| a50_only | 0.2444 | 0.6817 | 61.6% | 39.4% | -0.0056, t=-8.00 | 0.2391 |
| sox_only | 0.218 | 0.6335 | 66.3% | 39.4% | -0.0320, t=-5.93 | 0.211 |
| us_only | 0.1943 | 0.5716 | 69.0% | 39.4% | -0.0557, t=-10.92 | 0.1911 |

- coin 0.5：Brier 0.25 / 命中 50%；IS 常值基准：Brier 0.2458 / 命中 60.6%
- full 模型固定 OOS：{'n': 1444, 'brier': 0.1931, 'logloss': 0.5682, 'hit_rate': 0.696, 'base_rate': 0.394}
- full 模型判据明细：{"oos_n": 1444, "hit_se": 0.0129, "brier_lt_025": true, "brier_better_coin_1se": true, "hit_gt_base_1se": true, "pass": true, "verdict": "PASS_DEPLOY_CANDIDATE"}

> 只用开盘前特征；不接策略、不下单。未过闸门则维持 gap 基准率 NO_EDGE。
