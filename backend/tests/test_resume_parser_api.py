from __future__ import annotations

import io
import json
from pathlib import PurePosixPath
from typing import Any

import pytest
from docx import Document
from sqlmodel import select
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.models import Resume, Setting, User
from app.resume_schema import ResumeData
from app.security import encrypt_str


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


def _docx_bytes() -> bytes:
    document = Document()
    document.add_paragraph("Docx resume text")
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def _pdf_bytes(text: str) -> bytes:
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream.encode('ascii'))} >>\nstream\n{stream}\nendstream".encode(
            "ascii"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("ascii"))
        pdf.extend(obj + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


def _stub_parser(monkeypatch: pytest.MonkeyPatch, parsed: Any = None) -> list[str]:
    received: list[str] = []

    async def parse_resume_text(text: str, **config: str) -> Any:
        received.append(text)
        assert config["api_key"] == "user-key"
        return parsed if parsed is not None else type(
            "Parsed", (), {"data": PARSED_DATA, "warnings": ["未提供教育经历"]}
        )()

    monkeypatch.setattr("app.routers.resume_parser.parse_resume_text", parse_resume_text)
    return received


def test_parse_requires_authentication(client) -> None:
    response = client.post(
        "/api/resume-parser/parse", files={"file": ("resume.txt", b"resume text")}
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("resume.pdf", _pdf_bytes("Resume PDF text with plenty of embedded characters")),
        ("resume.docx", None),
        ("resume.TXT", "Text resume".encode()),
    ],
)
def test_parse_supported_formats_returns_preview_only(
    client, auth_headers, monkeypatch: pytest.MonkeyPatch, filename: str, content: bytes | None
) -> None:
    received = _stub_parser(monkeypatch)
    configured = client.put(
        "/api/settings/llm",
        json={"base_url": "https://llm.example/v1", "model": "resume", "api_key": "user-key"},
        headers=auth_headers,
    )
    assert configured.status_code == 200
    if filename.endswith(".docx"):
        content = _docx_bytes()
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": (filename, content, "application/octet-stream")},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == {
        "name": "Lin Example",
        "data": ResumeData.model_validate(PARSED_DATA).model_dump(mode="python"),
        "warnings": ["未提供教育经历"],
    }
    assert "Text resume" not in response.text
    assert received and received[0]


@pytest.mark.parametrize(
    "filename",
    [
        "C:\\fakepath\\Lin_Resume.txt",
        "/tmp/Lin_Resume.txt",
    ],
)
def test_parse_uses_sanitized_basename_across_client_path_conventions(
    client, auth_headers, monkeypatch, filename: str
):
    monkeypatch.setattr("app.routers.resume_parser.PurePath", PurePosixPath)
    parsed = {"basics": {"name": ""}, "summary": "", "work": []}
    _stub_parser(monkeypatch, type("Parsed", (), {"data": parsed, "warnings": []})())
    client.put(
        "/api/settings/llm",
        json={"base_url": "https://llm.example/v1", "model": "resume", "api_key": "user-key"},
        headers=auth_headers,
    )

    response = client.post(
        "/api/resume-parser/parse",
        files={"file": (filename, b"source text")},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Lin_Resume"


@pytest.mark.parametrize(
    "filename",
    [
        "C:\\fakepath\\Lin_Resume.txt",
        "/tmp/Lin_Resume.txt",
    ],
)
def test_suggested_name_takes_basename_independent_of_host(monkeypatch, filename: str):
    monkeypatch.setattr("app.routers.resume_parser.PurePath", PurePosixPath)
    from app.routers.resume_parser import _suggested_name

    assert _suggested_name("", filename) == "Lin_Resume"


@pytest.mark.parametrize(
    ("filename", "content", "status"),
    [
        ("resume.exe", b"ignored", 415),
        ("resume.exe", b"x" * (10 * 1024 * 1024 + 1), 415),
        ("resume.txt", b"x" * (10 * 1024 * 1024 + 1), 413),
        ("resume.txt", b" \n\t", 422),
        ("resume.docx", b"broken docx", 422),
        ("resume.pdf", b"broken pdf", 422),
    ],
)
def test_parse_rejects_invalid_uploads_without_calling_llm(
    client, auth_headers, monkeypatch: pytest.MonkeyPatch, filename: str, content: bytes, status: int
) -> None:
    received = _stub_parser(monkeypatch)
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": (filename, content)},
        headers=auth_headers,
    )

    assert response.status_code == status
    assert received == []
    assert "broken" not in response.text


def test_parse_rejects_extracted_text_over_limit(client, auth_headers, monkeypatch):
    received = _stub_parser(monkeypatch)
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": ("long.txt", b"x" * 80_001)},
        headers=auth_headers,
    )
    assert response.status_code == 413
    assert received == []


def test_parse_requires_final_api_key(client, auth_headers, monkeypatch):
    received = _stub_parser(monkeypatch)
    monkeypatch.setattr("app.llm.user_config.get_settings", lambda: type(
        "Settings", (), {"llm_base_url": "https://llm.example/v1", "llm_model": "fallback", "llm_api_key": ""}
    )())
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": ("resume.txt", b"private resume text")},
        headers=auth_headers,
    )
    assert response.status_code == 422
    assert "private resume text" not in response.text
    assert received == []


@pytest.mark.parametrize(
    ("exception_name", "status"),
    [("ResumeLLMTimeoutError", 504), ("ResumeLLMUpstreamError", 502), ("ResumeLLMResponseError", 502)],
)
def test_parse_maps_llm_errors_to_safe_http_responses(
    client, auth_headers, monkeypatch: pytest.MonkeyPatch, exception_name: str, status: int
) -> None:
    from app.resume_parser import llm

    error = getattr(llm, exception_name)()

    async def fail_parse(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr("app.routers.resume_parser.parse_resume_text", fail_parse)
    client.put(
        "/api/settings/llm",
        json={"base_url": "https://llm.example/v1", "model": "resume", "api_key": "user-key"},
        headers=auth_headers,
    )
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": ("resume.txt", b"private resume text")},
        headers=auth_headers,
    )
    assert response.status_code == status
    assert "private resume text" not in response.text
    assert "upstream" not in response.text


def test_parse_does_not_create_resume_row(client, auth_headers, session, monkeypatch):
    _stub_parser(monkeypatch)
    client.put(
        "/api/settings/llm",
        json={"base_url": "https://llm.example/v1", "model": "resume", "api_key": "user-key"},
        headers=auth_headers,
    )
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": ("resume.txt", b"resume text")},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert session.exec(select(Resume)).all() == []


def test_resolve_user_llm_config_merges_only_callers_encrypted_settings(session, monkeypatch):
    from app.llm.user_config import resolve_user_llm_config

    first = User(email="first@example.test", password_hash="hash")
    second = User(email="second@example.test", password_hash="hash")
    session.add(first)
    session.add(second)
    session.commit()
    session.refresh(first)
    session.refresh(second)
    session.add_all(
        [
            Setting(
                user_id=first.id,
                llm_config_enc=encrypt_str(json.dumps({"base_url": "", "model": "first-model", "api_key": "first-key"})),
            ),
            Setting(
                user_id=second.id,
                llm_config_enc=encrypt_str(json.dumps({"base_url": "https://second.example", "model": "second-model", "api_key": "second-key"})),
            ),
        ]
    )
    session.commit()
    monkeypatch.setattr(
        "app.llm.user_config.get_settings",
        lambda: type(
            "Settings",
            (),
            {"llm_base_url": "https://instance.example", "llm_model": "instance-model", "llm_api_key": "instance-key"},
        )(),
    )

    assert resolve_user_llm_config(session, first) == (
        "https://instance.example",
        "first-key",
        "first-model",
    )
    assert resolve_user_llm_config(session, second) == (
        "https://second.example",
        "second-key",
        "second-model",
    )


def test_upload_is_closed_after_parse_error(client, auth_headers, monkeypatch):
    closed: list[bool] = []
    original_close = StarletteUploadFile.close

    async def close_spy(upload: StarletteUploadFile) -> None:
        closed.append(True)
        await original_close(upload)

    monkeypatch.setattr(StarletteUploadFile, "close", close_spy)
    response = client.post(
        "/api/resume-parser/parse",
        files={"file": ("bad.exe", b"source text")},
        headers=auth_headers,
    )
    assert response.status_code == 415
    assert closed
