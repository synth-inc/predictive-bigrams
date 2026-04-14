#!/usr/bin/env python3
"""
Build `<iso2>_bigrams_50k.txt` for every language in discovery.tsv.

Reads the discovery TSV produced by `discover.py`, downloads each language's
Leipzig tar.gz into `downloads/`, streams the `-words.txt` and `-co_n.txt`
members directly out of the archive (no full extraction), joins IDs to
surface forms, filters to word-like tokens, and writes the top-50k bigrams
as `data/<iso2>_bigrams_50k.txt` (format: `prev<TAB>next<TAB>frequency`).

Output files are ready to be published to a public GitHub repo and consumed
by `StaticBigramSource.parseBigrams(at:)` on the iOS side.

Usage:
    python3 build.py [discovery_tsv]

Default discovery_tsv is ./discovery.tsv. Archives are cached under
./downloads/ so re-runs skip already-downloaded files.
"""

from __future__ import annotations

import re
import sys
import tarfile
import urllib.request
from pathlib import Path

TOP_K = 50_000

# Same word-like rule as the FR/EN verification: starts with a letter, then
# letters/apostrophes/hyphens, min length 2. Drops punctuation, numbers,
# URLs, mixed-script junk.
WORD_RE = re.compile(r"^[^\W\d_][\w'\-]*$", re.UNICODE)

ROOT = Path(__file__).resolve().parent
DOWNLOADS = ROOT / "downloads"
DATA = ROOT / "data"


def is_word_like(token: str) -> bool:
    if len(token) < 2:
        return False
    return bool(WORD_RE.match(token))


def download_if_needed(url: str, dest: Path) -> None:
    """Download `url` to `dest` if not already on disk."""
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  Downloading {url} → {dest.name}", flush=True)
    # `shutil.copyfileobj` from a urllib response keeps peak memory low.
    import shutil
    with urllib.request.urlopen(url, timeout=120) as resp, dest.open("wb") as f:
        shutil.copyfileobj(resp, f, length=1024 * 1024)


def load_words_and_co_n(archive: Path, corpus_id: str) -> tuple[dict[int, str], list[tuple[int, int, int]]]:
    """Stream the two relevant members out of `archive`, no full extraction."""
    words_name = f"{corpus_id}/{corpus_id}-words.txt"
    co_n_name = f"{corpus_id}/{corpus_id}-co_n.txt"

    words: dict[int, str] = {}
    co_n: list[tuple[int, int, int]] = []

    with tarfile.open(archive, "r:gz") as tar:
        # The archive root is sometimes the corpus_id, sometimes something
        # else — locate the two files by suffix to stay robust.
        target_suffixes = ("-words.txt", "-co_n.txt")
        for member in tar.getmembers():
            if not member.name.endswith(target_suffixes):
                continue
            f = tar.extractfile(member)
            if f is None:
                continue
            if member.name.endswith("-words.txt"):
                for raw in f:
                    parts = raw.decode("utf-8", errors="replace").rstrip("\n").split("\t")
                    if len(parts) < 2:
                        continue
                    try:
                        wid = int(parts[0])
                    except ValueError:
                        continue
                    words[wid] = parts[1]
            elif member.name.endswith("-co_n.txt"):
                for raw in f:
                    parts = raw.decode("utf-8", errors="replace").rstrip("\n").split("\t")
                    if len(parts) < 3:
                        continue
                    try:
                        left_id = int(parts[0])
                        right_id = int(parts[1])
                        freq = int(parts[2])
                    except ValueError:
                        continue
                    co_n.append((left_id, right_id, freq))

    return words, co_n


def build_bigrams_for_language(iso2: str, corpus_id: str, url: str) -> dict[str, int]:
    """Download (if needed), extract, and write the top-50k bigram file for `iso2`.
    Returns a small stats dict for the run summary."""
    archive = DOWNLOADS / f"{corpus_id}.tar.gz"
    out_path = DATA / f"{iso2}_bigrams_50k.txt"

    download_if_needed(url, archive)
    words, co_n = load_words_and_co_n(archive, corpus_id)

    if not words or not co_n:
        return {"status": "empty", "words": len(words), "co_n": len(co_n)}

    bigrams: list[tuple[str, str, int]] = []
    skipped_unknown = 0
    skipped_nonword = 0
    for left_id, right_id, freq in co_n:
        left = words.get(left_id)
        right = words.get(right_id)
        if left is None or right is None:
            skipped_unknown += 1
            continue
        if not is_word_like(left) or not is_word_like(right):
            skipped_nonword += 1
            continue
        bigrams.append((left.lower(), right.lower(), freq))

    bigrams.sort(key=lambda b: b[2], reverse=True)
    top = bigrams[:TOP_K]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for prev, nxt, freq in top:
            f.write(f"{prev}\t{nxt}\t{freq}\n")

    return {
        "status": "ok",
        "words": len(words),
        "co_n_raw": len(co_n),
        "kept": len(bigrams),
        "written": len(top),
        "min_freq": top[-1][2] if top else 0,
        "max_freq": top[0][2] if top else 0,
        "size_kb": out_path.stat().st_size // 1024,
    }


def main() -> int:
    discovery_tsv = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "discovery.tsv"
    if not discovery_tsv.exists():
        print(f"Missing {discovery_tsv} — run discover.py first", file=sys.stderr)
        return 1

    entries: list[tuple[str, str, str]] = []  # (iso2, corpus_id, url)
    with discovery_tsv.open(encoding="utf-8") as f:
        header = f.readline()
        assert header.startswith("iso2\t"), f"Unexpected header: {header!r}"
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 4 or parts[1] == "-":
                continue
            entries.append((parts[0], parts[1], parts[3]))

    print(f"Processing {len(entries)} languages")
    summaries: dict[str, dict[str, int]] = {}
    for iso2, corpus_id, url in entries:
        print(f"[{iso2}] {corpus_id}")
        try:
            summaries[iso2] = build_bigrams_for_language(iso2, corpus_id, url)
        except Exception as e:
            print(f"  FAILED: {e}", file=sys.stderr)
            summaries[iso2] = {"status": f"error: {e}"}

    # Compact summary table
    print("\n" + "=" * 88)
    print(f"{'lang':4}  {'status':8}  {'words':>8}  {'co_n':>10}  {'kept':>10}  {'written':>8}  {'min':>6}  {'max':>9}  {'KB':>6}")
    print("-" * 88)
    for iso2 in (e[0] for e in entries):
        s = summaries.get(iso2, {})
        print(
            f"{iso2:4}  {str(s.get('status',''))[:8]:8}  "
            f"{s.get('words',0):>8}  {s.get('co_n_raw',0):>10}  "
            f"{s.get('kept',0):>10}  {s.get('written',0):>8}  "
            f"{s.get('min_freq',0):>6}  {s.get('max_freq',0):>9}  {s.get('size_kb',0):>6}"
        )
    print()
    ok = sum(1 for s in summaries.values() if s.get("status") == "ok")
    print(f"Done: {ok}/{len(entries)} languages succeeded")
    return 0 if ok == len(entries) else 2


if __name__ == "__main__":
    raise SystemExit(main())
