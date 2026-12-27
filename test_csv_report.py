import csv
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from csv_report import write_csv_report


HEADER = ["page_url", "h1", "first_paragraph", "outgoing_link_urls", "image_urls"]
URL = "https://example.invalid/"


class TestCsvReport(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.report = Path(directory, "report.csv")

    def read_rows(self):
        with self.report.open(newline="", encoding="utf-8") as file:
            return list(csv.reader(file, delimiter=",", strict=True))

    def test_round_trip_preserves_ordinary_values_and_row_semantics(self):
        paragraph = 'Intro, "quoted"; next\r\n=1+1\nlast line'
        heading = " \u00a0Café = guide"
        pages = {
            "first": {
                "url": URL,
                "h1": heading,
                "first_paragraph": paragraph,
                "outgoing_links": [f"{URL}link;part?q=a,b", f"{URL}next"],
                "image_urls": [f"{URL}one.png", f"{URL}two.png"],
            },
            "failed": None,
            "missing_fields": {"url": f"{URL}missing"},
            "empty_fields": {
                "url": f"{URL}empty",
                "h1": None,
                "first_paragraph": "",
                "outgoing_links": [],
                "image_urls": [],
            },
        }

        write_csv_report(pages, self.report)

        self.assertEqual(
            self.read_rows(),
            [
                HEADER,
                [
                    URL, heading, paragraph,
                    f"{URL}link;part?q=a,b;{URL}next", f"{URL}one.png;{URL}two.png",
                ],
                [f"{URL}missing", "", "", "", ""],
                [f"{URL}empty", "", "", "", ""],
            ],
        )

    def test_neutralizes_formula_prefixes_and_leading_controls(self):
        values = [
            "=1+1", "+1+1", "-5", "@1",
            "＝1+1", "＋1+1", "－5", "＠1",
            "   =1+1", "\u00a0\u3000＋1+1", "\ufeff\u200b-5", "\x00\x7f=1+1",
            "\tPlain text", " \rPlain text", "\nPlain text", "\u00a0\t=1+1",
        ]
        pages = {index: {"url": URL, "h1": value} for index, value in enumerate(values)}

        write_csv_report(pages, self.report)

        self.assertEqual(
            self.read_rows()[1:], [[URL, f"[text] {value}", "", "", ""] for value in values]
        )

    def test_neutralized_formula_like_cell_round_trips_with_csv_special_characters(self):
        paragraph = '=1+1, "quoted";\nsecond line'
        pages = {"page": {"url": URL, "first_paragraph": paragraph}}
        original = deepcopy(pages)

        write_csv_report(pages, self.report)

        self.assertEqual(self.read_rows(), [HEADER, [URL, "", f"[text] {paragraph}", "", ""]])
        self.assertEqual(pages, original)

    def test_checks_every_cell_after_joining_without_mutating_pages(self):
        pages = {
            "page": {
                "url": "=1+1",
                "h1": "+1+1",
                "first_paragraph": "-1+1",
                "outgoing_links": ["=2+2", f"{URL}next", "+3+3"],
                "image_urls": [" ＠1", f"{URL}image.png", "-2+2"],
            },
        }
        original = deepcopy(pages)

        write_csv_report(pages, self.report)

        self.assertEqual(
            self.read_rows(),
            [
                HEADER,
                [
                    "[text] =1+1", "[text] +1+1", "[text] -1+1",
                    f"[text] =2+2;{URL}next;+3+3", f"[text]  ＠1;{URL}image.png;-2+2",
                ],
            ],
        )
        self.assertEqual(pages, original)

    def test_raw_mode_matches_legacy_csv_bytes(self):
        pages = {
            "page": {
                "url": "=1+1",
                "h1": None,
                "first_paragraph": '\t=1+1, "Café";\r\nnote',
                "outgoing_links": ["=1+1", f"{URL}link"],
                "image_urls": ["＠1"],
            },
        }

        write_csv_report(pages, self.report, raw_csv=True)

        expected = (
            "page_url,h1,first_paragraph,outgoing_link_urls,image_urls\r\n"
            f'=1+1,,"\t=1+1, ""Café"";\r\nnote",=1+1;{URL}link,＠1\r\n'
        )
        self.assertEqual(self.report.read_bytes(), expected.encode("utf-8"))
