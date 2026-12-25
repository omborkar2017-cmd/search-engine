import hashlib
import re
from urllib.parse import urljoin, urlparse, urlunparse
from bs4 import BeautifulSoup
from models import ParsedPage

NOISE_TAGS = ("script", "style", "noscript", "svg", "iframe", "nav", "header", "footer", "aside")
BLOCK_TAGS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "br", "div", "section")
WHITESPACE_RE = re.compile(r"\s+")


class HTMLParser:
    def _normalize_url(self, base_url: str, href: str) -> str | None:
        """Resolves relative links and normalizes URLs while preserving SPA hash routes."""
        href = href.strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "data:")):
            return None

        resolved = urljoin(base_url, href)
        parsed = urlparse(resolved)

        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None

        # Preserve SPA hash routes like '#/portfolio', strip normal anchor jumps like '#top'
        fragment = parsed.fragment if parsed.fragment.startswith("/") else ""

        normalized = urlunparse((
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/") or "/",
            "",
            parsed.query,
            fragment,
        ))
        return normalized

    @staticmethod
    def _normalize_ws(match: re.Match) -> str:
        """Preserves paragraph/line breaks while collapsing horizontal whitespace."""
        s = match.group(0)
        newlines = s.count("\n")
        if newlines >= 2:
            return "\n\n"
        if newlines == 1:
            return "\n"
        return " "

    def _clean_text_preserve_paragraphs(self, raw_text: str) -> str:
        """Normalizes line endings and collapses whitespace while keeping paragraph breaks."""
        text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
        return WHITESPACE_RE.sub(self._normalize_ws, text).strip()

    def _compute_hash(self, text: str) -> str:
        """Returns a SHA-256 hex digest of fully whitespace-collapsed text for stability."""
        collapsed = WHITESPACE_RE.sub(" ", text).strip()
        return hashlib.sha256(collapsed.encode("utf-8")).hexdigest()

    def parse(self, url: str, html: str) -> ParsedPage:
        """Parses raw HTML into a clean ParsedPage with content_hash and discovered links."""
        soup = BeautifulSoup(html, "html.parser")

        # 1. Extract metadata BEFORE removing any tags
        title = ""
        if soup.title and soup.title.string:
            title = WHITESPACE_RE.sub(" ", soup.title.string).strip()

        meta_description = ""
        desc_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
        if desc_tag and desc_tag.get("content"):
            meta_description = WHITESPACE_RE.sub(" ", str(desc_tag["content"])).strip()

        # 2. Extract and normalize links BEFORE stripping nav/header/footer
        discovered_links: list[str] = []
        seen_links: set[str] = set()
        for a_tag in soup.find_all("a", href=True):
            norm = self._normalize_url(url, str(a_tag["href"]))
            if norm and norm != url.rstrip("/") and norm not in seen_links:
                seen_links.add(norm)
                discovered_links.append(norm)

        # 3. Strip noise/boilerplate tags
        for tag in soup(NOISE_TAGS):
            tag.decompose()

        # 4. Insert explicit breaks after block tags so inline tags stay intact
        main_node = soup.find("main") or soup.find("article") or soup.body or soup
        for block in main_node.find_all(BLOCK_TAGS):
            separator = "\n" if block.name in ("br", "li", "tr") else "\n\n"
            block.append(separator)

        raw_text = main_node.get_text()
        clean_text = self._clean_text_preserve_paragraphs(raw_text)

        # 5. Hash the whitespace-collapsed text (stable against layout/newline changes)
        content_hash = self._compute_hash(clean_text)

        return ParsedPage(
            url=url,
            title=title or url,
            meta_description=meta_description,
            clean_text=clean_text,
            content_hash=content_hash,
            outgoing_links=discovered_links,
        )


parser = HTMLParser()