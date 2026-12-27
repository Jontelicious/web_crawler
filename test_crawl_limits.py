import asyncio
import csv
import gzip
import subprocess
import sys
import tempfile
import unittest
import zlib
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aiohttp import web

from crawl import AsyncCrawler, crawl_site_async


class TestLimits(unittest.TestCase):
    def test_api_rejects_invalid_limits(self):
        for value in (0, -1, 1.5, True, "2"):
            for name in ("max_concurrency", "max_pages"):
                with self.subTest(value=value, name=name):
                    with self.assertRaisesRegex(ValueError, name):
                        AsyncCrawler("http://127.0.0.1/", **{name: value})

    def test_cli_rejects_invalid_limits_before_writing_a_report(self):
        script = Path(__file__).with_name("main.py").resolve()
        with tempfile.TemporaryDirectory() as directory:
            for limits in (("0", "1"), ("1", "-1"), ("1.5", "1"), ("1", "²")):
                with self.subTest(limits=limits):
                    result = subprocess.run(
                        [sys.executable, str(script), "http://127.0.0.1/", *limits],
                        cwd=directory,
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("must be a positive integer", result.stderr)
                    self.assertFalse(Path(directory, "report.csv").exists())

    def test_cli_requires_full_raw_csv_flag(self):
        script = Path(__file__).with_name("main.py").resolve()
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(script), "http://127.0.0.1/", "1", "1", "--raw"],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("unrecognized arguments: --raw", result.stderr)
            self.assertFalse(Path(directory, "report.csv").exists())

    def test_reservation_merges_hostname_default_port_and_fragment_aliases(self):
        crawler = AsyncCrawler("http://example.invalid/", max_pages=2)
        pending = deque()
        for url in (
            "http://example.invalid",
            "http://EXAMPLE.invalid:80/#first",
            "http://example.invalid/#second",
            "http://example.invalid/next",
        ):
            crawler.enqueue(url, pending)
        expected = ["http://example.invalid/", "http://example.invalid/next"]
        self.assertEqual(list(pending), expected)
        self.assertEqual(list(crawler.page_data), expected)


class TestLoopbackCrawler(unittest.IsolatedAsyncioTestCase):
    async def serve(self, handler):
        app = web.Application()
        app.router.add_get("/{path:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        return f"http://127.0.0.1:{runner.addresses[0][1]}"

    async def test_cli_exports_neutralized_csv_by_default_and_warns_in_raw_mode(self):
        async def handler(request):
            return web.Response(content_type="text/html", text="<h1>=1+1</h1><p>Local page</p>")

        url = f"{await self.serve(handler)}/"
        script = Path(__file__).with_name("main.py").resolve()
        for flags, heading in (([], "[text] =1+1"), (["--raw-csv"], "=1+1")):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as directory:
                result = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, str(script), url, "1", "1", *flags],
                    cwd=directory,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Found 1 total pages!", result.stdout)
                if flags:
                    self.assertIn("Warning: --raw-csv", result.stderr)
                    self.assertIn("as formulas", result.stderr)
                else:
                    self.assertEqual(result.stderr, "")
                with Path(directory, "report.csv").open(newline="", encoding="utf-8") as file:
                    self.assertEqual(
                        list(csv.DictReader(file)),
                        [{
                            "page_url": url,
                            "h1": heading,
                            "first_paragraph": "Local page",
                            "outgoing_link_urls": "",
                            "image_urls": "",
                        }],
                    )

    async def test_relative_urls_use_final_response_url(self):
        requests = []

        async def handler(request):
            requests.append(request.path_qs)
            if request.path == "/start":
                return web.Response(status=302, headers={"Location": "docs/intro/"})
            if request.path == "/docs/intro/":
                return web.Response(
                    content_type="text/html",
                    text='<a href="next#heading">Next</a><img src="../logo.png">',
                )
            text = '<a href="?page=2">Second page</a>' if not request.query else ""
            return web.Response(content_type="text/html", text=text)

        origin = await self.serve(handler)
        pages = await crawl_site_async(f"{origin}/start", 2, 3)
        self.assertEqual(
            requests, ["/start", "/docs/intro/", "/docs/intro/next", "/docs/intro/next?page=2"]
        )
        landing = next(iter(pages.values()))
        self.assertEqual(landing["url"], f"{origin}/docs/intro/")
        self.assertEqual(landing["outgoing_links"], [f"{origin}/docs/intro/next#heading"])
        self.assertEqual(landing["image_urls"], [f"{origin}/docs/logo.png"])

    async def test_relative_references_keep_encoded_response_path(self):
        requests = []
        start = "/books%2Ffiction/index.html"
        encoded = "/books%2Ffiction/next.html?view=%2F"
        literal = "/books/fiction/next.html?view=%2F"

        async def handler(request):
            requests.append(request.raw_path)
            text = ""
            if request.raw_path == start:
                text = (
                    '<a href="next.html?view=%2F#chapter">Encoded</a>'
                    f'<a href="{literal}">Literal</a>'
                    '<img src="covers//front.png">'
                )
            return web.Response(content_type="text/html", text=text)

        origin = await self.serve(handler)
        pages = await crawl_site_async(f"{origin}{start}", 2, 3)
        self.assertCountEqual(requests, [start, encoded, literal])
        self.assertEqual(list(pages), [f"{origin}{path}" for path in (start, encoded, literal)])
        self.assertEqual(
            pages[f"{origin}{start}"]["outgoing_links"],
            [f"{origin}{encoded}#chapter", f"{origin}{literal}"],
        )
        self.assertEqual(
            pages[f"{origin}{start}"]["image_urls"], [f"{origin}/books%2Ffiction/covers//front.png"]
        )

    async def test_relative_references_keep_encoded_document_base(self):
        requests = []
        start = "/shelves%2Fnew/chapter/index.html"
        target = "/shelves%2Fnew/catalog%2Ffiction/next.html/"

        async def handler(request):
            requests.append(request.raw_path)
            text = ""
            if request.raw_path == start:
                text = (
                    '<base href="../catalog%2Ffiction/index.html">'
                    '<a href="next.html/">Next</a><img src="front.png">'
                )
            return web.Response(content_type="text/html", text=text)

        origin = await self.serve(handler)
        pages = await crawl_site_async(f"{origin}{start}", 2, 2)
        self.assertEqual(requests, [start, target])
        self.assertEqual(pages[f"{origin}{start}"]["outgoing_links"], [f"{origin}{target}"])
        self.assertEqual(
            pages[f"{origin}{start}"]["image_urls"],
            [f"{origin}/shelves%2Fnew/catalog%2Ffiction/front.png"],
        )

    async def test_relative_redirect_keeps_encoded_request_path(self):
        requests = []
        start = "/books%2Ffiction/index.html"
        target = "/books%2Ffiction/next.html?view=%2F"

        async def handler(request):
            requests.append(request.raw_path)
            if request.raw_path == start:
                return web.Response(status=302, headers={"Location": "next.html?view=%2F#chapter"})
            return web.Response(content_type="text/html", text="<h1>Redirect target</h1>")

        origin = await self.serve(handler)
        pages = await crawl_site_async(f"{origin}{start}", 1, 1)
        self.assertEqual(requests, [start, target])
        self.assertEqual(list(pages), [f"{origin}{start}"])
        self.assertEqual(pages[f"{origin}{start}"]["url"], f"{origin}{target}")

    async def test_reservations_preserve_distinct_request_targets(self):
        requests = []
        targets = ["/page", "/page/", "/page?item=1", "/page?item=2", "/page?q=%2F", "/page?q=/"]

        async def handler(request):
            requests.append(request.raw_path)
            text = ""
            if request.path == "/":
                text = "".join(f'<a href="{link}">Page</a>' for link in targets)
                text += '<a href="/page?item=2#heading">Same page</a>'
            return web.Response(content_type="text/html", text=text)

        origin = await self.serve(handler)
        pages = await crawl_site_async(origin, 2, 8)
        self.assertCountEqual(requests, ["/", *targets])
        self.assertEqual(list(pages), [f"{origin}{path}" for path in ["/", *targets]])

    async def test_cross_origin_document_base_is_used_for_output_only(self):
        outside_requests = []

        async def outside(request):
            outside_requests.append(request.path)
            return web.Response(content_type="text/html")

        other_origin = await self.serve(outside)

        async def handler(request):
            if request.path == "/":
                return web.Response(
                    content_type="text/html",
                    text=(
                        f'<base href="{other_origin}/assets/"><a href="next">External</a>'
                        f'<img src="logo.png"><a href="{origin}/local">Local</a>'
                    ),
                )
            return web.Response(content_type="text/html", text="<h1>Local page</h1>")

        origin = await self.serve(handler)
        pages = await crawl_site_async(origin, 2, 3)
        self.assertEqual(outside_requests, [])
        self.assertEqual(list(pages), [f"{origin}/", f"{origin}/local"])
        self.assertEqual(pages[f"{origin}/"]["outgoing_links"][0], f"{other_origin}/assets/next")
        self.assertEqual(pages[f"{origin}/"]["image_urls"], [f"{other_origin}/assets/logo.png"])
        self.assertEqual(pages[f"{origin}/local"]["h1"], "Local page")

    async def test_cross_origin_links_and_redirects_are_not_requested(self):
        outside_requests = []

        async def outside(request):
            outside_requests.append(request.path)
            return web.Response(content_type="text/html")

        other_origin = await self.serve(outside)

        async def handler(request):
            if request.path == "/redirect":
                return web.Response(status=302, headers={"Location": other_origin})
            return web.Response(
                content_type="text/html",
                text=f'<a href="{other_origin}/link">External</a><a href="/redirect">Redirect</a>',
            )

        origin = await self.serve(handler)
        pages = await crawl_site_async(origin, 2, 3)
        self.assertEqual(outside_requests, [])
        self.assertEqual(list(pages.values())[1:], [None])
        self.assertEqual(next(iter(pages.values()))["outgoing_links"][0], f"{other_origin}/link")

    async def test_page_budget_counts_failed_attempts_and_bounds_concurrency(self):
        requests = []
        both_started = asyncio.Event()
        active = 0
        peak = 0

        async def handler(request):
            nonlocal active, peak
            requests.append(request.path)
            if request.path == "/":
                return web.Response(
                    content_type="text/html",
                    text=''.join(f'<a href="/{name}">Page</a>' for name in ("missing", "ok", "extra")),
                )
            active += 1
            peak = max(peak, active)
            if active == 2:
                both_started.set()
            try:
                await asyncio.wait_for(both_started.wait(), 2)
            finally:
                active -= 1
            status = 404 if request.path == "/missing" else 200
            return web.Response(status=status, content_type="text/html")

        origin = await self.serve(handler)
        pages = await crawl_site_async(origin, 2, 3)
        self.assertCountEqual(requests, ["/", "/missing", "/ok"])
        self.assertEqual(peak, 2)
        self.assertEqual(len(pages), 3)
        self.assertEqual(sum(page is not None for page in pages.values()), 2)

    async def test_redirect_loop_hits_hop_limit(self):
        requests = []

        async def handler(request):
            requests.append(request.path)
            return web.Response(status=302, headers={"Location": "/loop"})

        origin = await self.serve(handler)
        with patch("crawl.MAX_REDIRECTS", 2):
            pages = await crawl_site_async(origin, 1, 1)
        self.assertEqual(requests, ["/", "/loop", "/loop"])
        self.assertEqual(list(pages.values()), [None])

    async def test_oversized_html_is_skipped(self):
        async def handler(request):
            return web.Response(content_type="text/html", text="<h1>Oversized</h1>")

        origin = await self.serve(handler)
        with patch("crawl.MAX_HTML_BYTES", 8):
            pages = await crawl_site_async(origin, 1, 1)
        self.assertEqual(list(pages.values()), [None])

    async def serve_encoded(self, encoding, body):
        async def handler(request):
            return web.Response(
                content_type="text/html", headers={"Content-Encoding": encoding}, body=body
            )

        return await self.serve(handler)

    async def test_valid_gzip_and_deflate_at_decoded_budget(self):
        html = b"<h1>Compressed page</h1>"
        for encoding, compress in (("gzip", gzip.compress), ("deflate", zlib.compress)):
            with self.subTest(encoding=encoding):
                origin = await self.serve_encoded(encoding, compress(html))
                with patch("crawl.MAX_HTML_BYTES", len(html)):
                    pages = await crawl_site_async(origin, 1, 1)
                self.assertEqual(pages[f"{origin}/"]["h1"], "Compressed page")

    async def test_decompression_is_capped_before_expansion(self):
        body = gzip.compress(b"<h1>" + b"x" * 256 + b"</h1>")
        origin = await self.serve_encoded("gzip", body)
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        decompress = Mock(wraps=decoder.decompress)
        capped_decoder = SimpleNamespace(decompress=decompress, unused_data=b"")
        with patch("crawl.zlib.decompressobj", return_value=capped_decoder):
            with patch("crawl.MAX_HTML_BYTES", 32):
                pages = await crawl_site_async(origin, 1, 1)
        decompress.assert_called()
        for call in decompress.call_args_list:
            self.assertEqual(len(call.args), 2)
            self.assertGreater(call.args[1], 0)
            self.assertLessEqual(call.args[1], 33)
        self.assertEqual(list(pages.values()), [None])

    async def test_encoded_input_has_a_separate_budget(self):
        body = gzip.compress(b"<h1>Small page</h1>")
        origin = await self.serve_encoded("gzip", body)
        with patch("crawl.MAX_ENCODED_BYTES", len(body) - 1):
            pages = await crawl_site_async(origin, 1, 1)
        self.assertEqual(list(pages.values()), [None])

    async def test_invalid_compressed_streams_are_skipped(self):
        gzip_body = gzip.compress(b"<h1>Compressed page</h1>")
        for name, body in (
            ("malformed", b"not a gzip stream"),
            ("truncated", gzip_body[:-1]),
            ("trailing data", gzip_body + b"extra"),
        ):
            with self.subTest(name=name):
                origin = await self.serve_encoded("gzip", body)
                pages = await crawl_site_async(origin, 1, 1)
                self.assertEqual(list(pages.values()), [None])

    async def test_unsupported_content_encodings_are_skipped(self):
        for encoding in ("br", "gzip, deflate"):
            with self.subTest(encoding=encoding):
                origin = await self.serve_encoded(encoding, b"<h1>Unexpected</h1>")
                pages = await crawl_site_async(origin, 1, 1)
                self.assertEqual(list(pages.values()), [None])

    async def test_request_timeout_is_enforced(self):
        finished = asyncio.Event()

        async def handler(request):
            await finished.wait()
            return web.Response(content_type="text/html")

        origin = await self.serve(handler)
        try:
            with patch("crawl.REQUEST_TIMEOUT", 0.2):
                pages = await asyncio.wait_for(crawl_site_async(origin, 1, 1), 2)
        finally:
            finished.set()
        self.assertEqual(list(pages.values()), [None])


class TestTaskCleanup(unittest.IsolatedAsyncioTestCase):
    async def check_task_cleanup(self, child_fails):
        origin = "http://127.0.0.1/"
        crawler = AsyncCrawler(origin, max_concurrency=2, max_pages=3)
        both_started = asyncio.Event()
        started = []
        session_closed_during_cleanup = []

        async def get_html(url):
            if url == origin:
                return '<a href="/first">First</a><a href="/second">Second</a>', url
            started.append(url)
            if len(started) == 2:
                both_started.set()
            if child_fails and url.endswith("/first"):
                await both_started.wait()
                raise RuntimeError("unexpected child failure")
            try:
                await asyncio.Future()
            finally:
                await asyncio.sleep(0)
                session_closed_during_cleanup.append(crawler.session.closed)

        async def run():
            async with crawler:
                await crawler.crawl()

        with patch.object(crawler, "get_html", get_html):
            crawl_task = asyncio.create_task(run())
            try:
                await asyncio.wait_for(both_started.wait(), 2)
                if child_fails:
                    with self.assertRaises(ExceptionGroup) as error:
                        await asyncio.wait_for(crawl_task, 2)
                    self.assertEqual(len(error.exception.exceptions), 1)
                    self.assertIsInstance(error.exception.exceptions[0], RuntimeError)
                    self.assertEqual(str(error.exception.exceptions[0]), "unexpected child failure")
                else:
                    crawl_task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(crawl_task, 2)
            finally:
                if not crawl_task.done():
                    crawl_task.cancel()
                    await asyncio.gather(crawl_task, return_exceptions=True)

        self.assertTrue(crawler.session.closed)
        self.assertEqual(session_closed_during_cleanup, [False] if child_fails else [False, False])

    async def test_unexpected_child_failure_drains_sibling_before_session_close(self):
        await self.check_task_cleanup(child_fails=True)

    async def test_cancellation_drains_active_children_before_session_close(self):
        await self.check_task_cleanup(child_fails=False)
