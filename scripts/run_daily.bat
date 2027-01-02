@echo off
REM ============================================================
REM  Track A Daily Auto-Execute Script
REM  Triggered by Windows Task Scheduler at 14:30
REM 2026-09-02: git pull 改走 Linux 中转(Windows 直连 GitHub 443 不通)
REM 2026-09-04: 追加现金短债扫尾(cash_sweep, 档位≤0.5分批建仓)
REM ============================================================

cd /d H:\quant

set PYTHONIOENCODING=utf-8

echo [%date% %time%] ===== Start =====

set GIT_SSH_COMMAND=ssh -i C:\Users\Administrator\.ssh\id_ed25519 -o StrictHostKeyChecking=no
git pull linux main >nul 2>&1

python scripts\fetch_and_execute.py --track a
python scripts\fetch_and_execute.py --track cb

REM 2027-01-02: 旧外部 xtquant 链已冻结; QMT 内置模型为唯一执行路径。
REM cash_sweep 仍可由人工显式调用但默认拒绝真实下单; 此处不再自动调用。
REM python scripts\cash_sweep.py

python scripts\reconcile.py --track a

python scripts\export_qmt_positions.py --no-push

echo [%date% %time%] ===== Done =====
