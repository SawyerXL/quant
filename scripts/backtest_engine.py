"""
回测引擎 — 可配置参数 + 止损止盈 + 业绩计算

NaN 段语义（2026-09-08 用户定案，显式定义，禁止 fillna/前值填充）：
  NaN 段内的股票: ①不可交易（apply_filters 排除、TP/止损/MA10 检查跳过）;
  ②不计入池（apply_filters 首个价格检查即剔除）; ③持仓日 MTM 零贡献
  （Step 1 只对前后两日收盘均有效者计收益）, 权重保留至下一调仓日
  （期间仍占仓位、拿不到现金收益）, 调仓日随池更新自然退出（不计价格
  亏损、换手佣金照计）——即"静默零贡献"而非"冻结价格"。
  本库 NaN 段的真实构成（2026-09-08 抽样审计, 30只/65段）: 未上市填充/
  终止上市尾段/真数据洞(~25%)/停牌, 另有两段跨股票同步的全局数据洞
  （2026-05-11~06-16、2026-07-01~07-06, 落在主窗口内, 见 spec §6.9 ⑬）。
  ffill 仅出现在 lot 可行性计算与 momentum 池风格（当前配置未使用）,
  两者不影响估值语义。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd, numpy as np
from dataclasses import dataclass
from loguru import logger; logger.remove(); logger.add(sys.stderr, level='ERROR')

from scripts.backtest_config import BacktestConfig


def _board_limit_pct(code):
    c = str(code)
    if c.startswith("8") or c.startswith("4") or c.startswith("92"):
        return 0.30
    if c.startswith("68") or c.startswith("30"):
        return 0.20
    return 0.10


def limit_status(panel, idx, code):
    """涨跌停判定(F区P1, 2026-09-29): 返回 "up"/"down"/None。
    涨停价/跌停价=昨收×(1±幅度)四舍五入到0.01(交易所口径), 收盘触及=封板。
    幅度按板块: 68x/30x=20%, 8xx/4xx/920=30%(北交所), 其余=10%。
    盲区声明: ST 5% 不区分(无历史ST库, P3降级已判; pool30罕见ST)。
    昨收取 idx 之前最后一个有效收盘(ffill 语义, 停牌无昨收→None)。
    模块级(可单测); 引擎内经 _limit_status 闭包调用。"""
    if code not in panel.columns or idx < 1:
        return None
    cp = panel.iloc[idx].get(code)
    if pd.isna(cp) or cp <= 0:
        return None
    col = panel[code]
    prev = None
    for j in range(idx - 1, -1, -1):
        v = col.iloc[j]
        if not pd.isna(v) and v > 0:
            prev = float(v)
            break
    if prev is None:
        return None
    pct = _board_limit_pct(code)
    up_lim = round(prev * (1 + pct), 2)
    dn_lim = round(prev * (1 - pct), 2)
    if float(cp) >= up_lim - 1e-9:
        return "up"
    if float(cp) <= dn_lim + 1e-9:
        return "down"
    return None


def limit_status_at_price(code, price, prev_close):
    """执行时点涨跌停判定（用于 exec_t1_open 的次日开盘价等）。
    只用当时已知的 prev_close 与成交价，不看当日收盘，避免以收盘价
    反推开盘是否封板（Vibe-Trading price-limit-lookahead 对照）。"""
    try:
        p = float(price)
        prev = float(prev_close)
    except (TypeError, ValueError):
        return None
    if pd.isna(p) or pd.isna(prev) or p <= 0 or prev <= 0:
        return None
    pct = _board_limit_pct(code)
    up = round(prev * (1 + pct), 2)
    dn = round(prev * (1 - pct), 2)
    if p >= up - 1e-9:
        return "up"
    if p <= dn + 1e-9:
        return "down"
    return None


def apply_filters(pool_codes, panel, idx, config, return_tags=False,
                  exclude=None, held=None):
    """
    三层漏斗过滤。
    return_tags: 若为True，返回 (codes_list, {code: is_overheated}) 元组
    exclude/held: 可选排除集合(2026-10-20 overlay钩子, 默认None=现状)。
    只排除"非持仓"的候选(=不新买), 已持仓不受影响(不强制卖出)。
    """
    ex = exclude or set()
    held = held or set()
    if idx < 65:
        codes = [c for c in pool_codes if not (c in ex and c not in held)]
        codes = codes[:min(len(codes), config.pool_size)]
        return (codes, {c: False for c in codes}) if return_tags else codes

    eligible = []
    tags = {}
    for code in pool_codes:
        if code in ex and code not in held:
            continue
        if code not in panel.columns:
            continue
        cl = panel[code]
        cur_val = cl.iloc[idx]
        if pd.isna(cur_val) or cur_val <= 0:
            continue

        hist = cl.iloc[:idx+1].dropna()
        if len(hist) < 60:
            continue

        cur_hist = hist.iloc[-1]

        # ── 过热检查 ──
        overheat = False; overheat_reasons = []
        if len(hist) >= 21:
            ret20 = (cur_hist / hist.iloc[-21] - 1) * 100
            if ret20 > config.max_20d_return:
                overheat = True; overheat_reasons.append(f'20日{ret20:.0f}%')
        cons_up = 0
        for j in range(len(hist)-1, max(0, len(hist)-16), -1):
            if hist.iloc[j] > hist.iloc[j-1]: cons_up += 1
            else: break
        if cons_up >= config.max_consec_up_days:
            overheat = True; overheat_reasons.append(f'连涨{cons_up}天')
        if len(hist) >= 6:
            ret5 = (cur_hist / hist.iloc[-6] - 1) * 100
            if ret5 > config.max_5d_return:
                overheat = True; overheat_reasons.append(f'5日{ret5:.0f}%')
        if len(hist) >= 22:
            # 严格口径(vol20_use_today=False): 只用T-1及以前, 排除调仓日当天收益的look-ahead可能
            rets = hist.pct_change()
            win = rets.iloc[-20:] if config.vol20_use_today else rets.iloc[-21:-1]
            vol20 = win.std() * 100
            if vol20 > config.max_vol20:
                overheat = True; overheat_reasons.append(f'波动{vol20:.0f}%')
        high20 = hist.iloc[-20:].max()
        dh = (cur_hist / high20 - 1) * 100

        if config.enable_entry_filter:
            if config.ma10_entry_mode == "near_ma10":
                ma10_val = hist.iloc[-10:].mean()
                dist_ma10 = abs(cur_hist / ma10_val - 1) * 100
                if dist_ma10 > config.ma10_tolerance:
                    overheat = True; overheat_reasons.append(f'离MA10{dist_ma10:.0f}%')
            else:
                if dh > -config.min_dist_from_high:
                    overheat = True; overheat_reasons.append(f'近高{dh:.0f}%')

        # Mode: eliminate vs reduce
        if config.overheat_mode == "eliminate" and overheat:
            continue

        eligible.append(code)
        tags[code] = overheat

    def _select(codes):
        if len(codes) >= config.pool_size:
            return codes[:config.pool_size]
        elif len(codes) > 0:
            return codes
        return pool_codes[:min(len(pool_codes), config.pool_size)]

    selected = _select(eligible)
    if return_tags:
        return selected, {c: tags.get(c, False) for c in selected}
    return selected


def run_backtest(panel, amount_panel, rebal_dates, config, index_close=None, open_panel=None, cash_asset_ret=None, pit_members=None, universe_members=None, exclude_map=None, force_exit_map=None):
    """
    主回测引擎。open_panel 可选(ma10_exit_delay=True 时用于次日开盘卖价)。
    cash_asset_ret: 现金资产的日收益序列(如国债ETF), 传入则现金部分按该资产计收益
    (2026-09-01 方向一: 熊市档现金升级为国债久期), 否则按 config.cash_yield。
    pit_members: {date_str: [codes]} — pool_style="pit800" 时池=该日PIT成员
    universe_members: {date_str: [codes]} — amount 池的选股宇宙限制
      (PIT-800 复刻实盘; None=全面板, 行为不变)
    force_exit_map: {date_str: set(codes)} — 质量卖出: 当日强制退出已持有的
      坏票, 并禁止当日新买 (默认 None=行为不变; 2026-11-13 质量 exit 研究)。
    (2026-09-08 T3: A0 重建为同引擎退化臂, 池语义与臂端同路径)。
    返回: (nav_series, metrics_dict)
    """
    all_dates = panel.index
    rebal_set = set(rebal_dates)
    if getattr(config, "exec_t1_open", False) and open_panel is None:
        raise ValueError("exec_t1_open=True 需要 open_panel（闸门五 fail-fast）")

    port_rets = pd.Series(0.0, index=all_dates)
    cur_weights = {}; entry_prices = {}
    days_below_ma10 = {}; trail_hwm = {}
    overheat_tags = {}  # code -> bool, updated on rebalance and persists across days
    cumul_nav = 1.0
    # 回撤熔断状态机 (halt_mode != "none" 时生效)
    halted = False
    halt_peak = 1.0
    halt_low = None
    halt_day_count = 0
    halt_triggers = []   # (date, nav, mode)
    # MA200 档位状态机 (抗噪机制: 降档即时/升档确认)
    TIER_POS = [0.30, 0.50, 0.70, 0.85, 1.00]
    TIER_LOW = [None, 0.95, 0.98, 1.02, 1.05]
    TIER_UP = [0.95, 0.98, 1.02, 1.05, None]
    tier_state = 4
    pending_tier = None
    pending_days = 0
    tier_switch_count = 0
    prev_pos_ratio = 1.0
    pending_exits = {}   # ma10_exit_delay / exec_t1_open: code -> 待卖权重
    pending_buys = {}    # exec_t1_open: code -> (w, 决策日收盘价)
    cooldown_until = {}  # ma10_reentry_cool: code -> 解冻日索引

    trade_count = 0; total_sells = 0; total_buys = 0
    force_exit_sells = 0  # quality exit 真正卖出的持仓数（不是坏票全集大小）
    exit_ma10_sells = 0.0    # MA10/止损退出的权重和(换手分解诊断用)
    rotation_sells = 0.0     # 调仓轮换卖出的权重和(2026-09-06 换手口径对齐)
    rebal_sells = 0.0        # 调仓轮换卖出的权重和
    tier_sells = 0.0         # 切档减仓的权重和(pos_ratio下降)
    rebal_events = []        # 诊断(2026-09-17 换手计数): 每次调仓的
                             # {date, tier, enter_w, exit_w}——纯记录不改行为
    total_commission_paid = 0.0  # track cumulative commission
    lot_skip_total = 0           # lot约束: 买不起一手被跳过的票次数
    limit_up_blocked = 0         # 涨跌停闸: 涨停买不进跳过的次数(F区P1)
    limit_down_blocked = 0       # 涨跌停闸: 跌停卖不出顺延的次数
    max_turnover_capped = 0      # live-signal MAX_TURNOVER=0.50 生效次数
    exposure_ts = []             # 敞口诊断: (date, 实际权重, 目标权重, nav)
    skip_ts = []                 # 敞口诊断: (date, 该调仓跳票数)
    # MA10重入冷却: code -> 冷却截止日索引(2026-09-02 修复: 原引用未定义
    # 的cooldown_until, 开启ma10_reentry_cool直接NameError且永无写入)
    cooldown_until = {}
    # 持仓区间诊断(红利税量化): code -> (进日, 进权重, 进价); 平仓时入holding_spans
    span_entry = {}
    holding_spans = []

    def _close_span(code, dstr):
        if config.diag_holding_spans and code in span_entry:
            ed, w, ep = span_entry.pop(code)
            holding_spans.append((code, ed, dstr, w, ep))

    def _limit_status(code, idx):
        return limit_status(panel, idx, code)

    max_single_track = []; top3_track = []

    for i, date in enumerate(all_dates):
        date_str = str(date.date())

        # ── Step 0a: 仓位计算。vol_target>0 → 目标波动率控仓(单参数范式);
        #             否则 MA200 五档状态机（每日更新；抗噪机制只作用于升档） ──
        if index_close is not None and i >= 200 and getattr(config, "vol_target", 0) > 0:
            try:
                hist = index_close[index_close.index <= date].dropna()
                if len(hist) >= 200:
                    rets = hist.pct_change().dropna()
                    if len(rets) >= config.vol_window:
                        ann_vol = float(rets.iloc[-config.vol_window:].std() * np.sqrt(252))
                        pr = config.vol_target / ann_vol if ann_vol > 0 else 1.0
                        pos_ratio_now = float(np.clip(pr, config.vol_floor_pos, 1.0))
            except Exception:
                pass
        elif index_close is not None and i >= 200:
            try:
                hist = index_close[index_close.index <= date].dropna()
                if len(hist) >= 200:
                    ens = getattr(config, "ma_ensemble", ())
                    if ens and len(hist) >= max(ens):
                        # 择时集成(2026-09-05): MA{150,200,250}组合喂五档,
                        # 不改档位结构改输入(广度扩张, 与摊平同源)
                        rs = [float(hist.iloc[-1] / hist.rolling(p).mean().iloc[-1])
                              for p in ens]
                        if getattr(config, "ma_ensemble_mode", "mean") == "vote":
                            import statistics as _st
                            def _tier(r):
                                if r >= 1.05: return 4
                                if r >= 1.02: return 3
                                if r >= 0.98: return 2
                                if r >= 0.95: return 1
                                return 0
                            # 三票取中位档, 直接给目标档(集成本身就是平滑,
                            # 绕过升档确认态机)
                            t = _st.median([_tier(r) for r in rs])
                            pos_ratio_now = TIER_POS[int(t)]
                            tier_state = int(t)
                            pending_tier, pending_days = None, 0
                            ratio = None
                        else:
                            ratio = float(np.mean(rs)) \
                                + getattr(config, "ma200_thresh_shift", 0.0)
                    else:
                        ratio = float(hist.iloc[-1] / hist.rolling(200).mean().iloc[-1]) \
                                + getattr(config, "ma200_thresh_shift", 0.0)
                    sm = getattr(config, "ma200_smooth_days", 0)
                    if ratio is not None and sm > 1:
                        rs = (hist / hist.rolling(200).mean()).dropna()
                        if len(rs) >= sm:
                            ratio = float(rs.rolling(sm).mean().iloc[-1]) + getattr(config, "ma200_thresh_shift", 0.0)
                    hyst = getattr(config, "ma200_hysteresis", 0.0)
                    conf = getattr(config, "ma200_confirm_days", 0)
                    def tier_of(r):
                        if r >= 1.05: return 4
                        if r >= 1.02: return 3
                        if r >= 0.98: return 2
                        if r >= 0.95: return 1
                        return 0
                    # 降档: 即时生效（避损快）
                    if ratio is not None and TIER_LOW[tier_state] is not None and ratio < TIER_LOW[tier_state]:
                        new_t = tier_of(ratio)
                        if new_t < tier_state:
                            tier_switch_count += 1
                            tier_state = new_t
                            pending_tier, pending_days = None, 0
                    # 升档: 需确认（追涨慢）
                    if ratio is not None and TIER_UP[tier_state] is not None and ratio >= TIER_UP[tier_state] + hyst:
                        new_t = tier_of(ratio)
                        if new_t > tier_state:
                            if conf <= 1:
                                tier_switch_count += 1
                                tier_state = new_t
                                pending_tier, pending_days = None, 0
                            else:
                                if pending_tier == new_t:
                                    pending_days += 1
                                    if pending_days >= conf:
                                        tier_switch_count += 1
                                        tier_state = new_t
                                        pending_tier, pending_days = None, 0
                                else:
                                    pending_tier, pending_days = new_t, 1
            except Exception:
                pass

        if getattr(config, "vol_target", 0) <= 0:
            pos_ratio_now = TIER_POS[tier_state]

        # ── Step 0: 回撤熔断检查 ──
        if getattr(config, "halt_mode", "none") != "none" and not halted:
            if cumul_nav / halt_peak - 1 <= -config.halt_dd_limit:
                halted = True
                halt_low = cumul_nav
                halt_day_count = 0
                halt_triggers.append((str(date.date()), round(cumul_nav, 4), config.halt_mode))
                if config.halt_mode == "A" and cur_weights:
                    wsum = sum(cur_weights.values())
                    if getattr(config, "exec_t1_open", False):
                        for _c, _w in list(cur_weights.items()):
                            pending_exits[_c] = _w   # 次日开盘全清
                    else:
                        port_rets.iloc[i] -= wsum * config.commission
                        for _c in list(cur_weights.keys()):
                            _close_span(_c, str(date.date()))
                        cur_weights = {}; entry_prices = {}; days_below_ma10 = {}
                        trail_hwm = {}; overheat_tags = {}
                elif config.halt_mode == "C" and cur_weights:
                    wsum = sum(cur_weights.values())
                    if wsum > 0.30:
                        scale = 0.30 / wsum
                        if getattr(config, "exec_t1_open", False):
                            for _c, _w in list(cur_weights.items()):
                                pending_exits[_c] = pending_exits.get(_c, 0) \
                                    + _w * (1 - scale)
                        else:
                            port_rets.iloc[i] -= wsum * (1 - scale) * config.commission
                            cur_weights = {c: w * scale for c, w in cur_weights.items()}

        # ── Step 0c (exec_t1_open, 2026-09-16): 昨日决策的买入于今日
        #    开盘成交——权重今日才入, MTM 将计 w×(今收/昨收-1), 实际应
        #    w×(今收/今开-1), 修正 -w×(今开/昨收-1) + 今日佣金 ──
        if pending_buys and i > 0:
            for code in list(pending_buys):
                w = pending_buys.pop(code)
                o_t = open_panel.iloc[i].get(code)
                pp = panel.iloc[i - 1].get(code)
                if not (w > 0 and o_t and pp and not pd.isna(o_t)
                        and not pd.isna(pp) and pp > 0):
                    continue
                if config.limit_gate and limit_status_at_price(
                        code, float(o_t), float(pp)) == "up":
                    limit_up_blocked += 1
                    continue
                cur_weights[code] = cur_weights.get(code, 0.0) + w
                entry_prices[code] = float(o_t)
                port_rets.iloc[i] -= w * (float(o_t) / pp - 1.0) \
                    + w * config.commission
                total_commission_paid += w * config.commission
                total_buys += 1; trade_count += 1

        # ── Step 1: Mark-to-market ──
        if cur_weights and i > 0:
            ret = 0.0
            for code, w in cur_weights.items():
                pp = panel.iloc[i-1].get(code)
                cp = panel.iloc[i].get(code)
                if pp and cp and not pd.isna(pp) and not pd.isna(cp) and pp > 0:
                    ret += w * (cp/pp - 1)
            port_rets.iloc[i] += ret

        # ── Step 1b: 延迟次日开盘卖的处理(2026-09-02 修复: 原在MTM之前执行,
        #   持仓已被弹出→当日MTM漏计该票, 修正项 -w*(c/o-1) 从0基扣减,
        #   净贡献=-(盘中涨跌) 符号翻转; 移到MTM后, MTM计入昨收→今收,
        #   再扣回今开→今收段 → 净贡献=+w*(今开/昨收-1), 开盘卖语义正确 ──
        # 2026-09-16 exec_t1_open 泛化: pending_exits[code]=待卖权重(支持
        #   部分卖: TP/tier 减仓), 开盘成交后权重扣减或移除 ──
        if pending_exits and i > 0:
            for code, sell_w in list(pending_exits.items()):
                w = cur_weights.get(code, 0)
                if w <= 0 or sell_w <= 0:
                    del pending_exits[code]
                    continue
                sold = min(w, sell_w)
                if open_panel is not None:
                    o_t = open_panel.iloc[i].get(code)
                    c_t = panel.iloc[i].get(code)
                    pp = panel.iloc[i - 1].get(code)
                    # 开盘卖净贡献 = MTM(昨收→今收) − (今收−今开)/昨收
                    # = w×(今开/昨收−1) 精确成立
                    if (o_t and c_t and pp and not pd.isna(o_t)
                            and not pd.isna(c_t) and not pd.isna(pp) and pp > 0):
                        if config.limit_gate and limit_status_at_price(
                                code, float(o_t), float(pp)) == "down":
                            # 次日开盘跌停封死：禁卖，保留 pending_exits 次日重试
                            limit_down_blocked += 1
                            continue
                        port_rets.iloc[i] -= sold * (c_t - o_t) / pp
                total_commission_paid += sold * config.commission
                port_rets.iloc[i] -= sold * config.commission
                if w - sold <= 0.001:
                    cur_weights.pop(code, None)
                    entry_prices.pop(code, None); days_below_ma10.pop(code, None)
                    trail_hwm.pop(code, None)
                    _close_span(code, str(date.date()))
                    trade_count += 1; total_sells += 1
                else:
                    cur_weights[code] = w - sold
                del pending_exits[code]

        # ── Step 2: Stops & exits (daily check) ──
        if cur_weights and i >= 10 and config.enable_stops:
            exits = []
            for code in list(cur_weights.keys()):
                col = panel[code] if code in panel.columns else None
                if col is None: continue
                cp = panel.iloc[i].get(code)
                if pd.isna(cp) or cp <= 0: continue
                ep = entry_prices.get(code, cp)
                if ep <= 0: ep = cp

                # Tighten stops for overheated stocks
                stop_tighten = config.overheat_stop_tighten if overheat_tags.get(code, False) else 1.0
                abs_stop = config.absolute_stop * stop_tighten
                trail_stop = config.trailing_stop * stop_tighten

                # 涨跌停闸(2026-09-29): 跌停日禁卖——止损/MA10 触发顺延持有,
                # 次日条件仍在再触发(实盘跌停卖不出的同构)
                # exec_t1_open 的成交在次日开盘，禁卖留到 Step 1b 按开盘价判。
                if config.limit_gate and not getattr(config, "exec_t1_open", False) \
                        and _limit_status(code, i) == "down":
                    limit_down_blocked += 1
                    continue

                # Absolute stop
                if config.enable_absolute_stop and cp/ep - 1 <= abs_stop:
                    exits.append(code); continue

                # Trailing stop
                if config.enable_trailing_stop:
                    if code not in trail_hwm or cp > trail_hwm[code]:
                        trail_hwm[code] = cp
                    th = trail_hwm.get(code, cp)
                    if th > 0 and cp/th - 1 <= trail_stop:
                        exits.append(code); continue

                # MA10 exit
                if config.enable_ma10_exit:
                    hist_ma = col.iloc[max(0,i-11):i+1].dropna()
                    if len(hist_ma) >= 5:
                        ma10 = hist_ma.mean()
                        if cp < ma10:
                            days_below_ma10[code] = days_below_ma10.get(code, 0) + 1
                        else:
                            days_below_ma10[code] = 0
                        if days_below_ma10.get(code, 0) >= config.ma_exit_days:
                            exits.append(code)

            for code in set(exits):
                w = cur_weights.pop(code, 0)
                cool = getattr(config, "ma10_reentry_cool", 0)
                if cool > 0:
                    cooldown_until[code] = i + cool   # 重入冷却: N日内不买回
                if getattr(config, "ma10_exit_delay", False) or \
                        getattr(config, "exec_t1_open", False):
                    # 延迟次日开盘卖: 当日不卖出, 次日开盘价成交(开盘/昨收近似次日gap)
                    pending_exits[code] = w
                    # 权重暂缓移除, 次日处理
                    cur_weights[code] = w
                    days_below_ma10[code] = days_below_ma10.get(code, 0)
                    exit_ma10_sells += w
                    continue
                total_commission_paid += w * config.commission
                port_rets.iloc[i] -= w * config.commission
                entry_prices.pop(code, None); days_below_ma10.pop(code, None)
                trail_hwm.pop(code, None)
                _close_span(code, str(date.date()))
                exit_ma10_sells += w
                trade_count += 1; total_sells += 1

        # ── Step 3: Take profit (partial sells) ──
        if cur_weights and i > 0 and config.enable_stops and config.enable_take_profit:
            sells = []
            for code in list(cur_weights.keys()):
                ep = entry_prices.get(code)
                if not ep or ep <= 0: continue
                cp = panel.iloc[i].get(code)
                if pd.isna(cp): continue
                pnl = cp/ep - 1

                if pnl >= config.take_profit_2 and cur_weights.get(code, 0) > 0:
                    reduce_w = cur_weights[code] * 0.33
                    sells.append((code, reduce_w))
                elif pnl >= config.take_profit_1 and cur_weights.get(code, 0) > 0:
                    reduce_w = cur_weights[code] * 0.33
                    sells.append((code, reduce_w))

            for code, reduce_w in sells:
                if getattr(config, "exec_t1_open", False):
                    # 次日开盘卖: 权重暂留, Step 1b 次日按 open 成交扣佣金
                    pending_exits[code] = pending_exits.get(code, 0) + reduce_w
                    continue
                cur_weights[code] = cur_weights.get(code, 0) - reduce_w
                if cur_weights[code] <= 0.001:
                    cur_weights.pop(code)
                    entry_prices.pop(code, None)
                total_commission_paid += reduce_w * config.commission
                port_rets.iloc[i] -= reduce_w * config.commission
                trade_count += 1; total_sells += 1

        # ── Step 4: Rebalance ──
        if date_str in rebal_set and i >= config.min_bars and not halted:
            old_w = dict(cur_weights)
            rb_enter, rb_exit = 0.0, 0.0
            pos_ratio = pos_ratio_now if index_close is not None else 1.0
            # timing_scale: MA200择时强度系数(<1=熊市降仓更狠), clamp到1
            if pos_ratio < 1.0:
                pos_ratio = min(1.0, pos_ratio * getattr(config, "timing_scale", 1.0))

            if pos_ratio <= 0.3:
                # 清仓同样计显性卖出成本(切档显性化)
                if cur_weights:
                    wsum = sum(cur_weights.values())
                    total_commission_paid += wsum * config.commission
                    port_rets.iloc[i] -= wsum * config.commission
                    tier_sells += wsum
                    rb_exit = wsum
                    for _c in list(cur_weights.keys()):
                        _close_span(_c, str(date.date()))
                cur_weights = {}; entry_prices = {}; days_below_ma10 = {}
                trail_hwm = {}; overheat_tags = {}
                prev_pos_ratio = pos_ratio
            else:
                amt_avg = amount_panel.iloc[max(0,i-20):i].mean().dropna()
                # 2026-09-20 PIT升级: universe_members={date:[codes]} 时
                # amount 池只在宇宙内排名(复刻实盘=信号链在CSI800内选股)
                if universe_members is not None:
                    uni = universe_members.get(date_str)
                    if uni is not None:
                        amt_avg = amt_avg[amt_avg.index.isin(uni)]
                if getattr(config, "pool_style", "amount") == "pit800":
                    # T3 (2026-09-08): A0退化臂池=PIT成员全800(∩面板),
                    # 等权由 new_w 逻辑自然产生; 与臂端同过滤/同lot/同成本
                    pool = [c for c in (pit_members or {}).get(date_str, [])
                            if c in panel.columns]
                elif getattr(config, "pool_style", "amount") == "momentum":
                    # 评审P1-4: 成交额排名=拥挤度因子。流动性池内按动量排序,
                    # 保留流动性前提的同时选"真正在涨"的票而非"最热"的票。
                    # mom_skip_days>0: 12-1逻辑, 跳过最近N日规避短期反转污染
                    liq = amt_avg.nlargest(config.liquidity_pool).index.tolist()
                    skip = getattr(config, "mom_skip_days", 0)
                    px_end = panel.ffill().iloc[max(0, i - skip)]
                    px_start = panel.ffill().iloc[max(0, i - skip - config.mom_window)]
                    mom = ((px_end / px_start) - 1).reindex(liq).dropna()
                    pool = mom.nlargest(config.pool_size * 2).index.tolist()
                else:
                    pool = amt_avg.nlargest(config.pool_size * 2).index.tolist()
                if getattr(config, "pool_style", "amount") == "lowvol":
                    # 2026-09-05 IC立项V2: 成交额2N内按vol20升序取N
                    # (T-1严格: 21根bar止于i-1 = 20个日收益)
                    vols = {}
                    for c in pool:
                        rr = panel[c].iloc[max(0, i-21):i].pct_change().dropna()
                        if len(rr) >= 10:
                            vols[c] = float(rr.iloc[-20:].std() * np.sqrt(252))
                    pool = sorted(vols, key=vols.get)[:config.pool_size]
                # 重入冷却: MA10退出的票N日内不买回
                if getattr(config, "ma10_reentry_cool", 0) > 0 and i >= config.min_bars:
                    pool = [c for c in pool if cooldown_until.get(c, -1) <= i]
                old_set = set(cur_weights.keys())
                exclude = set(exclude_map.get(date_str, set())) if exclude_map else set()
                force_bad = set(force_exit_map.get(date_str, set())) if force_exit_map else set()
                if force_bad:
                    exclude |= force_bad
                exclude = exclude or None
                selected, sel_tags = apply_filters(
                    pool, panel, i, config, return_tags=True,
                    exclude=exclude, held=(set() if force_bad else old_set))
                n = min(len(selected), config.pool_size)
                # rank buffer: 旧持仓排名在池子规模×mult 以内者保留(进N出N×mult)
                # 2026-09-02 修复: old_set原先在此块之后定义, 开启即NameError
                rbm = getattr(config, "rank_buffer_mult", 1.0)
                if rbm > 1.0 and i >= config.min_bars:
                    exit_rank = int(config.pool_size * rbm)
                    keep_old = [c for c in pool[:exit_rank] if c in old_set and c not in selected and c not in force_bad]
                    for c in keep_old:
                        if c in panel.columns:
                            selected.append(c)
                            sel_tags[c] = False
                    n = len(selected)
                if n == 0: continue

                # Update overheat tags for the new portfolio
                overheat_tags = {c: sel_tags.get(c, False) for c in selected[:n]}

                new_set = set(selected[:n])

                # 涨跌停闸(2026-09-29): 跌停日轮出券禁卖——顺延持有
                # (并入new_set走保留路径, 下一调仓日不在名单再卖)
                # exec_t1_open 的组合调仓在次日开盘执行，禁卖留到 Step 1b。
                if config.limit_gate and not getattr(config, "exec_t1_open", False):
                    for c in old_set - new_set:
                        if _limit_status(c, i) == "down":
                            limit_down_blocked += 1
                            new_set.add(c)

                # live-signal MAX_TURNOVER 对齐(2026-11-09): 实盘
                # daily_signal_a_v2 在 (买+卖)/(2*N) > 0.50 时只替换
                # 最差的 max_replace 只，保留其余旧持仓。None=关闭。
                live_buy_list = None
                max_turn = getattr(config, "max_turnover", None)
                if max_turn is not None and n:
                    _buys = [c for c in selected[:n] if c not in old_set]
                    _sells = [c for c in old_set if c not in new_set]
                    _turn = (len(_buys) + len(_sells)) / (2.0 * config.pool_size)
                    if _turn > max_turn:
                        max_replace = max(0, int(config.pool_size * max_turn))
                        old_to_replace = [c for c in cur_weights
                                          if c not in new_set]
                        sell_cap = set(old_to_replace[:max_replace])
                        keep_old = {c for c in (old_set - sell_cap) if c not in force_bad}
                        buy_cap = [c for c in selected[:n]
                                   if c not in keep_old][:max_replace]
                        new_set = set((list(keep_old) + buy_cap)[:config.pool_size])
                        live_buy_list = buy_cap
                        max_turnover_capped += 1

                if force_bad:
                    new_set = {c for c in new_set if c not in force_bad}
                # Keep existing weights for stocks that stay, cap at max_single
                new_w = {}
                # 切档显性化(2026-08-31): 换档降仓必须真卖并付佣金——
                # 回测乘系数零成本与实盘分叉, 此前成本被系统性低估
                tier_reduce = max(0.0, prev_pos_ratio - pos_ratio)
                if getattr(config, "equal_rebalance", False):
                    # live-signal 等权: selected 全部 1/N（不是旧权重漂移）
                    if not new_set:
                        continue
                    w_eq = pos_ratio / len(new_set)
                    new_w = {c: w_eq for c in new_set}
                    new_only = []
                    remaining_cash = 0.0
                else:
                    for c in old_set & new_set:
                        w = cur_weights[c] * pos_ratio
                        if w > config.max_single:
                            w = config.max_single
                        if tier_reduce > 0:
                            sell_w = cur_weights[c] * (tier_reduce / prev_pos_ratio) if prev_pos_ratio > 0 else 0.0
                            if not getattr(config, "exec_t1_open", False):
                                total_commission_paid += sell_w * config.commission
                                port_rets.iloc[i] -= sell_w * config.commission
                            tier_sells += sell_w
                        new_w[c] = w

                    # Remaining cash = pos_ratio - old_weights + excess from capping
                    remaining_cash = pos_ratio - sum(new_w.values())
                    new_only = (live_buy_list if live_buy_list is not None
                                else [c for c in selected[:n] if c not in old_set])
                    # 涨跌停闸(2026-09-29): 涨停日禁买——跳过不重归一
                    # (与lot跳过同语义: 现金拖累, 实盘涨停买不进同构)
                    # exec_t1_open 在次日开盘成交，禁买留到 Step 0c 按开盘价判。
                    if config.limit_gate and not getattr(config, "exec_t1_open", False):
                        _no = []
                        for c in new_only:
                            if _limit_status(c, i) == "up":
                                limit_up_blocked += 1
                                continue
                            _no.append(c)
                        new_only = _no
                    if new_only and remaining_cash > 0.01:
                        w_per_base = min(config.max_position_pct,
                                         remaining_cash / len(new_only))
                        for c in new_only:
                            w = w_per_base
                            # 过热股仓位打折
                            if config.overheat_mode == "reduce" and overheat_tags.get(c, False):
                                w *= config.overheat_position_ratio
                            new_w[c] = w

                # 逆波动率加权(2026-09-05 IC立项V1): 保持总权重=档位,
                # 内部按1/vol20重分配(T-1严格); 单票上限由lot/max_position_pct兜底。
                # 2026-09-13晚用户裁定两处硬化(方法锁§7修订, 仅inv_vol分支,
                # 无现网臂使用此分支):
                #   ① vol下限 0.5%→5%(年化)——A股个股年化<5%基本不存在,
                #      0.5%是未经检验的常数(与5.7pp同型);
                #   ② 权重上限 3×等权——断裂日NaN被跳过→有效样本减少→vol低估
                #      →权重放大, "数据质量最差的票拿最大权重"必须封死。
                # 样本不足(<10)的票无vol条目——fallback=当日横截面vol中位数
                # 对应因子(中性, 2026-09-16 patch重上: 常数1.0=静默减配到
                # 典型权重30%, "fallback普及度随时间变化"会混进 D2−基准
                # 差分; 分母纳入缺失票, 修掉权重之和超 w_sum 的重叠)
                if getattr(config, "weight_scheme", "equal") == "inv_vol" and new_w:
                    vols, vs = {}, []
                    for c in new_w:
                        rr = panel[c].iloc[max(0, i-21):i].pct_change().dropna()
                        if len(rr) >= 10:
                            v = float(rr.iloc[-20:].std() * np.sqrt(252))
                            vols[c] = min(1.0 / max(v, 0.05), 3.0)
                            vs.append(v)
                    if vols:
                        med_v = float(np.median(vs)) if vs else 0.05
                        fb = min(1.0 / max(med_v, 0.05), 3.0)
                        factors = {c: vols.get(c, fb) for c in new_w}
                        tot = sum(factors.values())
                        w_sum = sum(new_w.values())
                        new_w = {c: (factors[c] / tot) * w_sum for c in new_w}

                # lot约束: 按实盘floor-to-lot语义落地(2026-09-01)
                # 买不起一手(688板200股)的票跳过, 释放资金不重归一=现金拖累,
                # 与execution/trader.py的target_shares计算一致
                if config.lot_size > 0 and new_w:
                    cap_value = cumul_nav * config.initial_capital
                    cp_lot = panel.ffill().iloc[i]
                    skips_here = 0
                    for c in list(new_w.keys()):
                        px = cp_lot.get(c)
                        if not px or pd.isna(px) or px <= 0:
                            del new_w[c]
                            continue
                        lotsize = 200 if str(c).startswith(("688", "689")) else config.lot_size
                        shares = int((cap_value * new_w[c] / px) // lotsize) * lotsize
                        if shares <= 0:
                            lot_skip_total += 1
                            skips_here += 1
                            del new_w[c]
                        else:
                            new_w[c] = shares * px / cap_value
                    if config.diag_exposure and skips_here:
                        skip_ts.append((date_str, skips_here))

                # Calculate turnover & commission
                enter_w = sum(new_w.get(c, 0) for c in set(new_w) - old_set)
                exit_w = sum(cur_weights.get(c, 0) for c in old_set - set(new_w))
                rebal_sells += exit_w
                rb_enter += enter_w
                rb_exit += exit_w
                if not getattr(config, "exec_t1_open", False):
                    rebal_cost = (enter_w + exit_w) / 2 * config.commission * 2
                    total_commission_paid += rebal_cost
                    port_rets.iloc[i] -= rebal_cost

                # Update entry prices for new stocks (t1 模式推迟到开盘成交时)
                cp_s = panel.ffill().iloc[i]
                for c in set(new_w) - old_set:
                    if getattr(config, "exec_t1_open", False):
                        continue
                    ep = cp_s.get(c)
                    if ep and not pd.isna(ep):
                        entry_prices[c] = float(ep)
                        if config.diag_holding_spans:
                            span_entry[c] = (str(date.date()),
                                             new_w.get(c, 0.0), float(ep))
                        total_buys += 1; trade_count += 1
                # Remove tracking for sold stocks
                for c in old_set - set(new_w.keys()):
                    if force_bad and c in force_bad:
                        force_exit_sells += 1
                    entry_prices.pop(c, None); days_below_ma10.pop(c, None)
                    trail_hwm.pop(c, None)   # 2026-09-02: 重买票不得继承旧高水位
                    rotation_sells += cur_weights.get(c, 0.0)
                    _close_span(c, str(date.date()))
                    total_sells += 1; trade_count += 1

                cur_weights = new_w
                # exec_t1_open: 卖出权重暂留至次日开盘(Step 1b 成交),
                # 买入权重次日才入(Step 0c 开盘成交+修正) —— 2026-09-16
                if getattr(config, "exec_t1_open", False):
                    for c in old_set:
                        sell = old_w.get(c, 0.0) - new_w.get(c, 0.0)
                        if sell > 0.001:
                            pending_exits[c] = pending_exits.get(c, 0) + sell
                            cur_weights[c] = old_w.get(c, 0.0)
                    for c in set(new_w) - old_set:
                        pending_buys[c] = new_w.get(c, 0.0)
                        cur_weights.pop(c, None)
                prev_pos_ratio = pos_ratio
                # Track concentration
                if cur_weights:
                    wvals = sorted(cur_weights.values(), reverse=True)
                    max_single_track.append(wvals[0] if wvals else 0)
                    top3_track.append(sum(wvals[:3]) if len(wvals)>=3 else sum(wvals))
            rebal_events.append({"date": date_str,
                                 "tier": round(float(pos_ratio), 3),
                                 "enter_w": round(float(rb_enter), 4),
                                 "exit_w": round(float(rb_exit), 4)})

        # ── Step 5: Cash yield ──
        cash_r = max(0, 1.0 - sum(cur_weights.values())) if cur_weights else 1.0
        if cash_asset_ret is not None:
            port_rets.iloc[i] += cash_r * float(cash_asset_ret.iloc[i])
        else:
            port_rets.iloc[i] += cash_r * config.cash_yield / 252

        # ── Step 5.5: 做T增厚 (期望值模型, 全市场回测验证+26%/年) ──
        if getattr(config, 'enable_t0', False) and cur_weights and i >= 10:
            daily_t0 = sum(w * config.t0_annual_enhancement / 252
                          for w in cur_weights.values())
            port_rets.iloc[i] += daily_t0

        cumul_nav *= (1 + port_rets.iloc[i])

        # 敞口诊断: 每日实际持仓权重 vs 目标档位权重 (lot约束归因用)
        if config.diag_exposure:
            target = pos_ratio_now if index_close is not None else 1.0
            exposure_ts.append((date_str, sum(cur_weights.values()),
                                target, cumul_nav))

        # 熔断恢复判定
        if halted:
            halt_day_count += 1
            halt_low = min(halt_low, cumul_nav)
            if halt_day_count >= config.halt_recover_min_days and \
               cumul_nav >= halt_low * (1 + config.halt_recover_rebound):
                halted = False
                halt_peak = cumul_nav
        else:
            halt_peak = max(halt_peak, cumul_nav)

    nav = (1 + port_rets).cumprod()
    # ── Diagnostics ──
    max_single_seen = max(max_single_track) if max_single_track else 0.0
    top3_avg = np.mean(top3_track) if top3_track else 0.0

    # Annualized cost drag
    n_days = (all_dates[-1] - all_dates[0]).days
    ann_factor = 365 / max(n_days, 1)
    annual_cost_drag = total_commission_paid * ann_factor

    return nav, {
        "trades": trade_count, "buys": total_buys, "sells": total_sells,
        "force_exit_sells": force_exit_sells,
        "total_commission": total_commission_paid,
        "annual_cost_drag": annual_cost_drag,
        "lot_skips": lot_skip_total,
        "limit_up_blocked": limit_up_blocked,
        "limit_down_blocked": limit_down_blocked,
        "max_turnover_capped": max_turnover_capped,
        "exposure_ts": exposure_ts, "skip_ts": skip_ts,
        "holding_spans": holding_spans,
        "max_single_weight": max_single_seen,
        "top3_concentration": top3_avg,
        "halt_triggers": halt_triggers,
        "tier_switch_count": tier_switch_count,
        "exit_ma10_sells": round(exit_ma10_sells, 4),
        "rotation_sells": round(rotation_sells, 4),
        "rebal_sells": round(rebal_sells, 4),
        "tier_sells": round(tier_sells, 4),
        "rebal_events": rebal_events,
    }


def calc_metrics(nav_series, label="", rfr: float = 0.0):
    """计算年化收益、夏普、最大回撤等。

    rfr=无风险利率(年化)。2026-10-10 口径统一: 默认 0.0(无 RFR, 与定稿
    A3 0.39 / CB 链 1.38 系列 / 判据 σ 检验同口径); 旧默认 0.02 是历史
    遗留(当时唯一减 RFR 的产出点, 曾造成 0.39 vs 0.22 双口径并存)。
    差分类判读不受影响(RFR 在差里抵消)。"""
    n = len(nav_series)
    if n < 2:
        return {"年化收益率": "0.00%", "夏普比率": "0.00", "最大回撤": "0.00%", "年化波动率": "0.00%", "胜率": "0.00%"}

    # Total return
    total_ret = nav_series.iloc[-1] / nav_series.iloc[0] - 1
    days = (nav_series.index[-1] - nav_series.index[0]).days
    ann_ret = (1 + total_ret) ** (365 / max(days, 1)) - 1

    # Daily returns
    daily_r = nav_series.pct_change().dropna()

    # Sharpe (无 RFR 口径, 2026-10-10 统一; 需要旧口径显式传 rfr=0.02)
    if daily_r.std() > 0:
        sharpe = (daily_r.mean() * 252 - rfr) / (daily_r.std() * np.sqrt(252))
    else:
        sharpe = 0.0

    # Max drawdown
    cummax = nav_series.cummax()
    max_dd = (nav_series / cummax - 1).min()

    # Annualized volatility
    ann_vol = daily_r.std() * np.sqrt(252)

    # Win rate (2026-09-02 修复: 原"月胜率"实际是日胜率, 标签误导;
    # 改为真实月胜率: 月度收益>0的月份占比, 月数<3时回退日胜率)
    monthly_r = (1 + daily_r).resample("ME").prod() - 1
    monthly_r = monthly_r[monthly_r.notna()]
    if len(monthly_r) >= 3:
        win_rate = (monthly_r > 0).mean()
    else:
        win_rate = (daily_r > 0).mean()

    # Calmar
    calmar = ann_ret / abs(max_dd) if max_dd != 0 else 0

    # Sortino ratio (downside deviation only)
    downside = daily_r[daily_r < 0]
    if len(downside) > 0 and downside.std() > 0:
        sortino = (daily_r.mean() * 252 - 0.02) / (downside.std() * np.sqrt(252))
    else:
        sortino = 0.0

    # Max drawdown duration (longest consecutive days below previous peak)
    dd_duration = 0
    current_dd_days = 0
    cummax_series = nav_series.cummax()
    for i in range(len(nav_series)):
        if nav_series.iloc[i] < cummax_series.iloc[i]:
            current_dd_days += 1
            dd_duration = max(dd_duration, current_dd_days)
        else:
            current_dd_days = 0

    return {
        "年化收益率": f"{ann_ret*100:.2f}%",
        "夏普比率": f"{sharpe:.2f}",
        "索提诺比率": f"{sortino:.2f}",
        "最大回撤": f"{max_dd*100:.2f}%",
        "最大回撤持续": f"{dd_duration}天",
        "年化波动率": f"{ann_vol*100:.2f}%",
        "月胜率": f"{win_rate*100:.1f}%",
        "Calmar": f"{calmar:.2f}",
        "年化_float": ann_ret,
        "夏普_float": sharpe,
        "索提诺_float": sortino,
        "回撤_float": max_dd,
        "回撤持续_float": dd_duration,
        "波动_float": ann_vol,
        "胜率_float": win_rate,
    }


def make_rebal_dates(calendar, freq="biweekly"):
    """生成调仓日期列表: weekly=每周五, biweekly=实盘双周语义, monthly=每月最后交易日。

    2026-10-19 日程统一(三原则裁定 b): biweekly 委托
    scripts/rebalance_schedule.biweekly_dates(月中 n//2−1 + 月末倒数第二,
    与实盘 is_rebalance_day 同一实现)。此前是字面 15 日 + 自然月末,
    与实盘不同构(第三处实现)。
    """
    dates = pd.to_datetime(calendar)
    if freq == "weekly":
        return sorted([str(d.date()) for d in dates if d.weekday() == 4])
    elif freq == "biweekly":
        from rebalance_schedule import biweekly_dates
        return biweekly_dates([str(d.date()) for d in dates])
    elif freq == "monthly":
        # 每月最后一个交易日
        result = []
        for ym in set((d.year, d.month) for d in dates):
            month_dates = [d for d in dates if d.year == ym[0] and d.month == ym[1]]
            if month_dates:
                result.append(str(month_dates[-1].date()))
        return sorted(result)
    else:
        # 默认双周(与 biweekly 同语义, 2026-10-19 统一来源)
        from rebalance_schedule import biweekly_dates
        return biweekly_dates([str(d.date()) for d in dates])
