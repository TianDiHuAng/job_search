"""Site-specific crawler adapters."""

from app.crawler.adapters.base import AdapterError, BrowserContext, SiteAdapter
from app.crawler.adapters.boss import BossZhipinAdapter
from app.crawler.adapters.leipin import LeipinAdapter
from app.crawler.adapters.shixiseng import ShixisengAdapter

__all__ = [
    "AdapterError",
    "BossZhipinAdapter",
    "BrowserContext",
    "LeipinAdapter",
    "ShixisengAdapter",
    "SiteAdapter",
]
