import asyncio
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
import httpx
from config import settings


class RobotsGuard:
    """Fetches, caches, and enforces robots.txt rules and per-domain crawl delays."""

    def __init__(
        self,
        user_agent: str = settings.bot_name,
        default_delay: float = settings.default_crawl_delay,
        timeout: float = 5.0,
    ) -> None:
        self.user_agent = user_agent
        self.default_delay = default_delay
        self.timeout = timeout
        self._parsers: dict[str, RobotFileParser | None] = {}
        self._crawl_delays: dict[str, float] = {}
        self._last_fetch_time: dict[str, float] = {}
        self._domain_locks: dict[str, asyncio.Lock] = {}

    async def _get_parser(self, origin: str) -> RobotFileParser | None:
        """Fetches and caches robots.txt for an origin (scheme://netloc) once per run."""
        if origin in self._parsers:
            return self._parsers[origin]

        robots_url = f"{origin}/robots.txt"
        rfp = RobotFileParser()
        rfp.set_url(robots_url)

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                headers={"User-Agent": self.user_agent},
            ) as client:
                resp = await client.get(robots_url)

            if resp.status_code == 200:
                rfp.parse(resp.text.splitlines())
                self._parsers[origin] = rfp
                delay = rfp.crawl_delay(self.user_agent) or rfp.crawl_delay("*")
                self._crawl_delays[origin] = (
                    max(float(delay), self.default_delay) if delay else self.default_delay
                )
            elif resp.status_code in (404, 410):
                # No robots.txt published -> allowed by default
                self._parsers[origin] = None
                self._crawl_delays[origin] = self.default_delay
            else:
                # 401/403/5xx -> fail closed (disallow) to stay polite
                rfp.parse(["User-agent: *", "Disallow: /"])
                self._parsers[origin] = rfp
                self._crawl_delays[origin] = self.default_delay

        except Exception:
            # Network/timeout error -> fail closed
            rfp.parse(["User-agent: *", "Disallow: /"])
            self._parsers[origin] = rfp
            self._crawl_delays[origin] = self.default_delay

        return self._parsers[origin]

    async def can_fetch(self, url: str) -> bool:
        """Returns True if robots.txt permits fetching this URL."""
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return False

        origin = f"{parsed.scheme}://{parsed.netloc}"
        rfp = await self._get_parser(origin)
        if rfp is None:
            return True
        return rfp.can_fetch(self.user_agent, url)

    async def wait_for_turn(self, url: str) -> None:
        """Sleeps only if needed to respect Crawl-delay / default_delay for this domain."""
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        lock = self._domain_locks.setdefault(origin, asyncio.Lock())

        async with lock:
            delay = self._crawl_delays.get(origin, self.default_delay)
            last_time = self._last_fetch_time.get(origin, 0.0)
            elapsed = time.monotonic() - last_time
            if elapsed < delay:
                await asyncio.sleep(delay - elapsed)

            self._last_fetch_time[origin] = time.monotonic()