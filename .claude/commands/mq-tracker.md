---
description: Full pipeline — extract ALL sheets from Excel, research, write 2026 answers
allowed-tools: Bash(*), Read(*), Write(*)
argument-hint: <excel_path>
---

Run the full Gartner MQ year-over-year tracker pipeline on an Excel questionnaire.

Arguments: $ARGUMENTS
(Expected: path to Excel file, e.g. `../questionnaire.xlsx`)

## Phase 1 — List and extract all sheets

```bash
python3 scripts/extract_qa.py "$EXCEL_PATH" --all
```

This produces `cache/qa_<sheet_name>.json` for each sheet and `cache/qa_all.json` for everything.

## Phase 2 — Build knowledge base and verify URLs

```bash
python3 scripts/research.py --build-cache
```

Then batch-verify URLs found in 2025 answers:
```bash
python3 scripts/research.py --batch-verify cache/qa_all.json
```

## Phase 3 — Generate 2026 answers sheet by sheet

For each sheet, follow the Answer Generation Flow in CLAUDE.md:
1. Read question + Gartner guidance
2. Research via Perplexity (domain-locked to cloud.tencent.com + tencentcloud.com)
3. Build answer from official docs (NOT from 2025 answer)
4. Cross-reference 2025 answer only for internal metrics
5. Apply Caution counter-strategies
6. Quality check all answers

Save per-sheet to `cache/answers_<sheet_name>.json`.

## Phase 4 — Report summary

After all sheets are done, report:
- Total questions per sheet
- New questions count per sheet
- ✅ Ready vs ⚠️ Verify counts
- All ⚠️ VERIFY items grouped by sheet
- Character count warnings
