import argparse
import asyncio
import sys

from crawl import crawl_site_async
from csv_report import write_csv_report


def positive_int(text):
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


async def main_async():
    parser = argparse.ArgumentParser(
        description="Crawl HTML pages on one HTTP(S) origin.", allow_abbrev=False
    )
    parser.add_argument("website")
    parser.add_argument("max_concurrency", type=positive_int)
    parser.add_argument("max_pages", type=positive_int)
    parser.add_argument(
        "--raw-csv",
        action="store_true",
        help="export unmodified CSV values; spreadsheets may interpret them as formulas",
    )
    args = parser.parse_args()

    try:
        page_data = await crawl_site_async(args.website, args.max_concurrency, args.max_pages)
    except ValueError as error:
        parser.error(str(error))

    pages = [data for data in page_data.values() if data is not None]
    for data in pages:
        print(f"URL: {data['url']}")
        print(f"H1: {data['h1']}")

    print(f"Found {len(pages)} total pages!")
    if args.raw_csv:
        print(
            "Warning: --raw-csv disables formula neutralization. "
            "Spreadsheets may interpret untrusted cells as formulas.",
            file=sys.stderr,
        )
    write_csv_report(page_data, raw_csv=args.raw_csv)
    print("Report written to report.csv")


if __name__ == "__main__":
    asyncio.run(main_async())
