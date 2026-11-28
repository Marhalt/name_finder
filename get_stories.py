#!/usr/bin/env python3
"""
get_stories.py - copy every story by one author into a folder of its own.

Reads story_index.csv (written by build_index.py), finds the author you type
(exact and close matches), lets you choose which of the matching names to
include, and copies their stories into one flat output folder, named
<directory>_<filename> (misc/story1.txt -> misc_story1.txt,
misc/fantasia/ch1.txt -> misc_fantasia_ch1.txt). A _list.txt in the output folder records what was searched for,
chosen, copied and skipped.

Files are always copied, never moved. The corpus is not changed.

Usage:
    python3 get_stories.py                              # prompts for everything
    python3 get_stories.py [INDEX.csv] [AUTHOR] [OUT_DIR]
"""

import csv
import difflib
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from build_index import INDEX_NAME, UNKNOWN, base_key, bold
from name_find import clean_path_input

# ---------------------------------------------------------------- settings ---

DEFAULT_INDEX = f"~/text/{INDEX_NAME}"
DEFAULT_OUT_PARENT = "~/author_stories"   # each search gets <this>/<author>
FUZZY_CUTOFF = 0.75                       # 0-1, higher = stricter
MAX_CANDIDATES = 15
MIN_SUBSTRING = 3      # "smith" finds "jamessmith"; shorter queries don't
LIST_FILE = "_list.txt"


# ------------------------------------------------------------------- index ---

def load_index(path: Path):
    """key -> list of rows, plus key -> Counter of raw spellings."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    by_key = defaultdict(list)
    spellings = defaultdict(Counter)
    for r in rows:
        by_key[r["author_key"]].append(r)
        spellings[r["author_key"]][r["author"]] += 1
    return by_key, spellings


def find_candidates(query: str, by_key: dict, spellings: dict):
    """[(key, score)] best first. Score 1.0 = exact."""
    q = base_key(query)
    if q == UNKNOWN:
        return [(UNKNOWN, 1.0)] if UNKNOWN in by_key else []

    scores = {}
    for key in by_key:
        if key == UNKNOWN:
            continue
        # Exact: the key, or any raw spelling (catches names an alias renamed).
        if key == q or any(base_key(s) == q for s in spellings[key]):
            scores[key] = 1.0
        elif len(q) >= MIN_SUBSTRING and q in key:
            scores[key] = 0.9
    for key in difflib.get_close_matches(q, [k for k in by_key if k != UNKNOWN],
                                         n=MAX_CANDIDATES, cutoff=FUZZY_CUTOFF):
        ratio = difflib.SequenceMatcher(None, q, key).ratio()
        scores[key] = max(scores.get(key, 0), min(ratio, 0.89))

    return sorted(scores.items(), key=lambda kv: (-kv[1], -len(by_key[kv[0]]), kv[0]))[:MAX_CANDIDATES]


def parse_choice(text: str, n: int):
    """'1', '1,3', '2-4', 'a' -> sorted list of 0-based indexes, or None."""
    text = text.strip().lower()
    if text in ("a", "all"):
        return list(range(n))
    chosen = set()
    for part in re.split(r"[,\s]+", text):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            return None
        lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
        if not (1 <= lo <= hi <= n):
            return None
        chosen.update(range(lo - 1, hi))
    return sorted(chosen) or None


def flat_name(rel: Path, used: set) -> str:
    """misc/story1.txt -> misc_story1.txt; misc/fantasia/ch1.txt ->
    misc_fantasia_ch1.txt. If that name was already given out in this run
    (possible since theme names contain underscores), add _2, _3, ..."""
    name = "_".join(rel.parts)
    stem, suffix = Path(name).stem, Path(name).suffix
    n = 1
    while name.casefold() in used:   # casefold: macOS names ignore case
        n += 1
        name = f"{stem}_{n}{suffix}"
    used.add(name.casefold())
    return name


def safe_folder_name(name: str) -> str:
    name = re.sub(r"[^\w\s.\-]", "", name).strip(" .")
    return re.sub(r"\s+", " ", name) or "author"


# -------------------------------------------------------------------- main ---

def main():
    args = sys.argv[1:]

    # Index.
    if args:
        index_path = clean_path_input(args[0])
    else:
        raw = input(f"Story index [{DEFAULT_INDEX}]: ").strip()
        index_path = clean_path_input(raw or DEFAULT_INDEX)
    index_path = index_path.resolve()
    if not index_path.is_file():
        sys.exit(f"No index at {index_path}\nRun build_index.py first.")
    root = index_path.parent
    by_key, spellings = load_index(index_path)
    print(f"{sum(len(v) for v in by_key.values())} stories, {len(by_key)} authors\n")

    # Author.
    query = args[1] if len(args) > 1 else ""
    while True:
        if not query:
            query = input("Author: ").strip()
            if not query:
                sys.exit("No author given.")
        candidates = find_candidates(query, by_key, spellings)
        if candidates:
            break
        print(f"  No author like '{query}'. Try another spelling.")
        query = ""

    print(bold(f"\nMatches for '{query}':"))
    for i, (key, score) in enumerate(candidates, 1):
        rows = by_key[key]
        names = ", ".join(s for s, _ in spellings[key].most_common(3))
        more = len(spellings[key]) - 3
        if more > 0:
            names += f" (+{more} more)"
        dirs = ", ".join(f"{d} {n}" for d, n in
                         sorted(Counter(r["directory"] for r in rows).items()))
        tag = "exact" if score == 1.0 else f"{score:.0%}"
        count = f"{len(rows)} {'story' if len(rows) == 1 else 'stories'}"
        print(f"  {i:>2}. {names:<40} {count:>12}  [{tag}]  ({dirs})")

    default = "1" if candidates[0][1] == 1.0 else ""
    while True:
        prompt = "\nChoose (e.g. 1, 1,3, 2-4, a = all, q = quit)"
        raw = input(prompt + (f" [{default}]: " if default else ": ")).strip() or default
        if raw.lower() in ("q", "quit"):
            sys.exit("Nothing copied.")
        picks = parse_choice(raw, len(candidates))
        if picks is not None:
            break
        print("  Didn't understand that.")
    chosen = [candidates[i][0] for i in picks]
    rows = sorted((r for k in chosen for r in by_key[k]),
                  key=lambda r: (r["directory"], r["filename"]))
    first_name = spellings[chosen[0]].most_common(1)[0][0]

    # Output folder.
    if len(args) > 2:
        out = clean_path_input(args[2])
    else:
        default_out = clean_path_input(DEFAULT_OUT_PARENT) / safe_folder_name(first_name)
        raw = input(f"\nCopy {len(rows)} stories to [{default_out}]: ").strip()
        out = clean_path_input(raw) if raw else default_out
    out = out.resolve()
    if out == root or root in out.parents:
        sys.exit(f"{out} is inside the corpus ({root}). Choose a folder outside it.")

    replace = False
    if out.exists() and any(out.iterdir()):
        ans = input(f"{out} already has files. [a]dd (keep existing), "
                    f"[r]eplace files with the same name, [c]ancel? ").strip().lower()
        if ans.startswith("r"):
            replace = True
        elif not ans.startswith("a"):
            sys.exit("Nothing copied.")
    out.mkdir(parents=True, exist_ok=True)

    # Copy.
    copied, kept, missing = [], [], []
    used = set()                     # flat names given out in this run
    for r in rows:
        rel = Path(r["directory"]) / r["filename"]
        src = root / rel
        if not src.is_file():
            missing.append(rel)
            continue
        name = flat_name(rel, used)
        dst = out / name
        if dst.exists() and not replace:
            kept.append((rel, name))
            continue
        shutil.copy2(src, dst)
        copied.append((rel, name, r["author"]))

    # List file (appended to, so repeated searches into one folder add up).
    with open(out / LIST_FILE, "a", encoding="utf-8") as f:
        f.write(f"=== {datetime.now():%Y-%m-%d %H:%M}\n")
        f.write(f"Query:   {query}\n")
        f.write(f"Index:   {index_path}\n")
        f.write("Chosen:  " + "; ".join(
            f"{k} ({', '.join(spellings[k])})" for k in chosen) + "\n")
        f.write(f"Copied:  {len(copied)}\n")
        for rel, name, author in copied:
            f.write(f"  {rel}  ->  {name}    [{author}]\n")
        if kept:
            f.write(f"Already there, not replaced: {len(kept)}\n")
            for rel, name in kept:
                f.write(f"  {rel}  ->  {name}\n")
        if missing:
            f.write(f"Skipped, source file missing: {len(missing)}\n")
            for rel in missing:
                f.write(f"  {rel}\n")
        f.write("\n")

    print(f"\nCopied {len(copied)} stories to {out}")
    if kept:
        print(f"  {len(kept)} already there, not replaced")
    if missing:
        print(f"  {len(missing)} skipped, source file missing (rerun build_index.py?):")
        for rel in missing:
            print(f"    {rel}")
    print(f"  Details in {out / LIST_FILE}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
