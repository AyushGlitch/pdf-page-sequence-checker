import csv
import json
import re
from pathlib import Path

import fitz

import PySimpleGUI as sg


TOP_RATIO = 0.15
BOTTOM_RATIO = 0.15
CHECKPOINT_INTERVAL = 20

BASE_OUTPUT_DIR = Path("output")
BASE_OUTPUT_DIR.mkdir(exist_ok=True)


def save_json(data, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def extract_candidates(pdf_path, checkpoint_file):
    doc = fitz.open(pdf_path)

    extraction = {
        "pdf": str(pdf_path),
        "page_count": len(doc),
        "pages": []
    }

    total_pages = len(doc)

    for page_num, page in enumerate(doc, start=1):
        height = page.rect.height

        top_limit = height * TOP_RATIO
        bottom_limit = height * (1 - BOTTOM_RATIO)

        candidates = []

        for _, y0, _, y1, text, *_ in page.get_text("words"):
            text = text.strip()

            if not re.fullmatch(r"\d+", text):
                continue

            center_y = (y0 + y1) / 2

            if center_y <= top_limit or center_y >= bottom_limit:
                candidates.append({
                    "value": int(text),
                    "y": round(center_y, 2)
                })

        extraction["pages"].append({
            "pdf_page": page_num,
            "candidates": candidates
        })

        if page_num % CHECKPOINT_INTERVAL == 0:
            save_json(extraction, checkpoint_file)
            print(f"[Checkpoint] {page_num}/{total_pages}")

    save_json(extraction, checkpoint_file)

    return extraction


def transition_score(prev, curr):
    pv = prev["value"]
    cv = curr["value"]

    if pv is None and cv is None:
        return -5

    if pv is not None and cv is None:
        return -25

    if pv is None and cv is not None:
        return 25

    delta = cv - pv

    if delta == 1:
        score = 100
    elif delta == 0:
        score = -20
    else:
        score = -abs(delta)

    y_diff = abs(curr["y"] - prev["y"])

    if y_diff < 15:
        score += 20
    elif y_diff < 40:
        score += 5
    else:
        score -= 10

    return score


def detect_page_numbers(extraction):
    all_states = [
        [{"value": None, "y": None}, *page["candidates"]]
        for page in extraction["pages"]
    ]

    dp = [[0] * len(all_states[0])]
    parent = [[None] * len(all_states[0])]

    for page_idx in range(1, len(all_states)):
        prev_states = all_states[page_idx - 1]
        curr_states = all_states[page_idx]

        scores = []
        parents = []

        for curr in curr_states:
            best_score = float("-inf")
            best_parent = None

            for prev_idx, prev in enumerate(prev_states):
                score = (
                    dp[page_idx - 1][prev_idx]
                    + transition_score(prev, curr)
                )

                if score > best_score:
                    best_score = score
                    best_parent = prev_idx

            scores.append(best_score)
            parents.append(best_parent)

        dp.append(scores)
        parent.append(parents)

    current_idx = max(
        range(len(dp[-1])),
        key=lambda i: dp[-1][i]
    )

    sequence = []

    for page_idx in reversed(range(len(all_states))):
        state = all_states[page_idx][current_idx]

        sequence.append({
            "pdf_position": page_idx + 1,
            "page_number": state["value"],
            "y": state["y"]
        })

        current_idx = parent[page_idx][current_idx]

        if current_idx is None:
            break

    return list(reversed(sequence))


def find_breakpoints(sequence):
    events = []
    previous = None

    for row in sequence:
        current = row["page_number"]
        pos = row["pdf_position"]

        if current is None:
            events.append({
                "type": "NO_PAGE_NUMBER_PAGE",
                "pdf_position": pos,
                "previous": "",
                "current": "",
                "delta": "",
                "inspect_from": max(1, pos - 2),
                "inspect_to": pos + 2
            })
            continue

        if previous is None:
            previous = current
            continue

        delta = current - previous

        if delta == 0:
            events.append({
                "type": "DUPLICATE_PAGE_NUMBER",
                "pdf_position": pos,
                "previous": previous,
                "current": current,
                "delta": delta,
                "inspect_from": max(1, pos - 2),
                "inspect_to": pos + 2
            })

        elif delta != 1:
            events.append({
                "type": "NUMBERING_JUMP",
                "pdf_position": pos,
                "previous": previous,
                "current": current,
                "delta": delta,
                "inspect_from": max(1, pos - 2),
                "inspect_to": pos + 2
            })

        previous = current

    return events


def write_sequence_csv(sequence, output_dir):
    with open(
        output_dir / "page_number_sequence.csv",
        "w",
        newline="",
        encoding="utf-8"
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=["pdf_position", "page_number", "y"]
        )

        writer.writeheader()

        for row in sequence:
            writer.writerow(row)


def write_breakpoints_csv(events, events_csv_file):
    with open(
        events_csv_file,
        "w",
        newline="",
        encoding="utf-8"
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=[
                "type",
                "pdf_position",
                "previous",
                "current",
                "delta",
                "inspect_from",
                "inspect_to"
            ]
        )

        writer.writeheader()

        for event in events:
            writer.writerow(event)


def build_report(extraction, sequence, events, report_file):
    numbers = [
        row["page_number"]
        for row in sequence
        if row["page_number"] is not None
    ]

    report = {
        "pdf": extraction["pdf"],
        "page_count": extraction["page_count"],
        "detected_page_number_range": {
            "start": min(numbers) if numbers else None,
            "end": max(numbers) if numbers else None
        },
        "event_count": len(events),
        "events": events
    }

    save_json(report, report_file)

    return report


def analyze_pdf(pdf_path):
    pdf_path = Path(pdf_path)

    output_dir = BASE_OUTPUT_DIR / pdf_path.stem
    output_dir.mkdir(parents=True, exist_ok=True)

    checkpoint_file = output_dir / "extraction_checkpoint.json"
    events_csv_file = output_dir / "breakpoints.csv"
    report_file = output_dir / "final_report.json"

    extraction = extract_candidates(
        pdf_path,
        checkpoint_file
    )

    sequence = detect_page_numbers(extraction)

    write_sequence_csv(
        sequence,
        output_dir
    )

    events = find_breakpoints(sequence)

    write_breakpoints_csv(
        events,
        events_csv_file
    )

    report = build_report(
        extraction,
        sequence,
        events,
        report_file
    )

    return report, output_dir


def select_pdfs():
    layout = [
        [sg.Text("Select input type")],
        [
            sg.Button("Single PDF"),
            sg.Button("PDF Folder"),
            sg.Button("Exit")
        ]
    ]

    window = sg.Window(
        "PDF Analyzer",
        layout,
        finalize=True
    )

    event, values = window.read()
    window.close()

    if event == "Single PDF":
        pdf_file = sg.popup_get_file(
            "Select PDF",
            file_types=(("PDF Files", "*.pdf"),)
        )

        if pdf_file:
            return [Path(pdf_file)]

    elif event == "PDF Folder":
        folder = sg.popup_get_folder(
            "Select Folder"
        )

        if folder:
            return sorted(
                Path(folder).glob("*.pdf")
            )

    return []
    

if __name__ == "__main__":

    pdf_files = select_pdfs()

    if not pdf_files:
        print("No PDFs selected.")
        exit()

    print(f"\nFound {len(pdf_files)} PDF(s)\n")

    for pdf_file in pdf_files:

        print("\n" + "=" * 80)
        print(f"Processing: {pdf_file.name}")
        print("=" * 80)

        try:
            report, output_dir = analyze_pdf(pdf_file)

            rng = report["detected_page_number_range"]

            print(f"Pages: {report['page_count']}")
            print(
                f"Detected Numbering: "
                f"{rng['start']} → {rng['end']}"
            )
            print(
                f"Events Found: "
                f"{report['event_count']}"
            )
            print(
                f"Output Folder: "
                f"{output_dir}"
            )

        except Exception as e:
            print(
                f"Failed: {pdf_file.name}"
            )
            print(str(e))

    sg.popup(
        "Completed",
        f"Processed {len(pdf_files)} PDF(s)."
    )