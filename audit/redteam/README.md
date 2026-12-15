# Red-team audit workspace

This directory is for **read-only** Codex red-team reports on `/root/quant`.

- Codex must not modify production files, config, data, memory, or git.
- Claude Code / the user reviews findings and decides whether to apply any fix.
- Tasks are defined in `/root/quant/AGENTS.md`.
- Save Codex's final report here manually or via shell redirection:

```bash
# after Codex is authenticated
codex exec -C /root/quant --sandbox read-only -a never \
  "Execute the first-round tasks in AGENTS.md and return the report in the required format." \
  > audit/redteam/REPORT_$(date +%Y%m%d).md
```

Do not pass `.env`, QMT credentials, or live account details to Codex.
