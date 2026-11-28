#!/usr/bin/env python3
"""
build_index.py - merge the per-directory authors CSVs into one story index.

Reads every meta/authors_<dir>.csv (written by author_find.py and corrected by
hand), checks each one against <root>/<dir> on disk, and writes
<root>/story_index.csv with one row per story that exists:

    directory,filename,author,author_key,clean_words

`author` is kept exactly as written in the CSV. `author_key` groups spelling
variants of the same name ("C C", "CC", "Cc" -> "cc"; "west@ipo.net" ->
"west"), then applies meta/aliases.csv if it exists.

The per-directory CSVs are the source of truth. The index is fully generated
and overwritten on every run.

Usage:
    python3 build_index.py                     # prompts for the meta directory
    python3 build_index.py META_DIR [--root ROOT]
"""

import argparse
import csv
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from name_find import clean_path_input, is_hidden, normalize

# ---------------------------------------------------------------- settings ---

DEFAULT_META_DIR = "~/text/meta"
INDEX_NAME = "story_index.csv"
ALIASES_NAME = "aliases.csv"
SUGGESTIONS_NAME = "alias_suggestions.csv"
CSV_PATTERN = re.compile(r"^authors_(.+)\.csv$")
INDEX_COLUMNS = ["directory", "filename", "author", "author_key", "clean_words"]

UNKNOWN = "UNKNOWN"
# Raw author values meaning "no author" (compared after strip + casefold).
UNKNOWN_VALUES = {"", "unknown", "none", "n/a", "na", "?"}

# Shortest key that can be suggested as a prefix of another (avoids "a",
# "jo" matching hundreds of names).
MIN_PREFIX_LEN = 3

# How many multi-directory authors to list in the report.
MULTI_DIR_SHOWN = 30


# ----------------------------------------------------------------- colour ---

_COLOUR = sys.stdout.isatty() and "NO_COLOR" not in os.environ


def red(s: str) -> str:
    return f"\033[31m{s}\033[0m" if _COLOUR else s


def yellow(s: str) -> str:
    return f"\033[33m{s}\033[0m" if _COLOUR else s


def bold(s: str) -> str:
    return f"\033[1m{s}\033[0m" if _COLOUR else s


# ------------------------------------------------------------- author key ---

def base_key(raw: str) -> str:
    """Author key before aliases.

    'C C', 'CC', 'C.C.' -> 'cc'; 'west@ipo.net', '@west' -> 'west';
    'unknown', '' -> 'UNKNOWN'.
    """
    s = raw.strip()
    if s.casefold() in UNKNOWN_VALUES:
        return UNKNOWN
    s = s.lstrip("@")
    if "@" in s:
        s = s.split("@", 1)[0]
    return normalize(s) or UNKNOWN


def load_aliases(path: Path) -> dict:
    """base key of variant -> base key of canonical, with chains followed."""
    if not path.is_file():
        return {}
    rows = read_csv(path, required=["variant", "canonical"])
    direct = {}
    for line_no, row in rows:
        v, c = base_key(row["variant"]), base_key(row["canonical"])
        if UNKNOWN in (v, c):
            warn(f"{path.name} line {line_no}: blank or unknown name - ignored")
            continue
        if v == c:
            continue          # same key already, nothing to do
        if v in direct and direct[v] != c:
            sys.exit(f"{path.name} line {line_no}: '{row['variant']}' is given "
                     f"two different canonical names")
        direct[v] = c

    resolved = {}
    for v in direct:
        seen = [v]
        c = direct[v]
        while c in direct:
            if c in seen:
                sys.exit(f"{path.name}: alias loop: {' -> '.join(seen + [c])}")
            seen.append(c)
            c = direct[c]
        resolved[v] = c
    return resolved


def author_key(raw: str, aliases: dict) -> str:
    k = base_key(raw)
    return aliases.get(k, k)


# ------------------------------------------------------------------- input ---

WARNINGS = defaultdict(list)     # category -> messages
SKIPPED = Counter()              # things ignored on purpose (PDFs) -> count


def warn(msg: str, category: str = "other", colour=yellow):
    WARNINGS[category].append(msg)
    print("  " + colour(msg))


def read_csv(path: Path, required: list):
    """[(line_no, row dict)] from a UTF-8 CSV with a header. Exits on a
    decoding error or a missing column, since the file is then not usable."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        line = data[: e.start].count(b"\n") + 1
        sys.exit(f"{path}: not valid UTF-8 at line {line} ({e.reason})")

    reader = csv.DictReader(text.splitlines(keepends=True))
    columns = [c.strip() for c in (reader.fieldnames or [])]
    missing = [c for c in required if c not in columns]
    if missing:
        sys.exit(f"{path}: missing column(s) {', '.join(missing)} "
                 f"(found: {', '.join(columns) or 'nothing'})")
    reader.fieldnames = columns
    return [(reader.line_num, {k: (v or "").strip() for k, v in row.items() if k})
            for row in reader]


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def stories_on_disk(directory: Path) -> dict:
    """NFC relative path -> relative path as stored, for every story file
    (non-hidden .txt, recursive - the same rule as name_find.py)."""
    found = {}
    for p in directory.rglob("*.txt"):
        if p.is_file() and not is_hidden(p, directory):
            rel = str(p.relative_to(directory))
            found[nfc(rel)] = rel
    return found


# ---------------------------------------------------------------- building ---

def process_csv(csv_path: Path, dir_name: str, root: Path, aliases: dict):
    """Index rows for one authors CSV, with warnings for both disk checks."""
    directory = root / dir_name
    rows = read_csv(csv_path, required=["story", "author"])
    on_disk = stories_on_disk(directory)

    out = []
    seen = set()
    for line_no, row in rows:
        story = row["story"]
        if not story:
            warn(f"{csv_path.name} line {line_no}: empty story name - ignored",
                 "bad_row")
            continue
        if Path(story).suffix.lower() == ".pdf":
            SKIPPED["pdf_rows"] += 1     # originals of cleaned .txt stories
            continue
        key = nfc(story)
        if key in seen:
            warn(f"{csv_path.name} line {line_no}: {story} listed twice - "
                 f"kept the first", "duplicate")
            continue
        seen.add(key)
        if key not in on_disk:
            warn(f"{csv_path.name}: {story} NOT on disk (left out of index)",
                 "row_no_file")
            continue
        out.append({
            "directory": dir_name,
            "filename": on_disk[key],
            "author": row["author"],
            "author_key": author_key(row["author"], aliases),
            "clean_words": row.get("clean_words", ""),
        })

    for key in sorted(set(on_disk) - seen):
        warn(f"{dir_name}/{on_disk[key]} NOT in {csv_path.name}",
             "file_no_row", colour=red)
    return out


def write_csv_atomic(path: Path, columns: list, rows: list):
    """Write to a temporary file in the same directory, then rename, so a
    crash never leaves a half-written file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8-sig") as f:   # BOM for Excel
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def alias_suggestions(index: list) -> list:
    """Rows for alias_suggestions.csv: key pairs where one is a prefix of the
    other ('james' / 'jamessmith')."""
    counts = Counter(r["author_key"] for r in index if r["author_key"] != UNKNOWN)
    spellings = defaultdict(Counter)
    for r in index:
        spellings[r["author_key"]][r["author"]] += 1

    def display(k):
        return spellings[k].most_common(1)[0][0]

    keys = sorted(counts)
    out = []
    for i, short in enumerate(keys):
        if len(short) < MIN_PREFIX_LEN:
            continue
        for longer in keys[i + 1:]:     # sorted: all extensions follow directly
            if not longer.startswith(short):
                break
            out.append({
                "variant": display(short),
                "canonical": display(longer),
                "variant_stories": counts[short],
                "canonical_stories": counts[longer],
            })
    return out


# ------------------------------------------------------------------- main ---

def main():
    ap = argparse.ArgumentParser(description="Build story_index.csv from meta/authors_*.csv.")
    ap.add_argument("meta", nargs="?", help=f"directory holding the authors CSVs "
                                            f"(default {DEFAULT_META_DIR})")
    ap.add_argument("--root", help="root of the corpus (default: parent of META)")
    args = ap.parse_args()

    if args.meta:
        meta = clean_path_input(args.meta)
    else:
        raw = input(f"Meta directory [{DEFAULT_META_DIR}]: ").strip()
        meta = clean_path_input(raw or DEFAULT_META_DIR)
    meta = meta.resolve()
    if not meta.is_dir():
        sys.exit(f"Not a directory: {meta}")
    root = clean_path_input(args.root).resolve() if args.root else meta.parent
    if not root.is_dir():
        sys.exit(f"Not a directory: {root}")

    print(f"\nMeta: {meta}\nRoot: {root}\n")

    aliases = load_aliases(meta / ALIASES_NAME)
    if aliases:
        print(f"{len(aliases)} aliases loaded from {ALIASES_NAME}\n")

    # Which CSVs to read.
    csvs = {}        # dir name -> csv path
    for p in sorted(meta.glob("*.csv")):
        m = CSV_PATTERN.match(p.name)
        if m:
            csvs[m.group(1)] = p
        elif p.name not in (ALIASES_NAME, SUGGESTIONS_NAME):
            warn(f"{p.name}: not named authors_<dir>.csv - ignored", "other_csv")
    if not csvs:
        sys.exit(f"No authors_*.csv files in {meta}")

    index = []
    per_dir = {}
    for dir_name, csv_path in csvs.items():
        print(bold(f"{csv_path.name} -> {dir_name}/"))
        if not (root / dir_name).is_dir():
            warn(f"{csv_path.name}: directory {dir_name}/ does not exist - skipped",
                 "no_dir")
            continue
        rows = process_csv(csv_path, dir_name, root, aliases)
        per_dir[dir_name] = len(rows)
        index += rows

    # Story directories with no CSV. Directories with no .txt stories (e.g.
    # only PDF originals) are not story directories, so they are skipped.
    for d in sorted(root.iterdir()):
        if d.is_dir() and not d.name.startswith(".") and d.resolve() != meta \
                and d.name not in csvs:
            if stories_on_disk(d):
                warn(f"{d.name}/ has no authors_{d.name}.csv", "dir_no_csv", colour=red)
            else:
                SKIPPED["dirs_without_txt"] += 1

    index.sort(key=lambda r: (r["author_key"] == UNKNOWN, r["author_key"],
                              r["directory"], r["filename"]))
    index_path = root / INDEX_NAME
    write_csv_atomic(index_path, INDEX_COLUMNS, index)

    suggestions = alias_suggestions(index)
    write_csv_atomic(meta / SUGGESTIONS_NAME,
                     ["variant", "canonical", "variant_stories", "canonical_stories"],
                     suggestions)

    # ------------------------------------------------------------ report ---
    keys = Counter(r["author_key"] for r in index)
    unknown = keys.pop(UNKNOWN, 0)
    dirs_of = defaultdict(Counter)
    for r in index:
        if r["author_key"] != UNKNOWN:
            dirs_of[r["author_key"]][r["directory"]] += 1
    multi = sorted((k for k in dirs_of if len(dirs_of[k]) > 1),
                   key=lambda k: (-len(dirs_of[k]), -keys[k], k))

    print(bold("\nStories per directory"))
    for d, n in per_dir.items():
        print(f"  {d:<30} {n:>6}")
    print(f"  {'TOTAL':<30} {len(index):>6}")
    print(f"\n  Distinct authors:  {len(keys)}")
    print(f"  UNKNOWN stories:   {unknown}")

    print(bold(f"\nAuthors in more than one directory: {len(multi)}"))
    for k in multi[:MULTI_DIR_SHOWN]:
        where = ", ".join(f"{d} {n}" for d, n in sorted(dirs_of[k].items()))
        print(f"  {k:<30} {keys[k]:>4} stories  ({where})")
    if len(multi) > MULTI_DIR_SHOWN:
        print(f"  ... and {len(multi) - MULTI_DIR_SHOWN} more")

    print(f"\n{len(suggestions)} alias suggestions in {meta / SUGGESTIONS_NAME}")

    if SKIPPED:
        print(bold("\nIgnored"))
        if SKIPPED["pdf_rows"]:
            print(f"  {SKIPPED['pdf_rows']:>5}  CSV rows for PDF files")
        if SKIPPED["dirs_without_txt"]:
            print(f"  {SKIPPED['dirs_without_txt']:>5}  directories with no CSV and no .txt files")

    labels = {
        "file_no_row": ("files NOT in their CSV", red),
        "row_no_file": ("CSV rows with no file (left out)", yellow),
        "dir_no_csv": ("directories with no CSV", red),
        "no_dir": ("CSVs whose directory is missing", yellow),
        "duplicate": ("duplicate rows", yellow),
        "bad_row": ("empty rows", yellow),
        "other_csv": ("other CSVs ignored", yellow),
        "other": ("other warnings", yellow),
    }
    if WARNINGS:
        print(bold("\nWarnings"))
        for cat, (label, colour) in labels.items():
            msgs = WARNINGS.get(cat)
            if msgs:
                print(colour(f"  {len(msgs):>5}  {label}"))
                for m in msgs:
                    print(colour(f"         {m}"))
    else:
        print("\nNo warnings.")

    print(f"\nWrote {index_path} ({len(index)} stories)")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
