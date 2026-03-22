#!/usr/bin/env python3
"""
polish_answers.py — Rewrite AI-generated answers into three versions using Claude API.

Reads  : cache/answers_<sheet>_iter.json  (existing AI answers as fact source)
         cache/qa_<sheet>.json             (questions, guidance, 2025 answers)
Writes : cache/polished_<sheet>.json

Output per question:
  internal_review  — preserves URLs + ⚠️ VERIFY flags; includes source citations inline
  analyst_en       — clean English for Gartner analyst; no markdown noise
  analyst_zh       — Chinese translation of analyst_en

Usage:
    python3 scripts/polish_answers.py cache/answers_Product_or_Service_iter.json
    python3 scripts/polish_answers.py cache/answers_Product_or_Service_iter.json --dry-run
    python3 scripts/polish_answers.py cache/answers_Product_or_Service_iter.json --force
    python3 scripts/polish_answers.py cache/answers_Product_or_Service_iter.json --ids 1 4 6
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

try:
    import anthropic
except ImportError:
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "anthropic", "-q"], check=True)
    import anthropic

# ── Constants ────────────────────────────────────────────────────────────────
MODEL = "claude-opus-4-6"
MAX_TOKENS = 4096

# ── Prompt helpers ────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are a senior analyst at Tencent Cloud helping prepare responses to the Gartner \
Magic Quadrant for Container Management questionnaire. The product is \
Tencent Kubernetes Engine (TKE).

Your job is to rewrite AI-generated draft answers into polished, human-sounding text \
that a Gartner analyst wants to read. You have three tasks per answer:

TASK A — INTERNAL REVIEW version
- Keep ALL verified facts, URLs, and ⚠️ VERIFY flags from the draft
- Strip **bold markdown**, [1][2] reference numbers, and ## section headers
- Add inline source citations as plain parenthetical text, e.g. (Source: https://...)
- This version is for internal team review before submission

TASK B — ANALYST FINAL (EN) version
- Write for a Gartner analyst: confident, concise, no jargon overload
- 100–250 words. Lead with the strongest capability claim + a number/metric.
- 2–4 sentences of technical substance. End with one documentation URL only.
- NO markdown formatting (**bold**, ## headers, bullet-list overuse)
- NO [1][2] reference noise
- NO "Step 1 / Step 2" manual-style lists
- DO use natural flowing prose. DO cite specific numbers.
- Tone: like a well-prepared AR professional briefing a senior analyst
- Address the Gartner guidance/question directly; do not wander

TASK C — ANALYST FINAL (ZH) version
- Translate Task B output into Simplified Chinese
- Keep all product names (TKE, CAM, Volcano, etc.) in English
- Keep all URLs as-is
- Natural, professional Chinese prose (not machine-translated stiffness)

Return ONLY valid JSON (no markdown fences) with exactly these keys:
{
  "internal_review": "...",
  "analyst_en": "...",
  "analyst_zh": "..."
}
"""


def build_user_prompt(question: str, guidance: str, answer_2025: str,
                      draft_answer: str, char_limit: int) -> str:
    parts = [
        f"QUESTION: {question}",
        f"GARTNER GUIDANCE: {guidance or '(none provided)'}",
        f"CHARACTER LIMIT FOR ANALYST FINAL: {char_limit}",
        "",
        "2025 REFERENCE ANSWER (human-written by Kevin, use for tone reference ONLY):",
        (answer_2025 or "(none)").strip(),
        "",
        "DRAFT AI ANSWER (use as the factual source — all facts/URLs come from here):",
        draft_answer.strip(),
    ]
    return "\n".join(parts)


# ── Post-processing ────────────────────────────────────────────────────────────

def strip_markdown_noise(text: str) -> str:
    """Remove **bold**, [1][2] refs, ## headers from analyst-final versions."""
    # Strip **bold** / *italic*
    text = re.sub(r'\*{1,3}([^*]+)\*{1,3}', r'\1', text)
    # Strip [1] [2] reference numbers
    text = re.sub(r'\[\d+\]', '', text)
    # Strip ## headers → just the text
    text = re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)
    # Strip ` code ` fences
    text = re.sub(r'`([^`]+)`', r'\1', text)
    # Collapse multiple blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def clean_internal(text: str) -> str:
    """For internal review: only strip [1][2] refs and ## headers, keep bold."""
    text = re.sub(r'\[\d+\]', '', text)
    text = re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


# ── Core logic ────────────────────────────────────────────────────────────────

def polish_one(client: anthropic.Anthropic, qnum: int, qa: dict,
               draft: dict, dry_run: bool) -> dict:
    """Return polished dict for one question."""
    question = qa.get("question", "")
    guidance = qa.get("guidance", "")
    answer_2025 = qa.get("answer_2025", "")
    char_limit = qa.get("char_limit", 2000)
    draft_answer = draft.get("answer", "")

    if dry_run:
        print(f"  [DRY RUN] Q{qnum}: would call Claude API")
        return {
            "internal_review": f"[DRY RUN] {draft_answer[:200]}...",
            "analyst_en": f"[DRY RUN] {draft_answer[:200]}...",
            "analyst_zh": "[DRY RUN] 中文版本",
            "subsection": draft.get("subsection", ""),
            "char_count_en": 0,
            "char_limit": char_limit,
        }

    user_content = build_user_prompt(question, guidance, answer_2025,
                                     draft_answer, char_limit)

    for attempt in range(3):
        try:
            with client.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                thinking={"type": "adaptive"},
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_content}],
            ) as stream:
                message = stream.get_final_message()

            # Extract text from response
            response_text = ""
            for block in message.content:
                if block.type == "text":
                    response_text = block.text
                    break

            # Parse JSON
            # Sometimes Claude wraps in ```json ... ``` — strip that
            cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', response_text.strip(), flags=re.DOTALL)
            data = json.loads(cleaned)

            internal = clean_internal(data.get("internal_review", ""))
            analyst_en = strip_markdown_noise(data.get("analyst_en", ""))
            analyst_zh = data.get("analyst_zh", "")

            return {
                "internal_review": internal,
                "analyst_en": analyst_en,
                "analyst_zh": analyst_zh,
                "subsection": draft.get("subsection", ""),
                "char_count_en": len(analyst_en),
                "char_limit": char_limit,
            }

        except json.JSONDecodeError as e:
            print(f"    JSON parse error on attempt {attempt+1}: {e}")
            if attempt == 2:
                # Return raw on failure
                return {
                    "internal_review": draft_answer,
                    "analyst_en": f"[PARSE ERROR] {response_text[:500]}",
                    "analyst_zh": "",
                    "subsection": draft.get("subsection", ""),
                    "char_count_en": 0,
                    "char_limit": char_limit,
                    "error": str(e),
                }
            time.sleep(2)

        except anthropic.RateLimitError as e:
            retry_after = int(getattr(e.response.headers, 'get', lambda k, d: d)('retry-after', 60))
            print(f"    Rate limited. Waiting {retry_after}s...")
            time.sleep(retry_after)

        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                print(f"    Server error {e.status_code}. Waiting 10s...")
                time.sleep(10)
            else:
                raise

    return {
        "internal_review": draft_answer,
        "analyst_en": "[ERROR: max retries exceeded]",
        "analyst_zh": "",
        "subsection": draft.get("subsection", ""),
        "char_count_en": 0,
        "char_limit": char_limit,
        "error": "max retries exceeded",
    }


def main():
    parser = argparse.ArgumentParser(description="Polish MQ answers into 3 versions via Claude API")
    parser.add_argument("answers_json", help="Path to answers iter JSON (e.g. cache/answers_Product_or_Service_iter.json)")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be done, no API calls")
    parser.add_argument("--force", action="store_true", help="Regenerate all questions even if already polished")
    parser.add_argument("--ids", nargs="+", type=int, help="Only polish specific question IDs")
    args = parser.parse_args()

    answers_path = Path(args.answers_json)
    if not answers_path.exists():
        print(f"Error: {answers_path} not found")
        sys.exit(1)

    # Derive QA path from answers path
    sheet_name = answers_path.stem.replace("answers_", "").replace("_iter", "").replace("_v2", "")
    qa_path = answers_path.parent / f"qa_{sheet_name}.json"
    output_path = answers_path.parent / f"polished_{sheet_name}.json"

    if not qa_path.exists():
        print(f"Error: QA file not found at {qa_path}")
        sys.exit(1)

    print(f"Loading answers from: {answers_path}")
    print(f"Loading Q&A from:     {qa_path}")
    print(f"Output will be:       {output_path}")

    with open(answers_path, encoding="utf-8") as f:
        answers = json.load(f)

    with open(qa_path, encoding="utf-8") as f:
        qa_list = json.load(f)

    # Build QA lookup by question number
    qa_by_num = {str(qa["num"]): qa for qa in qa_list}

    # Load existing polished output if any
    polished = {}
    if output_path.exists() and not args.force:
        with open(output_path, encoding="utf-8") as f:
            polished = json.load(f)
        print(f"Resuming: {len(polished)} already polished")

    # Determine which questions to process
    all_ids = sorted(answers.keys(), key=lambda x: int(x))
    if args.ids:
        target_ids = [str(i) for i in args.ids]
    elif args.force:
        target_ids = all_ids
    else:
        target_ids = [qid for qid in all_ids if qid not in polished]

    print(f"Questions to polish: {len(target_ids)} / {len(all_ids)}")
    if not target_ids:
        print("Nothing to do.")
        sys.exit(0)

    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))

    for i, qid in enumerate(target_ids, 1):
        draft = answers.get(qid, {})
        qa = qa_by_num.get(qid, {})
        subsection = draft.get("subsection", "")

        print(f"\n[{i}/{len(target_ids)}] Q{qid} — {subsection}")
        print(f"  Question: {qa.get('question', '')[:80]}...")

        result = polish_one(client, int(qid), qa, draft, args.dry_run)
        polished[qid] = result

        if not args.dry_run:
            # Save after each answer
            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(polished, f, ensure_ascii=False, indent=2)

            en_len = result.get("char_count_en", 0)
            limit = result.get("char_limit", 2000)
            status = "✅" if en_len <= limit else f"⚠️ over ({en_len}/{limit})"
            print(f"  Saved. EN chars: {en_len}/{limit} {status}")

    if args.dry_run:
        print(f"\n[DRY RUN] Would save {len(polished)} answers to {output_path}")
    else:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(polished, f, ensure_ascii=False, indent=2)
        print(f"\n✅ Done. Polished {len(target_ids)} answers → {output_path}")
        over_limit = sum(1 for v in polished.values()
                         if v.get("char_count_en", 0) > v.get("char_limit", 2000))
        if over_limit:
            print(f"   ⚠️  {over_limit} answers over character limit — review before submission")


if __name__ == "__main__":
    main()
