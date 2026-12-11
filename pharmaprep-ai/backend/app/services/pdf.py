"""Professional revision PDF generation with headings, answers, optional TOC and page numbers."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableOfContents,
)

ACCENT = colors.HexColor("#1D6FB8")


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("PPTitle", parent=base["Title"], fontSize=24, leading=29,
                                textColor=colors.HexColor("#0C1322"), spaceAfter=6),
        "subject": ParagraphStyle("PPSubject", parent=base["Normal"], fontSize=13, leading=18,
                                  textColor=ACCENT, spaceAfter=16),
        "heading": ParagraphStyle("PPHeading", parent=base["Heading2"], fontSize=13, leading=17,
                                  textColor=ACCENT, spaceBefore=14, spaceAfter=6),
        "body": ParagraphStyle("PPBody", parent=base["BodyText"], fontSize=10.5, leading=15,
                               alignment=TA_LEFT, spaceAfter=8),
        "answer": ParagraphStyle("PPAnswer", parent=base["BodyText"], fontSize=10, leading=14.5,
                                 leftIndent=10, spaceAfter=6),
        "small": ParagraphStyle("PPSmall", parent=base["Normal"], fontSize=8.5,
                                textColor=colors.HexColor("#64748B")),
        "toc": ParagraphStyle("PPToc", parent=base["Normal"], fontSize=10.5, leading=17),
    }


def _page_number(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#64748B"))
    canvas.drawRightString(A4[0] - 18 * mm, 12 * mm, f"PharmaPrep AI  •  {doc.page}")
    canvas.setStrokeColor(colors.HexColor("#DCE4EE"))
    canvas.line(18 * mm, 14 * mm, A4[0] - 18 * mm, 14 * mm)
    canvas.restoreState()


def _plain(answer: str) -> str:
    """Convert the markdown-ish editor output into safe Paragraph markup."""
    out = (answer or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    lines = []
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("**") and stripped.endswith("**"):
            lines.append(f"<b>{stripped[2:-2]}</b>")
        elif stripped.startswith(("- ", "1. ", "2. ", "3. ")):
            lines.append(f"&nbsp;&nbsp;{stripped}")
        elif stripped.startswith("|"):
            lines.append(f"<font face='Courier' size='8'>{stripped}</font>")
        elif stripped:
            lines.append(stripped)
        else:
            lines.append("<br/>")
    return "<br/>".join(lines) or "<i>No answer written yet.</i>"


def build_revision_pdf(
    title: str, subject: str, questions: list[dict], include_toc: bool = True
) -> BytesIO:
    styles = _styles()
    heading_refs: list[tuple] = []

    def make_story():
        story = [
            Paragraph(escape(title), styles["title"]),
            Paragraph(f"Subject: {escape(subject)}  •  PharmaPrep AI revision document", styles["subject"]),
            Paragraph(
                "Review every draft against your prescribed course material before use.",
                styles["small"],
            ),
            Spacer(1, 10 * mm),
        ]
        for q in questions:
            heading = Paragraph(
                f"Q{q['position']}. {escape(q['text'][:110])}{'…' if len(q['text']) > 110 else ''}",
                styles["heading"],
            )
            heading._toc = True
            story.extend([
                heading,
                Paragraph(_plain(q.get("answer") or "_No answer written yet._"), styles["answer"]),
                Paragraph(f"<font color='#64748B'>Marks: {q.get('marks') or '—'} · "
                          f"Type: {q.get('q_type', 'short')}</font>", styles["small"]),
            ])
        return story

    def collect(flowable, doc):
        if getattr(flowable, "_toc", False):
            heading_refs.append((1, flowable.text, doc.page))

    first = BytesIO()
    SimpleDocTemplate(
        first, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm, title=title,
    ).build(make_story(), onFirstPage=_page_number, onLaterPages=_page_number, afterFlowable=collect)

    if not include_toc or not heading_refs:
        first.seek(0)
        return first

    toc = TableOfContents()
    toc.levelStyles = [styles["toc"]]
    for level, text, page in heading_refs:
        toc.addEntry(level, text.replace("<b>", "").replace("</b>", ""), page)

    final = BytesIO()
    story = [
        Paragraph("Contents", styles["title"]),
        toc,
        PageBreak(),
    ] + make_story()
    SimpleDocTemplate(
        final, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm, title=title,
    ).build(story, onFirstPage=_page_number, onLaterPages=_page_number)
    final.seek(0)
    return final
