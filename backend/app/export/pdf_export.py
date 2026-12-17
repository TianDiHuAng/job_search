"""Render a URL to PDF bytes with Playwright's headless Chromium.

The Playwright import happens **inside** :func:`render_pdf` so that importing
this module (or the router that uses it) never requires the browser binaries to
be installed. A test that imports the router but never reaches a successful PDF
render therefore runs on a machine with no Playwright browser.
"""

from __future__ import annotations


def render_pdf(url: str) -> bytes:
    """Open ``url`` in headless Chromium and return its A4 PDF bytes.

    ``wait_until="networkidle"`` lets the public print page finish fetching the
    resume JSON and rendering the template before the PDF snapshot is taken.
    """
    # Lazy import: only a real PDF render needs a browser (and its binaries).
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(url, wait_until="networkidle")
            pdf = page.pdf(format="A4", print_background=True)
        finally:
            browser.close()
    return pdf
