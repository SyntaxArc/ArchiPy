"""Exercise the built documentation with Chromium and a local HTTP server."""

import logging
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import Page, expect, sync_playwright

logger = logging.getLogger(__name__)
SIDEBAR = ".md-sidebar--secondary"


class DocsHandler(SimpleHTTPRequestHandler):
    """Serve the build without printing every asset request."""

    def log_message(self, format: str, *args: object) -> None:
        logger.debug(format, *args)


def check_layout(page: Page) -> None:
    """Catch viewport overflow in tables, code, headings and navigation."""
    for width in (360, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        for path in (
            "/",
            "/api_reference/adapters/",
            "/getting-started/complete_user_example/",
            "/tutorials/production/",
        ):
            page.goto(path)
            expect(page.locator("article h1").first).to_be_visible()
            overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            if overflow > 1:
                raise AssertionError(f"{path} at {width}px overflows by {overflow}px")
    logger.info("Home, adapter matrix, code examples and operations guide fit all tested widths")


def check_navigation(page: Page) -> None:
    """Check deduplication, keyboard interaction, fragment navigation and touch controls."""
    page.goto("/api_reference/adapters/redis/")
    sidebar = page.locator(SIDEBAR)
    links = sidebar.locator("a:visible")
    expect(links).to_have_count(5)
    ports = sidebar.get_by_role("button", name="Subsections of Ports", exact=True)
    ports.press("Enter")
    expect(sidebar.get_by_role("link", name="RedisPort", exact=True)).to_be_visible()
    expect(sidebar.get_by_role("link", name="ports", exact=True)).to_have_count(0)
    ports.press("Space")
    expect(links).to_have_count(5)
    page.goto("/api_reference/adapters/redis/#archipy.adapters.redis.ports.RedisPort.publish")
    expect(sidebar.locator('a[href$=".RedisPort.publish"]')).to_be_visible()
    sidebar.get_by_role("button", name="Collapse all").click()
    expect(links).to_have_count(5)
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(color_scheme="dark")
    page.goto("/")
    page.get_by_role("button", name="Search documentation").click()
    search = page.get_by_role("combobox", name="Search")
    expect(search).to_be_visible()
    search.press("Escape")
    page.goto("/tutorials/adapters/redis/")
    sidebar.locator(".md-sidebar-button").click()
    sidebar.get_by_role("button", name="Subsections of Configuration", exact=True).click()
    expect(sidebar.get_by_role("link", name="Direct Configuration")).to_be_visible()
    logger.info("Desktop and mobile outline checks passed")


def main() -> None:
    """Use a disposable browser profile and a loopback-only server."""
    handler = partial(DocsHandler, directory="site")
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as playwright:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = playwright.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
            page = browser.new_page(base_url=f"http://127.0.0.1:{server.server_port}", reduced_motion="reduce")
            check_layout(page)
            page.goto("/api_reference/")
            page.get_by_role("button", name="Search documentation").click()
            page.get_by_role("combobox", name="Search").fill("RedisAdapter")
            expect(page.locator('[role="listbox"]').get_by_text("RedisAdapter", exact=False).first).to_be_visible(
                timeout=15000,
            )
            logger.info("Search found RedisAdapter")
            check_navigation(page)
            browser.close()
        finally:
            server.shutdown()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
