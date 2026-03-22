"""
iterate_demo.py — Iterative answer refinement demo for 3 questions.

Usage:
    PERPLEXITY_API_KEY=pplx-xxx python3 scripts/iterate_demo.py

Runs up to MAX_ROUNDS of: generate → audit → regenerate
Stops early per question when audit passes (no semantic issues + no unverified metrics).
Prints a round-by-round comparison table at the end.
"""

import json, os, re, time, sys, requests
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────
API_KEY      = os.environ.get("PERPLEXITY_API_KEY", "")
MODEL        = "sonar"
DOMAINS      = ["www.tencentcloud.com", "cloud.tencent.com", "tke-workshop.github.io"]
MAX_ROUNDS   = 3
DEMO_QUESTIONS = [1, 3, 4]   # question numbers to iterate
BASE          = Path(__file__).parent.parent / "cache"

# ── Helpers ───────────────────────────────────────────────────────────────────

def pplx(system: str, user: str, max_tokens: int = 800) -> str:
    """Single Perplexity call. Returns text content."""
    if not API_KEY:
        sys.exit("ERROR: PERPLEXITY_API_KEY not set")
    resp = requests.post(
        "https://api.perplexity.ai/chat/completions",
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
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
    if not resp.ok:
        return f"[API ERROR {resp.status_code}: {resp.text[:200]}]"
    return resp.json()["choices"][0]["message"]["content"].strip()


def generate_answer(q: dict) -> str:
    """Generate a fresh answer from official docs only."""
    system = (
        "You are a technical writer for Tencent Cloud TKE (Tencent Kubernetes Engine). "
        "Answer Gartner Magic Quadrant questionnaire questions using ONLY information from "
        "www.tencentcloud.com and cloud.tencent.com. "
        "Rules:\n"
        "- Lead with a concrete capability claim (include a number/metric if possible)\n"
        "- 2-3 sentences of technical detail (HOW it works)\n"
        "- Include at least one documentation URL from tencentcloud.com or cloud.tencent.com\n"
        "- DO NOT invent statistics not found in official docs\n"
        "- DO NOT claim H100/B200/GB200 GPU availability\n"
        "- Flag uncertain metrics with [⚠️ VERIFY: ...]\n"
        "- Write 100-250 words, English only\n"
        "- No citation brackets like [1][2] in the final answer"
    )
    user = (
        f"Gartner MQ question about TKE:\n\n"
        f"Question: {q['question']}\n"
        f"Guidance: {q.get('guidance', '')}\n"
        f"Character limit: {q.get('char_limit', 2000)}\n\n"
        f"Search official Tencent Cloud docs and write the answer."
    )
    return pplx(system, user, max_tokens=700)


def audit_answer(q: dict, answer: str) -> dict:
    """Audit an answer for factual accuracy. Returns dict with issues list and pass/fail."""
    system = (
        "You are a strict fact-checker for Gartner analyst submissions about TKE. "
        "Check the answer ONLY against official Tencent Cloud documentation at "
        "www.tencentcloud.com and cloud.tencent.com. "
        "Return a JSON object with these keys:\n"
        "  issues: list of strings describing unsupported or hallucinated claims\n"
        "  unverified_metrics: list of specific numbers/percentages not found in docs\n"
        "  good_points: list of claims that ARE well-supported\n"
        "  pass: true if no critical issues, false otherwise\n"
        "Be specific and cite which claim is unsupported. If everything checks out, return pass:true and empty issues."
    )
    user = (
        f"Question: {q['question']}\n\n"
        f"Answer to audit:\n{answer}\n\n"
        f"Search official docs to verify each claim. Return JSON only, no markdown."
    )
    raw = pplx(system, user, max_tokens=600)
    # Extract JSON from response
    try:
        # Strip markdown code fences if present
        clean = re.sub(r"```(?:json)?|```", "", raw).strip()
        return json.loads(clean)
    except Exception:
        # Fallback: treat as issues text
        return {"issues": [raw[:500]], "unverified_metrics": [], "good_points": [], "pass": False}


def regenerate_with_constraints(q: dict, answer: str, audit_result: dict) -> str:
    """Regenerate answer using audit issues as negative constraints."""
    issues     = audit_result.get("issues", [])
    bad_metrics = audit_result.get("unverified_metrics", [])
    good_points = audit_result.get("good_points", [])

    do_not_claim = "\n".join(f"- DO NOT claim: {i}" for i in issues[:5])
    bad_metric_list = "\n".join(f"- DO NOT use metric: {m}" for m in bad_metrics)
    keep_list = "\n".join(f"- KEEP this verified point: {g}" for g in good_points[:3])

    system = (
        "You are rewriting a Gartner MQ answer for TKE. "
        "The previous version had hallucinations identified by an auditor. "
        "Use ONLY information verifiable in official docs at www.tencentcloud.com / cloud.tencent.com. "
        "Obey all constraints below strictly."
    )
    user = (
        f"Question: {q['question']}\n"
        f"Guidance: {q.get('guidance', '')}\n"
        f"Character limit: {q.get('char_limit', 2000)}\n\n"
        f"=== CONSTRAINTS FROM AUDIT ===\n"
        f"{do_not_claim}\n"
        f"{bad_metric_list}\n"
        f"{keep_list}\n\n"
        f"=== PREVIOUS ANSWER (for reference only, do NOT copy) ===\n"
        f"{answer[:600]}\n\n"
        f"Write a fresh answer respecting all constraints. Include one valid tencentcloud.com URL. "
        f"100-250 words. No citation brackets."
    )
    return pplx(system, user, max_tokens=700)


def score_audit(result: dict) -> str:
    """Return a short quality label."""
    if result.get("pass") and not result.get("issues"):
        return "✅ PASS"
    n = len(result.get("issues", []))
    m = len(result.get("unverified_metrics", []))
    return f"❌ {n} issues, {m} bad metrics"


# ── Main demo ─────────────────────────────────────────────────────────────────

def main():
    # Load questions
    with open(BASE / "qa_Product_or_Service.json") as f:
        qa_list = json.load(f)
    qa_map = {q["num"]: q for q in qa_list}

    # Load existing v1 answers as starting point
    with open(BASE / "answers_Product_or_Service.json") as f:
        ans_v1_raw = json.load(f)
    # v1 is a list of dicts
    if isinstance(ans_v1_raw, list):
        ans_v1 = {str(a["num"]): a for a in ans_v1_raw if "num" in a}
    else:
        ans_v1 = ans_v1_raw

    results = {}  # qno -> list of round dicts

    for qno in DEMO_QUESTIONS:
        q = qa_map[qno]
        print(f"\n{'='*60}")
        print(f"Q{qno}: {q['question'][:80]}...")
        print(f"{'='*60}")

        rounds = []

        # Round 0: fresh generation (ignore v1 completely)
        print(f"\n  [Round 1] Generating fresh answer...")
        answer = generate_answer(q)
        print(f"  Answer ({len(answer)} chars): {answer[:200]}...")

        time.sleep(1)

        print(f"  [Round 1] Auditing...")
        audit = audit_answer(q, answer)
        label = score_audit(audit)
        print(f"  Audit: {label}")
        for issue in audit.get("issues", [])[:3]:
            print(f"    • {issue[:120]}")

        rounds.append({"round": 1, "answer": answer, "audit": audit, "label": label})

        # Iterate up to MAX_ROUNDS
        for r in range(2, MAX_ROUNDS + 1):
            if audit.get("pass") and not audit.get("issues"):
                print(f"\n  → Converged after round {r-1}. Stopping.")
                break

            print(f"\n  [Round {r}] Regenerating with audit constraints...")
            time.sleep(1)
            answer = regenerate_with_constraints(q, answer, audit)
            print(f"  Answer ({len(answer)} chars): {answer[:200]}...")

            time.sleep(1)

            print(f"  [Round {r}] Auditing...")
            audit = audit_answer(q, answer)
            label = score_audit(audit)
            print(f"  Audit: {label}")
            for issue in audit.get("issues", [])[:3]:
                print(f"    • {issue[:120]}")

            rounds.append({"round": r, "answer": answer, "audit": audit, "label": label})

        results[qno] = rounds
        time.sleep(2)

    # ── Summary table ─────────────────────────────────────────────────────────
    print(f"\n\n{'='*60}")
    print("DEMO SUMMARY")
    print(f"{'='*60}")
    print(f"{'Q':>3}  {'Round':>5}  {'Result':<30}  {'Answer snippet'}")
    print("-"*90)
    for qno, rounds in results.items():
        for rd in rounds:
            snippet = rd["answer"][:60].replace("\n", " ")
            print(f"{qno:>3}  {rd['round']:>5}  {rd['label']:<30}  {snippet}...")

    # Save demo results
    out = BASE / "iterate_demo_results.json"
    with open(out, "w") as f:
        # Serialize (audit dict may have non-serializable items, filter)
        safe = {}
        for qno, rounds in results.items():
            safe[str(qno)] = [
                {"round": rd["round"], "answer": rd["answer"],
                 "issues": rd["audit"].get("issues", []),
                 "unverified_metrics": rd["audit"].get("unverified_metrics", []),
                 "pass": rd["audit"].get("pass", False),
                 "label": rd["label"]}
                for rd in rounds
            ]
        json.dump(safe, f, ensure_ascii=False, indent=2)
    print(f"\nFull results saved to: {out}")


if __name__ == "__main__":
    main()
