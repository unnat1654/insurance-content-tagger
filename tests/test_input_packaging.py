import io
import pytest
from core.services.input_packaging import DocumentPackagingService, PackagedDocument

class TestDocumentPackagingService:

    @pytest.mark.asyncio
    async def test_package_files(self):
        # Create dummy files
        file1 = ("doc1.txt", b"content1")
        file2 = ("doc2.txt", b"content2")
        
        # Package them
        blob = await DocumentPackagingService.package(files=[file1, file2])
        assert isinstance(blob, bytes)
        assert len(blob) > 0

        # Extract and verify
        docs = await DocumentPackagingService.extract(blob)
        assert len(docs) == 2
        
        d1 = next(d for d in docs if d.filename == "doc1.txt")
        d2 = next(d for d in docs if d.filename == "doc2.txt")
        
        assert d1.content == b"content1"
        assert d2.content == b"content2"
        assert d1.source_type == "file"

    @pytest.mark.asyncio
    async def test_package_files_with_ref_ids(self):
        file1 = ("doc1.txt", b"c1")
        blob = await DocumentPackagingService.package(files=[file1], ref_ids=["custom-ref-1"])
        
        docs = await DocumentPackagingService.extract(blob)
        assert len(docs) == 1
        assert docs[0].ref_id == "custom-ref-1"

    @pytest.mark.asyncio
    async def test_validation_errors(self):
        with pytest.raises(ValueError, match="Either files or links"):
            await DocumentPackagingService.package(files=[], links=[])

        file1 = ("doc1.txt", b"")
        with pytest.raises(ValueError, match="Provide either files or links, not both"):
            await DocumentPackagingService.package(files=[file1], links=["http://google.com"])

        with pytest.raises(ValueError, match="ref_ids length"):
            await DocumentPackagingService.package(files=[file1], ref_ids=["1", "2"])
