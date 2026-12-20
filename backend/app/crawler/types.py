"""Site-independent crawler domain values."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SiteId(str, Enum):
    BOSS = "boss"
    LEIPIN = "liepin"
    SHIXISENG = "shixiseng"


class LoginState(str, Enum):
    NEEDS_LOGIN = "needs_login"
    READY = "ready"
    EXPIRED = "expired"
    ERROR = "error"


@dataclass
class CrawlParams:
    keywords: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    max_pages: int = 1
    filters: dict[str, Any] = field(default_factory=dict)


@dataclass
class JobCard:
    external_id: str | None = None
    url: str = ""
    title: str = ""
    company: str = ""
    city: str | None = None
    salary_text: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class JobDetail:
    url: str = ""
    experience_text: str | None = None
    degree_text: str | None = None
    jd: str | None = None
    tags: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class JobRecord:
    external_id: str | None = None
    url: str = ""
    title: str = ""
    company: str = ""
    company_info: str | None = None
    city: str | None = None
    salary_text: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_unit: str | None = None
    experience_text: str | None = None
    exp_level: str | None = None
    degree_text: str | None = None
    degree_level: str | None = None
    tags: list[str] = field(default_factory=list)
    jd: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    source: str | None = None
    dedupe_hash: str | None = None


@dataclass
class SearchPage:
    jobs: list[JobCard] = field(default_factory=list)
    checkpoint: Checkpoint | None = None
    has_more: bool = False


@dataclass
class Checkpoint:
    page: int = 1
    cursor: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class LoginFlow:
    flow_id: str
    state: LoginState = LoginState.NEEDS_LOGIN
    url: str | None = None
    message: str | None = None
    site: str | None = None
