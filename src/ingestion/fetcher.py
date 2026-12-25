import asyncio
import httpx
from bs4 import BeautifulSoup
from config import settings
from playwright.async_api import async_playwright, Page


BLOCKED_RESOURCE_TYPES = {"image", "stylesheet", "font", "media"}


class PageFetcher:
    def __init__(
        self,
        timeout: float = 15.0,
        min_text_chars: int = 150,
        enable_ui_expansion: bool = settings.enable_ui_expansion,
        user_agent: str = settings.bot_name,
    ) -> None:
        self.timeout = timeout
        self.min_text_chars = min_text_chars
        self.enable_ui_expansion = enable_ui_expansion
        self.user_agent = user_agent

    def _needs_js_render(self, html: str) -> bool:
        """Detects SPA shells and hybrid pages whose main body is JS-injected."""
        if not html or not html.strip():
            return True

        soup = BeautifulSoup(html, "html.parser")

        # 1. Check for empty SPA mount roots BEFORE stripping anything
        for root_id in ("root", "app", "__next", "__nuxt"):
            mount = soup.find(id=root_id)
            if mount is not None and len(mount.get_text(" ", strip=True)) < 50:
                return True

        # 2. Strip non-content tags AND layout chrome (nav/header/footer)
        for tag in soup(["script", "style", "noscript", "nav", "header", "footer"]):
            tag.decompose()

        # 3. Measure remaining main body text (ignore link count—navbars fool it)
        main_content = soup.find("main") or soup.find("article") or soup.body or soup
        text = main_content.get_text(" ", strip=True)

        return len(text) < self.min_text_chars

    async def _fetch_tier1_httpx(self, url: str) -> str | None:
        """Tier 1: Fast async HTTP GET via httpx."""
        headers = {"User-Agent": self.user_agent}
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=self.timeout, headers=headers
            ) as client:
                response = await client.get(url)
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if "text/html" not in content_type.lower():
                    return None
                return response.text
        except httpx.HTTPError:
            return None

    async def _expand_ui_elements(self, page: Page) -> None:
        """Tier 3 (Opt-in): Hover/click nav triggers that mount hidden SPA links."""
        try:
            # Hover common navigation menu items
            menu_items = await page.query_selector_all("nav button, nav a, [role='menuitem']")
            for item in menu_items[:10]:
                try:
                    await item.hover(timeout=500)
                    await asyncio.sleep(0.1)
                except Exception:
                    continue
        except Exception:
            pass

    async def _fetch_tier2_playwright(self, url: str) -> str | None:
        """Tier 2 (+ optional Tier 3): Render JS shell with Playwright."""
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(user_agent=self.user_agent)
            page = await context.new_page()

            # Block heavy non-text assets to save bandwidth and RAM
            async def _block_assets(route):
                if route.request.resource_type in BLOCKED_RESOURCE_TYPES:
                    await route.abort()
                else:
                    await route.continue_()

            await page.route("**/*", _block_assets)

            try:
                await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=int(self.timeout * 1000),
                )
                # Brief pause for client-side JS frameworks to hydrate DOM
                await asyncio.sleep(1.5)

                if self.enable_ui_expansion:
                    await self._expand_ui_elements(page)

                return await page.content()
            except Exception:
                return None
            finally:
                await browser.close()

    async def fetch(self, url: str) -> tuple[str | None, str]:
        """Returns (html_content, tier_used) where tier_used is 'httpx', 'playwright', 'playwright_expanded', or 'failed'."""
        html = await self._fetch_tier1_httpx(url)
        if html and not self._needs_js_render(html):
            return html, "httpx"

        rendered_html = await self._fetch_tier2_playwright(url)
        if rendered_html:
            tier = "playwright_expanded" if self.enable_ui_expansion else "playwright"
            return rendered_html, tier

        # If Playwright failed for any reason, fall back to whatever Tier 1 got
        if html:
            return html, "httpx"

        return None, "failed"