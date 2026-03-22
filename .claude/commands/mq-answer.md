---
description: Draft or improve a single Gartner MQ question answer for TKE
allowed-tools: Bash(*), Read(*)
argument-hint: "<question text or Q-number>"
---

Draft a high-quality Gartner MQ answer for TKE based on: $ARGUMENTS

## Steps

1. **Classify** the question into a subsection category (AI/ML, Serverless, Fleet, Security, etc.)

2. **Research** — run a targeted Perplexity search (domain-locked to cloud.tencent.com + tencentcloud.com):
```bash
python3 scripts/research.py --question "$ARGUMENTS"
```

3. **Check** the verified URL registry in CLAUDE.md for relevant pre-verified links.

4. **Draft the answer** following the Answer Generation Flow in CLAUDE.md:
   - Use Perplexity research as PRIMARY source
   - 1-sentence quantified capability claim
   - 2–3 sentences of technical detail (HOW it works, from official docs)
   - Quantified evidence (numbers, SLA %, scale metrics)
   - Verified documentation URL
   - Cross-reference 2025 answer ONLY for internal metrics/numbers

5. **Apply** the relevant 2025 Caution counter-strategy from CLAUDE.md if applicable.

6. **Quality check**:
   - Has a specific number or metric?
   - Has a URL from tencentcloud.com or cloud.tencent.com?
   - No vague adjectives without backing numbers?
   - Mentions international availability if geography-adjacent?
   - 100–250 words?
   - Does NOT claim availability of any NVIDIA GPU models?

7. **Output** the final answer, then a separate section listing any `[⚠️ VERIFY]` items
   that Lux needs to confirm with the product team before submission.
