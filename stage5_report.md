# 阶段 5 实验报告：外存倒排索引

## 实验目标与数据

在图书章节检索系统中实现分块建索引、多路归并和按需读取磁盘倒排表。用相同的查询文件对比外存版和内存跳表版返回的文档编号，并记录构建耗时、最终索引大小、单条查询耗时和倒排表读取次数。

实验在 Windows PowerShell 下运行 C 程序。本次先复用阶段 4 的 4398 个分词文件，再加入 5602 个中英文文本单元，组成 10000 个检索文档。新增语料包含原篇和由较长文本切分的片段，统计单位统一为检索文档。原语料使用文档 ID 1–4398，新增部分使用 4399–10000。新增语料的逐条来源、许可说明和编号对应见 `data/stage5-extra-sources.tsv`。两组实验均采用每块最多 500 个文档的配置。

## 外存索引设计

| 阶段 | 执行方式 |
|---|---|
| 分块构建 | 按连续文档 ID 分块，将当前块的词项和文档 ID 建入内存索引。按词的字节序排序后写出 `run_*.tsv`，随后释放当前块内存。 |
| 多路归并 | 同时顺序读取各块文件，比较各文件当前词项，取最小词项，将各块中该词的倒排记录按块编号依次写入。各块的文档 ID 范围连续且互不重叠，因此按块编号拼接即可保持文档 ID 升序。 |
| 保存索引 | `dictionary.tsv` 每行用 Tab 分隔词项、字节偏移和文档数。`postings.bin` 连续保存倒排表，每个文档 ID 使用 4 字节小端整数。 |
| 查询 | 启动后把词典载入内存，查到词项后用 `fseek` 定位倒排表，并用一次 `fread` 读取该词项的整张表。布尔查询在内存中合并所需的列表。 |

分块构建的内存占用主要由当前块的词项及倒排记录决定。归并阶段保存各块文件的读取状态，倒排记录边读边写。查询阶段内存中保存完整词典、本次查询涉及的倒排表及运算结果。

## 构建与空间实测

| 指标 | 4398 个文档 | 10000 个文档 |
|---|---:|---:|
| 分块数 | 9 | 20 |
| 分块构建耗时（s） | 4.6115 | 6.7232 |
| 多路归并耗时（s） | 1.1538 | 0.6182 |
| 构建总耗时（s） | 5.7653 | 7.3414 |
| 词典大小（字节） | 1,700,111 | 2,341,031 |
| 倒排表大小（字节） | 4,225,800 | 7,485,860 |
| 最终索引总大小（字节） | 5,925,911 | 9,826,891 |

构建总耗时为分块和归并两条命令的墙钟时间之和。计时从已有分词文件开始，索引大小统计词典和二进制倒排表。10000 文档组中分块约占构建耗时的 92%。两次归并耗时分别为 1.1538 秒和 0.6182 秒。每个规模各有一次测量，暂时无法判断两者差异的原因。

## 查询实测

| 查询 | 4398 文档外存耗时（ms） | 10000 文档外存耗时（ms） | 10000 文档内存耗时（ms） | 外存 ÷ 内存 | 10000 文档组倒排表读取次数 |
|---|---:|---:|---:|---:|---:|
| `aabb` | 0.0421 | 0.0404 | 0.0023 | 17.57 倍 | 1 |
| `aabb AND aacd` | 0.0101 | 0.0114 | 0.0022 | 5.18 倍 | 2 |
| `aabb OR aacd` | 0.0068 | 0.0154 | 0.0010 | 15.40 倍 | 2 |
| `aabb NOT aacd` | 未测 | 0.0071 | 0.0008 | 8.88 倍 | 2 |
| `stagefivequeryabsentword` | 未测 | 0.0025 | 0.0020 | 1.25 倍 | 0 |

4398 文档组的 3 条查询和 10000 文档组的 5 条查询，均与同组内存跳表版返回的文档编号逐条一致。10000 文档组的单关键词命中调用 1 次 `fread` 读取倒排表，未命中调用 0 次。外存版最长单条查询耗时为 0.0404 ms，低于 2 秒阈值。

在 10000 文档组中，5 条查询的逐条耗时之和为外存版 0.0768 ms、内存版 0.0083 ms，比值约为 9.25。外存版在查询时按需读取倒排表，内存版直接访问已加载的数据。两版均在各自的索引准备完成后计时，查询输出时间也未计入。本表基于单次测试记录，倒排表读取次数按程序调用 `fread` 的次数统计，实际设备读取会受操作系统缓存影响。

## 复现步骤

在项目根目录打开 PowerShell。以下命令依赖已经准备好的 `build/stage5-full/tokens/001.txt` 至 `10000.txt`。其中旧分词文件来自 `build-library/tokens`，新增文件先用 `tools/preprocess.py` 分词，再将编号加 4398 后复制到测试目录。

```powershell
$exe = ".\build\book_search_stage5.exe"
$tokens = ".\build\stage5-full\tokens"
$work = ".\build\stage5-full\test-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
$runs = "$work\runs"
$dict = "$work\dictionary.tsv"
$postings = "$work\postings.bin"
$queries = "$work\queries.txt"

New-Item -ItemType Directory -Force $runs | Out-Null
gcc -std=c11 -Wall -Wextra -O2 src/main.c src/boolean_query.c src/posting_skip.c -o $exe
if ($LASTEXITCODE -ne 0) { throw "编译失败" }

$block = Measure-Command {
    & $exe $tokens 10000 $runs --write-runs 500
    if ($LASTEXITCODE -ne 0) { throw "分块失败" }
}

$runPaths = @(Get-ChildItem "$runs\run_*.tsv" -File |
    Sort-Object Name | Select-Object -ExpandProperty FullName)
if ($runPaths.Count -ne 20) { throw "预期生成 20 个分块" }
$merge = Measure-Command {
    & $exe --build-disk $dict $postings @runPaths
    if ($LASTEXITCODE -ne 0) { throw "归并失败" }
}

@(
    "文档数 = 10000"
    "分块数 = $($runPaths.Count)"
    "分块耗时（秒） = $($block.TotalSeconds)"
    "归并耗时（秒） = $($merge.TotalSeconds)"
    "构建总耗时（秒） = $(($block + $merge).TotalSeconds)"
    "词典大小（字节） = $((Get-Item -LiteralPath $dict).Length)"
    "倒排表大小（字节） = $((Get-Item -LiteralPath $postings).Length)"
) | Tee-Object -FilePath "$work\build-summary.txt"

@("aabb", "aabb AND aacd", "aabb OR aacd", "aabb NOT aacd",
  "stagefivequeryabsentword") | Set-Content -Encoding ascii $queries

$diskOutput = & $exe --query-disk $dict $postings $queries
if ($LASTEXITCODE -ne 0) { throw "磁盘查询失败" }
$diskOutput | Set-Content -Encoding utf8 "$work\disk-query.txt"

$memoryOutput = & $exe $tokens 10000 $queries --words --skip
if ($LASTEXITCODE -ne 0) { throw "内存查询失败" }
$memoryOutput | Set-Content -Encoding utf8 "$work\memory-query.txt"

$diskResults = @($diskOutput | Where-Object { $_ -match ' -> \[' })
$memoryResults = @($memoryOutput | Where-Object { $_ -match ' -> \[' })
if ($diskResults.Count -ne 5 -or $memoryResults.Count -ne 5 -or
    ($diskResults -join "`n") -cne ($memoryResults -join "`n")) {
    throw "查询结果不一致"
}
"5 条查询结果全部一致"
$diskOutput | Select-String 'Query:|Posting reads:'
```

本次正式测试的原始记录位于 `build/stage5-full/test-20261201-210420-265/`，包括 `build-summary.txt`、`queries.txt`、`disk-query.txt` 和 `memory-query.txt`。
