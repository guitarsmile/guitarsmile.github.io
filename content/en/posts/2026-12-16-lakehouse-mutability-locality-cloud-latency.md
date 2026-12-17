---
title: The cost of updates in Delta Lake, Iceberg and DuckLake
translation_key: lakehouse-mutability
date: 2026-12-16
slug: lakehouse-mutability-locality-cloud-latency
reading_time: 16 min
tags: Lakehouse, Delta Lake, Apache Iceberg, DuckLake, DuckDB, Performance
og_image: /assets/posts/lakehouse-mutability/og-en.png
summary: I measured how the distribution of updates and storage latency affect reads and writes across three Lakehouse formats.
abstract: When I updated 0.2% of rows in Delta Lake, Spark rewrote 64 files for scattered updates and just 9 for clustered updates. In a separate test, adding 25 ms of S3 latency reversed the performance ranking of two Delta Lake write strategies.
---

## Same 0.2% churn, 7.06× less rewrite

Ask a room of data engineers when to switch a Lakehouse table from Copy-on-Write (CoW) to Merge-on-Read (MoR), and most answers start with a single number: the churn rate `p` — *"if you update more than 1% or 5% of the table, CoW is fine; below that, use Deletion Vectors."*

That rule of thumb misses the variable that actually controls the physics.

Take a 32-million-row table stored as 64 Zstd-compressed Parquet files (1,568.0 MB, roughly 24.5 MB and 500,000 rows per file). Update **64,000 rows (`p = 0.2%`)** in a single `MERGE` on Delta Lake Copy-on-Write:

- When those 64,000 updates are scattered **uniformly** across the table, Spark rewrites **64 out of 64 files** — **1,648.8 MB** of `PUT` payload sent to S3.
- When the exact same 64,000 updates follow a **recency-concentrated** pattern (a truncated Lomax distribution over record age, modeled after transactional workloads where recent orders change far more often than archived ones), Spark rewrites **9 out of 64 files** — **233.5 MB** of `PUT` payload.

Same table. Same file size. Same engine. Same 0.2% churn. **A rounded 7.06× (7.0603×) reduction in bytes rewritten** — purely from where the mutations land.

Even more striking is what happens at the extreme left of the curve. Update just **64 random rows** out of 32 million (`p = 0.0002%`), and CoW already rewrites **41 of the 64 files (1,052.9 MB)** — a row write amplification of **319,324×**.

![The Occupancy Cliff: measured Delta CoW file rewrites on 32M rows against exact Yao (1977) predictions for uniform updates and real-bounds Monte Carlo p05–p95 bands for Lomax recency.](/assets/posts/lakehouse-mutability/01-occupancy-cliff-en.svg)

Why does the cliff arrive so violently? Database theory solved this problem nearly fifty years ago, long before S3 existed. Although object storage supports partial byte-range reads (`HTTP Range`), immutable objects offer no *in-place* partial byte overwrite; combined with Parquet's block encoding and compression, mutating a single row forces writing an entire new object. Under uniform sampling without replacement (`m` distinct rows drawn from `N` rows across `F` equal files of `k = N / F` rows), **Yao's (1977) exact hypergeometric formula** — approximated in the low-churn regime by `F * (1 - exp(-p * k))` — gives the expected number of files hit:

```text
p_0       = C(N - k, m) / C(N, m)
E[files]  = F * (1 - p_0)  ≈  F * (1 - exp(-p * k))
```

For `N = 32,000,000`, `F = 64`, `k = 500,000`, and `m = 64`, Yao predicts **40.64 ± 2.50 files** (accounting for the negative covariance between file indicators in a fixed-size sample). Our real Spark run hit **41**. By `m = 640` rows (0.002% of the table), uniform updates saturate all 64 files. As **Christodoulakis (1983, 1984)** demonstrated for non-uniform access, breaking spatial uniformity is what breaks the cliff — provided temporal recency is physically aligned with how files are ordered on storage. And notice the subtle detail on the green curve above: equal-partition theory saturates at 8.00 files (12.5% × 64), whereas Spark's `repartitionByRange` produces slightly uneven file boundaries that push the real hot window into a **9th file**. Running Monte Carlo (`α = 1.6`, hot window over the 12.5% newest records) over the snapshot's observed `(lo, hi)` boundaries predicts `9.00 [9–9]`, and deterministically mapping the sampled keys onto those exact boundaries reconciles Delta's `numTargetFilesRemoved` on **11 out of 11** measured points.

That first chart is clean and intuitive. What happened next — when we stretched this into **100 consecutive commits**, added **Apache Iceberg v2/v3**, **DuckLake 1.1**, a **connector control**, **PostgreSQL instrumentation**, and **25 ms of cloud S3 latency** — broke almost every assumption I walked in with.

---

## The contract in 60 seconds: how I avoided benchmarking my own biases

Lakehouse benchmarks are notoriously easy to skew by accident: one format writes Snappy while another writes Zstd, one engine creates 4 row groups per file while another creates 1, one client hits S3 through Hadoop S3A while another uses native `S3FileIO`, or a warm OS page cache quietly serves "cold" reads from RAM.

Following the same verification discipline from my [local AI assistant benchmark](/en/posts/offline-local-ai-assistant-rag-measurement/), I built [lakehouse-mutability-bench](https://github.com/guitarsmile/lakehouse-mutability-bench) under a frozen experimental contract (`v1.3`, `code_sha256 = 1f90cb8d...`) and put the harness, manifests, and raw logs through **six rounds of independent, read-only audits** before publishing the final numbers.

Here is what is held constant across all **7 targets** (Delta Lake 4.4.1 CoW & Deletion Vectors, Apache Iceberg 1.12.0 v2 Position Deletes, v3 Puffin DVs on `S3FileIO`, and a v3 control on `HadoopFileIO/S3A`, plus DuckLake 1.1 with Puffin DVs and with Data Inlining):

- **Identical physical starting line (32M parity gate):** every target ingests the exact same 32M-row deterministic base (`base_manifest_sha256 = d343cd23...`) into **64 Zstd Parquet files** (1,567.7–1,577.7 MB, < 0.7% spread) with calibrated row-group parity (`TARGET_ROW_GROUP_BYTES = 7.5 MiB` → 125,000–130,675 median rows/RG, **1.045×** max/min ratio, 256–269 row groups). Throughout this article, `MB = 10⁶ B` and `GB = 10⁹ B` follow decimal SI units, while `MiB = 2²⁰ B` denotes binary block and probe settings.
- **L7 HTTP wire-tap proxy (4,065,953 raw log lines):** every S3 call flows through `nginx 1.27.5` in front of `RustFS 1.0.7`. We measure **strict `PUT_OBJECT` payload bytes** stratified by extension (`.parquet`, `.bin`/`.puffin`, `meta + .other`), excluding SigV4 headers, failed PUTs, and `DeleteObjects` control bodies. Every published window is reconciled byte-for-byte against raw `access.jsonl.gz` offsets with **zero 5xx and zero unexpected HTTP errors in published windows**.
- **Honest maintenance & catalog accounting:** `delta_cow` runs `VACUUM RETAIN 0 HOURS` every 5 commits (trading off *time travel* retention to prevent disk exhaustion on the 60 GiB sandbox while MoR and Inline targets retain all 100 snapshots), with both time and S3 requests instrumented alongside pure DML. PostgreSQL 17.12 (catalog for Iceberg JDBC and DuckLake) records global instance WAL (`pg_wal_lsn_diff`), actual live inlined rows (`WHERE _ducklake_end_snapshot IS NULL`), and a 3-second idle WAL baseline.
- **Unified cold reader & mathematical oracle:** all 7 targets are read by **DuckDB 2.0.1**, spawning **1 fresh process per query** after guest `drop_caches` over a KVM disk pinned to `cache='none' io='native'` (eliminating host RAM page-cache leakage), complemented by native **Spark 4.0.5** cross-checks. Every target passes **bidirectional `EXCEPT ALL`** (0 extra rows, 0 missing rows) against an independent relational oracle at commit 100 and post-compaction.
- **Controlled network counterfactual:** `tc netem` FIFO (`limit 100000`, zero packet reordering) injects 25 ms S3 RTT validated before every run and every `--resume` with a 16 MiB SHA-256 round-trip probe (`HEAD` median 26.01–26.15 ms, PG 0.06 ms with `PG netem = off`).

The hardware is a single dedicated KVM sandbox (8 vCPUs, 16 GiB RAM, pinned `cpuset`, NVMe EXT4) on my Ryzen 7 9800X3D workstation. That keeps every variable deterministic and auditable, while setting clear boundaries on generalization that I lay out explicitly at the end.

---

## 100 commits at 0 ms: where mutability cost actually lives

In 2016, Harvard's DASlab formulated the **RUM Conjecture**: access structures trade off **Read Overhead (R)**, **Update Overhead (U)**, and **Memory/Space Overhead (M)** — optimizing two pushes the bill onto the third. Merge-on-Read lakehouses inherit this directly from **Differential Files** (Severance & Lohman, 1976) and **Positional Delta Trees** (Héman et al., SIGMOD 2010): instead of rewriting compressed main files on every write, you append positional tombstones and reconcile them at read time.

Running **100 consecutive CDC commits** (`p = 0.2%` per batch = 6.4M cumulative mutations: 44,800 updates, 12,800 deletes, and 6,400 inserts per commit, no compaction until after commit 100) across both `C1` (`uniform`, 0 ms) and `C2` (`lomax_recency`, 0 ms) shows exactly where every architecture moves the RUM bill.

| Target (32M × 100, 0 ms) | C1 DML+VAC (pure / VAC) | C1 S3 PUT (Parquet / DV / meta) | C1 DML Reqs | C2 DML+VAC (pure / VAC) | C2 S3 PUT (Parquet / DV / meta) | C2 DML Reqs | C2 PG WAL / Compact |
|---|---:|---|---:|---:|---|---:|---|
| **Delta CoW** | 10,072.3 s (9,498.3 / 574.1) | **164.80 GB** (164.79 G / 0 / 10.5 M) | 179,173 | 1,225.4 s (1,075.5 / 149.8) | **21.60 GB** (21.60 G / 0 / 2.1 M) | 87,890 | 0 MB / 0.9 s |
| **Delta DV** | 1,441.9 s | 741.4 MB (293.7 / 370.8 / 76.9 M) | **1,461,735** | 934.4 s | 642.3 MB (277.5 / 297.8 / 67.0 M) | **1,248,596** | 0 MB / 9.1 s |
| **Iceberg v2 MoR** | 977.7 s | 651.9 MB (640.4 / 0 / 11.5 M) | 110,584 | 716.4 s | 602.4 MB (591.3 / 0 / 11.1 M) | 93,053 | 0.0 MB / 4.9 s |
| **Iceberg v3 DV** | 724.6 s | 681.3 MB (300.9 / 368.8 / 11.5 M) | 111,439 | 646.7 s | 373.0 MB (282.5 / 79.2 / 11.3 M) | 93,481 | 0.1 MB / 5.1 s |
| **Iceberg v3 S3A** | 875.2 s | 681.4 MB (300.9 / 368.9 / 11.6 M) | 165,655 | 668.4 s | 373.2 MB (282.6 / 79.3 / 11.3 M) | 130,322 | 0.1 MB / 6.4 s |
| **DuckLake Puffin** | 1,781.6 s | **31.03 GB** (287.6 M / 30.74 G / 0) | 115,914 | 1,462.7 s | **7.44 GB** (290.5 M / 7.15 G / 0) | 66,049 | 6.5 MB / 5.6 s |
| **DuckLake Inline** | **525.2 s** | **0.0 MB** (0 / 0 / 0) | 2,420 | **375.3 s** | **0.0 MB** (0 / 0 / 0) | 758 | **6.94 GB** / **49.4 s** |

*Boundary note: for `Delta CoW`, the headline figure is already `DML + VACUUM`, followed in parentheses by `(pure DML / 20 VACUUMs)`; those `VACUUM` runs issued an extra 19,676 (C1) and 3,572 (C2) S3 requests outside `DML Reqs`. The `meta` column aggregates `.json`, `.avro`, and `.other`, and compaction runs each engine's native rewrite policy.*

![Where Mutability Cost Actually Lives at 0 ms: stratified S3 PUT traffic, S3 DML HTTP requests, historical Puffin stock, and PostgreSQL global WAL across C1 Uniform and C2 Lomax.](/assets/posts/lakehouse-mutability/02-where-cost-lives-en.svg)

Four findings jump straight off the proxy logs and PostgreSQL accounting:

1. **Locality dominates Copy-on-Write.** Moving from `uniform` to `lomax_recency` dropped `delta_cow` from 164.80 GB and 2h 48m (`10,072.3 s` DML+`VACUUM`, or `9,498.3 s` pure DML) down to 21.60 GB and 20.4 min (`1,225.4 s` DML+`VACUUM`, or `1,075.5 s` pure DML) — **7.63× fewer bytes and 8.22× faster with maintenance** (`8.83×` on pure DML) — while preserving the cleanest pre-compaction read latency in `lomax` (287 ms cold `Q2`).
2. **Delta DV and Iceberg v3 DV converge on bitmap volume — DuckLake's experimental Puffin mode amplifies across three layers.** Under `uniform`, cumulative DV `PUT` traffic was nearly identical between `delta_dv` (370.8 MB `.bin`) and `iceberg_v3_dv` (368.8 MB `.puffin`), reflecting that both embed portable `Roaring64Bitmap` payloads inside their own container framing. Meanwhile, `ducklake_puffin` (exercising DuckLake 1.1's experimental `WRITE_DELETION_VECTORS` option with `DATA_INLINING_ROW_LIMIT = 0`) wrote **30.74 GB of `.puffin` files in C1** (**83.35×** Iceberg v3) and **7.15 GB in C2** (**90.22×**). Raw logs decompose that figure into three multiplicative factors: (i) **~2.0× intra-batch rewrite-and-delete in our harness** (executing `DELETE` followed by `UPDATE` writes and immediately deletes an intermediate `.puffin` inside the same batch — `8,251` `DELETE .puffin` calls in C3, reducing stored S3 stock to **15.38 GB across 16,300 `.puffin` objects in C1** and **3.66 GB in C3**); (ii) **~40× historical snapshot retention** without expiration; and (iii) **`O(K)` multi-snapshot growth of each active Puffin** (reaching `6.58 MB` for a single 500k-row data file at commit 100, totaling `375.3 MB` of active Puffins in C1 vs. Iceberg v3's `4.88 MB`).
3. **What `ducklake_inline`'s "0 S3 PUT" eliminates, shifts, and defers.** Data inlining delivered the fastest writes at 0 ms (525.2 s in C1, 375.3 s in C2) with 0 B of S3 `PUT` payload: it genuinely **eliminates** tens of thousands of per-commit S3 round-trips, **shifts** transactional durability onto PostgreSQL, and **defers** Parquet generation until flush. Across 100 commits, `ducklake_inlined_data_1_1` accumulated exactly **5,120,000 total logical row versions** in both C1 (`232 B/version`, `4.68M` live rows in `1,189.3 MB` = `254 B/live row`) and C2 (`247 B/version`). In C2 (`lomax`), because hot rows are updated repeatedly, **4,149,924 versions (81.1%) were logically closed** (`_ducklake_end_snapshot IS NOT NULL`), leaving `970,076` live rows inside `1,266.4 MB` (**1,305 B/live row** — a **5.28× ratio explained ~94% by DuckLake's intentional snapshot history**, while those `4.15M` row-closing updates pushed global PostgreSQL WAL from `5.12 GB` to **6.94 GB** and accumulated `3.18 billion` sequentially scanned tuples). Furthermore, final compaction emitted another **1.66–2.07 GB of WAL** (80.5 s in C1, 49.4 s in C2) and left **1.26 GB allocated on disk even with 0 live rows** until `VACUUM FULL`.
4. **The hidden bomb sitting in `delta_dv`'s request count.** Even at 0 ms, `delta_dv` fired **1,461,735 S3 DML requests in C1** and **1,248,596 in C2** (`195.1` requests per `1,000` logical mutations, vs. `14.6` in `iceberg_v3_dv`). Inside Iceberg v3 itself, simply switching `S3FileIO` to `HadoopFileIO/S3A` raised S3 requests by **+48.7% in C1** and **+39.4% in C2** for virtually identical bytes (< 0.05% difference), yet barely moved wall time at 0 ms (+3.36% in C2).

At 0 ms on loopback, 1.25 million HTTP requests are cheap. Now add 25 ms of cloud object-storage latency.

---

## The Read-Debt Curve — and how 25 ms of S3 latency flips everything

Before looking at write times under 25 ms, look at what 100 uncompacted commits do to a fresh analytical reader (`Q2`: recent-range aggregation over the hot tail of the table in DuckDB 2.0.1, `total_client_ms` including catalog discovery and attach).

![The Read-Debt Curve: cold DuckDB Q2 latency from commit 0 to 100 and post-compaction recovery at 0 ms (linear) and 25 ms (log scale), plus the LGPD physical deletion gap after REORG.](/assets/posts/lakehouse-mutability/03-debt-and-recovery-en.svg)

At 0 ms (C2, left panel), read debt is annoying but survivable: `delta_dv` climbs smoothly from 200 ms to 3.40 s, `ducklake_puffin` to 2.50 s, `ducklake_inline` to 2.30 s, `iceberg_v3_dv` to 800 ms, while `delta_cow` stays flat at 287 ms.

At **25 ms S3 RTT** (C3, right panel, log scale, ordinal checkpoint spacing), the exact same 100 commits produce a completely different world:

- `delta_dv` cold `Q2` climbs monotonically from 626 ms → 4.71 s (@10) → 19.69 s (@25) → 42.91 s (@50) → **89.708 s (@100)** — **26.39× slower than 0 ms** and **104.19× slower than `delta_cow` (861 ms)**.
- Running `REORG APPLY (PURGE)` (`49.3 s`, rewriting `218.2 MB` and consolidating `764 → 79` active files) drops `delta_dv` cold `Q2` by **86.70×**, back to **1.035 s**.
- `iceberg_v3_dv` climbs mildly from 520 ms to **1.408 s** (1.76× vs. 0 ms) and recovers to 658 ms in 12.1 s (`227.4 MB` rewritten) for two combined reasons: its writer generated **6.45× fewer DVs** than `delta_dv` (`109` across `164` files vs. `703` across `764` files, writing `1` data file per commit vs. `~7` in Delta Spark `MERGE`) and DuckDB reads its single `1.23 MB` Puffin via short parallel `GET 206` ranges (`4.83 MB` transferred) — whereas `delta_dv` also packs its `703` DVs into just **4 `.bin` containers (`7.44 MB`)**, but DuckDB fetches the entire container (`GET 200`) serially (`1.37 GB`).
- `ducklake_puffin` climbs to 4.022 s, then delivers the **fastest post-compaction `Q2` of all seven targets at 25 ms (380 ms)** after 11.6 s (`282.8 MB` rewritten, `164 → 57` files).

Now look at the full paired C2 (0 ms) vs. C3 (25 ms) scorecard on the exact same 32M × 100 `lomax_recency` workload (`PG netem = off`):

| Target (32M × 100 `lomax`) | DML + VAC (0 ms → 25 ms) | Factor | DML S3 Reqs (0 ms vs. 25 ms) | Cold Q2 @100 (0 → 25 ms) | Cold Q2 Post-Comp | Compact C3 (time / PUT) |
|---|---:|---:|---:|---:|---:|---:|
| **Delta CoW (+VAC)** | 1,225.4 s → 1,742.1 s | 1.42× | 87,890 vs. 87,890 | 287 ms → 861 ms | 812 ms | 1.0 s / 0 MB |
| **Delta DV** | **934.4 s → 10,160.0 s** | **10.87×** | **1,248,596 vs. 1,248,594** | **3.40 s → 89.71 s** | 1,035 ms | 49.3 s / 218.2 MB |
| **Iceberg v2 MoR** | 716.4 s → 1,419.9 s | 1.98× | 93,053 vs. 93,056 | 743 ms → 1,261 ms | 736 ms | 19.4 s / 227.6 MB |
| **Iceberg v3 S3FileIO** | **646.7 s → 1,110.6 s** | **1.72×** | 93,481 vs. 93,684 | 800 ms → 1,408 ms | 658 ms | 12.1 s / 227.4 MB |
| **Iceberg v3 S3A** | 668.4 s → 1,457.7 s | 2.18× | 130,322 vs. 130,196 | 749 ms → 1,378 ms | 869 ms | 14.8 s / 227.5 MB |
| **DuckLake Puffin** | 1,462.7 s → 2,349.2 s | 1.61× | 66,049 vs. 66,049 | 2.50 s → 4.02 s | **380 ms** | 11.6 s / 282.8 MB |
| **DuckLake Inline** | **375.3 s → 378.2 s** | **1.01×** | 758 vs. 758 | 2.30 s → 2.71 s | 1,343 ms | 62.6 s / 605.3 MB |

![25 ms of S3 Latency Flips the Ranking: paired 0 ms vs 25 ms DML (+VACUUM) times across all 7 targets, 2M@10 vs 32M@10 vs 32M@100 progression, and DuckDB Q3 vs Q1/Q2 pinned I/O asymmetry.](/assets/posts/lakehouse-mutability/04-cloud-latency-inversion-en.svg)

Look closely at what that paired table establishes — and how it separates protocol, engine implementation, and connector:

1. **In this uncompacted OSS stack, chattiness beats byte volume under cloud latency.** At 0 ms, `delta_dv` beat `delta_cow`+`VACUUM` by 1.31× (934.4 s vs. 1,225.4 s). At 25 ms, firing 1,248,594 DML requests (effective concurrency `3.81×`), `delta_dv` surged **10.87×** to **10,160.0 s (2.82 hours)** and lost to `delta_cow`+`VACUUM` (`1,742.1 s`) by **5.83×** — or **6.62× against CoW pure DML (`1,535.1 s`)** — even though `delta_cow` uploaded **33.6× more payload bytes** (21.60 GB vs. 642.3 MB). In C3's raw logs, **99.9% of `delta_dv`'s 1,248,594 DML requests are `GET`/`HEAD` reads** across its `764` active Parquets and `.bin` containers re-scanned on every `MERGE` (only `1,118`, or `0.09%`, are `PUT`s). That measures the interaction of fragmented `Delta OSS 4.4.1 / Spark 4.0.5` writes, default `Hadoop S3A`, and zero intermediate maintenance — not an inherent ceiling of the Delta protocol nor Databricks Runtime / Photon (where *Auto Compaction*, *Optimized Writes*, and cached native DV readers apply).
2. **Short microbenchmarks hide the flip — and 32M flips by commit 10.** In our 2M × 10 paired dry-run at 25 ms (16 files, 4k-row batches, 12 DVs), `delta_dv` (80.1 s) still beat `delta_cow`+`VACUUM` (91.5 s, though not `delta_cow`'s 71.3 s pure DML). In 32M at 25 ms (64 files, 64k-row batches), **by commit 10 alone (72 DVs)**, `delta_dv` (235.7 s) already trailed `delta_cow` in both pure DML (165.9 s) and DML+`VACUUM` (189.4 s), before blowing out to 5.83× by commit 100. Because 2M and 32M change scale, file count, and batch size together, that progression is not a single-variable causal contrast — it is a concrete warning that 10-commit toy benchmarks on tiny tables can point in the opposite direction of larger tables.
3. **The S3 client tax is real — and isolated inside Iceberg v3.** Switching `S3FileIO` to `HadoopFileIO/S3A` inside the exact same Iceberg v3 implementation added **+347.1 s (+31.25%: 1,110.6 → 1,457.7 s)** and **+38.97% requests (93,684 → 130,196)** at 25 ms — out of `+36,512` extra calls, **98.4% are `+35,928 HEAD` and `+701 LIST` calls** emitted by `S3A 3.4.1`. Even sharing `S3A`, `delta_dv` took **6.97×** longer than `iceberg_v3_s3a` (10,160.0 s vs. 1,457.7 s). That 6.97× compares two complete stacks (planning, `764` vs. `164` active files, 0.06 ms JDBC catalog vs. 25 ms S3 `_delta_log`, and merge execution) without attributing isolated causality to a single layer.
4. **Iceberg v3 delivers a clear cloud advantage over v2.** At 25 ms, `iceberg_v3_dv` used **21.8% less DML time** (`v2/v3 = 1.278×`, 1,110.6 s vs. 1,419.9 s, replacing `5,956` position-delete Parquets with `100` Puffins) and compacted **1.61× faster** (12.1 s vs. 19.4 s for ~227 MB rewritten in both).
5. **In `ducklake_inline`, the net `+0.79%` masks an instructive `n = 1` cancellation.** With `PG netem = off`, `ducklake_inline`'s total DML clock moved from `375.3` to `378.2 s` (`+0.79%`, 758 S3 reqs, 0 B S3 PUT). Opening the sub-timers reveals that reading the 100 CDC batches from S3 (`cdc_load_s`, included inside DuckLake's timer) jumped **+29.6 s (`4.6 → 34.2 s`)**, while the PostgreSQL SQL transaction (`dml_tx_s`) fluctuated **-26.7 s (`370.7 → 344.0 s`, -7.2%)**, accompanied by `6.14 GB` of DML WAL + `1.67 GB` of flush WAL across its `62.6 s` compaction. The transactional path genuinely bypasses S3 writes, but `+0.79%` must not be misread as sub-1% run precision — and in cloud deployments any latency to RDS hits Inline directly.

---

## Under the microscope at `cp=100`: DV read amplification, the 85-second wire timeline, and LGPD

When `delta_dv` cold reads hit ~90 seconds at commit 100 in C3, I refused to treat it as a black-box number. Reconciling C3's 3.66 million raw HTTP lines in `access.jsonl.gz` — cross-checking **DuckDB 2.0.1** against **native Spark 4.0.5** on the exact same snapshots — exposed the exact wire mechanics behind the cliff.

![Forensic Anatomy of DV Read Amplification and the 90-Second Wire Timeline: 6 writer × connector × reader stacks compared on C3 cold Q2 (cp=100, 25 ms) alongside 10-second request buckets proving max_zero_gap = 0 s.](/assets/posts/lakehouse-mutability/06-dv-read-amplification-en.svg)

Defining **DV Request Amplification** as `DV GETs / distinct physical DV containers read` and **DV Payload Amplification** as `wire DV bytes transferred / active physical DV container bytes`, look at what both engines did at `cp=100` under 25 ms:

| Reader Stack (`C3 cp=100`, Cold `Q2`, 25 ms) | Active DV State | Wire HTTP Pattern on DVs | DV Bytes Read | Payload Amp | Cold `Q2` |
|---|---|---|---:|---:|---:|
| **Spark 4.0.5 + `S3FileIO` · Iceberg v3** | 109 DVs / 1 Puffin (1.23 MB) | 115 bounded `GET 206` | **1.58 MB** | **1.29×** | 4.58 s |
| **DuckDB 2.0.1 + `httpfs` · Iceberg v3** | 109 DVs / 1 Puffin (1.23 MB) | 318 short parallel `GET 206` | 4.83 MB | 3.92× | **1.41 s** |
| **DuckDB 2.0.1 + `httpfs` · DuckLake Puffin** | 160 DVs / 160 Puffins (93.5 MB) | 157 `GET 206` (1.0× req/file) | 90.27 MB | 0.97× | 4.02 s |
| **Spark 4.0.5 + `Hadoop S3A` · Iceberg v3** | 109 DVs / 1 Puffin (1.23 MB) | 115 `GET 206` (`offset → EOF`) + 115 `HEAD` | **78.60 MB** | **63.9×** | 4.74 s |
| **Spark 4.0.5 + `Hadoop S3A` · Delta DV** | 703 DVs / 4 `.bin` (7.44 MB) | 700 `GET 206` (`offset → EOF`) + 700 `HEAD` | **567.18 MB** | **76.2×** | **41.65 s** |
| **DuckDB 2.0.1 + `delta-kernel` · Delta DV** | 703 DVs / 4 `.bin` (7.44 MB) | **700 serial full-object `GET 200`** | **1,374.05 MB** | **184.6×** | **89.71 s** |

Two cross-engine controls in this table reshape the architectural takeaway:

- **Same 1.23 MB Puffin, 49.7× more bytes purely from the connector:** in Spark reading Iceberg v3, `S3FileIO` transferred `1.58 MB` (`1.29×`), whereas `Hadoop S3A` transferred `78.60 MB` (`63.9×`) because default sequential `S3A` streams open `Range: bytes=offset-` through object EOF.
- **The `delta_dv` read cliff is not just a DuckDB quirk:** reading the exact same table in **native Spark 4.0.5**, `delta_dv` cold `Q2` took **41.65 s** — **18.0× slower than Spark `delta_cow` (`2.31 s`)**, transferring `567.2 MB` across the `4` `.bin` containers (`76.2×`; on Spark point-lookup `Q1` it hit `89.00 s` and `1,134.7 MB`!). DuckDB's Delta extension (`f41762b37b`) doubles that to **89.71 s** because instead of parallel range reads, it downloads the entire `.bin` container (`GET 200`, `~2 MB` and `p50 = 127 ms` per call) **700 times serially** (`1.37 GB`, `184.6×` on `Q2` and `185.3×` on `Q1`).

### 1. Why warm pinned `Q3` drops from 88.5 s to 2.55 s while `Q1` and `Q2` stay stuck near 90 s

At the same `cp=100`, we measured DuckDB 2.0.1 across cold runs, warm `ATTACH ... (TYPE delta, PIN_SNAPSHOT)` runs (with external file cache `off` and `on`), and a Delta reader-mode comparison (`delta_scan`, `ATTACH`, and `ATTACH PIN_SNAPSHOT`).

| `delta_dv` `cp=100` (703 DVs) | Q1 point (ms) | Q2 range (ms) | Q3 full scan (ms) | Observed S3 I/O per repetition (C3) |
|---|---:|---:|---:|---|
| C2 (0 ms) cold (`total_client_ms`) | 3,371.7 | 3,399.7 | 3,639.7 | 3,470 reqs / 1.547 GB GET on Q3 |
| C2 (0 ms) warm pin, ext. cache `off` | 3,234.5 | 3,222.0 | **981.7** | Q3 drops to 2,745–2,759 reqs / 166–168 MB |
| C2 (0 ms) warm pin, ext. cache `on` | 2,408.2 | 2,352.2 | **194.1** | State reuse on Q3 under pinned snapshot |
| C3 (25 ms) cold (`total_client_ms`) | 90,345.2 | 89,708.0 | 88,518.1 | Q3 cold: 3,471 reqs, 703 GETs `.bin`, 1.547 GB |
| C3 (25 ms) warm pin, ext. cache `off` | 90,052.0 | 89,770.2 | **2,546.7** | **Q3: 0 GETs `.bin`**, 1,995 Parquet `206` + 764 HEADs (166.0 MB) |
| C3 (25 ms) warm pin, ext. cache `on` | 86,610.0 | 86,263.1 | **721.7** | **Q3: 0 GETs** + 764 HEADs; **Q1/Q2: 3 Parquet GETs, yet 703/700 `.bin` GETs** |
| C3 `delta_scan` warm (`nocache`) | 90,318.3 | 89,264.2 | 87,983.7 | 703 GETs `.bin` repeated on every query |
| C3 `ATTACH` recovered (`--queries`)† | 89,760.3 | 89,414.7 | 88,186.2 | 703 GETs `.bin` repeated on Q3 without pin |
| C3 `ATTACH PIN` recovered (`--queries`)† | 89,753.5 | 89,210.5 | **2,553.2** | Q2: 4,353 reqs (700 GETs `.bin`); Q3: 2,759 reqs (**0 GETs `.bin`**) |

*† Methodological note: recovered `ATTACH` (`attach_ms = 0.29 ms`) and `ATTACH PIN` (`attach_ms = 0.60 ms`) in C3 executed one query per isolated DuckDB connection via `--queries` and are reported as descriptive observations of completed runs.*

Under `ATTACH ... PIN_SNAPSHOT` (noting the operational trade-off: `PIN_SNAPSHOT` freezes a static table version, trading data freshness for metadata reuse), **warm `Q3` issued zero `.bin` GETs across all five repetitions**, dropping from 88.5 s to **2.55 s (`nocache`)** and **721.7 ms (`cached`, zero GETs and 1 validation `HEAD` across each of the 764 active Parquets)**.

On `Q1` and `Q2` — queries carrying `WHERE` predicates — DuckDB's external file cache worked properly for Parquet blocks (`2,917 → 3` Parquet GETs on `warm_cached` `Q2`, saving ~3.5 s), yet the Delta extension kept re-issuing `GET 200` on `0101.json` plus **703/700 serial `GET 200` calls on `.bin` files** through its own `object_store` HTTP client — a pattern consistent with filter-pushdown snapshot replay reported in `duckdb/duckdb-delta#417` (scheduled for direct causal isolation via `PUSHDOWN_FILTERS` in Part 2).

### 2. The 85-second event: a consequence of 700 serial `.bin` GETs, not an idle stall (RFC 9110 §14.1.2)

During `delta_dv` `cp=100` under 25 ms, the raw C3 proxy log recorded **16 `GET 400` responses** on `delta_dv/_delta_log/00000000000000000101.json` — **all strictly outside every published window** — each arriving **84–86 s** after an initial `GET 200` on that key (`1,302,396 B`), while successful published queries (`Q1`, `Q2`, `Q3`) showed a `200 → 206` pair at that same ~85 s mark.

A critical adversarial question followed: *could an 85-second idle timeout stall be artificially inflating the ~90-second query latencies?* Reconstructing the second-by-second wire timeline of `access.jsonl.gz` (Figure 6B) refutes that directly:

- **Zero idle seconds (`max_zero_gap = 0 s`):** across every ~90 s query and across the ~85 s preceding all 16 `GET 400`s, the client continuously completes **71–97 serial `.bin` `GET 200`s every 10 seconds** (`700` calls × `~121 ms` mean ≈ `85 s`) while holding open its stream on `0101.json` (whose bytes `nginx` already buffered from upstream in `0.08–0.23 s`). Queries finishing under 85 s (`cp=10/25/50` at `4.7/19.7/42.9 s` and pinned `Q3` at `2.55 s`) trigger **zero** `206` and **zero** `400` responses.
- **The `206` tail resume takes 26 ms (0.03% of query time):** upon crossing ~85 s in cold `Q2`, the `GET 206` resume fetches the remaining `117,845 B` tail of `0101.json` in **26 ms**, immediately unlocking the final 5-second (`85–90 s`) parallel burst of **3,651 Parquet requests** (`2,944 GET 206` + `707 HEAD`, effective concurrency `>20×`).
- **Why exact EOF produces `HTTP 400`:** in our lab diagnostics, when stream closure happens after all `1,302,396 B` have already been read, the client's resume attempt sends `Range: bytes=1302396-1302395` (`first-pos > last-pos`), which violates **RFC 9110 §14.1.2** and causes `RustFS 1.0.7` to return `400 InvalidArgument`. Raising `nginx` `send_timeout` and `keepalive_timeout` to `300s` still produced `200 → 206` at 85 s; isolating which layer (`object_store`/`reqwest`/TCP/upstream) closes the 85-second stream is queued for minimal reproduction in Part 2.

### 3. Read recovery is not physical deletion (the LGPD/GDPR trap)

In LSM-style storage, **Lethe** (Sarkar et al., SIGMOD 2020) highlighted a regulatory hazard that Lakehouse teams routinely underestimate: logical deletes do not erase personal data from storage.

In C3, running `REORG APPLY (PURGE)` on `delta_dv` took **49.3 s** (`218.2 MB` rewritten), reduced `active_delete_vectors` from **703 to 0**, and dropped `Q2` from `89.708 s` to `1.035 s` — saving `88.7 s` on a single cold `Q2` at that degraded state (illustrating the magnitude of commit-100 debt without establishing an optimal production `T*` schedule). If you only watch query dashboards, the problem looks solved. Now inspect the physical S3 bucket before and after `REORG`:

- **Before `REORG`:** `1,178` objects (`2,210.3 MB`), with `764` active Parquets and `198` `.bin` files (`297.8 MB`).
- **After `REORG`:** `1,198` objects (`2,428.6 MB`), of which only `79` Parquets (`1,542.3 MB`) are active — S3 still physically retains **713 unreferenced historical `.parquet` files (`521.3 MB`) holding the logically deleted rows**, alongside the exact same **198 `.bin` bitmap files (`297.8 MB`)**.

Removing those objects from the bucket requires the next garbage-collection stage (`VACUUM` in Delta; `expire_snapshots` — complemented periodically by `remove_orphan_files` for failed-write orphans — in Iceberg), subject to safe concurrent-reader retention windows (`RETAIN 0 HOURS` is strictly an isolated lab control, never a production setting). Even after `VACUUM`, end-to-end erasure under LGPD/GDPR — usefully framed as **Delete Persistence Latency** (`t_physical_erasure - t_logical_delete`) — still depends on S3 object versioning, cross-region replicas, immutable backups, and applicable legal retention grounds.

---

## Qualitative architectural decision matrix

I am deliberately not publishing magic numeric cutoffs like *"switch formats at `p = 0.8%`"* — we did not sweep every `(p, locality, RTT, read_rate)` point in this first article, and fabricating thresholds is how bad engineering folklore gets born. Instead, here is a **qualitative decision matrix anchored in our observed regimes (C0–C3)** — explicitly separating the three directly measured quadrants from the directional `C1 + C3` inference for scattered mutations under cloud latency (`C4`, scheduled for Part 2):

![Qualitative Architecture Decision Matrix anchored in observed C0–C3 regimes, distinguishing measured cells from C1+C3 inference alongside three operational rules for LGPD deletion, S3 clients, and catalog DB observability.](/assets/posts/lakehouse-mutability/05-architecture-decision-matrix-en.svg)

If you remember only three operational checks from this entire benchmark, make them these:

1. **Measure spatial locality before choosing CoW vs. MoR.** Knowing your table's churn rate `p` without knowing how many physical files those mutations touch is flying blind. When the vast majority of mutations hit a small set of recent files or well-clustered ranges (as in our `12.5%` hot `lomax_recency` window), CoW with regular maintenance stays highly competitive and free of DV read debt — trading off *time travel* depth when paired with frequent `VACUUM`.
2. **Audit the S3 client and commit chattiness, not just the file format.** Switching `S3FileIO → HadoopFileIO/S3A` inside the exact same Iceberg v3 table cost `+31.25%` DML wall time, `+38.97%` HTTP requests, and `49.7×` more Puffin bytes read on cold `Q2` at 25 ms. On cloud object storage, round-trips and `Range` policy dominate raw byte volume far earlier than loopback tests reveal.
3. **Treat compaction + expiration as one pipeline, and monitor the catalog DB.** `REORG PURGE` restores reads without deleting physical files (`713` obsolete Parquets totaling `521.3 MB` + `198 .bin` files remain on S3 until `VACUUM`). And any "zero S3 PUT" design like DuckLake Inline must be budgeted against catalog WAL (`6.14 GB` DML + `1.67 GB` flush), post-flush table retention (`1.26 GB` until `VACUUM FULL`), and flush pauses (`62.6 s`).

---

## Limitations and further experiments

Every rigorous benchmark separates what it proved from what remains bounded by experimental design:

- **Single realization (`n = 1`) and fixed target ordering:** C1, C2, and C3 are single deterministic trajectories on 32M rows; large structural effects (`7.06×`, `8.22×`, `10.87×`, `5.83×`, `184.6×` DV payload amp, `86.7×` recovery) dwarf run-to-run noise (`~5–7%`), whereas fine margins carry no confidence intervals in Part 1.
- **Operational asymmetry & internal validity:** `delta_cow` executed `VACUUM RETAIN 0 HOURS` every 5 commits to fit within the sandbox disk (forfeiting *time travel*, while MoR/Inline targets retained all 100 snapshots); final `Q2` selectivity differed slightly across distributions (`11.80%` in C1 vs. `8.20%` in C2/C3 due to net `D > I`); and container cgroup ceilings on `bench-duckdb`/`bench-rustfs` were raised at runtime during C1 without altering `SET memory_limit = '5GB'` or `code_sha256`.
- **Construct validity:** wall-clock time does not map 1:1 to cloud dollar bills; `pg_wal_lsn_diff` measures global PostgreSQL instance WAL; and `ducklake_inline`'s net `+0.79%` combines `+29.6 s` of S3 CDC batch loading with `-26.7 s` of PG transaction variance under `PG netem = off`.
- **Controlled network & single-node OSS scope:** `RustFS 1.0.7` behind FIFO `tc netem` isolates constant RTT sensitivity without modeling `p99` jitter tails, TLS handshakes, or S3 `503 SlowDown` prefix throttling, on one 8 vCPU / 16 GiB KVM node running pinned OSS versions (Delta 4.4.1, Iceberg 1.12.0, DuckLake 1.1, Spark 4.0.5, DuckDB 2.0.1, PostgreSQL 17.12) — outside distributed clusters, multi-writer OCC contention, and proprietary managed runtimes (Databricks Photon, Snowflake).

All code, Docker digests, automated article-claim verifier (`scripts/verify_article_claims.py`), independent auditor (`scripts/audit_artifacts.py --require-article-v1-pack` → `18 OK | 0 WARN | 0 FAIL`), and deterministic 6-SVG generator (`scripts/generate_editorial_svgs.py`) live in [lakehouse-mutability-bench](https://github.com/guitarsmile/lakehouse-mutability-bench). **Part 2** prioritizes the `S3 × PostgreSQL` latency grid (C6), balanced 3-replicate runs (C8), causal microbenchmarks for `PUSHDOWN_FILTERS`, the 85-second stream resume, and `S3A fadvise=random`, followed by independent `T ∈ {10, 25, 50, 100}` horizons for `T*` (C7), `uniform` at 25 ms (C4), and 100M-row verification (C5).

---

## Closing

Modern Lakehouse formats look simple on architecture slides because slides hide two physical realities: **file occupancy** and **HTTP round-trips**. At 0 ms on a laptop, chattiness is invisible and Deletion Vectors look like free lunch. Add 25 ms of cloud latency across 100 commits on a default OSS stack, and the ranking flips by 5.83×, a single connector choice costs +31.25% in DML time and 49.7× in DV read bytes, "zero S3 writes" turns into 6.14 GB of PostgreSQL WAL, and a compaction command that fixes query latency still leaves 521.3 MB of obsolete Parquet files holding deleted rows (plus 297.8 MB of `.bin` bitmaps) waiting for `VACUUM` on S3.

*Good data architecture is rarely about picking the newest table format. It is about knowing where your mutations land, counting the network round-trips, and checking where the cost actually went.*

---

## Primary references and specifications

- **Yao, S. B. (1977).** *Approximating Block Accesses in Database Organizations.* Communications of the ACM, 20(4), 260–261. [doi:10.1145/359461.359475](https://doi.org/10.1145/359461.359475)
- **Cárdenas, A. F. (1975).** *Analysis and Performance of Inverted Data Base Structures.* Communications of the ACM, 18(5), 253–263. [doi:10.1145/360762.360767](https://doi.org/10.1145/360762.360767)
- **Christodoulakis, S. (1983).** *Estimating Block Transfers and Join Sizes.* ACM SIGMOD Record, 13(4), 40–54. [doi:10.1145/582192.582203](https://doi.org/10.1145/582192.582203)
- **Christodoulakis, S. (1984).** *Implications of Certain Assumptions in Database Performance Evaluation.* ACM Transactions on Database Systems, 9(2), 163–186. [doi:10.1145/329.318578](https://doi.org/10.1145/329.318578)
- **Severance, D. G., & Lohman, G. M. (1976).** *Differential Files: Their Application to the Maintenance of Large Databases.* ACM Transactions on Database Systems, 1(3), 256–267. [doi:10.1145/320473.320484](https://doi.org/10.1145/320473.320484)
- **Héman, S., Nes, N., Zukowski, M., & Boncz, P. (2010).** *Positional Update Handling in Column Stores.* Proceedings of the 2010 ACM SIGMOD International Conference on Management of Data, 543–554. [doi:10.1145/1807167.1807227](https://doi.org/10.1145/1807167.1807227)
- **Shneiderman, B. (1973).** *Optimum Data Base Reorganization Points.* Communications of the ACM, 16(6), 362–365. [doi:10.1145/362534.362545](https://doi.org/10.1145/362534.362545)
- **Athanassoulis, M., Kester, M. S., Maas, L. M., Stoica, R., Idreos, S., Ailamaki, A., & Callaghan, M. (2016).** *Designing Access Methods: The RUM Conjecture.* Proceedings of the 19th International Conference on Extending Database Technology (EDBT), 461–466. [doi:10.5441/002/edbt.2016.42](https://doi.org/10.5441/002/edbt.2016.42)
- **Sarkar, S., Papon, T. I., Staratzis, D., & Athanassoulis, M. (2020).** *Lethe: A Tunable Delete-Aware LSM Engine.* Proceedings of the 2020 ACM SIGMOD International Conference on Management of Data, 893–908. [doi:10.1145/3318464.3389757](https://doi.org/10.1145/3318464.3389757)
- **Fielding, R., Nottingham, M., & Reschke, J. (2022).** *RFC 9110: HTTP Semantics — Section 14.1.2 (Byte Ranges).* IETF. [rfc-editor.org/rfc/rfc9110#section-14.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-14.1.2)
- **Protocol specifications:** [Delta Transaction Log Protocol v4.4.1 (Deletion Vectors)](https://github.com/delta-io/delta/blob/v4.4.1/PROTOCOL.md#deletion-vectors) · [Apache Iceberg Table Spec v3 & Puffin Spec](https://iceberg.apache.org/spec/#deletion-vectors) · [DuckLake 1.1 Specification](https://ducklake.select/docs/stable/specification/introduction)
