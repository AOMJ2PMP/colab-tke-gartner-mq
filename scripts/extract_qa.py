#!/usr/bin/env python3
"""
extract_qa.py — Extract Q&A pairs from a Gartner MQ questionnaire Excel file.

Usage:
    # Extract a single sheet
    python3 scripts/extract_qa.py <excel_path> --sheet "Product or Service"

    # Extract all sheets
    python3 scripts/extract_qa.py <excel_path> --all

Output:
    cache/qa_<sheet_name>.json   (per-sheet)
    cache/qa_all.json            (when using --all)
"""

import sys
import json
import argparse
from pathlib import Path

from logger import setup_logger

log = setup_logger("extract")

try:
    import openpyxl
except ImportError:
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "openpyxl", "-q"], check=True)
    import openpyxl


# Sheets that contain actual Q&A (exclude pure data sheets)
SKIP_SHEETS = {"Data"}

# Column mapping (1-indexed) based on the 2026 questionnaire structure
COL_STATUS = 1       # A: Question Status
COL_QNUM = 2         # B: Question No.
COL_TITLE = 3        # C: Question Title
COL_GUIDANCE = 4     # D: Answer Guidance
COL_CHARLIMIT = 5    # E: Character Count Allowed for Response
COL_SKIP = 6         # F: Do not wish to answer
COL_RESPONSE = 7     # G: Your Response (2025 submitted answer)
COL_ADDITIONAL = 18  # R: Additional Information
COL_SUBSECTION = 19  # S: Subsection Name
COL_ISNEW = 20       # T: Is the Question New
COL_UPDATED = 21     # U: Last Updated

HEADER_ROW = 6       # Row containing column headers
DATA_START = 7       # First data row


def extract_sheet(ws, sheet_name: str) -> list[dict]:
    """Extract all Q&A pairs from a single worksheet."""
    qa_pairs = []

    for row in ws.iter_rows(min_row=DATA_START, values_only=False):
        qnum = row[COL_QNUM - 1].value
        title = row[COL_TITLE - 1].value

        # Skip rows without a question number or title
        if qnum is None or title is None:
            continue

        # Skip sub-question hint rows (no actual question number)
        try:
            qnum = int(qnum)
        except (ValueError, TypeError):
            continue

        # Extract all fields
        guidance = row[COL_GUIDANCE - 1].value or ""
        char_limit = row[COL_CHARLIMIT - 1].value
        response = row[COL_RESPONSE - 1].value or ""
        additional = row[COL_ADDITIONAL - 1].value if len(row) >= COL_ADDITIONAL else ""
        subsection = row[COL_SUBSECTION - 1].value if len(row) >= COL_SUBSECTION else ""
        is_new_raw = row[COL_ISNEW - 1].value if len(row) >= COL_ISNEW else ""
        last_updated = row[COL_UPDATED - 1].value if len(row) >= COL_UPDATED else ""

        # Normalize is_new to boolean
        is_new = False
        if is_new_raw and str(is_new_raw).strip().lower() in ("yes", "y", "true"):
            is_new = True

        # Normalize char_limit
        try:
            char_limit = int(char_limit) if char_limit else 2000
        except (ValueError, TypeError):
            char_limit = 2000

        qa_pairs.append({
            "num": qnum,
            "sheet": sheet_name,
            "subsection": str(subsection or "").strip(),
            "question": str(title).strip(),
            "guidance": str(guidance).strip(),
            "char_limit": char_limit,
            "answer_2025": str(response).strip(),
            "is_new": is_new,
            "additional_info": str(additional or "").strip(),
            "last_updated": str(last_updated or "").strip(),
        })

    return qa_pairs


def save_json(data: list[dict], output_path: Path):
    """Save extracted data as JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    log.info(f"  Saved {len(data)} questions -> {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Extract Q&A from Gartner MQ Excel questionnaire")
    parser.add_argument("excel_path", help="Path to the Excel questionnaire file")
    parser.add_argument("--sheet", help="Name of the sheet to extract (exact match)")
    parser.add_argument("--all", action="store_true", help="Extract all Q&A sheets")
    parser.add_argument("--list-sheets", action="store_true", help="List all sheet names and exit")
    args = parser.parse_args()

    excel_path = Path(args.excel_path)
    if not excel_path.exists():
        log.error(f"File not found: {excel_path}")
        sys.exit(1)

    wb = openpyxl.load_workbook(str(excel_path), data_only=True)

    if args.list_sheets:
        for i, name in enumerate(wb.sheetnames, 1):
            ws = wb[name]
            skip = " (SKIP)" if name in SKIP_SHEETS else ""
            log.info(f"  {i}. {name}{skip}")
        return

    cache_dir = Path("cache")

    if args.sheet:
        if args.sheet not in wb.sheetnames:
            log.error(f"Sheet '{args.sheet}' not found. Available sheets:")
            for name in wb.sheetnames:
                log.info(f"  - {name}")
            sys.exit(1)

        ws = wb[args.sheet]
        qa_pairs = extract_sheet(ws, args.sheet)
        # Sanitize sheet name for filename
        safe_name = args.sheet.replace(" ", "_").replace("/", "-").replace("\\", "-")
        save_json(qa_pairs, cache_dir / f"qa_{safe_name}.json")

        # Summary
        new_count = sum(1 for q in qa_pairs if q["is_new"])
        answered = sum(1 for q in qa_pairs if q["answer_2025"])
        log.info(f"\n  Summary: {len(qa_pairs)} questions ({new_count} new, {answered} with 2025 answers)")

    elif args.all:
        all_pairs = []
        for sheet_name in wb.sheetnames:
            if sheet_name in SKIP_SHEETS:
                log.info(f"  Skipping: {sheet_name}")
                continue
            ws = wb[sheet_name]
            qa_pairs = extract_sheet(ws, sheet_name)
            if qa_pairs:
                safe_name = sheet_name.replace(" ", "_").replace("/", "-").replace("\\", "-")
                save_json(qa_pairs, cache_dir / f"qa_{safe_name}.json")
                all_pairs.extend(qa_pairs)

        save_json(all_pairs, cache_dir / "qa_all.json")
        log.info(f"\n  Total: {len(all_pairs)} questions across {len(wb.sheetnames) - len(SKIP_SHEETS)} sheets")

    else:
        log.error("Specify --sheet <name> or --all")
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
