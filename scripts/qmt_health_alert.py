"""QMT 内置快照模型存活检查 — 跑在 Linux, 是内置执行链的盘前/盘后护栏。

为什么: 外部 xtquant/Matrix 链已冻结，唯一执行通道是 Windows QMT 内置 Python
模型；V5 只读快照每 30 秒在 QMT 日志打印一行 QMT_SNAPSHOT。终端未登录/模型
被停时执行链会静默失败，因此读取 QMT 日志最后一条快照并校验新鲜度，失败即告警。

三种结果:
  探针 OK        → 记录快照时间/持仓数, 不告警
  探针 FAIL      → 日志无新鲜 QMT_SNAPSHOT → 发邮件(终端未登录/模型未运行)
  ssh 失败       → 隧道断/QMT机不可达 → 发邮件(快照+远程控制也全废)

Cron(交易日): 10 9 * * 1-5 和 55 14 * * 1-5
用法: python scripts/qmt_health_alert.py
"""
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))
from loguru import logger  # noqa: E402
from monitoring.alerts import send_alert  # noqa: E402
from qmt_snapshot_from_log import (  # noqa: E402
    _fetch_log, _validate_ts, extract_last_snapshot,
)

logger.add("logs/qmt_health_alert.log", rotation="7 days", retention="30 days")

DEFAULT_MAX_AGE_MIN = 5


def probe(max_age_min: int = DEFAULT_MAX_AGE_MIN):
    """返回 (state, detail): True=快照新鲜 / False=陈旧或无输出 / None=ssh失败。"""
    args = SimpleNamespace(
        host="127.0.0.1", port=2222, user="Administrator",
        key="/root/.ssh/id_rsa", date=date.today().isoformat(),
        log=None, max_age_min=max_age_min)
    try:
        text = _fetch_log(args)
    except Exception as e:
        return None, f"ssh到Windows/读取QMT日志失败: {e}"
    try:
        snap = extract_last_snapshot(text)
        _validate_ts(snap, max_age_min)
    except Exception as e:
        return False, f"内置快照模型无新鲜输出: {e}"
    return True, (
        f"QMT_SNAPSHOT ts={snap.get('ts')} "
        f"positions={len(snap.get('positions') or {})} "
        f"orders={len(snap.get('orders') or [])}")


def main():
    state, detail = probe()
    if state is True:
        logger.info(f"✅ QMT内置快照模型正常: {detail}")
    elif state is None:
        logger.error(f"🔴 QMT机不可达: {detail}")
        send_alert(f"【🔴 QMT机不可达】盘前/盘后检查\n{detail}\n"
                   f"→ 反向隧道可能断, 自动快照/执行链都会失败, 请检查Windows隧道",
                   level="error")
    else:
        logger.error(f"🔴 QMT内置快照模型异常: {detail}")
        send_alert(f"【🔴 QMT内置快照模型无新鲜输出】盘前/盘后检查\n"
                   f"{detail}\n→ 请检查Windows QMT是否已登录、P2_SNAPSHOT_V5是否运行",
                   level="error")


if __name__ == "__main__":
    main()
