import fitz
import re
import json
from collections import defaultdict

TOP_RATIO = 0.15
BOTTOM_RATIO = 0.15

POSITION_TOLERANCE = 30


def extract_candidates(pdf_path):
    doc = fitz.open(pdf_path)

    pages = []

    for pdf_page_num, page in enumerate(doc, start=1):

        page_height = page.rect.height

        top_limit = page_height * TOP_RATIO
        bottom_limit = page_height * (1 - BOTTOM_RATIO)

        candidates = []

        words = page.get_text("words")

        for word in words:
            x0, y0, x1, y1, text, *_ = word

            if not re.fullmatch(r"\d+", text):
                continue

            center_y = (y0 + y1) / 2

            if center_y <= top_limit:
                region = "TOP"
            elif center_y >= bottom_limit:
                region = "BOTTOM"
            else:
                continue

            candidates.append({
                "value": int(text),
                "region": region,
                "x": round(x0, 1),
                "y": round(y0, 1)
            })

        pages.append({
            "pdf_page": pdf_page_num,
            "candidates": candidates
        })

    return pages


def create_position_key(candidate):
    return (
        candidate["region"],
        round(candidate["x"] / POSITION_TOLERANCE)
    )


def find_best_sequence(pages):

    groups = defaultdict(dict)

    for page in pages:
        page_num = page["pdf_page"]

        for c in page["candidates"]:
            key = create_position_key(c)

            groups[key][page_num] = c["value"]

    best_score = -1
    best_group = None
    best_values = None

    for key, values_by_page in groups.items():

        pages_sorted = sorted(values_by_page.keys())

        if len(pages_sorted) < 3:
            continue

        score = 0

        previous_value = None

        for page_num in pages_sorted:

            current = values_by_page[page_num]

            if previous_value is not None:

                if current == previous_value + 1:
                    score += 3

                elif current == previous_value:
                    score -= 1

                else:
                    score -= abs(current - previous_value)

            previous_value = current

        score += len(pages_sorted)

        if score > best_score:
            best_score = score
            best_group = key
            best_values = values_by_page

    return best_group, best_values


def validate_sequence(values_by_page):

    pages_sorted = sorted(values_by_page.keys())

    missing = []
    duplicates = []
    out_of_order = []

    previous = None

    for pdf_page in pages_sorted:

        current = values_by_page[pdf_page]

        if previous is not None:

            expected = previous + 1

            if current == previous:
                duplicates.append({
                    "pdf_page": pdf_page,
                    "value": current
                })

            elif current < previous:
                out_of_order.append({
                    "pdf_page": pdf_page,
                    "previous": previous,
                    "current": current
                })

            elif current > expected:

                for m in range(expected, current):
                    missing.append(m)

        previous = current

    return {
        "is_sequential":
            len(missing) == 0 and
            len(duplicates) == 0 and
            len(out_of_order) == 0,

        "missing_pages": missing,
        "duplicate_pages": duplicates,
        "out_of_order_pages": out_of_order
    }


def analyze_pdf(pdf_path):

    pages = extract_candidates(pdf_path)

    group, values_by_page = find_best_sequence(pages)

    if values_by_page is None:
        raise Exception(
            "Could not identify a page numbering sequence."
        )

    validation = validate_sequence(values_by_page)

    detected_values = [
        values_by_page[p]
        for p in sorted(values_by_page.keys())
    ]

    result = {
        "pdf": pdf_path,
        "detected_page_number_sequence": {
            "region": group[0],
            "position_bucket": group[1],
            "first_page_number": detected_values[0],
            "last_page_number": detected_values[-1],
            "pages_detected": len(detected_values)
        },
        "validation": validation,
        "pages": pages
    }

    return result


if __name__ == "__main__":

    pdf_file = "document.pdf"

    result = analyze_pdf(pdf_file)

    print(
        json.dumps(
            result,
            indent=2
        )
    )

    with open(
        "page_sequence_report.json",
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            result,
            f,
            indent=2
        )

    print("\nReport written to page_sequence_report.json")