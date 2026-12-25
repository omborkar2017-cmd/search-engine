from ingestion.parser import HTMLParser


def test_parse_extracts_metadata_and_strips_noise():
    parser = HTMLParser()
    html = """
    <html>
      <head>
        <title>  FastAPI Docs  </title>
        <meta name="description" content="Build APIs fast." />
        <script>console.log("ignore me")</script>
      </head>
      <body>
        <nav><a href="/about">About</a></nav>
        <main>
          <h1>Hello World</h1>
          <p>Async Python web framework.</p>
        </main>
        <footer>Copyright 2026</footer>
      </body>
    </html>
    """
    page = parser.parse("https://example.com/docs", html)
    assert page.title == "FastAPI Docs"
    assert page.meta_description == "Build APIs fast."
    assert "Hello World" in page.clean_text
    assert "Async Python web framework." in page.clean_text
    assert "ignore me" not in page.clean_text
    assert "Copyright 2026" not in page.clean_text
    # Links inside <nav> must still be discovered before stripping
    assert "https://example.com/about" in page.outgoing_links


def test_normalize_url_rules():
    parser = HTMLParser()
    html = """
    <html><body>
      <a href="/guide/install#top">Install</a>
      <a href="https://example.com/app/#/dashboard">SPA</a>
      <a href="mailto:test@example.com">Email</a>
      <a href="javascript:void(0)">JS</a>
      <a href="https://example.com/docs/">Self</a>
    </body></html>
    """
    page = parser.parse("https://example.com/docs", html)
    assert "https://example.com/guide/install" in page.outgoing_links
    assert "https://example.com/app#/dashboard" in page.outgoing_links
    assert not any(u.startswith("mailto:") for u in page.outgoing_links)
    assert not any(u.startswith("javascript:") for u in page.outgoing_links)
    assert "https://example.com/docs" not in page.outgoing_links


def test_content_hash_is_whitespace_stable():
    parser = HTMLParser()
    p1 = parser.parse("https://example.com/a", "<html><body><p>Hello   world</p></body></html>")
    p2 = parser.parse("https://example.com/a", "<html><body><p>Hello\n\nworld</p></body></html>")
    assert p1.content_hash == p2.content_hash