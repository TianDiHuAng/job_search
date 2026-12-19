"""Site-specific crawler adapters."""

from app.crawler.adapters.base import AdapterError, BrowserContext, SiteAdapter
from app.crawler.adapters.boss import BossZhipinAdapter

__all__ = ["AdapterError", "BossZhipinAdapter", "BrowserContext", "SiteAdapter"]
