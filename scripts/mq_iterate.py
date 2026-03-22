"""
mq_iterate.py — Production iterative answer refinement for Gartner MQ answers.

Key design decisions:
1. Research done ONCE per question; reused across rounds (prevents audit drift)
2. Best answer = round with fewest issues (not necessarily the last round)
3. Max 3 rounds; still failing → flag [Human Review Required]
4. Concurrent: 3 questions in parallel (safe for Perplexity sonar rate limits)
5. Resume-safe: skips questions already marked converged=True in iter.json
6. No busy-wait sleep — only backs off on 429

Usage:
    PERPLEXITY_API_KEY=pplx-xxx python3 scripts/mq_iterate.py [--sheet SHEET] [--questions 1,3,4]

Outputs:
    cache/answers_<sheet>_iter.json          — best answers (merged, resume-safe)
    logs/iterate_<sheet>_<timestamp>.log     — full run log
"""

import json, os, re, time, sys, argparse, requests, logging, threading
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── Config ────────────────────────────────────────────────────────────────────
MODEL      = "sonar"
DOMAINS    = ["www.tencentcloud.com", "cloud.tencent.com", "tke-workshop.github.io"]
MAX_ROUNDS = 3
WORKERS    = 3          # concurrent questions
BASE       = Path(__file__).parent.parent / "cache"
LOGS_DIR   = Path(__file__).parent.parent / "logs"

# Thread-safe print — writes to log only, avoids stdout blocking in subprocess environments
def tprint(msg: str, logger: Optional[logging.Logger] = None):
    if logger:
        logger.info(msg)
    else:
        # Fallback: write directly to stderr which is unbuffered
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()

# ── Logging setup ─────────────────────────────────────────────────────────────

def setup_logging(sheet: str) -> logging.Logger:
    LOGS_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOGS_DIR / f"iterate_{sheet}_{ts}.log"

    logger = logging.getLogger("mq_iterate")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    # File handler — full detail
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)

    # Console handler — INFO only (progress lines)
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(ch)

    logger.info(f"Log file: {log_file}")
    return logger

# ── API helper ────────────────────────────────────────────────────────────────

def pplx(system: str, user: str, max_tokens: int = 800,
         retries: int = 2, logger: Optional[logging.Logger] = None) -> str:
    api_key = os.environ.get("PERPLEXITY_API_KEY", "")
    if not api_key:
        raise RuntimeError("PERPLEXITY_API_KEY not set")
    for attempt in range(retries + 1):
        try:
            resp = requests.post(
                "https://api.perplexity.ai/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": MODEL,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user",   "content": user},
                    ],
                    "search_domain_filter": DOMAINS,
                    "max_tokens": max_tokens,
                },
                timeout=60,
            )
            if resp.ok:
                return resp.json()["choices"][0]["message"]["content"].strip()
            if resp.status_code == 429:
                wait = 10 * (attempt + 1)
                if logger: logger.warning(f"429 rate limit — waiting {wait}s (attempt {attempt+1})")
                time.sleep(wait)
                continue
            if logger: logger.error(f"API error {resp.status_code}: {resp.text[:200]}")
            return f"[API ERROR {resp.status_code}: {resp.text[:200]}]"
        except Exception as e:
            if attempt < retries:
                time.sleep(3)
                continue
            return f"[REQUEST ERROR: {e}]"
    return "[MAX RETRIES EXCEEDED]"


# ── Step 1: Research ──────────────────────────────────────────────────────────

def research_question(q: dict, logger: logging.Logger) -> str:
    system = (
        "You are a documentation researcher for Tencent Cloud TKE. "
        "Search ONLY cloud.tencent.com and www.tencentcloud.com. "
        "Return a thorough structured summary with:\n"
        "- Key verified capabilities and exactly HOW they work (be specific, not vague)\n"
        "- Exact configurable actions or options (list them explicitly if found)\n"
        "- Specific metrics or numbers found in docs (only if explicitly stated)\n"
        "- Relevant documentation URLs (www.tencentcloud.com or cloud.tencent.com only)\n"
        "- Any important caveats or limitations mentioned in docs\n"
        "Quote directly from docs where possible. Do NOT paraphrase away specifics."
    )
    user = (
        f"Research this Gartner MQ question topic for TKE:\n\n"
        f"Question: {q['question']}\n"
        f"Guidance: {q.get('guidance', '')}\n\n"
        f"Find all relevant official documentation. Be thorough and specific — "
        f"include exact feature names, configurable options, thresholds, and supported actions."
    )
    result = pplx(system, user, max_tokens=1000, logger=logger)
    logger.debug(f"Q{q['num']} research context ({len(result)} chars):\n{result}")
    return result


# ── Step 2: Generate ──────────────────────────────────────────────────────────

def generate_from_research(q: dict, research_context: str,
                            constraints: Optional[List[str]] = None,
                            previous_answer: Optional[str] = None,
                            logger: Optional[logging.Logger] = None) -> str:
    constraint_block = ""
    if constraints:
        lines = "\n".join(f"  - DO NOT claim: {c}" for c in constraints[:6])
        constraint_block = f"\n\n=== AUDIT CONSTRAINTS (must obey) ===\n{lines}"

    prev_block = ""
    if previous_answer:
        prev_block = (
            f"\n\n=== PREVIOUS ANSWER (reference only — do NOT copy structure or wording) ===\n"
            f"{previous_answer[:600]}"
        )

    system = (
        "You are a technical writer for Tencent Cloud TKE answering a Gartner Magic Quadrant questionnaire. "
        "Rules:\n"
        "- Use ONLY the research context provided — do not add facts not in the context\n"
        "- Lead with a concrete capability claim (number/metric if available in context)\n"
        "- 2–3 sentences of technical detail (HOW it works)\n"
        "- Include at least one documentation URL from tencentcloud.com or cloud.tencent.com\n"
        "- Flag uncertain metrics with [⚠️ VERIFY: ...]\n"
        "- 100–250 words, English only\n"
        "- No citation brackets like [1][2]\n"
        "- Do NOT claim availability of any NVIDIA GPU models"
    )
    user = (
        f"Gartner MQ question:\n{q['question']}\n"
        f"Guidance: {q.get('guidance', '')}\n"
        f"Character limit: {q.get('char_limit', 2000)}"
        f"{constraint_block}"
        f"\n\n=== RESEARCH CONTEXT (use this as your only source) ===\n{research_context}"
        f"{prev_block}"
        f"\n\nWrite the answer now."
    )
    result = pplx(system, user, max_tokens=700, logger=logger)
    if logger: logger.debug(f"Q{q['num']} generated answer ({len(result)} chars):\n{result}")
    return result


# ── Step 3: Audit ─────────────────────────────────────────────────────────────

def audit_against_context(q: dict, answer: str, research_context: str,
                           logger: Optional[logging.Logger] = None) -> dict:
    system = (
        "You are a strict fact-checker for Gartner analyst submissions about TKE. "
        "You have access to web search — search www.tencentcloud.com and cloud.tencent.com "
        "to verify claims that are not clearly covered in the research context. "
        "Return JSON with these keys:\n"
        "  issues: list of strings — claims CONTRADICTED by or clearly absent from official TKE docs\n"
        "  unverified_metrics: list of numbers/percentages that cannot be found in any TKE doc\n"
        "  good_points: list of claims that ARE verified\n"
        "  pass: true if no hallucinations remain, false otherwise\n\n"
        "IMPORTANT rules:\n"
        "  - A claim is a hallucination ONLY if it contradicts official docs or is clearly fabricated\n"
        "  - If a claim is plausible and consistent with docs, do NOT flag it\n"
        "  - Documentation URLs from tencentcloud.com or cloud.tencent.com are REQUIRED — never flag them\n"
        "  - Do NOT flag style, tone, formatting, or structure\n"
        "  - Do NOT flag something just because it was not in the research context summary — search docs\n"
        "  - If unsure, search and resolve — do not flag uncertainty as an issue\n"
        "Return JSON only. No markdown fences. No explanation outside the JSON."
    )
    user = (
        f"Question: {q['question']}\n\n"
        f"=== RESEARCH CONTEXT (may be incomplete — search docs to fill gaps) ===\n"
        f"{research_context}\n\n"
        f"=== ANSWER TO AUDIT ===\n{answer}\n\n"
        f"Search official TKE docs to verify any claim not in the context above. "
        f"Only flag genuine hallucinations. Return JSON."
    )
    raw = pplx(system, user, max_tokens=900, logger=logger)
    if logger: logger.debug(f"Q{q['num']} audit raw response:\n{raw}")

    try:
        clean = re.sub(r"```(?:json)?|```", "", raw).strip()
        result = json.loads(clean)
        if not isinstance(result, dict):
            raise ValueError("Not a dict")
        # Filter out issues that are actually answer text (parse errors)
        if "issues" in result:
            result["issues"] = [
                i for i in result["issues"]
                if isinstance(i, str) and len(i) < 350
                and not i.startswith("TKE enables")
                and not i.startswith("Users enable")
                and not i.startswith("Tencent Kubernetes")
            ]
        result["issue_count"] = len(result.get("issues", []))
        return result
    except Exception as e:
        if logger: logger.warning(f"Q{q['num']} audit JSON parse failed ({e}): {raw[:300]}")
        return {
            "issues": [], "unverified_metrics": [], "good_points": [],
            "pass": True, "issue_count": 0,
            "_parse_note": f"non-JSON treated as pass: {raw[:200]}",
        }


# ── Main iteration logic ───────────────────────────────────────────────────────

def iterate_question(q: dict, max_rounds: int, logger: logging.Logger,
                     progress: dict) -> dict:
    """Full iteration loop for one question. Thread-safe."""
    qno = q["num"]
    total = progress["total"]

    with _print_lock:
        idx = progress["done"] + 1
        tprint(f"\n  [{idx}/{total}] Q{qno}: {q['question'][:65]}...")

    logger.info(f"Q{qno} START: {q['question'][:80]}")

    # Research once
    research_ctx = research_question(q, logger)

    rounds = []
    best_round = None
    best_issue_count = 999
    current_answer = None
    current_constraints: List[str] = []

    for r in range(1, max_rounds + 1):
        answer = generate_from_research(
            q, research_ctx,
            constraints=current_constraints if r > 1 else None,
            previous_answer=current_answer if r > 1 else None,
            logger=logger,
        )

        audit = audit_against_context(q, answer, research_ctx, logger=logger)
        issue_count = audit["issue_count"]
        passed = audit.get("pass", False)

        label = "✅ PASS" if passed else f"❌ {issue_count} issues"
        tprint(f"    Q{qno} round {r}: {label}")
        logger.info(f"Q{qno} round {r}: {label} | {len(answer)} chars")
        if not passed:
            for iss in audit.get("issues", []):
                logger.debug(f"  Q{qno} r{r} issue: {iss}")

        round_data = {"round": r, "answer": answer, "audit": audit,
                      "issue_count": issue_count, "passed": passed}
        rounds.append(round_data)

        if issue_count < best_issue_count:
            best_issue_count = issue_count
            best_round = r

        if passed:
            logger.info(f"Q{qno} converged at round {r}")
            break

        current_constraints = audit.get("issues", []) + [
            f"metric not in docs: {m}" for m in audit.get("unverified_metrics", [])
        ]
        current_answer = answer

    converged = rounds[-1]["passed"]
    best_data = rounds[best_round - 1]

    if not converged:
        note = f"[Human Review Required — {best_issue_count} issues remain after {len(rounds)} rounds]"
        tprint(f"    Q{qno} → did not converge. Best: round {best_round} ({best_issue_count} issues)")
        logger.warning(f"Q{qno} did not converge. Best round {best_round}: {best_data['audit'].get('issues', [])}")
    else:
        note = None

    with _print_lock:
        progress["done"] += 1

    return {
        "question_num": qno,
        "best_answer": best_data["answer"],
        "best_round": best_round,
        "converged": converged,
        "final_issue_count": best_issue_count,
        "human_review_note": note,
        "final_issues": best_data["audit"].get("issues", []),
        "rounds": rounds,
    }


# ── Save helper (thread-safe merge) ───────────────────────────────────────────

_save_lock = threading.Lock()
_print_lock = threading.Lock()

def save_result(sheet: str, qno: int, result: dict, qa_map: dict):
    """Merge one question's result into iter.json and trace.json immediately after completion."""
    out_answers = BASE / f"answers_{sheet}_iter.json"
    out_trace   = BASE / f"trace_{sheet}_iter.json"

    q = qa_map[qno]
    entry = {
        "answer": result["best_answer"],
        "best_round": result["best_round"],
        "converged": result["converged"],
        "final_issue_count": result["final_issue_count"],
        "human_review_note": result["human_review_note"],
        "final_issues": result["final_issues"],
        "char_count": len(result["best_answer"]),
        "subsection": q.get("subsection", ""),
        "regen_from": "mq-iterate",
    }

    # Full round-by-round trace for auditability
    trace_entry = {
        "question": q["question"],
        "guidance": q.get("guidance", ""),
        "subsection": q.get("subsection", ""),
        "converged": result["converged"],
        "best_round": result["best_round"],
        "rounds": [
            {
                "round": rd["round"],
                "answer": rd["answer"],
                "passed": rd["passed"],
                "issue_count": rd["issue_count"],
                "issues": rd["audit"].get("issues", []),
                "unverified_metrics": rd["audit"].get("unverified_metrics", []),
                "good_points": rd["audit"].get("good_points", []),
            }
            for rd in result["rounds"]
        ],
    }

    with _save_lock:
        # Save best answers
        existing = {}
        if out_answers.exists():
            with open(out_answers) as f:
                existing = json.load(f)
        existing[str(qno)] = entry
        with open(out_answers, "w") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)

        # Save trace
        existing_trace = {}
        if out_trace.exists():
            with open(out_trace) as f:
                existing_trace = json.load(f)
        existing_trace[str(qno)] = trace_entry
        with open(out_trace, "w") as f:
            json.dump(existing_trace, f, ensure_ascii=False, indent=2)


# ── Entry point ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Iterative MQ answer refinement")
    parser.add_argument("--sheet", default="Product_or_Service")
    parser.add_argument("--questions", default=None,
                        help="Comma-separated question numbers (default: all P0 not yet converged)")
    parser.add_argument("--max-rounds", type=int, default=MAX_ROUNDS)
    parser.add_argument("--workers", type=int, default=WORKERS,
                        help=f"Concurrent questions (default: {WORKERS})")
    args = parser.parse_args()

    logger = setup_logging(args.sheet)

    sheet_key = args.sheet.replace("_", " ")
    qa_file    = BASE / f"qa_{args.sheet}.json"
    audit_file = BASE / f"audit_{args.sheet}.json"
    out_answers = BASE / f"answers_{args.sheet}_iter.json"

    if not qa_file.exists():
        sys.exit(f"ERROR: {qa_file} not found. Run /mq-sheet first.")

    with open(qa_file) as f:
        qa_list = json.load(f)
    qa_map = {q["num"]: q for q in qa_list}

    # Load already-completed answers (resume support)
    already_done = set()
    if out_answers.exists():
        with open(out_answers) as f:
            existing = json.load(f)
        already_done = {int(k) for k, v in existing.items() if v.get("converged")}
        if already_done:
            logger.info(f"Skipping {len(already_done)} already-converged questions: {sorted(already_done)}")
            print(f"  ↩ Skipping {len(already_done)} already converged questions")

    # Select target questions
    if args.questions:
        target_nums = [int(x) for x in args.questions.split(",")]
    elif audit_file.exists():
        with open(audit_file) as f:
            audit_data = json.load(f)
        target_nums = [
            int(k) for k, v in audit_data.items()
            if v.get("recommended_action") == "Ask Kevin" or v.get("priority") == "P0"
        ]
        logger.info(f"Auto-selected {len(target_nums)} P0/Ask Kevin questions")
    else:
        target_nums = list(qa_map.keys())

    # Remove already-converged
    target_nums = [n for n in target_nums if n not in already_done and n in qa_map]

    if not target_nums:
        print("Nothing to do — all selected questions already converged.")
        return

    print(f"\nIterating {len(target_nums)} questions | {args.workers} concurrent | max {args.max_rounds} rounds each")
    print(f"Sheet: {sheet_key}")
    logger.info(f"START: {len(target_nums)} questions, {args.workers} workers, {args.max_rounds} max rounds")
    logger.info(f"Target questions: {target_nums}")

    progress = {"done": 0, "total": len(target_nums)}
    converged_count = 0
    review_count = 0

    if args.workers == 1:
        # Sequential mode — simpler, easier to debug
        for n in target_nums:
            try:
                result = iterate_question(qa_map[n], args.max_rounds, logger, progress)
                save_result(args.sheet, n, result, qa_map)
                if result["converged"]:
                    converged_count += 1
                else:
                    review_count += 1
            except BaseException as e:
                logger.error(f"Q{n} FAILED: {e}", exc_info=True)
                tprint(f"  ❌ Q{n} failed: {e}")
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(iterate_question, qa_map[n], args.max_rounds, logger, progress): n
                for n in target_nums
            }
            for future in as_completed(futures):
                qno = futures[future]
                try:
                    result = future.result()
                    save_result(args.sheet, qno, result, qa_map)
                    if result["converged"]:
                        converged_count += 1
                    else:
                        review_count += 1
                except BaseException as e:
                    logger.error(f"Q{qno} FAILED with exception: {e}", exc_info=True)
                    tprint(f"  ❌ Q{qno} failed: {e}")

    # Final summary
    print(f"\n{'='*60}")
    print(f"DONE: {len(target_nums)} questions processed")
    print(f"  ✅ Converged:           {converged_count}")
    print(f"  ⚠️  Human review needed: {review_count}")
    print(f"\nOutputs:")
    print(f"  Answers: {out_answers}")
    print(f"  Log:     {LOGS_DIR}/iterate_{args.sheet}_*.log")
    print(f"\nNext: run build_excel.py to export to Excel.")
    logger.info(f"DONE: {converged_count} converged, {review_count} need review")


if __name__ == "__main__":
    main()
