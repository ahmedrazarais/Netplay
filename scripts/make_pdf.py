#!/usr/bin/env python3
"""
make_pdf.py - build docs/NetPlay_Explanation.pdf from README.md, EXPLAIN.md and INTERVIEW.md.

Features: title page, table of contents, headings, bullet lists, tables, code blocks,
page numbers. A small Markdown subset is parsed by hand (no extra libraries besides
reportlab). All text is converted to ASCII because the built-in PDF fonts
(Helvetica, Courier) do not contain most Unicode symbols.

Usage:  pip install reportlab
        python3 scripts/make_pdf.py
"""
import re
import sys
import time
from pathlib import Path

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph,
                                    Preformatted, Spacer, Table, TableStyle)
    from reportlab.platypus.tableofcontents import TableOfContents
except ImportError:
    sys.exit("reportlab is not installed. Run: pip install reportlab")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "NetPlay_Explanation.pdf"
SOURCES = [("README - overview and how to run", "README.md"),
           ("EXPLAIN - teaching document", "EXPLAIN.md"),
           ("INTERVIEW - questions and answers", "INTERVIEW.md")]

# Unicode -> ASCII replacements; anything else non-ASCII becomes "?".
REPLACEMENTS = {
    "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2192": "->", "\u2190": "<-", "\u2194": "<->", "\u2026": "...", "\u2022": "-", "\u00d7": "x",
    "\u2264": "<=", "\u2265": ">=", "\u2248": "~", "\u2713": "OK", "\u00a0": " ",
}


def ascii_safe(text: str) -> str:
    for k, v in REPLACEMENTS.items():
        text = text.replace(k, v)
    return text.encode("ascii", "replace").decode("ascii")


def inline(text: str) -> str:
    """Markdown inline -> reportlab mini-HTML (escape first, then add tags)."""
    text = ascii_safe(text)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # [label](url) -> label (url)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    # `code`
    text = re.sub(r"`([^`]+)`", r'<font face="Courier" color="#8b0000">\1</font>', text)
    # **bold**
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    # *italic* (single stars around a word or phrase)
    text = re.sub(r"(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])", r"<i>\1</i>", text)
    return text


# ---- Styles -------------------------------------------------------------------
base = getSampleStyleSheet()
STYLES = {
    "title": ParagraphStyle("title", parent=base["Title"], fontSize=30, leading=36, spaceAfter=20),
    "subtitle": ParagraphStyle("subtitle", parent=base["Normal"], fontSize=13, leading=18, alignment=TA_CENTER),
    "part": ParagraphStyle("part", parent=base["Heading1"], fontSize=22, leading=28, textColor=colors.HexColor("#b20710"), spaceAfter=12),
    "h1": ParagraphStyle("h1", parent=base["Heading1"], fontSize=17, leading=21, spaceBefore=10, spaceAfter=6),
    "h2": ParagraphStyle("h2", parent=base["Heading2"], fontSize=14, leading=18, spaceBefore=8, spaceAfter=4),
    "h3": ParagraphStyle("h3", parent=base["Heading3"], fontSize=11.5, leading=15, spaceBefore=6, spaceAfter=3),
    "body": ParagraphStyle("body", parent=base["BodyText"], fontSize=9.5, leading=13, spaceAfter=4),
    "bullet": ParagraphStyle("bullet", parent=base["BodyText"], fontSize=9.5, leading=13, leftIndent=14, bulletIndent=4, spaceAfter=2),
    "cell": ParagraphStyle("cell", parent=base["BodyText"], fontSize=7.8, leading=9.5),
    "code": ParagraphStyle("code", parent=base["Code"], fontSize=7.2, leading=8.8, backColor=colors.HexColor("#f2f2f2"),
                           borderPadding=4, spaceBefore=4, spaceAfter=8, leftIndent=4),
    "toc0": ParagraphStyle("toc0", fontName="Helvetica-Bold", fontSize=11, leading=15, leftIndent=0),
    "toc1": ParagraphStyle("toc1", fontName="Helvetica", fontSize=9.5, leading=12, leftIndent=14),
    "toc2": ParagraphStyle("toc2", fontName="Helvetica", fontSize=8.5, leading=10.5, leftIndent=28),
}
HEADING_LEVEL = {"part": 0, "h1": 1, "h2": 2}


class Doc(BaseDocTemplate):
    """Document that reports headings to the table of contents."""

    def __init__(self, filename, **kw):
        super().__init__(filename, **kw)
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="normal")
        self.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=self.footer)])

    @staticmethod
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(2 * cm, 1.2 * cm, "NetPlay - streaming lab explanation")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph):
            style = flowable.style.name
            if style in HEADING_LEVEL:
                text = flowable.getPlainText()
                key = f"h{id(flowable)}"
                self.canv.bookmarkPage(key)
                self.notify("TOCEntry", (HEADING_LEVEL[style], text, self.page, key))


def wrap_code(lines, width=104):
    out = []
    for line in lines:
        line = ascii_safe(line.replace("\t", "    "))
        while len(line) > width:
            out.append(line[:width])
            line = "    " + line[width:]
        out.append(line)
    return "\n".join(out)


def make_table(rows, avail_width):
    cells = [[Paragraph(inline(c), STYLES["cell"]) for c in r] for r in rows]
    ncols = max(len(r) for r in cells)
    for r in cells:
        r.extend([Paragraph("", STYLES["cell"])] * (ncols - len(r)))
    # Give columns width proportional to their longest text (with a minimum).
    lengths = [max(len(rows[i][j]) if j < len(rows[i]) else 0 for i in range(len(rows))) for j in range(ncols)]
    lengths = [max(8, min(l, 80)) for l in lengths]
    total = sum(lengths)
    widths = [avail_width * l / total for l in lengths]
    t = Table(cells, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#333333")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#999999")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f7f7")]),
    ]))
    # Header row text must be white: rebuild header paragraphs with white font.
    hdr = ParagraphStyle("hdr", parent=STYLES["cell"], textColor=colors.white, fontName="Helvetica-Bold")
    for j in range(ncols):
        txt = rows[0][j] if j < len(rows[0]) else ""
        t._cellvalues[0][j] = Paragraph(inline(txt), hdr)
    return t


def markdown_to_flowables(md: str, avail_width: float):
    story = []
    lines = md.splitlines()
    i = 0
    para = []
    bullet = None  # (bullet text, list of lines)

    def flush():
        nonlocal para, bullet
        if para:
            story.append(Paragraph(inline(" ".join(para)), STYLES["body"]))
            para = []
        if bullet:
            story.append(Paragraph(inline(" ".join(bullet[1])), STYLES["bullet"], bulletText=bullet[0]))
            bullet = None

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Fenced code block.
        if stripped.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            story.append(Preformatted(wrap_code(code), STYLES["code"]))
            continue

        # Table: consecutive lines starting with "|".
        if stripped.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                story.append(make_table(rows, avail_width))
                story.append(Spacer(1, 6))
            continue

        # Headings.
        m = re.match(r"^(#{1,4})\s+(.*)", stripped)
        if m:
            flush()
            level = len(m.group(1))
            style = {1: "h1", 2: "h2"}.get(level, "h3")
            story.append(Paragraph(inline(m.group(2)), STYLES[style]))
            i += 1
            continue

        # Horizontal rule.
        if re.fullmatch(r"-{3,}", stripped):
            flush()
            story.append(Spacer(1, 6))
            i += 1
            continue

        # Bullets and numbered items.
        mb = re.match(r"^\s*([*-]|\d+\.)\s+(.*)", line)
        if mb:
            flush()
            sym = "-" if mb.group(1) in "*-" else mb.group(1)
            bullet = (sym, [mb.group(2)])
            i += 1
            continue

        if not stripped:
            flush()
            i += 1
            continue

        # Continuation of a bullet (indented) or a normal paragraph line.
        if bullet and line.startswith((" ", "\t")):
            bullet[1].append(stripped)
        else:
            if bullet:
                flush()
            para.append(stripped)
        i += 1
    flush()
    return story


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = Doc(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
              bottomMargin=2 * cm, title="NetPlay - Explanation", author="NetPlay project")
    story = [
        Spacer(1, 6 * cm),
        Paragraph("NetPlay", STYLES["title"]),
        Paragraph("A mini Netflix-style streaming lab in Docker", STYLES["subtitle"]),
        Spacer(1, 0.6 * cm),
        Paragraph("CDN - DASH streaming - load balancing - chaos testing - HTTP/1.1, 2, 3 - DNS - mail", STYLES["subtitle"]),
        Spacer(1, 2 * cm),
        Paragraph(f"Generated {time.strftime('%Y-%m-%d')} from README.md, EXPLAIN.md and INTERVIEW.md", STYLES["subtitle"]),
        PageBreak(),
        # "toctitle" style is not in HEADING_LEVEL, so this heading is not listed in the TOC itself.
        Paragraph("Table of contents", ParagraphStyle("toctitle", parent=STYLES["h1"])),
    ]
    toc = TableOfContents()
    toc.levelStyles = [STYLES["toc0"], STYLES["toc1"], STYLES["toc2"]]
    story.append(toc)

    for title, name in SOURCES:
        path = ROOT / name
        if not path.exists():
            print(f"warning: {name} not found, skipped")
            continue
        story.append(PageBreak())
        story.append(Paragraph(ascii_safe(title), STYLES["part"]))
        story.extend(markdown_to_flowables(path.read_text(encoding="utf-8"), doc.width))

    # multiBuild runs several passes so the table of contents gets the right page numbers.
    doc.multiBuild(story)
    print(f"Wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
