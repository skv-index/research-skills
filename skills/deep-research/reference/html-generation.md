# Optional HTML Export: McKinsey Style Report

HTML is optional. `report.md` is the deliverable; skip HTML if the user did not ask for it or
if time is tight. PDF needs WeasyPrint and is optional too - do not install anything just for it.

## Design Principles

- Sharp corners (NO border-radius)
- Muted corporate colors (navy #003d5c, gray #f8f9fa)
- Ultra-compact layout, info-first structure
- 14px base font, compact spacing
- No decorative gradients or colors, NO EMOJIS in the final HTML

## Generation Steps

### Step 1: Build the HTML from report.md + template
```powershell
python "<skill>\scripts\build_html.py" "<folder>\report.md"
```
This writes `<folder>\report.html` using `templates\mckinsey_report_template.html` and fills
`{{TITLE}}`, `{{DATE}}`, `{{SOURCE_COUNT}}`, `{{METRICS_DASHBOARD}}`, `{{CONTENT}}`,
`{{BIBLIOGRAPHY}}`. Pass `--out` to choose another output path.

### Step 2: Verify the HTML
```powershell
python "<skill>\scripts\verify_html.py" --html "<folder>\report.html" --md "<folder>\report.md"
```
Fix errors and re-run. The converter splits the report at `## Bibliography` and keeps any
section after it (for example `## Appendix: Methodology`) in the main content.

### Step 3: Open in the browser (Windows)
```powershell
Start-Process "<folder>\report.html"
```
Only open it if the user asked for HTML or is present at the desktop; otherwise just report the path.

## PDF Generation (optional, only if WeasyPrint is installed)

1. Create print-optimized HTML following `reference/weasyprint_guidelines.md`.
2. Critical CSS: `page-break-inside: avoid` on tables/boxes, `page-break-after: avoid` on
   headings, `orphans: 3; widows: 3` on paragraphs, `display: table` instead of Flexbox/Grid,
   font sizes in pt (10pt body, 8pt citations).
3. Generate: `weasyprint "<folder>\report.html" "<folder>\report.pdf"`
4. If `weasyprint` is not installed (check with `python -m weasyprint --version`), skip the PDF and
   say so - never stall the run over an optional format.
