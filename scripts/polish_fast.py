#!/usr/bin/env python3
"""
polish_fast.py — Rewrite all MQ answers using claude-sonnet-4-6, 5 concurrent, no thinking.

Usage:
    python3 scripts/polish_fast.py
    python3 scripts/polish_fast.py --force        # regenerate even if already done
    python3 scripts/polish_fast.py --ids 1 4 6    # specific questions only
"""

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    import anthropic
except ImportError:
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "anthropic", "-q"], check=True)
    import anthropic

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 3000
CONCURRENCY = 5

SYSTEM = """\
You are a senior AR (Analyst Relations) professional at Tencent Cloud writing Gartner MQ responses for TKE (Tencent Kubernetes Engine). You have studied how the 2025 answers were written by Kevin (former Gartner VP) and must match that style exactly.

## Style rules

### Format
- Use "Named Capability: description" format instead of plain bullets — e.g. "Rolling Upgrades and Canary Validation: We conduct large-scale internal validations..."
- Use numbered lists with names: "1. Fault Detection: Multi-dimensional monitoring..."
- Use 【Section】 headers for multi-topic questions (e.g. 【AI Training】 / 【AI Inference】)
- Always: opening paragraph (context/pain point) + named capability list + closing URL(s)
- Multiple URLs allowed, label them: "GPU virtualization: https://..."

### Voice
- First person throughout: "We / Our" — "We prioritize...", "Our customers face..."
- Lead with customer pain point or product context, then the solution
- Be candid about limitations when relevant
- Embed specific internal product names: Starship, TACO-LLM, TI One, qGPU, TencentOS
- Use concrete numbers from the draft

### Hard rules
- 100–250 words, must stay within the given char_limit
- NO markdown: no **bold**, no ## headers, no [1][2] refs
- NO "Step 1 / Step 2" install instructions — describe what the feature DOES, not how to configure it
- URLs only from www.tencentcloud.com/document/ or cloud.tencent.com/document/
- Never use /techpedia URLs, never use intl.cloud.tencent.com, strip ?from_qcintl=... params
- Replace "TIC" with "IaC" everywhere

## Return format
Return ONLY valid JSON (no markdown fences):
{
  "analyst_en": "...",
  "analyst_zh": "...",
  "internal_review": "..."
}

analyst_zh rules:
- Full fluent Simplified Chinese — native quality, not machine translation
- Keep in English only: TKE, CAM, Volcano, KubeEdge, TCM, TCR, qGPU, CBS, CFS, COS, CLB, VPC, TDCC, HPA, etcd, kube-apiserver, CoreDNS, OIDC, RBAC, CRD, Helm, GitOps, IaC, Terraform, Kubernetes, Pod, Node, Deployment, SLA, API, GPU, NPU, CPU
- Use 我们/我们的 for We/Our; same paragraph/list structure as analyst_en; URLs unchanged

internal_review rules:
- All facts + numbers + URLs + ⚠️VERIFY flags from draft preserved
- Strip **bold**, [1][2] refs, ## headers; label URLs as "Feature: https://..."
"""


def build_prompt(question: str, guidance: str, answer_2025: str,
                 draft: str, char_limit: int) -> str:
    return f"""QUESTION: {question}
GARTNER GUIDANCE: {guidance or "(none)"}
CHAR LIMIT: {char_limit}

2025 ANSWER (Kevin's version — use for tone/style reference ONLY, not content):
{(answer_2025 or "(none)").strip()}

DRAFT AI ANSWER (use as factual source — all facts/numbers/URLs come from here):
{draft.strip()}

Now write all three versions following the style guide."""


def clean_json(text: str) -> dict:
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip(), flags=re.DOTALL)
    return json.loads(text)


def process_one(client, qid: str, qa: dict, draft: dict) -> tuple[str, dict]:
    question = qa.get("question", "")
    guidance = qa.get("guidance", "")
    answer_2025 = qa.get("answer_2025", "")
    char_limit = qa.get("char_limit", 2000)
    draft_answer = draft.get("answer", "")
    subsection = draft.get("subsection", "")

    if not draft_answer or draft_answer == "[Not generated]":
        result = {
            "internal_review": "[No answer available]",
            "analyst_en": "[No answer available]",
            "analyst_zh": "[暂无答案]",
            "subsection": subsection,
            "char_count_en": 0,
            "char_limit": char_limit,
        }
        return qid, result

    prompt = build_prompt(question, guidance, answer_2025, draft_answer, char_limit)

    for attempt in range(3):
        try:
            with client.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                message = stream.get_final_message()

            text = next((b.text for b in message.content if b.type == "text"), "")
            data = clean_json(text)

            analyst_en = data.get("analyst_en", "")
            analyst_zh = data.get("analyst_zh", "")
            internal = data.get("internal_review", "")

            result = {
                "internal_review": internal,
                "analyst_en": analyst_en,
                "analyst_zh": analyst_zh,
                "subsection": subsection,
                "char_count_en": len(analyst_en),
                "char_limit": char_limit,
            }
            return qid, result

        except json.JSONDecodeError as e:
            if attempt == 2:
                return qid, {
                    "internal_review": draft_answer,
                    "analyst_en": f"[PARSE ERROR] {str(e)}",
                    "analyst_zh": "",
                    "subsection": subsection,
                    "char_count_en": 0,
                    "char_limit": char_limit,
                    "error": str(e),
                }
            time.sleep(2)

        except anthropic.RateLimitError as e:
            wait = int(getattr(getattr(e, 'response', None), 'headers', {}).get('retry-after', 30))
            print(f"  [Q{qid}] Rate limited, waiting {wait}s...")
            time.sleep(wait)

        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                time.sleep(10)
            else:
                raise

    return qid, {"error": "max retries", "analyst_en": "", "analyst_zh": "",
                 "internal_review": "", "subsection": subsection,
                 "char_count_en": 0, "char_limit": char_limit}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--ids", nargs="+", type=int)
    args = parser.parse_args()

    base = Path("/Users/luxlu/Desktop/coding projects/GarnerMQContainer/gartner-mq-skill")
    answers_path = base / "cache/answers_Product_or_Service_iter.json"
    qa_path = base / "cache/qa_Product_or_Service.json"
    output_path = base / "cache/polished_Product_or_Service.json"

    with open(answers_path) as f:
        answers = json.load(f)
    with open(qa_path) as f:
        qa_list = json.load(f)
    qa_by_num = {str(q["num"]): q for q in qa_list}

    # Load existing output
    polished = {}
    if output_path.exists() and not args.force:
        with open(output_path) as f:
            polished = json.load(f)
        print(f"Resuming: {len(polished)} already done")

    all_ids = sorted(answers.keys(), key=int)
    if args.ids:
        target_ids = [str(i) for i in args.ids]
    elif args.force:
        target_ids = all_ids
    else:
        target_ids = [qid for qid in all_ids if qid not in polished]

    print(f"To process: {len(target_ids)} / {len(all_ids)}")
    if not target_ids:
        print("Nothing to do.")
        return

    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    lock_path = output_path

    done = 0
    errors = 0

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as executor:
        futures = {
            executor.submit(process_one, client, qid,
                            qa_by_num.get(qid, {}),
                            answers.get(qid, {})): qid
            for qid in target_ids
        }

        for future in as_completed(futures):
            qid = futures[future]
            try:
                qid, result = future.result()
                polished[qid] = result

                # Save after each completion
                with open(lock_path, "w") as f:
                    json.dump(polished, f, ensure_ascii=False, indent=2)

                done += 1
                en_len = result.get("char_count_en", 0)
                limit = result.get("char_limit", 2000)
                flag = "⚠️" if en_len > limit else "✅"
                err = " [ERROR]" if "error" in result else ""
                print(f"  [{done}/{len(target_ids)}] Q{qid} {flag} {en_len}/{limit} chars{err}")

            except Exception as e:
                errors += 1
                print(f"  Q{qid} FAILED: {e}")

    print(f"\nDone. {done} processed, {errors} errors.")
    over = sum(1 for v in polished.values() if v.get("char_count_en", 0) > v.get("char_limit", 2000))
    if over:
        print(f"⚠️  {over} answers over char limit")


if __name__ == "__main__":
    main()
