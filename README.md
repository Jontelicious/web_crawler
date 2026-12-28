# Web Crawler

![Illustrated vintage workstation with interconnected web pages in green and lavender](assets/social-preview.jpg)

**Discover. Traverse. Report.**

An asynchronous Python crawler for authorized, bounded web data collection. Extract headings, paragraphs, links and image URLs from HTML pages and export the results as CSV. Built to explore asynchronous networking, URL handling and defensive response processing.

[Quick start](#quick-start) · [Local demonstration](#local-demonstration) · [Crawl boundaries](#crawl-boundaries) · [CSV report](#csv-report) · [Tests](#tests)

The cover is illustrative artwork, not a screenshot of the running crawler.

## Quick start

Requires Python 3.13 or newer, Git and [uv](https://docs.astral.sh/uv/). From a terminal:

```sh
git clone https://github.com/Jontelicious/web_crawler.git
cd web_crawler
uv sync --locked
uv run --locked python main.py http://127.0.0.1:8000/ 4 25
```

The example assumes a local HTTP server is listening on port 8000. See the demonstration below to create one. Dependency installation may require internet access.

Replace the example URL with a site you are authorized to crawl. The last two arguments are positive integers: maximum concurrent requests and maximum distinct page attempts, including failed attempts.

## Local demonstration

In a separate terminal, create a small synthetic website and serve it on loopback only:

```sh
site=$(mktemp -d)
printf '<html><body><h1>Bastion Demo</h1><p>Synthetic security lab</p><a href="about.html">About</a></body></html>\n' > "$site/index.html"
printf '<html><body><h1>About</h1><p>=1+1</p></body></html>\n' > "$site/about.html"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$site"
```

In the repository terminal, run the crawler command from Quick start. Expect two successful pages and a `report.csv` file in the current directory if both requests succeed. Stop the local server with Ctrl+C when finished. The demonstration uses only generated local content.

### Example output

![Actual Web Crawler terminal output showing two successfully crawled local pages and CSV formula-injection mitigation](assets/demo-terminal.png)

This capture shows an actual run against a synthetic loopback website. Two pages were successfully crawled and exported to CSV. The formula-like paragraph `=1+1` was exported as `[text] =1+1`, demonstrating the default formula-injection mitigation.

## Crawl boundaries

- The crawler stays on the starting scheme, hostname and effective port.
- It follows up to five same-origin redirects per page attempt, with a 10-second timeout per request.
- Reservations use the request URL without its fragment and preserve the path and query. Failed page attempts count toward the page budget.
- HTML responses have separate 2 MiB limits before and after decoding. The crawler accepts identity encoding and single streams of gzip or zlib-wrapped deflate.
- Links and images use the first valid HTTP(S) document base URL, falling back to the response URL. External links can appear in the report without being fetched; images are reported as URLs, not downloaded as image assets.

These are application-level limits, not a complete network isolation or security boundary. Only crawl sites you own or have permission to crawl, and respect their access and rate restrictions. This is not a vulnerability scanner or a browser automation tool.

## CSV report

The crawler writes one row per successfully fetched HTML page to `report.csv` in the current directory, replacing any earlier report.

| Column | Contents |
| --- | --- |
| `page_url` | Final response URL |
| `h1` | First H1 heading, if present |
| `first_paragraph` | First paragraph within `main`, or the first paragraph in the document |
| `outgoing_link_urls` | Resolved links, separated by semicolons |
| `image_urls` | Resolved image URLs, separated by semicolons |

By default, the exporter adds the literal prefix `[text] ` (including the trailing
space) to cells that may be interpreted as formulas. It checks every data cell
after joining link and image lists. The check looks for `=`, `+`, `-`, `@`, or
their full-width forms `＝`, `＋`, `－`, `＠`, looking past leading whitespace
and Unicode control and format characters. A tab, carriage return, or line feed
in that leading run also triggers the prefix.

The prefix leaves the original content intact after it, but changes the exported
value, even for harmless text such as `-5`. Other values, the column layout, and
UTF-8 encoding stay the same. Standard CSV quoting preserves commas, quotes, and
line breaks within fields.

For consumers that need the original cell values, use `--raw-csv`:

```sh
uv run --locked python main.py http://127.0.0.1:8000/ 4 25 --raw-csv
```

Raw mode restores the previous export and warns on stderr because spreadsheets
may evaluate its cells as formulas.

When importing either export into a spreadsheet, select comma as the field
delimiter. Selecting semicolon or later splitting the joined link and image
fields can create cells that were not independently neutralized. The default
mitigation also depends on the importer retaining the prefix. Import settings
and later transformations can change how cells are interpreted. Treat either
export as untrusted data and use a text editor or import it without formula
evaluation.

## Implementation

| File | Responsibility |
| --- | --- |
| [`main.py`](main.py) | Command-line arguments, asynchronous entry point and report generation |
| [`crawl.py`](crawl.py) | URL handling, asynchronous crawling, redirect checks, HTML decoding and extraction |
| [`csv_report.py`](csv_report.py) | UTF-8 CSV output |
| [`pyproject.toml`](pyproject.toml) | Python and dependency metadata |
| [`uv.lock`](uv.lock) | Locked dependency resolution |

## Tests

Run the existing unit and loopback tests after syncing dependencies:

```sh
uv run --locked python -m unittest
```

The repository also has a [GitHub Actions test workflow](.github/workflows/tests.yml) configured to run the suite on pull requests and pushes to `main` using Python 3.13 and locked dependencies.

## Project status

A small learning and engineering project focused on bounded asynchronous web crawling. The implementation includes bounded asynchronous crawling, defensive response processing, CSV formula-injection mitigation and automated regression tests.

## Attribution and licensing

This project originated as a guided learning project from [Boot.dev](https://www.boot.dev/). I wrote most of the implementation while following the course. The repository may also contain course-provided code snippets, tests and supporting functions.

Subsequent development has focused on bounded asynchronous crawling, response-processing safeguards, CSV formula-injection mitigation and expanded regression coverage.

No repository-wide open-source license is granted. Third-party and course-provided material remains subject to its respective rights and terms.

Part of my [GitHub project collection](https://github.com/Jontelicious) and related to my interests in [cybersecurity and security verification](https://github.com/Jontelicious/cybersecurity-portfolio).
