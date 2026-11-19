"""Download and prepare Canto Reader's dictionary data.

Run once per machine (the installer runs it for you):

    .venv/bin/python scripts/setup_dictionaries.py

It writes only into data/dictionaries/ and is safe to run again; it replaces
the files with fresh copies. Sources and licences: docs/DICTIONARY_DATA_LICENSES.md.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import http.cookiejar
import io
import os
import re
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "dictionaries"

CEDICT_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.zip"
CANTO_URL = "https://cantonese.org/cccanto-170202.zip"
READINGS_URL = "https://cantonese.org/cccedict-canto-readings-150923.zip"
WORDSHK_FORM_URL = "https://words.hk/faiman/request_data/"
WORDSHK_FREQ_URL = "https://words.hk/faiman/analysis/existingwordcount.csv"
USER_AGENT = "CantoReader-setup/1.0 (personal, non-commercial)"
# Bump when the way the word list is built changes; the app warns when the
# installed data is older, so a rerun is never silently skipped.
DATA_VERSION = 4

FILES = {
    "cedict": "cc-cedict.u8",
    "canto": "cc-canto.u8",
    "readings": "cc-cedict-canto-readings.u8",
    "wordshk": "wordshk.csv",
    "freq": "wordshk-frequency.csv",
    "segmenter": "segmenter-words.txt",
}


def _opener() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", USER_AGENT)]
    return opener


def _fetch(opener, url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    request = urllib.request.Request(url, data=data, headers=headers or {})
    with opener.open(request, timeout=60) as response:
        return response.read()


def _from_zip(blob: bytes, suffixes: tuple[str, ...]) -> bytes:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        for name in archive.namelist():
            if name.endswith(suffixes):
                return archive.read(name)
    raise RuntimeError(f"No {suffixes} file in the downloaded archive.")


def _write(name: str, content: bytes) -> Path:
    path = OUT / FILES[name]
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(content)
    os.replace(tmp, path)
    return path


def download_wordshk(opener) -> bytes:
    """words.hk hands out its data through a short form (all fields optional)."""
    page = _fetch(opener, WORDSHK_FORM_URL).decode("utf-8", "replace")
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page)
    if not token:
        raise RuntimeError("words.hk's download form has changed.")
    body = urllib.parse.urlencode({
        "csrfmiddlewaretoken": token.group(1), "name": "", "purpose": "", "comments": "",
    }).encode()
    result = _fetch(opener, WORDSHK_FORM_URL, data=body, headers={"Referer": WORDSHK_FORM_URL}).decode("utf-8", "replace")
    link = re.search(r'href="(/static/generated/all-[^"]+\.csv\.gz)"', result)
    if not link:
        raise RuntimeError("words.hk did not return a download link.")
    return gzip.decompress(_fetch(opener, urllib.parse.urljoin(WORDSHK_FORM_URL, link.group(1))))


def build_segmenter_words() -> int:
    """One word list for jieba: its own dictionary plus every dictionary
    headword, weighted by how often words.hk sees the word."""
    import jieba  # noqa: PLC0415 - only needed here

    freq: dict[str, int] = {}
    freq_path = OUT / FILES["freq"]
    if freq_path.exists():
        with freq_path.open(encoding="utf-8") as handle:
            for row in csv.reader(handle):
                if len(row) == 2 and row[1].isdigit():
                    freq[row[0]] = int(row[1])

    import opencc  # noqa: PLC0415

    # jieba's own list is in simplified characters. Add a Hong Kong
    # traditional copy, or traditional single characters (買) would have no
    # frequency and jieba could not leave them on their own (買方便麵 would
    # come out 買方｜便｜麵).
    to_hk = opencc.OpenCC("s2hk")
    merged: dict[str, int] = {}
    with open(Path(jieba.__file__).parent / "dict.txt", encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                count = int(parts[1])
                merged[parts[0]] = max(merged.get(parts[0], 0), count)
                hk = to_hk.convert(parts[0])
                if hk != parts[0]:
                    merged[hk] = max(merged.get(hk, 0), count)

    # Collect every headword first, with where it came from.
    line_re = re.compile(r"^(\S+)\s+\S+\s+\[")
    sources: dict[str, set[str]] = {}
    for name in ("cedict", "canto"):
        with (OUT / FILES[name]).open(encoding="utf-8") as handle:
            for line in handle:
                match = line_re.match(line)
                if match:
                    sources.setdefault(match.group(1), set()).add(name)
    wordshk = OUT / FILES["wordshk"]
    if wordshk.exists():
        with wordshk.open(encoding="utf-8") as handle:
            for row in csv.reader(handle):
                if len(row) == 6 and row[0].isdigit():
                    for head in row[1].split(","):
                        sources.setdefault(head.split(":")[0], set()).add("wordshk")

    known = {w for w in sources if len(w) >= 2} | set(merged)
    particles = set("咗未呀啦喇嘅咩呢㗎吖囉噃喎嘛")

    def splits_into_words(word: str) -> bool:
        """True if the word is wholly made of shorter dictionary words of two
        or more characters (得閒飲茶 = 得閒 + 飲茶)."""
        n = len(word)
        ok = [False] * (n + 1)
        ok[0] = True
        for i in range(n):
            if not ok[i]:
                continue
            for j in range(i + 2, n + (0 if i == 0 else 1)):
                if ok[j] is False and word[i:j] in known:
                    ok[j] = True
        return ok[n]

    def keep(word: str) -> bool:
        # Dictionaries also list whole phrases (得閒飲茶, 食咗飯未呀). As words
        # for splitting they swallow the words inside them, so a click on 咗
        # would select the phrase. Long entries stay when jieba already knows
        # them, when CC-CEDICT lists them (mostly idioms), when words.hk sees
        # them often, or when they don't break into shorter words and carry
        # no sentence particle (好食懶飛).
        if len(word) < 4 or word in merged or "cedict" in sources.get(word, ()) or freq.get(word, 0) >= 20:
            return True
        if any(c in particles for c in word):
            return False
        return not splits_into_words(word)

    for word in sources:
        if re.search(r"[\s*，,·、。!！?？]", word):
            continue
        if len(word) == 1:
            # Every dictionary character can stand alone as a word.
            merged[word] = max(merged.get(word, 0), freq.get(word, 0) * 50, 500)
            continue
        if not keep(word):
            continue
        merged[word] = max(merged.get(word, 0), freq.get(word, 0) * 50, 50)

    # Hong Kong spellings of every word too (方便麵 -> 方便麪), since the
    # passage is analysed in Hong Kong forms.
    to_hk_variants = opencc.OpenCC("t2hk")
    for word, count in list(merged.items()):
        if len(word) >= 2:
            variant = to_hk_variants.convert(word)
            if variant != word and len(variant) == len(word):
                merged[variant] = max(merged.get(variant, 0), count)

    path = OUT / FILES["segmenter"]
    with path.open("w", encoding="utf-8") as handle:
        for word, count in merged.items():
            handle.write(f"{word} {count}\n")
    (OUT / "DATA_VERSION").write_text(f"{DATA_VERSION}\n", encoding="utf-8")
    return len(merged)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-wordshk", action="store_true", help="Leave out the words.hk dictionary.")
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    opener = _opener()
    steps = [
        ("CC-CEDICT", lambda: _write("cedict", _from_zip(_fetch(opener, CEDICT_URL), (".u8", ".txt")))),
        ("CC-Canto", lambda: _write("canto", _from_zip(_fetch(opener, CANTO_URL), (".txt",)))),
        ("Jyutping for CC-CEDICT", lambda: _write("readings", _from_zip(_fetch(opener, READINGS_URL), (".txt",)))),
    ]
    if not args.skip_wordshk:
        steps += [
            ("words.hk", lambda: _write("wordshk", download_wordshk(opener))),
            ("words.hk word frequencies", lambda: _write("freq", _fetch(opener, WORDSHK_FREQ_URL))),
        ]

    failed = []
    for label, step in steps:
        print(f"Downloading {label}…", flush=True)
        try:
            path = step()
            print(f"  saved {path.relative_to(ROOT)} ({path.stat().st_size / 1e6:.1f} MB)")
        except Exception as exc:  # noqa: BLE001 - report every source, then fail at the end
            failed.append(label)
            print(f"  FAILED: {exc}", file=sys.stderr)

    if any(not (OUT / FILES[n]).exists() for n in ("cedict", "canto")):
        print("\nCC-CEDICT and CC-Canto are required; the dictionary will not work without them.", file=sys.stderr)
        return 1

    print("Building the word list for splitting sentences into words…", flush=True)
    count = build_segmenter_words()
    print(f"  {count:,} words")

    if failed:
        print(f"\nDone, except: {', '.join(failed)}. Run this again later to fetch them.", file=sys.stderr)
        return 2
    print("\nDone. Restart Canto Reader if it is running.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
