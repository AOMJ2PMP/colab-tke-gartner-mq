Regenerate AI answers using audit feedback as constraints to eliminate hallucinations.

## Input
The user provides the path to the **v1 answers** JSON file:
`$ARGUMENTS`

If no argument given, default to: `cache/answers_Product_or_Service.json`

## Steps

### 1. Regenerate answers with audit constraints
```
python3 scripts/regenerate_answers.py <answers_json>
```
This will:
- Skip answers where audit status is OK or Skipped (copy original unchanged)
- Build **negative constraints** from audit: hallucinated claims, unverified metrics, unverified keywords
- Build **positive constraints**: verified keywords, valid URLs, documented metrics
- Call Perplexity once per question with constraints in the system prompt
- Intentionally omit old answer text to prevent re-hallucination
- Output: `cache/answers_<sheet>_v2.json`

Options:
- `--dry-run` — Print constraints for each question without calling the API
- `--force` — Regenerate ALL answers, even OK ones

### 2. Re-audit v2 answers
```
python3 scripts/audit_answers.py cache/answers_<sheet>_v2.json
```

### 3. Re-translate v2 answers
```
python3 scripts/translate.py cache/answers_<sheet>_v2.json cache/audit_<sheet>_v2.json
```

### 4. Rebuild Excel with v2 data
```
python3 scripts/build_excel.py cache/qa_<sheet>.json cache/answers_<sheet>_v2.json cache/audit_<sheet>_v2.json
```

### 5. Summary report
After regeneration completes, report:
- Answers regenerated vs copied unchanged
- API calls used
- Before/after comparison: re-audit P0 count vs original audit P0 count
- Path to v2 JSON and updated Excel

## What This Fixes
- Hallucinated numbers (99.99%, >1M clusters, etc.)
- Unsupported version claims (v1.30.0-tke.13)
- Citation mismatches (wrong doc URL referenced)

## What This Won't Fix
- **Ask Kevin items** — capability may not exist, no prompt can fix that
- **Push Pavee items** — Perplexity can't cite docs that don't exist yet
- These remain flagged for human action

## Resume Behavior
The script is resume-safe. If interrupted, re-running picks up where it left off. Use `--force` to start fresh.
