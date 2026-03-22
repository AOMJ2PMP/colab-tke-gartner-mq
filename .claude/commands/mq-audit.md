Audit AI-generated MQ answers for factual accuracy against official documentation.

## Input
The user provides the path to an answers JSON file:
`$ARGUMENTS`

If no argument given, default to: `cache/answers_Product_or_Service.json`

## Steps

### 1. Run the content audit
```
python3 scripts/audit_answers.py <answers_json>
```
This will:
- Extract technical keywords from each answer (zero API calls)
- Verify keywords exist in official docs (1 batched Perplexity call per answer)
- Verify all URLs via HTTP HEAD (free) with Perplexity fallback
- Verify numeric claims against documentation
- Run semantic consistency check
- Output: `cache/audit_<sheet_name>.json`

### 2. Rebuild Excel with audit columns
Once audit completes, rebuild the tracker Excel with audit data:
```
python3 scripts/build_excel.py cache/qa_<sheet>.json cache/answers_<sheet>.json cache/audit_<sheet>.json
```
This adds 4 new columns (L–O): Audit Status, Missing Keywords, Recommended Action, Priority.

### 3. Summary report
After both scripts complete, report to the user:
- Total answers audited
- Breakdown: OK / Issues Found / Critical
- Priority distribution: P0 / P1 / P2
- **Push Pavee** list: questions where product exists but official docs are missing
- **Ask Kevin** list: questions where the capability may not exist
- Path to the updated Excel file

## Action Routing
| Action | Meaning | Who |
|--------|---------|-----|
| OK | All facts verified against official docs | No action needed |
| Push Pavee | Product/feature exists (found on tke-workshop) but official docs missing | Pavee to update tencentcloud.com docs |
| Ask Kevin | Capability not found in any source — may not exist | Kevin to confirm if feature is real |

## Resume Behavior
The audit script is resume-safe. If interrupted, re-running will pick up where it left off.
