#!/usr/bin/env python3
"""
Discover the best Leipzig Corpora archive per language.

For each ISO-2 language code in SUPPORTED_LANGUAGES, probes HEAD requests
against candidate `<iso3>_<source>_<year>_<tier>.tar.gz` URLs in genre
priority order: web > newscrawl > news > mixed > wikipedia. Reports the
first URL that returns HTTP 200.

Falls back through tiers (1M → 300K → 100K → 30K → 10K) if the preferred
tier is absent. Prints a TSV mapping of `<iso2>\t<corpus_id>\t<tier>\t<url>`
so the extraction step can consume it directly.
"""

from __future__ import annotations

import concurrent.futures
import sys
import urllib.request
from typing import Optional

# Languages supported by DictionaryManager minus those where Leipzig data
# is too sparse or dominated by non-native noise to produce usable bigrams:
# ar (30K tier only), hi (<5k word-like bigrams, mixed with English), th
# (<1.5k entries, mostly English publication names). SymSpell unigrams for
# those languages still work through FrequencyWords — this exclusion is
# bigram-only.
SUPPORTED_LANGUAGES = [
    "fr", "en", "es", "de", "it", "pt", "nl", "pl", "ru",
    "ja", "ko", "zh", "tr", "sv", "da", "nb", "fi", "cs", "ro",
    "hu", "el", "he", "id", "uk", "vi", "ca", "hr",
]

# ISO-2 → candidate ISO-3 codes used by Leipzig. Leipzig sometimes uses
# multiple codes for the same language (e.g. `zho` and `cmn` for Chinese,
# `nor` and `nob` for Norwegian Bokmål). We try each in order.
ISO3_CANDIDATES: dict[str, list[str]] = {
    "fr": ["fra"],
    "en": ["eng"],
    "es": ["spa"],
    "de": ["deu"],
    "it": ["ita"],
    "pt": ["por"],
    "nl": ["nld"],
    "pl": ["pol"],
    "ru": ["rus"],
    "ja": ["jpn"],
    "ko": ["kor"],
    "zh": ["zho", "cmn"],
    "tr": ["tur"],
    "sv": ["swe"],
    "da": ["dan"],
    "nb": ["nob", "nor"],
    "fi": ["fin"],
    "cs": ["ces"],
    "ro": ["ron"],
    "hu": ["hun"],
    "el": ["ell"],
    "he": ["heb"],
    "id": ["ind"],
    "uk": ["ukr"],
    "vi": ["vie"],
    "ca": ["cat"],
    "hr": ["hrv"],
}

# Genre priority (best → worst for keyboard input data).
GENRES = ["web", "newscrawl", "news", "mixed", "wikipedia"]

# Years to try per genre (most-recent first — Leipzig publishes yearly snapshots
# but not every genre has every year). Kept broad to handle staggered releases.
YEARS = ["2024", "2023", "2022", "2021", "2020", "2019", "2018", "2017", "2016", "2015", "2014", "2013", "2012", "2011", "2010", "2009", "2008", "2007"]

# Sentence-count tier priority (best → worst for corpus quality).
TIERS = ["1M", "300K", "100K", "30K", "10K"]

BASE_URL = "https://downloads.wortschatz-leipzig.de/corpora"


def head_ok(url: str, timeout: float = 10.0) -> bool:
    """Return True iff `url` responds to a HEAD request with HTTP 200."""
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_corpus(iso2: str) -> Optional[tuple[str, str, str]]:
    """
    Find the best available (corpus_id, tier, url) for `iso2`.
    Returns None if nothing is available for this language.

    Genre > year > tier: we prefer genre over recency over size, because
    a `web_2015_1M` corpus is better input than a `news_2024_10K` corpus.
    """
    for iso3 in ISO3_CANDIDATES.get(iso2, []):
        for genre in GENRES:
            for year in YEARS:
                for tier in TIERS:
                    corpus_id = f"{iso3}_{genre}_{year}_{tier}"
                    url = f"{BASE_URL}/{corpus_id}.tar.gz"
                    if head_ok(url):
                        return (corpus_id, tier, url)
    return None


def main() -> int:
    # Run discovery in parallel — each language probes up to ~450 URLs in the
    # worst case (1 iso3 × 5 genres × 18 years × 5 tiers), but short-circuits
    # on first hit. Parallel across languages keeps wall time reasonable.
    results: dict[str, Optional[tuple[str, str, str]]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        future_to_lang = {pool.submit(find_corpus, lang): lang for lang in SUPPORTED_LANGUAGES}
        for future in concurrent.futures.as_completed(future_to_lang):
            lang = future_to_lang[future]
            try:
                results[lang] = future.result()
            except Exception as e:
                print(f"ERROR {lang}: {e}", file=sys.stderr)
                results[lang] = None

    # Emit in stable ISO-2 order for reproducibility.
    print("iso2\tcorpus_id\ttier\turl")
    missing = []
    for lang in SUPPORTED_LANGUAGES:
        result = results.get(lang)
        if result is None:
            missing.append(lang)
            print(f"{lang}\t-\t-\t-")
        else:
            corpus_id, tier, url = result
            print(f"{lang}\t{corpus_id}\t{tier}\t{url}")

    if missing:
        print(f"\n# {len(missing)} missing: {', '.join(missing)}", file=sys.stderr)
    else:
        print(f"\n# all {len(SUPPORTED_LANGUAGES)} languages resolved", file=sys.stderr)

    return 0 if not missing else 2


if __name__ == "__main__":
    raise SystemExit(main())
