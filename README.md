# Web Crawler

An async Python crawler that extracts each page's first heading, first paragraph,
links and image URLs. It writes one row per successfully fetched HTML page to
`report.csv` in the current directory, replacing any earlier report.

Requires Python 3.13 or newer. From the project root, with [uv](https://docs.astral.sh/uv/)
available:

```sh
uv sync --locked
uv run --locked python main.py http://127.0.0.1:8000/ 4 25
```

Replace the example URL with a site you are authorized to crawl. The last two
arguments are positive integers: maximum concurrent requests and maximum
distinct page attempts, including failed attempts. The crawler stays on the
starting scheme, hostname and effective port. It follows up to five same-origin
redirects per page attempt, with a 10-second timeout per request. Reservations
use the request URL without its fragment and preserve the path and query.

HTML responses have separate 2 MiB limits before and after decoding. The crawler
accepts identity encoding and single streams of gzip or zlib-wrapped deflate.
Links and images use the first valid HTTP(S) document base URL, falling back to
the response URL. External links can appear in the report without being fetched.

Run the unit and loopback tests after syncing dependencies:

```sh
uv run --locked python -m unittest
```
