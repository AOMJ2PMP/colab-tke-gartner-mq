#!/usr/bin/env python3
"""
generate_polished_v2.py — Transform AI-generated MQ draft answers into 3 polished versions.
Produces high-quality output through smart text transformation.
"""

import json
import re
import sys
from pathlib import Path


# ── Text cleaning utilities ───────────────────────────────────────────────────

def clean_refs(text: str) -> str:
    """Remove [1][2] reference markers."""
    return re.sub(r'\[\d+\]', '', text)


def clean_markdown_headers(text: str) -> str:
    """Convert ## headers to plain text."""
    return re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)


def clean_bold_italic(text: str) -> str:
    """Strip **bold** and *italic* markers."""
    text = re.sub(r'\*{2,3}([^*\n]+)\*{2,3}', r'\1', text)
    text = re.sub(r'\*([^*\n]+)\*', r'\1', text)
    return text


def clean_backticks(text: str) -> str:
    """Strip `code` spans."""
    return re.sub(r'`([^`\n]+)`', r'\1', text)


def clean_word_count_artifacts(text: str) -> str:
    """Remove inline word count markers like (198 words)."""
    text = re.sub(r'\(\d+ words\)', '', text)
    return text


def collapse_blank_lines(text: str) -> str:
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def get_valid_urls(text: str) -> list:
    """Extract valid document URLs only (no techpedia, no intl.cloud, no UTM params)."""
    raw = re.findall(r'https?://[^\s\)\]\,\"\'<>\n]+', text)
    good = []
    for u in raw:
        u = u.rstrip('.,;)')
        # Must be official docs
        if not re.search(r'(www\.tencentcloud\.com/document|cloud\.tencent\.com/document)', u):
            continue
        # Exclude bad patterns
        if any(bad in u for bad in ['/techpedia', 'intl.cloud.tencent.com', '/zh/document', '?from_qcintl']):
            continue
        # Strip UTM params
        u = re.sub(r'\?[^/\s]*$', '', u) if '?' in u and '/document/' not in u.split('?')[-1] else u
        if u not in good:
            good.append(u)
    return good


def fix_url_in_text(text: str) -> str:
    """Fix intl.cloud URLs, strip UTM params, remove techpedia URLs from text."""
    # Fix intl.cloud.tencent.com → www.tencentcloud.com
    text = text.replace('intl.cloud.tencent.com/document', 'www.tencentcloud.com/document')
    # Strip UTM params
    text = re.sub(r'\?from_qcintl=\d+', '', text)
    # Fix TIC → IaC (but not in URLs or product names like "TIC" in TTCS)
    text = re.sub(r'\bTIC\b(?!\s*[A-Z])', 'IaC', text)
    return text


def strip_url_lines(text: str) -> str:
    """Remove lines that are purely documentation/URL pointers."""
    lines = text.split('\n')
    out = []
    skip_next_blank = False
    for line in lines:
        s = line.strip()
        # Skip pure URL lines
        if re.match(r'^https?://', s):
            continue
        # Skip bullet URL lines
        if re.match(r'^[-*•]\s+https?://', s):
            continue
        # Skip "Documentation:" / "Docs:" / "See:" headers without content
        if re.match(r'^(Documentation|Docs?|References?|See|Source)\s*[:\-]\s*$', s, re.I):
            continue
        # Skip markdown link lines that are pure URL references
        if re.match(r'^\[.+\]\(https?://', s) and len(s) < 200:
            # Keep if has meaningful label text beyond just a title
            pass
        # Skip "- Label: URL" lines
        if re.match(r'^[-*]\s+[A-Za-z /()]+:\s*https?://', s):
            continue
        out.append(line)
    return '\n'.join(out)


def strip_verify_flags(text: str) -> str:
    """Remove ⚠️ VERIFY flags from analyst-facing versions."""
    text = re.sub(r'\[⚠️ VERIFY:[^\]]+\]', '', text)
    return text


def convert_steps_to_prose(text: str) -> str:
    """Convert Step 1/Step 2 manual-style content to prose."""
    # Remove "Step N:" prefixes, converting to flowing text
    text = re.sub(r'Step \d+:\s*', '', text, flags=re.IGNORECASE)
    # Remove standalone "How It Works" / "Key Capabilities" headers
    text = re.sub(r'^(How It Works|Key Capabilities|Core Capabilities|How it works)\s*$', '',
                  text, flags=re.MULTILINE | re.IGNORECASE)
    return text


def table_to_prose(text: str) -> str:
    """Convert markdown tables to sentences."""
    # If table detected, remove the table (complex to convert properly)
    lines = text.split('\n')
    out = []
    in_table = False
    for line in lines:
        if '|' in line and re.match(r'\s*\|', line):
            in_table = True
            continue
        if in_table and re.match(r'\s*\|?[-|: ]+\|', line):
            continue
        in_table = False
        out.append(line)
    return '\n'.join(out)


def extract_paragraphs(text: str) -> list:
    """Split text into paragraphs, filtering very short ones."""
    paras = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    return [p for p in paras if len(p.split()) > 8]


def build_prose_from_draft(draft: str, max_words: int = 230) -> str:
    """
    Build clean prose from draft for analyst_en.
    Takes substantive paragraphs up to max_words.
    """
    # Full cleaning pipeline
    text = clean_refs(draft)
    text = fix_url_in_text(text)
    text = strip_url_lines(text)
    text = clean_markdown_headers(text)
    text = clean_bold_italic(text)
    text = clean_backticks(text)
    text = strip_verify_flags(text)
    text = convert_steps_to_prose(text)
    text = table_to_prose(text)
    text = clean_word_count_artifacts(text)
    text = collapse_blank_lines(text)

    paras = extract_paragraphs(text)
    if not paras:
        return ""

    # Build result up to max_words
    result_parts = []
    word_count = 0
    for i, para in enumerate(paras):
        # Skip paragraphs that are just header artifacts
        if re.match(r'^(No differences|Product differences|Support is consistent|Across products)',
                    para, re.IGNORECASE) and i > 1:
            continue
        words = para.split()
        if word_count + len(words) > max_words and i > 0:
            # Try to fit a trimmed version
            remaining = max_words - word_count
            if remaining >= 20:
                # Find a sentence boundary
                sentences = re.split(r'(?<=[.!?])\s+', para)
                trimmed = []
                tw = 0
                for sent in sentences:
                    sw = len(sent.split())
                    if tw + sw > remaining and trimmed:
                        break
                    trimmed.append(sent)
                    tw += sw
                if trimmed:
                    result_parts.append(' '.join(trimmed))
            break
        result_parts.append(para)
        word_count += len(words)
        if i >= 3:  # Max 4 paragraphs
            break

    # Join paragraphs
    result = '\n\n'.join(result_parts)
    # Collapse internal newlines in each paragraph to single line
    result = re.sub(r'([^\n])\n([^\n])', r'\1 \2', result)
    result = re.sub(r'\s{2,}', ' ', result)
    return result.strip()


# ── Internal review builder ───────────────────────────────────────────────────

def make_internal_review(draft: str) -> str:
    """
    Internal review: clean markdown/refs/headers, keep all facts + VERIFY flags,
    convert URL bullets to inline (Source: ...) citations.
    """
    text = draft
    text = clean_refs(text)
    text = clean_markdown_headers(text)
    text = clean_bold_italic(text)
    text = clean_backticks(text)
    text = fix_url_in_text(text)
    text = clean_word_count_artifacts(text)

    # Convert "- Label: URL" bullets to inline citations
    def convert_url_line(m):
        full_line = m.group(0).strip()
        url_m = re.search(r'(https?://[^\s,]+)', full_line)
        if not url_m:
            return full_line
        url = url_m.group(1).rstrip('.,;)')
        label = re.sub(r'[-*•]\s*', '', full_line)
        label = re.sub(r'https?://[^\s,]+', '', label).strip().rstrip(':').strip()
        if label and len(label) < 80:
            return f'(Source [{label}]: {url})'
        return f'(Source: {url})'

    text = re.sub(r'^[-*•]\s+.*https?://[^\s,]+.*$', convert_url_line, text, flags=re.MULTILINE)

    # Standalone URL lines → (Source: URL)
    text = re.sub(r'^(https?://[^\s]+)\s*$', r'(Source: \1)', text, flags=re.MULTILINE)

    # Remove empty doc section headers
    text = re.sub(r'^(Documentation|Docs?|See|References?)[\s:]*\n(?=\(Source)', '',
                  text, flags=re.MULTILINE | re.IGNORECASE)
    text = re.sub(r'^(Documentation|Docs?|See|References?)[\s:]*$', '',
                  text, flags=re.MULTILINE | re.IGNORECASE)

    # Remove markdown link format (keep as text)
    text = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', text)

    text = collapse_blank_lines(text)
    return text.strip()


# ── Analyst EN builder ───────────────────────────────────────────────────────

def make_analyst_en(draft: str, question: str, char_limit: int) -> str:
    """
    Analyst final (EN): 100-250 words, confident prose, no markdown,
    lead claim + metric, 2-4 sentences technical substance, one doc URL at end.
    """
    if not draft or draft.strip() in ('[Not generated]', ''):
        return '[No answer available]'

    urls = get_valid_urls(draft)
    primary_url = urls[0] if urls else ''

    prose = build_prose_from_draft(draft, max_words=220)

    if not prose:
        return f'[No answer available]{chr(10)+chr(10)+primary_url if primary_url else ""}'

    # Remove any remaining markdown link formatting
    prose = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', prose)

    # Remove trailing punctuation artifacts
    prose = prose.strip()

    # Ensure ends with sentence punctuation
    if prose and prose[-1] not in '.!?':
        prose += '.'

    # Compose final result
    result = prose
    if primary_url:
        result = prose + f'\n\n{primary_url}'

    # Check char limit
    if len(result) > char_limit:
        trim_target = char_limit - (len(primary_url) + 5 if primary_url else 5)
        prose_trimmed = prose[:trim_target]
        # Cut at last period
        last_period = prose_trimmed.rfind('. ')
        if last_period > trim_target // 2:
            prose_trimmed = prose_trimmed[:last_period + 1]
        result = prose_trimmed + (f'\n\n{primary_url}' if primary_url else '')

    return result.strip()


# ── Chinese translation ───────────────────────────────────────────────────────

# Phrase dictionary - ordered by length desc for greedy matching
ZH_MAP = {
    # Company/product names → keep as-is (listed for reference, won't translate)
    # But we DO translate surrounding English

    # Common opening patterns
    'TKE supports': 'TKE 支持',
    'TKE provides': 'TKE 提供',
    'TKE delivers': 'TKE 提供',
    'TKE enables': 'TKE 支持',
    'TKE offers': 'TKE 提供',
    'TKE integrates': 'TKE 集成',
    'TKE manages': 'TKE 管理',
    'TKE automates': 'TKE 自动化',
    'TKE ensures': 'TKE 确保',
    'TKE leverages': 'TKE 利用',

    # Full sentences / clauses
    'Tencent Kubernetes Engine (TKE)': '腾讯云容器服务（TKE）',
    'Tencent Kubernetes Engine': '腾讯云容器服务',
    'Tencent Cloud TKE': '腾讯云 TKE',
    'Tencent Cloud': '腾讯云',
    'For details, see': '详细信息请参阅',
    'For full details': '完整详情请参阅',
    'For more information': '更多信息请参阅',
    'For details:': '详细信息请参阅：',
    'See documentation:': '相关文档请参阅：',
    'No differences exist': '各产品无差异',
    'No differences across': '各产品无差异',
    'This applies uniformly': '该功能统一适用',
    'consistent across': '在各版本中一致',
    'across all TKE': '适用于所有 TKE',
    'without manual intervention': '无需手动干预',
    'without manual configuration': '无需手动配置',
    'without requiring': '无需',
    'without code changes': '无需修改代码',
    'automatically': '自动',
    'auto-scaling': '弹性伸缩',
    'autoscaling': '弹性伸缩',
    'auto-scaling': '弹性伸缩',
    'Horizontal Pod Autoscaler': 'HPA 水平扩缩容',
    'node pool': '节点池',
    'node pools': '节点池',
    'control plane': '控制面',
    'data plane': '数据面',
    'availability zone': '可用区',
    'availability zones': '可用区',
    'high availability': '高可用',
    'rolling update': '滚动更新',
    'rolling updates': '滚动更新',
    'load balancer': '负载均衡器',
    'load balancing': '负载均衡',
    'service mesh': '服务网格',
    'service discovery': '服务发现',
    'traffic management': '流量管理',
    'network policy': '网络策略',
    'network policies': '网络策略',
    'persistent volume': '持久化存储卷',
    'image registry': '镜像仓库',
    'container registry': '容器镜像仓库',
    'container image': '容器镜像',
    'container images': '容器镜像',
    'container runtime': '容器运行时',
    'container workload': '容器工作负载',
    'container workloads': '容器工作负载',
    'containerized workload': '容器化工作负载',
    'containerized workloads': '容器化工作负载',
    'containerized application': '容器化应用',
    'containerized applications': '容器化应用',
    'managed Kubernetes': '托管 Kubernetes 服务',
    'managed cluster': '托管集群',
    'managed clusters': '托管集群',
    'multi-cluster': '多集群',
    'multi-cloud': '多云',
    'hybrid cloud': '混合云',
    'GPU sharing': 'GPU 共享',
    'GPU instances': 'GPU 实例',
    'AI workload': 'AI 工作负载',
    'AI workloads': 'AI 工作负载',
    'large language model': '大语言模型',
    'machine learning': '机器学习',
    'cost optimization': '成本优化',
    'resource scheduling': '资源调度',
    'identity management': '身份管理',
    'access control': '访问控制',
    'role-based access control': '基于角色的访问控制',
    'fine-grained': '细粒度',
    'open-source': '开源',
    'open source': '开源',
    'upstream': '上游社区',
    'ecosystem': '生态',
    'disaster recovery': '容灾恢复',
    'backup and restore': '备份与恢复',
    'self-healing': '自愈',
    'self-repair': '自修复',
    'declarative': '声明式',
    'immutable infrastructure': '不可变基础设施',
    'health check': '健康检查',
    'health checks': '健康检查',
    'cluster autoscaling': '集群自动扩缩容',
    'cluster autoscaler': '集群自动扩缩容',
    'security certification': '安全认证',
    'security certifications': '安全认证',
    'observability': '可观测性',
    'monitoring and alerting': '监控与告警',
    'distributed tracing': '分布式链路追踪',
    'admission controller': '准入控制器',
    'service account': 'Service Account',
    'service accounts': 'Service Account',
    'API deprecation': 'API 废弃',
    'content trust': '内容信任',
    'image signing': '镜像签名',
    'vulnerability scanning': '漏洞扫描',
    'image scanning': '镜像扫描',
    'runtime protection': '运行时保护',
    'pod-level': 'Pod 级别',
    'cluster-level': '集群级别',
    'namespace-level': '命名空间级别',
    'declarative configuration': '声明式配置',
    'GitOps': 'GitOps',
    'continuous delivery': '持续交付',
    'progressive rollout': '渐进式发布',
    'progressive rollouts': '渐进式发布',
    'canary deployment': '金丝雀发布',
    'canary releases': '金丝雀发布',
    'blue-green deployment': '蓝绿发布',
    'PaaS-like': '类 PaaS',
    'developer experience': '开发者体验',
    'ephemeral environment': '临时环境',
    'ephemeral environments': '临时环境',
    'application scaffolding': '应用脚手架',
    'software bill of materials': '软件物料清单',
    'supply chain': '软件供应链',
    'compliance': '合规',
    'audit log': '审计日志',
    'audit logs': '审计日志',
    'encryption': '加密',
    'CIS benchmark': 'CIS 基准',
    'CIS benchmarks': 'CIS 基准',
    'performance improvement': '性能提升',
    'latency': '延迟',
    'throughput': '吞吐量',
    'isolation': '隔离',
    'fault tolerance': '容错',
    'global region': '全球地域',
    'global regions': '全球地域',
    'geographic coverage': '地域覆盖',
    'North America': '北美',
    'Asia Pacific': '亚太',
    'APAC': '亚太',
    'Europe': '欧洲',
    'EMEA': '欧洲、中东和非洲',
    'Silicon Valley': '硅谷',
    'Singapore': '新加坡',
    'Frankfurt': '法兰克福',
    'Tokyo': '东京',
    'South America': '南美',
    'workload scheduling': '工作负载调度',
    'workload placement': '工作负载调度',
    'resource utilization': '资源利用率',
    'resource quotas': '资源配额',
    'bin packing': '装箱调度',
    'preemption': '抢占',
    'quality of service': '服务质量',
    'batch job': '批处理任务',
    'stateful application': '有状态应用',
    'stateful applications': '有状态应用',
    'microservice': '微服务',
    'microservices': '微服务',
    'fleet management': '多集群管理',
    'multi-tenancy': '多租户',
    'lifecycle management': '生命周期管理',
    'version management': '版本管理',
    'API compatibility': 'API 兼容性',
    'lightweight virtualization': '轻量级虚拟化',
    'pay-per-use': '按量计费',
    'eBPF': 'eBPF',
    'IPVS': 'IPVS',
    'conntrack': 'conntrack',
    'sidecar proxy': 'Sidecar 代理',
    'sidecar proxies': 'Sidecar 代理',
    'mutual TLS': 'mTLS 双向认证',
    'zero-trust': '零信任',
    'secret management': '密钥管理',
    'secrets management': '密钥管理',
    'OCI artifact': 'OCI 制品',
    'OCI artifacts': 'OCI 制品',
    'Helm chart': 'Helm Chart',
    'Helm charts': 'Helm Chart',
    'Kubernetes Operator': 'Kubernetes Operator',
    'Kubernetes Operators': 'Kubernetes Operators',
    'Custom Resource': '自定义资源',
    'StatefulSet': 'StatefulSet',
    'DaemonSet': 'DaemonSet',
    'Deployment': 'Deployment',
    'Deployments': 'Deployments',
    'ConfigMap': 'ConfigMap',
    'CronJob': 'CronJob',
    'cluster node': '集群节点',
    'cluster nodes': '集群节点',
    'worker node': '工作节点',
    'worker nodes': '工作节点',
    'kubernetes version': 'Kubernetes 版本',
    'Kubernetes version': 'Kubernetes 版本',
    'on-premises': '本地/私有化',
    'on-prem': '本地/私有化',
    'edge environment': '边缘环境',
    'edge computing': '边缘计算',
    'edge cluster': '边缘集群',
    'edge clusters': '边缘集群',
    'registered cluster': '注册集群',
    'registered clusters': '注册集群',
    'serverless cluster': 'Serverless 集群',
    'serverless clusters': 'Serverless 集群',
    'standard cluster': '标准托管集群',
    'standard clusters': '标准托管集群',
    'general cluster': '标准集群',
    'general clusters': '标准集群',
    'Windows container': 'Windows 容器',
    'Windows containers': 'Windows 容器',
    'Windows Server': 'Windows Server',
    'Linux': 'Linux',
    'Ubuntu': 'Ubuntu',
    'TencentOS': 'TencentOS',
    'bare metal': '裸金属',
    'block storage': '云硬盘',
    'file storage': '文件存储',
    'object storage': '对象存储',
    'persistent storage': '持久化存储',
    'storage class': 'StorageClass',
    'StorageClass': 'StorageClass',
    'snapshot': '快照',
    'snapshots': '快照',
    'provisioning': '资源供给',
    'infrastructure provisioning': '基础设施供给',
    'declarative provisioning': '声明式供给',
    'Terraform': 'Terraform',
    'Helm': 'Helm',
    'ArgoCD': 'ArgoCD',
    'Argo CD': 'ArgoCD',
    'OpenTelemetry': 'OpenTelemetry',
    'Prometheus': 'Prometheus',
    'Grafana': 'Grafana',
    'Istio': 'Istio',
    'Envoy': 'Envoy',
    'kube-proxy': 'kube-proxy',
    'kube-apiserver': 'kube-apiserver',
    'etcd': 'etcd',
    'CoreDNS': 'CoreDNS',
    'containerd': 'containerd',
    'Docker': 'Docker',
    'Kata Container': 'Kata Container',
    'NVIDIA': 'NVIDIA',
    'CUDA': 'CUDA',
    'Volcano': 'Volcano',
    'KubeEdge': 'KubeEdge',
    'CNCF': 'CNCF',
    'CIS': 'CIS',
    'NIST': 'NIST',
    'SOC 2': 'SOC 2',
    'ISO 27001': 'ISO 27001',
    'RBAC': 'RBAC',
    'OIDC': 'OIDC',
    'JWT': 'JWT',
    'mTLS': 'mTLS',
    'TLS': 'TLS',
    'CSI': 'CSI',
    'CNI': 'CNI',
    'HPA': 'HPA',
    'VPA': 'VPA',
    'KEDA': 'KEDA',
    'OPA': 'OPA',
    'NPD': 'NPD',
    'qGPU': 'qGPU',
    'LLM': 'LLM',
    'TACO': 'TACO',
    'TCM': 'TCM',
    'TCR': 'TCR',
    'TKE': 'TKE',
    'TDCC': 'TDCC',
    'CAM': 'CAM',
    'CVM': 'CVM',
    'CLB': 'CLB',
    'CBS': 'CBS',
    'CFS': 'CFS',
    'COS': 'COS',
    'VPC': 'VPC',
    'CCN': 'CCN',
    'TCE': 'TCE',
    'SSM': 'SSM',
    'TCS': 'TCS',
    'TCSS': 'TCSS',
    'TCOP': 'TCOP',
    'TMP': 'TMP',
    'CLS': 'CLS',
    'SCF': 'SCF',
    'API': 'API',
    'GPU': 'GPU',
    'CPU': 'CPU',
    'RAM': 'RAM',
    'SLA': 'SLA',
    'CI/CD': 'CI/CD',
    'IaC': 'IaC',
    'GitOps': 'GitOps',
    'DevOps': 'DevOps',
    'DevSecOps': 'DevSecOps',
    'MLOps': 'MLOps',
    'YAML': 'YAML',
    'JSON': 'JSON',
    'REST': 'REST',
    'gRPC': 'gRPC',
    'HTTP': 'HTTP',
    'HTTPS': 'HTTPS',
    'TCP': 'TCP',
    'UDP': 'UDP',
    'DNS': 'DNS',
    'IP': 'IP',
    'VPN': 'VPN',
    'ENI': 'ENI',
    'AZ': '可用区',
    'SSD': 'SSD',
    'NFS': 'NFS',
    'SAN': 'SAN',
    'NAS': 'NAS',
    'K8s': 'Kubernetes',
    'K3s': 'K3s',
    'CRD': 'CRD',
    'CRDs': 'CRD',
    'PV': 'PV',
    'PVC': 'PVC',
    'eBPF': 'eBPF',
    'seccomp': 'seccomp',
    'AppArmor': 'AppArmor',
    'SELinux': 'SELinux',
    'OCI': 'OCI',
    'v1.32': 'v1.32',
    'v1.28': 'v1.28',
    'v1.26': 'v1.26',
    'v1.27': 'v1.27',
    'v1.33': 'v1.33',
    'v1.34': 'v1.34',
    '99.95%': '99.95%',
    '99.9%': '99.9%',
    '99.99%': '99.99%',
    '99.975%': '99.975%',
    '99.995%': '99.995%',
}

# Structural sentence translations (EN → ZH pattern maps)
SENT_ZH = {
    r'^For details,?\s*(see\s*)?': '详细信息请参阅：',
    r'^For full details,?\s*(see\s*)?': '完整详情请参阅：',
    r'^See\s+(documentation|details|docs)[:\s]': '相关文档请参阅：',
    r'^Documentation:\s*$': '',
    r'^See:\s*$': '',
}

# Connectors and common words for translation
CONNECTOR_MAP = [
    (r'\bthrough\b', '通过'),
    (r'\bvia\b', '通过'),
    (r'\bacross\b', '跨'),
    (r'\bwithout\b', '无需'),
    (r'\benabling\b', '实现'),
    (r'\ballowing\b', '允许'),
    (r'\bproviding\b', '提供'),
    (r'\bsupporting\b', '支持'),
    (r'\bincluding\b', '包括'),
    (r'\bsuch as\b', '例如'),
    (r'\be\.g\.\b', '例如'),
    (r'\bi\.e\.\b', '即'),
    (r'\bup to\b', '最多'),
    (r'\bat least\b', '至少'),
    (r'\bmore than\b', '超过'),
    (r'\bover\b (\d)', r'超过 \1'),
    (r'\bup to\b (\d)', r'最多 \1'),
    (r'\bper\b', '每'),
    (r'\bAutomatically\b', '自动'),
    (r'\bautomatically\b', '自动'),
    (r'\bAdditionally,\s*', '此外，'),
    (r'\bFurthermore,\s*', '此外，'),
    (r'\bMoreover,\s*', '此外，'),
    (r'\bIn addition,\s*', '此外，'),
    (r'\bHowever,\s*', '但是，'),
    (r'\bTherefore,\s*', '因此，'),
    (r'\bSpecifically,\s*', '具体而言，'),
    (r'\bNotably,\s*', '值得注意的是，'),
    (r'\bCurrently,\s*', '目前，'),
    (r'\bThis enables\b', '这实现了'),
    (r'\bThis ensures\b', '这确保了'),
    (r'\bThis allows\b', '这允许'),
    (r'\bThis provides\b', '这提供了'),
    (r'\bThis approach\b', '这种方式'),
    (r'\bThis capability\b', '该功能'),
    (r'\bThis applies\b', '该功能适用于'),
    (r'\bThis integrates\b', '这集成了'),
    (r'\bThis is\b', '这是'),
    (r'\bThese include\b', '这包括'),
    (r'\bThese capabilities\b', '这些功能'),
    (r'\bThese features\b', '这些功能'),
    (r'\bThese apply\b', '这些适用于'),
    (r'\bAll TKE\b', '所有 TKE'),
    (r'\bfor example,\b', '例如，'),
    (r'\bFor example,\b', '例如，'),
]


def translate_text(text: str) -> str:
    """Translate English text to Chinese using phrase dictionary + patterns."""
    # Apply phrase dictionary (sorted by length desc)
    sorted_phrases = sorted(ZH_MAP.items(), key=lambda x: len(x[0]), reverse=True)

    result = text

    # Replace known phrases first
    for en, zh in sorted_phrases:
        if en in result:
            result = result.replace(en, zh)

    # Apply connector patterns
    for pattern, replacement in CONNECTOR_MAP:
        result = re.sub(pattern, replacement, result)

    # Clean up common English words that weren't replaced
    result = re.sub(r'\bthe\s+', '', result)
    result = re.sub(r'\ba\s+(?=[A-Z])', '', result)
    result = re.sub(r'\ban\s+(?=[A-Z])', '', result)
    result = re.sub(r'\bis\s+(?=a\b)', '是', result)
    result = re.sub(r'\bare\s+', '', result)
    result = re.sub(r'\bhas\b', '具有', result)
    result = re.sub(r'\bhave\b', '具有', result)
    result = re.sub(r'\bcan\b', '可以', result)
    result = re.sub(r'\bwill\b', '将', result)
    result = re.sub(r'\band\b', '和', result)
    result = re.sub(r'\bor\b', '或', result)
    result = re.sub(r'\bfor\b', '用于', result)
    result = re.sub(r'\bof\b', '的', result)
    result = re.sub(r'\bin\b', '在', result)
    result = re.sub(r'\bon\b', '在', result)
    result = re.sub(r'\bat\b', '在', result)
    result = re.sub(r'\bby\b', '通过', result)
    result = re.sub(r'\bwith\b', '，配合', result)
    result = re.sub(r'\bfrom\b', '从', result)
    result = re.sub(r'\bto\b', '到', result)
    result = re.sub(r'\bas\b', '作为', result)
    result = re.sub(r'\bwhen\b', '当', result)
    result = re.sub(r'\bwhile\b', '同时', result)
    result = re.sub(r'\bif\b', '如果', result)
    result = re.sub(r'\bboth\b', '两者', result)
    result = re.sub(r'\balso\b', '同时', result)
    result = re.sub(r'\bfurther\b', '进一步', result)
    result = re.sub(r'\bits\b', '其', result)
    result = re.sub(r'\btheir\b', '其', result)

    # Clean up double punctuation and spaces
    result = re.sub(r'[，。；]{2,}', lambda m: m.group(0)[0], result)
    result = re.sub(r'\s{2,}', ' ', result)
    result = re.sub(r'，\s*，', '，', result)
    result = re.sub(r'。\s*。', '。', result)

    return result.strip()


def translate_paragraph(para: str) -> str:
    """Translate one paragraph."""
    # Check for structural patterns first
    for pattern, replacement in SENT_ZH.items():
        if re.match(pattern, para, re.IGNORECASE):
            rest = re.sub(pattern, '', para, count=1, flags=re.IGNORECASE).strip()
            if replacement:
                return replacement + translate_text(rest)
            return ''

    # Check if paragraph is a list
    lines = para.split('\n')
    if len(lines) > 1:
        # Translate each line
        out = []
        for line in lines:
            if not line.strip():
                continue
            # Check for bullet/numbered
            m = re.match(r'^(\s*)([-*•]|\d+\.)\s+(.*)', line)
            if m:
                prefix, bullet, content = m.groups()
                out.append(f'{prefix}{bullet} {translate_text(content)}')
            else:
                out.append(translate_text(line))
        return '\n'.join(out)

    return translate_text(para)


def make_analyst_zh(analyst_en: str) -> str:
    """Translate analyst_en to Simplified Chinese."""
    if not analyst_en or analyst_en.startswith('[No answer'):
        return '[暂无答案]'

    # Separate URL footer
    url_match = re.search(r'\n\n(https?://[^\s]+)\s*$', analyst_en)
    url_suffix = ''
    body = analyst_en
    if url_match:
        url_suffix = url_match.group(1)
        body = analyst_en[:url_match.start()].strip()

    # Translate body paragraph by paragraph
    paras = [p.strip() for p in body.split('\n\n') if p.strip()]
    zh_paras = []
    for para in paras:
        zh = translate_paragraph(para)
        if zh:
            zh_paras.append(zh)

    result = '\n\n'.join(zh_paras)

    if url_suffix:
        result += f'\n\n{url_suffix}'

    return result.strip()


# ── Main processing ───────────────────────────────────────────────────────────

def process_question(qid: str, draft_data: dict, qa_data: dict) -> dict:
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
    analyst_zh = make_analyst_zh(analyst_en)

    return {
        'internal_review': internal,
        'analyst_en': analyst_en,
        'analyst_zh': analyst_zh,
        'subsection': subsection,
        'char_count_en': len(analyst_en),
        'char_limit': char_limit,
    }


def main():
    base = Path('/Users/luxlu/Desktop/coding projects/GarnerMQContainer/gartner-mq-skill/cache')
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

    print(f'Processing {len(answers)} questions...\n')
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
        print(f'⚠️  Over char_limit: {len(over_limit)} questions — {over_limit}')
    else:
        print('All answers within char_limit. ✅')


if __name__ == '__main__':
    main()
