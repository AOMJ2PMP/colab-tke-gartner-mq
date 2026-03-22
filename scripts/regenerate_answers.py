#!/usr/bin/env python3
"""
regenerate_answers.py — Audit-guided answer regeneration (v2).

Reads first-pass answers + audit feedback, builds negative/positive constraints,
and regenerates answers via Perplexity with targeted guardrails.

Usage:
    python3 scripts/regenerate_answers.py cache/answers_Product_or_Service.json
    python3 scripts/regenerate_answers.py cache/answers_Product_or_Service.json --dry-run
    python3 scripts/regenerate_answers.py cache/answers_Product_or_Service.json --force
"""

import json
import os
import re
import sys
import time
from pathlib import Path

from logger import setup_logger, ApiCallTimer

log = setup_logger("regenerate")

try:
    import requests
except ImportError:
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "requests", "-q"], check=True)
    import requests

PERPLEXITY_API_KEY = os.environ.get("PERPLEXITY_API_KEY", "")
PERPLEXITY_URL = "https://api.perplexity.ai/chat/completions"
MODEL = "sonar-pro"

ALLOWED_DOMAINS = ["cloud.tencent.com", "www.tencentcloud.com", "tke-workshop.github.io"]

DOMAIN_RESTRICTION = (
    "\nCRITICAL: ONLY cite information from cloud.tencent.com, www.tencentcloud.com, "
    "and tke-workshop.github.io. No other sources. No competitor products. "
    "Every URL must be from these domains."
)


def call_perplexity(query: str, system: str = "") -> str:
    """Call Perplexity with domain filter."""
    if not PERPLEXITY_API_KEY:
        log.error("PERPLEXITY_API_KEY not set")
        return "[ERROR: PERPLEXITY_API_KEY not set]"

    full_system = (system + DOMAIN_RESTRICTION) if system else DOMAIN_RESTRICTION.strip()

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": full_system},
            {"role": "user", "content": query},
        ],
        "max_tokens": 2000,
        "search_domain_filter": ALLOWED_DOMAINS,
    }

    try:
        resp = requests.post(
            PERPLEXITY_URL,
            headers={
                "Authorization": f"Bearer {PERPLEXITY_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=45,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        return f"[RESEARCH ERROR: {e}]"


# ── Constraint builders ─────────────────────────────────────────────────────


def build_negative_constraints(audit: dict) -> list[str]:
    """Extract DO-NOT constraints from audit feedback."""
    constraints = []

    # Semantic issues → direct "DO NOT claim" lines
    semantic = audit.get("semantic", {})
    for issue in semantic.get("issues", []):
        constraints.append(f"DO NOT claim: {issue}")

    # Unverified metrics → "DO NOT use this number"
    for m in audit.get("metrics", []):
        if not m.get("found_in_docs"):
            constraints.append(f"DO NOT use metric: {m['metric']} — not found in official docs")

    # Keywords with action "Ask Kevin" → unverified capability
    for kw in audit.get("keywords", []):
        if kw.get("action") == "Ask Kevin":
            constraints.append(f"DO NOT reference: {kw['keyword']} — not verified in any documentation")

    # Invalid/error URLs → don't reuse them
    for url_entry in audit.get("urls", []):
        if url_entry.get("status") in ("invalid", "error"):
            constraints.append(f"DO NOT use URL: {url_entry['url']} — invalid/unreachable")

    return constraints


def build_positive_constraints(audit: dict) -> list[str]:
    """Extract VERIFIED facts that can safely be reused."""
    constraints = []

    # Verified keywords
    for kw in audit.get("keywords", []):
        if kw.get("action") == "OK":
            constraints.append(f"VERIFIED keyword: {kw['keyword']}")

    # Valid URLs
    for url_entry in audit.get("urls", []):
        if url_entry.get("status") == "valid":
            constraints.append(f"VERIFIED URL: {url_entry['url']}")

    # Verified metrics
    for m in audit.get("metrics", []):
        if m.get("found_in_docs"):
            constraints.append(f"VERIFIED metric: {m['metric']}")

    return constraints


# ── Answer regeneration ──────────────────────────────────────────────────────


def regenerate_answer(qa: dict, audit: dict, kb_context: str) -> dict:
    """Regenerate one answer using audit feedback as constraints."""
    question = qa["question"]
    guidance = qa.get("guidance", "")
    char_limit = qa.get("char_limit", 2000)
    subsection = qa.get("subsection", "")
    is_new = qa.get("is_new", False)

    negative = build_negative_constraints(audit)
    positive = build_positive_constraints(audit)

    system = (
        "You are writing a Gartner Magic Quadrant answer for Tencent Cloud TKE (Tencent Kubernetes Engine). "
        "Write a professional, technical answer in English. "
        "Structure: 1) One-sentence capability claim with a number/metric, "
        "2) 2-3 sentences of technical detail (HOW it works), "
        "3) Quantified evidence, "
        "4) End with the documentation URL. "
        f"Character limit: {char_limit}. Stay under this limit. "
        "Mark uncertain claims with [⚠️ VERIFY: ...]. "
        "Do NOT use vague adjectives without numbers. "
        "Do NOT claim availability of any NVIDIA GPU models. "
        "For GPU topics, focus on software layer: qGPU sharing, TACO-LLM, Volcano scheduling. "
        "When geography-relevant, mention international regions: Virginia, Frankfurt, Singapore, Tokyo. "
        "ONLY reference URLs from tencentcloud.com or cloud.tencent.com."
    )

    # Append audit feedback to system prompt
    if negative:
        system += (
            "\n\nAUDIT FEEDBACK from previous attempt — these were identified as errors:\n"
            + "\n".join(f"- {c}" for c in negative)
        )

    if positive:
        system += (
            "\n\nVERIFIED FACTS you can safely use:\n"
            + "\n".join(f"- {c}" for c in positive)
        )

    system += (
        "\n\nIMPORTANT: If you cannot verify a claim from official documentation, OMIT it entirely. "
        "Never invent numbers, percentages, or version strings."
    )

    # Build user prompt — intentionally excludes old answer text to avoid re-hallucination
    prompt_parts = [
        f"Question: {question}",
        f"Gartner guidance: {guidance}" if guidance else "",
        f"\nBackground knowledge:\n{kb_context[:1000]}" if kb_context else "",
        f"\nWrite the complete answer now. Stay under {char_limit} characters.",
    ]
    prompt = "\n".join(p for p in prompt_parts if p)

    result = call_perplexity(prompt, system=system)

    # Extract verify items
    verify_items = re.findall(r'\[⚠️ VERIFY:\s*([^\]]+)\]', result)

    answer = result.strip()

    return {
        "answer": answer,
        "url": "",  # let the answer's own URL stand
        "char_count": len(answer),
        "is_new": is_new,
        "verify_items": verify_items,
        "subsection": subsection,
        "regen_from": "audit-v2",
        "negative_constraints": len(negative),
        "positive_constraints": len(positive),
    }


# ── Subsection context (reused from generate_answers.py) ────────────────────

# Import subsection mapping from generate_answers if available
try:
    from generate_answers import SUBSECTION_MAP, get_subsection_context
except ImportError:
    SUBSECTION_MAP = {}

    def get_subsection_context(subsection: str, knowledge_base: dict) -> str:
        """Fallback: return all KB entries if mapping unavailable."""
        parts = []
        for key, val in knowledge_base.items():
            result = val.get("result", "")
            if result and not result.startswith("ERROR"):
                parts.append(f"[{key}]: {result[:400]}")
            if len(parts) >= 5:
                break
        return "\n\n".join(parts)


# ── Main ─────────────────────────────────────────────────────────────────────


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/regenerate_answers.py <answers_json> [--dry-run] [--force]")
        print("Example: python3 scripts/regenerate_answers.py cache/answers_Product_or_Service.json")
        sys.exit(1)

    answers_path = Path(sys.argv[1])
    dry_run = "--dry-run" in sys.argv
    force = "--force" in sys.argv

    if not answers_path.exists():
        log.error(f"File not found: {answers_path}")
        sys.exit(1)

    # Derive related file paths from naming convention
    safe_name = answers_path.stem.replace("answers_", "")
    audit_path = Path("cache") / f"audit_{safe_name}.json"
    qa_path = Path("cache") / f"qa_{safe_name}.json"
    kb_path = Path("cache/knowledge_base.json")
    v2_path = Path("cache") / f"answers_{safe_name}_v2.json"

    # Load all inputs
    log.info(f"Loading answers: {answers_path}")
    with open(answers_path, encoding="utf-8") as f:
        answers = json.load(f)

    if not audit_path.exists():
        log.error(f"Audit file not found: {audit_path}")
        log.error("Run audit first: python3 scripts/audit_answers.py " + str(answers_path))
        sys.exit(1)
    log.info(f"Loading audit: {audit_path}")
    with open(audit_path, encoding="utf-8") as f:
        audits = json.load(f)

    qa_map = {}
    if qa_path.exists():
        log.info(f"Loading QA: {qa_path}")
        with open(qa_path, encoding="utf-8") as f:
            qa_all = json.load(f)
        qa_map = {str(q["num"]): q for q in qa_all}
    else:
        log.warning(f"QA file not found: {qa_path} — will use limited context")

    knowledge_base = {}
    if kb_path.exists():
        with open(kb_path, encoding="utf-8") as f:
            knowledge_base = json.load(f)

    # Load existing v2 answers (resume-safe)
    v2_answers = {}
    if v2_path.exists() and not force:
        with open(v2_path, encoding="utf-8") as f:
            v2_answers = json.load(f)
        log.info(f"Resuming: {len(v2_answers)} v2 answers already generated")

    # Counters
    total = len(answers)
    skipped = 0
    copied = 0
    regenerated = 0
    api_calls = 0

    log.info(f"Processing {total} answers (dry_run={dry_run}, force={force})")

    for i, (qnum, ans_data) in enumerate(sorted(answers.items(), key=lambda x: int(x[0])), 1):
        # Skip already done (resume)
        if qnum in v2_answers and not force:
            log.info(f"  [{i}/{total}] Q{qnum} — CACHED (v2)")
            continue

        audit = audits.get(qnum, {})
        overall_status = audit.get("overall_status", "")

        # SKIP if audit says OK or Skipped (unless --force)
        if overall_status in ("OK", "Skipped") and not force:
            log.info(f"  [{i}/{total}] Q{qnum} — {overall_status}, copying original")
            v2_answers[qnum] = ans_data
            copied += 1
            # Save after each (resume-safe)
            with open(v2_path, "w", encoding="utf-8") as f:
                json.dump(v2_answers, f, ensure_ascii=False, indent=2)
            continue

        # Build constraints
        negative = build_negative_constraints(audit)
        positive = build_positive_constraints(audit)

        if dry_run:
            log.info(f"  [{i}/{total}] Q{qnum} — {overall_status} | {len(negative)} neg, {len(positive)} pos constraints")
            for c in negative:
                log.info(f"    [-] {c}")
            for c in positive:
                log.info(f"    [+] {c}")
            skipped += 1
            continue

        # Get QA context
        qa = qa_map.get(qnum, {"question": ans_data.get("answer", "")[:200], "char_limit": 2000})
        subsection = ans_data.get("subsection", qa.get("subsection", ""))
        qa["subsection"] = subsection
        qa["is_new"] = ans_data.get("is_new", False)

        kb_context = get_subsection_context(subsection, knowledge_base) if subsection else ""

        # Regenerate
        log.info(f"  [{i}/{total}] Q{qnum}: {qa.get('question', '')[:60]}...")
        log.info(f"    Constraints: {len(negative)} negative, {len(positive)} positive")

        with ApiCallTimer(log, f"regen:Q{qnum}") as t:
            v2_data = regenerate_answer(qa, audit, kb_context)
            t["response_len"] = v2_data.get("char_count", 0)

        api_calls += 1
        regenerated += 1
        v2_answers[qnum] = v2_data

        over = " OVER LIMIT" if v2_data["char_count"] > qa.get("char_limit", 2000) else ""
        log.info(f"    → {v2_data['char_count']} chars{over} | {len(v2_data['verify_items'])} verify items")

        # Save after each answer (resume-safe)
        with open(v2_path, "w", encoding="utf-8") as f:
            json.dump(v2_answers, f, ensure_ascii=False, indent=2)

        # Rate limit
        time.sleep(1)

    # ── Summary ──────────────────────────────────────────────────────────────
    log.info(f"\n{'='*60}")
    if dry_run:
        log.info("DRY RUN — no API calls made")
        log.info(f"  Would regenerate: {total - skipped - copied}")
        log.info(f"  Would copy (OK/Skipped): {copied}")
    else:
        log.info(f"REGENERATION COMPLETE: {v2_path}")
        log.info(f"  Total:        {len(v2_answers)}")
        log.info(f"  Regenerated:  {regenerated}")
        log.info(f"  Copied (OK):  {copied}")
        log.info(f"  API calls:    {api_calls}")

        # Quality summary
        verify_count = sum(1 for v in v2_answers.values() if v.get("verify_items"))
        ready = len(v2_answers) - verify_count
        log.info(f"  Ready:        {ready}")
        log.info(f"  Need verify:  {verify_count}")

    log.info(f"{'='*60}")

    if not dry_run:
        log.info("\nNext steps:")
        log.info(f"  1. Re-audit:   python3 scripts/audit_answers.py {v2_path}")
        log.info(f"  2. Translate:  python3 scripts/translate.py {v2_path} cache/audit_{safe_name}_v2.json")
        log.info(f"  3. Excel:      python3 scripts/build_excel.py cache/qa_{safe_name}.json {v2_path} cache/audit_{safe_name}_v2.json")


if __name__ == "__main__":
    main()
