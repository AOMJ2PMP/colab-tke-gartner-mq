#!/usr/bin/env python3
"""
build_excel.py — Build the MQ answer tracker Excel from extracted Q&A + AI-generated answers.

Usage:
    python3 scripts/build_excel.py cache/qa_Product_or_Service.json cache/answers_Product_or_Service.json

Output:
    output/TKE_MQ_2026_<sheet_name>.xlsx
"""

import json
import sys
from pathlib import Path

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "openpyxl", "-q"], check=True)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

# ── Colours ─────────────────────────────────────────────────────────────────
HDR_DARK  = "1A3A6B"
HDR_MID   = "2D62A3"
SEC_BG    = "D6E4F7"
BG_2025   = "E8F4FD"
BG_2026   = "E8F5E9"
BG_LGRAY  = "F5F5F5"
BG_NEW    = "FFF3E0"
OK_BG     = "C8E6C9"
WARN_BG   = "FFF9C4"
ERR_BG    = "FFCDD2"
WHITE     = "FFFFFF"
COL_READY = "1B5E20"
COL_WARN  = "E65100"
ORANGE_BG = "FFE0B2"
GRAY_BG   = "E0E0E0"

thin = Side(style="thin", color="CCCCCC")
brd  = Border(left=thin, right=thin, top=thin, bottom=thin)


def cs(ws, row, col, value, bold=False, bg=None, fc="000000",
       wrap=True, sz=9, ha="left", it=False):
    c = ws.cell(row=row, column=col, value=value)
    c.font = Font(name="Arial", bold=bold, color=fc, size=sz, italic=it)
    if bg:
        c.fill = PatternFill("solid", start_color=bg)
    c.alignment = Alignment(wrap_text=wrap, vertical="top", horizontal=ha)
    c.border = brd
    return c


def build_excel(qa_json_path: str, answers_json_path: str, audit_json_path: str = None,
                polished_json_path: str = None, polished_v2v3_json_path: str = None):
    with open(qa_json_path, encoding="utf-8") as f:
        qa_all = json.load(f)

    with open(answers_json_path, encoding="utf-8") as f:
        answers = json.load(f)

    audit = {}
    has_audit = False
    if audit_json_path:
        try:
            with open(audit_json_path, encoding="utf-8") as f:
                audit = json.load(f)
            has_audit = True
        except (FileNotFoundError, json.JSONDecodeError) as e:
            print(f"Warning: Could not load audit file: {e}")

    # Auto-detect translations file (legacy)
    translations = {}
    has_trans = False
    trans_path = Path(answers_json_path).parent / Path(answers_json_path).name.replace("answers_", "translations_")
    if trans_path.exists():
        try:
            with open(trans_path, encoding="utf-8") as f:
                translations = json.load(f)
            has_trans = True
            print(f"Loaded {len(translations)} translations from {trans_path}")
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    # Load polished answers (takes priority over legacy translations)
    polished = {}
    has_polished = False
    if polished_json_path:
        _polished_path = Path(polished_json_path)
    else:
        # Auto-detect: polished_<sheet>.json in same dir as answers
        _sheet_stem = Path(answers_json_path).stem.replace("answers_", "").replace("_iter", "").replace("_v2", "")
        _polished_path = Path(answers_json_path).parent / f"polished_{_sheet_stem}.json"
    if _polished_path.exists():
        try:
            with open(_polished_path, encoding="utf-8") as f:
                polished = json.load(f)
            has_polished = True
            print(f"Loaded {len(polished)} polished answers from {_polished_path}")
            # When polished data exists, suppress legacy translation columns
            has_trans = False
        except (FileNotFoundError, json.JSONDecodeError) as e:
            print(f"Warning: Could not load polished file: {e}")

    # Load polished V2+V3 answers
    polished_v2v3 = {}
    has_polished_v2v3 = False
    if polished_v2v3_json_path:
        _v2v3_path = Path(polished_v2v3_json_path)
        if _v2v3_path.exists():
            try:
                with open(_v2v3_path, encoding="utf-8") as f:
                    polished_v2v3 = json.load(f)
                has_polished_v2v3 = True
                print(f"Loaded {len(polished_v2v3)} V2+V3 answers from {_v2v3_path}")
            except (FileNotFoundError, json.JSONDecodeError) as e:
                print(f"Warning: Could not load V2+V3 polished file: {e}")

    if not qa_all:
        print("Error: No questions found in QA JSON.")
        sys.exit(1)

    sheet_name = qa_all[0].get("sheet", "Unknown")

    wb = Workbook()
    ws = wb.active
    ws.title = f"MQ 2026 — {sheet_name[:20]}"

    # Determine last column based on available data
    # Base: A-K (11 cols), +audit: L-P (5 cols), +polished: 3 cols, +v2v3: 4 cols
    if has_polished and has_audit and has_polished_v2v3:
        last_col = "X"  # A-K + L-P audit + Q-S polished V1 (3) + T-W v2v3 (4)
    elif has_polished and has_audit:
        last_col = "S"  # A-K + L-P audit + Q-S polished (3 cols)
    elif has_polished and has_polished_v2v3:
        last_col = "R"  # A-K + L-N polished (3 cols) + O-R v2v3 (4 cols)
    elif has_polished:
        last_col = "N"  # A-K + L-N polished (3 cols)
    elif has_audit and has_trans:
        last_col = "R"  # A-K + L-P audit + Q-R translations
    elif has_audit:
        last_col = "P"  # A-K + L-P audit
    elif has_trans:
        last_col = "M"  # A-K + L-M translations
    else:
        last_col = "K"

    # ── Title rows ──────────────────────────────────────────────────────────
    ws.merge_cells(f"A1:{last_col}1")
    c = ws.cell(row=1, column=1,
                value=f"Tencent Cloud TKE — Gartner MQ Container Management 2026 | {sheet_name}")
    c.font = Font(name="Arial", bold=True, color=WHITE, size=13)
    c.fill = PatternFill("solid", start_color=HDR_DARK)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24

    ws.merge_cells(f"A2:{last_col}2")
    subtitle = "2025 = prior submitted answer (reference only) | 2026 = AI-generated from official Tencent Cloud docs | ⚠️ = needs product team verification"
    if has_polished:
        subtitle += " | Polished: Internal Review / V1 EN+ZH / V2 EN+ZH / V3 EN+ZH"
    elif has_audit:
        subtitle += " | Audit: OK / Push Pavee / Ask Kevin"
    c = ws.cell(row=2, column=1, value=subtitle)
    c.font = Font(name="Arial", italic=True, color=WHITE, size=9)
    c.fill = PatternFill("solid", start_color=HDR_MID)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 16

    # ── Column headers ──────────────────────────────────────────────────────
    headers = [
        "Q#",                    # A
        "Subsection",            # B
        "New?",                  # C
        "Question",              # D
        "Guidance",              # E
        "2025 Answer",           # F
        "2026 AI Answer",        # G
        "Doc URL",               # H
        "Chars",                 # I
        "Limit",                 # J
        "Action",                # K
    ]
    widths = [5, 18, 6, 40, 30, 50, 50, 35, 7, 7, 22]

    if has_audit:
        headers += [
            "Audit Status",          # L
            "Missing Keywords",      # M
            "Recommended Action",    # N
            "Priority",              # O
            "Audit Reason",          # P
        ]
        widths += [14, 25, 20, 8, 55]

    if has_polished:
        headers += [
            "Internal Review",       # Q (or L if no audit)
            "Analyst Final (EN) V1", # R (or M)
            "Analyst Final (ZH) V1", # S (or N)
        ]
        widths += [55, 55, 55]
        if has_polished_v2v3:
            headers += [
                "Analyst Final (EN) V2", # T (or O)
                "Analyst Final (ZH) V2", # U (or P)
                "Analyst Final (EN) V3", # V (or Q)
                "Analyst Final (ZH) V3", # W (or R)
            ]
            widths += [55, 55, 55, 55]
    elif has_trans:
        headers += [
            "2026 AI Answer (CN)",   # Q or L
            "Audit Reason (CN)",     # R or M
        ]
        widths += [50, 55]

    for i, (h, w) in enumerate(zip(headers, widths), 1):
        cs(ws, 3, i, h, bold=True, bg=HDR_DARK, fc=WHITE, sz=9, ha="center")
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.row_dimensions[3].height = 30
    ws.freeze_panes = "A4"

    # ── Data rows ───────────────────────────────────────────────────────────
    row = 4
    prev_subsection = None
    stats = {"total": 0, "new": 0, "ready": 0, "verify": 0, "over_limit": 0, "no_answer": 0}

    for qa in qa_all:
        qnum = qa["num"]
        subsection = qa.get("subsection", "")

        # Section divider
        if subsection and subsection != prev_subsection:
            ws.merge_cells(f"A{row}:{last_col}{row}")
            c = ws.cell(row=row, column=1, value=f"  ▶  {subsection.upper()}")
            c.font = Font(name="Arial", bold=True, color=HDR_DARK, size=10)
            c.fill = PatternFill("solid", start_color=SEC_BG)
            c.alignment = Alignment(horizontal="left", vertical="center")
            ws.row_dimensions[row].height = 18
            row += 1
            prev_subsection = subsection

        # Get AI answer
        ans_data = answers.get(str(qnum), {})
        answer_2026 = ans_data.get("answer", "[Not generated]")
        url = ans_data.get("url", "")
        char_count = ans_data.get("char_count", len(answer_2026))
        verify_items = ans_data.get("verify_items", [])

        char_limit = qa.get("char_limit", 2000)
        is_new = qa.get("is_new", False)
        answer_2025 = qa.get("answer_2025", "")

        # Determine action status
        has_verify = len(verify_items) > 0
        over_limit = char_count > char_limit
        no_answer = answer_2026 == "[Not generated]"

        if no_answer:
            action = "❌ No answer generated"
            act_bg = ERR_BG
            act_col = "B71C1C"
            stats["no_answer"] += 1
        elif over_limit:
            action = f"⚠️ Over limit ({char_count}/{char_limit})"
            act_bg = ERR_BG
            act_col = COL_WARN
            stats["over_limit"] += 1
        elif has_verify:
            action = f"⚠️ Verify ({len(verify_items)} items)"
            act_bg = WARN_BG
            act_col = COL_WARN
            stats["verify"] += 1
        else:
            action = "✅ Ready"
            act_bg = OK_BG
            act_col = COL_READY
            stats["ready"] += 1

        stats["total"] += 1
        if is_new:
            stats["new"] += 1

        # Write row
        new_bg = BG_NEW if is_new else BG_LGRAY
        cs(ws, row, 1, f"Q{qnum}", bold=True, bg=new_bg, fc="000000", ha="center")
        cs(ws, row, 2, subsection, bg=BG_LGRAY)
        cs(ws, row, 3, "NEW" if is_new else "", bold=True,
           bg=BG_NEW if is_new else BG_LGRAY, fc=COL_WARN if is_new else "999999", ha="center")
        cs(ws, row, 4, qa["question"][:500], bg=BG_LGRAY)
        cs(ws, row, 5, qa.get("guidance", "")[:500], bg=BG_LGRAY, fc="666666")
        cs(ws, row, 6, answer_2025[:2000] if answer_2025 else "[No 2025 answer]", bg=BG_2025)
        cs(ws, row, 7, answer_2026[:2500], bg=BG_2026)
        cs(ws, row, 8, url, bg=BG_2026, fc="0000CC")
        cs(ws, row, 9, str(char_count), bg=BG_LGRAY, ha="center")
        cs(ws, row, 10, str(char_limit), bg=BG_LGRAY, ha="center")

        c = ws.cell(row=row, column=11, value=action)
        c.font = Font(name="Arial", bold=True, color=act_col, size=9)
        c.fill = PatternFill("solid", start_color=act_bg)
        c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="center")
        c.border = brd

        # ── Audit columns (L–O) ─────────────────────────────────────────
        if has_audit:
            aud = audit.get(str(qnum), {})
            audit_status = aud.get("overall_status", "N/A")
            missing_kw = ", ".join(aud.get("missing_keywords", []))
            rec_action = aud.get("recommended_action", "N/A")
            priority = aud.get("priority", "N/A")

            # Audit Status (L) — color coded
            aud_bg_map = {"OK": OK_BG, "Issues Found": WARN_BG, "Critical": ERR_BG}
            aud_fc_map = {"OK": COL_READY, "Issues Found": COL_WARN, "Critical": "B71C1C"}
            cs(ws, row, 12, audit_status, bold=True,
               bg=aud_bg_map.get(audit_status, BG_LGRAY),
               fc=aud_fc_map.get(audit_status, "000000"), ha="center")

            # Missing Keywords (M)
            cs(ws, row, 13, missing_kw, bg=BG_LGRAY, fc="666666")

            # Recommended Action (N) — color coded
            act_bg_map = {"OK": OK_BG, "Push Pavee": ORANGE_BG, "Ask Kevin": ERR_BG}
            act_fc_map = {"OK": COL_READY, "Push Pavee": COL_WARN, "Ask Kevin": "B71C1C"}
            cs(ws, row, 14, rec_action, bold=True,
               bg=act_bg_map.get(rec_action, BG_LGRAY),
               fc=act_fc_map.get(rec_action, "000000"), ha="center")

            # Priority (O) — color coded
            pri_bg_map = {"P0": ERR_BG, "P1": ORANGE_BG, "P2": GRAY_BG}
            pri_fc_map = {"P0": "B71C1C", "P1": COL_WARN, "P2": "666666"}
            cs(ws, row, 15, priority, bold=True,
               bg=pri_bg_map.get(priority, BG_LGRAY),
               fc=pri_fc_map.get(priority, "000000"), ha="center")

            # Audit Reason (P) — synthesized from all audit steps
            reason_parts = []
            # Semantic issues
            sem = aud.get("semantic", {})
            sem_issues = sem.get("issues", [])
            if sem_issues:
                reason_parts.append("Semantic: " + "; ".join(sem_issues[:3]))
            elif sem.get("consistent") is False:
                reason_parts.append("Semantic: inconsistent with docs")
            # Unverified metrics
            unverified_m = [m["metric"] for m in aud.get("metrics", []) if not m.get("found_in_docs")]
            if unverified_m:
                reason_parts.append("Unverified metrics: " + ", ".join(unverified_m))
            # Invalid URLs
            bad_urls = [u["url"] for u in aud.get("urls", []) if u.get("status") in ("invalid", "error")]
            if bad_urls:
                reason_parts.append("Invalid URLs: " + ", ".join(bad_urls[:2]))
            # Missing keywords
            kw_ask = [k["keyword"] for k in aud.get("keywords", []) if k.get("action") == "Ask Kevin"]
            kw_pavee = [k["keyword"] for k in aud.get("keywords", []) if k.get("action") == "Push Pavee"]
            if kw_ask:
                reason_parts.append("Not found in any docs: " + ", ".join(kw_ask))
            if kw_pavee:
                reason_parts.append("Only on tke-workshop (no official docs): " + ", ".join(kw_pavee))
            # Error case
            if audit_status == "Error":
                reason_parts.append("Audit error — API timeout, re-run needed")
            # OK case
            if not reason_parts:
                reason_parts.append("All checks passed")

            reason_text = "\n".join(reason_parts)
            reason_bg = OK_BG if audit_status == "OK" else (WARN_BG if audit_status == "Issues Found" else ERR_BG if audit_status == "Critical" else BG_LGRAY)
            cs(ws, row, 16, reason_text, bg=reason_bg, fc="333333")

        # ── Translation columns (CN) ────────────────────────────────────
        if has_trans:
            tr = translations.get(str(qnum), {})
            # Column index depends on whether audit columns exist
            cn_start = 17 if has_audit else 12
            BG_CN = "F3E5F5"  # light purple for CN columns

            answer_cn = tr.get("answer_cn", "")
            reason_cn = tr.get("reason_cn", "")

            cs(ws, row, cn_start, answer_cn[:2500] if answer_cn else "", bg=BG_CN)
            cs(ws, row, cn_start + 1, reason_cn if reason_cn else "", bg=BG_CN, fc="333333")

        # ── Polished columns (Internal Review / Analyst EN / Analyst ZH) ─
        if has_polished:
            pol = polished.get(str(qnum), {})
            # Column index: after audit (col 16) → start at 17; no audit → start at 12
            pol_start = 17 if has_audit else 12
            BG_INTERNAL = "FFF8E1"   # amber-tint for internal review
            BG_ANALYST  = "E8F5E9"   # green-tint for analyst EN
            BG_ZH       = "F3E5F5"   # purple-tint for analyst ZH

            internal_review = pol.get("internal_review", "")
            analyst_en = pol.get("analyst_en", "")
            analyst_zh = pol.get("analyst_zh", "")
            en_chars = pol.get("char_count_en", len(analyst_en))
            limit = pol.get("char_limit", char_limit)
            over = en_chars > limit

            cs(ws, row, pol_start,     internal_review[:3000] if internal_review else "", bg=BG_INTERNAL)
            en_cell = ws.cell(row=row, column=pol_start + 1,
                              value=analyst_en[:3000] if analyst_en else "")
            en_cell.font = __import__('openpyxl').styles.Font(
                name="Arial", bold=False,
                color="B71C1C" if over else "000000", size=9)
            en_cell.fill = __import__('openpyxl').styles.PatternFill(
                "solid", start_color="FFCDD2" if over else BG_ANALYST)
            en_cell.alignment = __import__('openpyxl').styles.Alignment(
                wrap_text=True, vertical="top", horizontal="left")
            en_cell.border = brd
            cs(ws, row, pol_start + 2, analyst_zh[:3000] if analyst_zh else "", bg=BG_ZH)

            if has_polished_v2v3:
                v2v3 = polished_v2v3.get(str(qnum), {})
                BG_V2 = "E3F2FD"   # light blue for V2
                BG_V3 = "F1F8E9"   # light green for V3

                def _write_version_cell(col, text, bg):
                    cell = ws.cell(row=row, column=col, value=text[:3000] if text else "")
                    over = len(text) > char_limit if text else False
                    cell.font = __import__('openpyxl').styles.Font(
                        name="Arial", bold=False,
                        color="B71C1C" if over else "000000", size=9)
                    cell.fill = __import__('openpyxl').styles.PatternFill(
                        "solid", start_color="FFCDD2" if over else bg)
                    cell.alignment = __import__('openpyxl').styles.Alignment(
                        wrap_text=True, vertical="top", horizontal="left")
                    cell.border = brd

                _write_version_cell(pol_start + 3, v2v3.get("v2_en", ""), BG_V2)
                _write_version_cell(pol_start + 4, v2v3.get("v2_zh", ""), BG_V2)
                _write_version_cell(pol_start + 5, v2v3.get("v3_en", ""), BG_V3)
                _write_version_cell(pol_start + 6, v2v3.get("v3_zh", ""), BG_V3)

        ws.row_dimensions[row].height = 140
        row += 1

    # ── Summary sheet ───────────────────────────────────────────────────────
    row += 1
    ws.merge_cells(f"A{row}:{last_col}{row}")
    c = ws.cell(row=row, column=1, value="SUMMARY")
    c.font = Font(name="Arial", bold=True, color=WHITE, size=10)
    c.fill = PatternFill("solid", start_color=HDR_DARK)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[row].height = 18
    row += 1

    summary_items = [
        ("Total questions", stats["total"], BG_LGRAY),
        ("New questions (2026)", stats["new"], BG_NEW),
        ("✅ Ready", stats["ready"], OK_BG),
        ("⚠️ Needs verification", stats["verify"], WARN_BG),
        ("⚠️ Over character limit", stats["over_limit"], ERR_BG),
        ("❌ No answer generated", stats["no_answer"], ERR_BG),
    ]

    # Add audit stats if available
    if has_audit:
        aud_ok = sum(1 for v in audit.values() if v.get("overall_status") == "OK")
        aud_issues = sum(1 for v in audit.values() if v.get("overall_status") == "Issues Found")
        aud_critical = sum(1 for v in audit.values() if v.get("overall_status") == "Critical")
        aud_pavee = sum(1 for v in audit.values() if v.get("recommended_action") == "Push Pavee")
        aud_kevin = sum(1 for v in audit.values() if v.get("recommended_action") == "Ask Kevin")
        summary_items += [
            ("--- Audit Results ---", "", BG_LGRAY),
            ("Audit: OK", aud_ok, OK_BG),
            ("Audit: Issues Found", aud_issues, WARN_BG),
            ("Audit: Critical", aud_critical, ERR_BG),
            ("Action: Push Pavee", aud_pavee, ORANGE_BG),
            ("Action: Ask Kevin", aud_kevin, ERR_BG),
        ]

    for label, val, bg in summary_items:
        cs(ws, row, 1, label, bold=True, bg=bg, sz=9)
        ws.merge_cells(f"B{row}:{last_col}{row}")
        cs(ws, row, 2, str(val), bg=bg, sz=9, ha="left")
        ws.row_dimensions[row].height = 16
        row += 1

    # ── Legend ──────────────────────────────────────────────────────────────
    row += 1
    ws.merge_cells(f"A{row}:{last_col}{row}")
    c = ws.cell(row=row, column=1, value="LEGEND")
    c.font = Font(name="Arial", bold=True, color=WHITE, size=10)
    c.fill = PatternFill("solid", start_color=HDR_DARK)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[row].height = 16
    row += 1

    legend_items = [
        ("2025 Answer", "Prior-year submitted answer — reference only, NOT used as baseline", BG_2025),
        ("2026 AI Answer", "Generated from official Tencent Cloud documentation via Perplexity", BG_2026),
        ("NEW", "Question is new in the 2026 questionnaire", BG_NEW),
        ("✅ Ready", "Answer complete, within char limit, no verification needed", OK_BG),
        ("⚠️ Verify", "Contains [⚠️ VERIFY] items — needs product team confirmation", WARN_BG),
        ("❌ Issue", "Over character limit or no answer generated", ERR_BG),
    ]

    if has_polished:
        legend_items += [
            ("--- Polished Versions ---", "", BG_LGRAY),
            ("Internal Review", "Preserves URLs + ⚠️ VERIFY flags; for internal team review", "FFF8E1"),
            ("Analyst Final (EN) V1", "Balanced V1: pain point → capabilities → URL (Kevin 2025 style)", BG_2026),
            ("Analyst Final (ZH) V1", "Chinese translation of V1", "F3E5F5"),
            ("Analyst Final (EN) V2", "Data-driven V2: leads with numbers/scale, denser technical detail", "E3F2FD"),
            ("Analyst Final (ZH) V2", "Chinese translation of V2", "E3F2FD"),
            ("Analyst Final (EN) V3", "Differentiation V3: leads with TKE uniqueness vs industry norm", "F1F8E9"),
            ("Analyst Final (ZH) V3", "Chinese translation of V3", "F1F8E9"),
        ]

    if has_audit:
        legend_items += [
            ("--- Audit Legend ---", "", BG_LGRAY),
            ("Audit OK", "All keywords verified, URLs valid, semantically consistent", OK_BG),
            ("Issues Found", "Missing from official docs (Push Pavee) or unverified metrics", WARN_BG),
            ("Critical", "Semantic inconsistency, invalid URLs, or unverified capability (Ask Kevin)", ERR_BG),
            ("Push Pavee", "Product exists but official docs missing — ask Pavee to update docs", ORANGE_BG),
            ("Ask Kevin", "Capability may not exist — confirm with Kevin", ERR_BG),
            ("P0", "Critical: must fix before submission", ERR_BG),
            ("P1", "Important: should address (docs gap or unverified metrics)", ORANGE_BG),
            ("P2", "Low: all checks passed or minor", GRAY_BG),
        ]

    for label, desc, bg in legend_items:
        cs(ws, row, 1, label, bold=True, bg=bg, sz=9)
        ws.merge_cells(f"B{row}:{last_col}{row}")
        cs(ws, row, 2, desc, bg=BG_LGRAY, sz=9)
        ws.row_dimensions[row].height = 16
        row += 1

    # ── Save ────────────────────────────────────────────────────────────────
    output_dir = Path("output")
    output_dir.mkdir(exist_ok=True)
    safe_name = sheet_name.replace(" ", "_").replace("/", "-")
    out_path = output_dir / f"TKE_MQ_2026_{safe_name}.xlsx"
    wb.save(out_path)
    print(f"\n✅ Excel saved to: {out_path}")
    print(f"   Total: {stats['total']} | New: {stats['new']} | ✅ Ready: {stats['ready']} | ⚠️ Verify: {stats['verify']} | Over limit: {stats['over_limit']} | ❌ No answer: {stats['no_answer']}")
    return str(out_path)


def main():
    if len(sys.argv) < 3:
        print("Usage: python3 scripts/build_excel.py <qa_json> <answers_json> [audit_json] [polished_json] [polished_v2v3_json]")
        print("Example: python3 scripts/build_excel.py cache/qa_Product_or_Service.json cache/answers_Product_or_Service_iter.json cache/audit_Product_or_Service.json cache/polished_Product_or_Service.json cache/polished_v2v3_Product_or_Service.json")
        sys.exit(1)
    audit_path = sys.argv[3] if len(sys.argv) > 3 else None
    polished_path = sys.argv[4] if len(sys.argv) > 4 else None
    polished_v2v3_path = sys.argv[5] if len(sys.argv) > 5 else None
    build_excel(sys.argv[1], sys.argv[2], audit_path, polished_path, polished_v2v3_path)


if __name__ == "__main__":
    main()
