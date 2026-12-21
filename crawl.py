import asyncio
import zlib
from collections import deque
from urllib.parse import quote

import aiohttp
from bs4 import BeautifulSoup
from yarl import URL


REQUEST_TIMEOUT = 10
MAX_REDIRECTS = 5
MAX_ENCODED_BYTES = 2 * 1024 * 1024
MAX_HTML_BYTES = 2 * 1024 * 1024
COMPRESSION_WINDOWS = {"gzip": 16 + zlib.MAX_WBITS, "deflate": zlib.MAX_WBITS}


def normalize_url(url):
    origin = URL(url).origin()
    # Keep existing escapes in the request target, including in the query.
    target = quote(URL(url, encoded=True).raw_path_qs, safe="!$&'()*+,;=:/?@%")
    return f"{origin}{target}"


def http_origin(url):
    try:
        parsed = URL(url)
        if (
            parsed.scheme in ("http", "https")
            and parsed.raw_host
            and not any(char.isspace() or char == "\\" for char in parsed.raw_host)
            and parsed.raw_user is None
            and parsed.raw_password is None
            and parsed.port
        ):
            return parsed.scheme, parsed.raw_host, parsed.port
    except (TypeError, ValueError):
        pass
    return None


def resolve_url(base, reference):
    path = reference.raw_path
    if path and not path.startswith("/") and reference.scheme in ("", base.scheme):
        # Merge raw paths before yarl.join() can split the decoded base path.
        directory = base.raw_path.rpartition("/")[0]
        reference = reference.with_path(
            f"{directory}/{path}", encoded=True, keep_query=True, keep_fragment=True
        )
    return base.join(reference)


def get_h1_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    h1_tag = soup.find("h1")
    if h1_tag:
        return h1_tag.get_text()
    return None


def get_first_paragraph_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    p_tag = None
    main = soup.find("main")
    if main:
        p_tag = main.find("p")

    if p_tag is None:
        p_tag = soup.find("p")

    return p_tag.get_text() if p_tag else ""


def get_resolved_urls(html, base_url, tag, attribute):
    soup = BeautifulSoup(html, "html.parser")
    base = URL(base_url, encoded=True)
    for element in soup.find_all("base", href=True):
        try:
            reference = URL(element["href"], encoded=True)
            if reference.scheme and not reference.raw_host:
                continue
            candidate = resolve_url(base, reference)
            if http_origin(str(candidate)) is not None:
                base = candidate
                break
        except ValueError:
            continue

    urls = []
    for element in soup.find_all(tag, attrs={attribute: True}):
        try:
            urls.append(str(resolve_url(base, URL(element[attribute], encoded=True))))
        except ValueError:
            continue
    return urls


def get_urls_from_html(html, base_url):
    return get_resolved_urls(html, base_url, "a", "href")


def get_images_from_html(html, base_url):
    return get_resolved_urls(html, base_url, "img", "src")


def extract_page_data(html, page_url):
    return {
        "url": page_url,
        "h1": get_h1_from_html(html),
        "first_paragraph": get_first_paragraph_from_html(html),
        "outgoing_links": get_urls_from_html(html, page_url),
        "image_urls": get_images_from_html(html, page_url),
    }


async def read_html_body(response):
    encoding = ",".join(response.headers.getall("Content-Encoding", ["identity"])).strip().lower()
    if encoding != "identity" and encoding not in COMPRESSION_WINDOWS:
        raise ValueError("Unsupported Content-Encoding")

    decoder = None if encoding == "identity" else zlib.decompressobj(COMPRESSION_WINDOWS[encoding])
    encoded_bytes = 0
    body = bytearray()
    async for chunk in response.content.iter_chunked(64 * 1024):
        encoded_bytes += len(chunk)
        if encoded_bytes > MAX_ENCODED_BYTES:
            raise ValueError("Encoded HTML body too large")
        remaining = MAX_HTML_BYTES - len(body)
        if decoder is not None:
            # One extra byte detects overflow without allocating the rest of the expansion.
            chunk = decoder.decompress(chunk, remaining + 1)
            if decoder.unused_data:
                raise ValueError("Unexpected data after compressed HTML")
        if len(chunk) > remaining:
            raise ValueError("HTML body too large")
        body.extend(chunk)
    if decoder is not None and not decoder.eof:
        raise ValueError("Incomplete compressed HTML")
    return body


class AsyncCrawler:
    def __init__(self, base_url, max_concurrency=1, max_pages=100):
        for name, value in (("max_concurrency", max_concurrency), ("max_pages", max_pages)):
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self.origin = http_origin(base_url)
        if self.origin is None:
            raise ValueError("website must be an absolute HTTP(S) URL without credentials")
        self.base_url = base_url
        self.page_data = {}
        self.max_concurrency = max_concurrency
        self.max_pages = max_pages
        self.session = None

    async def __aenter__(self):
        self.session = aiohttp.ClientSession(
            headers={"User-Agent": "BootCrawler/1.0", "Accept-Encoding": "gzip, deflate"},
            timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            auto_decompress=False,
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.session.close()

    def enqueue(self, url, pending):
        if len(self.page_data) >= self.max_pages or http_origin(url) != self.origin:
            return
        url = normalize_url(url)
        if url not in self.page_data:
            self.page_data[url] = None
            pending.append(url)

    async def get_html(self, url):
        try:
            for hop in range(MAX_REDIRECTS + 1):
                async with self.session.get(URL(url, encoded=True), allow_redirects=False) as response:
                    final_url = str(response.url)
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.headers.get("Location")
                        if not location or hop == MAX_REDIRECTS:
                            print(f"Error: Missing redirect target or redirect limit reached for {url}")
                            return None
                        target = str(resolve_url(response.url, URL(location, encoded=True)))
                        if http_origin(target) != self.origin:
                            print(f"Error: Redirect leaves the starting origin for {final_url}")
                            return None
                        url = normalize_url(target)
                        continue

                    if not 200 <= response.status < 300:
                        print(f"Error: HTTP {response.status} for {url}")
                        return None

                    if response.content_type != "text/html":
                        print(f"Error: Non-HTML content {response.content_type} for {url}")
                        return None

                    try:
                        body = await read_html_body(response)
                    except ValueError as error:
                        print(f"Error: {error} for {url}")
                        return None
                    except zlib.error:
                        print(f"Error: Malformed compressed HTML for {url}")
                        return None
                    html = body.decode(response.charset or "utf-8", errors="replace")
                    return html, final_url
        except (aiohttp.ClientError, TimeoutError, ValueError, LookupError) as error:
            print(f"Error fetching {url}: {type(error).__name__}")

    async def crawl(self):
        pending = deque()
        self.enqueue(self.base_url, pending)
        while pending:
            batch = [pending.popleft() for _ in range(min(len(pending), self.max_concurrency))]
            async with asyncio.TaskGroup() as group:
                tasks = {}
                for url in batch:
                    print(f"Crawling {url}")
                    tasks[url] = group.create_task(self.get_html(url))
            for url, task in tasks.items():
                result = task.result()
                if result is None:
                    continue
                html, final_url = result
                page = extract_page_data(html, final_url)
                self.page_data[url] = page
                for link in page["outgoing_links"]:
                    self.enqueue(link, pending)
        return self.page_data


async def crawl_site_async(base_url, max_concurrency, max_pages=100):
    async with AsyncCrawler(base_url, max_concurrency, max_pages=max_pages) as crawler:
        page_data = await crawler.crawl()
        return page_data
