import pytest
from dotenv import find_dotenv, load_dotenv
from fpdf import FPDF

load_dotenv(find_dotenv())


@pytest.fixture(scope="session")
def sample_pdf_bytes() -> bytes:
    """Generate a minimal PDF with insurance-like content for parsing tests."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=16)
    pdf.cell(text="Health Insurance Policy", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(w=0, text=(
        "This policy provides comprehensive health coverage for individuals and families. "
        "The base sum insured is INR 5,00,000 per annum. Coverage includes hospitalization, "
        "pre and post hospitalization expenses, and day-care procedures. "
        "A waiting period of 30 days applies from the policy start date for all claims "
        "except accidental hospitalization."
    ))
    return pdf.output()


class FakeElement:
    """Lightweight stand-in for unstructured Element objects."""

    def __init__(self, category: str, text: str):
        self.category = category
        self.text = text


@pytest.fixture()
def fake_elements_no_title() -> list:
    return [
        FakeElement("NarrativeText", "First paragraph."),
        FakeElement("ListItem", "Item A"),
        FakeElement("NarrativeText", "Second paragraph."),
    ]


@pytest.fixture()
def fake_elements_with_title() -> list:
    """A Title followed by 8 NarrativeTexts so we can test truncation."""
    elements = [FakeElement("Title", "Section One")]
    for i in range(1, 9):
        elements.append(FakeElement("NarrativeText", f"Narrative {i}"))
    return elements
