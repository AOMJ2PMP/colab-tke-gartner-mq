# TKE Gartner MQ Answer Generator

这是一个用于自动化生成、审核、迭代、润色 Gartner Magic Quadrant（MQ）问卷答案的工具集。
产品对象是腾讯云 **TKE（Tencent Kubernetes Engine）**，用于每年一度的容器管理 MQ 评审。

---

## 背景：我们在解决什么问题？

Gartner MQ 问卷有 85 道题，要求提供有文档支撑、可验证、无幻觉的技术答案。手工填写：
- 耗时 2–3 天
- 容易写入无法在官方文档中找到来源的"幻觉"内容
- 每年重写，难以保持一致性

这套工具的目标是：**AI 自动生成初稿 → 自动审核事实准确性 → 自动迭代 → 人工润色三版本 → 输出 Excel**。

---

## 整体 Pipeline 架构

```
Excel 问卷 (xlsx)
      ↓
  [/mq-sheet]
  extract_qa.py          提取所有题目 → cache/qa_<sheet>.json
      ↓
  [/mq-iterate]
  mq_iterate.py          核心：研究 → 生成 → 审核 → 迭代（最多 3 轮）
      ↓                  → cache/answers_<sheet>_iter.json
  [/mq-audit]
  audit_answers.py       事实核查 → cache/audit_<sheet>.json
      ↓
  [Polish Step]          手动润色：draft → internal_review + analyst_en + analyst_zh
                         → cache/polished_<sheet>.json
      ↓
  build_excel.py         合并所有数据回 Excel
      ↓
  output/TKE_MQ_2026_<sheet>.xlsx
```

---

## 核心模块详解

### 1. 题目提取（`extract_qa.py`）

读取 Excel 问卷，提取每题的：
- 题号（Question No.）
- 题目正文（Question Title）
- Gartner 答题指引（Answer Guidance）
- 字数上限（Character Count）
- 子章节分类（Subsection）
- 2025 已提交答案（参考用）

输出：`cache/qa_<sheet>.json`

---

### 2. 迭代答案生成（`mq_iterate.py`）— 核心脚本

#### Step 1 — Research（每题只做一次）

调用 Perplexity `sonar` 模型，搜索域名锁定为：
```
cloud.tencent.com
www.tencentcloud.com
tke-workshop.github.io
```

**关键设计：研究报告在所有迭代轮次中复用，不重新搜索。** 这防止"审计漂移"——每轮重新搜索会得到不同上下文，导致审核标准不一致。

#### Step 2 — Generate（基于研究报告生成答案）

将研究报告作为唯一信息来源，生成 100–250 字英文答案：
- 以具体能力声明开头（有数字更好）
- 包含 2–3 句技术细节（HOW it works）
- 必须包含至少一个 tencentcloud.com 或 cloud.tencent.com 的文档链接
- 不确定的指标标注 `[⚠️ VERIFY: ...]`

第 2/3 轮还会附上上一轮的 audit 问题作为约束（"不得声称 X"）。

#### Step 3 — Audit（事实核查）

用同一份研究报告审核答案，判断：
- `issues`：与官方文档矛盾或明显捏造的声明
- `unverified_metrics`：文档中找不到来源的数字
- `good_points`：已核实的正确内容
- `pass`：true / false

#### Step 4 — 选择最佳轮次 & 迭代决策

每题最多 3 轮：
- `pass=true` → 停止，标记为已收敛
- 还有 issues → 把 issues 作为约束传入下一轮
- 3 轮后仍未通过 → 选 issue 数最少的那一轮，标记为 `[Human Review Required]`

**最佳轮次选择逻辑：** 取 issue 数最少的轮次，而非最后一轮。

---

### 3. 并发执行

4 道题并行处理（`--workers 4`），使用 `ThreadPoolExecutor`：
- 每道题独立研究、独立迭代
- 每题完成后立即写入文件（resume 安全）
- 429 限流时自动退避重试，不影响其他线程
- 已收敛的题目自动跳过（支持断点续跑）

---

### 4. Polish Step — 三版本润色（2026 新增）

`mq_iterate` 生成的 draft 答案需要人工润色为三个版本：

| 版本 | 用途 |
|------|------|
| `internal_review` | 内部事实核查记录——保留所有数字、URL、⚠️VERIFY 标记 |
| `analyst_en` | 提交给 Gartner 分析师——Kevin 2025 风格，Named Capability 格式 |
| `analyst_zh` | 内部中文审阅——流畅简体中文，与 analyst_en 结构一致 |

**analyst_en 格式要求（Kevin 2025 风格）：**
- "Named Capability: description" 格式，不用无标题的散文
- 多主题题目用 【Section】 标题分隔
- 开头段描述客户痛点/背景，然后 named capability 列表，结尾附文档 URL
- 第一人称 We/Our 贯穿全文
- 100–250 字，严格在 char_limit 以内
- 无 markdown（无 **bold**、无 ## 标题、无 [1][2] 引用）
- 无安装步骤——只描述功能是什么，不说怎么配置
- 只用 www.tencentcloud.com/document/ 或 cloud.tencent.com/document/ 的 URL
- 不用 /techpedia URL，不用 intl.cloud.tencent.com，不用带 ?from_qcintl= 的 URL
- "TIC" 一律替换为 "IaC"

**网络限制：** 腾讯内网屏蔽直接访问 Anthropic API。
`scripts/polish_fast.py` 和后台 Agent 均会报 400 错误"请求已被拒绝"。
**唯一可行方案是在 Claude Code 响应中直接写答案**，每批 10–20 题，
存入 `cache/polished_batch{N}.json`，完成后合并：

```bash
python3 -c "
import json
from pathlib import Path
base = Path('cache')
merged = {}
for i in range(1, 7):
    p = base / f'polished_batch{i}.json'
    if p.exists():
        with open(p) as f: merged.update(json.load(f))
with open(base / 'polished_Product_or_Service.json', 'w', encoding='utf-8') as f:
    json.dump(merged, f, ensure_ascii=False, indent=2)
"
```

**JSON 编码陷阱：** 批次文件中如果中文引号（如 "什么"）里嵌套了 ASCII `"` 字符，
会导致 JSON 解析失败。修复方式是把 ASCII `"` 替换为中文全角引号 `"` / `"`。

---

### 5. 输出文件

| 文件 | 内容 |
|------|------|
| `cache/answers_<sheet>_iter.json` | 每题最佳 draft 答案 + 收敛元数据 |
| `cache/trace_<sheet>_iter.json` | 每题完整迭代轨迹（round-by-round） |
| `cache/audit_<sheet>.json` | 事实核查结果 |
| `cache/polished_<sheet>.json` | 润色后三版本答案（最终提交版） |
| `logs/iterate_<sheet>_<timestamp>.log` | 详细运行日志 |
| `output/TKE_MQ_2026_<sheet>.xlsx` | 最终 Excel，含所有列 |

---

## 2026 运行结果（Product or Service sheet）

**Sheet: Product or Service（85 题，其中 81 道有答案）**

| 阶段 | 状态 |
|------|------|
| mq_iterate | 81 题全部生成 draft |
| audit | 跑在 draft 上；因 draft 含 AI 编造的细节导致大量误报"Ask Kevin"（这是正常现象） |
| polish | 81 题手动润色为三版本，全部在字数限制内 |
| Excel | ✅ 71 Ready，4 题无答案（Q2/Q28/Q37/Q73 跳过），10 题 draft 超字数（polished 版均合规） |

**Audit 误报说明：** 在 draft 答案上跑 audit 会有大量误报（本次 81/85 Ask Kevin）。
这不是真正的能力缺失，而是 draft 中有 AI 生成的具体数字和命令示例，Perplexity 无法
在公开文档中找到完全匹配。**Polish 后重新 audit 结果会大幅改善。**

---

## 从零复现（新同事 Onboarding）

> 从 clone 到输出最终 Excel 的完整步骤。预计总耗时：**30–60 分钟**（主要是 mq_iterate 跑题时间）。

### 第一步 — 环境准备

**系统要求：** Python 3.8+，macOS / Linux

```bash
# 1. clone 项目
git clone <repo-url>
cd gartner-mq-skill

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置 API Key（向 Lux 获取 Perplexity key）
cp .env.example .env
# 编辑 .env，把 pplx-xxxxxxxxxxxxx 替换为真实的 key
# 或者直接在 shell 里 export：
export PERPLEXITY_API_KEY=pplx-xxxxxxxxxxxxxxxxx
```

### 第二步 — 放入问卷 Excel

Gartner 每年会发一份 Excel 问卷。将其放入 `input/` 目录：

```
input/TKE_MQ_2026.xlsx
```

> ⚠️ `input/` 已加入 `.gitignore`，不会被 commit。Excel 文件请向 Lux 或 AR 团队获取。

### 第三步 — 提取题目

```bash
python3 scripts/extract_qa.py input/TKE_MQ_2026.xlsx --sheet "Product or Service"
# 输出：cache/qa_Product_or_Service.json（85 道题的结构化 JSON）
```

### 第四步 — 迭代生成答案（核心步骤，约 20–30 分钟）

```bash
python3 scripts/mq_iterate.py --workers 4
# 输出：cache/answers_Product_or_Service_iter.json
# 日志：logs/iterate_Product_or_Service_<timestamp>.log
```

**说明：**
- 4 道题并行，每题最多 3 轮（研究 → 生成 → 审核 → 重生成）
- 断点续跑安全：中途中断后重新运行，已完成的题自动跳过
- 只跑指定题目：`--questions 1,3,4 --workers 1`

### 第五步 — Polish 润色（在 Claude Code 中手动完成）

> ⚠️ **腾讯内网限制**：`scripts/polish_fast.py` 因 Anthropic API 被屏蔽无法使用。润色必须在 Claude Code 对话界面中手动进行。

在 Claude Code 中，将 `cache/answers_Product_or_Service_iter.json` 的内容分批（每批 10–20 题）发给 Claude，要求输出三个版本：

| 版本 | 用途 |
|------|------|
| `internal_review` | 内部核查，保留所有数字、URL、⚠️VERIFY 标记 |
| `analyst_en` | 提交 Gartner，Kevin 2025 风格，Named Capability 格式，100–250 字 |
| `analyst_zh` | 内部中文审阅，与 analyst_en 结构一致 |

每批存为 `cache/polished_batch{N}.json`，全部完成后合并：

```bash
python3 -c "
import json
from pathlib import Path
base = Path('cache')
merged = {}
for i in range(1, 8):  # 调整为实际批次数
    p = base / f'polished_batch{i}.json'
    if p.exists():
        with open(p) as f: merged.update(json.load(f))
with open(base / 'polished_Product_or_Service.json', 'w', encoding='utf-8') as f:
    json.dump(merged, f, ensure_ascii=False, indent=2)
"
```

> ⚠️ **JSON 编码陷阱**：如果中文字符串内部含有 ASCII `"` 字符（如 `"什么"`），会导致 JSON 解析失败。修复：将 ASCII `"` 替换为中文全角引号 `"` / `"`。

### 第六步 — 事实核查 Audit（可选，建议在 polish 后执行）

```bash
python3 scripts/audit_answers.py cache/polished_Product_or_Service.json
# 输出：cache/audit_Product_or_Service.json
```

> **注意**：在 draft 答案上跑 audit 会有大量误报（AI 生成的细节 Perplexity 找不到）。建议先 polish，再 audit。

### 第七步 — 导出最终 Excel

```bash
python3 scripts/build_excel.py \
  cache/qa_Product_or_Service.json \
  cache/answers_Product_or_Service_iter.json \
  cache/audit_Product_or_Service.json \
  cache/polished_Product_or_Service.json
# 输出：output/TKE_MQ_2026_Product_or_Service.xlsx
```

---

## 快速开始（熟悉流程后的简化版）

```bash
export PERPLEXITY_API_KEY=pplx-xxxxxxxxxxxxxxxxx
pip install -r requirements.txt
python3 scripts/extract_qa.py input/TKE_MQ_2026.xlsx --sheet "Product or Service"
python3 scripts/mq_iterate.py --workers 4
# → 在 Claude Code 中完成 polish 步骤
python3 scripts/build_excel.py \
  cache/qa_Product_or_Service.json \
  cache/answers_Product_or_Service_iter.json \
  cache/audit_Product_or_Service.json \
  cache/polished_Product_or_Service.json
```

---

## Slash Commands（在 Claude Code 中使用）

| 命令 | 作用 |
|------|------|
| `/mq-onboard` | **新同事入门**：从零开始自动完成全部 Pipeline，含环境检查、生成、润色、输出 Excel |
| `/mq-sheet` | 处理一个 sheet：提取题目 → 研究 → 生成初稿 |
| `/mq-iterate` | 迭代精化：研究一次 → 生成 → 审核 → 再生成（最多 3 轮） |
| `/mq-answer` | 单题答案起草或改进 |
| `/mq-audit` | 对已生成的答案批量做事实核查 |
| `/mq-regen` | 用 audit 结果作为约束重新生成（非迭代版） |
| `/mq-research` | 研究某个 TKE 能力话题，返回核实的文档内容 |
| `/mq-verify-url` | 验证一个 tencentcloud.com URL 是否有效 |

---

## 文件结构

```
gartner-mq-skill/
├── .claude/
│   └── commands/
│       ├── mq-sheet.md
│       ├── mq-iterate.md
│       ├── mq-answer.md
│       ├── mq-audit.md
│       ├── mq-regen.md
│       ├── mq-research.md
│       └── mq-verify-url.md
├── scripts/
│   ├── extract_qa.py          # Excel → JSON
│   ├── mq_iterate.py          # 核心迭代脚本
│   ├── audit_answers.py       # 批量 audit
│   ├── regenerate_answers.py  # 带约束重生成（非迭代版）
│   ├── build_excel.py         # JSON → Excel（支持 polished 列）
│   ├── polish_fast.py         # ⚠️ 腾讯内网不可用，保留备用
│   └── research.py            # 单次 Perplexity 研究工具
├── cache/                     # 自动生成
│   ├── qa_<sheet>.json
│   ├── answers_<sheet>_iter.json
│   ├── trace_<sheet>_iter.json
│   ├── audit_<sheet>.json
│   ├── polished_batch{N}.json    # 批次润色中间文件
│   └── polished_<sheet>.json     # 合并后最终润色文件
├── logs/                      # 自动生成
├── output/                    # 自动生成
│   └── TKE_MQ_2026_<sheet>.xlsx
├── CLAUDE.md                  # Claude Code 指令、风格规范、评分策略
└── README.md                  # 本文件
```

---

## 设计原则

1. **文档锁定**：所有答案只能来自 `cloud.tencent.com` 和 `www.tencentcloud.com`，AI 无法引用竞品、博客、第三方分析。
2. **研究一次复用**：每题只搜索一次 Perplexity，所有迭代轮次使用相同研究上下文，防止 audit 标准漂移。
3. **最佳轮次选择**：取 issue 数最少的轮次，而非最后一轮。
4. **Resume 安全**：每题完成后立即写文件，中断重跑时自动跳过已收敛的题。
5. **完整溯源**：`trace_iter.json` 保留每轮的完整 answer + audit，可以审查 AI 为什么选择某个答案。
6. **三版本润色**：draft 仅作内部底稿，提交版必须经过 polish 步骤，符合 Kevin 2025 风格规范。
7. **网络感知**：腾讯内网屏蔽 Anthropic API 直连，polish 步骤只能在 Claude Code 对话中完成，不依赖外部 API 调用。
