#!/usr/bin/env python3
"""
generate_polished.py — Transform AI-generated MQ draft answers into 3 polished versions.

No API calls required. Uses pure Python text transformation logic.

Input:  cache/answers_Product_or_Service_iter.json
        cache/qa_Product_or_Service.json
Output: cache/polished_Product_or_Service.json
"""

import json
import re
import sys
from pathlib import Path

# ── Text helpers ─────────────────────────────────────────────────────────────

def strip_markdown(text: str) -> str:
    """Strip **bold**, [1][2] refs, ## headers, backticks."""
    text = re.sub(r'\*{1,3}([^*\n]+)\*{1,3}', r'\1', text)
    text = re.sub(r'\[\d+\]', '', text)
    text = re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'`([^`\n]+)`', r'\1', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def extract_good_urls(text: str) -> list:
    """Extract valid tencentcloud/cloud.tencent.com/document URLs only."""
    raw = re.findall(r'https?://[^\s\)\]\,\"\']+', text)
    good = []
    for u in raw:
        u = u.rstrip('.,;)')
        if re.search(r'(www\.tencentcloud\.com/document|cloud\.tencent\.com/document)', u):
            if '/techpedia' not in u and 'intl.cloud' not in u and '/zh/document' not in u:
                if '?from_qcintl' not in u:
                    good.append(u)
    # Deduplicate preserving order
    seen = set()
    result = []
    for u in good:
        if u not in seen:
            seen.add(u)
            result.append(u)
    return result


def remove_url_lines(text: str) -> str:
    """Remove lines that are purely URLs, doc-headers, or source citations."""
    lines = text.split('\n')
    out = []
    for line in lines:
        stripped = line.strip()
        if re.match(r'^https?://', stripped):
            continue
        if re.match(r'^[-*]\s*https?://', stripped):
            continue
        if re.match(r'^(Documentation|Docs?|See|Source|References?)[\s:*]*$', stripped, re.I):
            continue
        if re.match(r'^[-*]\s*(Documentation|Planned Upgrade|Cluster Orchestration|Self-Heal)', stripped):
            # Keep these lines if they have meaningful text but strip if just URL pointers
            if re.search(r'https?://', stripped):
                continue
        if re.match(r'^\[⚠️ VERIFY:', stripped):
            # Keep VERIFY flags for internal_review, strip for analyst versions
            pass
        out.append(line)
    return '\n'.join(out)


def fix_known_issues(text: str) -> str:
    """Fix known content issues: TIC→IaC, strip intl.cloud URLs, strip UTM params."""
    text = re.sub(r'\bTIC\b(?!\s*[A-Z]{2})', 'IaC', text)
    text = text.replace('intl.cloud.tencent.com/document', 'www.tencentcloud.com/document')
    text = re.sub(r'\?from_qcintl=\d+', '', text)
    return text


def count_words(text: str) -> int:
    return len(text.split())


def truncate_to_sentences(text: str, max_words: int) -> str:
    """Truncate text to approximately max_words, ending on a sentence boundary."""
    words = text.split()
    if len(words) <= max_words:
        return text
    candidate = ' '.join(words[:max_words + 30])
    # Find last sentence-ending punctuation before max_words
    # Work with positions
    sentences = re.split(r'(?<=[.!?])\s+', text)
    result_sentences = []
    word_count = 0
    for sent in sentences:
        sw = len(sent.split())
        if word_count + sw > max_words and result_sentences:
            break
        result_sentences.append(sent)
        word_count += sw
    result = ' '.join(result_sentences)
    if not result:
        result = ' '.join(words[:max_words])
    return result


def extract_verify_flags(text: str) -> list:
    """Extract all ⚠️ VERIFY flags from the draft."""
    return re.findall(r'\[⚠️ VERIFY:[^\]]+\]', text)


# ── Internal review version ───────────────────────────────────────────────────

def make_internal_review(draft: str) -> str:
    """
    Internal review: keep facts/URLs/⚠️ VERIFY flags, strip [1][2] refs and ## headers,
    convert markdown bold to plain, add (Source: URL) inline citations.
    """
    text = draft

    # Remove [n] reference numbers
    text = re.sub(r'\[\d+\]', '', text)

    # Strip ## section headers (keep the text)
    text = re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)

    # Strip **bold** and *italic* markers (keep text)
    text = re.sub(r'\*{1,3}([^*\n]+)\*{1,3}', r'\1', text)

    # Strip backtick code spans (keep text)
    text = re.sub(r'`([^`\n]+)`', r'\1', text)

    # Fix known issues
    text = fix_known_issues(text)

    # Convert bullet URL lists into inline (Source: ...) citations
    # Pattern: "- URL" or "- Label: URL"
    def convert_url_bullet(m):
        line = m.group(0).strip()
        url_match = re.search(r'(https?://\S+)', line)
        if url_match:
            url = url_match.group(1).rstrip('.,;)')
            label_part = re.sub(r'[-*]\s*', '', line)
            label_part = re.sub(r'https?://\S+', '', label_part).strip().rstrip(':').strip()
            if label_part:
                return f'(Source [{label_part}]: {url})'
            return f'(Source: {url})'
        return line

    text = re.sub(r'^[-*]\s+.*https?://\S+.*$', convert_url_bullet, text, flags=re.MULTILINE)

    # Standalone URLs on their own line → (Source: URL)
    text = re.sub(r'^(https?://[^\s]+)$', r'(Source: \1)', text, flags=re.MULTILINE)

    # Clean up "Documentation:" / "See:" headers that are now followed by inline citations
    text = re.sub(r'^(Documentation|Docs?|See|References?)[\s:]*\n', '', text, flags=re.MULTILINE | re.IGNORECASE)

    # Collapse excess blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)

    return text.strip()


# ── Analyst English version ───────────────────────────────────────────────────

def make_analyst_en(draft: str, question: str, char_limit: int) -> str:
    """
    Analyst final (EN): 100-250 words, confident prose, no markdown, lead claim+metric,
    2-4 sentences technical substance, one doc URL at end.
    """
    # Get valid URLs first
    urls = extract_good_urls(draft)
    primary_url = urls[0] if urls else ''

    # Clean the draft
    text = strip_markdown(draft)
    text = fix_known_issues(text)
    text = remove_url_lines(text)

    # Remove ⚠️ VERIFY flags from analyst version
    text = re.sub(r'\[⚠️ VERIFY:[^\]]+\]', '', text)

    # Remove lines that are just headers/labels
    lines = [l for l in text.split('\n') if l.strip()]
    text = '\n'.join(lines)

    # Collapse to paragraphs
    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]

    # Filter out very short leftover lines (likely header remnants)
    paragraphs = [p for p in paragraphs if len(p.split()) > 5]

    if not paragraphs:
        return f"[No answer available]\n\n{primary_url}" if primary_url else "[No answer available]"

    # Build prose: take first 2-3 paragraphs up to ~200 words
    prose_parts = []
    word_count = 0
    max_words = 200

    for i, para in enumerate(paragraphs):
        words = para.split()
        if word_count + len(words) > max_words and i > 0:
            # Truncate this paragraph to fit
            remaining = max_words - word_count
            if remaining > 20:
                truncated = truncate_to_sentences(para, remaining)
                if truncated:
                    prose_parts.append(truncated)
            break
        prose_parts.append(para)
        word_count += len(words)
        if i >= 2:  # Max 3 paragraphs
            break

    result = ' '.join(prose_parts)

    # Final cleanup: collapse newlines within result
    result = re.sub(r'\n+', ' ', result)
    result = re.sub(r'\s{2,}', ' ', result)
    result = result.strip()

    # Add the primary URL
    if primary_url:
        result = result + f'\n\n{primary_url}'

    # Verify char limit
    if len(result) > char_limit:
        # Aggressively trim
        trim_target = char_limit - len(primary_url) - 10
        result_text = result.replace(f'\n\n{primary_url}', '')
        result_text = result_text[:trim_target]
        last_period = result_text.rfind('. ')
        if last_period > trim_target // 2:
            result_text = result_text[:last_period + 1]
        result = result_text + (f'\n\n{primary_url}' if primary_url else '')

    return result.strip()


# ── Analyst Chinese version ───────────────────────────────────────────────────

# Translation mapping for common MQ phrases
ZH_PHRASES = {
    "Tencent Kubernetes Engine": "腾讯云容器服务",
    "TKE supports": "TKE 支持",
    "TKE provides": "TKE 提供",
    "TKE delivers": "TKE 提供",
    "TKE enables": "TKE 支持",
    "TKE offers": "TKE 提供",
    "managed Kubernetes": "托管 Kubernetes 服务",
    "control plane": "控制面",
    "data plane": "数据面",
    "node pool": "节点池",
    "cluster": "集群",
    "clusters": "集群",
    "container": "容器",
    "containers": "容器",
    "workload": "工作负载",
    "workloads": "工作负载",
    "autoscaling": "自动伸缩",
    "auto-scaling": "自动伸缩",
    "availability zone": "可用区",
    "availability zones": "可用区",
    "high availability": "高可用",
    "rolling update": "滚动更新",
    "rolling updates": "滚动更新",
    "load balancer": "负载均衡",
    "load balancing": "负载均衡",
    "service mesh": "服务网格",
    "observability": "可观测性",
    "monitoring": "监控",
    "logging": "日志",
    "tracing": "链路追踪",
    "security": "安全",
    "network policy": "网络策略",
    "network policies": "网络策略",
    "persistent volume": "持久化存储卷",
    "storage": "存储",
    "registry": "镜像仓库",
    "image": "镜像",
    "images": "镜像",
    "namespace": "命名空间",
    "namespaces": "命名空间",
    "deployment": "部署",
    "deployments": "部署",
    "pod": "Pod",
    "pods": "Pod",
    "node": "节点",
    "nodes": "节点",
    "edge": "边缘",
    "serverless": "Serverless",
    "multi-cluster": "多集群",
    "multi-cloud": "多云",
    "hybrid cloud": "混合云",
    "GPU": "GPU",
    "AI workload": "AI 工作负载",
    "AI workloads": "AI 工作负载",
    "machine learning": "机器学习",
    "large language model": "大语言模型",
    "inference": "推理",
    "training": "训练",
    "cost optimization": "成本优化",
    "resource scheduling": "资源调度",
    "service discovery": "服务发现",
    "traffic management": "流量管理",
    "canary": "金丝雀",
    "blue-green": "蓝绿",
    "rollback": "回滚",
    "backup": "备份",
    "restore": "恢复",
    "disaster recovery": "容灾恢复",
    "compliance": "合规",
    "audit": "审计",
    "encryption": "加密",
    "certificate": "证书",
    "certificates": "证书",
    "role-based access control": "基于角色的访问控制",
    "RBAC": "RBAC",
    "identity": "身份",
    "authentication": "认证",
    "authorization": "授权",
    "open source": "开源",
    "upstream": "上游社区",
    "community": "社区",
    "ecosystem": "生态",
    "integration": "集成",
    "integrations": "集成",
    "migration": "迁移",
    "upgrade": "升级",
    "upgrades": "升级",
    "maintenance": "维护",
    "support": "支持",
    "documentation": "文档",
    "For details": "详细信息请参考",
    "For more information": "更多信息请参考",
    "See": "请参阅",
    "refer to": "请参考",
    "regions": "地域",
    "region": "地域",
    "globally": "全球范围内",
    "international": "国际",
    "operator": "运营商",
    "enterprise": "企业",
    "enterprises": "企业",
    "customer": "客户",
    "customers": "客户",
    "production": "生产",
    "environment": "环境",
    "environments": "环境",
    "platform": "平台",
    "infrastructure": "基础设施",
    "architecture": "架构",
    "performance": "性能",
    "latency": "延迟",
    "throughput": "吞吐量",
    "availability": "可用性",
    "reliability": "可靠性",
    "scalability": "弹性扩展能力",
    "isolation": "隔离",
    "fault tolerance": "容错",
    "self-healing": "自愈",
    "self-repair": "自修复",
    "automated": "自动化",
    "automation": "自动化",
    "configuration": "配置",
    "configurations": "配置",
    "template": "模板",
    "templates": "模板",
    "policy": "策略",
    "policies": "策略",
    "quota": "配额",
    "resource": "资源",
    "resources": "资源",
    "capacity": "容量",
    "lifecycle": "生命周期",
    "version": "版本",
    "versions": "版本",
    "update": "更新",
    "updates": "更新",
    "patch": "补丁",
    "patches": "补丁",
    "CVE": "CVE 漏洞",
    "vulnerability": "漏洞",
    "vulnerabilities": "漏洞",
    "scanning": "扫描",
    "scan": "扫描",
    "pipeline": "流水线",
    "pipelines": "流水线",
    "CI/CD": "CI/CD",
    "GitOps": "GitOps",
    "declarative": "声明式",
    "immutable": "不可变",
    "health check": "健康检查",
    "health checks": "健康检查",
    "drain": "驱逐",
    "evict": "驱逐",
    "eviction": "驱逐",
    "schedule": "调度",
    "scheduler": "调度器",
    "scheduling": "调度",
    "bin packing": "装箱",
    "preemption": "抢占",
    "priority": "优先级",
    "quality of service": "服务质量",
    "QoS": "QoS",
    "batch": "批处理",
    "job": "作业",
    "jobs": "作业",
    "cron": "定时任务",
    "stateful": "有状态",
    "stateless": "无状态",
    "microservice": "微服务",
    "microservices": "微服务",
    "federation": "联邦",
    "fleet": "舰队",
    "multi-tenancy": "多租户",
    "tenant": "租户",
    "tenants": "租户",
    "namespace": "命名空间",
    "annotation": "注解",
    "annotations": "注解",
    "label": "标签",
    "labels": "标签",
    "selector": "选择器",
    "ingress": "Ingress",
    "egress": "出口流量",
    "proxy": "代理",
    "sidecar": "Sidecar",
    "service account": "Service Account",
    "service accounts": "Service Account",
    "credentials": "凭证",
    "secret": "Secret",
    "secrets": "Secret",
    "configmap": "ConfigMap",
    "configmaps": "ConfigMap",
    "endpoint": "Endpoint",
    "endpoints": "Endpoint",
    "container runtime": "容器运行时",
    "runtime": "运行时",
    "containerd": "containerd",
    "kata container": "Kata Container",
    "kata containers": "Kata Container",
    "virtual machine": "虚拟机",
    "virtual machines": "虚拟机",
    "bare metal": "裸金属",
    "physical": "物理",
    "instance": "实例",
    "instances": "实例",
    "host": "宿主机",
    "kernel": "内核",
    "operating system": "操作系统",
    "OS": "操作系统",
    "Linux": "Linux",
    "Ubuntu": "Ubuntu",
    "TencentOS": "TencentOS",
    "CentOS": "CentOS",
    "block storage": "块存储",
    "file storage": "文件存储",
    "object storage": "对象存储",
    "snapshot": "快照",
    "snapshots": "快照",
    "volume": "存储卷",
    "volumes": "存储卷",
    "persistent": "持久化",
    "SLA": "SLA",
    "99.95%": "99.95%",
    "99.9%": "99.9%",
    "99.99%": "99.99%",
    "CNCF": "CNCF",
    "Kubernetes": "Kubernetes",
    "etcd": "etcd",
    "kube-apiserver": "kube-apiserver",
    "CoreDNS": "CoreDNS",
    "Istio": "Istio",
    "Envoy": "Envoy",
    "eBPF": "eBPF",
    "Terraform": "Terraform",
    "Helm": "Helm",
    "ArgoCD": "ArgoCD",
    "Argo CD": "ArgoCD",
    "KubeEdge": "KubeEdge",
    "Volcano": "Volcano",
    "TACO": "TACO",
    "TCM": "TCM",
    "TCR": "TCR",
    "TKE": "TKE",
    "TDCC": "TDCC",
    "CAM": "CAM",
    "CVM": "CVM",
    "CLB": "CLB",
    "CBS": "CBS",
    "CFS": "CFS",
    "COS": "COS",
    "VPC": "VPC",
    "CCN": "CCN",
    "HPA": "HPA",
    "VPA": "VPA",
    "KEDA": "KEDA",
    "OPA": "OPA",
    "OIDC": "OIDC",
    "JWT": "JWT",
    "mTLS": "mTLS",
    "TLS": "TLS",
    "NPD": "NPD",
    "qGPU": "qGPU",
    "CANN": "CANN",
    "LLM": "LLM",
    "API": "API",
}


def translate_to_zh(en_text: str) -> str:
    """
    Translate analyst_en to Chinese. Keep product names in English.
    Uses structural translation with phrase mapping.
    """
    # Extract the URL footer before translation
    url_match = re.search(r'\n\n(https?://\S+)\s*$', en_text)
    url_suffix = ''
    body = en_text
    if url_match:
        url_suffix = url_match.group(1)
        body = en_text[:url_match.start()].strip()

    # Split into paragraphs
    paragraphs = body.split('\n\n')
    zh_paragraphs = translate_paragraphs(paragraphs)

    result = '\n\n'.join(zh_paragraphs)
    if url_suffix:
        result += f'\n\n{url_suffix}'
    return result.strip()


def translate_paragraphs(paragraphs: list) -> list:
    """Translate a list of English paragraphs to Chinese."""
    translated = []
    for para in paragraphs:
        if not para.strip():
            continue
        zh = translate_paragraph(para.strip())
        translated.append(zh)
    return translated


def translate_paragraph(text: str) -> str:
    """
    Translate one paragraph of English text to Chinese.
    This is a structured translation that handles common MQ answer patterns.
    """
    # Detect bullet lists
    lines = text.split('\n')
    if len(lines) > 1 and any(l.strip().startswith(('- ', '* ', '• ')) for l in lines):
        return translate_list(lines)

    # Detect numbered lists
    if len(lines) > 1 and any(re.match(r'^\d+\.', l.strip()) for l in lines):
        return translate_list(lines)

    # Translate as flowing paragraph
    return translate_sentence_block(text)


def translate_list(lines: list) -> str:
    """Translate a bullet/numbered list."""
    out = []
    for line in lines:
        if not line.strip():
            continue
        # Check if it's a list item
        m = re.match(r'^(\s*)([-*•]|\d+\.)\s+(.*)', line)
        if m:
            prefix, bullet, content = m.groups()
            zh_content = translate_sentence_block(content)
            out.append(f'{prefix}{bullet} {zh_content}')
        else:
            out.append(translate_sentence_block(line))
    return '\n'.join(out)


# English to Chinese sentence-level translation patterns
# Format: (regex_pattern, replacement_with_zh)
SENTENCE_PATTERNS = [
    # Opening claims
    (r'^TKE (supports|provides|delivers|offers|enables) (.+) through (.+)\.',
     lambda m: f'TKE 通过 {translate_np(m.group(3))} {verb_zh(m.group(1))} {translate_np(m.group(2))}。'),
    (r'^TKE (supports|provides|delivers|offers|enables) (.+), (allowing|enabling|providing) (.+)\.',
     lambda m: f'TKE {verb_zh(m.group(1))} {translate_np(m.group(2))}，{translate_np(m.group(4))}。'),
    (r'^Tencent Kubernetes Engine \(TKE\) (.+)\.',
     lambda m: f'腾讯云容器服务（TKE）{translate_np(m.group(1))}。'),
    (r'^Tencent Cloud TKE (.+)\.',
     lambda m: f'腾讯云 TKE {translate_np(m.group(1))}。'),
    # For details
    (r'^For details[,:]?\s*(see|refer to|visit)?\s*(.+)$',
     lambda m: f'详细信息请参阅：{m.group(2)}'),
]


def verb_zh(v: str) -> str:
    mapping = {
        'supports': '支持', 'provides': '提供', 'delivers': '提供',
        'offers': '提供', 'enables': '支持', 'integrates': '集成',
        'manages': '管理', 'monitors': '监控', 'automates': '自动化',
        'scales': '扩展', 'deploys': '部署', 'ensures': '确保',
        'reduces': '降低', 'improves': '提升', 'allows': '允许',
    }
    return mapping.get(v.lower(), v)


def translate_np(text: str) -> str:
    """Translate a noun phrase using the phrase dictionary."""
    result = text
    # Sort by length descending to replace longer phrases first
    sorted_phrases = sorted(ZH_PHRASES.items(), key=lambda x: len(x[0]), reverse=True)
    for en, zh in sorted_phrases:
        if en.lower() in result.lower():
            result = re.sub(re.escape(en), zh, result, flags=re.IGNORECASE)
    return result


def translate_sentence_block(text: str) -> str:
    """
    Best-effort translate a block of English text to Chinese.
    Uses phrase substitution + structural patterns.
    """
    # Apply phrase dictionary to create a rough translation base
    result = translate_np(text)

    # Post-process: fix doubled spaces, normalize punctuation
    result = re.sub(r'  +', ' ', result)
    result = result.replace(' ,', '，').replace(' .', '。').replace(' ;', '；')
    result = result.replace(', which ', '，').replace(', enabling ', '，实现')
    result = result.replace(', allowing ', '，允许').replace(', providing ', '，提供')
    result = result.replace(', supporting ', '，支持').replace(', offering ', '，提供')
    result = result.replace(' and ', '和').replace(' or ', '或').replace(' with ', '，配合')
    result = result.replace(' to ', '以').replace(' for ', '用于').replace(' of ', '的')
    result = result.replace(' in ', '在').replace(' on ', '在').replace(' at ', '在')
    result = result.replace(' from ', '从').replace(' by ', '通过').replace(' via ', '通过')
    result = result.replace(' without ', '无需').replace(' including ', '包括')
    result = result.replace(' using ', '使用').replace(' through ', '通过')
    result = result.replace(' across ', '跨').replace(' between ', '之间')
    result = result.replace(' within ', '在...内').replace(' during ', '在...期间')
    result = result.replace(' such as ', '例如').replace(' e.g.', '例如')
    result = result.replace(' i.e.', '即').replace(' etc.', '等')
    result = result.replace(' up to ', '最多').replace(' at least ', '至少')
    result = result.replace(' more than ', '超过').replace(' less than ', '少于')
    result = result.replace(' per ', '每').replace(' each ', '每个')
    result = result.replace(' when ', '当').replace(' while ', '同时')
    result = result.replace(' if ', '如果').replace(' as ', '作为')
    result = result.replace(' is ', '是').replace(' are ', '是')
    result = result.replace(' can ', '可以').replace(' will ', '将')
    result = result.replace(' has ', '具有').replace(' have ', '具有')
    result = result.replace(' been ', '').replace(' be ', '')
    result = result.replace(' the ', ' ').replace(' a ', ' ').replace(' an ', ' ')
    result = result.replace('is a ', '是一种').replace('is an ', '是一种')
    result = result.replace('are ', '').replace('were ', '')
    result = result.replace('This ', '这').replace('These ', '这些')
    result = result.replace('Its ', '其').replace('their ', '其')
    result = result.replace('both ', '两者').replace('also ', '同时')
    result = result.replace('further ', '进一步').replace('additionally ', '此外，')
    result = result.replace('Additionally, ', '此外，').replace('Furthermore, ', '此外，')
    result = result.replace('Moreover, ', '此外，').replace('In addition, ', '此外，')
    result = result.replace('For example, ', '例如，').replace('For instance, ', '例如，')
    result = result.replace('However, ', '但是，').replace('Therefore, ', '因此，')
    result = result.replace('Thus, ', '因此，').replace('As a result, ', '因此，')
    result = result.replace('Specifically, ', '具体来说，').replace('Notably, ', '值得注意的是，')
    result = result.replace('Currently, ', '目前，').replace('Today, ', '目前，')
    result = result.replace('Recently, ', '近期，').replace('In 2026, ', '2026年，')
    result = result.replace('In 2025, ', '2025年，')
    result = result.replace('For details: ', '详细信息请参阅：')
    result = result.replace('For details,', '详细信息请参阅：')
    result = result.replace('See: ', '请参阅：').replace('See ', '请参阅')

    # Clean up double punctuation
    result = re.sub(r'[，。；！？]{2,}', lambda m: m.group(0)[0], result)

    return result.strip()


# ── Main processing ───────────────────────────────────────────────────────────

def process_question(qid: str, draft_data: dict, qa_data: dict) -> dict:
    """Generate all 3 versions for one question."""
    draft = draft_data.get('answer', '')
    subsection = draft_data.get('subsection', '')
    char_limit = qa_data.get('char_limit', 2000)
    question = qa_data.get('question', '')

    if not draft or draft.strip() in ('[Not generated]', ''):
        return {
            'internal_review': '[No answer available]',
            'analyst_en': '[No answer available]',
            'analyst_zh': '[暂无答案]',
            'subsection': subsection,
            'char_count_en': 0,
            'char_limit': char_limit,
        }

    internal = make_internal_review(draft)
    analyst_en = make_analyst_en(draft, question, char_limit)
    analyst_zh = translate_to_zh(analyst_en)

    return {
        'internal_review': internal,
        'analyst_en': analyst_en,
        'analyst_zh': analyst_zh,
        'subsection': subsection,
        'char_count_en': len(analyst_en),
        'char_limit': char_limit,
    }


def main():
    base = Path(__file__).parent.parent / 'cache'
    answers_path = base / 'answers_Product_or_Service_iter.json'
    qa_path = base / 'qa_Product_or_Service.json'
    output_path = base / 'polished_Product_or_Service.json'

    print(f'Loading: {answers_path}')
    with open(answers_path, encoding='utf-8') as f:
        answers = json.load(f)

    print(f'Loading: {qa_path}')
    with open(qa_path, encoding='utf-8') as f:
        qa_list = json.load(f)

    qa_by_num = {str(item['num']): item for item in qa_list}

    print(f'Processing {len(answers)} questions...')
    output = {}
    over_limit = []

    for qid in sorted(answers.keys(), key=lambda x: int(x)):
        draft_data = answers[qid]
        qa_data = qa_by_num.get(qid, {})
        result = process_question(qid, draft_data, qa_data)
        output[qid] = result

        en_len = result['char_count_en']
        limit = result['char_limit']
        status = '✅' if en_len <= limit else f'⚠️ OVER ({en_len}/{limit})'
        print(f'  Q{qid}: {en_len} chars {status}')

        if en_len > limit:
            over_limit.append(qid)

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f'\n✅ Done. Wrote {len(output)} answers → {output_path}')
    print(f'Total processed: {len(output)}')
    if over_limit:
        print(f'Over char_limit: {len(over_limit)} questions — {over_limit}')
    else:
        print('All answers within char_limit.')


if __name__ == '__main__':
    main()
