#!/usr/bin/env python3
"""
translate.py — Batch translate MQ answers and audit reasons to Chinese.

Translates each answer + audit reason in ONE Perplexity call per question.
Resume-safe: saves after each question.

Usage:
    python3 scripts/translate.py cache/answers_Product_or_Service.json cache/audit_Product_or_Service.json

Output:
    cache/translations_Product_or_Service.json
"""

import json
import os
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

log = setup_logger("translate")

PERPLEXITY_API_KEY = os.environ.get("PERPLEXITY_API_KEY", "")
PERPLEXITY_URL = "https://api.perplexity.ai/chat/completions"
MODEL = "sonar-pro"


def call_perplexity(query: str, system: str = "", max_tokens: int = 3000) -> str:
    if not PERPLEXITY_API_KEY:
        raise ValueError("PERPLEXITY_API_KEY not set")

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": query},
        ],
        "max_tokens": max_tokens,
    }

    resp = requests.post(
        PERPLEXITY_URL,
        headers={
            "Authorization": f"Bearer {PERPLEXITY_API_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=90,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def build_audit_reason_en(aud: dict) -> str:
    """Reconstruct the English audit reason from audit data (same logic as build_excel)."""
    parts = []
    sem = aud.get("semantic", {})
    sem_issues = sem.get("issues", [])
    if sem_issues:
        parts.append("Semantic: " + "; ".join(sem_issues[:3]))
    elif sem.get("consistent") is False:
        parts.append("Semantic: inconsistent with docs")
    unverified_m = [m["metric"] for m in aud.get("metrics", []) if not m.get("found_in_docs")]
    if unverified_m:
        parts.append("Unverified metrics: " + ", ".join(unverified_m))
    bad_urls = [u["url"] for u in aud.get("urls", []) if u.get("status") in ("invalid", "error")]
    if bad_urls:
        parts.append("Invalid URLs: " + ", ".join(bad_urls[:2]))
    kw_ask = [k["keyword"] for k in aud.get("keywords", []) if k.get("action") == "Ask Kevin"]
    kw_pavee = [k["keyword"] for k in aud.get("keywords", []) if k.get("action") == "Push Pavee"]
    if kw_ask:
        parts.append("Not found in any docs: " + ", ".join(kw_ask))
    if kw_pavee:
        parts.append("Only on tke-workshop (no official docs): " + ", ".join(kw_pavee))
    if aud.get("overall_status") == "Error":
        parts.append("Audit error — API timeout, re-run needed")
    if not parts:
        parts.append("All checks passed")
    return "\n".join(parts)


def translate_one(answer_en: str, reason_en: str) -> dict:
    """Translate one answer + audit reason to Chinese in a single API call."""
    system = (
        "你是腾讯云TKE产品的技术翻译专家。请将以下内容翻译成中文。"
        "要求：专业术语保留英文（如TKE、qGPU、Karpenter、TDCC等），"
        "数字和URL保持原样，语言简洁专业。"
        "严格按照指定格式输出。"
    )

    query = (
        "请将以下两段内容分别翻译成中文，用 === 分隔两段翻译结果。\n\n"
        "【第一段：MQ回答】\n"
        f"{answer_en}\n\n"
        "【第二段：审计原因】\n"
        f"{reason_en}\n\n"
        "输出格式（严格遵守）：\n"
        "第一段中文翻译\n"
        "===\n"
        "第二段中文翻译"
    )

    with ApiCallTimer(log, "translate") as t:
        result = call_perplexity(query, system=system)
        t["response_len"] = len(result)

    # Split by ===
    if "===" in result:
        parts = result.split("===", 1)
        answer_cn = parts[0].strip()
        reason_cn = parts[1].strip()
    else:
        # Fallback: treat entire result as answer translation
        answer_cn = result.strip()
        reason_cn = reason_en  # keep English if split failed

    # Clean up markdown artifacts
    for prefix in ["【第一段", "【第二段", "第一段", "第二段", "**第一段", "**第二段"]:
        if answer_cn.startswith(prefix):
            answer_cn = answer_cn.split("\n", 1)[-1].strip()
        if reason_cn.startswith(prefix):
            reason_cn = reason_cn.split("\n", 1)[-1].strip()

    return {"answer_cn": answer_cn, "reason_cn": reason_cn}


def main():
    if len(sys.argv) < 3:
        print("Usage: python3 scripts/translate.py <answers_json> <audit_json>")
        sys.exit(1)

    answers_path = Path(sys.argv[1])
    audit_path = Path(sys.argv[2])

    with open(answers_path, encoding="utf-8") as f:
        answers = json.load(f)
    with open(audit_path, encoding="utf-8") as f:
        audit = json.load(f)

    # Output path
    safe_name = answers_path.stem.replace("answers_", "")
    trans_path = Path("cache") / f"translations_{safe_name}.json"

    # Resume
    translations = {}
    if trans_path.exists():
        with open(trans_path, encoding="utf-8") as f:
            translations = json.load(f)
        log.info(f"Resuming: {len(translations)} translations already done")

    total = len(answers)
    log.info(f"Translating {total} answers to Chinese")

    for i, (qnum, ans_data) in enumerate(sorted(answers.items(), key=lambda x: int(x[0])), 1):
        if qnum in translations:
            log.info(f"[{i}/{total}] Q{qnum} — CACHED")
            continue

        answer_en = ans_data.get("answer", "")
        if not answer_en or answer_en.startswith("["):
            translations[qnum] = {"answer_cn": "", "reason_cn": ""}
            log.info(f"[{i}/{total}] Q{qnum} — SKIPPED (no answer)")
            continue

        # Build audit reason
        aud = audit.get(qnum, {})
        reason_en = build_audit_reason_en(aud)

        log.info(f"[{i}/{total}] Q{qnum}: translating...")
        try:
            result = translate_one(answer_en, reason_en)
            translations[qnum] = result
            log.info(f"  -> OK | answer_cn={len(result['answer_cn'])} chars | reason_cn={len(result['reason_cn'])} chars")
        except Exception as e:
            log.error(f"  -> ERROR: {e}")
            translations[qnum] = {"answer_cn": f"[翻译失败: {e}]", "reason_cn": reason_en}

        # Save after each (resume-safe)
        with open(trans_path, "w", encoding="utf-8") as f:
            json.dump(translations, f, ensure_ascii=False, indent=2)

        time.sleep(1)

    log.info("=" * 60)
    log.info(f"TRANSLATION COMPLETE: {trans_path}")
    log.info(f"  Total: {len(translations)}")
    ok = sum(1 for v in translations.values() if v.get("answer_cn") and not v["answer_cn"].startswith("["))
    log.info(f"  OK: {ok} | Failed: {len(translations) - ok}")
    log.info("=" * 60)


if __name__ == "__main__":
    main()
