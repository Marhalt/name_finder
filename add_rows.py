#!/usr/bin/env python3
"""
add_rows.py - add a row for every story in a folder to an authors CSV, all
with the same author.

For a folder of stories by one author (e.g. /text/misc/fantasia), this
appends one row per .txt file to the theme directory's CSV
(meta/authors_misc.csv), named relative to the theme directory
("fantasia/chapter1.txt"), as build_index.py expects. Files that already
have a row are skipped, so it is safe to run again. clean_words is filled in.

The theme directory comes from the CSV name: <root>/meta/authors_misc.csv
-> <root>/misc. The folder must be that directory or inside it.

Usage:
    python3 add_rows.py                         # prompts for everything
    python3 add_rows.py FOLDER AUTHORS.csv "Author Name"
"""

import csv
import sys
import unicodedata
from pathlib import Path

from build_index import CSV_PATTERN, read_csv
from name_find import ask_for_dir, clean_path_input, is_hidden, word_count


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def ask_for_file(prompt: str) -> Path:
    while True:
        p = clean_path_input(input(prompt))
        if p.is_file():
            return p.resolve()
        print(f"  Not a file: {p}  - try again.")


def main():
    args = sys.argv[1:]
    folder = clean_path_input(args[0]).resolve() if len(args) > 0 else ask_for_dir("Folder of stories: ")
    csv_path = clean_path_input(args[1]).resolve() if len(args) > 1 else ask_for_file("Authors CSV:       ")
    author = args[2].strip() if len(args) > 2 else input("Author:            ").strip()

    if not folder.is_dir():
        sys.exit(f"Not a directory: {folder}")
    if not csv_path.is_file():
        sys.exit(f"Not a file: {csv_path}")
    if not author:
        sys.exit("No author given.")

    m = CSV_PATTERN.match(csv_path.name)
    if not m:
        sys.exit(f"{csv_path.name} is not named authors_<dir>.csv")
    theme = (csv_path.parent.parent / m.group(1)).resolve()
    if not theme.is_dir():
        sys.exit(f"{csv_path.name} belongs to {theme}, which does not exist")
    if folder != theme and theme not in folder.parents:
        sys.exit(f"{folder} is not inside {theme}, which {csv_path.name} covers")

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        columns = next(csv.reader(f), [])
    rows = read_csv(csv_path, required=["story", "author"])
    existing = {nfc(r["story"]) for _, r in rows}

    files = sorted(p for p in folder.rglob("*.txt")
                   if p.is_file() and not is_hidden(p, theme))
    new = [p for p in files if nfc(str(p.relative_to(theme))) not in existing]

    print(f"\n{len(files)} .txt files in {folder}")
    print(f"  {len(files) - len(new)} already in {csv_path.name}")
    print(f"  {len(new)} to add with author: {author}")
    if not new:
        return
    for p in new[:5]:
        print(f"    {p.relative_to(theme)}")
    if len(new) > 5:
        print(f"    ... and {len(new) - 5} more")

    if input(f"\nAppend {len(new)} rows to {csv_path.name}? [y/N] ").strip().lower() != "y":
        sys.exit("Nothing changed.")

    # Make sure the last existing line ends with a newline before appending.
    data = csv_path.read_bytes()
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        if data and not data.endswith(b"\n"):
            f.write("\r\n")
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        for p in new:
            wc = word_count(p)
            writer.writerow({
                "story": str(p.relative_to(theme)),
                "author": author,
                "clean_words": "" if wc is None else wc,
            })

    print(f"Added {len(new)} rows to {csv_path}. Rerun build_index.py to update the index.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled. Nothing changed.")
