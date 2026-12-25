"""Checks on a built site folder. The build runs them and fails (so nothing deploys) on any problem.

- every page has a title, a meta description, exactly one H1 and a canonical URL
- no two indexable pages share a title or a description
- every internal link, stylesheet, script and image points at a file that exists
- every sitemap URL exists, and every indexable page is in the sitemap
- every absolute URL the site emits (canonical, og:url, og:image, twitter:image, JSON-LD,
  sitemap) starts with the configured base URL
"""

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit


@dataclass
class PageInfo:
    path: str                     # relative to the site root, with forward slashes
    title: str = ""
    description: str | None = None
    canonical: str | None = None
    h1_count: int = 0
    noindex: bool = False
    refs: list[str] = field(default_factory=list)       # href/src values
    abs_urls: list[str] = field(default_factory=list)   # og:url, og:image, twitter:image
    jsonld: list[str] = field(default_factory=list)


class _Parser(HTMLParser):
    def __init__(self, info: PageInfo):
        super().__init__(convert_charrefs=True)
        self.info = info
        self._in_title = False
        self._in_jsonld = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "h1":
            self.info.h1_count += 1
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name == "description":
                self.info.description = a.get("content") or ""
            elif name == "robots" and "noindex" in (a.get("content") or ""):
                self.info.noindex = True
            elif name in ("og:url", "og:image", "twitter:image"):
                self.info.abs_urls.append(a.get("content") or "")
        elif tag == "link":
            if a.get("rel") == "canonical":
                self.info.canonical = a.get("href")
            elif a.get("href"):
                self.info.refs.append(a["href"])
        elif tag == "script":
            if a.get("type") == "application/ld+json":
                self._in_jsonld = True
                self.info.jsonld.append("")
            elif a.get("src"):
                self.info.refs.append(a["src"])
        elif tag in ("a", "img", "source"):
            ref = a.get("href") if tag == "a" else a.get("src")
            if ref is not None:
                self.info.refs.append(ref)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script":
            self._in_jsonld = False

    def handle_data(self, data):
        if self._in_title:
            self.info.title += data
        elif self._in_jsonld:
            self.info.jsonld[-1] += data


def parse_page(root: Path, file: Path) -> PageInfo:
    info = PageInfo(path=file.relative_to(root).as_posix())
    _Parser(info).feed(file.read_text(encoding="utf-8"))
    info.title = " ".join(info.title.split())
    return info


def url_for(path: str) -> str:
    """Public path of a file: nyc/index.html -> nyc/, 404.html -> 404.html."""
    return path.removesuffix("index.html")


def _local_target(root: Path, base_url: str, page: PageInfo, ref: str) -> Path | None:
    """The file an internal reference points at, or None for external links."""
    if ref.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
        return None
    if ref.startswith("//"):
        return None
    if ref.startswith(("http://", "https://")):
        if not ref.startswith(base_url):
            return None
        rel = ref[len(base_url):]
    else:
        page_url = "https://site.invalid/" + url_for(page.path)
        full = urljoin(page_url, ref)
        if not full.startswith("https://site.invalid/"):
            return None
        rel = full[len("https://site.invalid/"):]
    rel = urlsplit(rel).path
    if rel == "" or rel.endswith("/"):
        rel += "index.html"
    return root / rel


def _jsonld_urls(obj) -> list[str]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("url", "item", "contentUrl") and isinstance(v, str):
                out.append(v)
            else:
                out += _jsonld_urls(v)
    elif isinstance(obj, list):
        for v in obj:
            out += _jsonld_urls(v)
    return out


def check_site(root: Path, base_url: str) -> list[str]:
    """Every problem found, as one line each. Empty list = the site is fine."""
    problems: list[str] = []
    pages = [parse_page(root, f) for f in sorted(root.rglob("*.html"))]
    indexable = [p for p in pages if not p.noindex]

    titles: dict[str, list[str]] = {}
    descriptions: dict[str, list[str]] = {}
    for p in pages:
        if not p.title:
            problems.append(f"{p.path}: missing <title>")
        if not p.description:
            problems.append(f"{p.path}: missing meta description")
        if p.h1_count != 1:
            problems.append(f"{p.path}: has {p.h1_count} <h1> elements, expected 1")
        if not p.canonical:
            problems.append(f"{p.path}: missing canonical URL")
        elif not p.noindex and p.canonical != base_url + url_for(p.path):
            problems.append(f"{p.path}: canonical {p.canonical} should be {base_url + url_for(p.path)}")
        if not p.noindex:
            titles.setdefault(p.title, []).append(p.path)
            if p.description:
                descriptions.setdefault(p.description, []).append(p.path)

        for url in [p.canonical or "", *p.abs_urls]:
            if url and not url.startswith(base_url):
                problems.append(f"{p.path}: URL {url} doesn't start with the base URL {base_url}")
        for block in p.jsonld:
            try:
                data = json.loads(block)
            except json.JSONDecodeError as err:
                problems.append(f"{p.path}: JSON-LD doesn't parse: {err}")
                continue
            for url in _jsonld_urls(data):
                if not url.startswith(base_url) and "github.com" not in url:
                    problems.append(f"{p.path}: JSON-LD URL {url} doesn't start with {base_url}")
                elif url.startswith(base_url):
                    target = _local_target(root, base_url, p, url)
                    if target and not target.exists():
                        problems.append(f"{p.path}: JSON-LD URL {url} has no file")

        for ref in p.refs:
            target = _local_target(root, base_url, p, ref)
            if target is not None and not target.exists():
                problems.append(f"{p.path}: broken link {ref}")

        for url in p.abs_urls:
            target = _local_target(root, base_url, p, url)
            if target is not None and not target.exists():
                problems.append(f"{p.path}: {url} has no file")

    for title, where in titles.items():
        if len(where) > 1:
            problems.append(f"duplicate title {title!r}: {', '.join(where[:5])}")
    for desc, where in descriptions.items():
        if len(where) > 1:
            problems.append(f"duplicate description {desc[:60]!r}…: {', '.join(where[:5])}")

    problems += check_sitemap(root, base_url, {url_for(p.path) for p in indexable})
    return problems


def check_sitemap(root: Path, base_url: str, indexable_urls: set[str]) -> list[str]:
    path = root / "sitemap.xml"
    if not path.exists():
        return ["sitemap.xml is missing"]
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    problems = []
    listed = set()
    try:
        root_el = ET.parse(path).getroot()
    except ET.ParseError as err:
        return [f"sitemap.xml doesn't parse: {err}"]
    for url_el in root_el.findall("s:url", ns):
        loc = url_el.findtext("s:loc", default="", namespaces=ns)
        lastmod = url_el.findtext("s:lastmod", default="", namespaces=ns)
        if not loc.startswith(base_url):
            problems.append(f"sitemap: {loc} doesn't start with the base URL {base_url}")
            continue
        rel = loc[len(base_url):]
        listed.add(rel)
        file = root / (rel + "index.html" if rel == "" or rel.endswith("/") else rel)
        if not file.exists():
            problems.append(f"sitemap: {loc} has no page")
        if not lastmod:
            problems.append(f"sitemap: {loc} has no lastmod")
    for missing in sorted(indexable_urls - listed):
        problems.append(f"sitemap: indexable page {missing or '(home)'} isn't listed")
    return problems
