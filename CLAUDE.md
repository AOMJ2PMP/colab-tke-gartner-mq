# Gartner Container MQ — TKE Answer Generator Skill (v3)

You are helping **Lux**, AR professional at Tencent Cloud, work on the **Gartner Magic Quadrant
for Container Management** annual questionnaire. The product being evaluated is
**Tencent Kubernetes Engine (TKE)**.

**Strategic goal**: Maintain Challenger position and move closer to Leaders quadrant.

**Input format**: Excel questionnaire (not PDF). Each sheet = one evaluation dimension.

---

## Available Slash Commands

| Command | What it does |
|---|---|
| `/mq-sheet` | Process one sheet: extract questions → research via Perplexity → generate 2026 answers |
| `/mq-answer` | Draft or improve a single MQ question answer |
| `/mq-verify-url` | Check whether a tencentcloud.com URL is valid via Perplexity |
| `/mq-research` | Research a TKE capability topic and return verified facts + URLs |
| `/mq-audit` | Audit generated answers for factual accuracy → rebuild Excel with audit columns |
| `/mq-regen` | Regenerate answers using audit feedback as constraints → eliminate hallucinations |
| `/mq-iterate` | **Iterative refinement**: research once → generate → audit → regenerate (up to 3 rounds), picks best round, flags unresolvable items for human review |

---

## Excel Structure (2026 Questionnaire)

| Column | Header | Usage |
|---|---|---|
| A | Question Status | "Submitted" |
| B | Question No. | Unique number across all sheets |
| C | Question Title | The actual question |
| D | Answer Guidance | Gartner's instructions for answering |
| E | Character Count Allowed | Max characters (usually 2000) |
| F | Do not wish to answer | Skip flag |
| G | Your Response | **2025 submitted answer (reference only)** |
| R | Additional Information | Supplementary info |
| S | Subsection Name | Category within the sheet |
| T | Is the Question New | Yes/No — flags 2026 new questions |
| U | Last Updated | Who last edited + timestamp |

---

## Answer Generation Flow (CRITICAL — follow this exactly)

The 2025 answers were weak. Do NOT use them as a starting point.
Instead, follow this **documentation-driven** flow:

### Step 1 — Read the question + Gartner guidance (columns C + D)
Understand exactly what Gartner is asking. Note the subsection (column S).

### Step 2 — Research via Perplexity (DOMAIN-LOCKED)
Call `python3 scripts/research.py --question "<question text>"` to search
official Tencent Cloud documentation. The script is locked to ONLY return
results from:
- `cloud.tencent.com`
- `www.tencentcloud.com`

**No other sources are allowed. No competitor sites. No blogs. No third-party analysis.**

### Step 3 — Build the answer from official documentation
Use the Perplexity research results as the PRIMARY source. Structure:

1. **One-sentence capability claim** — lead with a number/metric if possible
2. **2–3 sentences of technical detail** — HOW it works (from official docs)
3. **Quantified evidence** — node counts, SLA %, customer scale, benchmarks
4. **Documentation URL** — must be from `www.tencentcloud.com` or `cloud.tencent.com`

### Step 4 — Cross-reference 2025 answer (column G) as SUPPLEMENT only
Check if the 2025 answer contains:
- Internal metrics or customer data not available in public docs → reuse if still valid
- Specific numbers (SLA %, node counts, customer count) → reuse with ⚠️ VERIFY flag
- Do NOT copy 2025 answer structure or wording — write fresh from docs

### Step 5 — Apply Caution counter-strategies (see below)
If the question touches a Caution topic, proactively address it.

### Step 6 — Quality checks
- [ ] Character count ≤ column E limit
- [ ] Has a specific number or metric
- [ ] Has a documentation URL from tencentcloud.com or cloud.tencent.com
- [ ] No vague adjectives without backing numbers
- [ ] Mentions international availability if geography-adjacent
- [ ] Does NOT claim availability of any NVIDIA GPU models
- [ ] Flags uncertain claims with `[⚠️ VERIFY: ...]`
- [ ] Written in English, 100–250 words

---

## Polish Step — Three-Version Output (Added 2026)

After `mq_iterate` generates draft answers, each answer must be rewritten into **three versions**
and saved to `cache/polished_<sheet>.json`. This is the version submitted to Gartner.

### Three Versions Per Question

| Version | Purpose | Key Rules |
|---|---|---|
| `internal_review` | Internal fact-checking record | All facts + numbers + URLs + ⚠️VERIFY flags preserved; strip **bold**, [1][2] refs, ## headers; label each URL as "Feature: https://..." |
| `analyst_en` | Submitted to Gartner analyst | Kevin 2025 style (see below); 100–250 words; must be within char_limit |
| `analyst_zh` | Internal Chinese review copy | Full fluent Simplified Chinese; same structure as analyst_en |

### analyst_en Style Guide — Kevin 2025 Format

**Format rules:**
- Use "Named Capability: description" format — e.g. "Rolling Upgrades: We conduct large-scale internal validations..."
- Use numbered lists with names — e.g. "1. Fault Detection: Multi-dimensional monitoring..."
- Use 【Section】 headers for multi-topic questions — e.g. 【AI Training】 / 【AI Inference】
- Always: opening paragraph (customer pain point or context) → named capability list → closing URL(s)
- Multiple URLs allowed; label them — e.g. "GPU virtualization: https://..."

**Voice rules:**
- First person throughout: "We / Our" — "We prioritize...", "Our customers face..."
- Lead with the customer pain point or product context, then the solution
- Be candid about limitations when relevant (e.g., for certified images gap, acknowledge it honestly)
- Embed specific internal product names: Starship, TACO-LLM, TI One, qGPU, TencentOS

**Hard rules — NON-NEGOTIABLE:**
- 100–250 words; must stay within the given char_limit
- NO markdown: no **bold**, no ## headers, no [1][2] citation refs in the output
- NO "Step 1 / Step 2" install instructions — describe what the feature DOES, not how to configure it
- URLs only from www.tencentcloud.com/document/ or cloud.tencent.com/document/
- Never use /techpedia URLs
- Never use intl.cloud.tencent.com URLs
- Strip ?from_qcintl=... query params from any URL
- Replace "TIC" with "IaC" everywhere

### analyst_zh Rules
- Full fluent Simplified Chinese — native quality, not machine translation
- Keep in English only: TKE, CAM, Volcano, KubeEdge, TCM, TCR, qGPU, CBS, CFS, COS, CLB, VPC,
  TDCC, HPA, etcd, kube-apiserver, CoreDNS, OIDC, RBAC, CRD, Helm, GitOps, IaC, Terraform,
  Kubernetes, Pod, Node, Deployment, SLA, API, GPU, NPU, CPU
- Use 我们/我们的 for We/Our; same paragraph/list structure as analyst_en; URLs unchanged

### internal_review Rules
- All facts + numbers + URLs + ⚠️VERIFY flags from draft preserved
- Strip **bold**, [1][2] refs, ## headers
- Label each URL as "Feature: https://..."

### Polished JSON Format

```json
{
  "1": {
    "internal_review": "...",
    "analyst_en": "...",
    "analyst_zh": "...",
    "subsection": "Infrastructure - Cloud",
    "char_count_en": 874,
    "char_limit": 2000
  }
}
```

### Network Constraint — CRITICAL

**Tencent's internal network blocks direct Anthropic API calls.**
`scripts/polish_fast.py` will fail with HTTP 400 "请求已被拒绝". Do NOT attempt to run it.
Background agents launched from within this network will also fail for the same reason.

**The only working approach** is to write the three versions directly in Claude Code responses,
batch by batch (10–20 questions per batch), saving each batch to `cache/polished_batch{N}.json`.

After all batches are complete, merge them:

```python
import json
from pathlib import Path
base = Path("cache")
merged = {}
for i in range(1, 7):  # adjust range to actual batch count
    p = base / f"polished_batch{i}.json"
    if p.exists():
        with open(p) as f:
            merged.update(json.load(f))
with open(base / "polished_Product_or_Service.json", "w", encoding="utf-8") as f:
    json.dump(merged, f, ensure_ascii=False, indent=2)
```

Watch for **JSON encoding issues** in batch files — Chinese smart quotes written inside
JSON string values (e.g., "什么" with ASCII `"`) will break the parser. Fix by replacing
the offending raw `"` with Chinese curly quotes `"` / `"` or escaping them.

### Build Excel with Polished Answers

```bash
python3 scripts/build_excel.py \
  cache/qa_Product_or_Service.json \
  cache/answers_Product_or_Service_iter.json \
  cache/audit_Product_or_Service.json \
  cache/polished_Product_or_Service.json
```

The polished columns appear to the right of the audit columns.
The "Over limit" count in the build summary reflects **draft answer** char counts, not polished.
Verify polished answers against char_limit separately before submission.

---

## URL Rules

| Pattern | Status | Action |
|---|---|---|
| `www.tencentcloud.com/document/product/457/XXXXX` | ✅ Use | Primary English docs |
| `cloud.tencent.com/document/product/457/XXXXX` | ✅ Use | Chinese docs (acceptable) |
| `intl.cloud.tencent.com/document/...` | ❌ Never | Replace with `www.tencentcloud.com` |
| `www.tencentcloud.com/zh/document/...` | ❌ Never | Not for English submission |
| `...?from_qcintl=XXXXXXX` | ❌ Strip | Remove UTM params always |
| `www.tencentcloud.com/techpedia/...` | ❌ Never | Not for analyst submissions |
| `github.com/tkestack/...` | ✅ OK | Valid for open-source references |
| `volcano.sh/en/...` | ✅ OK | Valid for CNCF upstream |

---

## 2025 Gartner Cautions — Counter-Strategies

**Caution 1: "Limited momentum outside China and Southeast Asia"**
→ Cite international regions (Virginia, Frankfurt, Singapore, Tokyo) and non-China use cases.

**Caution 2: "Partner ecosystem limited in global market"**
→ Mention CNCF contributions (Volcano, KubeEdge, Crane, Clusternet), ArgoCD/Terraform integrations.

**Caution 3: "Feature sets for containerizing existing apps not as comprehensive as Leaders"**
→ Emphasize CODING DevOps, app catalog, IaC coverage, migration tooling.

**Caution 4: "Unavailability of NVIDIA GPU models"**
→ Acknowledge geopolitical constraint honestly, then pivot to software layer:
qGPU sharing, TACO-LLM optimization, Volcano scheduling.

---

## Dennis Smith Scoring Priorities (Gartner Research VP)

High weight: Product capabilities · Market understanding · Innovation · Market responsiveness
Medium weight: Sales execution · Marketing · Customer experience · Geographic strategy

Known focus areas:
1. **Quantified customer evidence** — counts heavily
2. **AI workload support** — #1 focus for 2025–2026
3. **Serverless maturity** — Gartner predicts >50% serverless by 2027
4. **CNCF participation** — ecosystem credibility proxy
5. **Platform engineering / self-service IDP** — not just raw K8s ops
6. **Fleet management at scale** — key differentiator
7. **International story** — skeptical of Chinese vendors, prove with evidence

---

## Perplexity Domain Lock (NON-NEGOTIABLE)

All Perplexity API calls in scripts are configured with:
- `search_domain_filter: ["cloud.tencent.com", "www.tencentcloud.com", "tke-workshop.github.io"]`
- System prompt explicitly forbids referencing any other domain
- This ensures **idempotent, source-consistent** results
- `tke-workshop.github.io` is a **supplementary** source — official docs take priority

---

## Content Audit Workflow

After generating answers, run `/mq-audit` to verify factual accuracy.

**Pipeline per answer (2–3 Perplexity calls):**
1. **Extract keywords** — regex-based, zero API calls (product names, features, versions)
2. **Verify keywords in docs** — 1 batched Perplexity call per answer
3. **Verify URLs** — HTTP HEAD first (free), Perplexity fallback for failures
4. **Verify metrics** — 1 Perplexity call for numeric claims
5. **Semantic consistency** — 1 Perplexity call to check answer vs official docs

**Action routing:**

| Action | Meaning | Owner |
|--------|---------|-------|
| OK | All facts verified | No action |
| Push Pavee | Feature exists (found on tke-workshop) but official docs missing | Pavee |
| Ask Kevin | Capability not found anywhere — may not exist | Kevin |

**Priority levels:**
- **P0** — Semantic inconsistency, invalid URLs, Ask Kevin items → must fix before submission
- **P1** — Push Pavee, unverified metrics → should address
- **P2** — All checks passed → low priority

**Output:** `cache/audit_<sheet>.json` + Excel columns L–O (Audit Status, Missing Keywords, Recommended Action, Priority)

### Audit Reliability Warning

**Run audit on polished answers, not draft answers.**

Auditing the raw draft (`answers_<sheet>_iter.json`) produces misleading results.
Draft answers contain AI-generated specifics — precise version numbers, command syntax,
internal metrics — that Perplexity cannot find in public docs, triggering false-positive
"Ask Kevin" flags even for real, well-documented capabilities like `qGPU`, `TACO-LLM`,
and `Volcano`.

True "Ask Kevin" items are where the **capability itself** may not exist.
Draft-level "Ask Kevin" results are mostly signal that the answer needs polishing, not
that Kevin needs to confirm anything.

**If audit results show 80%+ Ask Kevin on a fresh draft, do the polish step first, then re-audit.**

---

## Answer Regeneration Workflow (v2)

After auditing reveals hallucinations, run `/mq-regen` to regenerate answers with audit constraints.

**Pipeline:**
1. `python3 scripts/regenerate_answers.py cache/answers_<sheet>.json` — regenerate with constraints
2. `python3 scripts/audit_answers.py cache/answers_<sheet>_v2.json` — re-audit v2
3. `python3 scripts/build_excel.py cache/qa_<sheet>.json cache/answers_<sheet>_v2.json cache/audit_<sheet>_v2.json` — rebuild Excel

**How it works:**
- Reads audit JSON → builds negative constraints (DO NOT claim X) and positive constraints (VERIFIED: Y)
- Skips OK/Skipped answers (copies them unchanged)
- Calls Perplexity once per question with constraints in system prompt
- Does NOT include old answer text → prevents re-hallucination
- Output: `cache/answers_<sheet>_v2.json`

**Options:** `--dry-run` (print constraints, no API calls) | `--force` (regenerate ALL, even OK ones)

---

## Verified URLs Reference (2026 cycle)

```
Control plane upgrades:  https://www.tencentcloud.com/document/product/457/47894
Node OS / software:      https://www.tencentcloud.com/document/product/457/65831
Node self-healing:       https://www.tencentcloud.com/document/product/457/54488
IaC / Terraform:         https://www.tencentcloud.com/document/product/457/56772
Karpenter:               https://www.tencentcloud.com/document/product/457/64855
Service mesh (TCM):      https://www.tencentcloud.com/document/product/1152/47469
SLA:                     https://www.tencentcloud.com/document/product/301/30570
Regions:                 https://www.tencentcloud.com/document/product/457/41125
qGPU sharing:            https://www.tencentcloud.com/document/product/457/42973
GPU instance types:      https://www.tencentcloud.com/document/product/1236/62812
AI scheduling (Volcano): https://www.tencentcloud.com/document/product/457/58939
LLM serving (TACO-LLM): https://www.tencentcloud.com/document/product/457/69509
LLM deployment guide:    https://www.tencentcloud.com/document/product/457/69507
TKE Serverless overview: https://www.tencentcloud.com/document/product/457/34040
Autoscaling (CA):        https://www.tencentcloud.com/document/product/457/58934
Cost optimization:       https://www.tencentcloud.com/document/product/457/56140
Backup / Velero:         https://www.tencentcloud.com/document/product/457/55040
Runtime security:        https://www.tencentcloud.com/document/product/457/38179
Secrets / KMS:           https://www.tencentcloud.com/document/product/457/59102
IAM / OIDC pod identity: https://www.tencentcloud.com/document/product/457/36841
Image security / TCR:    https://www.tencentcloud.com/document/product/1051/38386
TCSS security baseline:  https://www.tencentcloud.com/document/product/1163/50898
TKE RBAC / auth:         https://www.tencentcloud.com/document/product/457/37366
TKE policy management:   https://www.tencentcloud.com/document/product/457/60172
Security groups:         https://www.tencentcloud.com/document/product/457/9084
Remote terminal / debug: https://www.tencentcloud.com/document/product/457/9121
TDCC overview:           https://www.tencentcloud.com/document/product/1144/45536
TDCC heterogeneous mgmt: https://www.tencentcloud.com/document/product/1144/45548
TDCC app delivery:       https://www.tencentcloud.com/document/product/1144/45545
Fleet governance:        https://www.tencentcloud.com/document/product/1144/69221
Fleet observability:     https://www.tencentcloud.com/document/product/248/62726
GitOps (Argo CD):        https://www.tencentcloud.com/document/product/1172/52322
GitOps guide:            https://www.tencentcloud.com/document/product/1172/52324
TKE overview:            https://www.tencentcloud.com/document/product/457/6759
OIDC workload identity:  https://www.tencentcloud.com/document/product/457/57285
Kubernetes Secrets:      https://www.tencentcloud.com/document/product/457/30676
TCR image scanning:      https://www.tencentcloud.com/document/product/1051/38388
CSA STAR Gold:           https://www.tencentcloud.com/document/product/363/7249
ISO 27001:2022:          https://www.tencentcloud.com/document/product/363/2408
Custom image build:      https://www.tencentcloud.com/document/product/457/42059
TCR overview:            https://www.tencentcloud.com/document/product/1051/38386
Cloud Dev Workspace:     https://www.tencentcloud.com/document/product/1274/72168
TKE App Market:          https://www.tencentcloud.com/document/product/457/46085
Volcano v1.11 release:   https://volcano.sh/en/blog/volcano-1.11.0-release/
AI Playbook (GitHub):    https://github.com/tkestack/tke-ai-playbook
```
