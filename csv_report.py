import csv
from unicodedata import category


def _neutralize_formula(value):
    if value is None:
        return value
    text = str(value)
    for char in text:
        if char in "=+-@＝＋－＠\t\r\n":
            return f"[text] {text}"
        if not (char.isspace() or category(char) in ("Cc", "Cf")):
            break
    return text


def write_csv_report(page_data, filename="report.csv", *, raw_csv=False):
    fieldnames = ["page_url", "h1", "first_paragraph", "outgoing_link_urls", "image_urls"]

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for page in page_data.values():
            if page is None:
                continue

            row = {
                "page_url": page["url"],
                "h1": page.get("h1", ""),
                "first_paragraph": page.get("first_paragraph", ""),
                "outgoing_link_urls": ";".join(page.get("outgoing_links", [])),
                "image_urls": ";".join(page.get("image_urls", []))
            }
            if not raw_csv:
                row = {name: _neutralize_formula(value) for name, value in row.items()}
            writer.writerow(row)
