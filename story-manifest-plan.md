# Story Index & Author Search: Script Plan

## Background

- The cleaned story collection lives under one root directory (e.g. `~/text/`), split into ~15 theme subdirectories (`misc`, `mind_control`, ...), ~15,000 `.txt` files in total. Nothing else lives in the root.
- Author extraction is done, and the names have been checked and corrected by hand. Each theme directory has one CSV, `authors_<dir>.csv`, written by `author_find.py`:
  - Header row: `story,author,note,clean_words` (UTF-8 with BOM).
  - `story` is the file's path relative to its theme directory.
  - Each CSV covers exactly one directory, and together they cover the corpus once (MECE).
- The CSVs live in a `meta` directory inside the root: `~/text/meta/authors_misc.csv` indexes `~/text/misc/`.
- Goal: find an author's stories across every directory and gather them into one folder.
- Must run on macOS and Linux.

## Workflow for new stories

1. Decide which theme directory the story belongs in and put the file there.
2. Add a row for it to that directory's CSV in `meta` (`clean_words` may be left blank).
3. Every so often, rerun `build_index.py`.

The per-directory CSVs are the **source of truth**. The index is fully generated and never edited by hand. Rebuilding is always safe.

## Overview: two scripts

| Script | Runs | Does |
|---|---|---|
| **build_index.py** | Every so often | Merges all `meta/authors_*.csv` into `<root>/story_index.csv`, checking them against the disk |
| **get_stories.py** | Often | Reads `story_index.csv`, finds an author (fuzzy), copies their stories to an output folder |

`story_index.csv` is the interface between them. Shared code (path cleanup, author keys) lives in one place so both scripts agree: `clean_path_input` and `normalize` from `name_find.py`, and `author_key` from `build_index.py`.

---

## Script 1: build_index.py

### Input

- The `meta` directory, as a command-line argument, or prompted for (default `~/text/meta`). Path cleanup is done by `clean_path_input`.
- The root is the parent of `meta` by default. `--root` overrides it.

### Process

1. Read `meta/aliases.csv` if it exists (see below).
2. Find every `authors_*.csv` in `meta`. Warn about any other `.csv` there (apart from `aliases.csv` and `alias_suggestions.csv`), since it is probably a misnamed author CSV.
3. For each CSV:
   1. Derive the directory: `authors_misc.csv` → `<root>/misc`. If that directory doesn't exist, warn and skip the CSV.
   2. Read with a real CSV parser, as `utf-8-sig`, taking columns by name (`story`, `author`, optional `clean_words`). On a decoding error or a missing column, stop with the file name (and line number).
   3. Strip whitespace from the values. Warn about duplicate `story` values and keep the first.
4. Compare each CSV with its directory (all non-hidden `.txt` files, recursive, the same rule as `name_find.py`). Names are compared in Unicode NFC, because macOS and Linux may store accented filenames differently.
   - **File with no row** (red): `misc/hello.txt NOT in authors_misc.csv`. The story is missing from the index, so add the row.
   - **Row with no file** (yellow): `authors_misc.csv: old.txt NOT on disk (left out of index)`. The row is **left out of the index**. Delete or fix the row. If the same story also appears in red, it was renamed or moved.
5. Warn about any subdirectory of the root (other than `meta`) that has no CSV, but only if it contains `.txt` files. Directories of PDF originals are skipped.
   - **PDFs are ignored everywhere.** They are the originals of cleaned `.txt` stories. CSV rows naming a `.pdf` are skipped without a warning, and only counted in the report.
6. Write `<root>/story_index.csv`, overwriting it. Write to a temporary file first and then rename it, so a crash never leaves a half-written index.
7. Write `meta/alias_suggestions.csv` (see below).

### Author key

`author` is kept exactly as written in the CSV. `author_key` is computed for grouping:

1. `unknown`, `none`, `n/a`, `?` or empty → `UNKNOWN`.
2. Email or handle: keep only the part before an `@` in the middle of the name. A leading `@` is removed. (`west@ipo.net`, `west@ipo` and `@west` all → `west`.)
3. Fold accents and case, and keep only letters and digits (`normalize()`). (`C C`, `CC`, `Cc` and `C.C.` all → `cc`. `James Smith` → `jamessmith`.)
4. If nothing is left → `UNKNOWN`.
5. Apply the aliases.

The rule deliberately does **not** merge `James` and `James Smith`, because they may be different people. Only aliases do that.

### Aliases: `meta/aliases.csv` (optional, edited by hand)

```
variant,canonical
James,James Smith
westie,West
```

Both columns go through the key rule, so any spelling works. Chains (`a → b`, `b → c`) are followed. A loop is an error.

### Alias suggestions: `meta/alias_suggestions.csv` (generated)

Pairs of keys where one is a prefix of the other (`james` / `jamessmith`, at least 3 characters). Columns: `variant,canonical,variant_stories,canonical_stories`, using the most common raw spelling of each. The rows are in the same format as `aliases.csv`, so you can copy the right ones across. They are suggestions only and are never applied automatically.

### Output: `<root>/story_index.csv`

```
directory,filename,author,author_key,clean_words
misc,all_these_roads.txt,west@ipo.net,west,4210
mind_control,the_visit.txt,West,west,2875
misc,old_story.txt,unknown,UNKNOWN,1530
```

- `directory` is relative to the root, so the index stays valid if the folder is moved.
- Sorted by `author_key` (`UNKNOWN` last), then directory, then filename.
- UTF-8 with BOM, so it opens correctly in Excel.

### End-of-run report

- Stories per directory, and the total
- Number of `UNKNOWN` stories, and number of distinct authors
- Authors found in more than one directory
- Number of alias suggestions
- Every warning again, counted and grouped, so nothing is lost in the scroll
- Colours only when printing to a terminal (and not when `NO_COLOR` is set)

---

## Script 2: get_stories.py

### Input

- **Root directory:** a default in the code, overridable by argument or prompt (same path cleanup). `story_index.csv` is read from here.
- **Author query:** argument or prompt, e.g. `agent x`.
- **Output directory:** default `<scratch>/<author name>`, so each search lands in its own folder. Overridable. It should not be inside the root.

### Process

1. Load `story_index.csv`. Fail clearly if it's missing (tell the user to run `build_index.py` first).
2. Turn the query into a key with `author_key`.
3. Find candidate authors:
   - Exact matches on `author_key`.
   - Also matched against each raw spelling, so a name that was renamed by an alias is still found.
   - Substring matches (`smith` finds `jamessmith`, query of 3+ characters) and close matches with `difflib` (`FUZZY_CUTOFF` = 0.75, to be tuned).
4. Show the candidates with story counts, best match first, together with their raw `author` spellings, e.g.:
   ```
   1. Agent X, Agent_X     (212 stories)
   2. AgentX2              (3 stories)
   ```
5. Let the user choose which ones to include (one, several, or all). **Never merge candidates silently.** Similar names may be different people.
6. Collect all rows for the chosen authors.
7. Copy the files (see below).

### Copying

- **Copy, never move.** The cleaned collection must not be modified.
- Output folder: asked for, default `~/author_stories/<author>`. Refused if it is inside the corpus.
- If the output folder already has files, ask: **add** (keep existing files), **replace** files with the same name, or cancel. Nothing is ever deleted.
- **One flat folder:** copies are named `<directory>_<filename>`, with subfolders joined by `_` too (`misc/all_these_roads.txt` → `misc_all_these_roads.txt`, `misc/fantasia/ch1.txt` → `misc_fantasia_ch1.txt`). Theme names contain underscores, so two stories could map to the same name. The second one then gets `_2`. The copies are temporary working files.
- Skip and report rows whose source file is missing (possible if files changed since the last build).

### List file

Append to `_list.txt` in the output folder, so repeated searches into one folder add up:
- the query typed
- the author variants chosen
- the date
- every file copied (source path → destination name)
- any files skipped, and why

### End-of-run report

- Number of files copied, number skipped
- Output folder path

### Future ideas (not now)

- Offer to add the user's candidate choices ("AgentX is the same person as Agent X") to `meta/aliases.csv`.
- List mode: show all authors with story counts, sorted, without copying anything.

---

## Build order

1. ~~Shared helpers~~ (`clean_path_input` and `normalize` already exist in `name_find.py`).
2. build_index.py. Run it on the real root and read the report. Open `story_index.csv` in a spreadsheet and look through it. Review `alias_suggestions.csv`.
3. get_stories.py, list and choose only (no copying). Test the fuzzy matching on a few known authors.
4. Add the copying and the list file.
