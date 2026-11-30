"""Compare array and skip modes on the same generated book corpus."""

import argparse
import ast
from collections import defaultdict
import csv
from itertools import combinations
from operator import and_, or_, sub
from pathlib import Path
import re
from statistics import mean, median
import subprocess
import tempfile

INDEX = re.compile(r"Index: (\d+) terms, (\d+) postings, (\d+) logical bytes, (\d+) allocated bytes")
MODE = re.compile(r"Mode: \w+, (\d+) skip lists, (\d+) extra skip bytes")
RUNS = 5
REPEATS = 80
WARMUP = 5


def make_cases(tokens_dir, count, language_docs):
    postings = defaultdict(set)
    for doc_id in range(1, count + 1):
        tokens = (tokens_dir / f"{doc_id:03d}.txt").read_text(encoding="utf-8").splitlines()
        for token in set(tokens):
            postings[token].add(doc_id)
    ranked = sorted(postings, key=lambda term: (-len(postings[term]), term))
    pairs = []
    anchors = []
    classifiers = (
        ("zh", "中文", lambda term: all("\u3400" <= c <= "\u9fff" for c in term)),
        ("en", "英文", lambda term: term.isascii() and term.isalpha() and term.islower()),
    )
    for key, language, is_word in classifiers:
        words = [term for term in ranked
                 if is_word(term) and not postings[term].isdisjoint(language_docs[key])]
        long_terms = [term for term in words if len(postings[term]) >= 1024]
        if len(long_terms) < 2:
            raise SystemExit(f"{language}: need two posting lists with at least 1024 documents.")
        common_a, common_b = long_terms[:2]
        low_a, low_b = min(
            combinations(long_terms[:40], 2),
            key=lambda pair: len(postings[pair[0]] & postings[pair[1]])
            / len(postings[pair[0]] | postings[pair[1]]),
        )
        short = next(term for term in words if 1 <= len(postings[term]) <= 10)
        anchors.append(common_a)
        pairs.extend([
            (language + " 高频", common_a, "AND", common_b),
            (language + " 较低重合", low_a, "AND", low_b),
            (language + " 长短表", common_a, "AND", short),
        ])
    zh, en = anchors
    pairs.extend([
        ("跨语言交集", zh, "AND", en),
        ("跨语言并集", zh, "OR", en),
        ("跨语言差集", zh, "NOT", en),
    ])
    cases = []
    for label, left, op, right in pairs:
        a, b = postings[left], postings[right]
        expected = {"AND": and_, "OR": or_, "NOT": sub}[op](a, b)
        cases.append((label, f"{left} {op} {right}", len(a), len(b), sorted(expected)))
    return cases


def run(executable, tokens, count, query_file, skip, cases):
    command = [str(executable.resolve()), str(tokens), str(count), str(query_file), "--words"]
    if skip:
        command.append("--skip")
    lines = subprocess.check_output(command, encoding="utf-8").splitlines()
    construction = float(lines[0].split()[-2])
    index = tuple(map(int, INDEX.fullmatch(lines[1]).groups()))
    mode = tuple(map(int, MODE.fullmatch(lines[2]).groups()))
    times = []
    body = iter(lines[3:])
    for _, query, _, _, expected in cases:
        elapsed = []
        for _ in range(REPEATS + WARMUP):
            expression, result = next(body).split(" -> ", 1)
            if expression != query or ast.literal_eval(result) != expected:
                raise RuntimeError(f"Incorrect results for {query}; skip={skip}")
            elapsed.append(float(next(body).split()[1]) * 1000)
        times.append(mean(elapsed[WARMUP:]))
    if next(body, None) is not None:
        raise RuntimeError("Unexpected extra query output")
    return construction, index, mode, times


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("corpus", type=Path)
    args = parser.parse_args()
    count = int((args.corpus / "count.txt").read_text(encoding="ascii"))
    tokens = args.corpus / "tokens"
    language_docs = defaultdict(set)
    with (args.corpus / "documents.tsv").open(encoding="utf-8", newline="") as mapping:
        for row in csv.DictReader(mapping, delimiter="\t"):
            language_docs[row["language"]].add(int(row["doc_id"]))
    cases = make_cases(tokens, count, language_docs)

    runs = {False: [], True: []}
    with tempfile.TemporaryDirectory() as temporary:
        query_file = Path(temporary) / "queries.txt"
        query_file.write_text(
            "".join((query + "\n") * (REPEATS + WARMUP) for _, query, *_ in cases),
            encoding="utf-8",
        )
        for batch in range(RUNS):
            for skip in (batch % 2 == 1, batch % 2 == 0):
                runs[skip].append(run(args.executable, tokens, count, query_file, skip, cases))

    print(f"{count} documents; {len(cases)}/{len(cases)} query types matched Python sets in both modes.")
    print("| 模式 | 词条 | 倒排条目 | 逻辑字节 | 分配字节 | 跳表数 | 额外跳表字节 | 构建 ms |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for skip, batches in runs.items():
        stats = (*batches[0][1], *batches[0][2])
        if any((*batch[1], *batch[2]) != stats for batch in batches):
            raise RuntimeError("Index statistics changed across runs")
        print(f"| {'跳表' if skip else '数组'} | " + " | ".join(map(str, stats))
              + f" | {median(batch[0] for batch in batches):.3f} |")
    print()
    print("| 查询类型 | 表达式 | 左/右表长 | 命中数 | 数组 µs | 跳表 µs | 加速比 | 耗时降幅 |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for i, (label, query, left, right, expected) in enumerate(cases):
        array, skip = (median(batch[3][i] for batch in runs[mode]) for mode in (False, True))
        speedup = f"{array / skip:.3f}×" if skip else "—"
        saving = f"{1 - skip / array:.1%}" if array else "—"
        print(f"| {label} | `{query}` | {left}/{right} | {len(expected)} | "
              f"{array:.3f} | {skip:.3f} | {speedup} | {saving} |")


if __name__ == "__main__":
    main()
