import io
import re
import unicodedata
from collections import Counter
from typing import Optional

from core.config import BOTTOM_N_SECTIONS, REPEAT_THRESHOLD, TOP_N_SECTIONS
from unstructured.partition.auto import partition
from unstructured.partition.utils.constants import PartitionStrategy

_SENTENCE_SPLIT_PATTERN = re.compile(r'(?<=[.;])\s+|\r?\n')

_ALLOWED_CHAR_PATTERN = re.compile(
    r'[^\w\s'
    r'.,;:!?\'\"()\[\]{}\-–—/\\@#$%&*+=<>^~`|'
    r'\n\r]',
    re.UNICODE,
)


class TextProcessingService:

    @staticmethod
    def extract_elements(file: bytes, strategy: str = PartitionStrategy.HI_RES) -> list:
        return partition(file=io.BytesIO(file), strategy=strategy, hi_res_model_name="yolox")

    @classmethod
    def get_extracted_text(cls, file: bytes, strategy: str = PartitionStrategy.HI_RES) -> str:
        elements = cls.extract_elements(file, strategy=strategy)
        return "\n".join(el.text.strip() for el in elements if el.text.strip())

    @classmethod
    def get_cleaned_text(
        cls,
        file: bytes,
        strategy: str = PartitionStrategy.HI_RES,
    ) -> str:
        elements = cls.extract_elements(file, strategy=strategy)
        text = cls.condense_elements(elements)
        text = cls.sanitize_text(text)
        text = cls.remove_repeated_sentences(text)
        return text

    @staticmethod
    def condense_elements(
        elements: list,
    ) -> str:        
        top_n = TOP_N_SECTIONS
        bottom_n = BOTTOM_N_SECTIONS
        parts: list[str] = []
        title_found = False
        section_narratives: list[str] = []
        section_others: list[tuple[int, str]] = []

        def flush_section():
            if not title_found:
                for pos, txt in section_others:
                    parts.append(txt)
                for txt in section_narratives:
                    parts.append(txt)
                return

            narrative_total = len(section_narratives)
            keep_top = section_narratives[:top_n]
            keep_bottom = section_narratives[-bottom_n:] if bottom_n and narrative_total > top_n else []

            if keep_top and keep_bottom and narrative_total > top_n + bottom_n:
                kept = keep_top + keep_bottom
            else:
                kept = section_narratives[:top_n + bottom_n] if narrative_total > top_n else section_narratives

            all_items: list[tuple[int, str]] = []
            all_items.extend(section_others)
            for i, txt in enumerate(kept):
                all_items.append((i, txt))

            for _, txt in all_items:
                parts.append(txt)

        for el in elements:
            cat = el.category
            text = el.text.strip()
            if not text:
                continue

            if cat == "Title":
                flush_section()
                section_narratives = []
                section_others = []
                title_found = True
                parts.append(text)

            elif cat == "NarrativeText":
                section_narratives.append(text)

            else:
                section_others.append((len(section_narratives), text))

        flush_section()

        return "\n".join(parts)

    @staticmethod
    def remove_repeated_sentences(text: str) -> str: 
        segments = _SENTENCE_SPLIT_PATTERN.split(text)
        segments = [s.strip() for s in segments if s.strip()]

        counts: Counter = Counter()
        filtered: list[str] = []
        for segment in segments:
            normalised = segment.lower()
            counts[normalised] += 1
            if counts[normalised] <= REPEAT_THRESHOLD:
                filtered.append(segment)

        return "\n".join(filtered)

    @staticmethod
    def sanitize_text(text: str, encoding: Optional[str] = None) -> str:
        if encoding:
            text = text.encode(encoding, errors="ignore").decode(encoding, errors="ignore")

        text = unicodedata.normalize("NFKC", text)
        text = _ALLOWED_CHAR_PATTERN.sub("", text)
        text = re.sub(r'[ \t]+', ' ', text)
        text = re.sub(r'\n{3,}', '\n\n', text)

        return text.strip()
