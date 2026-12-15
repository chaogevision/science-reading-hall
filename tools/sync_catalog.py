"""Snapshot the public SJK science archive, then cache its article sources."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import json
import re
import ssl
from threading import Lock
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, HTTPSHandler
from zoneinfo import ZoneInfo

from lxml import etree, html


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "https://www.sciencejournalforkids.org/"
HOSTS = {"www.sciencejournalforkids.org", "sciencejournalforkids.org"}
CACHE = ROOT / "corpus/cache"
DATA = ROOT / "corpus/catalog.json"
DETAILS = ROOT / "corpus/sources.json"
SITEMAP = urljoin(ARCHIVE, "post-sitemap.xml")
ARTICLE = re.compile(r"^/articles/([a-z0-9-]+)/?$")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def official(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS or parts.username or parts.port:
        raise ValueError(f"URL is outside the public SJK site: {url}")
    return parts


class OfficialRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        official(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Snapshot:
    def __init__(self, offline):
        self.offline = offline
        self.lock = Lock()
        self.next_request = 0
        cert_file = Path("/etc/ssl/cert.pem")
        context = ssl.create_default_context(cafile=str(cert_file) if cert_file.is_file() else None)
        self.opener = build_opener(OfficialRedirects(), HTTPSHandler(context=context))

    def get(self, url, filename, max_bytes=26 * 1024 * 1024):
        official(url)
        if filename.is_file():
            raw = filename.read_bytes()
            if filename.suffix != ".pdf" or complete_pdf(raw):
                return raw
            if not self.offline:
                invalid = CACHE / "invalid-pdf" / filename.name
                invalid.parent.mkdir(parents=True, exist_ok=True)
                if not invalid.exists():
                    filename.replace(invalid)
        if self.offline:
            raise FileNotFoundError(filename)
        request = Request(url, headers={"User-Agent": "ScienceReadingRoom/1.0 (educational CC BY archive)"})
        for attempt in range(3):
            try:
                with self.lock:
                    time.sleep(max(0, self.next_request - time.monotonic()))
                    self.next_request = time.monotonic() + 0.32
                with self.opener.open(request, timeout=20) as response:
                    raw = response.read(max_bytes + 1)
                if not raw or len(raw) > max_bytes:
                    raise ValueError(f"Unexpected response size: {url}")
                if filename.suffix == ".pdf" and not complete_pdf(raw):
                    raise ValueError(f"Response is missing the end of its PDF: {url}")
                filename.parent.mkdir(parents=True, exist_ok=True)
                pending = filename.with_suffix(filename.suffix + ".part")
                pending.write_bytes(raw)
                pending.replace(filename)
                return raw
            except HTTPError as error:
                if error.code not in {429, 500, 502, 503, 504} or attempt == 2:
                    raise
                wait = error.headers.get("Retry-After", "")
                time.sleep(min(45, int(wait)) if wait.isdecimal() else 2 ** (attempt + 1))
            except (URLError, TimeoutError, ConnectionResetError):
                if attempt == 2:
                    raise
                time.sleep(2 ** (attempt + 1))


def complete_pdf(raw):
    return raw.startswith(b"%PDF-") and b"%%EOF" in raw[-1024:]


def save_json(path, value):
    pending = path.with_suffix(path.suffix + ".part")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def normalized(text):
    return " ".join(text.split())


def canonical_article(url):
    match = ARTICLE.fullmatch(official(url).path)
    if not match:
        raise ValueError(f"Unexpected article URL: {url}")
    slug = match.group(1)
    return slug, urljoin(ARCHIVE, f"articles/{slug}/")


def class_list(node, prefix):
    return [item.removeprefix(prefix) for item in node.get("class", "").split() if item.startswith(prefix)]


def detail_items(card):
    widgets = card.xpath('.//*[@data-widget_type="post-info.default"]')
    texts = [normalized(widget.text_content()) for widget in widgets]
    subtitle = next((text.lstrip("→ ") for text in texts if text.startswith("→")), "")
    date_label = next((text for text in texts if re.fullmatch(r"[A-Z][a-z]{2} \d{4}", text)), None)
    if date_label is None:
        raise ValueError(f"Archive card has no month and year: {texts}")
    keywords = [normalized(link.text_content()) for link in card.xpath('.//a[contains(@href,"/key-word/")]')]
    return subtitle, keywords, date_label


def parse_archive_page(document):
    for card in document.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " e-loop-item ")]'):
        links = card.xpath(".//h2/a[@href]")
        if len(links) != 1:
            raise ValueError(f"Unexpected card title: {normalized(card.text_content())[:90]}")
        link = links[0]
        slug, url = canonical_article(link.get("href"))
        subtitle, keywords, label = detail_items(card)
        month, year = label.split()
        image = next(iter(card.xpath('.//img/@src')), "")
        yield {
            "slug": slug,
            "url": url,
            "title": normalized(link.text_content()),
            "subtitle": subtitle,
            "month": f"{year}-{MONTHS.index(month) + 1:02d}",
            "topics": class_list(card, "category-"),
            "levels": class_list(card, "reading_level-"),
            "keywords": keywords,
            "regions": class_list(card, "location_of_research-"),
            "imageUrl": image,
        }


def archive_page(snapshot, number):
    url = ARCHIVE if number == 1 else urljoin(ARCHIVE, f"?sf_paged={number}")
    name = "front.html" if number == 1 else f"archive-{number}.html"
    return html.fromstring(snapshot.get(url, CACHE / name))


def sync_archive(snapshot):
    sitemap = etree.fromstring(snapshot.get(SITEMAP, CACHE / "post-sitemap.xml"))
    sitemap_urls = sitemap.xpath('//*[local-name()="url"]/*[local-name()="loc"]/text()')
    expected = {canonical_article(url)[0] for url in sitemap_urls if ARTICLE.fullmatch(official(url).path)}
    front = archive_page(snapshot, 1)
    pages = [int(query["sf_paged"][0]) for url in front.xpath('//a[contains(@href,"sf_paged=")]/@href')
             if (query := parse_qs(urlsplit(url).query)).get("sf_paged")]
    total_pages = max(pages, default=1)
    print(f"Official sources: {total_pages} archive pages, {len(expected)} article URLs in the sitemap", flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        documents = pool.map(lambda number: archive_page(snapshot, number), range(2, total_pages + 1))
        articles = list(parse_archive_page(front))
        for document in documents:
            page_articles = list(parse_archive_page(document))
            if not page_articles:
                raise ValueError("An archive page has no article cards")
            articles.extend(page_articles)
    counts = Counter(article["slug"] for article in articles)
    duplicate = sorted(slug for slug, count in counts.items() if count != 1)
    missing = sorted(expected.difference(counts))
    unexpected = sorted(set(counts).difference(expected))
    if duplicate or missing or unexpected:
        raise ValueError(f"Catalog discrepancy: duplicates={duplicate}, sitemap-only={missing}, archive-only={unexpected}")
    data = {
        "snapshotDay": datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat(),
        "archive": ARCHIVE,
        "sitemap": SITEMAP,
        "pages": total_pages,
        "articles": articles,
    }
    save_json(DATA, data)
    print(f"Archive and sitemap agree on {len(articles)} distinct articles", flush=True)
    return data


def get_pdfs(document, page_url):
    # The page's principal PDF appears in the article heading and the downloads popup.
    preferred = [anchor.get("href") for anchor in document.xpath('//a[@href]')
                 if normalized(anchor.text_content()).casefold() == "continue to article"]
    heading_pdfs = document.xpath('//h2/a[contains(translate(@href,"PDF","pdf"),".pdf")]/@href')
    iframe_pdfs = document.xpath('//iframe[contains(translate(@src,"PDF","pdf"),".pdf")]/@src')
    candidates = preferred + heading_pdfs + iframe_pdfs
    files = []
    for candidate in candidates:
        url = urljoin(page_url, candidate)
        parts = urlsplit(url)
        if parts.hostname not in HOSTS or not parts.path.lower().endswith(".pdf"):
            continue
        if parts.scheme == "http":
            url = urlunsplit(parts._replace(scheme="https"))
        filename = Path(parts.path).name.lower()
        if any(word in filename for word in ("teacher", "answer", "lesson_plan", "worksheet")):
            continue
        official(url)
        if url not in files:
            files.append(url)
    return files


def download_article(snapshot, article, download_pdf):
    slug = article["slug"]
    url = article["url"]
    raw = snapshot.get(url, CACHE / "articles" / f"{slug}.html")
    document = html.fromstring(raw)
    canonical = document.xpath('//*[@rel="canonical"]/@href')
    if canonical and canonical_article(canonical[0])[0] != slug:
        raise ValueError(f"Canonical URL differs for {slug}: {canonical[0]}")
    pdfs = get_pdfs(document, url)
    links = document.xpath('//a[starts-with(normalize-space(.),"Original academic paper")]/@href')
    result = {
        "slug": slug,
        "pdfUrl": pdfs[0] if pdfs else None,
        "otherPdfLinks": pdfs[1:],
        "researchUrl": links[0] if links else None,
        "localPdf": None,
    }
    if download_pdf and pdfs:
        filename = CACHE / "pdf" / f"{slug}.pdf"
        try:
            snapshot.get(pdfs[0], filename)
            result["localPdf"] = filename.relative_to(ROOT).as_posix()
        except (ValueError, URLError, TimeoutError, FileNotFoundError) as error:
            result["pdfError"] = str(error)
    return result


def sync_details(snapshot, articles, download_pdf):
    results = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        work = {pool.submit(download_article, snapshot, article, download_pdf): article["slug"]
                for article in articles}
        for index, task in enumerate(as_completed(work), 1):
            slug = work[task]
            try:
                results[slug] = task.result()
            except (ValueError, URLError, TimeoutError, FileNotFoundError) as error:
                results[slug] = {"slug": slug, "error": str(error)}
            if index % 25 == 0 or index == len(articles):
                save_json(DETAILS, results)
                print(f"Article sources processed: {index}/{len(articles)}", flush=True)
    failures = sum("error" in value for value in results.values())
    pdfs = sum(bool(value.get("localPdf")) for value in results.values())
    print(f"Article pages: {len(articles) - failures}/{len(articles)}; cached PDFs: {pdfs}/{len(articles)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="use only cached public files")
    parser.add_argument("--details", action="store_true", help="also cache article source pages")
    parser.add_argument("--pdfs", action="store_true", help="also cache each primary article PDF")
    args = parser.parse_args()
    snapshot = Snapshot(args.offline)
    data = sync_archive(snapshot)
    if args.details or args.pdfs:
        sync_details(snapshot, data["articles"], args.pdfs)


if __name__ == "__main__":
    main()
