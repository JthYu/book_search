# book_search 图书检索实验

这个程序会把词和文档号存进倒排索引。输入一个词，可以查到它出现在哪些回或文本块里。多个词可以用 `AND`、`OR`、`NOT` 和括号组合。Stage 4 可以加上 `--skip`，让长倒排表在做交集时跳过一段不用逐个比较的文档号。

## 语料怎么选的

前 3 个阶段都用《红楼梦》120 回，方便对照单字索引、布尔查询和中文分词。Stage 4 用 101 种书，其中中文 51 种、英文 50 种。书单有古籍、英文版古典作品、近现代小说和散文，以及 21 世纪的计算机、天文、心理学、历史和社会学教材。具体书目和下载来源放在 `data/library_books.tsv` 与 `data/library_sources.tsv`。

《红楼梦》仍按回编号。其他书各取清洗后的前 72,000 个字符以内的样本，按约 1,200 个字符分块。中文用 jieba 分词，英文统一小写后按字母词切分。下载和预处理由脚本完成，`build-library/documents.tsv` 可以查每个文档号属于哪本书。

## Windows 上运行 Stage 4

在仓库根目录打开 PowerShell。首次准备新语料需要联网，下载文件会缓存，重跑时可以复用。终端输出乱码时，先运行 `chcp 65001`。

```powershell
py -m pip install -r .\requirements.txt
gcc -std=c11 -Wall -Wextra -O2 src/main.c src/boolean_query.c src/posting_skip.c -o book_search.exe
py .\tools\prepare_library.py build-library
py .\tools\benchmark_library.py .\book_search.exe build-library
```

最后一条会用同一批语料和查询对比数组及跳表，输出索引大小、构建时间、查询耗时和加速比。脚本也会用 Python 集合核对查询结果。手动查询时，把表达式一行一条写进 UTF-8 的 `queries.txt`，其中英文查询用小写。

```powershell
$count = Get-Content .\build-library\count.txt
.\book_search.exe build-library/tokens $count queries.txt --words --skip
```

去掉最后的 `--skip` 就能用数组模式查询。运行四回样例和合成数据测试可用下面两条命令。

```powershell
py .\tools\check.py .\book_search.exe
py .\tools\check_stage4.py .\book_search.exe
```
