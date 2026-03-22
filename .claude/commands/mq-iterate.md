Iterative answer refinement: research once → generate → audit → regenerate (up to 3 rounds per question).

## Key design

Unlike `/mq-regen` (which uses pre-existing audit JSON), `/mq-iterate` does everything in a single loop:
1. **Research once** — fetches official docs context per question (stored, reused across all rounds)
2. **Generate** — writes answer from research context only
3. **Audit** — checks answer against the *same* cached research context (prevents audit drift)
4. **If issues found** → regenerate with audit constraints, re-audit, repeat
5. **Pick best round** — the round with fewest issues (not necessarily the last round)
6. **Flag unresolvable** — questions still failing after 3 rounds get `[Human Review Required]`

## Input
`$ARGUMENTS` — comma-separated question numbers, or empty to run all P0 questions

Examples:
- `/mq-iterate` → runs all P0 (Ask Kevin) questions from last audit
- `/mq-iterate 1,3,4` → runs questions 1, 3, 4 only

## Steps

### 1. Run iteration
```
PERPLEXITY_API_KEY=$PERPLEXITY_API_KEY python3 scripts/mq_iterate.py --questions $ARGUMENTS
```

If no arguments, omit `--questions` to auto-select P0 questions:
```
PERPLEXITY_API_KEY=$PERPLEXITY_API_KEY python3 scripts/mq_iterate.py
```

Options:
- `--sheet SHEET` — sheet name (default: Product_or_Service)
- `--max-rounds N` — max iterations per question (default: 3)

### 2. Audit the output
```
python3 scripts/audit_answers.py cache/answers_<sheet>_iter.json
```

### 3. Rebuild Excel with iterated answers
```
python3 scripts/build_excel.py cache/qa_<sheet>.json cache/answers_<sheet>_iter.json cache/audit_<sheet>_iter.json
```

## Output files
- `cache/answers_<sheet>_iter.json` — best answer per question with convergence metadata
- `cache/iterate_log_<sheet>_<timestamp>.json` — full round-by-round trace

## What to expect
- **~3 rounds to converge** for questions with well-documented capabilities
- **Does not converge** for true capability gaps (NPDPlus specifics, custom metrics) — these are correctly flagged for Kevin/Pavee review
- **Audit drift prevention**: reusing the same research context means the same facts are checked every round

## After iterate completes
Report:
- Questions converged vs flagged for human review
- Best round distribution (e.g., "12 converged at round 2, 5 at round 3")
- List of `[Human Review Required]` questions with remaining issues
- Path to iter.json and updated Excel
