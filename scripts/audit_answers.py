#!/usr/bin/env python3
"""
audit_answers.py — Content audit pipeline for generated MQ answers.

Verifies factual accuracy of AI-generated answers against official documentation.
Routes action items: "Push Pavee" (docs gap) vs "Ask Kevin" (capability gap).

Usage:
    python3 scripts/audit_answers.py cache/answers_Product_or_Service.json

Output:
    cache/audit_Product_or_Service.json
"""

import json
import os
import re
import sys
import time
from pathlib import Path

try:
    import requests
except ImportError:
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "requests", "-q"], check=True)
    import requests

from logger import setup_logger, ApiCallTimer

log = setup_logger("audit")

# ── Perplexity config ────────────────────────────────────────────────────────
PERPLEXITY_API_KEY = os.environ.get("PERPLEXITY_API_KEY", "")
PERPLEXITY_URL = "https://api.perplexity.ai/chat/completions"
MODEL = "sonar-pro"

ALLOWED_DOMAINS = [
    "cloud.tencent.com",
    "www.tencentcloud.com",
    "tke-workshop.github.io",
]

DOMAIN_RESTRICTION = (
    "\nCRITICAL: ONLY cite information from cloud.tencent.com, www.tencentcloud.com, "
    "and tke-workshop.github.io. No other sources. No competitor products."
)

# Primary = official docs, supplementary = tke-workshop
PRIMARY_DOMAINS = ["cloud.tencent.com", "www.tencentcloud.com"]
SUPPLEMENTARY_DOMAINS = ["tke-workshop.github.io"]

# ── Keywords to skip (too generic to verify) ─────────────────────────────────
GENERIC_TERMS = {
    "kubernetes", "k8s", "docker", "container", "linux", "api", "cloud",
    "node", "pod", "cluster", "deployment", "service", "namespace",
    "yaml", "json", "helm", "ingress", "etcd", "cni", "csi", "crd",
    "http", "https", "tcp", "udp", "dns", "vpc", "subnet", "cidr",
    "cpu", "memory", "ram", "disk", "storage", "network", "load balancer",
    "open source", "cncf", "aws", "azure", "gcp", "google", "amazon",
}

# ── Known TKE product/feature names for keyword extraction ────────────────
TKE_PRODUCTS = re.compile(
    r'\b('
    r'TKE|TCM|TDCC|TCR|TCSS|qGPU|TACO-?LLM|Crane|'
    r'Karpenter|Volcano|Clusternet|KubeEdge|SuperEdge|'
    r'EKS Elastic|TKE Serverless|TKE Edge|TKE Anywhere|'
    r'NPDPlus|EHPA|TKEMachineNodeClass|'
    r'CLB|TKE-Auth|CODING DevOps|'
    r'Tencent Cloud Mesh|Tencent Container Security'
    r')\b',
    re.IGNORECASE,
)

FEATURE_NAMES = re.compile(
    r'\b('
    r'HPA|VPA|CA|EHPA|CronHPA|'
    r'gVisor|Kata Containers|'
    r'Velero|ArgoCD|Argo Workflows|Flux|'
    r'Prometheus|Grafana|'
    r'OPA|Kyverno|Falco|Trivy|'
    r'Terraform|Pulumi|'
    r'OIDC|RBAC|KMS|SSM|'
    r'GPU sharing|GPU scheduling|vGPU'
    r')\b',
    re.IGNORECASE,
)

VERSION_PATTERN = re.compile(
    r'(?:Kubernetes|K8s|TKE|Istio|Volcano)\s+v?(\d+\.\d+(?:\.\d+)?)',
    re.IGNORECASE,
)

METRIC_PATTERN = re.compile(
    r'(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*(%|nodes?|clusters?|regions?|availability zones?|AZs?|ms|seconds?|minutes?|hours?)'
    r'|(\d+\+?\s*(?:regions?|AZs?|nodes?|clusters?))'
    r'|(9{2,}\.\d+%)'  # SLA-style percentages like 99.95%
)


def call_perplexity(query: str, system: str = "", max_tokens: int = 2000) -> str:
    """Call Perplexity with domain filter and return text response."""
    if not PERPLEXITY_API_KEY:
        raise ValueError("PERPLEXITY_API_KEY not set")

    full_system = (system + DOMAIN_RESTRICTION) if system else DOMAIN_RESTRICTION.strip()

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": full_system},
            {"role": "user", "content": query},
        ],
        "max_tokens": max_tokens,
        "search_domain_filter": ALLOWED_DOMAINS,
    }

    resp = requests.post(
        PERPLEXITY_URL,
        headers={
            "Authorization": f"Bearer {PERPLEXITY_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


# ── Step 1: Extract technical keywords (zero API calls) ─────────────────────

def extract_technical_keywords(answer_text: str) -> list[str]:
    """Extract TKE-specific product names, features, config names, versions."""
    keywords = set()

    # Product names
    for m in TKE_PRODUCTS.finditer(answer_text):
        keywords.add(m.group(0))

    # Feature names
    for m in FEATURE_NAMES.finditer(answer_text):
        keywords.add(m.group(0))

    # Version strings
    for m in VERSION_PATTERN.finditer(answer_text):
        keywords.add(m.group(0))

    # Filter out generic terms
    keywords = {k for k in keywords if k.lower() not in GENERIC_TERMS}

    return sorted(keywords)


# ── Step 2: Verify keywords in docs (ONE batched Perplexity call) ────────────

def verify_keywords_in_docs(keywords: list[str]) -> list[dict]:
    """Batch verify keywords against official docs. Returns per-keyword results."""
    if not keywords:
        return []

    keyword_list = ", ".join(keywords)
    query = (
        f"Do these TKE/Tencent Cloud keywords exist in official documentation? "
        f"Keywords: {keyword_list}\n\n"
        f"For EACH keyword, reply with exactly one line in this format:\n"
        f"KEYWORD | FOUND on <domain> | <doc URL>\n"
        f"or\n"
        f"KEYWORD | NOT FOUND\n\n"
        f"Search across cloud.tencent.com, www.tencentcloud.com, and tke-workshop.github.io."
    )

    system = "You are verifying TKE documentation coverage. Be precise about which domain each keyword appears on."

    with ApiCallTimer(log, "verify_keywords") as t:
        result = call_perplexity(query, system=system)
        t["response_len"] = len(result)
        t["query_summary"] = f"{len(keywords)} keywords"

    # Parse results
    keyword_results = []
    result_lower = result.lower()

    for kw in keywords:
        kw_lower = kw.lower()
        found_primary = False
        found_supplementary = False

        # Check if keyword appears in result with a FOUND indication
        for line in result.split("\n"):
            line_lower = line.lower()
            if kw_lower in line_lower and "not found" not in line_lower:
                if any(d in line_lower for d in ["cloud.tencent.com", "tencentcloud.com"]):
                    found_primary = True
                if "tke-workshop" in line_lower:
                    found_supplementary = True

        # Determine action
        if found_primary:
            action = "OK"
        elif found_supplementary:
            action = "Push Pavee"  # exists in workshop docs but not official
        else:
            action = "Ask Kevin"  # not found anywhere

        keyword_results.append({
            "keyword": kw,
            "found_primary": found_primary,
            "found_supplementary": found_supplementary,
            "action": action,
        })

    return keyword_results


# ── Step 3: Verify URLs in answer ────────────────────────────────────────────

def verify_urls_in_answer(answer_text: str) -> list[dict]:
    """Verify all URLs in the answer text. HTTP HEAD first, Perplexity fallback."""
    url_pattern = re.compile(r'https?://[^\s\)\]\"\'<>,]+')
    urls = url_pattern.findall(answer_text)
    if not urls:
        return []

    results = []
    for url in urls:
        # Clean trailing punctuation
        url = url.rstrip(".")

        try:
            resp = requests.head(url, timeout=10, allow_redirects=True)
            if resp.status_code < 400:
                results.append({"url": url, "status": "valid", "http_code": resp.status_code})
            else:
                results.append({"url": url, "status": "invalid", "http_code": resp.status_code})
        except Exception:
            # HEAD failed — try Perplexity fallback
            try:
                with ApiCallTimer(log, f"url_verify:{url[:50]}") as t:
                    check = call_perplexity(
                        f"Is this URL valid and accessible: {url}? Reply VALID or INVALID with one sentence.",
                        max_tokens=200,
                    )
                    t["response_len"] = len(check)
                if "VALID" in check.upper() and "INVALID" not in check.upper():
                    results.append({"url": url, "status": "valid", "http_code": None})
                else:
                    results.append({"url": url, "status": "uncertain", "http_code": None})
            except Exception as e:
                results.append({"url": url, "status": "error", "http_code": None})
                log.warning(f"URL verify failed for {url}: {e}")

    return results


# ── Step 4: Verify metrics ───────────────────────────────────────────────────

def extract_metrics(answer_text: str) -> list[str]:
    """Extract numeric claims (99.95%, 7+ regions, etc.)."""
    metrics = []
    for m in METRIC_PATTERN.finditer(answer_text):
        metrics.append(m.group(0).strip())
    # Deduplicate
    return list(dict.fromkeys(metrics))


def verify_metrics(answer_text: str) -> list[dict]:
    """Verify numeric claims against documentation."""
    metrics = extract_metrics(answer_text)
    if not metrics:
        return []

    metrics_str = "; ".join(metrics)
    query = (
        f"Are these metrics/numbers documented in official Tencent Cloud TKE documentation?\n"
        f"Metrics: {metrics_str}\n\n"
        f"For each metric, reply:\n"
        f"METRIC | DOCUMENTED (with source URL) or NOT DOCUMENTED"
    )

    with ApiCallTimer(log, "verify_metrics") as t:
        result = call_perplexity(query, system="Verify TKE metrics against official docs.")
        t["response_len"] = len(result)

    metric_results = []
    result_lower = result.lower()
    for metric in metrics:
        found = "not documented" not in result_lower or metric.lower() in result_lower
        metric_results.append({
            "metric": metric,
            "found_in_docs": "documented" in result_lower and "not documented" not in result_lower,
        })

    return metric_results


# ── Step 5: Semantic consistency check ───────────────────────────────────────

def semantic_consistency_check(question: str, answer: str) -> dict:
    """Check if the answer accurately represents official docs."""
    query = (
        f"Question: {question}\n\n"
        f"Answer given:\n{answer[:1500]}\n\n"
        f"Does this answer accurately represent what Tencent Cloud TKE official documentation says? "
        f"Check for:\n"
        f"1. Factual contradictions with official docs\n"
        f"2. Claims not supported by any documentation\n"
        f"3. Outdated information\n\n"
        f"Reply in this format:\n"
        f"CONSISTENT: yes/no\n"
        f"CONFIDENCE: 0.0-1.0\n"
        f"ISSUES: (list any issues, or 'none')"
    )

    system = "You are auditing TKE MQ answers for factual accuracy against official Tencent Cloud documentation."

    with ApiCallTimer(log, "semantic_check") as t:
        result = call_perplexity(query, system=system, max_tokens=1000)
        t["response_len"] = len(result)

    # Parse response
    consistent = "consistent: yes" in result.lower() or (
        "consistent" in result.lower() and "no" not in result.lower().split("consistent")[1][:20]
    )

    # Extract confidence
    confidence = 0.5
    conf_match = re.search(r'confidence:\s*([\d.]+)', result, re.IGNORECASE)
    if conf_match:
        try:
            confidence = float(conf_match.group(1))
        except ValueError:
            pass

    # Extract issues
    issues = []
    issues_match = re.search(r'issues?:\s*(.+)', result, re.IGNORECASE | re.DOTALL)
    if issues_match:
        issues_text = issues_match.group(1).strip()
        if issues_text.lower() not in ("none", "none.", "n/a", "no issues"):
            # Split by numbered items or bullet points
            for line in issues_text.split("\n"):
                line = line.strip().lstrip("0123456789.-) ")
                if line and len(line) > 5:
                    issues.append(line)

    return {
        "consistent": consistent,
        "issues": issues[:5],  # cap at 5 issues
        "confidence": round(confidence, 2),
    }


# ── Audit pipeline ───────────────────────────────────────────────────────────

def audit_single_answer(qnum: str, answer_data: dict, question: str) -> dict:
    """Run full 5-step audit pipeline on one answer."""
    answer_text = answer_data.get("answer", "")
    if not answer_text or answer_text.startswith("["):
        return {
            "keywords": [],
            "urls": [],
            "metrics": [],
            "semantic": {"consistent": True, "issues": [], "confidence": 0.0},
            "overall_status": "Skipped",
            "missing_keywords": [],
            "recommended_action": "OK",
            "priority": "P2",
        }

    log.info(f"Q{qnum}: Step 1 — extracting keywords")
    keywords = extract_technical_keywords(answer_text)
    log.debug(f"Q{qnum}: found {len(keywords)} keywords: {keywords}")

    # Step 2: Verify keywords (1 API call)
    log.info(f"Q{qnum}: Step 2 — verifying {len(keywords)} keywords in docs")
    keyword_results = verify_keywords_in_docs(keywords) if keywords else []
    time.sleep(0.5)

    # Step 3: Verify URLs (HTTP HEAD, minimal API)
    log.info(f"Q{qnum}: Step 3 — verifying URLs")
    url_results = verify_urls_in_answer(answer_text)

    # Step 4: Verify metrics (1 API call if metrics exist)
    log.info(f"Q{qnum}: Step 4 — verifying metrics")
    metric_results = verify_metrics(answer_text)
    if metric_results:
        time.sleep(0.5)

    # Step 5: Semantic consistency (1 API call)
    log.info(f"Q{qnum}: Step 5 — semantic consistency check")
    semantic = semantic_consistency_check(question, answer_text)
    time.sleep(0.5)

    # ── Action routing ────────────────────────────────────────────────────
    missing_keywords = [r["keyword"] for r in keyword_results if r["action"] != "OK"]
    ask_kevin = [r["keyword"] for r in keyword_results if r["action"] == "Ask Kevin"]
    push_pavee = [r["keyword"] for r in keyword_results if r["action"] == "Push Pavee"]
    invalid_urls = [r for r in url_results if r["status"] in ("invalid", "error")]
    unverified_metrics = [r for r in metric_results if not r["found_in_docs"]]

    # Priority and action determination
    if not semantic["consistent"] or invalid_urls or ask_kevin:
        overall_status = "Critical"
        priority = "P0"
        if ask_kevin:
            recommended_action = "Ask Kevin"
        elif invalid_urls:
            recommended_action = "Ask Kevin"
        else:
            recommended_action = "Ask Kevin"
    elif push_pavee or unverified_metrics:
        overall_status = "Issues Found"
        priority = "P1"
        recommended_action = "Push Pavee"
    else:
        overall_status = "OK"
        priority = "P2"
        recommended_action = "OK"

    return {
        "keywords": keyword_results,
        "urls": url_results,
        "metrics": metric_results,
        "semantic": semantic,
        "overall_status": overall_status,
        "missing_keywords": missing_keywords,
        "recommended_action": recommended_action,
        "priority": priority,
    }


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/audit_answers.py <answers_json>")
        print("Example: python3 scripts/audit_answers.py cache/answers_Product_or_Service.json")
        sys.exit(1)

    answers_path = Path(sys.argv[1])
    if not answers_path.exists():
        log.error(f"File not found: {answers_path}")
        sys.exit(1)

    with open(answers_path, encoding="utf-8") as f:
        answers = json.load(f)

    # Load QA for question text
    qa_path = Path(str(answers_path).replace("answers_", "qa_"))
    qa_map = {}
    if qa_path.exists():
        with open(qa_path, encoding="utf-8") as f:
            qa_all = json.load(f)
        qa_map = {str(q["num"]): q["question"] for q in qa_all}
    else:
        log.warning(f"QA file not found at {qa_path}, semantic checks will use answer text only")

    # Load existing audit (resume capability)
    safe_name = answers_path.stem.replace("answers_", "")
    audit_path = Path("cache") / f"audit_{safe_name}.json"
    audit_results = {}
    if audit_path.exists():
        with open(audit_path, encoding="utf-8") as f:
            audit_results = json.load(f)
        log.info(f"Resuming: {len(audit_results)} answers already audited")

    total = len(answers)
    api_calls_est = 0

    log.info(f"Starting audit of {total} answers")

    for i, (qnum, ans_data) in enumerate(sorted(answers.items(), key=lambda x: int(x[0])), 1):
        if qnum in audit_results:
            log.info(f"[{i}/{total}] Q{qnum} — CACHED ({audit_results[qnum]['overall_status']})")
            continue

        question = qa_map.get(qnum, ans_data.get("answer", "")[:100])
        log.info(f"[{i}/{total}] Q{qnum}: {question[:60]}...")

        try:
            result = audit_single_answer(qnum, ans_data, question)
            audit_results[qnum] = result
            api_calls_est += 2 + (1 if result["metrics"] else 0)

            log.info(
                f"  → {result['overall_status']} | {result['priority']} | "
                f"action={result['recommended_action']} | "
                f"missing={len(result['missing_keywords'])}"
            )
        except Exception as e:
            log.error(f"  → ERROR auditing Q{qnum}: {e}")
            audit_results[qnum] = {
                "keywords": [],
                "urls": [],
                "metrics": [],
                "semantic": {"consistent": True, "issues": [str(e)], "confidence": 0.0},
                "overall_status": "Error",
                "missing_keywords": [],
                "recommended_action": "Ask Kevin",
                "priority": "P0",
            }

        # Save after each question (resume-safe)
        with open(audit_path, "w", encoding="utf-8") as f:
            json.dump(audit_results, f, ensure_ascii=False, indent=2)

        # Rate limiting
        time.sleep(1)

    # ── Summary ──────────────────────────────────────────────────────────────
    ok = sum(1 for v in audit_results.values() if v["overall_status"] == "OK")
    issues = sum(1 for v in audit_results.values() if v["overall_status"] == "Issues Found")
    critical = sum(1 for v in audit_results.values() if v["overall_status"] == "Critical")
    skipped = sum(1 for v in audit_results.values() if v["overall_status"] == "Skipped")
    errors = sum(1 for v in audit_results.values() if v["overall_status"] == "Error")

    p0 = sum(1 for v in audit_results.values() if v["priority"] == "P0")
    p1 = sum(1 for v in audit_results.values() if v["priority"] == "P1")
    p2 = sum(1 for v in audit_results.values() if v["priority"] == "P2")

    push_pavee = [
        q for q, v in audit_results.items() if v["recommended_action"] == "Push Pavee"
    ]
    ask_kevin = [
        q for q, v in audit_results.items() if v["recommended_action"] == "Ask Kevin"
    ]

    log.info("=" * 60)
    log.info(f"AUDIT COMPLETE: {audit_path}")
    log.info(f"  Total:    {len(audit_results)}")
    log.info(f"  OK:       {ok}")
    log.info(f"  Issues:   {issues}")
    log.info(f"  Critical: {critical}")
    log.info(f"  Skipped:  {skipped}")
    log.info(f"  Errors:   {errors}")
    log.info(f"  P0: {p0} | P1: {p1} | P2: {p2}")
    log.info(f"  ~API calls: {api_calls_est}")
    if push_pavee:
        log.info(f"  Push Pavee: Q{', Q'.join(sorted(push_pavee, key=int))}")
    if ask_kevin:
        log.info(f"  Ask Kevin:  Q{', Q'.join(sorted(ask_kevin, key=int))}")
    log.info("=" * 60)


if __name__ == "__main__":
    main()
