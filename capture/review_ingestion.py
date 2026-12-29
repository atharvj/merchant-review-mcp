"""Read only operator-approved image/metadata pairs; never fetch, copy, or approve."""

import hashlib
import io
import json
import os
import re
import stat
import warnings
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from mcp.server.mcpserver import Image as MCPImage
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

APPROVED_DIR = Path(__file__).resolve().parents[1] / "approved_review_images"
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}", re.ASCII)
MAX_METADATA_BYTES = 16 * 1024
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MIN_DIMENSION = 64
MAX_WIDTH = 2048
MAX_HEIGHT = 4096
MAX_PIXELS = 8_000_000


class ApprovalMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    approved: Literal[True]
    merchant_name: str = Field(min_length=1, max_length=200)
    declared_review_source: str = Field(min_length=1, max_length=300)
    source_url: str = Field(min_length=1, max_length=2048)
    capture_date: date
    permission_basis: str = Field(min_length=1, max_length=2000)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_kind: Literal["operator_declared_reviews", "synthetic_fixture", "authorized_validation_sample"]

    @field_validator("approved", mode="before")
    @classmethod
    def explicit_approval(cls, value):
        if value is not True:
            raise ValueError("An explicit true approval is required.")
        return value

    @field_validator("source_url")
    @classmethod
    def source_is_a_web_reference(cls, value):
        parsed = urlsplit(value)
        if (
            any(ord(char) < 33 for char in value)
            or parsed.scheme not in ("https", "http") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
        ):
            raise ValueError("Source URL must be an HTTP(S) reference without credentials.")
        return value  # Provenance text only: never opened by this tool.


class LoadedReviewScreenshot(BaseModel):
    success: bool = False
    merchant_name: str
    screenshot_id: str
    evidence_origin: Literal["operator_supplied"] = "operator_supplied"
    automatic_capture_performed: Literal[False] = False
    review_content_verified: Literal[False] = False
    declared_review_source: str | None = None
    source_url: str | None = None
    capture_date: date | None = None
    permission_basis: str | None = None
    evidence_kind: str | None = None
    mime_type: str | None = None
    width: int | None = None
    height: int | None = None
    file_size_bytes: int | None = None
    sha256: str | None = None
    error_code: str | None = None
    error: str | None = None


class IngestionError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read_regular_file(directory_fd: int, name: str, maximum: int) -> bytes:
    # All names are generated from a validated identifier, not supplied paths.
    # dir_fd pins the directory; NOFOLLOW rejects symlinks without a check/open race.
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise IngestionError("unsafe_file", "Only regular, non-linked files may be loaded.")
        if info.st_size > maximum:
            raise IngestionError("file_size_limit", "Approved file exceeds its size limit.")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1  # Ownership transferred to the file object.
            data = handle.read(maximum + 1)
            if len(data) > maximum:
                raise IngestionError("file_size_limit", "Approved file exceeds its size limit.")
            return data
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def validate_bitmap(data: bytes, extension: str):
    from PIL import Image

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                expected = "PNG" if extension == "png" else "JPEG"
                if image.format != expected:
                    raise IngestionError("invalid_format", "Image format must match its PNG/JPEG filename extension.")
                width, height = image.size
                if not (MIN_DIMENSION <= width <= MAX_WIDTH and MIN_DIMENSION <= height <= MAX_HEIGHT) or width * height > MAX_PIXELS:
                    raise IngestionError("dimension_limit", "Image dimensions must be 64–2048 pixels wide, 64–4096 high, and at most 8 million pixels.")
                if getattr(image, "n_frames", 1) != 1:
                    raise IngestionError("invalid_format", "Animated or multi-frame images are not accepted.")
                image.load()
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
        return width, height
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError("invalid_image", "Image data could not be fully validated and decoded as a PNG/JPEG.") from exc


def load_approved_image(merchant_name: str, screenshot_id: str) -> CallToolResult:
    result = LoadedReviewScreenshot(merchant_name=merchant_name, screenshot_id=screenshot_id)
    image_block = None
    try:
        if IDENTIFIER.fullmatch(screenshot_id) is None:
            raise IngestionError("invalid_identifier", "Use a 1–64 character lowercase identifier containing only letters, digits, underscores, and hyphens.")
        # Reject a symlinked approval directory too. No directory is created by a tool call.
        directory_fd = os.open(APPROVED_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            raw_metadata = read_regular_file(directory_fd, screenshot_id + ".json", MAX_METADATA_BYTES)
            try:
                approval = ApprovalMetadata.model_validate(json.loads(raw_metadata))
            except (ValidationError, ValueError, UnicodeError) as exc:
                raise IngestionError("invalid_metadata", "Approval metadata is missing required fields or contains invalid values.") from exc
            if " ".join(merchant_name.split()).casefold() != " ".join(approval.merchant_name.split()).casefold():
                raise IngestionError("merchant_mismatch", "Requested merchant does not match the operator-approved merchant label.")
            result.merchant_name = approval.merchant_name
            for field in ("declared_review_source", "source_url", "capture_date", "permission_basis", "evidence_kind"):
                setattr(result, field, getattr(approval, field))

            files = []
            for extension in ("png", "jpg", "jpeg"):
                try:
                    files.append((extension, read_regular_file(directory_fd, screenshot_id + "." + extension, MAX_IMAGE_BYTES)))
                except FileNotFoundError:
                    continue
            if len(files) != 1:
                raise IngestionError("image_not_unique", "Approval requires exactly one matching .png, .jpg, or .jpeg image.")
            extension, data = files[0]
        finally:
            os.close(directory_fd)

        digest = hashlib.sha256(data).hexdigest()
        if digest != approval.sha256:
            raise IngestionError("approval_hash_mismatch", "Image bytes differ from the operator-approved SHA-256 hash.")

        width, height = validate_bitmap(data, extension)
        image_block = MCPImage(data=data, format="png" if extension == "png" else "jpeg").to_image_content()
        result.success = True
        result.mime_type = image_block.mime_type
        result.width, result.height = width, height
        result.file_size_bytes = len(data)
        result.sha256 = digest
    except IngestionError as exc:
        result.error_code, result.error = exc.code, str(exc)
    except FileNotFoundError:
        result.error_code, result.error = "not_found", "Approved directory or metadata record was not found."
    except OSError:
        result.error_code, result.error = "unsafe_or_unreadable_file", "Approved files could not be safely opened; symlinks and special files are not accepted."
    except Exception:
        result.error_code, result.error = "invalid_image", "Image data could not be validated and decoded as a single PNG/JPEG."
    content = [TextContent(type="text", text=result.model_dump_json(indent=2))]
    if result.success and image_block is not None:
        content.append(image_block)
    return CallToolResult(content=content, structured_content=result.model_dump(mode="json"))
