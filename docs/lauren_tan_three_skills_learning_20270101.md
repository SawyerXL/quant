# 学习：土豆姐（Lauren Tan / @poteto）的三个基础 Skill（2027-01-01）

## 来源与边界

- 出处：Lauren Tan 2026-12-28 X 帖（status 2137630422595231887）及后续
  pstack / 演讲《All Code Is Slop (Except Mine)》的多篇中文与英文解读。
- 本机 WebFetch 对 github / x.com 等域名被网络策略拦截，以下来自
  WebSearch 多源摘要；**三个 skill 的原始文件未公开**，社区仓库
  （Potato-skill、potato-skills、elemental-agent-skills 等）均为第三方反推，
  不是原文；pstack 公开仓库截至 2026-12-29 仍是 58 skills / 23 playbooks /
  24 principles 的形态，并没有这三个目录。

## 三个基础 skill

| Skill | 文件 | 她的一句话定义 |
|---|---|---|
| `/design-principles` | `PRINCIPLES.md` | durable principles that you use to make decisions（冲突时明确谁优先、为什么） |
| `/project-goals` | `GOALS.md` | how do you measure success of the overall project and its subsystems?（含数值阈值与验收标准） |
| `/empirical-research` | （规则） | research new asks and ideas against your principles and skills, empirically checked（用实验/测量检验，不是让模型自评） |

核心：不写越来越长的操作手册，而是把**价值取舍、成功度量、实证检验**
三件事说清楚，让 agent 在边界内自己拿主意。她强调早期人必须在场把
principles/goals 打磨清楚；积累足够并做过 eval 后再放权。

## pstack 的工程方法（背景）

- pstack（`cursor/plugins/pstack`，MIT）：单入口 `/poteto-mode` 路由到
  22–23 个 playbook 与 24 条 `principle-*`；多模型评审面板
  （`/interrogate`、`/arena`）、并行分工（`/swarm`）、裁决轨迹
  （`/show-me-your-work`）、纠错固化（`/correct`）。
- 四条方法论：①间接提示词（只给目标/验收/证据，不微操过程）；
  ②一次一问挖盲区；③同一错误出现第二次就固化成 lint/类型/测试/结构，
  不往 AGENTS.md 堆 prose；④不信任自评——看真实产物与独立验证。
- 相关实践：注释从 65,824 行删到 1,227 行、lint 从 7 条涨到 167 条、
  月提 2,000–3,000 PR、撤回率约 0.5%（来源为演讲/报道转述，未独立核验）。
- 五条最高原则：prove it works / attack the premise / subtract before you add /
  never block on the human / guard the context window。

## 对我们项目的映射

我们其实已有这三层的雏形，但分散且 prose 很重：

- `design-principles` ≈ `CLAUDE.md` 的闸门与架构原则（fail-closed、
  数据三查、无静默跳过、CB 腿独立、QMT 内置唯一通道、单写入方、
  参数变更需 A/B+用户确认）。
- `project-goals` ≈ 各子系统的数值验收：30/70 回测年化 ~10.6%、
  Sharpe ~1.33、DD −14.66%；数据质量周检 0 FAIL；研究 N 单调、OOS 仅一次、
  MDE 先行；自动化链（篮子同步/快照/对账/健康行）逐环可观测。
- `empirical-research` ≈ `scripts/research_pipeline.py` + 预注册模板 +
  OOS 一次 + MDE + 红队，已经机械化。

**可借鉴的改进（待用户批准后再动）**：
1. 把 `CLAUDE.md` 里反复出现的 prose 规则收敛为 `PRINCIPLES.md`（少而硬）
   + `GOALS.md`（每个子系统可量化验收）+ 一份 empirical-research 流程卡；
   其余规则尽量下沉到测试/健康行/cron/守卫脚本，删掉重复 prose。
2. 每次新需求先过三问：是否违反原则？目标/验收阈值是什么？如何实证检验？
   对应我们的 research_pipeline 预注册与红队审计。
3. 保持“同一错误犯两次 → 写成测试/健康行检查”，不再无限加文档条目；
   对现有闸门做一次“哪些真正被机械执行、哪些只是文字”的盘点。
4. 三个 skill 文件未公开，不照抄社区版本；只吸收方法，结合本仓库改造。

## 来源

- https://github.com/jacky4kb/Potato-skill
- https://github.com/LeeDD100/potato-skills
- https://github.com/zzzhangjian/code-distilled
- https://github.com/yushi-javatoai/cursor-pstack-zh-CN
- https://juejin.cn/post/7724265264532340755
- https://developer.aliyun.com/article/1795739
- https://dev.to/moruku36/i-read-potetos-pstack-shift-from-22-playbooks-to-3-skills-principles-goals-and-empirical-4e9p
- https://dev.to/frankchu/i-built-potetos-3-elemental-agent-skills-2j4h
- https://github.com/MoizIbnYousaf/ai-agent-skills/blob/fab159cead2f1033cacfc85517592ab2f6a13dc5/skills/empirical-research/NOTICE.md
- https://m.163.com/dy/article/LB7VMVGD0519EA27.html
- https://juejin.cn/post/7719155516652044323
