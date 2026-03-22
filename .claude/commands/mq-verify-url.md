---
description: Check whether one or more tencentcloud.com URLs are valid using Perplexity
allowed-tools: Bash(*)
argument-hint: "<url1> [url2] [url3] ..."
---

Verify the following URLs: $ARGUMENTS

For each URL:

1. Check against the known-bad patterns in CLAUDE.md:
   - `zh` subdomain → flag immediately, suggest `www.tencentcloud.com` equivalent
   - `intl.cloud.tencent.com` → flag, suggest `www.tencentcloud.com` equivalent
   - `?from_qcintl=` parameter → flag, strip and use base URL
   - `techpedia/` path → flag as needs-manual-check

2. For URLs that pass pattern check, run Perplexity verification:
```bash
python3 scripts/research.py --verify-url "$URL"
```

3. Check against the pre-verified URL table in CLAUDE.md.

4. Output a table:

| URL | Status | Notes / Replacement |
|-----|--------|---------------------|
| ... | ✅/❌/⚠️ | ... |
