# 数据库种子

`valtool.duckdb.gz` 是 GitHub Actions 每日更新首次运行时的 DuckDB 数据库种子，
由本地 `data/valtool.duckdb` 压缩生成（约 2MB）：

```bash
gzip -9 -c data/valtool.duckdb > seed/valtool.duckdb.gz
```

- 只在 Actions 缓存为空时使用（见 `.github/workflows/daily-update.yml` 的 seed 步骤）；
- 之后每天的增量数据保存在 Actions 缓存中，不会回写本文件；
- 需要更新种子时重新生成并提交即可。
