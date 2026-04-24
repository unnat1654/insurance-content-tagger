import asyncio
import io
import json
import zipfile
from dataclasses import dataclass
from typing import List, Optional, Tuple

import httpx


@dataclass
class PackagedDocument:
    ref_id: str
    filename: str
    content: bytes
    source_type: str


class DocumentPackagingService:

    MANIFEST_FILENAME = "manifest.json"

    @staticmethod
    async def _download_link(url: str) -> Tuple[str, bytes]:
        async with httpx.AsyncClient(follow_redirects=True, timeout=60.0) as client:
            response = await client.get(url)
            response.raise_for_status()
        filename = url.rstrip("/").split("/")[-1].split("?")[0] or "downloaded_file"
        return filename, response.content

    @classmethod
    def _create_zip_sync(cls, entries: List[dict], doc_contents: List[Tuple[str, bytes]]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(cls.MANIFEST_FILENAME, json.dumps(entries, indent=2))
            for archive_name, content in doc_contents:
                zf.writestr(archive_name, content)
        return buf.getvalue()

    @classmethod
    async def package(
        cls,
        files: Optional[List[Tuple[str, bytes]]] = None,
        links: Optional[List[str]] = None,
        ref_ids: Optional[List[str]] = None,
    ) -> bytes:
        if files and links:
            raise ValueError("Provide either files or links, not both")
        if not files and not links:
            raise ValueError("Either files or links must be provided")

        entries: List[dict] = []
        doc_contents: List[Tuple[str, bytes]] = []

        if files:
            items = [("file", f) for f in files]
        else:
            items = [("link", l) for l in links]

        if ref_ids and len(ref_ids) != len(items):
            raise ValueError(
                f"ref_ids length ({len(ref_ids)}) must match input count ({len(items)})"
            )

        for idx, (source_type, item) in enumerate(items):
            ref_id = ref_ids[idx] if ref_ids else str(idx)

            if source_type == "file":
                filename, content = item
                filename = filename or f"file_{ref_id}"
            else:
                filename, content = await cls._download_link(item)

            archive_name = f"documents/{ref_id}/{filename}"
            entries.append({
                "ref_id": ref_id,
                "filename": filename,
                "source_type": source_type,
                "archive_path": archive_name,
                "size": len(content),
            })
            doc_contents.append((archive_name, content))

        return await asyncio.to_thread(cls._create_zip_sync, entries, doc_contents)

    @classmethod
    def _extract_zip_sync(cls, package_bytes: bytes) -> List[PackagedDocument]:
        documents: List[PackagedDocument] = []
        with zipfile.ZipFile(io.BytesIO(package_bytes), "r") as zf:
            manifest_data = json.loads(zf.read(cls.MANIFEST_FILENAME))
            for entry in manifest_data:
                content = zf.read(entry["archive_path"])
                documents.append(PackagedDocument(
                    ref_id=entry["ref_id"],
                    filename=entry["filename"],
                    content=content,
                    source_type=entry["source_type"],
                ))
        return documents

    @classmethod
    async def extract(cls, package_bytes: bytes) -> List[PackagedDocument]:
        return await asyncio.to_thread(cls._extract_zip_sync, package_bytes)
