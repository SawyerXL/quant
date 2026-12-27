# 受控研究流水线与工程自进化（2026-12-27）

> 吸收 Hermes Agent 的 skills/memory/自进化循环思路，但**不装 Hermes、
> 不让 Agent 直接改策略/参数/QMT**。本项目的"进化"拆成两条机器可审计的闭环：
> 1. **研究假设进化**：`scripts/research_pipeline.py`（假设状态机，人类锁判据）
> 2. **工程改进进化**：`scripts/project_evolution.py`（运行信号→候选→验证→沉淀）

## 0. 边界（先写死）

**可以自动做的**：扫描现有运行信号、生成候选、记录证据、提示待办、维护 hash 链台账。

**必须人类做的**：登记假设（锁判据/MDE/OOS/N）、决定 pass/fail、批准部署、接受/验证/沉淀工程改进、任何生产参数/配置变更。

**绝不自动碰**：`execution/risk.py`、`stop_monitor.py`、`cash_sweep.py`、`qmt_client`、`qmt_builtin/`、考卷链冻结文件、生产 `.env`/QMT 凭据、数据写入/清洗逻辑、订单。任何涉及策略参数的改动仍需三件套（改动原因 + A/B 对比 + 用户确认）+ 测试。

---

## 1. 研究假设流水线（`scripts/research_pipeline.py`）

状态机（append-only JSONL + prev_hash 链）：

```
proposed ──(人类 register)──> registered ──(IS run)──> testing
   ──(OOS run 仅一次)──> testing ──(人类 decide)──> decided:passed/failed/closed/suggestive/underpowered
   ──(deploy_request)──> deploy_requested ──(人类 deploy_approve)──> deployed ──(retire)──> retired
```

机器校验（fail-closed，对应 CLAUDE.md 多重检验/预登记/三件套纪律）：

| 阶段/事件 | 强制条件 |
|---|---|
| `propose` | 仅产生候选；Agent/人都可提，不代表可测 |
| `register` | 必须过 `scripts/research_gate.py` 全部字段（机制/制度根源/数据/入场时点/MDE/判据/OOS/kill/累计 N）；必须带 `known_data`（登记时点+已知数据范围）；`by` 必须是人类（agent/llm/auto 拒绝）；`multiple_testing_n` 必须递增且唯一；`entry_time=same_bar` 拒绝 |
| `run --phase is` | 必须已 register；带 `data_as_of`（冻结 as_of）+ artifact + result JSON；artifact 自动算 SHA-256 |
| `run --phase oos` | 必须已有 IS；**OOS 只能一次**；OOS 之后禁止任何 run |
| `decide` | 必须人类；`passed` 必须恰好一次 OOS + `criteria_met=true`；必须有 notes |
| `deploy-request` | 必须 `decided:passed`；非空 files + `tests_passed=True` + `ab_evidence` + notes |
| `deploy-approve` | 必须人类 + `approval_ref`（用户确认记录）；涉及受保护路径（`execution/risk.py`/`stop_monitor.py`/`cash_sweep.py`/`qmt_client`/`qmt_builtin/` 等）必须显式 `--ack-protected` |
| `retire` | 人类确认 + notes |
| `audit` | 重放 hash 链，检测篡改/断链/状态机违规 |

### 用法示例

```bash
# 1) 提出候选（LLM 或人都可以）
python scripts/research_pipeline.py propose --id H20261227_01 \
  --title "示例假设" --source agent --mechanism "机制一句话"

# 2) 人类填好 research_gate JSON（含 multiple_testing_n）并登记
python scripts/research_pipeline.py register --id H20261227_01 \
  --json @/tmp/registration.json --known-data "登记时点+已知数据范围" --by user

# 3) IS → OOS（OOS 仅一次）→ 决定
python scripts/research_pipeline.py run --id H20261227_01 --phase is \
  --artifact logs/xx_is.json --result-json '{"brier":0.19}' --data-as-of 2026-12-25 --actor user
python scripts/research_pipeline.py run --id H20261227_01 --phase oos \
  --artifact logs/xx_oos.json --result-json '{"brier":0.19}' --data-as-of 2026-12-25 --actor user
python scripts/research_pipeline.py decide --id H20261227_01 --verdict passed \
  --by user --notes "预注册判据全部满足" --criteria-met true

# 4) 部署申请 + 人类批准（受保护文件需 --ack-protected）
python scripts/research_pipeline.py deploy-request --id H20261227_01 \
  --files scripts/foo.py --tests-passed --ab-evidence "logs/ab.json 532 passed" --by user --notes "N=xx"
python scripts/research_pipeline.py deploy-approve --id H20261227_01 \
  --by user --approval-ref "2026-12-27 chat approval #1" --notes "批准"

python scripts/research_pipeline.py list
python scripts/research_pipeline.py audit
```

台账默认 `logs/research_pipeline.jsonl`；空台账起步，**不导入历史**（历史在 `logs/multiple_testing_ledger.md` 与各 `research_registration_*.md`；新登记时 `multiple_testing_n` 必须从历史最大值之后顺延并同步登记账本）。

与既有工具的关系：`research_gate.py`（字段校验）→ `claim_ledger.py`（外部事实来源）→ `backtest_evidence.py`（回测口径/文件指纹）→ `conclusion_deps.py`（写库影响结论）→ `multiple_testing_ledger.md`（累计 N）→ 本流水线（状态机/审批/OOS 一次）。

---

## 2. 工程自进化闭环（`scripts/project_evolution.py`）

```
scan(运行信号) → candidate → accepted(人类) → implemented → verified(人类+测试/证据) → promoted(人类: runbook/test/gate/skill/doc) → retired
                       ↘ rejected(人类)
```

### 自动观察输入（只读 `logs/`）

- `daily_health_line.json` 的 `alerts`（QMT/SSH/快照/纸面账本/方向台账/tick 等）；
- 最新 `weekly_data_quality_*.json` 中 `ok=false` 的检查项；
- `conclusion_review_state.json` 中 `needs_review` 的结论；
- `strategy_guard_state.json` 中 watch/retired/unknown 的策略；
- 人工 `add` 的教训/改进候选。

自动扫描只 `candidate`，**不会**自动 accept/implement/promote/改代码；同一语义 alert 归一化去重（数字/日期替换后再 hash），重复 scan 不重复落账。

### 用法

```bash
# 扫描现有信号，生成候选 + 报告
python scripts/project_evolution.py --ledger logs/evolution_ledger.jsonl scan \
  --logs-dir logs --report logs/evolution_backlog.md

# 人工 triage → 实施 → 验证 → 沉淀
python scripts/project_evolution.py accept --id EV-xxxx --by user --notes "立项" --owner "data" --priority P1
python scripts/project_evolution.py implement --id EV-xxxx --by user \
  --files scripts/repair_x.py --commit abc123 --notes "修复+备份"
python scripts/project_evolution.py verify --id EV-xxxx --by user \
  --evidence "pytest 532 passed; 重跑周检 0 错配" --tests-passed
python scripts/project_evolution.py promote --id EV-xxxx --by user \
  --target runbook --artifact docs/runbooks/xxx.md --notes "沉淀为运行手册"
python scripts/project_evolution.py audit
```

初始快照（2026-12-27 扫描）：`docs/evolution_backlog_20261227.md`（14 条候选：健康行告警 9 条、周检 5 项、结论复核 1 条、策略守护 1 条；全部 `candidate`，waiting human triage）。

### 沉淀目标（promoted target）

| target | 用途 |
|---|---|
| `runbook` | 操作手册/检查清单（如 preopen、数据修复、月度调仓） |
| `test` | 把教训变成回归测试（如身份闸门、涨跌停、T+1 开盘） |
| `gate` | 新增机器闸门（失败即 fail-closed） |
| `skill` | 操作技能卡（等价于 Hermes SKILL.md 的受控版本，但只读流程不改交易） |
| `doc` | 研究/架构文档 |

---

## 3. 和 Hermes 的关系

- 借用：skills 渐进披露、memory 沉淀、curator 生命周期（active→stale→archive→restore）、后台自我复盘、可回滚。
- 改造：
  - Hermes 默认 agent 可改/删 skills、skill 可执行任意 Python、后台 review 自由写 memory；
  - 本项目把"自进化"限制为**候选生成 + 人类审批 + 机器验证 + 不可变审计链**；
  - 所有研究假设走 OOS 一次/MDE/多重检验/数据闸门；所有工程改动走 git 精确路径提交 + 测试 + 人审；
  - 不安装 Hermes、不给 QMT/密钥、不自动改策略/风控/执行链。
- 盲区（闸门七）：本流水线只保证流程/证据可审计，不证明假设本身正确，也不自动发现数据污染；数据正确性仍依赖既有三检/闸门/周检。

## 4. 建议节奏

- **每日**：健康行/周检产生候选后跑一次 `project_evolution.py scan`（或人工查看 `docs/evolution_backlog_*.md`）；
- **每周**：triage 新候选 → accept/reject；已修项 verify/promote；跑 `research_pipeline.py audit` + `project_evolution.py audit`；
- **每月**：汇总 `promoted` 数量、重复事故率、未关闭候选清单；新增 1 个研究假设必须走 `research_pipeline.py` 与 `multiple_testing_ledger.md`。
