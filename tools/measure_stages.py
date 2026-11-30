"""Measure Stages 1–3 on the original 120-chapter corpus from a selected checkout."""

import argparse
import ast
import os
from pathlib import Path
import platform
import shutil
from statistics import mean, median
import subprocess
import sys
import tempfile
import time

RUNS = 5
WARMUP = 5
REPEATS = 120
CHAPTER_COUNT = 120


def run(command):
    return subprocess.check_output(
        [str(arg) for arg in command], encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def compile_stage(args, temporary):
    stage = args.source
    source_dir = stage / "src" if (stage / "src/main.c").is_file() else stage
    main = source_dir / "main.c"
    if not main.is_file():
        raise SystemExit(f"Cannot find main.c in {stage} or its src directory.")
    executable = temporary / "book_search.exe"
    # Keep the user's source intact. Increase decimal places only in the temporary build.
    precise = temporary / "main.c"
    code = main.read_text(encoding="utf-8-sig").replace("%.4f ms", "%.9f ms")
    precise.write_text(code, encoding="utf-8")
    files = [precise]
    if args.stage != 1:
        files.append(source_dir / "boolean_query.c")
    subprocess.run(
        [args.cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-I", str(source_dir),
         *map(str, files), "-o", str(executable)], check=True,
    )
    return executable


def chapters(directory):
    return {
        i: (directory / f"{i:03d}.txt").read_text(encoding="utf-8-sig")
        for i in range(1, CHAPTER_COUNT + 1)
    }


def test_file(root, stage):
    path = root / "tests" / f"stage{stage}_queries.txt"
    return path.read_text(encoding="utf-8-sig").splitlines()


def instances(queries, truth):
    return list(zip(queries, map(sorted, truth), strict=True))


def check_and_time(exe, directory, expressions, query_file, options=()):
    query_file.write_text(
        "".join((query + "\n") * (WARMUP + REPEATS) for query, _ in expressions),
        encoding="utf-8",
    )
    builds = []
    timings = [[] for _ in expressions]
    previous_stats = None
    for _ in range(RUNS):
        lines = iter(run([exe, directory, CHAPTER_COUNT, query_file, *options]).splitlines())
        header = next(lines)
        builds.append(float(header.split()[-2]))
        body = next(lines)
        if body.startswith("Index:"):
            if previous_stats is not None and previous_stats != body:
                raise SystemExit("Inconsistent index statistics.")
            previous_stats = body
            body = next(lines)
        for (query, truth), samples in zip(expressions, timings, strict=True):
            times = []
            for _ in range(WARMUP + REPEATS):
                observed, found = body.rsplit(" -> ", 1)
                if observed != query or ast.literal_eval(found) != truth:
                    raise SystemExit(f"Query failed: {query}")
                times.append(float(next(lines).split()[1]) * 1000)
                body = next(lines, None)
            samples.append(mean(times[WARMUP:]))
        if body is not None:
            raise SystemExit("Unexpected query output.")
    print(f"Build median: {median(builds):.3f} ms")
    if previous_stats:
        print(previous_stats)
    print("Query | hits | median us")
    print("\n".join(f"{q} | {len(truth)} | {median(samples):.4f}"
                    for (q, truth), samples in zip(expressions, timings, strict=True)))
    print(f"Correctness: {len(expressions)}/{len(expressions)}")
    return median(builds), [median(samples) for samples in timings]


def stage1(exe, args, query_file):
    source_queries = args.source / "tests/stage1_queries.txt"
    expressions = (test_file(args.source, 1) if source_queries.exists()
                   else list("玉黛釵璉鳳湘蘅瀟靨龘"))
    raw = chapters(args.corpus)
    truth = [{i for i, text in raw.items() if q in text} for q in expressions]
    check_and_time(exe, args.corpus, instances(expressions, truth), query_file)


def stage2(exe, args, query_file):
    raw = chapters(args.corpus)
    a, b, c, d, z = [{i for i, text in raw.items() if word in text} for word in "黛湘靨玉龘"]
    cases = [
        ("靨", c), ("黛 AND 湘", a & b), ("靨 OR 湘", c | b), ("湘 NOT 玉", b - d),
        ("玉 NOT 湘", d - b), ("(黛 AND 湘) OR 靨", (a & b) | c),
        ("黛 AND (湘 OR 靨)", a & (b | c)), ("靨 OR 黛 AND 湘", c | (a & b)),
        ("(黛 OR 湘) NOT 玉", (a | b) - d), ("湘 NOT 玉 AND 黛", (b - d) & a),
        ("龘 AND 黛", z & a), ("靨 OR 靨", c), ("黛 NOT 黛", set()),
        ("湘 OR 龘 AND 靨", b | (z & c)), ("(湘 OR 龘) AND 靨", (b | z) & c),
        ("湘 NOT 靨 NOT 靨", (b - c) - c), ("湘 NOT (靨 NOT 靨)", b - (c - c)),
    ]
    check_and_time(exe, args.corpus, [(query, sorted(ids)) for query, ids in cases], query_file)


def stage3(exe, args, query_file):
    root = args.source
    prep = root / "tools/preprocess.py"
    data = query_file.parent
    filtered = data / "filtered"
    unfiltered = data / "unfiltered"
    empty = data / "empty-stopwords.txt"
    empty.touch()
    started = time.perf_counter()
    run([sys.executable, prep, args.corpus, CHAPTER_COUNT, filtered])
    print(f"Python preprocessing (process startup to completion): {time.perf_counter() - started:.3f} s")
    run([sys.executable, prep, args.corpus, CHAPTER_COUNT, unfiltered, "--stopwords", empty])
    terms = ("红楼梦", "贾宝玉", "林黛玉", "薛宝钗", "大观园", "刘姥姥", "潇湘馆", "蘅芜苑", "金陵十二钗")
    queries = list(terms) + ["贾宝玉 AND 林黛玉", "贾宝玉 OR 林黛玉"]
    normalized = chapters(filtered / "normalized")
    char_queries = [" AND ".join(term) for term in terms]
    char_truth = [{i for i, text in normalized.items() if all(c in text for c in term)}
                  for term in terms]
    print("\n[character baseline]")
    build_char, time_char = check_and_time(
        exe, filtered / "normalized", instances(char_queries, char_truth), query_file)
    print("\n[words, stopwords applied]")
    rates = {}
    for label, directory in (("filtered", filtered), ("no stopwords", unfiltered)):
        if label != "filtered":
            print("\n[words, no stopwords]")
        tokens = {i: set(text.splitlines()) for i, text in chapters(directory / "tokens").items()}
        hits = [{i for i, words in tokens.items() if term in words} for term in terms]
        a, b = hits[1:3]
        build, latency = check_and_time(
            exe, directory / "tokens", instances(queries, [*hits, a & b, a | b]), query_file,
            ("--words",),
        )
        if label == "filtered":
            print(f"Character/word construction ratio: {build_char / build:.3f}x")
            for term, before, after in zip(terms, time_char, latency[:len(terms)], strict=True):
                if after:
                    print(f"{term}: character/word time ratio {before / after:.3f}x")
            for term, char, word in zip(terms, char_truth, hits, strict=True):
                literal = {i for i, text in normalized.items() if term in text}
                rates[term] = (len(literal), len(char), len(char & literal),
                               len(word), len(word & literal))
    print("\nTerm | literal truth count | char hits | true char hits | word hits | true word hits")
    for term, counts in rates.items():
        print(term + " | " + " | ".join(map(str, counts)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=int, choices=(1, 2, 3))
    parser.add_argument("source", type=Path)
    parser.add_argument("--corpus", type=Path, help="120 chapters, defaults to source/data/hongloumeng")
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    args.source = args.source.resolve()
    args.corpus = (args.corpus or args.source / "data/hongloumeng").resolve()
    if not (args.corpus / "120.txt").is_file():
        raise SystemExit("The 120-chapter corpus is missing. Pass --corpus PATH.")
    if not shutil.which(args.cc):
        raise SystemExit(f"Compiler not found: {args.cc}")
    print(f"Stage {args.stage} | {platform.platform()} | {platform.machine()} | Python {platform.python_version()}")
    print(run([args.cc, "--version"]).splitlines()[0])
    try:
        print("Git commit:", subprocess.check_output(["git", "-C", str(args.source), "rev-parse", "HEAD"],
                                     encoding="utf-8", stderr=subprocess.DEVNULL).strip())
    except (OSError, subprocess.CalledProcessError):
        pass
    print(f"Corpus: {CHAPTER_COUNT} chapters | builds: {RUNS} | warmups: {WARMUP} | timed: {REPEATS} per query")
    with tempfile.TemporaryDirectory(prefix="book-search-") as scratch:
        temporary = Path(scratch)
        executable = compile_stage(args, temporary)
        execute = {1: stage1, 2: stage2, 3: stage3}[args.stage]
        execute(executable, args, temporary / "queries.txt")


if __name__ == "__main__":
    main()
