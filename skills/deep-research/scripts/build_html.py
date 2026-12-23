#!/usr/bin/env python3
"""Build a McKinsey-style HTML report from report.md and the bundled template.

Usage:
    python build_html.py "<folder>\report.md" [--out "<folder>\report.html"]
"""
import argparse
import html
import re
import sys
from datetime import date
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from md_to_html import convert_markdown_to_html  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL_DIR / "templates" / "mckinsey_report_template.html"


def build(md_path: Path, out_path: Path) -> Path:
    md = md_path.read_text(encoding="utf-8", errors="replace")
    template = TEMPLATE.read_text(encoding="utf-8", errors="replace")
    content_html, bib_html = convert_markdown_to_html(md)

    match = re.search(r"^#\s+(.+)$", md, re.MULTILINE)
    title = match.group(1).strip() if match else md_path.stem
    cites = set(re.findall(r"\[(\d+)\]", md))
    source_count = len(cites)
    word_count = len(md.split())

    dashboard = (
        '<div class="metrics-dashboard">'
        f'<div class="metric"><div class="metric-number">{source_count}</div>'
        '<div class="metric-label">Sources cited</div></div>'
        f'<div class="metric"><div class="metric-number">{word_count}</div>'
        '<div class="metric-label">Words</div></div>'
        "</div>"
    )

    out = (
        template.replace("{{TITLE}}", html.escape(title))
        .replace("{{DATE}}", date.today().isoformat())
        .replace("{{SOURCE_COUNT}}", str(source_count))
        .replace("{{METRICS_DASHBOARD}}", dashboard)
        .replace("{{CONTENT}}", content_html)
        .replace("{{BIBLIOGRAPHY}}", bib_html)
    )
    out_path.write_text(out, encoding="utf-8", newline="\n")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build report.html from report.md")
    parser.add_argument("markdown", help="Path to report.md")
    parser.add_argument("--out", help="Output HTML path (default: report.md with .html)")
    args = parser.parse_args()
    md_path = Path(args.markdown)
    if not md_path.exists():
        print(f"Error: file not found: {md_path}")
        sys.exit(1)
    out_path = Path(args.out) if args.out else md_path.with_suffix(".html")
    print(f"Wrote {build(md_path, out_path)}")


if __name__ == "__main__":
    main()
