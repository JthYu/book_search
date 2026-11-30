"""Build the Stage 4 Chinese/English corpus from the pinned source list."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
from html import unescape
import json
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from preprocess import ROOT, preprocess

CATALOG = ROOT / "data/library_books.tsv"
SOURCES = ROOT / "data/library_sources.tsv"
BLOCK = 1200
MAX_CHARS_PER_BOOK = 72000
MARKDOWNS = {"markdown", "asciidoc"}


def read_table(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file, delimiter="\t"))


def digest(data, kind):
    if kind == "git-sha1":
        return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if kind == "sha256":
        return hashlib.sha256(data).hexdigest()
    raise ValueError(f"Unknown hash type: {kind}")


def fetch(source, cache):
    checksum = source["checksum"]
    path = cache / checksum
    if path.is_file():
        data = path.read_bytes()
        if digest(data, source["hash_type"]) == checksum:
            return (source, data)
    last_error = None
    for attempt in range(3):
        for url in source["urls"].split("|"):
            try:
                request = Request(url, headers={"User-Agent": "book-search-coursework"})
                with urlopen(request, timeout=30) as response:
                    data = response.read()
                if digest(data, source["hash_type"]) != checksum:
                    raise ValueError(f"Source content changed: {url}")
                path.write_bytes(data)
                return (source, data)
            except (OSError, ValueError) as error:
                last_error = error
        time.sleep(attempt)
    raise RuntimeError(f"Cannot fetch verified source for {source['book_id']}: {source['urls']}") from last_error


def clean(source, data):
    text = data.decode(source["encoding"])
    kind = source["format"]
    if kind == "gutenberg":
        pattern = r"(?mi)^.*(?:START|END) OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*$"
        marks = list(re.finditer(pattern, text))
        if len(marks) < 2:
            raise ValueError(f"Missing Gutenberg text markers: {source['book_id']}")
        text = text[marks[0].end():marks[-1].start()]
    if kind == "cnxml":
        document = ElementTree.fromstring(text)
        root = document.find("{*}content")
        if root is None:
            raise ValueError(f"Missing CNXML content: {source['book_id']}")
        text = " ".join(part.strip() for part in root.itertext() if part.strip())
    if kind == "notebook":
        text = "\n".join(
            "".join(cell["source"]) for cell in json.loads(text)["cells"]
            if cell["cell_type"] == "markdown"
        )
        kind = "markdown"
    if kind in MARKDOWNS:
        text = re.sub(r"(?ms)^[ \t]*```[^\n]*\n.*?^[ \t]*```[ \t]*$", "", text)
        text = re.sub(r"(?ms)^----\s*$.*?^----\s*$", "", text)
        text = re.sub(r"!\[[^\]]*\]\([^\n)]*\)|image::?[^\n]*|<[^>]*>", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^\n)]*\)", r"\1", text)
        text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def split_book(text, language):
    limit = min(MAX_CHARS_PER_BOOK, len(text))
    if language == "en" and limit < len(text):
        limit = text.rfind(" ", 0, limit)
    start = 0
    while start < limit:
        end = min(start + BLOCK, limit)
        if language == "en" and end < limit:
            boundary = text.rfind(" ", start + 1, end + 1)
            if boundary > start:
                end = boundary
        yield text[start:end].strip()
        start = end


def write_documents(books, texts, output):
    raw = output / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    doc_id = 0
    english = set()
    by_language = Counter()
    with (output / "documents.tsv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter="\t")
        writer.writerow(["doc_id", "book_id", "title", "language", "section"])
        for book in books:
            book_id, title, lang = (book[key] for key in ("book_id", "title", "language"))
            if book_id == "HLM":
                sections = (
                    (ROOT / "data/hongloumeng" / f"{i:03d}.txt").read_text(encoding="utf-8-sig")
                    for i in range(1, 121)
                )
            else:
                if not texts[book_id]:
                    raise ValueError(f"Missing book text: {title}")
                sections = split_book(" ".join(texts[book_id]), lang)
            for section, content in enumerate(sections, start=1):
                if not content:
                    continue
                doc_id += 1
                (raw / f"{doc_id:03d}.txt").write_text(content, encoding="utf-8")
                writer.writerow([doc_id, book_id, title, lang, section])
                by_language[lang] += 1
                if lang == "en":
                    english.add(doc_id)
    (output / "count.txt").write_text(f"{doc_id}\n", encoding="ascii")
    return doc_id, english, by_language


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="generated corpus directory")
    args = parser.parse_args()
    books, sources = read_table(CATALOG), read_table(SOURCES)
    if len(books) <= 100 or len({b["book_id"] for b in books}) != len(books):
        raise SystemExit("Expected more than 100 unique book IDs.")
    cache = args.output / "downloads"
    cache.mkdir(parents=True, exist_ok=True)
    texts = defaultdict(list)
    with ThreadPoolExecutor(max_workers=12) as pool:
        for source, data in pool.map(lambda source: fetch(source, cache), sources):
            text = clean(source, data)
            if text:
                texts[source["book_id"]].append(text)
    count, english, documents = write_documents(books, texts, args.output)
    started = time.perf_counter()
    preprocess(args.output / "raw", count, args.output,
               ROOT / "config/stopwords.txt", ROOT / "config/userdict.txt", english)
    totals = Counter(b["language"] for b in books)
    print(f"Books: {len(books)} (zh={totals['zh']}, en={totals['en']}); "
          f"documents: {count} (zh={documents['zh']}, en={documents['en']})")
    print(f"Preprocessing and token file output: {time.perf_counter() - started:.3f} s")


if __name__ == "__main__":
    main()
