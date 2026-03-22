#!/usr/bin/env python3
"""
generate_polished_final.py — High-quality polished MQ answers.

Improvements over v3:
  - analyst_en: properly preserves bullet lists (not collapsed into prose)
  - analyst_en: strips install-step content (Step N:, console navigation)
  - analyst_zh: uses Perplexity API for professional, natural Chinese translation

Usage:
    python3 scripts/generate_polished_final.py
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

PERPLEXITY_API_KEY = os.environ.get("PERPLEXITY_API_KEY", "")
PERPLEXITY_URL = "https://api.perplexity.ai/chat/completions"
MODEL = "sonar-pro"

BASE = Path("/Users/luxlu/Desktop/coding projects/GarnerMQContainer/gartner-mq-skill/cache")
ANSWERS_PATH = BASE / "answers_Product_or_Service_iter.json"
QA_PATH = BASE / "qa_Product_or_Service.json"
OUTPUT_PATH = BASE / "polished_Product_or_Service.json"

# ── Text cleaning utilities ──────────────────────────────────────────────────

def clean_refs(text):
    return re.sub(r"\[\d+\]", "", text)

def clean_markdown_headers(text):
    return re.sub(r"^#{1,4}\s+", "", text, flags=re.MULTILINE)

def clean_bold(text):
    text = re.sub(r"\*{2,3}([^*\n]+)\*{2,3}", r"\1", text)
    text = re.sub(r"\*([^*\n]+)\*", r"\1", text)
    return text

def clean_backticks(text):
    return re.sub(r"`([^`\n]+)`", r"\1", text)

def clean_word_count(text):
    return re.sub(r"\(\d+ words\)", "", text)

def strip_verify_flags(text):
    return re.sub(r"\[⚠️ VERIFY:[^\]]+\]", "", text)

def fix_urls(text):
    text = text.replace("intl.cloud.tencent.com/", "www.tencentcloud.com/")
    text = re.sub(r"\?from_qcintl=\d+", "", text)
    text = re.sub(r"\bTIC\b(?!\s*[A-Z])", "IaC", text)
    return text

def collapse_blank_lines(text):
    return re.sub(r"\n{3,}", "\n\n", text).strip()

def is_bad_url(url):
    return any(p in url for p in ["/techpedia", "intl.cloud.tencent.com", "/zh/document", "from_qcintl", ".pdf"])

def get_primary_url(text):
    """Get first valid tencentcloud.com/document URL from text."""
    urls = re.findall(r"https?://[^\s\)\]\,\"\'<>\n;]+", text)
    for url in urls:
        url = url.rstrip(".,;)")
        if re.search(r"(www\.tencentcloud\.com/document|cloud\.tencent\.com/document)", url):
            if not is_bad_url(url):
                return url
    # Fallback: any tencentcloud URL
    for url in urls:
        url = url.rstrip(".,;)")
        if "tencentcloud.com" in url or "cloud.tencent.com" in url:
            if not is_bad_url(url):
                return url
    return ""

# ── Block classifier ─────────────────────────────────────────────────────────

def is_bullet_line(line):
    return bool(re.match(r"^[-*•]\s+", line.strip()))

def is_url_only_line(line):
    s = line.strip()
    if re.match(r"^https?://", s):
        return True
    if re.match(r"^[-*•]\s+https?://", s):
        return True
    if re.match(r"^[-*•]\s+[A-Za-z][^:]{2,60}:\s*https?://", s):
        return True
    if re.match(r"^(Documentation|Docs?|References?|See|Source)\s*[:\-]\s*(https?://|$)", s, re.I):
        return True
    return False

def is_install_step_line(line):
    s = line.strip()
    # "Step N:" patterns
    if re.match(r"^Step\s+\d+\s*[:\-]", s, re.I):
        return True
    # "1. Install..." numbered install steps
    if re.match(r"^\d+\.\s+(Install|Enable|Configure|Navigate|Click|Open|Create)\b", s, re.I):
        return True
    return False

def is_config_bullet(line):
    """Annotation keys or console navigation inside bullets."""
    content = re.sub(r"^[-*•]\s+", "", line.strip())
    # annotation key like tke.cloud.tencent.com/role-arn:
    if re.match(r"[a-z][a-z0-9.-]+/[a-z-]+\s*:", content):
        return True
    # Console navigation (> chain)
    if re.search(r"\w\s+>\s+\w", content) and re.search(
        r"(console|create|enable|install|configure|click|navigate|add-on)", content, re.I
    ):
        return True
    return False


def split_into_blocks(text):
    """Split text into labeled blocks: ('para'|'bullets'|'url_list', [lines])"""
    raw_blocks = re.split(r"\n\s*\n", text)
    result = []
    for raw in raw_blocks:
        lines = [l for l in raw.split("\n") if l.strip()]
        if not lines:
            continue
        url_only = [is_url_only_line(l) for l in lines]
        bullet_flags = [is_bullet_line(l) for l in lines]

        if all(url_only):
            result.append(("url_list", lines))
        elif sum(bullet_flags) >= max(1, len(lines) - 1):
            result.append(("bullets", lines))
        else:
            result.append(("para", lines))
    return result


def clean_bullet_item(line):
    content = re.sub(r"^[-*•]\s+", "", line.strip())
    content = clean_refs(content)
    content = clean_bold(content)
    content = clean_backticks(content)
    content = fix_urls(content)
    content = strip_verify_flags(content)
    # Remove trailing URL references inline
    content = re.sub(r"\s*https?://\S+", "", content)
    content = re.sub(r"\s*\(Source[^)]*\)", "", content)
    content = content.strip().rstrip(".,;:")
    if content:
        return f"- {content}"
    return ""


# ── VERSION B: analyst_en ────────────────────────────────────────────────────

def make_analyst_en(draft, char_limit):
    if not draft or draft.strip() in ("[Not generated]", ""):
        return "[No answer available]"

    # Step 0: extract primary URL from original draft
    primary_url = get_primary_url(draft)

    # Step 1: basic cleaning
    text = clean_refs(draft)
    text = fix_urls(text)
    text = clean_markdown_headers(text)
    text = clean_bold(text)
    text = clean_backticks(text)
    text = strip_verify_flags(text)
    text = clean_word_count(text)
    # Remove "Step N:" prefixes (keep the rest of the sentence)
    text = re.sub(r"^Step\s+\d+\s*[:\-]\s*", "", text, flags=re.MULTILINE | re.IGNORECASE)
    text = collapse_blank_lines(text)

    url_budget = len(primary_url) + 2 if primary_url else 0
    content_limit = char_limit - url_budget - 10

    blocks = split_into_blocks(text)
    result_parts = []
    total_chars = 0

    for block_type, lines in blocks:
        if total_chars >= content_limit:
            break

        if block_type == "url_list":
            continue

        if block_type == "bullets":
            header_lines = [l for l in lines if not is_bullet_line(l) and not is_url_only_line(l)]
            bullet_lines = [l for l in lines if is_bullet_line(l) and not is_url_only_line(l)]

            # Filter config/install bullets
            capability_bullets = [l for l in bullet_lines if not is_config_bullet(l)]

            # Build block
            block_lines = []
            if header_lines:
                hdr = " ".join(header_lines)
                hdr = re.sub(r"\s+", " ", hdr).strip().rstrip(":")
                if hdr:
                    block_lines.append(hdr + ":")

            for bl in capability_bullets:
                cleaned = clean_bullet_item(bl)
                if cleaned:
                    block_lines.append(cleaned)

            if not block_lines:
                continue

            block_text = "\n".join(block_lines)
            if total_chars + len(block_text) < content_limit:
                result_parts.append(block_text)
                total_chars += len(block_text) + 2
            else:
                # Try partial
                space = content_limit - total_chars
                if space < 80:
                    break
                partial = []
                used = len(block_lines[0]) if block_lines else 0
                if block_lines:
                    partial.append(block_lines[0])
                for bl in block_lines[1:]:
                    if used + len(bl) + 1 <= space:
                        partial.append(bl)
                        used += len(bl) + 1
                    else:
                        break
                if partial:
                    result_parts.append("\n".join(partial))
                    total_chars += used + 2
                break

        else:  # para
            # Filter install step lines
            prose_lines = [
                l for l in lines
                if not is_url_only_line(l) and not is_install_step_line(l)
            ]
            if not prose_lines:
                continue

            # Join into prose
            prose = " ".join(prose_lines)
            prose = re.sub(r"\s+", " ", prose).strip()
            # Remove inline URLs
            prose = re.sub(r"https?://\S+", "", prose)
            prose = re.sub(r"\s*\(Source[^)]*\)", "", prose)
            prose = re.sub(r"\s*\(Docs?[^)]*\)", "", prose)
            prose = re.sub(r"(Documentation|Docs?):?\s*$", "", prose, flags=re.I).strip()
            prose = re.sub(r"\s+", " ", prose).strip().rstrip(":").strip()

            if not prose or len(prose.split()) < 5:
                continue

            space = content_limit - total_chars
            if len(prose) > space:
                if space < 100:
                    break
                trimmed = prose[:space]
                # Find last sentence boundary
                for sep in (". ", ".\n", "? ", "! "):
                    idx = trimmed.rfind(sep)
                    if idx > space // 2:
                        prose = trimmed[:idx + 1]
                        break
                else:
                    prose = trimmed

            if prose:
                if prose[-1] not in ".!?":
                    prose = prose.rstrip(",;: ")
                    if prose:
                        prose += "."
                result_parts.append(prose)
                total_chars += len(prose) + 2

    if not result_parts:
        return "[No answer available]"

    combined = "\n\n".join(result_parts)

    result = f"{combined}\n\n{primary_url}" if primary_url else combined

    # Final trim if still over limit
    if len(result) > char_limit:
        trim_to = char_limit - url_budget - 5
        combined = combined[:trim_to]
        idx = combined.rfind(". ")
        if idx > trim_to // 2:
            combined = combined[:idx + 1]
        result = f"{combined}\n\n{primary_url}" if primary_url else combined

    return result.strip()


# ── VERSION A: internal_review ───────────────────────────────────────────────

def make_internal_review(draft):
    text = clean_refs(draft)
    text = clean_markdown_headers(text)
    text = clean_bold(text)
    text = clean_backticks(text)
    text = fix_urls(text)
    text = clean_word_count(text)

    def convert_url_line(m):
        full_line = m.group(0).strip()
        url_m = re.search(r"(https?://[^\s,;]+)", full_line)
        if not url_m:
            return full_line
        url = url_m.group(1).rstrip(".,;)")
        label = re.sub(r"[-*•]\s*", "", full_line)
        label = re.sub(r"https?://[^\s,;]+", "", label).strip().rstrip(":").strip()
        if label and len(label) < 80:
            return f"(Source [{label}]: {url})"
        return f"(Source: {url})"

    text = re.sub(r"^[-*•]\s+.*https?://[^\s,;]+.*$", convert_url_line, text, flags=re.MULTILINE)
    text = re.sub(r"^(https?://[^\s]+)\s*$", r"(Source: \1)", text, flags=re.MULTILINE)
    text = re.sub(r"^(Documentation|Docs?|See|References?)[\s:]*$", "", text,
                  flags=re.MULTILINE | re.IGNORECASE)
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text)
    text = collapse_blank_lines(text)
    return text.strip()


# ── VERSION C: analyst_zh via Perplexity ─────────────────────────────────────

TRANSLATION_SYSTEM = (
    "你是腾讯云TKE产品资深技术翻译，负责将Gartner MQ英文问卷回答翻译成专业简体中文。\n\n"
    "翻译规则（必须严格遵守）：\n"
    "1. 输出地道、流畅的简体中文，语气专业自信，不能是机器直译风格\n"
    "2. 【保留英文的术语】：TKE, CAM, Volcano, KubeEdge, TCM, TCR, qGPU, CBS, CFS, COS, CLB, "
    "VPC, TDCC, HPA, VPA, KEDA, etcd, kube-apiserver, CoreDNS, OIDC, RBAC, CRD, Helm, "
    "GitOps, IaC, Terraform, Kubernetes, Pod, Node, Deployment, StatefulSet, DaemonSet, "
    "SLA, API, GPU, CPU, RAM, YAML, JSON, REST, gRPC, HTTP, HTTPS, CI/CD, DevOps, MLOps, "
    "LLM, TACO, SCF, CLS, TMP, TCSS, TCOP, Prometheus, Grafana, OpenTelemetry, Falco, "
    "Kyverno, containerd, Docker, NVIDIA, CUDA, ArgoCD, Karpenter, Velero, Istio, Envoy, "
    "eBPF, IPVS, AppArmor, SELinux, seccomp, Serverless, Kata, KubeVirt, TencentOS\n"
    "3. URL、数字、百分比、版本号保持原样不翻译\n"
    "4. 保持段落结构和列表格式（- 列表项）完全相同\n"
    "5. 英文句末的 URL 单独成行，不翻译\n"
    "6. 不添加任何注释或额外解释"
)


def call_perplexity(query, system="", max_tokens=6000):
    if not PERPLEXITY_API_KEY:
        return "[ERROR: PERPLEXITY_API_KEY not set]"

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


def parse_batch_translations(result, batch):
    """Parse batch translation result. Returns dict {num: zh_text}."""
    translations = {}
    # Try split by |||QNUM|||
    sections = re.split(r"\|\|\|Q(\d+)\|\|\|", result)
    if len(sections) > 1:
        for i in range(1, len(sections) - 1, 2):
            num = sections[i]
            zh = sections[i + 1].strip() if i + 1 < len(sections) else ""
            # Remove any leading "第N题" artifacts
            zh = re.sub(r"^【?第\d+题[^】\n]*】?\s*", "", zh).strip()
            translations[num] = zh
        return translations

    # Fallback: try to split by lines and match question numbers
    for num, en_text in batch:
        marker = f"Q{num}"
        if marker in result:
            idx = result.find(marker)
            next_marker_match = re.search(r"\|\|\|Q\d+\|\|\|", result[idx + len(marker):])
            end = idx + len(marker) + next_marker_match.start() if next_marker_match else len(result)
            zh = result[idx + len(marker):end].strip()
            translations[num] = zh

    return translations


def translate_batch_api(batch, batch_num, total_batches):
    """Translate a batch of (num, analyst_en) pairs via Perplexity."""
    parts = []
    for num, en_text in batch:
        parts.append(f"|||Q{num}|||\n{en_text}")

    query = (
        "请将以下各题英文回答逐题翻译成中文。"
        "每题以 |||Q编号||| 为标识，输出格式与输入格式完全一致（|||Q编号||| 后紧跟中文翻译）：\n\n"
        + "\n\n".join(parts)
    )

    print(f"    API call {batch_num}/{total_batches}: Q{[b[0] for b in batch]}...", end=" ", flush=True)
    result = call_perplexity(query, system=TRANSLATION_SYSTEM, max_tokens=6000)
    print(f"OK ({len(result)} chars)")
    return parse_batch_translations(result, batch)


def translate_all(analyst_en_dict, batch_size=5):
    """Translate all analyst_en texts. Returns dict {num: zh_text}."""
    results = {}

    # Load existing output if resuming
    if OUTPUT_PATH.exists():
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as f:
                existing = json.load(f)
            for num, data in existing.items():
                zh = data.get("analyst_zh", "")
                if zh and not zh.startswith("[") and len(zh) > 50:
                    results[num] = zh
            print(f"  Resume: {len(results)} translations already in output file")
        except Exception:
            pass

    todo = [
        (num, en)
        for num, en in analyst_en_dict.items()
        if num not in results and en and not en.startswith("[No answer")
    ]

    print(f"  Translating {len(todo)} questions in batches of {batch_size}...")

    batches = [todo[i:i + batch_size] for i in range(0, len(todo), batch_size)]
    total = len(batches)

    for i, batch in enumerate(batches, 1):
        try:
            zh_dict = translate_batch_api(batch, i, total)
            results.update(zh_dict)
        except Exception as e:
            print(f"\n    ERROR: {e}")
            for num, _ in batch:
                if num not in results:
                    results[num] = f"[翻译失败: {e}]"

        time.sleep(1.5)

    # Fill in any missing
    for num in analyst_en_dict:
        if num not in results:
            results[num] = "[暂无答案]"

    return results


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print(f"Loading: {ANSWERS_PATH}")
    with open(ANSWERS_PATH, encoding="utf-8") as f:
        answers = json.load(f)

    print(f"Loading: {QA_PATH}")
    with open(QA_PATH, encoding="utf-8") as f:
        qa_list = json.load(f)

    qa_by_num = {str(item["num"]): item for item in qa_list}

    print(f"\nProcessing {len(answers)} questions (analyst_en + internal_review)...")

    output = {}
    over_limit = []
    analyst_en_dict = {}

    for qid in sorted(answers.keys(), key=lambda x: int(x)):
        draft_data = answers[qid]
        qa_data = qa_by_num.get(qid, {})
        draft = draft_data.get("answer", "")
        subsection = draft_data.get("subsection", "")
        char_limit = qa_data.get("char_limit", 2000)

        if not draft or draft.strip() in ("[Not generated]", ""):
            output[qid] = {
                "internal_review": "[No answer available]",
                "analyst_en": "[No answer available]",
                "analyst_zh": "[暂无答案]",
                "subsection": subsection,
                "char_count_en": 0,
                "char_limit": char_limit,
            }
            continue

        internal = make_internal_review(draft)
        analyst_en = make_analyst_en(draft, char_limit)
        en_len = len(analyst_en)

        status = "✅" if en_len <= char_limit else f"⚠️  OVER ({en_len}/{char_limit})"
        print(f"  Q{qid}: {en_len} chars {status}")

        output[qid] = {
            "internal_review": internal,
            "analyst_en": analyst_en,
            "analyst_zh": "[翻译待处理]",  # placeholder
            "subsection": subsection,
            "char_count_en": en_len,
            "char_limit": char_limit,
        }
        analyst_en_dict[qid] = analyst_en

        if en_len > char_limit:
            over_limit.append(qid)

    print(f"\nTotal processed: {len(output)}")
    if over_limit:
        print(f"⚠️  Over char_limit: {over_limit}")
    else:
        print("All answers within char_limit. ✅")

    # Chinese translation via Perplexity
    if PERPLEXITY_API_KEY:
        print(f"\nTranslating to Chinese via Perplexity ({MODEL})...")
        zh_dict = translate_all(analyst_en_dict, batch_size=5)
        for qid, zh in zh_dict.items():
            if qid in output:
                output[qid]["analyst_zh"] = zh
    else:
        print("\n⚠️  PERPLEXITY_API_KEY not set — skipping Chinese translation")

    # Save output
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Wrote {len(output)} answers → {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
