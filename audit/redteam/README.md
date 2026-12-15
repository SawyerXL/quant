# Red-team audit workspace

This directory is for **read-only** Codex red-team reports on `/root/quant`.

- Codex must not modify production files, config, data, memory, or git.
- Claude Code / the user reviews findings and decides whether to apply any fix.
- Tasks are defined in `/root/quant/AGENTS.md`.
- Model provider: DeepSeek (`deepseek-flash`) via `~/.codex/config.toml`,
  Responses API at `https://api.deepseek.com/v1`, key read from
  `ANTHROPIC_AUTH_TOKEN` (same key as the Claude Code session; never stored
  in config).
- Save Codex's final report here:

```bash
codex exec -C /root/quant --sandbox read-only -c approval_policy=never \
  -o audit/redteam/REPORT_$(date +%Y%m%d).md \
  "Execute the first-round tasks in AGENTS.md and return the report in the required format."
```

Do not pass `.env`, QMT credentials, or live account details to Codex.
