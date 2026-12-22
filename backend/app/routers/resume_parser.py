"""Authenticated, transient resume upload and parsing endpoint."""

from __future__ import annotations

import re
from pathlib import PurePath, PurePosixPath
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ValidationError
from sqlmodel import Session

from app.db import get_session
from app.deps import get_current_user
from app.llm.user_config import resolve_user_llm_config
from app.models import User
from app.resume_parser.extract import (
    MAX_UPLOAD_BYTES,
    ResumeExtractedTextTooLarge,
    ResumeFileTooLarge,
    ResumeTextExtractionError,
    UnsupportedResumeFile,
    extract_resume_text,
)
from app.resume_parser.llm import (
    ResumeLLMResponseError,
    ResumeLLMTimeoutError,
    ResumeLLMUpstreamError,
    parse_resume_text,
)
from app.resume_schema import ResumeData

router = APIRouter(prefix="/api/resume-parser", tags=["resume-parser"])
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
_SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"} | _IMAGE_EXTENSIONS
_SUPPORTED_EXTENSIONS_DETAIL = "仅支持 PDF、DOCX、Markdown、TXT 和图片文件"
_EXTRACTION_FAILED_DETAIL = "无法从文件中提取可用文本；图片或扫描件需启用 OCR"


class ResumeParseResponse(BaseModel):
    name: str
    data: dict[str, Any]
    warnings: list[str]


def _suggested_name(parsed_name: str, filename: str) -> str:
    name = parsed_name.strip()
    if name:
        return name
    basename = re.split(r"[/\\]", filename)[-1]
    stem = PurePosixPath(basename).stem
    stem = re.sub(r"[\x00-\x1f\x7f]", "", stem).strip(" .")
    return stem[:100] or "导入简历"


@router.post("/parse", response_model=ResumeParseResponse)
async def parse_resume_upload(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ResumeParseResponse:
    """Extract and parse one resume without persisting its file or text."""
    try:
        try:
            filename = file.filename or ""
            if PurePath(filename.replace("/", "\\")).suffix.lower() not in _SUPPORTED_EXTENSIONS:
                raise HTTPException(
                    status_code=415,
                    detail=_SUPPORTED_EXTENSIONS_DETAIL,
                )
            content = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="上传文件超过 10 MiB 限制")
            text = extract_resume_text(filename, content)
        except UnsupportedResumeFile:
            raise HTTPException(status_code=415, detail=_SUPPORTED_EXTENSIONS_DETAIL) from None
        except (ResumeFileTooLarge, ResumeExtractedTextTooLarge):
            raise HTTPException(status_code=413, detail="文件或提取文本超过大小限制，请缩小文件后重试") from None
        except ResumeTextExtractionError as exc:
            # OCR-related messages are already safe/user-facing; otherwise use a
            # generic hint that mentions images and scanned files without
            # promising OCR works.
            detail = str(exc) if "OCR" in str(exc) else _EXTRACTION_FAILED_DETAIL
            raise HTTPException(
                status_code=422,
                detail=detail,
            ) from None

        base_url, api_key, model = resolve_user_llm_config(session, current_user)
        if not api_key:
            raise HTTPException(status_code=422, detail="尚未配置可用的简历解析服务")

        try:
            parsed = await parse_resume_text(
                text,
                base_url=base_url,
                api_key=api_key,
                model=model,
            )
            data = ResumeData.model_validate(parsed.data).model_dump(mode="python")
            warnings = parsed.warnings
            if not isinstance(warnings, list) or any(not isinstance(item, str) for item in warnings):
                raise ResumeLLMResponseError()
        except ResumeLLMTimeoutError:
            raise HTTPException(status_code=504, detail="简历解析服务响应超时，请稍后重试") from None
        except (ResumeLLMUpstreamError, ResumeLLMResponseError, ValidationError):
            raise HTTPException(status_code=502, detail="简历解析服务暂时不可用，请稍后重试") from None

        return ResumeParseResponse(
            name=_suggested_name(data.get("basics", {}).get("name", ""), file.filename or ""),
            data=data,
            warnings=warnings,
        )
    finally:
        await file.close()
