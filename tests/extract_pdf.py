"""
Unstructured Element Categories
================================

The `unstructured` library partitions a document into typed elements.
Each element has a `.category` (the element type) and `.text` (extracted content).

Categories returned by unstructured:
-------------------------------------

  Title            – Section headings, chapter titles, or any text that serves
                     as a heading for a subsequent block of content. Detected via
                     font size, boldness, positioning, and structural cues.

  NarrativeText    – Prose paragraphs or body text that forms coherent sentences.
                     Distinguished from other types by sentence structure and length.

  ListItem         – Individual items inside bulleted or numbered lists.
                     Identified by leading bullets, dashes, or sequential numbering.

  Table            – Tabular data extracted from table structures. Unstructured
                     attempts to preserve row/column layout as plain text or HTML.

  Image            – Embedded images. The text field may contain OCR output or a
                     description if an OCR strategy (like hi_res) is used.

  Formula          – Mathematical formulas or equations detected in the document.

  FigureCaption    – Captions associated with figures or images.

  Header           – Repeated text appearing at the top of pages (running headers).

  Footer           – Repeated text appearing at the bottom of pages (page numbers,
                     disclaimers, etc.).

  UncategorizedText– Text that does not clearly fit any of the above categories.
                     Often short fragments, labels, or OCR artifacts.

  Address          – Postal or physical addresses detected via pattern matching.

  EmailAddress     – Email addresses found in the text.

  PageBreak        – Marker indicating a page boundary (no text content).

  PageNumber       – Extracted page numbers from headers/footers.


How categorization works:
--------------------------
  1. The document is first split into raw chunks using a partitioning strategy:
     - "auto"    : picks the best method per file type (default)
     - "fast"    : text-only extraction, no OCR, fastest
     - "hi_res"  : uses a layout detection model (detectron2 / YOLOX) + OCR
                   for scanned docs, images, complex layouts
     - "ocr_only": pure OCR on every page, ignores embedded text

  2. For hi_res, a layout detection model identifies bounding boxes and labels
     each region (title, text, table, figure, etc.).

  3. For fast/auto on native-text PDFs, heuristics on font metadata (size, weight,
     spacing) determine whether a block is a Title vs NarrativeText, etc.

  4. Post-processing rules merge adjacent fragments, attach captions to figures,
     and classify leftovers as UncategorizedText.

Usage:
------
  python extract_pdf.py <path_to_pdf>
"""

import sys
from pathlib import Path

from unstructured.partition.pdf import partition_pdf


def extract_and_display(pdf_path: str):
    elements = partition_pdf(
        filename=pdf_path,
        strategy="hi_res",
    )

    category_groups: dict[str, list[str]] = {}
    for el in elements:
        cat = el.category
        text = el.text.strip()
        if not text:
            continue
        category_groups.setdefault(cat, []).append(text)

    print(f"\nFile: {pdf_path}")
    print(f"Total elements: {len(elements)}")
    print(f"Categories found: {list(category_groups.keys())}\n")
    print("=" * 80)

    for category, texts in category_groups.items():
        print(f"\n[{category}] — {len(texts)} element(s)")
        print("-" * 40)
        for i, t in enumerate(texts):
            preview = t[:200] + "..." if len(t) > 200 else t
            print(f"  {i}: {preview}")
    print()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: python {Path(__file__).name} <path_to_pdf>")
        sys.exit(1)

    extract_and_display(sys.argv[1])
