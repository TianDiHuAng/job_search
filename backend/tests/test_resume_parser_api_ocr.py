"""Router-level tests for image uploads and OCR-related 422 mapping."""

from __future__ import annotations

from typing import Any

import pytest

from app.resume_parser.extract import ResumeTextExtractionError

PARSED_DATA = {
    "basics": {"name": "Lin Example"},
    "summary": "Engineer",
    "work": [],
    "education": [],
    "projects": [],
    "skills": [],
    "awards": [],
    "languages": [],
}


def _configure_llm(client, auth_headers) -> None:
    response = client.put(
        "/api/settings/llm",
        json={"base_url": "https://llm.example/v1", "model": "resume", "api_key": "user-key"},
        headers=auth_headers,
    )
    assert response.status_code == 200


def _stub_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    async def parse_resume_text(text: str, **config: str) -> Any:
        return type("Parsed", (), {"data": PARSED_DATA, "warnings": []})()

    monkeypatch.setattr("app.routers.resume_parser.parse_resume_text", parse_resume_text)


def test_png_upload_reaches_extraction(
    client, auth_headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, bytes]] = []

    def fake_extract(filename: str, content: bytes) -> str:
        seen.append((filename, content))
        return "ocr text from image"

    monkeypatch.setattr("app.routers.resume_parser.extract_resume_text", fake_extract)
    _stub_parser(monkeypatch)
    _configure_llm(client, auth_headers)

    response = client.post(
        "/api/resume-parser/parse",
        files={"file": ("resume.png", b"fake-png", "image/png")},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert seen and seen[0][0] == "resume.png"


@pytest.mark.parametrize("filename", ["resume.exe", "resume.rtf", "resume.gif"])
def test_invalid_type_message_mentions_images(client, auth_headers, filename: str) -> None:
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": (filename, b"ignored")},
        headers=auth_headers,
    )

    assert response.status_code == 415
    assert response.json()["detail"] == "仅支持 PDF、DOCX、Markdown、TXT 和图片文件"


@pytest.mark.parametrize(
    ("filename", "message"),
    [
        (
            "scan.pdf",
            "PDF 中没有可提取文本，可能是扫描件；当前环境未启用 OCR",
        ),
        (
            "resume.png",
            "该文件需要 OCR 才能提取文本；当前环境未启用 OCR",
        ),
    ],
)
def test_scanned_without_ocr_maps_to_422(
    client, auth_headers, monkeypatch: pytest.MonkeyPatch, filename: str, message: str
) -> None:
    def fail_extract(name: str, content: bytes) -> str:
        raise ResumeTextExtractionError(message)

    monkeypatch.setattr("app.routers.resume_parser.extract_resume_text", fail_extract)

    response = client.post(
        "/api/resume-parser/parse",
        files={"file": (filename, b"ignored")},
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert response.json()["detail"] == message
