"""Concurrency guard for ``PATCH /api/resumes/{id}``.

``base_updated_at`` is an optimistic-concurrency token: the client echoes the
``updated_at`` it last saw. When the stored value has moved on, the PATCH must
fail with **409** and leave the document untouched instead of silently
overwriting someone else's edit.

SQLite stores naive UTC text, so the API serializes the raw ``Z`` form while an
older row (or a hand-written client) may hand back the bare naive form; both
must compare equal.
"""

from datetime import datetime, timezone


def _create(client, headers, name: str = "并发简历") -> dict:
    response = client.post("/api/resumes", json={"name": name}, headers=headers)
    assert response.status_code == 201
    return response.json()


def _get(client, headers, resume_id: int) -> dict:
    response = client.get(f"/api/resumes/{resume_id}", headers=headers)
    assert response.status_code == 200
    return response.json()


def _force_row(
    engine, resume_id: int, *, name: str, updated_at: datetime
) -> None:
    """Commit a write through another Session, as a second tab would."""
    from sqlalchemy import update
    from sqlmodel import Session

    from app.models import Resume

    with Session(engine) as other:
        other.execute(
            update(Resume)
            .where(Resume.id == resume_id)
            .values(name=name, updated_at=updated_at)
        )
        other.commit()


def test_concurrent_commit_between_read_and_patch_is_409(client, auth_headers, engine):
    """A token read before another tab's commit must not overwrite that commit."""
    rid = _create(client, auth_headers)["id"]
    stale = _get(client, auth_headers, rid)["updated_at"]

    _force_row(
        engine,
        rid,
        name="另一个标签页",
        updated_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
    )

    response = client.patch(
        f"/api/resumes/{rid}",
        json={
            "name": "过期覆盖",
            "data": {"summary": "过期内容"},
            "base_updated_at": stale,
        },
        headers=auth_headers,
    )
    assert response.status_code == 409

    got = _get(client, auth_headers, rid)
    assert got["name"] == "另一个标签页"
    assert got["data"]["summary"] == ""


def test_write_raced_after_the_handler_read_is_409(client, auth_headers, engine, monkeypatch):
    """The guard must hold inside the read→write window, not just before it.

    The patched loader hands the handler a stale in-memory row while another
    Session has already committed a newer one: a check-then-write implementation
    compares equal and overwrites (200), an atomic conditional UPDATE matches no
    row and refuses (409).
    """
    from app.routers import resumes as resumes_router

    rid = _create(client, auth_headers)["id"]
    stale = _get(client, auth_headers, rid)["updated_at"]
    original = resumes_router._get_owned_or_404

    def read_then_concurrent_commit(session, resume_id, user):
        resume = original(session, resume_id, user)
        _force_row(
            engine,
            resume_id,
            name="竞态写入",
            updated_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
        )
        return resume

    monkeypatch.setattr(
        resumes_router, "_get_owned_or_404", read_then_concurrent_commit
    )
    response = client.patch(
        f"/api/resumes/{rid}",
        json={
            "name": "过期覆盖",
            "data": {"summary": "过期内容"},
            "base_updated_at": stale,
        },
        headers=auth_headers,
    )
    monkeypatch.setattr(resumes_router, "_get_owned_or_404", original)

    assert response.status_code == 409
    got = _get(client, auth_headers, rid)
    assert got["name"] == "竞态写入"
    assert got["data"]["summary"] == ""
    assert got["updated_at"].startswith("2030-01-01T00:00:00")


def test_stale_base_updated_at_409(client, auth_headers):
    rid = client.post("/api/resumes", json={"name":"c"}, headers=auth_headers).json()["id"]
    old = client.get(f"/api/resumes/{rid}", headers=auth_headers).json()["updated_at"]
    client.patch(f"/api/resumes/{rid}", json={"name":"c2"}, headers=auth_headers)  # 让 updated_at 前进
    r = client.patch(f"/api/resumes/{rid}", json={"name":"c3","base_updated_at":old}, headers=auth_headers)
    assert r.status_code == 409


def test_current_base_updated_at_succeeds(client, auth_headers):
    body = _create(client, auth_headers)
    rid = body["id"]

    first = client.patch(
        f"/api/resumes/{rid}",
        json={"name": "第一次", "data": {"summary": "第一版"}},
        headers=auth_headers,
    )
    assert first.status_code == 200
    current = first.json()["updated_at"]
    assert current != body["updated_at"], "PATCH 必须让 updated_at 前进"
    assert _get(client, auth_headers, rid)["updated_at"] == current

    second = client.patch(
        f"/api/resumes/{rid}",
        json={
            "name": "第二次",
            "data": {"summary": "第二版"},
            "base_updated_at": current,
        },
        headers=auth_headers,
    )
    assert second.status_code == 200
    assert second.json()["name"] == "第二次"
    # 成功的响应又给出下一次自动保存要带的新令牌。
    assert second.json()["updated_at"] != current


def test_stale_patch_does_not_modify_data(client, auth_headers):
    body = _create(client, auth_headers)
    rid = body["id"]
    old = body["updated_at"]

    fresh = client.patch(
        f"/api/resumes/{rid}",
        json={"name": "保留我", "data": {"summary": "最新内容"}},
        headers=auth_headers,
    )
    assert fresh.status_code == 200
    current = fresh.json()["updated_at"]

    stale = client.patch(
        f"/api/resumes/{rid}",
        json={
            "name": "过期覆盖",
            "data": {"summary": "过期内容"},
            "base_updated_at": old,
        },
        headers=auth_headers,
    )
    assert stale.status_code == 409

    got = _get(client, auth_headers, rid)
    assert got["name"] == "保留我"
    assert got["data"]["summary"] == "最新内容"
    assert got["updated_at"] == current


def test_updated_at_stays_monotonic_with_a_frozen_clock(
    client, auth_headers, monkeypatch
):
    """The token must strictly advance even when ``now`` cannot."""
    from app.routers import resumes as resumes_router

    frozen = datetime(2030, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(resumes_router, "_now", lambda: frozen)

    rid = _create(client, auth_headers)["id"]
    tokens = [_get(client, auth_headers, rid)["updated_at"]]
    for index in range(3):
        token = client.patch(
            f"/api/resumes/{rid}",
            json={"name": f"n{index}", "base_updated_at": tokens[-1]},
            headers=auth_headers,
        ).json()["updated_at"]
        assert token not in tokens
        tokens.append(token)
    # 时钟冻结时仍以 1 微秒步进，令牌永不重复。
    assert len(set(tokens)) == 4


def test_missing_base_updated_at_still_succeeds(client, auth_headers):
    """Without a token the endpoint keeps the old, unconditional behaviour."""
    rid = _create(client, auth_headers)["id"]
    response = client.patch(
        f"/api/resumes/{rid}", json={"name": "无令牌"}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["name"] == "无令牌"


def test_base_updated_at_accepts_equivalent_iso_forms(client, auth_headers):
    """``...Z``, ``...+00:00`` and the bare naive SQLite form all match."""
    body = _create(client, auth_headers)
    rid = body["id"]
    current = body["updated_at"]
    assert current.endswith("Z"), "Pydantic 以 Z 序列化 UTC 时间"

    naive = client.patch(
        f"/api/resumes/{rid}",
        json={"name": "naive", "base_updated_at": current[:-1]},
        headers=auth_headers,
    )
    assert naive.status_code == 200

    offset = client.patch(
        f"/api/resumes/{rid}",
        json={
            "name": "offset",
            "base_updated_at": naive.json()["updated_at"].replace("Z", "+00:00"),
        },
        headers=auth_headers,
    )
    assert offset.status_code == 200


def test_malformed_base_updated_at_is_rejected_without_writing(client, auth_headers):
    """A token that cannot be parsed can never match, so it must 409 (not 500)."""
    body = _create(client, auth_headers)
    rid = body["id"]

    response = client.patch(
        f"/api/resumes/{rid}",
        json={"name": "坏的令牌", "base_updated_at": "not-a-timestamp"},
        headers=auth_headers,
    )
    assert response.status_code == 409
    assert _get(client, auth_headers, rid)["name"] == body["name"]
