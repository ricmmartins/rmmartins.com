"""Check unlisted PDF pages after a production Hugo build."""

import base64
from html.parser import HTMLParser
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
DOCUMENTS = {
    "anthropic": ("anthropic.pdf", "ricardo-martins-anthropic.pdf"),
}


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.robots = set()
        self.download = None
        self.pdf_data = ""
        self.in_pdf_data = False
        self.links = set()
        self.ids = set()
        self.headings = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.links.add(attrs["href"])
        if tag == "h3":
            self.headings += 1
        if tag == "meta" and attrs.get("name") == "robots":
            self.robots.update(attrs.get("content", "").replace(" ", "").split(","))
        if tag == "a" and attrs.get("id") == "download-pdf":
            self.download = attrs.get("download")
        if tag == "script" and attrs.get("id") == "pdf-data":
            self.in_pdf_data = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_pdf_data = False

    def handle_data(self, data):
        if self.in_pdf_data:
            self.pdf_data += data


def check():
    profile = PUBLIC / "nvidia" / "index.html"
    profile_parser = DocumentParser()
    profile_html = profile.read_text(encoding="utf-8")
    profile_parser.feed(profile_html)
    assert {"noindex", "nofollow", "nosnippet"} <= profile_parser.robots, profile
    assert {"download-pdf", "slide-1", "slide-9"} <= profile_parser.ids, profile
    assert profile_html.count('class="slide') == 9, profile
    embedded_profile = base64.b64decode(profile_parser.pdf_data.strip(), validate=True)
    assert embedded_profile.startswith(b"%PDF-"), profile
    assert len(embedded_profile) > 10000, profile
    assert {"https://rmmartins.com/projects", "https://github.com/ricmmartins/activitylog"} <= profile_parser.links, profile
    for private_name in ("interview-guide", "speaker-notes", "private-package", "PDF_EMBED_PENDING</script>"):
        assert private_name not in profile_html, private_name
    for slug in ("nvis", "nvida"):
        assert not (PUBLIC / slug).exists(), f"Retired page still published: {slug}"
        assert not (PUBLIC / f"{slug}.html").exists(), slug
    for filename in ("nvis.pdf", "ricardo-nvidia.pdf"):
        assert not (ROOT / "assets" / "documents" / filename).exists(), filename
    page_paths = {profile}
    for slug, (filename, download_name) in DOCUMENTS.items():
        page = PUBLIC / slug / "index.html"
        page_paths.add(page)
        parser = DocumentParser()
        html = page.read_text(encoding="utf-8")
        parser.feed(html)
        assert "open-pdf" not in html and "Open PDF" not in html, page
        assert {"download-pdf", "resume"} <= parser.ids, page
        assert {"noindex", "nofollow", "nosnippet"} <= parser.robots, page
        assert parser.download == download_name, page
        embedded = base64.b64decode(parser.pdf_data.strip(), validate=True)
        assert embedded == (ROOT / "assets" / "documents" / filename).read_bytes(), page
        if slug == "anthropic":
            assert "Ricardo Martins | About me and my projects" in html, page
            assert "Back to my introduction" in html, page
            for obsolete in ("Resume and projects", "Read my resume", "Back to resume"):
                assert obsolete not in html, page
            assert "project-context" in parser.ids, page
            assert parser.headings == 6, "Expected all six project descriptions"
            assert {
                "#project-context",
                "#resume",
                "https://rmmartins.com/projects",
                "https://decodifica.tech",
                "https://github.com/ricmmartins/azure-sre-agent-skills",
                "https://startupscalelanding.zone",
                "https://aksnewsletter.com",
                "https://azurefeed.news",
                "https://www.peerspect.app",
            } <= parser.links, "Missing project or navigation links"
        else:
            assert "project-context" not in parser.ids, page

    assert not list(PUBLIC.rglob("*.pdf")), "A standalone PDF was published"
    for name in ("sitemap.xml", "index.xml", "index.json", "robots.txt"):
        assert (PUBLIC / name).is_file(), f"Missing discovery surface: {name}"
    for path in PUBLIC.rglob("*"):
        if path.is_file() and path not in page_paths and path.suffix in {
            ".html", ".xml", ".json", ".txt"
        }:
            text = path.read_text(encoding="utf-8")
            for slug in (*DOCUMENTS, "nvidia"):
                assert not re.search(
                    rf"(?<![\w./:-])(?:https://rmmartins\.com)?/{re.escape(slug)}(?:/|[\"'<>\s?#]|$)",
                    text,
                ), f"Unlisted URL exposed in {path}"
    print("Unlisted PDF pages: embedded bytes, noindex, and discovery exclusions OK")


if __name__ == "__main__":
    check()
