"""Resume CRUD contract tests, including per-user isolation (404, not 403/200)."""

from app.resume_schema import ResumeData, default_resume_data


def test_crud_resume(client, auth_headers):
    r = client.post("/api/resumes", json={"name": "我的简历"}, headers=auth_headers)
    assert r.status_code == 201
    body = r.json()
    rid = body["id"]
    assert body["name"] == "我的简历"
    assert body["template_id"] == "ats-single"
    assert body["data"]["basics"]["name"] == ""

    got = client.get(f"/api/resumes/{rid}", headers=auth_headers)
    assert got.status_code == 200
    assert got.json()["name"] == "我的简历"

    assert client.delete(f"/api/resumes/{rid}", headers=auth_headers).status_code == 204
    assert client.get(f"/api/resumes/{rid}", headers=auth_headers).status_code == 404


def test_list_resumes_returns_only_own(client, auth_headers, other_auth_headers):
    client.post("/api/resumes", json={"name": "A1"}, headers=auth_headers)
    client.post("/api/resumes", json={"name": "B1"}, headers=other_auth_headers)
    mine = client.get("/api/resumes", headers=auth_headers).json()
    assert [item["name"] for item in mine] == ["A1"]


def test_patch_resume_updates_fields(client, auth_headers):
    rid = client.post("/api/resumes", json={"name": "旧"}, headers=auth_headers).json()["id"]
    r = client.patch(
        f"/api/resumes/{rid}",
        json={"name": "新", "template_id": "modern-two", "data": {"summary": "hi"}},
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "新"
    assert body["template_id"] == "modern-two"
    assert body["data"]["summary"] == "hi"
    # Data is normalized against the JSON Resume baseline: omitted keys survive.
    assert "basics" in body["data"]


def test_cross_user_get_is_404(client, auth_headers, other_auth_headers):
    rid = client.post("/api/resumes", json={"name": "A"}, headers=auth_headers).json()["id"]
    assert client.get(f"/api/resumes/{rid}", headers=other_auth_headers).status_code == 404


def test_cross_user_patch_and_delete_are_404(client, auth_headers, other_auth_headers):
    rid = client.post("/api/resumes", json={"name": "A"}, headers=auth_headers).json()["id"]
    assert (
        client.patch(
            f"/api/resumes/{rid}", json={"name": "x"}, headers=other_auth_headers
        ).status_code
        == 404
    )
    assert client.delete(f"/api/resumes/{rid}", headers=other_auth_headers).status_code == 404


def test_resumes_require_auth(client):
    assert client.get("/api/resumes").status_code == 401


def test_templates_endpoint(client, auth_headers):
    items = client.get("/api/templates", headers=auth_headers).json()
    ids = {item["id"] for item in items}
    assert ids == {"ats-single", "modern-two"}
    assert all({"id", "name", "kind"} <= set(item) for item in items)


def test_default_data_has_jsonresume_keys():
    data = default_resume_data()
    assert set(["basics", "work", "education", "projects", "skills"]).issubset(data.keys())
    assert data["basics"] == {
        "name": "",
        "headline": "",
        "email": "",
        "phone": "",
        "location": "",
    }
    assert data["summary"] == ""
    assert data["work"] == []


def test_resume_data_model_mirrors_baseline():
    dumped = ResumeData().model_dump()
    assert set(dumped.keys()) == set(default_resume_data().keys())
