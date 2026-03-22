#!/usr/bin/env python3
"""
generate_polished_v3.py — Proper Chinese translation using sentence-level restructuring.
"""

import json
import re
import sys
from pathlib import Path

# ── Text cleaning (same as v2) ────────────────────────────────────────────────

def clean_refs(text):
    return re.sub(r'\[\d+\]', '', text)

def clean_markdown_headers(text):
    return re.sub(r'^#{1,4}\s+', '', text, flags=re.MULTILINE)

def clean_bold_italic(text):
    text = re.sub(r'\*{2,3}([^*\n]+)\*{2,3}', r'\1', text)
    text = re.sub(r'\*([^*\n]+)\*', r'\1', text)
    return text

def clean_backticks(text):
    return re.sub(r'`([^`\n]+)`', r'\1', text)

def clean_word_count_artifacts(text):
    return re.sub(r'\(\d+ words\)', '', text)

def collapse_blank_lines(text):
    return re.sub(r'\n{3,}', '\n\n', text).strip()

def get_valid_urls(text):
    raw = re.findall(r'https?://[^\s\)\]\,\"\'<>\n]+', text)
    good = []
    for u in raw:
        u = u.rstrip('.,;)')
        if not re.search(r'(www\.tencentcloud\.com/document|cloud\.tencent\.com/document)', u):
            continue
        if any(bad in u for bad in ['/techpedia', 'intl.cloud.tencent.com', '/zh/document', '?from_qcintl']):
            continue
        if u not in good:
            good.append(u)
    return good

def strip_bad_urls_from_text(text: str) -> str:
    """Remove bad URLs (techpedia, intl.cloud, UTM params) from text inline."""
    # Remove entire URL + surrounding context if it's a bad URL
    # Pattern: remove "- Label: URL" or "(Source [Label]: URL)" for bad URLs
    bad_patterns = [r'/techpedia', r'intl\.cloud\.tencent\.com', r'/zh/document', r'from_qcintl']

    def is_bad_url(url):
        return any(p in url for p in bad_patterns)

    # Remove inline bad URLs (just the URL part, keep surrounding text)
    def replace_url(m):
        url = m.group(0)
        if is_bad_url(url):
            return ''
        return url

    text = re.sub(r'https?://[^\s\)\]\,\"\'<>\n]+', replace_url, text)
    # Clean up empty (Source: ) patterns
    text = re.sub(r'\(Source\s*\[?[^\]]*\]?:\s*\)', '', text)
    text = re.sub(r'\(Source:\s*\)', '', text)
    # Clean up empty bullet URL lines
    text = re.sub(r'^[-*•]\s+[^:]+:\s*$', '', text, flags=re.MULTILINE)
    # Collapse multiple blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def fix_url_in_text(text):
    """Fix URLs: replace intl.cloud with www.tencentcloud, strip UTM params, replace TIC with IaC."""
    # Fix intl.cloud.tencent.com → www.tencentcloud.com (any path)
    text = text.replace('intl.cloud.tencent.com/', 'www.tencentcloud.com/')
    text = re.sub(r'\?from_qcintl=\d+', '', text)
    text = re.sub(r'\bTIC\b(?!\s*[A-Z])', 'IaC', text)
    return text

def strip_url_lines(text):
    lines = text.split('\n')
    out = []
    for line in lines:
        s = line.strip()
        if re.match(r'^https?://', s):
            continue
        if re.match(r'^[-*•]\s+https?://', s):
            continue
        if re.match(r'^(Documentation|Docs?|References?|See|Source)\s*[:\-]\s*$', s, re.I):
            continue
        if re.match(r'^[-*]\s+[A-Za-z /()]+:\s*https?://', s):
            continue
        out.append(line)
    return '\n'.join(out)

def strip_verify_flags(text):
    return re.sub(r'\[⚠️ VERIFY:[^\]]+\]', '', text)

def convert_steps_to_prose(text):
    text = re.sub(r'Step \d+:\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'^(How It Works|Key Capabilities|Core Capabilities|How it works)\s*$', '',
                  text, flags=re.MULTILINE | re.IGNORECASE)
    return text

def table_to_prose(text):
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

def extract_paragraphs(text):
    paras = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    return [p for p in paras if len(p.split()) > 8]

def build_prose_from_draft(draft, max_words=220):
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

    result_parts = []
    word_count = 0
    for i, para in enumerate(paras):
        if re.match(r'^(No differences|Product differences|Support is consistent|Across products)',
                    para, re.IGNORECASE) and i > 1:
            continue
        # Strip bad inline URLs from paragraph prose
        para = re.sub(r'https?://[^\s\)\],;]+', lambda m: '' if any(b in m.group(0) for b in ['/techpedia', 'intl.cloud.tencent', '/zh/document', 'from_qcintl']) else m.group(0), para)
        para = re.sub(r'\s{2,}', ' ', para).strip()
        if not para or len(para.split()) < 5:
            continue
        words = para.split()
        if word_count + len(words) > max_words and i > 0:
            remaining = max_words - word_count
            if remaining >= 20:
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
        if i >= 3:
            break

    result = '\n\n'.join(result_parts)
    result = re.sub(r'([^\n])\n([^\n])', r'\1 \2', result)
    result = re.sub(r'\s{2,}', ' ', result)
    return result.strip()

# ── Internal review ───────────────────────────────────────────────────────────

def make_internal_review(draft):
    text = clean_refs(draft)
    text = clean_markdown_headers(text)
    text = clean_bold_italic(text)
    text = clean_backticks(text)
    # Fix intl.cloud URLs (replace with www.tencentcloud.com)
    text = fix_url_in_text(text)
    text = clean_word_count_artifacts(text)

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
    text = re.sub(r'^(https?://[^\s]+)\s*$', r'(Source: \1)', text, flags=re.MULTILINE)
    text = re.sub(r'^(Documentation|Docs?|See|References?)[\s:]*$', '', text,
                  flags=re.MULTILINE | re.IGNORECASE)
    text = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', text)
    text = collapse_blank_lines(text)
    return text.strip()

# ── Analyst EN ───────────────────────────────────────────────────────────────

def make_analyst_en(draft, question, char_limit):
    if not draft or draft.strip() in ('[Not generated]', ''):
        return '[No answer available]'

    urls = get_valid_urls(draft)
    primary_url = urls[0] if urls else ''

    prose = build_prose_from_draft(draft, max_words=220)

    if not prose:
        return f'[No answer available]{chr(10)+chr(10)+primary_url if primary_url else ""}'

    prose = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', prose)
    prose = prose.strip()
    if prose and prose[-1] not in '.!?':
        prose += '.'

    result = prose
    if primary_url:
        result = prose + f'\n\n{primary_url}'

    if len(result) > char_limit:
        trim_target = char_limit - (len(primary_url) + 5 if primary_url else 5)
        prose_trimmed = prose[:trim_target]
        last_period = prose_trimmed.rfind('. ')
        if last_period > trim_target // 2:
            prose_trimmed = prose_trimmed[:last_period + 1]
        result = prose_trimmed + (f'\n\n{primary_url}' if primary_url else '')

    return result.strip()


# ── Chinese translation ───────────────────────────────────────────────────────
# Strategy: Sentence-by-sentence restructuring with proper Chinese grammar.
# Keep all technical terms (TKE, CAM, Volcano, etc.) in English.
# The translator works by:
# 1. Splitting text into sentences
# 2. Detecting sentence structure patterns
# 3. Rewriting with proper Chinese grammar

# Technical terms that stay in English
EN_TERMS = set([
    'TKE', 'CAM', 'TCM', 'TCR', 'TDCC', 'CVM', 'CLB', 'CBS', 'CFS', 'COS', 'VPC', 'CCN',
    'HPA', 'VPA', 'KEDA', 'RBAC', 'OIDC', 'JWT', 'mTLS', 'TLS', 'CSI', 'CNI', 'OCI',
    'eBPF', 'IPVS', 'qGPU', 'GPU', 'CPU', 'RAM', 'SLA', 'SSD', 'NFS', 'SAN', 'NAS',
    'CI/CD', 'IaC', 'GitOps', 'DevOps', 'DevSecOps', 'MLOps', 'YAML', 'JSON', 'REST',
    'gRPC', 'HTTP', 'HTTPS', 'TCP', 'UDP', 'DNS', 'IP', 'VPN', 'ENI',
    'API', 'LLM', 'TACO', 'SSM', 'TCS', 'TCSS', 'TCOP', 'TMP', 'CLS', 'SCF', 'TCE',
    'CIS', 'NIST', 'CRD', 'CRDs', 'PV', 'PVC', 'K3s', 'OPA',
    'Kubernetes', 'Helm', 'Terraform', 'ArgoCD', 'Volcano', 'KubeEdge', 'Istio', 'Envoy',
    'Prometheus', 'Grafana', 'OpenTelemetry', 'Falco', 'Kyverno',
    'etcd', 'CoreDNS', 'containerd', 'Docker', 'NVIDIA', 'CUDA',
    'StatefulSet', 'DaemonSet', 'Deployment', 'ConfigMap', 'CronJob',
    'kube-apiserver', 'kube-proxy', 'kube-scheduler', 'kubelet',
    'AppArmor', 'SELinux', 'seccomp',
    'Linux', 'Ubuntu', 'TencentOS', 'CentOS', 'Windows', 'Kata',
    'Volta', 'Turing', 'Ampere',
    'V100', 'T4', 'A100', 'A10', 'H100',
    'Argo', 'Flagger', 'Karpenter', 'Velero',
    'v1.26', 'v1.27', 'v1.28', 'v1.32', 'v1.33', 'v1.34',
])

# Full phrase translations (longer first)
PHRASE_MAP = [
    # Product names
    ('Tencent Kubernetes Engine (TKE)', '腾讯云容器服务（TKE）'),
    ('Tencent Kubernetes Engine', '腾讯云容器服务'),
    ('Tencent Cloud TKE', '腾讯云 TKE'),
    ('Tencent Cloud', '腾讯云'),
    ('Tencent Container Registry', 'Tencent Container Registry（TCR）'),
    ('Tencent Cloud Mesh (TCM)', 'Tencent Cloud Mesh（TCM）'),
    ('Tencent Cloud Mesh', 'Tencent Cloud Mesh（TCM）'),
    ('Tencent Cloud Observability Platform', '腾讯云可观测平台（TCOP）'),
    ('Tencent Monitoring Platform', 'Tencent Monitoring Platform（TMP）'),
    ('Cloud Access Management', '访问管理（CAM）'),
    ('Cloud Block Storage', '云硬盘（CBS）'),
    ('Cloud File Storage', '文件存储（CFS）'),
    ('Cloud Object Storage', '对象存储（COS）'),
    ('Cloud Load Balancer', '负载均衡（CLB）'),
    ('Cloud Virtual Machine', '云服务器（CVM）'),
    ('Cloud Connect Network', '云联网（CCN）'),
    ('Distributed Cloud Center', '分布式云中心（TDCC）'),
    ('Managed Service for Prometheus', '托管 Prometheus 服务（TMP）'),
    ('Cloud Log Service', '日志服务（CLS）'),
    ('Tencent Container Security Service (TCSS)', '腾讯容器安全服务（TCSS）'),
    ('Tencent Container Security Service', '腾讯容器安全服务（TCSS）'),
    ('Container Security Service', '容器安全服务（TCSS）'),
    ('Secrets Manager', '凭据管理系统（SSM）'),
    ('TKE DCC', 'TKE 分布式云中心（TDCC）'),
    # Architecture terms
    ('control plane', '控制面'),
    ('data plane', '数据面'),
    ('node pool', '节点池'),
    ('node pools', '节点池'),
    ('availability zone', '可用区'),
    ('availability zones', '可用区'),
    ('high availability', '高可用'),
    ('rolling update', '滚动更新'),
    ('rolling updates', '滚动更新'),
    ('grayscale batch', '灰度批次'),
    ('grayscale batches', '灰度批次'),
    ('maintenance window', '维护窗口'),
    ('maintenance windows', '维护窗口'),
    ('release sequence', '发布序列'),
    ('release sequences', '发布序列'),
    ('service mesh', '服务网格'),
    ('service discovery', '服务发现'),
    ('traffic management', '流量管理'),
    ('network policy', '网络策略'),
    ('network policies', '网络策略'),
    ('persistent volume', '持久化存储卷'),
    ('persistent volumes', '持久化存储卷'),
    ('container image', '容器镜像'),
    ('container images', '容器镜像'),
    ('container runtime', '容器运行时'),
    ('container workloads', '容器工作负载'),
    ('container workload', '容器工作负载'),
    ('containerized workloads', '容器化工作负载'),
    ('containerized workload', '容器化工作负载'),
    ('containerized applications', '容器化应用'),
    ('containerized application', '容器化应用'),
    ('managed Kubernetes', '托管 Kubernetes'),
    ('managed cluster', '托管集群'),
    ('managed clusters', '托管集群'),
    ('multi-cluster', '多集群'),
    ('multi-cloud', '多云'),
    ('hybrid cloud', '混合云'),
    ('on-premises', '本地/私有化'),
    ('on-prem', '本地/私有化'),
    ('edge cluster', '边缘集群'),
    ('edge clusters', '边缘集群'),
    ('registered cluster', '注册集群'),
    ('registered clusters', '注册集群'),
    ('serverless cluster', 'Serverless 集群'),
    ('serverless clusters', 'Serverless 集群'),
    ('standard cluster', '标准集群'),
    ('standard clusters', '标准集群'),
    ('general cluster', '标准集群'),
    ('general clusters', '标准集群'),
    ('GPU sharing', 'GPU 共享'),
    ('GPU instances', 'GPU 实例'),
    ('AI workloads', 'AI 工作负载'),
    ('AI workload', 'AI 工作负载'),
    ('large language model', '大语言模型'),
    ('large language models', '大语言模型'),
    ('machine learning', '机器学习'),
    ('cost optimization', '成本优化'),
    ('resource scheduling', '资源调度'),
    ('resource utilization', '资源利用率'),
    ('resource quotas', '资源配额'),
    ('resource quota', '资源配额'),
    ('identity management', '身份管理'),
    ('access control', '访问控制'),
    ('role-based access control', '基于角色的访问控制（RBAC）'),
    ('fine-grained', '细粒度'),
    ('open-source', '开源'),
    ('open source', '开源'),
    ('disaster recovery', '容灾恢复'),
    ('self-healing', '自愈'),
    ('declarative', '声明式'),
    ('immutable infrastructure', '不可变基础设施'),
    ('health check', '健康检查'),
    ('health checks', '健康检查'),
    ('cluster autoscaling', '集群弹性伸缩'),
    ('Horizontal Pod Autoscaler (HPA)', 'HPA（水平 Pod 自动扩缩容）'),
    ('Horizontal Pod Autoscaler', 'HPA 水平 Pod 自动扩缩容'),
    ('auto-scaling', '弹性伸缩'),
    ('autoscaling', '弹性伸缩'),
    ('observability', '可观测性'),
    ('monitoring and alerting', '监控与告警'),
    ('distributed tracing', '分布式链路追踪'),
    ('admission controller', '准入控制器'),
    ('service account', 'Service Account'),
    ('service accounts', 'Service Account'),
    ('API deprecation', 'API 废弃'),
    ('content trust', '内容信任'),
    ('image signing', '镜像签名'),
    ('vulnerability scanning', '漏洞扫描'),
    ('image scanning', '镜像扫描'),
    ('runtime protection', '运行时保护'),
    ('pod-level', 'Pod 级别'),
    ('cluster-level', '集群级别'),
    ('namespace-level', '命名空间级别'),
    ('GitOps', 'GitOps'),
    ('continuous delivery', '持续交付'),
    ('progressive rollouts', '渐进式发布'),
    ('progressive rollout', '渐进式发布'),
    ('canary deployment', '金丝雀发布'),
    ('canary releases', '金丝雀发布'),
    ('canary release', '金丝雀发布'),
    ('blue-green deployment', '蓝绿发布'),
    ('PaaS-like', '类 PaaS'),
    ('developer experience', '开发者体验'),
    ('ephemeral environments', '临时开发环境'),
    ('ephemeral environment', '临时开发环境'),
    ('ephemeral container', '临时容器（Ephemeral Container）'),
    ('ephemeral containers', '临时容器'),
    ('software bill of materials', '软件物料清单（SBOM）'),
    ('supply chain', '软件供应链'),
    ('compliance', '合规'),
    ('audit logs', '审计日志'),
    ('audit log', '审计日志'),
    ('encryption', '加密'),
    ('CIS benchmarks', 'CIS 基准规范'),
    ('CIS benchmark', 'CIS 基准规范'),
    ('performance improvement', '性能提升'),
    ('latency', '延迟'),
    ('throughput', '吞吐量'),
    ('isolation', '隔离'),
    ('fault tolerance', '容错'),
    ('global regions', '全球地域'),
    ('global region', '全球地域'),
    ('geographic coverage', '地域覆盖'),
    ('North America', '北美'),
    ('Asia Pacific', '亚太'),
    ('APAC', '亚太'),
    ('South America', '南美'),
    ('bin packing', '装箱调度'),
    ('preemption', '抢占'),
    ('quality of service', '服务质量（QoS）'),
    ('stateful applications', '有状态应用'),
    ('stateful application', '有状态应用'),
    ('microservices', '微服务'),
    ('microservice', '微服务'),
    ('fleet management', '多集群管理'),
    ('multi-tenancy', '多租户'),
    ('lifecycle management', '生命周期管理'),
    ('API compatibility', 'API 兼容性'),
    ('lightweight virtualization', '轻量级虚拟化'),
    ('pay-per-use', '按量计费'),
    ('sidecar proxies', 'Sidecar 代理'),
    ('sidecar proxy', 'Sidecar 代理'),
    ('mutual TLS (mTLS)', 'mTLS 双向认证'),
    ('mutual TLS', 'mTLS 双向认证'),
    ('mTLS', 'mTLS'),
    ('zero-trust', '零信任'),
    ('secret management', '凭据管理'),
    ('secrets management', '凭据管理'),
    ('OCI artifacts', 'OCI 制品'),
    ('OCI artifact', 'OCI 制品'),
    ('Helm charts', 'Helm Chart'),
    ('Helm chart', 'Helm Chart'),
    ('workload scheduling', '工作负载调度'),
    ('workload placement', '工作负载调度'),
    ('Windows containers', 'Windows 容器'),
    ('Windows container', 'Windows 容器'),
    ('block storage', '块存储'),
    ('file storage', '文件存储'),
    ('object storage', '对象存储'),
    ('persistent storage', '持久化存储'),
    ('StorageClass', 'StorageClass'),
    ('storage class', 'StorageClass'),
    ('provisioning', '资源供给'),
    ('image registry', '镜像仓库'),
    ('container registry', '容器镜像仓库'),
    ('canary upgrades', '金丝雀升级'),
    ('canary upgrade', '金丝雀升级'),
    ('load balancing', '负载均衡'),
    ('load balancer', '负载均衡器'),
    ('P99 latency', 'P99 延迟'),
    ('CPU overhead', 'CPU 开销'),
    ('CPU overhead reduction', 'CPU 开销降低'),
    ('nearly zero throughput loss', '接近零的吞吐损耗'),
    ('strong isolation', '强隔离性'),
    ('hybrid online/offline workloads', '在离线混合工作负载'),
    ('without manual intervention', '无需手动干预'),
    ('without manual configuration', '无需手动配置'),
    ('without requiring', '无需'),
    ('without code changes', '无需修改代码'),
    ('without node management', '无需节点管理'),
    ('without full cluster downtime', '不中断集群服务'),
    ('pay-as-you-go', '按量付费'),
    ('node-less', '无节点'),
    ('in seconds', '在秒级内'),
    ('per-use efficiency', '的使用效率'),
    ('for high availability', '实现高可用'),
    ('across availability zones', '跨可用区'),
    ('for load-based scaling', '基于负载的自动扩缩容'),
    ('in real-time', '实时'),
    ('at the cluster level', '在集群层面'),
    ('at runtime', '在运行时'),
    ('at the node level', '在节点层面'),
    ('across all TKE', '适用于所有 TKE'),
    ('across TKE', '适用于 TKE'),
    ('across products', '各产品'),
    ('across variants', '各版本'),
    ('consistent across', '在各版本中一致'),
    ('uniformly across', '统一适用于'),
    ('No differences exist', '各产品无差异'),
    ('No differences across', '各产品无差异'),
    ('This applies uniformly', '该功能统一适用'),
    ('in TKE Serverless', '在 TKE Serverless 中'),
    ('in standard TKE clusters', '在标准 TKE 集群中'),
    ('in managed TKE clusters', '在托管 TKE 集群中'),
    ('in TKE general clusters', '在 TKE 标准集群中'),
    ('For TKE clusters', '对于 TKE 集群'),
    ('For details, see', '详细信息请参阅'),
    ('For full details, see', '完整详情请参阅'),
    ('For more information, see', '更多信息请参阅'),
    ('For details:', '详细信息请参阅：'),
    ('See documentation:', '相关文档请参阅：'),
    ('See:', '请参阅：'),
    ('Documentation:', '相关文档：'),
    ('Docs:', '文档：'),
]

# Sort by length descending
PHRASE_MAP.sort(key=lambda x: len(x[0]), reverse=True)

# Sentence-level connector translations
CONNECTORS = [
    # Clause connectors
    (r',\s*enabling\b', '，实现'),
    (r',\s*allowing\b', '，允许'),
    (r',\s*supporting\b', '，支持'),
    (r',\s*providing\b', '，提供'),
    (r',\s*ensuring\b', '，确保'),
    (r',\s*delivering\b', '，提供'),
    (r',\s*integrating\b', '，集成'),
    (r',\s*reducing\b', '，降低'),
    (r',\s*improving\b', '，提升'),
    (r',\s*covering\b', '，覆盖'),
    (r',\s*leveraging\b', '，利用'),
    (r',\s*using\b', '，通过'),
    (r',\s*extending\b', '，扩展'),
    (r',\s*offering\b', '，提供'),
    (r',\s*deploying\b', '，部署'),
    (r',\s*managing\b', '，管理'),
    (r',\s*monitoring\b', '，监控'),
    (r',\s*handling\b', '，处理'),
    (r',\s*automating\b', '，自动化'),
    (r',\s*scaling\b', '，扩展'),
    (r',\s*configuring\b', '，配置'),
    # Sentence starters
    (r'^Additionally,\s*', '此外，'),
    (r'^Furthermore,\s*', '此外，'),
    (r'^Moreover,\s*', '此外，'),
    (r'^In addition,\s*', '此外，'),
    (r'^However,\s*', '但是，'),
    (r'^Therefore,\s*', '因此，'),
    (r'^Specifically,\s*', '具体而言，'),
    (r'^Notably,\s*', '值得注意的是，'),
    (r'^Currently,\s*', '目前，'),
    (r'^This enables\b', '这实现了'),
    (r'^This ensures\b', '这确保了'),
    (r'^This allows\b', '这允许'),
    (r'^This provides\b', '这提供了'),
    (r'^This approach\b', '这种方式'),
    (r'^This capability\b', '该功能'),
    (r'^This applies\b', '该功能适用于'),
    (r'^This integrates\b', '这集成了'),
    (r'^These include\b', '这包括'),
    (r'^These capabilities\b', '这些功能'),
    (r'^These features\b', '这些功能'),
    (r'^These apply\b', '这些适用于'),
    (r'^Both\b', '两者'),
    (r'^For example,\s*', '例如，'),
    (r'^For instance,\s*', '例如，'),
    # Prepositions/connectors
    (r'\bthrough\b', '通过'),
    (r'\bvia\b', '通过'),
    (r'\bacross\b', '跨'),
    (r'\bwithout\b', '无需'),
    (r'\bincluding\b', '包括'),
    (r'\bsuch as\b', '例如'),
    (r'\be\.g\.,\b', '例如，'),
    (r'\bi\.e\.,\b', '即'),
    (r'\bup to\b', '最多'),
    (r'\bat least\b', '至少'),
    (r'\bmore than\b', '超过'),
    (r'\bautomatically\b', '自动'),
    (r'\bauto-', '自动'),
    (r'\band\b', '和'),
    (r'\bor\b', '或'),
    (r'\bboth\b', '两者均'),
    (r'\balso\b', '也'),
    (r'\bfurther\b', '进一步'),
    (r'\bas well as\b', '以及'),
    (r'\bwhile\b', '同时'),
    (r'\bwhen\b', '当'),
    (r'\bif\b', '如果'),
    (r'\bfrom\b', '从'),
    (r'\binto\b', '进入'),
    (r'\bonto\b', '到'),
]


def apply_phrase_map(text):
    """Apply phrase dictionary substitutions."""
    for en, zh in PHRASE_MAP:
        # Use word boundary aware replacement for shorter phrases
        if len(en) > 15:
            text = text.replace(en, zh)
        else:
            text = re.sub(r'\b' + re.escape(en) + r'\b', zh, text, flags=re.IGNORECASE)
    return text


def apply_connectors(text):
    """Apply connector/preposition translations."""
    for pattern, replacement in CONNECTORS:
        text = re.sub(pattern, replacement, text, flags=re.MULTILINE)
    return text


def clean_mixed_text(text):
    """Clean up mixed Chinese/English artifacts."""
    # Fix spaces around Chinese punctuation
    text = re.sub(r'\s*，\s*', '，', text)
    text = re.sub(r'\s*。\s*', '。', text)
    text = re.sub(r'\s*；\s*', '；', text)
    # Remove articles before remaining English words
    text = re.sub(r'\bthe\s+(?=[A-Z])', '', text)
    text = re.sub(r'\bthe\s+(?=[a-z])', '', text)
    text = re.sub(r'\ba\s+(?=[A-Z])', '', text)
    text = re.sub(r'\ban\s+(?=[A-Z])', '', text)
    # Fix double punctuation
    text = re.sub(r'[，。；]{2,}', lambda m: m.group(0)[0], text)
    # Fix space issues
    text = re.sub(r'\s+，', '，', text)
    text = re.sub(r'\s+。', '。', text)
    text = re.sub(r'，\s+和\s+', '，', text)
    # Fix common plural suffix artifacts in Chinese (e.g. "容器运行时s" → "容器运行时")
    text = re.sub(r'([\u4e00-\u9fff])s\b', r'\1', text)
    # Fix doubled translations like "mTLS 双向认证 双向认证"
    text = re.sub(r'([\u4e00-\u9fff ]+)\1', r'\1', text)
    # Fix doubled bracket patterns
    text = re.sub(r'（([A-Z]+)）（\1）', r'（\1）', text)
    text = re.sub(r'（([A-Z]+)）\s*\(\1\)', r'（\1）', text)
    text = re.sub(r'\(([A-Z]+)\)\s*\(\1\)', r'（\1）', text)
    # Fix "（TCM） console" losing the space before console
    text = re.sub(r'（([A-Z]+)）([a-z])', r'（\1） \2', text)
    # Fix "（TCM） (TCM)" patterns
    text = re.sub(r'（([A-Z]+)）\s*（\1）', r'（\1）', text)
    # Fix double punctuation
    text = re.sub(r'  +', ' ', text)
    return text.strip()


def translate_sentence(sent):
    """Translate a single sentence to Chinese."""
    # Preserve URLs
    urls = re.findall(r'https?://[^\s,;]+', sent)
    placeholders = {}
    for i, url in enumerate(urls):
        ph = f'__URL{i}__'
        sent = sent.replace(url, ph)
        placeholders[ph] = url

    # Preserve hyphenated technical terms like tke-autoscaling-placeholder
    tech_terms = re.findall(r'\b[a-z][a-z0-9]*-[a-z0-9-]+\b', sent)
    tech_placeholders = {}
    for i, term in enumerate(tech_terms):
        ph = f'__TECH{i}__'
        # Only preserve if it looks like a CLI/product name (not a natural phrase)
        if len(term.split('-')) >= 2 and not re.search(r'(self-heal|auto-scal|load-bal|high-avail|open-source|pay-per|zero-trust|multi-cloud|multi-cluster|node-less|real-time|full-stack)', term):
            sent = sent.replace(term, ph, 1)
            tech_placeholders[ph] = term

    # Apply phrase map
    result = apply_phrase_map(sent)
    # Apply connectors
    result = apply_connectors(result)

    # Fix common English verb patterns that remain after phrase map
    # "腾讯云容器服务（TKE） supports X" → "腾讯云容器服务（TKE）支持 X"
    result = re.sub(r'([\u4e00-\u9fff）])\s+supports\b', r'\1 支持', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+provides\b', r'\1 提供', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+delivers\b', r'\1 提供', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+enables\b', r'\1 支持', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+offers\b', r'\1 提供', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+integrates\b', r'\1 集成', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+manages\b', r'\1 管理', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+monitors\b', r'\1 监控', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+deploys\b', r'\1 部署', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+ensures\b', r'\1 确保', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+leverages\b', r'\1 利用', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+uses\b', r'\1 使用', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+requires\b', r'\1 需要', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+allows\b', r'\1 允许', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+secures\b', r'\1 保护', result)
    result = re.sub(r'([\u4e00-\u9fff）])\s+aggregates\b', r'\1 聚合', result)

    # Clean up
    result = clean_mixed_text(result)

    # Restore tech terms first (before URLs, in reverse order to avoid conflicts)
    for ph, term in tech_placeholders.items():
        result = result.replace(ph, term)

    # Restore URLs
    for ph, url in placeholders.items():
        result = result.replace(ph, url)

    return result


def translate_paragraph_zh(para):
    """Translate a paragraph to Chinese, sentence by sentence."""
    # Split into sentences
    sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z\(])', para)
    zh_sents = []
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        # Skip pure URL sentences
        if re.match(r'^https?://', sent):
            zh_sents.append(sent)
            continue
        zh = translate_sentence(sent)
        # Ensure sentence ends with Chinese punctuation if no URL
        if zh and not re.search(r'https?://', zh):
            if zh[-1] in '.,;:':
                zh = zh[:-1] + '。'
            elif zh[-1] not in '。！？；：，':
                zh += '。'
        zh_sents.append(zh)

    # Join sentences
    result = ' '.join(zh_sents)
    # Replace '. ' followed by non-URL Chinese content with '。'
    result = re.sub(r'\.\s+(?=[^\s])', '。', result)
    result = re.sub(r'\s+', ' ', result)
    return result.strip()


def make_analyst_zh(analyst_en):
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

    # Translate body
    paras = [p.strip() for p in body.split('\n\n') if p.strip()]
    zh_paras = []
    for para in paras:
        zh = translate_paragraph_zh(para)
        if zh:
            zh_paras.append(zh)

    result = '\n\n'.join(zh_paras)

    if url_suffix:
        result += f'\n\n{url_suffix}'

    return result.strip()


# ── Main processing ───────────────────────────────────────────────────────────

def process_question(qid, draft_data, qa_data):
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
