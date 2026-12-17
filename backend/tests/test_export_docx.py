"""DOCX / Markdown / JSON export contract tests.

Covers the CJK/emoji round-trip that matters for this product, the degenerate
all-empty resume (must still yield a valid DOCX), and the JSON endpoint's
ownership/auth contract (200 for the owner, 404 for another user, 401 anonymous).
"""

import io

from docx import Document

from app.export.docx_export import build_docx
from app.export.markdown_export import to_markdown
from app.resume_schema import default_resume_data

_CJK_DATA = {
    "basics": {
        "name": "朱文宇 🚀",
        "headline": "AI 算法工程师",
        "email": "zhu@example.com",
        "phone": "13800000000",
        "location": "上海",
    },
    "summary": "中文摘要：五年算法经验。",
    "work": [
        {
            "name": "某公司",
            "position": "算法",
            "summary": "",
            "highlights": ["提升 20% 🙂"],
        }
    ],
    "education": [],
    "projects": [],
    "skills": [],
    "awards": [],
    "languages": [],
}


def _text(b: bytes) -> str:
    """Extract all paragraph text from DOCX bytes via python-docx."""
    return "\n".join(p.text for p in Document(io.BytesIO(b)).paragraphs)


def test_docx_contains_cjk_and_emoji():
    txt = _text(build_docx(_CJK_DATA))
    assert "朱文宇" in txt and "提升 20%" in txt
    # Emoji survive as ordinary text rather than crashing the writer.
    assert "🚀" in txt


def test_empty_resume_docx_ok():
    data = default_resume_data()
    assert build_docx(data)[:2] == b"PK"  # valid DOCX is a zip archive


def test_markdown_contains_cjk_and_highlights():
    md = to_markdown(_CJK_DATA)
    assert "朱文宇" in md
    assert "提升 20%" in md
    assert "## " in md  # sectioned document, not a bare blob


def test_export_json_endpoint_returns_stored_data(client, auth_headers):
    rid = client.post(
        "/api/resumes", json={"name": "导出用"}, headers=auth_headers
    ).json()["id"]
    client.patch(
        f"/api/resumes/{rid}",
        json={"data": {"basics": {"name": "朱文宇"}, "summary": "中文摘要"}},
        headers=auth_headers,
    )
    stored = client.get(f"/api/resumes/{rid}", headers=auth_headers).json()["data"]

    r = client.get(f"/api/export/resume/{rid}.json", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert "attachment" in r.headers["content-disposition"].lower()
    assert r.json() == stored


def test_export_json_cross_user_404_and_anonymous_401(
    client, auth_headers, other_auth_headers
):
    rid = client.post(
        "/api/resumes", json={"name": "私有"}, headers=auth_headers
    ).json()["id"]
    assert (
        client.get(
            f"/api/export/resume/{rid}.json", headers=other_auth_headers
        ).status_code
        == 404
    )
    assert client.get(f"/api/export/resume/{rid}.json").status_code == 401


def test_export_md_endpoint_returns_markdown(client, auth_headers):
    rid = client.post(
        "/api/resumes", json={"name": "MD"}, headers=auth_headers
    ).json()["id"]
    client.patch(
        f"/api/resumes/{rid}",
        json={"data": {"basics": {"name": "朱文宇"}}},
        headers=auth_headers,
    )
    r = client.get(f"/api/export/resume/{rid}.md", headers=auth_headers)
    assert r.status_code == 200
    assert "markdown" in r.headers["content-type"]
    assert "attachment" in r.headers["content-disposition"].lower()
    assert "朱文宇" in r.text
