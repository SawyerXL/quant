"""Parquet 存储工具，所有数据读写通过此模块进行。"""
from pathlib import Path
import json
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from loguru import logger
from config.settings import DATA_STORE

# 库内被指数数据占位的代码: daily/{code}.parquet 存的是指数日线(上证/科创50/
# 中证500/中证800), 与深市同名个股(平安银行等)冲突——个股单读这些代码会拿到
# 指数点位。2026-09-06 从 daily_data_update 上移到此单一来源。
INDEX_CODES = {"000001", "000688", "000905", "000906"}
# A股千元股白名单: 已退役(2026-09-15)——固定1000阈值改按票自标定
# (max(1000, 3×历史收盘中位数))后, 白名单应为空: 豁免=把价格量级最
# 异常的那几只从检测里摘出去, 而它们恰是最需要被看的那几只。
# 保留空集合定义以兼容引用处。
PRICE_WHITELIST: set = set()

# 按票自标定阈值注册表(2026-09-15 晚): {code: {thr, as_of}}
# 首次计算后冻结 30 天——同一天的回溯检查得到同一结论(闸门十三),
# 也防止污染值逐日抬升阈值(棘轮)。
_THR_REG = DATA_STORE / "meta" / "price_thresholds.json"
_THR_TTL_DAYS = 30


def _price_threshold(code: str, df: pd.DataFrame) -> float:
    """阈值 = max(1000, 3×该票最近60根健康收盘中位数), 冻结 as_of。
    注册表读写全部 try/except——守卫自身的故障不得阻断主链。"""
    from datetime import date as _d
    try:
        if _THR_REG.exists():
            reg = json.loads(_THR_REG.read_text(encoding="utf-8"))
        else:
            reg = {}
        ent = reg.get(code)
        today = _d.today().isoformat()
        if ent and ent.get("as_of", "") >= today:
            # 同一天内复用冻结值(当日回溯一致性)
            return float(ent["thr"])
        if ent and (_d.today() - _d.fromisoformat(ent["as_of"])).days < _THR_TTL_DAYS:
            return float(ent["thr"])
    except Exception:
        reg = {}
    med = 1.0
    try:
        fyear = int(pd.to_datetime(df["date"].dropna().iloc[0]).year)
        fp = _daily_path(code, fyear)
        if fp.exists():
            hist = pd.read_parquet(fp, columns=["close"])
            hc = pd.to_numeric(hist["close"], errors="coerce").dropna()
            if len(hc) >= 20:
                med = float(hc.tail(60).median())
    except Exception:
        pass
    thr = max(1000.0, 3.0 * max(med, 0.01))
    try:
        # 重算是事件不是静默(2026-09-16): 覆盖旧阈值时记录 old→new,
        # 健康行消费, 变化>50% 告警——"冻结到期自动续期"与"留查"同形
        old = reg.get(code, {}).get("thr")
        if old is not None and old != thr:
            from datetime import datetime as _dt
            ev = {"ts": _dt.now().strftime("%Y-%m-%d %H:%M:%S"), "code": code,
                  "old_thr": round(float(old), 1), "new_thr": round(thr, 1)}
            try:
                evp = Path(str(_THR_REG.parent / "price_threshold_events.jsonl"))
                with open(evp, "a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            except Exception:
                pass
        reg[code] = {"thr": thr, "as_of": _d.today().isoformat()}
        _THR_REG.parent.mkdir(parents=True, exist_ok=True)
        _THR_REG.write_text(json.dumps(reg))
    except Exception:
        pass
    return thr


# ---------- 路径规则 ----------
def _daily_path(code: str, year: int) -> Path:
    p = DATA_STORE / "daily" / str(year)
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{code}.parquet"

def _financial_path(code: str) -> Path:
    p = DATA_STORE / "financial"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{code}.parquet"

def _meta_path(name: str) -> Path:
    p = DATA_STORE / "meta"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{name}.parquet"

def _intraday_path(code: str, freq: str, year: int) -> Path:
    p = DATA_STORE / "intraday" / freq / str(year)
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{code}.parquet"


# ---------- 写入 ----------
DAILY_UNIT_CONTRACT = {"close": "元", "volume": "万股", "amount": "万元"}


def _append_lineage(code: str, df: pd.DataFrame, source: str | None,
                    unit: dict | None, rows_in: int, rejected: int) -> None:
    """Write a batch-level provenance record; never block the data write.

    We log batches (not per-row columns) because parquet files are appended
    across days/sources; the append-only log preserves which ingestion call
    contributed which dates. Missing source/unit stays explicit (unknown/null)
    rather than being guessed from values.
    """
    try:
        from datetime import date as _date, datetime as _dt
        d = pd.to_datetime(df["date"], errors="coerce").dropna() if "date" in df.columns else pd.Series(dtype="datetime64[ns]")
        rec = {
            "ingest_ts": _dt.now().strftime("%Y-%m-%d %H:%M:%S"),
            "code": str(code).zfill(6),
            "source": source or "unknown",
            "unit": unit,
            "rows_in": int(rows_in),
            "rows_out": int(len(df)),
            "rejected": int(rejected),
            "date_min": str(d.min().date()) if len(d) else None,
            "date_max": str(d.max().date()) if len(d) else None,
        }
        p = Path(DATA_STORE) / "meta" / "lineage" / f"daily_{_date.today():%Y%m%d}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{code}: lineage 记录失败(不阻断写入): {e}")


def save_daily(code: str, df: pd.DataFrame, source: str | None = None,
               unit: dict | None = None) -> int:
    """按年分片写入日线数据。返回被拒绝的行数(价格身份断言+相对跳变检查)。

    2026-09-08: 改为返回拒绝行数, 让 update_today 不再单独读全历史做脏检查
    (此前每票 3 次整文件读, 5500 票 = 一天 6 万+ 次文件操作)。
    source/unit 优先用调用方显式参数，否则读 DataFrame.attrs（数据源适配器
    打标）；缺失时落 explicitly unknown/null，不猜。
    """
    if df is None or df.empty:
        return 0
    src = source or df.attrs.get("source")
    unit_meta = unit or df.attrs.get("unit")
    rows_in = int(len(df))
    rejected = _save_daily_impl(code, df)
    _append_lineage(code, df, src, unit_meta, rows_in, rejected)
    return rejected


def _save_daily_impl(code: str, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    # 清洗：'-' / '暂无数据' 等非数值字段转 NaN，无效日期行丢弃
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    if df.empty:
        return 0
    rejected = 0
    # code 列统一为6位零填充字符串
    if "code" in df.columns:
        df["code"] = df["code"].astype(str).str.zfill(6)
    # 身份闸门（2026-12-26 实锤 MCP 初始建库把别只股票历史写进 80 个代码）:
    # 原始行自带 股票代码/证券代码/币种 时，与入库 code 不符或非 CNY 的行拒绝。
    bare_code = str(code).zfill(6)
    if "股票代码" in df.columns:
        sc = pd.to_numeric(df["股票代码"], errors="coerce")
        bad = sc.notna() & (sc.astype("Int64").astype(str).str.zfill(6) != bare_code)
        if bad.any():
            logger.warning(f"{code}: 拒绝{int(bad.sum())}行股票代码≠入库code(身份错配)")
            df = df[~bad].copy(); rejected += int(bad.sum())
    if "证券代码" in df.columns:
        sc = df["证券代码"].dropna().astype(str).str.upper()
        bad = pd.Series(False, index=df.index)
        bad.loc[sc.index] = sc != bare_code
        if bad.any():
            logger.warning(f"{code}: 拒绝{int(bad.sum())}行证券代码≠入库code(身份错配)")
            df = df[~bad].copy(); rejected += int(bad.sum())
    if "币种" in df.columns:
        cur = df["币种"].dropna().astype(str).str.upper()
        bad = pd.Series(False, index=df.index)
        bad.loc[cur.index] = cur != "CNY"
        if bad.any():
            logger.warning(f"{code}: 拒绝{int(bad.sum())}行币种≠CNY(身份错配)")
            df = df[~bad].copy(); rejected += int(bad.sum())
    if df.empty:
        return rejected
    # 丢弃已知问题列（akshare格式不稳定）
    for bad in ["量比","成交笔数（笔）","换手率","振幅（%）","涨跌幅","前收盘（元）","均价（元）","涨跌（元）","股票名称","股票代码"]:
        if bad in df.columns: df=df.drop(columns=[bad])
    for col in df.select_dtypes(include="object").columns:
        if col not in ("date", "code"):
            try:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            except Exception:
                df.drop(columns=[col], inplace=True)  # 转换失败的辅助列直接丢弃
    # ── 价格身份断言(2026-09-06 起, 2026-09-09 normalize 改造为命名空间感知):
    # 指数键(SH/SZ/BJ前缀)允许指数点位级收盘, 但拒绝个股价级(<100)混入;
    # 个股裸键拒绝 >1000(指数点位混入个股库, 000001 读回 3942 点教训),
    # 白名单(茅台类真千元股)除外。旧 INDEX_CODES 例外已废除——
    # 歧义码(000001等)的指数与个股从此物理隔离在两个键空间。
    is_index_key = str(code).startswith(("SH", "SZ", "BJ"))
    bare = str(code).zfill(6)
    if not is_index_key and bare.startswith("399"):
        raise ValueError(f"399xxx 指数代码 {code} 用裸键进入个股存储(须用 SZ 前缀键)")
    if "close" in df.columns:
        closes = pd.to_numeric(df["close"], errors="coerce")
        if is_index_key:
            under = closes < 100
            if under.any():
                n = int(under.sum())
                logger.warning(f"{code}: 拒绝{n}行收盘<100(疑似个股价格混入指数文件)")
                df = df[~under]
                rejected += n
        else:
            # 2026-09-15: 固定1000退役(手记阈值, 千元股误报冻结688三票8天) →
            # 按票自标定: 阈值 = max(1000, 3×该票收盘中位数)。
            # 棘轮缓解(2026-09-15 晚): 中位数只取**最近60根健康收盘**——
            # 污染值须连续主导近60日才抬得动阈值, 而非全量历史。
            # as_of 冻结(2026-09-15 晚): 阈值首次计算后写入注册表, 30 天内
            # 不重算——同一天的回溯检查得到同一结论(闸门十三)。
            thr = _price_threshold(code, df)
            over = closes > thr
            if over.any():
                n = int(over.sum())
                logger.warning(f"{code}: 拒绝{n}行收盘价>{thr:.0f}(按票自标定阈值, 疑似指数点位污染)")
                df = df[~over]
                rejected += n
    # ── 相对跳变检查(2026-09-06 加): 收盘价 vs 前一根健康收盘跳变>50% 且日期
    # ≥1997(涨跌停制度后)拒绝。白名单式绝对断言会随时间失效(新高价股/拆股),
    # 相对检查零维护; 50%阈值与 update_today 脏过滤一致(30%会误拒合法的
    # 44%新股首日涨幅)。qfq库无除权跳变, 主要盲点=长期停牌复牌的真实大涨。
    # 逐行游标而非向量shift: 污染行被拒后, 后续行的prev必须停留在最后一根
    # 健康收盘(向量shift会连坐后一行); 首行prev=库内最后一根收盘。
    # 份额折算豁免(2026-09-14 加): 全history重拉(ETF路径)会撞上真实折算
    # (510500 2015-04 一拆3.5), 冻结游标被 2.243 毒化后连拒全部后续行
    # (每日2772~2777行, 510500自09-06起一根新bar都没进库)。跳变行若与
    # 库内同日期收盘一致(≤0.5%), 是历史既成事实而非污染, 放行并续游标。
    if "close" in df.columns and "date" in df.columns and not df.empty:
        df = df.sort_values("date").reset_index(drop=True)
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        store_last = None
        valid_dates = df["date"].dropna()
        if len(valid_dates):
            p = _daily_path(code, int(valid_dates.iloc[0].year))
            if p.exists():
                try:
                    # 只读close列: 日更路径每票省一次整文件读(2026-09-08)
                    ex = pd.read_parquet(p, columns=["close"])
                    if not ex.empty:
                        store_last = float(pd.to_numeric(ex["close"], errors="coerce").iloc[-1])
                except Exception:
                    pass
        drop_idx, prev_close = [], (store_last if store_last and store_last > 0 else None)
        _anchor_cache: dict = {}  # 年份 -> {date: close}, 只读跳变行所在年份
        for idx, r in df.iterrows():
            c = r["close"]
            c = float(c) if pd.notna(c) else None
            if (prev_close and c and pd.notna(r["date"])
                    and r["date"] >= pd.Timestamp("1997-01-01")
                    and abs(c / prev_close - 1) > 0.5):
                stored_c = None
                y = int(r["date"].year)
                if y not in _anchor_cache:
                    try:
                        ex = pd.read_parquet(_daily_path(code, y))
                        _anchor_cache[y] = dict(zip(
                            pd.to_datetime(ex["date"]).dt.normalize(),
                            pd.to_numeric(ex["close"], errors="coerce")))
                    except Exception:
                        _anchor_cache[y] = {}
                stored_c = _anchor_cache[y].get(r["date"].normalize())
                if stored_c and pd.notna(stored_c) and abs(c / float(stored_c) - 1) <= 0.005:
                    prev_close = c  # 库内同日期一致=真实折算/事件, 放行并续游标
                    continue
                drop_idx.append(idx)
                continue  # 不更新prev: 后续行仍与最后健康收盘比
            if c and c > 0:
                prev_close = c
        if drop_idx:
            logger.warning(f"{code}: 拒绝{len(drop_idx)}行相对前收跳变>50%(疑似数据错配)")
            df = df.drop(index=drop_idx)
            rejected += len(drop_idx)
    for year, grp in df.groupby(df["date"].dt.year):
        path = _daily_path(code, year)
        if path.exists():
            existing = pd.read_parquet(path)
            # 存量库被全库重算脚本写成str日期(f95f2c4), 与入参Timestamp混合后
            # sort_values报"<' not supported..."(9/2起增量更新全挂的根因); 读回时统一归化
            existing["date"] = pd.to_datetime(existing["date"])
            grp = pd.concat([existing, grp]).drop_duplicates("date", keep="last").sort_values("date")
        grp.to_parquet(path, index=False)
    return rejected


def save_financial(code: str, df: pd.DataFrame) -> None:
    if df.empty:
        return
    _financial_path(code).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(_financial_path(code), index=False)


def save_meta(name: str, df: pd.DataFrame) -> None:
    if df.empty:
        return
    df.to_parquet(_meta_path(name), index=False)


def save_intraday(code: str, freq: str, df: pd.DataFrame) -> None:
    if df.empty:
        return
    df["datetime"] = pd.to_datetime(df["datetime"])
    for year, grp in df.groupby(df["datetime"].dt.year):
        path = _intraday_path(code, freq, year)
        if path.exists():
            existing = pd.read_parquet(path)
            existing["datetime"] = pd.to_datetime(existing["datetime"])  # 同save_daily防混型
            grp = pd.concat([existing, grp]).drop_duplicates("datetime").sort_values("datetime")
        grp.to_parquet(path, index=False)


# ---------- 读取 ----------
def load_daily(code: str, start: str, end: str, columns: list | None = None) -> pd.DataFrame:
    """读取本地 Parquet 日线数据，跨年自动合并。

    columns 只读指定列(date 自动补入): 补洞检查等只需要日期, 传
    columns=["date"] 省掉整文件解压(2026-09-08, 5500票全扫的IO放大修复)。
    """
    start_dt = pd.Timestamp(start)
    end_dt   = pd.Timestamp(end)
    if columns is not None:
        cols = list(columns)
        if "date" not in cols:
            cols.append("date")
    else:
        cols = None
    frames = []
    for year in range(start_dt.year, end_dt.year + 1):
        path = _daily_path(code, year)
        if path.exists():
            df = pd.read_parquet(path, columns=cols)
            df["date"] = pd.to_datetime(df["date"])
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    result = pd.concat(frames).sort_values("date")
    result = result[(result["date"] >= start_dt) & (result["date"] <= end_dt)]
    # 2026-10-22: 零价/NaN 收盘是停牌占位或脏值, 不是可交易价格。此前相对
    # 跳变守卫用 `if prev_close and c` 判断, c=0 为假值被放行, 零价可进
    # 面板(000016 *ST康佳 2026-09-24 close=0 实证)。读取侧统一拒收。
    if "close" in result.columns:
        c = pd.to_numeric(result["close"], errors="coerce")
        bad = c.isna() | (c <= 0)
        if bad.any():
            logger.warning(f"{code}: load_daily 丢弃 {int(bad.sum())} 行 close<=0/NaN")
            result = result[~bad]
    return result.reset_index(drop=True)


def load_daily_cross_section(date: str) -> pd.DataFrame:
    """
    读取全市场某日截面数据（用于因子计算）。
    扫描所有 code 对应的 Parquet，筛选指定日期行。
    注意：数据量大时建议缓存。
    """
    date_ts = pd.Timestamp(date)
    year = date_ts.year
    daily_dir = DATA_STORE / "daily" / str(year)
    if not daily_dir.exists():
        logger.warning(f"本地无 {year} 年日线数据，请先运行 daily_data_update.py")
        return pd.DataFrame()

    frames = []
    for f in daily_dir.glob("*.parquet"):
        df = pd.read_parquet(f, filters=[("date", "=", date_ts)])
        if not df.empty:
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames).reset_index(drop=True)


def load_financial(code: str) -> pd.DataFrame:
    path = _financial_path(code)
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def load_meta(name: str) -> pd.DataFrame:
    path = _meta_path(name)
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def load_intraday(code: str, freq: str, start: str, end: str) -> pd.DataFrame:
    start_dt = pd.Timestamp(start)
    end_dt   = pd.Timestamp(end)
    frames = []
    for year in range(start_dt.year, end_dt.year + 1):
        path = _intraday_path(code, freq, year)
        if path.exists():
            df = pd.read_parquet(path)
            df["datetime"] = pd.to_datetime(df["datetime"])
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    result = pd.concat(frames).sort_values("datetime")
    return result[(result["datetime"] >= start_dt) & (result["datetime"] <= end_dt)].reset_index(drop=True)
