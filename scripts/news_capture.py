"""消息层采集(2026-10-18 立项): 可验证新闻抓取+词典分类, 不直接进信号链。

源: 新浪财经全球快讯 + 官方源(证监会/上交所/深交所/财政部/中国政府网) +
新闻联播(news_cctv)。2027-01-01 复盘补: 原仅新浪+CCTV, 漏掉 12-31
证监会先行赔付、沪深交易所 LOF/REITs/做市规则等官方改革措施; 现把官方
发布列为一等源, 每次抓取把每源成功/失败写入 logs/news_capture_state.json,
供 news_precheck / prediction_preflight 做覆盖完整性闸门(闸门十二/十四)。

产出: logs/news_feed.csv (captured_at,source,pub_time,title,category,polarity,hash)
纪律: 词典分类仅作索引/计数; 预测中的消息层只允许"可验证政策事件"作定性
overlay(来源+时间+标题), 数值调整须另立假设并验证。
运行: python scripts/news_capture.py [--show 20]
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

OUT = Path("/root/quant/logs/news_feed.csv")
STATE = Path("/root/quant/logs/news_capture_state.json")
CATS = {
    "货币政策": ["央行", "降准", "降息", "逆回购", "MLF", "LPR", "公开市场", "流动性"],
    "财政": ["财政部", "专项债", "减税", "降费", "赤字", "国债"],
    "监管": ["证监会", "交易所", "上交所", "深交所", "北交所", "IPO", "退市",
             "减持", "处罚", "立案", "回购", "先行赔付", "证券法", "金融法",
             "注册会计师", "注册制", "再融资", "并购重组", "市值管理",
             "投资者保护", "基金投顾", "做市", "REITs", "LOF", "改革",
             "新规", "管理办法", "指导意见", "规则", "指引"],
    "地产": ["房地产", "楼市", "房贷", "限购"],
    "外部": ["美国", "美联储", "关税", "贸易", "制裁", "地缘", "中东", "俄乌",
             "欧洲", "美股", "纳指"],
    "产业": ["芯片", "半导体", "新能源", "人工智能", "医药", "军工", "机器人"],
    "市场": ["A股", "上证", "创业板", "科创板", "港股", "美股", "指数", "成交额",
             "资本市场"],
    "公司": ["公告", "公司", "股东", "业绩", "重组", "并购"],
}
POS = ["利好", "上涨", "增长", "放宽", "支持", "刺激", "回暖", "突破", "增持"]
NEG = ["利空", "下跌", "收紧", "处罚", "风险", "衰退", "下滑", "减持", "违约"]


def classify(text: str) -> tuple:
    cats = [c for c, kws in CATS.items() if any(k in text for k in kws)]
    pos = sum(1 for k in POS if k in text)
    neg = sum(1 for k in NEG if k in text)
    polarity = "positive" if pos > neg else ("negative" if neg > pos else "neutral")
    return ("/".join(cats) if cats else "其他", polarity)


def _norm_pub_time(v) -> str:
    """Normalize YYYYMMDD / YYYY-MM-DD / timestamps to 'YYYY-MM-DD HH:MM:SS'."""
    s = str(v or "").strip()
    if len(s) >= 8 and s[:8].isdigit():
        base = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
        rest = s[8:].strip()
        return base + (" " + rest[:8] if rest else " 00:00:00")
    return s[:19]


def _row(source: str, pub_time: str, title: str) -> dict:
    cat, pol = classify(title)
    return {"source": source, "pub_time": _norm_pub_time(pub_time),
            "title": str(title).strip()[:200], "category": cat, "polarity": pol}


def _date_from_text(s: str, ref: date | None = None) -> str | None:
    """Normalize 'YYYY-MM-DD', 'YYYYMMDD' or 'MM-DD' (CSRC) to YYYY-MM-DD."""
    ref = ref or date.today()
    s = str(s or "").strip()
    m = re.search(r"(20\d\d)-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    m = re.search(r"t(20\d\d)(\d{2})(\d{2})_", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    m = re.search(r"(?<!\d)(\d{1,2})-(\d{1,2})(?!\d)", s)
    if m:
        mo, da = int(m.group(1)), int(m.group(2))
        try:
            d = date(ref.year, mo, da)
        except ValueError:
            return None
        if d > ref + timedelta(days=1):
            try:
                d = date(ref.year - 1, mo, da)
            except ValueError:
                return None
        return d.isoformat()
    return None


def _abs_url(base: str, href: str) -> str:
    if href.startswith("http"):
        return href
    if href.startswith("//"):
        return "https:" + href
    return base.rstrip("/") + "/" + href.lstrip("/")


def fetch_sina() -> list[dict]:
    import akshare as ak
    d = ak.stock_info_global_sina()
    rows = []
    for _, r in d.iterrows():
        text = str(r.get("内容", "")).strip()
        if text:
            rows.append(_row("sina_global", str(r.get("时间", "")), text))
    return rows


def fetch_cctv() -> list[dict]:
    import akshare as ak
    today = date.today().strftime("%Y%m%d")
    d = ak.news_cctv(date=today)
    rows = []
    for _, r in d.iterrows():
        text = f"{r.get('title','')} {str(r.get('content',''))[:200]}".strip()
        if text:
            rows.append(_row("cctv", str(r.get("date", today)), text))
    return rows


def _parse_rows(html: str, source: str, selectors: list[tuple[str, str, str]]) -> list[dict]:
    """Generic li/dd parser: (item_selectors, title_attr, date_selector)."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for item_sel, title_attr, date_sel in selectors:
        for item in soup.select(item_sel):
            a = item.find("a", href=True)
            if not a:
                continue
            title = (a.get("title") if title_attr else "") or a.get_text(" ", strip=True)
            if not title or len(title) < 6:
                continue
            dt_el = item.select_one(date_sel) if date_sel else item.find("span")
            dt = _date_from_text(dt_el.get_text(" ", strip=True) if dt_el else
                                 item.get_text(" ", strip=True))
            if not dt:
                continue
            key = (dt, title)
            if key in seen:
                continue
            seen.add(key)
            out.append(_row(source, dt + " 00:00:00", title))
    return out


def fetch_csrc() -> list[dict]:
    import requests
    url = "https://www.csrc.gov.cn/csrc/c101954/common_list.shtml"
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    r.encoding = r.apparent_encoding
    # 证监会公告列表: li > a + span.time("MM-DD")
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for li in soup.find_all("li"):
        a = li.find("a", href=True)
        if not a or "/content.shtml" not in a["href"]:
            continue
        title = a.get_text(" ", strip=True)
        sp = li.find("span", class_="time") or li.find("span")
        dt = _date_from_text(sp.get_text(" ", strip=True) if sp else "")
        if not dt or len(title) < 6 or (dt, title) in seen:
            continue
        seen.add((dt, title))
        out.append(_row("csrc", dt + " 00:00:00", title))
    return out


def fetch_sse() -> list[dict]:
    import requests
    url = "https://www.sse.com.cn/aboutus/mediacenter/hotandd/"
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    r.encoding = r.apparent_encoding
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(r.text, "html.parser")
    out, seen = [], set()
    for dd in soup.find_all("dd"):
        a = dd.find("a", href=True)
        sp = dd.find("span")
        if not a:
            continue
        dt = _date_from_text(sp.get_text(" ", strip=True) if sp else
                             dd.get_text(" ", strip=True))
        title = a.get("title") or a.get_text(" ", strip=True)
        if not dt or not title or len(title) < 6 or (dt, title) in seen:
            continue
        seen.add((dt, title))
        out.append(_row("sse", dt + " 00:00:00", title))
    return out


def fetch_szse() -> list[dict]:
    import requests
    url = "https://www.szse.cn/aboutus/trends/news/"
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    r.encoding = r.apparent_encoding
    out, seen = [], set()
    for m in re.finditer(
            r"curHref\s*=\s*['\"]\./(t(\d{8})_\d+\.html)['\"].*?"
            r"curTitle\s*=\s*['\"]([^'\"]+)['\"]", r.text, re.S):
        href, d8, title = m.group(1), m.group(2), m.group(3).strip()
        try:
            dt = date(int(d8[:4]), int(d8[4:6]), int(d8[6:8])).isoformat()
        except ValueError:
            continue
        if len(title) < 6 or (dt, title) in seen:
            continue
        seen.add((dt, title))
        out.append(_row("szse", dt + " 00:00:00", title))
    return out


def fetch_mof() -> list[dict]:
    import requests
    url = "https://www.mof.gov.cn/zhengwuxinxi/caizhengxinwen/"
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    r.encoding = r.apparent_encoding
    return _parse_rows(r.text, "mof", [
        ("ul.xwfb_listbox li", True, "span")])


def fetch_gov_cn() -> list[dict]:
    import requests
    url = "https://www.gov.cn/zhengce/index.htm"
    r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    r.encoding = r.apparent_encoding
    return _parse_rows(r.text, "gov_cn", [("li", True, "span")])


SOURCES = (
    ("sina_global", fetch_sina),
    ("csrc", fetch_csrc),
    ("sse", fetch_sse),
    ("szse", fetch_szse),
    ("mof", fetch_mof),
    ("gov_cn", fetch_gov_cn),
)


def _update_state(now: str, statuses: dict) -> None:
    old = {}
    try:
        if STATE.exists():
            old = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    prev_sources = dict(old.get("sources") or {})
    for name, st in statuses.items():
        ent = dict(prev_sources.get(name) or {})
        ent.update(st)
        if st.get("ok"):
            ent["last_success_at"] = now
        prev_sources[name] = ent
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({
        "ts": now, "sources": prev_sources,
        "note": "official sources are first-class; do not treat missing rows as no event",
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=0)
    ap.add_argument("--no-cctv", action="store_true", help="只在晚间抓新闻联播")
    args = ap.parse_args()
    now = datetime.now().isoformat(timespec="seconds")
    rows = []
    statuses = {}
    fns = list(SOURCES)
    if not args.no_cctv:
        fns.append(("cctv", fetch_cctv))
    for name, fn in fns:
        try:
            got = fn() or []
            rows.extend(got)
            statuses[name] = {"ok": True, "rows": len(got), "error": None}
            print(f"[{name}] {len(got)} 条")
        except Exception as e:  # noqa: BLE001
            statuses[name] = {"ok": False, "rows": 0,
                              "error": f"{type(e).__name__}: {str(e)[:160]}"}
            print(f"[WARN] {name} 失败: {statuses[name]['error']}")
    _update_state(now, statuses)
    for r in rows:
        r["captured_at"] = now
        r["hash"] = hashlib.sha256((r["source"] + r["pub_time"] + r["title"]).encode()).hexdigest()[:16]
    if not rows:
        print("本次未取到新闻")
        return
    new = pd.DataFrame(rows)
    if OUT.exists():
        old = pd.read_csv(OUT)
        new = new[~new["hash"].isin(set(old["hash"]))]
        df = pd.concat([old, new], ignore_index=True)
    else:
        df = new
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"本次抓取 {len(rows)} 条, 新增 {len(new)} 条, 累计 {len(df)} 条")
    today = df[df["captured_at"].str.startswith(datetime.now().date().isoformat())]
    print("今日分类计数:")
    print(today["category"].value_counts().to_string())
    if args.show:
        print("\n最新 headlines:")
        for _, r in df.tail(args.show).iterrows():
            print(f"  [{r['pub_time']}] ({r['category']}/{r['polarity']}) {r['title'][:110]}")


if __name__ == "__main__":
    main()
