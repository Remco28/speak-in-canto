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

    merged: dict[str, int] = {}
    with open(Path(jieba.__file__).parent / "dict.txt", encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                merged[parts[0]] = int(parts[1])

    def add(word: str) -> None:
        # Dictionaries also list whole phrases (得閒飲茶, 食咗飯未呀). As words
        # for splitting they swallow the words inside them, so a click on 咗
        # would select the phrase. Keep long entries only when jieba already
        # knows them as words (idioms) or words.hk sees them often.
        if len(word) < 2 or re.search(r"[\s*，,·、。!！?？]", word):
            return
        if len(word) >= 4 and word not in merged and freq.get(word, 0) < 20:
            return
        merged[word] = max(merged.get(word, 0), freq.get(word, 0) * 50, 50)

    line_re = re.compile(r"^(\S+)\s+\S+\s+\[")
    for name in ("cedict", "canto"):
        with (OUT / FILES[name]).open(encoding="utf-8") as handle:
            for line in handle:
                match = line_re.match(line)
                if match:
                    add(match.group(1))
    wordshk = OUT / FILES["wordshk"]
    if wordshk.exists():
        with wordshk.open(encoding="utf-8") as handle:
            for row in csv.reader(handle):
                if len(row) == 6 and row[0].isdigit():
                    for head in row[1].split(","):
                        add(head.split(":")[0])

    path = OUT / FILES["segmenter"]
    with path.open("w", encoding="utf-8") as handle:
        for word, count in merged.items():
            handle.write(f"{word} {count}\n")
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
