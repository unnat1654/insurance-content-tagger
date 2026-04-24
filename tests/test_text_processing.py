import pytest

from core.services.text_processing import TextProcessingService
from unstructured.partition.utils.constants import PartitionStrategy


# ── sanitize_text ─────────────────────────────────────────────────


class TestSanitizeText:

    def test_strips_garbage_chars(self):
        dirty = "Hello™ World® — keep «this» out"
        result = TextProcessingService.sanitize_text(dirty)
        assert "™" not in result
        assert "®" not in result
        assert "«" not in result
        assert "»" not in result
        assert "Hello" in result
        assert "World" in result

    def test_collapses_whitespace(self):
        text = "Too   many     spaces\t\there"
        result = TextProcessingService.sanitize_text(text)
        assert "  " not in result

    def test_collapses_excessive_newlines(self):
        text = "Line one\n\n\n\n\nLine two"
        result = TextProcessingService.sanitize_text(text)
        assert "\n\n\n" not in result
        assert "Line one" in result
        assert "Line two" in result

    def test_with_encoding(self):
        text = "Café résumé naïve"
        result = TextProcessingService.sanitize_text(text, encoding="ascii")
        assert "é" not in result
        assert "ï" not in result

    def test_preserves_multilingual(self):
        text = "保险 bīmǎ — insurance 保険"
        result = TextProcessingService.sanitize_text(text)
        assert "保险" in result
        assert "保険" in result


# ── remove_repeated_sentences ─────────────────────────────────────


class TestRemoveRepeatedSentences:

    def test_removes_beyond_threshold(self):
        text = "Hello world. Hello world. Hello world."
        # Default config REPEAT_THRESHOLD is 2
        result = TextProcessingService.remove_repeated_sentences(text)
        assert result.lower().count("hello world") == 2

    def test_case_insensitive(self):
        # Default threshold is 2, so 3 repeats should be filtered to 2? NO.
        # Logic: if count <= threshold, keep. 
        # If threshold=2, count=3, it should return NOTHING?
        # Let's check logic:
        # for segment in segments:
        #   counts[norm] += 1
        #   if counts[norm] <= threshold: 
        #       filtered.append(segment)
        # So it keeps the FIRST `threshold` occurrences.
        # If text has 3 occurrences and threshold is 2, it keeps 2.
        
        text = "Hello. hello. HELLO."
        # Default config REPEAT_THRESHOLD is 2
        result = TextProcessingService.remove_repeated_sentences(text)
        # Should keep first 2
        assert result.count("Hello") + result.count("hello") + result.count("HELLO") == 2


# ── condense_elements ─────────────────────────────────────────────


class TestCondenseElements:

    def test_no_title_keeps_all(self, fake_elements_no_title):
        result = TextProcessingService.condense_elements(
            fake_elements_no_title
        )
        assert "First paragraph." in result
        assert "Item A" in result
        assert "Second paragraph." in result

    def test_with_title_truncates(self, fake_elements_with_title):
        # Default TOP_N=5, BOTTOM_N=2
        result = TextProcessingService.condense_elements(
            fake_elements_with_title
        )
        assert "Section One" in result
        # Should keep top 3 and bottom 2 out of 8
        assert "Narrative 1" in result
        assert "Narrative 2" in result
        assert "Narrative 3" in result
        assert "Narrative 5" in result
        assert "Narrative 7" in result
        assert "Narrative 8" in result
        # Middle ones should be dropped (Narrative 6 is the only one left out if top=5, bottom=2, total=8)
        assert "Narrative 6" not in result


# ── PDF parsing (real unstructured calls) ─────────────────────────
# Uses FAST strategy to avoid requiring poppler system binaries.


class TestPDFParsing:

    def test_extract_elements(self, sample_pdf_bytes):
        elements = TextProcessingService.extract_elements(
            sample_pdf_bytes, strategy=PartitionStrategy.FAST,
        )
        assert len(elements) > 0
        texts = [el.text for el in elements if el.text.strip()]
        combined = " ".join(texts).lower()
        assert "health" in combined

    def test_get_extracted_text(self, sample_pdf_bytes):
        text = TextProcessingService.get_extracted_text(
            sample_pdf_bytes, strategy=PartitionStrategy.FAST,
        )
        assert isinstance(text, str)
        assert len(text) > 50
        assert "insurance" in text.lower()

    def test_get_cleaned_text(self, sample_pdf_bytes):
        text = TextProcessingService.get_cleaned_text(
            sample_pdf_bytes,
            strategy=PartitionStrategy.FAST,
        )
        assert isinstance(text, str)
        assert len(text) > 0
        assert "health" in text.lower()
