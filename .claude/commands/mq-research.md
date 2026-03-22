---
description: Research a TKE capability topic — returns verified facts + URLs from Tencent Cloud docs only
allowed-tools: Bash(*)
argument-hint: "<topic e.g. 'qGPU GPU sharing' or 'TDCC fleet management'>"
---

Research TKE capability: $ARGUMENTS

Run targeted Perplexity research (domain-locked to cloud.tencent.com + tencentcloud.com):

```bash
python3 scripts/research.py --topic "$ARGUMENTS"
```

**IMPORTANT**: Results come ONLY from cloud.tencent.com and www.tencentcloud.com.
No competitor sites, no third-party sources.

Return results in this format:

## Topic: $ARGUMENTS

### Key Facts
- [fact 1 with source URL]
- [fact 2 with source URL]
- [fact 3 with source URL]

### Verified Documentation URLs
| URL | Description | Status |
|-----|-------------|--------|
| ... | ... | ✅/⚠️ |

### Recent Updates (2024–2026)
[Any new features, version changes, or CNCF news relevant to this topic]

### Suggested Answer Additions vs. 2025
[What's new that should be added to update a 2025 MQ answer on this topic]

### [⚠️ VERIFY] Items
[Anything found that needs internal product team confirmation before using in a Gartner answer]
