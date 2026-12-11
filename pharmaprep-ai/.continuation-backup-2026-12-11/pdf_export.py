"""Professional revision PDF generation with headings, TOC and page numbers."""
from __future__ import annotations

import re
from pathlib import Path

from fpdf import FPDF


def _latin(value: str) -> str:
    """fpdf's core fonts are Latin-1; keep text readable instead of crashing."""
    return value.encode("latin-1", "replace").decode("latin-1")


def _clean(value: str) -> str:
    return re.sub(r"[ \t]+", " ", _latin(value or "")).strip()


class RevisionPDF(FPDF):
    def __init__(self, product: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.product = product
        self.set_auto_page_break(auto=True, margin=20)
        self.set_title(f"{product} Revision Document")

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "B", 8)
        self.set_text_color(90, 110, 140)
        self.cell(0, 7, _latin(self.product.upper()), align="L")
        self.ln(9)

    def footer(self) -> None:
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120, 135, 155)
        self.cell(0, 8, f"Page {self.page_no()}", align="C")


def build(document: dict, questions: list[dict], destination: Path, product: str) -> Path:
    pdf = RevisionPDF(product)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 24)
    pdf.set_text_color(11, 19, 34)
    pdf.ln(18)
    pdf.multi_cell(0, 12, _clean(document["title"]), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 13)
    pdf.set_text_color(80, 100, 130)
    pdf.ln(2)
    pdf.multi_cell(0, 8, _latin(f"Subject: {document['subject']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)

    pdf.set_font("Helvetica", "B", 13)
    pdf.set_text_color(11, 19, 34)
    pdf.cell(0, 9, "Contents", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(60, 75, 100)
    for question in questions:
        pdf.multi_cell(
            0, 6,
            _latin(f"Q{question['position']}. {_clean(question['text'])[:95]}  ...  [{question['marks']:g} marks]"),
            new_x="LMARGIN", new_y="NEXT",
        )
    pdf.add_page()

    for question in questions:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(54, 169, 255)
        pdf.multi_cell(
            0, 7,
            _latin(f"Q{question['position']}. {_clean(question['text'])}  [{question['marks']:g} marks]"),
            new_x="LMARGIN", new_y="NEXT",
        )
        pdf.set_font("Helvetica", "", 10.5)
        pdf.set_text_color(25, 35, 55)
        answer = question.get("answer_text") or "[Answer not yet written]"
        for line in answer.splitlines():
            if line.strip().startswith("|"):
                pdf.set_font("Courier", "", 9)
                pdf.multi_cell(0, 5, _latin(line), new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("Helvetica", "", 10.5)
            else:
                pdf.multi_cell(0, 6, _latin(line) if line.strip() else " ",
                               new_x="LMARGIN", new_y="NEXT")
        if question.get("answer_uncertain"):
            pdf.set_font("Helvetica", "I", 8)
            pdf.set_text_color(180, 120, 40)
            pdf.multi_cell(0, 5, "[Draft outline - verify before use]",
                           new_x="LMARGIN", new_y="NEXT")
        pdf.ln(6)

    destination.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(destination))
    return destination
