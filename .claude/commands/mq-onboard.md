New teammate onboarding: set up environment and run the full pipeline from scratch.

## What this skill does

Guides a new teammate through the complete setup and execution of the MQ answer generation pipeline — from zero to a final Excel file. Claude will check each prerequisite, run each step, and pause only when human input is genuinely required (e.g., obtaining an API key or the input Excel file).

## Arguments

`$ARGUMENTS` — optional sheet name (default: `Product or Service`)

Example:
- `/mq-onboard` → runs with default sheet "Product or Service"
- `/mq-onboard "Innovation"` → runs with sheet "Innovation"

---

## Steps

### Step 0 — Greet and explain

Tell the user what's about to happen:
> "I'll walk you through the full MQ pipeline setup. This takes about 30–60 minutes (most of that is the iterate step running in the background). I'll check each prerequisite and run each step automatically — I'll pause when I need something from you."

---

### Step 1 — Create required local directories

These directories are git-ignored (not in the repo) but are needed for the pipeline to write its output:

```bash
mkdir -p cache logs output input
```

Confirm all four directories exist, then proceed.

---

### Step 2 — Check Python version

```bash
python3 --version
```

If Python < 3.8, stop and tell the user to install Python 3.8+.

---

### Step 3 — Install dependencies

```bash
pip install -r requirements.txt
```

Confirm both `requests` and `openpyxl` installed successfully.

---

### Step 4 — Check for Perplexity API key

```bash
echo $PERPLEXITY_API_KEY
```

If empty or not set:
- Tell the user: "You need a Perplexity API key. Ask Lux or the AR team for one."
- Instruct them: "Run `export PERPLEXITY_API_KEY=pplx-xxxxxxxxxxxxxxxxx` in your terminal, then re-run `/mq-onboard`."
- **Stop here** until the key is set.

If set, confirm: "✅ PERPLEXITY_API_KEY is set."

---

### Step 5 — Check for input Excel

```bash
ls input/
```

If `input/TKE_MQ_2026.xlsx` does not exist:
- Tell the user: "The input Excel questionnaire is missing. Place the file at `input/TKE_MQ_2026.xlsx`. Ask Lux or the AR team for the file — it comes from Gartner each year."
- **Stop here** until the file exists.

If it exists, confirm: "✅ Input Excel found."

---

### Step 6 — Extract questions

```bash
python3 scripts/extract_qa.py input/TKE_MQ_2026.xlsx --sheet "$ARGUMENTS"
```

Where `$ARGUMENTS` is the sheet name (default: `Product or Service`).

After running, check that `cache/qa_<sheet>.json` was created and report how many questions were extracted.

---

### Step 7 — Run iterative answer generation

Tell the user this step takes ~20–30 minutes and will run in the background.

```bash
python3 scripts/mq_iterate.py --workers 4
```

Wait for it to complete. While it runs, show periodic status updates by tailing the log:

```bash
tail -n 5 logs/iterate_Product_or_Service_*.log 2>/dev/null | tail -5
```

After completion, report:
- How many questions converged
- How many are flagged `[Human Review Required]`
- Path to `cache/answers_<sheet>_iter.json`

---

### Step 8 — Polish step (human + Claude required)

Explain the situation honestly:

> "The next step is the Polish step — converting draft answers into three versions (internal_review, analyst_en, analyst_zh). This cannot be automated via script because Tencent's internal network blocks direct Anthropic API calls (HTTP 400). Instead, we do this together in this Claude Code session."
>
> "Here's what we'll do: I'll read the draft answers and write all three versions in batches of 10–20 questions. Each batch gets saved to `cache/polished_batch{N}.json`. When all batches are done, I'll merge them automatically."
>
> "Do you want to start the Polish step now, or come back to it later?"

If the user wants to proceed now:
- Read `cache/answers_<sheet>_iter.json`
- Process in batches of 15 questions, saving each to `cache/polished_batch{N}.json`
- Follow the three-version format exactly as specified in CLAUDE.md (internal_review / analyst_en / analyst_zh)
- After all batches, run the merge:

```python
import json
from pathlib import Path
base = Path("cache")
merged = {}
for i in range(1, 20):  # generous upper bound
    p = base / f"polished_batch{i}.json"
    if p.exists():
        with open(p) as f:
            merged.update(json.load(f))
sheet_slug = "$ARGUMENTS".replace(" ", "_")
out = base / f"polished_{sheet_slug}.json"
with open(out, "w", encoding="utf-8") as f:
    json.dump(merged, f, ensure_ascii=False, indent=2)
print(f"Merged {len(merged)} questions → {out}")
```

If the user wants to skip for now:
- Tell them: "No problem. When you're ready, just continue this conversation and say 'start the polish step' and I'll pick up from here."

---

### Step 9 — Build final Excel

Only run this after `cache/polished_<sheet>.json` exists.

```bash
SHEET_SLUG=$(echo "$ARGUMENTS" | tr ' ' '_')
python3 scripts/build_excel.py \
  cache/qa_${SHEET_SLUG}.json \
  cache/answers_${SHEET_SLUG}_iter.json \
  cache/audit_${SHEET_SLUG}.json \
  cache/polished_${SHEET_SLUG}.json
```

If `cache/audit_<sheet>.json` doesn't exist yet, omit it:

```bash
python3 scripts/build_excel.py \
  cache/qa_${SHEET_SLUG}.json \
  cache/answers_${SHEET_SLUG}_iter.json \
  cache/polished_${SHEET_SLUG}.json
```

Report the output file path and confirm it was created successfully.

---

### Step 10 — Final summary

Print a summary table:

```
✅ Setup complete!

| Step                | Status        |
|---------------------|---------------|
| Python + deps       | ✅ Ready       |
| API key             | ✅ Set         |
| Input Excel         | ✅ Found       |
| Questions extracted | ✅ N questions |
| Answers generated   | ✅ N/85 done   |
| Polish              | ✅ / ⏳ Pending |
| Final Excel         | ✅ output/...  |
```

Remind them:
- The final Excel is at `output/TKE_MQ_2026_<sheet>.xlsx`
- Next steps: human review of `[Human Review Required]` items, then submit to Gartner portal
- For questions about individual answers: use `/mq-answer`
- For fact-checking: use `/mq-audit`

---

## Error handling

- If any script exits with a non-zero code, show the last 20 lines of output and suggest a fix.
- If `cache/` directory doesn't exist, create it: `mkdir -p cache logs output input`
- If Perplexity returns 429 (rate limit), wait 30 seconds and retry once.
- If JSON merge fails due to encoding errors, scan for problematic characters: look for unescaped `"` inside Chinese string values and replace with `"` / `"`.
