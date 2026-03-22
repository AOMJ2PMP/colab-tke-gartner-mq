---
description: Process one Excel sheet — extract questions, research via Perplexity, generate 2026 answers
allowed-tools: Bash(*), Read(*), Write(*)
argument-hint: <excel_path> --sheet "<sheet name>"
---

Process a single sheet from the Gartner MQ questionnaire Excel file.

Arguments: $ARGUMENTS
(Expected: path to Excel file and sheet name, e.g. `../questionnaire.xlsx --sheet "Product or Service"`)

Parse the arguments: the Excel path and the --sheet name.

## Phase 1 — Extract Q&A from Excel sheet

```bash
python3 scripts/extract_qa.py "$EXCEL_PATH" --sheet "$SHEET_NAME"
```

This produces `cache/qa_<sheet_name>.json` with fields:
num, sheet, subsection, question, guidance, char_limit, answer_2025, is_new, additional_info, last_updated.

Read the output JSON to get the list of questions.

## Phase 2 — Research via Perplexity (domain-locked)

For each question (or batch by subsection), run targeted research:

```bash
python3 scripts/research.py --question "<question text>"
```

**IMPORTANT**: The research script is locked to cloud.tencent.com and www.tencentcloud.com ONLY.
No other domains will be searched.

Also run the knowledge base cache builder if not already cached:
```bash
python3 scripts/research.py --build-cache
```

## Phase 3 — Generate 2026 answers

For EVERY question in the sheet, follow the Answer Generation Flow in CLAUDE.md:

1. Read question + guidance
2. Use Perplexity research results as PRIMARY source
3. Build answer from official documentation (NOT from 2025 answer)
4. Cross-reference 2025 answer only for internal metrics/numbers
5. Apply Caution counter-strategies where relevant
6. Quality check: char limit, URL validity, no vague claims, ⚠️ VERIFY flags

Save all answers to `cache/answers_<sheet_name>.json` in this format:
```json
{
  "1": {
    "answer": "...",
    "url": "https://www.tencentcloud.com/document/product/457/...",
    "char_count": 450,
    "is_new": false,
    "verify_items": ["item needing confirmation"],
    "subsection": "Infrastructure - Cloud"
  }
}
```

## Phase 4 — Report summary

After completing all answers, report:
- Total questions processed / new questions count
- Count of ✅ Ready vs ⚠️ Verify needed answers
- Questions where no documentation was found (need manual input)
- Character count warnings (any answers over limit)
- List of ⚠️ VERIFY items that need product team confirmation
