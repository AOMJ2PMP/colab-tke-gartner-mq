#!/usr/bin/env python3
"""
generate_answers.py — Batch generate 2026 MQ answers for all questions in a sheet.

Reads qa JSON + knowledge_base, calls Perplexity for additional research per subsection,
then generates structured answers.

Usage:
    python3 scripts/generate_answers.py cache/qa_Product_or_Service.json
"""

import json
import os
import re
import sys
import time
from pathlib import Path

from logger import setup_logger, ApiCallTimer

log = setup_logger("generate")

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

# Pre-verified URLs by topic
VERIFIED_URLS = {
    "control_plane": "https://www.tencentcloud.com/document/product/457/35312",
    "control_plane_upgrade": "https://www.tencentcloud.com/document/product/457/47894",
    "node_os": "https://www.tencentcloud.com/document/product/457/65831",
    "node_selfheal": "https://www.tencentcloud.com/document/product/457/54488",
    "iac_terraform": "https://www.tencentcloud.com/document/product/457/56772",
    "karpenter": "https://www.tencentcloud.com/document/product/457/64855",
    "service_mesh": "https://www.tencentcloud.com/document/product/1152/47469",
    "sla": "https://www.tencentcloud.com/document/product/301/30570",
    "regions": "https://www.tencentcloud.com/document/product/457/41125",
    "qgpu": "https://www.tencentcloud.com/document/product/457/42973",
    "gpu_instances": "https://www.tencentcloud.com/document/product/1236/62812",
    "volcano": "https://www.tencentcloud.com/document/product/457/58939",
    "taco_llm": "https://www.tencentcloud.com/document/product/457/69509",
    "llm_deploy": "https://www.tencentcloud.com/document/product/457/69507",
    "serverless": "https://www.tencentcloud.com/document/product/457/34040",
    "autoscaling": "https://www.tencentcloud.com/document/product/457/58934",
    "cost": "https://www.tencentcloud.com/document/product/457/56140",
    "backup": "https://www.tencentcloud.com/document/product/457/55040",
    "runtime_security": "https://www.tencentcloud.com/document/product/457/38179",
    "secrets": "https://www.tencentcloud.com/document/product/457/59102",
    "iam": "https://www.tencentcloud.com/document/product/457/36841",
    "tcr": "https://www.tencentcloud.com/document/product/1051/38386",
    "tdcc": "https://www.tencentcloud.com/document/product/1144/45536",
    "tdcc_hetero": "https://www.tencentcloud.com/document/product/1144/45548",
    "tdcc_app": "https://www.tencentcloud.com/document/product/1144/45545",
    "fleet_gov": "https://www.tencentcloud.com/document/product/1144/69221",
    "fleet_obs": "https://www.tencentcloud.com/document/product/248/62726",
    # tke-workshop supplementary
    "workshop_ai_training": "https://tke-workshop.github.io/ai-training/",
    "workshop_ai_inference": "https://tke-workshop.github.io/ai-inference/",
    "workshop_security": "https://tke-workshop.github.io/security/",
    "workshop_availability": "https://tke-workshop.github.io/high-availability/",
    "workshop_scalability": "https://tke-workshop.github.io/autoscaling/",
    "workshop_cost": "https://tke-workshop.github.io/cost-optimization/",
}

# Map subsections to relevant knowledge base keys and URLs
SUBSECTION_MAP = {
    "Infrastructure - Cloud": {
        "kb_keys": ["control_plane", "node_management", "serverless", "autoscaling", "availability_workshop", "scalability_workshop"],
        "urls": ["control_plane", "karpenter", "serverless", "autoscaling", "node_os", "workshop_scalability", "workshop_availability"],
    },
    "Infrastructure - On Premises": {
        "kb_keys": ["fleet_tdcc"],
        "urls": ["tdcc", "tdcc_hetero"],
    },
    "AI / ML": {
        "kb_keys": ["gpu_ai", "ai_training_workshop", "ai_inference_workshop"],
        "urls": ["qgpu", "gpu_instances", "volcano", "taco_llm", "llm_deploy", "workshop_ai_training", "workshop_ai_inference"],
    },
    "Kubernetes Features": {
        "kb_keys": ["control_plane", "node_management", "autoscaling"],
        "urls": ["control_plane", "autoscaling", "karpenter"],
    },
    "Fleet Management": {
        "kb_keys": ["fleet_tdcc"],
        "urls": ["tdcc", "tdcc_app", "fleet_gov", "fleet_obs"],
    },
    "Security": {
        "kb_keys": ["security", "security_workshop"],
        "urls": ["runtime_security", "secrets", "iam", "tcr", "workshop_security"],
    },
    "Governance": {
        "kb_keys": ["security", "fleet_tdcc"],
        "urls": ["iam", "fleet_gov", "runtime_security"],
    },
    "Monitoring & Observability": {
        "kb_keys": ["monitoring"],
        "urls": ["fleet_obs"],
    },
    "Application Platform Functions, including Developer Experience": {
        "kb_keys": ["devops", "iac_terraform"],
        "urls": ["iac_terraform", "tdcc_app"],
    },
    "Infrastructure & Operations - General": {
        "kb_keys": ["cost_finops", "autoscaling", "monitoring", "cost_workshop"],
        "urls": ["cost", "backup", "sla", "regions", "workshop_cost"],
    },
}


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


def get_subsection_context(subsection: str, knowledge_base: dict) -> str:
    """Get relevant knowledge base content for a subsection."""
    mapping = SUBSECTION_MAP.get(subsection, {})
    kb_keys = mapping.get("kb_keys", [])

    context_parts = []
    for key in kb_keys:
        if key in knowledge_base:
            result = knowledge_base[key].get("result", "")
            if result and not result.startswith("ERROR"):
                context_parts.append(f"[{key}]: {result[:800]}")

    return "\n\n".join(context_parts)


def get_best_url(subsection: str, question: str) -> str:
    """Pick the best pre-verified URL for a question based on subsection and keywords."""
    mapping = SUBSECTION_MAP.get(subsection, {})
    url_keys = mapping.get("urls", [])

    q_lower = question.lower()

    # Keyword-based URL selection
    keyword_map = {
        "control plane": "control_plane",
        "upgrade": "control_plane_upgrade",
        "worker node": "karpenter",
        "node provision": "karpenter",
        "node software": "node_os",
        "self-heal": "node_selfheal",
        "serverless": "serverless",
        "terraform": "iac_terraform",
        "infrastructure as code": "iac_terraform",
        "service mesh": "service_mesh",
        "sla": "sla",
        "service level": "sla",
        "region": "regions",
        "geographic": "regions",
        "gpu": "qgpu",
        "gpu sharing": "qgpu",
        "gpu instance": "gpu_instances",
        "ai schedul": "volcano",
        "volcano": "volcano",
        "llm": "taco_llm",
        "inference": "taco_llm",
        "model serv": "taco_llm",
        "autoscal": "autoscaling",
        "hpa": "autoscaling",
        "karpenter": "karpenter",
        "cost": "cost",
        "finops": "cost",
        "backup": "backup",
        "disaster": "backup",
        "security": "runtime_security",
        "runtime": "runtime_security",
        "secret": "secrets",
        "kms": "secrets",
        "iam": "iam",
        "rbac": "iam",
        "identity": "iam",
        "image": "tcr",
        "registry": "tcr",
        "tcr": "tcr",
        "fleet": "tdcc",
        "multi-cluster": "tdcc",
        "tdcc": "tdcc",
        "observ": "fleet_obs",
        "monitor": "fleet_obs",
        "govern": "fleet_gov",
        "policy": "fleet_gov",
        "app delivery": "tdcc_app",
        "gitops": "tdcc_app",
    }

    for keyword, url_key in keyword_map.items():
        if keyword in q_lower:
            if url_key in VERIFIED_URLS:
                return VERIFIED_URLS[url_key]

    # Fallback to first URL from subsection mapping
    if url_keys and url_keys[0] in VERIFIED_URLS:
        return VERIFIED_URLS[url_keys[0]]

    return "https://www.tencentcloud.com/document/product/457/35312"


def generate_answer(qa: dict, kb_context: str, research: str) -> dict:
    """Generate a single answer using Perplexity as the AI backbone."""
    question = qa["question"]
    guidance = qa.get("guidance", "")
    answer_2025 = qa.get("answer_2025", "")
    char_limit = qa.get("char_limit", 2000)
    subsection = qa.get("subsection", "")
    is_new = qa.get("is_new", False)

    best_url = get_best_url(subsection, question)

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

    prompt_parts = [
        f"Question: {question}",
        f"Gartner guidance: {guidance}" if guidance else "",
        f"\nRelevant documentation research:\n{research[:1500]}" if research else "",
        f"\nBackground knowledge:\n{kb_context[:1000]}" if kb_context else "",
        f"\n2025 submitted answer (reference for internal metrics only, do NOT copy structure):\n{answer_2025[:800]}" if answer_2025 else "",
        f"\nSuggested documentation URL: {best_url}",
        f"\nWrite the complete answer now. Stay under {char_limit} characters.",
    ]
    prompt = "\n".join(p for p in prompt_parts if p)

    result = call_perplexity(prompt, system=system)

    # Extract verify items
    verify_items = re.findall(r'\[⚠️ VERIFY:\s*([^\]]+)\]', result)

    # Clean up the answer
    answer = result.strip()
    char_count = len(answer)

    return {
        "answer": answer,
        "url": best_url,
        "char_count": char_count,
        "is_new": is_new,
        "verify_items": verify_items,
        "subsection": subsection,
    }


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/generate_answers.py <qa_json>")
        sys.exit(1)

    qa_path = sys.argv[1]
    log.info(f"Loading QA from: {qa_path}")
    with open(qa_path, encoding="utf-8") as f:
        qa_all = json.load(f)

    # Load knowledge base
    kb_path = Path("cache/knowledge_base.json")
    knowledge_base = {}
    if kb_path.exists():
        with open(kb_path) as f:
            knowledge_base = json.load(f)

    # Load existing answers (for resume capability)
    safe_name = Path(qa_path).stem.replace("qa_", "")
    answers_path = Path("cache") / f"answers_{safe_name}.json"
    answers = {}
    if answers_path.exists():
        with open(answers_path, encoding="utf-8") as f:
            answers = json.load(f)
        log.info(f"Resuming: {len(answers)} answers already generated")

    # Group questions by subsection for efficient research
    subsection_research = {}
    api_calls = 0

    log.info(f"\nProcessing {len(qa_all)} questions...\n")

    for i, qa in enumerate(qa_all, 1):
        qnum = str(qa["num"])

        # Skip already generated
        if qnum in answers:
            log.info(f"  [{i}/{len(qa_all)}] Q{qnum} — CACHED")
            continue

        subsection = qa.get("subsection", "General")

        # Get/cache subsection research
        if subsection not in subsection_research:
            log.info(f"  Researching subsection: {subsection}")
            kb_context = get_subsection_context(subsection, knowledge_base)
            # Only call Perplexity for subsection if we don't have good KB coverage
            if len(kb_context) < 200:
                with ApiCallTimer(log, f"subsection:{subsection[:30]}") as t:
                    research = call_perplexity(
                        f"Tencent Cloud TKE documentation for: {subsection}",
                        system="Return specific technical facts with documentation URLs from tencentcloud.com."
                    )
                    t["response_len"] = len(research)
                api_calls += 1
                time.sleep(1)  # Rate limit protection
            else:
                research = ""
            subsection_research[subsection] = {"kb": kb_context, "research": research}

        sr = subsection_research[subsection]

        # Generate answer
        log.info(f"  [{i}/{len(qa_all)}] Q{qnum}: {qa['question'][:60]}...")
        with ApiCallTimer(log, f"answer:Q{qnum}") as t:
            answer_data = generate_answer(qa, sr["kb"], sr["research"])
            t["response_len"] = answer_data.get("char_count", 0)
        api_calls += 1
        answers[qnum] = answer_data

        status = "OK" if not answer_data["verify_items"] else f"VERIFY ({len(answer_data['verify_items'])} items)"
        over = " OVER LIMIT" if answer_data["char_count"] > qa.get("char_limit", 2000) else ""
        log.info(f"    -> {status} | {answer_data['char_count']} chars{over}")

        # Save after each answer (resume-safe)
        with open(answers_path, "w", encoding="utf-8") as f:
            json.dump(answers, f, ensure_ascii=False, indent=2)

        # Rate limit: ~1 second between calls
        time.sleep(1)

    # Final summary
    total = len(answers)
    new_count = sum(1 for v in answers.values() if v.get("is_new"))
    ready = sum(1 for v in answers.values() if not v.get("verify_items"))
    verify = sum(1 for v in answers.values() if v.get("verify_items"))
    over_limit = sum(1 for q in qa_all
                     for v in [answers.get(str(q["num"]), {})]
                     if v and v.get("char_count", 0) > q.get("char_limit", 2000))

    log.info(f"\n{'='*60}")
    log.info(f"COMPLETE: {answers_path}")
    log.info(f"  Total:      {total}")
    log.info(f"  New (2026):  {new_count}")
    log.info(f"  Ready:      {ready}")
    log.info(f"  Verify:     {verify}")
    log.info(f"  Over limit:  {over_limit}")
    log.info(f"  API calls:   {api_calls}")
    log.info(f"{'='*60}")


if __name__ == "__main__":
    main()
