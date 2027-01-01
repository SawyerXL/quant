"""
每日数据更新脚本。
Linux 服务器 cron 配置：
  0 17 * * 1-5 cd /root/quant && /root/quant/.venv/bin/python scripts/daily_data_update.py
（周一至周五 17:00，收盘后1.5小时确保数据稳定）

更新频率：
  每日   - 全市场日线增量、交易日历
  每周一 - stock_info_full（行业/ST/上市日期）、CSI 800/1000 成分股
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import akshare as ak
import pandas as pd
from datetime import date, timedelta
from loguru import logger
from data.source import get_source
from data.storage import save_daily, save_meta, load_meta, load_daily
from data.source.base import DAILY_UNIT_CONTRACT
from data.cleaner import validate_data_completeness
from monitoring.alerts import send_alert

logger.add("logs/data_update_{time:YYYY-MM-DD}.log", rotation="1 day", retention="365 days")


def _update_stock_meta_full():
    """
    每周一更新 stock_info_full（行业分类/ST状态/上市日期）及 CSI 成分股。
    耗时约 2-3 分钟，不影响当日日线更新。
    """
    logger.info("── 周更：stock_info_full + CSI 成分股 ──")

    # 全A股列表（code + name）
    base = ak.stock_info_a_code_name()
    if base.empty:
        logger.warning("获取全A股列表失败，跳过周更")
        return

    # ST 状态（从名称判断）
    base["is_st"] = base["name"].str.contains(r"ST|\*ST|退市", na=False, regex=True)

    # 申万一级行业映射
    try:
        industries = ak.sw_index_first_info()
        code_to_ind = {}
        for _, row in industries.iterrows():
            ind_code = row["行业代码"].replace(".SI", "")
            ind_name = row["行业名称"]
            try:
                cons = ak.index_stock_cons(symbol=ind_code)
                for c in cons["品种代码"].tolist():
                    code_to_ind[str(c).zfill(6)] = ind_name
            except Exception:
                pass
        base["industry_l1"] = base["code"].map(code_to_ind).fillna("其他")
        logger.info(f"行业映射: {base['industry_l1'].notna().sum()} 只")
    except Exception as e:
        logger.warning(f"行业映射获取失败: {e}，保留上次数据")
        old = load_meta("stock_info_full")
        if not old.empty and "industry_l1" in old.columns:
            base = base.merge(old[["code", "industry_l1"]], on="code", how="left")
            base["industry_l1"] = base["industry_l1"].fillna("其他")
        else:
            base["industry_l1"] = "其他"

    # 上市日期（从本地日线推断，只补新股）
    old_full = load_meta("stock_info_full")
    if not old_full.empty and "list_date" in old_full.columns:
        base = base.merge(old_full[["code", "list_date"]], on="code", how="left")
    else:
        base["list_date"] = None

    import pandas as pd
    base["list_date"] = pd.to_datetime(base["list_date"], errors="coerce")
    save_meta("stock_info_full", base)
    logger.info(f"stock_info_full 更新完成: {len(base)} 只，ST={base['is_st'].sum()} 只")

    # CSI 800 / CSI 1000 成分股
    for symbol, name in [("000906", "csi800"), ("000852", "csi1000")]:
        try:
            import pandas as pd
            df = ak.index_stock_cons_weight_csindex(symbol=symbol)
            df = df.rename(columns={"成分券代码": "code", "成分券名称": "name",
                                     "权重": "weight", "日期": "date"})
            df = df[["code", "name", "weight", "date"]]
            save_meta(name, df)
            logger.info(f"{name} 更新: {len(df)} 只")
        except Exception as e:
            logger.warning(f"{name} 更新失败: {e}")


# 这4个代码既是指数也是个股(000001=上证指数/平安银行)。用个股源拉会得到个股价格
# 覆盖掉指数点位 —— 2026-08-25 手工补数时踩过一次，上证指数变成了11.59元。
# 任何遍历全市场的循环都必须排除它们，指数走 _update_index_daily 的独立通道。
# 2026-09-06 上移到 data.storage 单一来源(save_daily 价格断言也要用)
from data.storage import INDEX_CODES
INDEX_SYMBOLS = [
    # 2026-09-09 normalize修复: 指数存储键改 SH 前缀命名空间(SH000001),
    # 与个股裸键(000001=平安银行)物理隔离——000001 段既是上证指数族
    # 也是深主板股票段, 裸键共库是 8/25 指数被个股价覆盖事故的根因
    ("SH000001", "sh000001"),   # 上证指数
    ("SH000688", "sh000688"),   # 科创50
    ("SH000905", "sh000905"),   # 中证500
    ("SH000906", "sh000906"),   # 中证800
]
GAP_LOOKBACK = 30       # 自动补洞只看最近30个交易日，更早的用 backfill_daily_data.py
GAP_MAX_REPAIR = 400    # 单次修复上限，源故障时不空转
GAP_SKIP_PATH = Path("data_store/meta/gap_skip.json")
GAP_SKIP_MAX = 3        # 同一(代码,日期)拉3次都没有 → 判定停牌/未上市，不再重试


def _update_index_daily(target_date: str, calendar=None):
    """增量更新4个有代码冲突的指数日线（不影响个股数据）。

    calendar 传入时顺带补最近GAP_LOOKBACK个交易日的空洞 —— 指数缺bar会直接坏掉
    MA200择时和regime判断，比个股缺bar更致命。
    """
    import akshare as ak
    want = None
    if calendar:
        recent = [d for d in calendar if d <= target_date][-GAP_LOOKBACK:]
        want = set(recent)
    for code, ak_symbol in INDEX_SYMBOLS:
        try:
            raw = ak.stock_zh_index_daily(symbol=ak_symbol)
            if raw.empty:
                continue
            raw = raw.rename(columns={
                "date": "date", "open": "open", "high": "high",
                "low": "low", "close": "close", "volume": "volume",
            })
            raw["date"] = pd.to_datetime(raw["date"])
            raw["code"] = code
            if "amount" not in raw.columns:
                raw["amount"] = 0.0
            if "pct_chg" not in raw.columns:
                raw["pct_chg"] = 0.0
            raw = raw.sort_values("date")

            yr = str(pd.Timestamp(target_date).year)
            out_path = Path(f"data_store/daily/{yr}/{code}.parquet")

            if want is None:
                day_rows = raw[raw["date"] == target_date]
            else:
                have = set()
                if out_path.exists():
                    old = pd.read_parquet(out_path, columns=["date"])
                    have = set(pd.to_datetime(old["date"]).astype(str).str[:10])
                need = {d for d in want if d not in have}
                day_rows = raw[raw["date"].astype(str).str[:10].isin(need)]
            if day_rows.empty:
                continue

            if out_path.exists():
                existing = pd.read_parquet(out_path)
                existing["date"] = pd.to_datetime(existing["date"])
                merged = pd.concat([existing, day_rows]).drop_duplicates(subset=["date"], keep="last")
                merged = merged.sort_values("date")
                merged.to_parquet(out_path, index=False)
            else:
                day_rows.to_parquet(out_path, index=False)
            gap_note = f" (含补洞{len(day_rows)-1}天)" if len(day_rows) > 1 else ""
            logger.info(f"  指数{code}: {str(day_rows['date'].max())[:10]} "
                        f"close={day_rows['close'].iloc[-1]:.2f}{gap_note}")
        except Exception as e:
            logger.debug(f"  指数{code}更新跳过: {e}")


# 本地日线库原先只有个股 + 4个指数，ETF 全缺 —— 588000科创50ETF 是最大持仓却没日线，
# MA10/止损监控对它一直是瞎的。东财已封本机IP，走新浪 fund_etf_hist_sina。
# 2026-09-24: +511360(沪短债ETF=QMT打新底仓, 69.5万独立线, 绩效表P2需要其日线)
ETF_BASE = ["588000", "510300", "510500", "159915", "518880", "511360"]   # 518880=黄金ETF


def _etf_sina_symbol(code: str):
    """ETF代码 → 新浪symbol。转债(11/12)、发债(7x)、老三板(4x)都不会命中。"""
    if code.startswith(("50", "51", "52", "56", "58")):
        return "sh" + code
    if code.startswith("15"):
        return "sz" + code
    return None


def _etf_codes():
    """基础ETF + 持仓里出现的ETF —— 买了新ETF不用改代码。"""
    codes = set(ETF_BASE)
    try:
        import csv
        with open("config/my_holdings.csv") as f:
            for row in csv.DictReader(f):
                c = str(row.get("code", "")).strip().zfill(6)
                if _etf_sina_symbol(c):
                    codes.add(c)
    except Exception as e:
        logger.debug(f"  读持仓ETF失败: {e}")
    return sorted(codes)


def _append_etf_t0(code: str) -> bool:
    """收盘后从新浪实时快照合成当日 bar(2026-10-10 裁定: 新浪 ETF 日线端
    T-1 滞后使新鲜度检查每晨假警; 快照 date==当日且时间≥15:30 且库内无该日
    bar 时追加)。单位与 hist 路径同库契约: 实时 volume=股/amount=元 → ÷1e4
    (万股/万元)。比值哨兵: amt/vol≈close 在调用前由快照本身保证(实测
    588000 0.978 / 511360 1.000)。未收盘(时间<15:30)不合成。"""
    import requests
    exch = "sh" if code.startswith(("5", "6", "9", "11")) else "sz"
    try:
        r = requests.get(f"http://hq.sinajs.cn/list={exch}{code}",
                         headers={"Referer": "https://finance.sina.com.cn"},
                         timeout=6)
        r.encoding = "gb2312"
        d = r.text.split('"')[1].split(",")
        if len(d) < 32 or not d[30]:
            return False
        snap_date, t_str = d[30], d[31] if len(d) > 31 else ""
        cur, high, low = float(d[3]), float(d[4]), float(d[5])
        vol, amt = float(d[8]), float(d[9])
        if cur <= 0 or high < low or vol <= 0 or amt <= 0:
            return False
        if t_str and t_str < "15:30:00":
            return False  # 盘中快照不合成
        if not load_daily(code, snap_date, snap_date).empty:
            return False  # 已有当日 bar(源端已自愈)
        prev = float(d[2])
        row = pd.DataFrame([{
            "date": pd.to_datetime(snap_date),
            "open": float(d[1]), "high": high, "low": low, "close": cur,
            "volume": vol / 1e4, "amount": amt / 1e4,
            "pct_chg": (cur / prev - 1) * 100 if prev > 0 else 0.0,
            "code": code,
        }])
        rej = save_daily(code, row, source="sina_realtime_snapshot",
                         unit=DAILY_UNIT_CONTRACT)
        logger.info(f"  ETF{code}: 实时快照合成 {snap_date} bar (close={cur}, 拒{rej}行)")
        return True
    except Exception as e:
        logger.debug(f"  ETF{code} T0合成跳过: {e}")
        return False


def _update_etf_daily(today: str):
    """新浪一次返回全history，直接交给 save_daily 按date去重 —— 天然自愈，缺多少补多少。"""
    import akshare as ak
    codes = _etf_codes()
    ok = 0
    for code in codes:
        try:
            raw = ak.fund_etf_hist_sina(symbol=_etf_sina_symbol(code))
            if raw is None or raw.empty:
                logger.warning(f"  ETF{code}: 返回空")
                continue
            raw = raw.copy()
            raw["date"] = pd.to_datetime(raw["date"])
            raw["code"] = code
            for col in ("amount", "pct_chg"):
                if col not in raw.columns:
                    raw[col] = 0.0
            # 库契约=万股/万元(与 data/source/akshare_source.py 个股路径同款):
            # 新浪 volume=股/amount=元 → ÷1e4。不除=save_daily keep="last"
            # 全量合并以元值覆写库内万元全历史(2026-09-14 实测 588000 全史
            # ×1e4 污染, 09-12 全库归一后第一个晚间运行就会重犯)。
            # postVol/postAmt 库内历史即股/元原值, 保持不动。
            for col in ("amount", "volume"):
                if col in raw.columns:
                    raw[col] = pd.to_numeric(raw[col], errors="coerce") / 1e4
            before = len(load_daily(code, "2005-01-01", today))
            save_daily(code, raw, source="akshare_fund_etf_hist_sina",
                       unit=DAILY_UNIT_CONTRACT)
            after = len(load_daily(code, "2005-01-01", today))
            logger.info(f"  ETF{code}: 新增{after-before}天 → 共{after}根, 最新{raw['date'].max().date()}")
            ok += 1
            _append_etf_t0(code)  # 新浪ETF日线端T-1滞后: 收盘后实时快照补当日bar(2026-10-10裁定)
        except Exception as e:
            logger.warning(f"  ETF{code} 更新失败: {e}")

    # 依赖表挂钩(2026-09-14): 晚间 ETF 场次由 cron 直调本函数(不经 update_today
    # 的主挂钩), 此处单独记录——写库范围全覆盖是依赖表不报假安全的前提
    try:
        from conclusion_deps import record_scope
        record_scope("daily_data_update_etf", ["INDEX"], today, today,
                     "rewrite", note="ETF晚间场")
    except Exception as e:
        logger.debug(f"写库范围记录失败(不阻断): {e}")
    logger.info(f"ETF日线更新: {ok}/{len(codes)} 成功")


def _fill_recent_gaps(calendar, today: str, src):
    """补最近GAP_LOOKBACK个交易日的空洞。

    update_today 只抓当天，任何一次源故障/宕机都在历史里留下永久空洞，而且没人会发现。
    2026-08-25 实测：全市场缺8/11，洛钼还缺8/18~8/21五天 —— 补洞后洛钼"连破MA10"
    从6天变成1天，整张MA10触发清单是错的。缺口不报错，只会让指标悄悄算错。
    """
    import json
    recent = [d for d in calendar if d <= today][-GAP_LOOKBACK:]
    if len(recent) < 2:
        return
    want, lo = set(recent), recent[0]

    skip = {}
    if GAP_SKIP_PATH.exists():
        try:
            skip = json.loads(GAP_SKIP_PATH.read_text())
        except Exception:
            skip = {}

    info = load_meta("stock_info_full")
    if info.empty:
        info = load_meta("stock_info")
    if info.empty:
        return
    # 2026-09-14 两次修正的定案: 000016/000688/000852/000905/000906
    # 是深市真股票(深康佳/国城矿业/石化机械/厦门港务/浙商中拓), 个股源
    # 拉取数据正确(实测 sz000906 与库内逐位一致)——不得排除。
    # 假深熊的真正根因=_sync_csi800_index_meta 读了裸键僵尸文件
    # (migration 前的指数文件被个股正确数据续写), 已改读 SH000906。
    codes = [c for c in info["code"].tolist()]

    holes = []
    for code in codes:
        try:
            # 只读date列: 5500票全扫只为查缺口, 不需要价格字段(2026-09-08)
            d = load_daily(code, lo, today, columns=["date"])
        except Exception:
            continue
        have = set(pd.to_datetime(d["date"]).astype(str).str[:10]) if not d.empty else set()
        miss = sorted(x for x in want - have if skip.get(f"{code}:{x}", 0) < GAP_SKIP_MAX)
        if miss:
            holes.append((code, miss))
    if not holes:
        logger.info(f"空洞检查: 最近{len(recent)}个交易日无缺口")
        return

    logger.warning(f"空洞检查: {len(holes)}只有缺口，修复前{min(len(holes), GAP_MAX_REPAIR)}只")
    fixed = 0
    repaired = []   # [(code, [实际补回的日期])], 供结论依赖自动化记录改写范围
    for code, miss in holes[:GAP_MAX_REPAIR]:
        try:
            df = src.get_daily(code, miss[0], miss[-1])
            if df is not None and not df.empty:
                save_daily(code, df)
                after = load_daily(code, lo, today, columns=["date"])
                have = set(pd.to_datetime(after["date"]).astype(str).str[:10])
                still = [x for x in miss if x not in have]
                fixed += len(miss) - len(still)
            else:
                still = miss
        except Exception as e:
            logger.debug(f"  {code} 补洞失败: {e}")
            still = miss
        filled_now = [x for x in miss if x not in still]
        if filled_now:
            repaired.append((code, filled_now))
        # 拉不到的记次数：停牌/未上市会永远拉不到，重试GAP_SKIP_MAX次后放弃
        for x in still:
            skip[f"{code}:{x}"] = skip.get(f"{code}:{x}", 0) + 1

    try:
        GAP_SKIP_PATH.parent.mkdir(parents=True, exist_ok=True)
        GAP_SKIP_PATH.write_text(json.dumps(skip))
    except Exception as e:
        logger.debug(f"  gap_skip写入失败: {e}")
    logger.info(f"空洞修复: 补回{fixed}个bar，跳过表{len(skip)}条")
    return repaired


def _sync_csi800_index_meta():
    """把 daily/SH000906(干净指数日线) 的新日期同步进 csi800_index meta。
    策略择时 get_position_ratio 读的是 meta, 而 meta 一直没人写 → MA200会冻结(曾停在7/7)。
    这里做增量追加, 保留完整历史。
    2026-09-14 修正: 读 SH000906 前缀键(裸键 000906 是浙商中拓真股票
    的个股文件——09-09~09-14 假深熊的入口就是把股价当指数读)。
    量纲断言(2026-09-14): 指数点位 3000~6500 量级, 股价 1~500 量级,
    一条断言拦住(与 18:42 的 amount/volume≈close 同一招: 量纲自洽,
    不依赖历史)。阈值标定=实测分布(中证800 2019-2026 主窗
    [3152.8, 5900.6] + 5% 余量), 非手记。
    注意: 断言仅适用于本函数同步的中证800; 科创50(SH000688)合法区间
    [1256,2208] 更低, 若复用须按指数各自的量级。"""
    try:
        idx = load_daily("SH000906", "2005-01-01", date.today().strftime("%Y-%m-%d"))
        if not idx.empty:
            c = pd.to_numeric(idx["close"], errors="coerce")
            if (c < 3000).any() or (c > 6500).any():
                n = int(((c < 3000) | (c > 6500)).sum())
                raise ValueError(f"csi800_index 量纲断言: {n} 行 close 超出 "
                                 f"[3000,6500] 实测分布区间, 疑似股价混入, "
                                 f"拒绝同步 meta")
        if idx.empty:
            return
        idx = idx.copy(); idx["date"] = pd.to_datetime(idx["date"])
        meta = load_meta("csi800_index")
        if meta.empty:
            save_meta("csi800_index", idx[["date", "close"]]); return
        meta["date"] = pd.to_datetime(meta["date"])
        add = idx[~idx["date"].isin(set(meta["date"]))]
        if add.empty:
            return
        rows = []
        for _, r in add.iterrows():
            row = {c: None for c in meta.columns}
            row["date"] = r["date"]; row["close"] = r["close"]
            rows.append(row)
        merged = pd.concat([meta, pd.DataFrame(rows)], ignore_index=True)
        merged["date"] = pd.to_datetime(merged["date"])
        merged = merged.drop_duplicates(subset=["date"], keep="last").sort_values("date")
        save_meta("csi800_index", merged)
        logger.info(f"  csi800_index meta 同步: +{len(add)}天 → 最新{merged['date'].max().date()}")
    except Exception as e:
        logger.warning(f"  csi800_index meta 同步失败: {e}")


def update_today():
    today = date.today().strftime("%Y-%m-%d")
    src   = get_source()

    # 1. 确认是交易日
    calendar = src.get_trade_calendar()
    if today not in calendar:
        logger.info(f"{today} 非交易日，跳过")
        return

    logger.info(f"开始更新 {today} 数据")

    # 2. 每周一：更新 stock_info_full + CSI 成分股
    if date.today().weekday() == 0:
        _update_stock_meta_full()

    # 3. 更新全市场日线（增量）
    # 优先用 stock_info_full（含行业），降级用 stock_info（仅代码+名称）
    stock_info = load_meta("stock_info_full")
    if stock_info.empty:
        stock_info = load_meta("stock_info")
    if stock_info.empty:
        logger.error("stock_info 为空，请先运行 scripts/init_stock_meta.py")
        send_alert("数据更新失败：stock_info 为空，请检查", level="error")
        return

    # 指数已走 SH 前缀键独立通道(2026-09-09 normalize修复),
    # 000001 等歧义码按个股源拉取个股数据(2026-09-14 定案: 全部是
    # 深市真股票, 个股源数据正确, 不得排除)
    codes = [c for c in stock_info["code"].tolist()]
    failed = []
    dirty_rejected = 0
    for i, code in enumerate(codes):
        try:
            df = src.get_daily(code, today, today)
            if df.empty:
                failed.append(code)
            else:
                # 脏过滤已内置于 save_daily(价格身份断言+相对前收跳变>50%拒绝, 同50%阈值)。
                # 旧实现每票再 load_daily 一次全历史做同款检查 —— 5500票×多年parquet
                # 的重复整文件读是17:00任务IO放大的主因, 2026-09-08 移除, 只收计数
                dirty_rejected += save_daily(code, df)
        except Exception as e:
            logger.debug(f"{code}: 更新失败 — {e}")
            failed.append(code)
        if (i + 1) % 500 == 0:
            logger.info(f"进度: {i+1}/{len(codes)}")
    if dirty_rejected:
        logger.warning(f"脏数据拒绝: {dirty_rejected}行")
    # 守卫拒绝计数落盘(2026-09-15): 拦截是决定不是正常状态(闸门十二同款),
    # 健康行读此文件——688 千元股被冻结 8 天无人知晓的教训
    try:
        import json as _json
        Path("logs/data_guard_state.json").write_text(_json.dumps({
            "rejected_rows": dirty_rejected,
            "date": today,
            "ts": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }, ensure_ascii=False))
    except Exception:
        pass

    # 3.5. 更新指数日线（用stock_zh_index_daily, 避开个股代码冲突）+ 顺带补指数空洞
    _update_index_daily(today, calendar)

    # 3.55. ETF日线（stock_info里没有ETF, 上面的全市场循环覆盖不到）
    _update_etf_daily(today)

    # 3.6. 自动补洞: 只抓当天的更新会在历史里留永久空洞, 缺口不报错只让指标算错
    repairs = _fill_recent_gaps(calendar, today, src) or []

    # 3.65. 结论依赖自动化(2026-09-14): 记录本次写库修改范围, 与
    # logs/conclusion_dependencies.json 交集非空→结论自动标"需复核"。
    # save_daily 按 date keep=last 覆写, 故当日 bar 也记 rewrite 而非 append。
    # try/except: 监控件永不打断主链
    try:
        sys.path.insert(0, str(Path(__file__).parent))
        from conclusion_deps import record_scope
        record_scope("daily_data_update", codes, today, today, "rewrite",
                     note="全市场当日bar(save_daily覆写语义)")
        record_scope("daily_data_update", ["INDEX"], today, today, "rewrite",
                     note="指数/ETF当日bar")
        # 周一成分表/meta 重写进 write_scopes(2026-09-15: 宇宙重拉与
        # 周更都是 MEMBERS 全量写——不挂钩则依赖表对含 A0 的结论报假安全)
        if date.today().weekday() == 0:
            record_scope("daily_data_update", ["MEMBERS"], today, today,
                         "rewrite", note="周一成分表/meta重写")
        if repairs:
            r_codes = sorted({c for c, _ in repairs})
            r_days = sorted({d for _, dl in repairs for d in dl})
            record_scope("daily_data_update", r_codes, r_days[0], r_days[-1],
                         "rewrite", note=f"补洞{len(r_codes)}只{len(r_days)}日")
    except Exception as e:
        logger.debug(f"写库范围记录失败(不阻断): {e}")

    # 3.6. 同步 csi800_index meta(策略MA200择时用的基准, 否则会冻结)
    _sync_csi800_index_meta()

    # 4. 更新交易日历（先于日报，确保日历及时保存）
    cal_df = pd.DataFrame({"trade_date": calendar})
    save_meta("trade_calendar", cal_df)

    # 5. 推送日报
    msg = f"数据更新完成: {today}, 成功 {len(codes)-len(failed)}/{len(codes)}, 失败 {len(failed)} 只"
    logger.info(msg)
    send_alert(msg)

    if len(failed) > 50:
        # P0(2026-09-06): 数据缺口=必须响应。9/2-9/4 曾 5547/5547 全挂三天
        # 而 warning 邮件被忽略——缺口类告警升级为 P0 并登记, 两天未确认再升级重发
        from monitoring.alerts import p0_alert
        p0_alert("数据缺口", f"{today} 失败 {len(failed)} 只, 请检查数据源并回补")
    else:
        from monitoring.alerts import p0_ack
        p0_ack("数据缺口")  # 数据流恢复=条件消除, 自动确认


if __name__ == "__main__":
    update_today()
