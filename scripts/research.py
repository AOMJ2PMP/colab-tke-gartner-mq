#!/usr/bin/env python3
"""
research.py — Perplexity-powered URL verification and TKE topic research.

DOMAIN WHITELIST: Only searches cloud.tencent.com and www.tencentcloud.com.
No competitor sites, no third-party blogs, no other sources.

Usage:
    python3 scripts/research.py --topic "TKE qGPU GPU sharing"
    python3 scripts/research.py --question "Describe your support for GPU sharing"
    python3 scripts/research.py --verify-url "https://www.tencentcloud.com/document/product/457/42973"
    python3 scripts/research.py --batch-verify cache/qa_Product_or_Service.json
    python3 scripts/research.py --build-cache

Output files:
    cache/url_status.json        — {url: {status, note, replacement}}
    cache/knowledge_base.json    — {topic: {facts, urls, recent_updates}}
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from logger import setup_logger, ApiCallTimer

log = setup_logger("research")

# ── Perplexity API ──────────────────────────────────────────────────────────
PERPLEXITY_API_KEY = os.environ.get("PERPLEXITY_API_KEY", "")
PERPLEXITY_URL = "https://api.perplexity.ai/chat/completions"
MODEL = "sonar-pro"

# Domain whitelist — ONLY these domains are allowed in search results
ALLOWED_DOMAINS = [
    "cloud.tencent.com",
    "www.tencentcloud.com",
    "tke-workshop.github.io",
]

# Hardened system prompt suffix — appended to every research call
DOMAIN_RESTRICTION = (
    "\n\nCRITICAL RULES:\n"
    "- You MUST ONLY cite information from these domains: cloud.tencent.com, www.tencentcloud.com, and tke-workshop.github.io\n"
    "- Do NOT reference, cite, or use information from any other website\n"
    "- Do NOT mention competitor products, services, or their documentation\n"
    "- If you cannot find relevant information on these domains, say 'No documentation found' "
    "rather than using other sources\n"
    "- Every URL you return MUST start with https://cloud.tencent.com/, https://www.tencentcloud.com/, or https://tke-workshop.github.io/\n"
)


def call_perplexity(query: str, system: str = "", use_domain_filter: bool = True) -> str:
    """Call Perplexity Sonar API with domain whitelist and return the text response."""
    try:
        import requests
    except ImportError:
        import subprocess
        subprocess.run([sys.executable, "-m", "pip", "install", "requests", "-q"], check=True)
        import requests

    if not PERPLEXITY_API_KEY:
        raise ValueError(
            "PERPLEXITY_API_KEY environment variable not set.\n"
            "Set it with: export PERPLEXITY_API_KEY=your_key_here\n"
            "Or add it to your .env file."
        )

    # Always append domain restriction to system prompt
    full_system = (system + DOMAIN_RESTRICTION) if system else DOMAIN_RESTRICTION.strip()

    messages = [
        {"role": "system", "content": full_system},
        {"role": "user", "content": query},
    ]

    payload = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": 2000,
    }

    # Use Perplexity's search_domain_filter to enforce domain whitelist at API level
    if use_domain_filter:
        payload["search_domain_filter"] = ALLOWED_DOMAINS

    response = requests.post(
        PERPLEXITY_URL,
        headers={
            "Authorization": f"Bearer {PERPLEXITY_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=45,
    )
    response.raise_for_status()
    result = response.json()["choices"][0]["message"]["content"]
    return result


# ── URL pattern checks (no API call needed) ─────────────────────────────────
def pattern_check_url(url: str) -> dict:
    """Return {status, note, replacement} based on URL pattern rules only."""
    if "tencentcloud.com/zh/document" in url:
        replacement = url.replace("tencentcloud.com/zh/document", "tencentcloud.com/document")
        return {
            "status": "❌",
            "note": "zh subdomain — not appropriate for English submission",
            "replacement": replacement,
        }

    if "intl.cloud.tencent.com/document" in url:
        replacement = url.replace("intl.cloud.tencent.com", "www.tencentcloud.com")
        return {
            "status": "⚠️",
            "note": "Old intl subdomain — use www.tencentcloud.com",
            "replacement": replacement,
        }

    if "from_qcintl=" in url or "?lang=" in url:
        clean = url.split("?")[0]
        return {
            "status": "⚠️",
            "note": "UTM/locale parameters — use base URL without params",
            "replacement": clean,
        }

    if "tencentcloud.com/techpedia/" in url:
        return {
            "status": "⚠️",
            "note": "Techpedia URL — cannot be reliably verified, check manually",
            "replacement": None,
        }

    return None  # No pattern issue — proceed to API check


def verify_url_with_perplexity(url: str) -> dict:
    """Use Perplexity to verify if a URL is valid and returns current content."""
    pattern = pattern_check_url(url)
    if pattern:
        return pattern

    query = (
        f"Is this Tencent Cloud documentation URL currently valid and accessible? "
        f"Does it return relevant TKE/container content (not a 404 or redirect to homepage)? "
        f"URL: {url}\n\n"
        f"Reply with: VALID, INVALID, or UNCERTAIN, then one sentence explanation."
    )
    try:
        result = call_perplexity(query, use_domain_filter=False)
        if "VALID" in result.upper() and "INVALID" not in result.upper():
            return {"status": "✅", "note": "Verified via Perplexity", "replacement": None}
        elif "INVALID" in result.upper():
            return {"status": "❌", "note": result[:200], "replacement": None}
        else:
            return {"status": "⚠️", "note": "Uncertain — check manually", "replacement": None}
    except Exception as e:
        return {"status": "⚠️", "note": f"API error: {e}", "replacement": None}


def batch_verify(qa_json_path: str) -> dict:
    """Verify all URLs found in answers from a qa JSON file."""
    with open(qa_json_path) as f:
        qa_pairs = json.load(f)

    # Extract URLs from answer_2025 text
    all_urls = set()
    url_pattern = re.compile(r'https?://[^\s\)\]\"\'<>,]+')
    for qa in qa_pairs:
        answer = qa.get("answer_2025", "")
        urls = url_pattern.findall(answer)
        all_urls.update(urls)
        # Also check old format
        for key in qa:
            if key.startswith("urls_"):
                all_urls.update(qa[key])

    log.info(f"Found {len(all_urls)} unique URLs to verify...")

    cache_dir = Path("cache")
    cache_dir.mkdir(exist_ok=True)
    status_path = cache_dir / "url_status.json"

    url_status = {}
    if status_path.exists():
        with open(status_path) as f:
            url_status = json.load(f)

    for i, url in enumerate(sorted(all_urls), 1):
        if url in url_status:
            log.info(f"  [{i}/{len(all_urls)}] CACHED: {url[:70]} -> {url_status[url]['status']}")
            continue

        log.info(f"  [{i}/{len(all_urls)}] Checking: {url[:70]}")
        with ApiCallTimer(log, f"verify_url:{url[:40]}") as t:
            result = verify_url_with_perplexity(url)
            t["response_len"] = 0
        url_status[url] = result
        log.info(f"    -> {result['status']} {result['note'][:80]}")

        with open(status_path, "w") as f:
            json.dump(url_status, f, ensure_ascii=False, indent=2)

    log.info(f"\nURL verification complete. Results saved to {status_path}")
    counts = {"✅": 0, "❌": 0, "⚠️": 0}
    for v in url_status.values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    log.info(f"  Verified: {counts.get('✅', 0)}")
    log.info(f"  Issues:   {counts.get('❌', 0)}")
    log.info(f"  Check:    {counts.get('⚠️', 0)}")

    return url_status


# ── Topic research ──────────────────────────────────────────────────────────
TOPIC_QUERIES = {
    "control_plane": "TKE Kubernetes control plane upgrade rolling update canary site:cloud.tencent.com OR site:tencentcloud.com",
    "node_management": "TKE node management self-healing NPDPlus autoRepair OS upgrade site:cloud.tencent.com OR site:tencentcloud.com",
    "iac_terraform": "TKE IaC Terraform provider Kubernetes infrastructure as code site:cloud.tencent.com OR site:tencentcloud.com",
    "serverless": "TKE Serverless EKS virtual node elastic container site:cloud.tencent.com OR site:tencentcloud.com",
    "service_mesh": "TKE TCM Tencent Cloud Mesh Istio service mesh site:cloud.tencent.com OR site:tencentcloud.com",
    "gpu_ai": "TKE GPU qGPU AI inference training TACO LLM serving site:cloud.tencent.com OR site:tencentcloud.com",
    "autoscaling": "TKE autoscaling cluster autoscaler Karpenter HPA VPA EHPA site:cloud.tencent.com OR site:tencentcloud.com",
    "cost_finops": "TKE cost optimization Crane FinOps resource request recommendation site:cloud.tencent.com OR site:tencentcloud.com",
    "security": "TKE container security TCSS runtime gVisor image scanning RBAC site:cloud.tencent.com OR site:tencentcloud.com",
    "fleet_tdcc": "TKE TDCC multi-cluster fleet management distributed cloud container site:cloud.tencent.com OR site:tencentcloud.com",
    "monitoring": "TKE monitoring observability Prometheus Grafana log collection site:cloud.tencent.com OR site:tencentcloud.com",
    "devops": "TKE CODING DevOps CI/CD pipeline GitOps application delivery site:cloud.tencent.com OR site:tencentcloud.com",
    "ai_training_workshop": "TKE AI training distributed training GPU cluster site:tke-workshop.github.io",
    "ai_inference_workshop": "TKE AI inference model serving vLLM TGI site:tke-workshop.github.io",
    "security_workshop": "TKE security best practices container runtime security site:tke-workshop.github.io",
    "availability_workshop": "TKE high availability disaster recovery multi-AZ site:tke-workshop.github.io",
    "scalability_workshop": "TKE autoscaling Karpenter large-scale cluster site:tke-workshop.github.io",
    "cost_workshop": "TKE cost optimization FinOps Crane resource management site:tke-workshop.github.io",
}


def build_cache() -> dict:
    """Run all topic research calls and save results."""
    cache_dir = Path("cache")
    cache_dir.mkdir(exist_ok=True)
    kb_path = cache_dir / "knowledge_base.json"

    knowledge_base = {}
    if kb_path.exists():
        with open(kb_path) as f:
            knowledge_base = json.load(f)

    system = (
        "You are a technical researcher for Tencent Cloud TKE (Tencent Kubernetes Engine). "
        "Return specific technical facts with exact documentation URLs. "
        "ONLY use information from cloud.tencent.com and www.tencentcloud.com. "
        "Flag anything uncertain with [UNVERIFIED]."
    )

    for i, (topic, query) in enumerate(TOPIC_QUERIES.items(), 1):
        if topic in knowledge_base:
            log.info(f"[{i}/{len(TOPIC_QUERIES)}] CACHED: {topic}")
            continue

        log.info(f"[{i}/{len(TOPIC_QUERIES)}] Researching: {topic}")
        try:
            with ApiCallTimer(log, f"topic:{topic}") as t:
                result = call_perplexity(query, system=system)
                t["response_len"] = len(result)
            knowledge_base[topic] = {
                "query": query,
                "result": result,
            }
            log.info(f"  -> {len(result)} chars returned")
        except Exception as e:
            log.error(f"  -> ERROR: {e}")
            knowledge_base[topic] = {"query": query, "result": f"ERROR: {e}"}

        with open(kb_path, "w") as f:
            json.dump(knowledge_base, f, ensure_ascii=False, indent=2)

    log.info(f"\nKnowledge base complete. Saved to {kb_path}")
    return knowledge_base


def research_topic(topic: str) -> str:
    """Research a single topic string."""
    system = (
        "You are a technical researcher for Tencent Cloud TKE (Tencent Kubernetes Engine). "
        "Return specific facts with exact documentation URLs. "
        "ONLY use cloud.tencent.com and www.tencentcloud.com as sources. "
        "Focus on what's new or changed in 2024–2026."
    )
    query = (
        f"Research the latest TKE capabilities for: {topic}\n\n"
        f"Return:\n"
        f"1. Key technical facts with documentation URLs (cloud.tencent.com or tencentcloud.com only)\n"
        f"2. Any 2024–2026 updates or new features\n"
        f"3. Verified documentation URLs\n"
        f"4. Anything that needs internal verification [UNVERIFIED]"
    )
    return call_perplexity(query, system=system)


def research_question(question: str) -> str:
    """Research for a specific MQ question."""
    system = (
        "You are helping draft a Gartner Magic Quadrant answer for Tencent Cloud TKE. "
        "Find the most relevant and up-to-date documentation from cloud.tencent.com "
        "and www.tencentcloud.com ONLY. "
        "Return verified facts only. Flag anything uncertain with [UNVERIFIED]."
    )
    query = (
        f"For the Gartner MQ question: '{question}'\n\n"
        f"Find TKE documentation and technical facts that would support answering this question. "
        f"Return specific technical details with exact URLs from cloud.tencent.com or tencentcloud.com."
    )
    return call_perplexity(query, system=system)


def search_keyword_in_docs(keyword: str, domains: list[str] | None = None) -> dict:
    """Search for a specific keyword across given domains.

    Returns: {found: bool, source_url: str|None, domain: str|None, snippet: str|None}
    """
    if domains is None:
        domains = ALLOWED_DOMAINS

    domain_str = " OR ".join(f"site:{d}" for d in domains)
    query = (
        f"Find documentation about '{keyword}' in Tencent Cloud TKE. "
        f"Search: {domain_str}\n\n"
        f"If found, return the exact URL and a 1-sentence summary. "
        f"If not found, say NOT FOUND."
    )

    with ApiCallTimer(log, f"keyword_search:{keyword[:30]}") as t:
        result = call_perplexity(query, system="Search for TKE documentation.")
        t["response_len"] = len(result)

    if "NOT FOUND" in result.upper():
        return {"found": False, "source_url": None, "domain": None, "snippet": None}

    # Try to extract the domain
    found_domain = None
    for d in domains:
        if d in result:
            found_domain = d
            break

    # Try to extract URL
    url_match = re.search(r'https?://[^\s\)\]\"\'<>,]+', result)
    source_url = url_match.group(0).rstrip(".") if url_match else None

    return {
        "found": True,
        "source_url": source_url,
        "domain": found_domain,
        "snippet": result[:200],
    }


# ── CLI ─────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="TKE MQ Research & URL Verification Tool")
    parser.add_argument("--topic", help="Research a TKE capability topic")
    parser.add_argument("--question", help="Research for a specific MQ question")
    parser.add_argument("--verify-url", dest="verify_url", help="Verify a single URL")
    parser.add_argument("--batch-verify", dest="batch_verify", help="Batch verify URLs from qa JSON")
    parser.add_argument("--build-cache", dest="build_cache", action="store_true",
                        help="Build full knowledge base cache")
    args = parser.parse_args()

    if args.topic:
        log.info(f"\n=== Researching: {args.topic} ===\n")
        with ApiCallTimer(log, f"topic:{args.topic[:30]}") as t:
            result = research_topic(args.topic)
            t["response_len"] = len(result)
        print(result)

    elif args.question:
        log.info(f"\n=== Research for question: {args.question[:80]} ===\n")
        with ApiCallTimer(log, "question_research") as t:
            result = research_question(args.question)
            t["response_len"] = len(result)
        print(result)

    elif args.verify_url:
        log.info(f"\n=== Verifying URL: {args.verify_url} ===\n")
        result = verify_url_with_perplexity(args.verify_url)
        log.info(f"Status:      {result['status']}")
        log.info(f"Note:        {result['note']}")
        if result.get("replacement"):
            log.info(f"Replacement: {result['replacement']}")

    elif args.batch_verify:
        batch_verify(args.batch_verify)

    elif args.build_cache:
        build_cache()

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
