---
title: Muse Glimmer 1.5 vs. Qwen4 MoE under a 12 GiB VRAM ceiling
translation_key: glimmer-12gb
topic: ai
date: 2026-12-26
slug: muse-glimmer-15-vs-qwen4-moe-12gb-vram-limit
tags: Local AI, Muse Glimmer 1.5, Qwen4, MoE, Speculative Decoding, Quantization, llama.cpp, Basalt, GPU, Performance
og_image: /assets/posts/glimmer-12gb/og-en.png
summary: On a 12 GiB card, a 49 tok/s model answered 12 document questions ahead of an 80 tok/s one. In coding, its lead came down to a single task.
abstract: I compared Muse Glimmer 1.5, a dense model, with Qwen4-35B-A3B, an MoE, on a 12 GiB RTX 5070. Inside the same llama.cpp, Glimmer compressed to 3.08 bits per parameter generated 49 tok/s and answered 12 document questions in 68.0 s. Qwen4, at 80 tok/s, took 79.1 s because it wrote more and read the prompts more slowly. Glimmer, however, used about 2.4 times the GPU energy. On the three coding tasks both models solved, Qwen4 was 22% faster. On Basalt, the same Qwen4 reached 266 tok/s.
---

## When 49.01 tok/s finishes ahead of 79.94 tok/s, and when it does not

On December 18, 2026, Meta released **Muse Glimmer 1.5** under Apache 2.0: a `~29.6B`-parameter multimodal model (**`27.85 billion` dense text parameters** across `52` layers + a `~1.8B` `ViT-G/14` vision encoder). It ships with official **INT4** checkpoints trained with *Quantization-Aware Distillation* (QAD), a non-causal `1.75 GiB` **DFlash-2** speculative drafter (`2.77B`, `5` layers), and hybrid `3:1` sliding-window attention that contains KV cache growth. Meta also says it reasons with fewer tokens. This test checks that claim on a small scale.

Anyone running local inference on a **12 GiB VRAM** card — such as an engineering desktop built around an **NVIDIA GeForce RTX 5070** (`12,227 MiB` total, `~11.94 GiB`) — immediately hits an arithmetic boundary. At `INT4-Q4_K` (`4.51` effective bits per parameter across the full GGUF file), Glimmer 1.5's text weights alone occupy **14.61 GiB**. They do not fit entirely in VRAM.

In my earlier [local offline AI assistant study](/en/posts/offline-local-ai-assistant-rag-measurement/), I navigated that 12 GiB ceiling by adopting a **Sparse Mixture-of-Experts (`Qwen4-35B-A3B`)** model: its `Q4_K_M` checkpoint holds `56.38B` total tensor elements (`35.88B` MoE/attention backbone + `20.50B` in the *Per-Layer N-gram Embedding* `PLE` block), while activating only **`~3.8 billion` parameters per token**. That raised a concrete systems question: how does a **`27.85B` dense text** model behave on the exact same 12 GiB card — and across the three viable execution paths (hybrid GPU+DDR5 split, `DFlash-2` speculative batch verification, or mixed dynamic `UD-IQ2_XXS` quantization at `3.08 BPW`), when does writing less make up for generating more slowly?

I ran five campaigns (`C0`–`C4`), with `222` measurements and `0 B` of swap. `C1` speed runs followed a `5×5` Latin square, and `C2` code ran in a `bwrap --unshare-all` sandbox. Three results stand out:

- **On document questions, the model that was slower per token finished first.** In the same `llama.cpp b13636` binary, `Qwen4-35B-A3B Q4_K_M` generates **`63.1%` more tokens per second** on `W1` (`79.94` vs. `49.01 tok/s`). On `C3`, with 12 questions and a `640`-token cap, both scored **`12/12`**, but **Glimmer 1.5 `UD-IQ2_XXS` (`53/53` GPU layers) finished in `68.0 s` versus `79.1 s` (`14.0%` less time)**. It emitted **`44.9%` fewer tokens** (`3,063` vs. `5,564`; Qwen4 wrote `1.82×` as many) and read the prompts faster. The price was about `2.4×` the GPU energy.
- **In coding, Glimmer's lead comes from a single task.** On `C2`, with four tasks and `24` hidden tests, Glimmer `IQ2` passed **`4/4`** in `117.1 s`, and Qwen4 GGUF passed `3/4` in `186.9 s`. On the three tasks both solved, however, Qwen4 was faster: **`73.3 s` versus `94.2 s`**. The total flips because it spent `113.6 s` and `7,537` thinking tokens on the fourth task without finishing it.
- **With Blackwell-native `NVFP4` and resident caching (`Basalt v0.10.0`), the MoE pulls away.** **`Qwen4-35B-A3B NVFP4 + DFlash-2`** sustained **`265.87 tok/s`** on `W1`, read `34,692` tokens in **`2.65 s`** (`13,081.8 tok/s`), passed **`4/4`** `C2` tasks in **`36.2 s`** (`15.0×` over split Glimmer `INT4` and `3.24×` over Glimmer `IQ2`), scored **`12/12`** on `C3` in **`20.7 s`**, and completed **`4/4`** `C4` chart inspections in **`9.7 s`**.

![The 12 GiB VRAM Cliff: fixed-budget decode throughput (W1, 5×5 position-balanced Latin square, 0 B swap-in / 0 B swap-out), peak VRAM, median GPU power draw, and single-card budget infeasibility for the dense NVFP4 bundle.](/assets/posts/glimmer-12gb/01-vram-bandwidth-cliff-en.svg)

`Tokens per second` only measures conveyor-belt speed. **Time to a verified answer is prompt reading plus time per token multiplied by tokens emitted.**

---

## Memory-hierarchy sensitivity model: GDDR7 vs. DDR5 under 12 GiB

Single-stream (`batch = 1`) autoregressive decoding exhibits low arithmetic intensity and strong sensitivity to **memory bandwidth** (Williams, Waterman & Patterson, 2009). On the evaluated workstation (**AMD Ryzen 7 9800X3D**, `59.2 GiB` usable dual-channel DDR5, and **NVIDIA GeForce RTX 5070** Blackwell `sm_120` with `12,227 MiB` GDDR7 at `250 W` TDP), the two memory tiers sit nearly an order of magnitude apart (`GB/s = 10⁹ B/s`, `MiB = 2²⁰ B`, `GiB = 2³⁰ B`):

- **GDDR7 on the RTX 5070:** `672.0 GB/s` nominal bandwidth.
- **Dual-channel DDR5 on the host:** `72.0 GB/s` sustained read, a value assumed by the model. I did not measure this machine's bandwidth in the campaign.

When a dense model overflows VRAM and splits layers sequentially between GPU buffers (`B_vram`) and host-mapped DDR5 buffers (`B_ram`), a first-order sensitivity model approximates the illustrative upper throughput bound from minimum transfer times:

```text
T_step  ≳  (B_vram / BW_gddr7) + (B_ram / BW_ddr5)
tok/s   ≲  k / T_step
```

where `k = 1` without speculation (or `k > 1` accepted tokens per batched verification pass, abstracting away kernel-launch overhead, KV scans, and `96 MiB` 3D V-Cache reuse). Crossing binary `GGUF v3` tensor headers with server logs clarifies three structural behaviors:

1. **Single-GPU admission budget in `Basalt v0.10.0` (`NVFP4`).** Across Glimmer 1.5's `52` text layers (`27,854,794,240` elements, with the vision encoder unloaded in text cells), `100%` of text weights fire on every token. Per `Basalt v0.10.0`'s official Glimmer documentation, `Muse-Glimmer-1.5-30B-NVFP4.basalt` requires **`14.6 GiB` of dense weights on the primary GPU** plus **`1.74 GiB` for the `DFlash-2` drafter** — making single-card startup infeasible by documented budget on an `11.94 GiB` RTX 5070 without multi-GPU `--gpu-mode split` (infeasibility established from documented runtime budget; live admission was not probed in this campaign). Conversely, **`Qwen4-35B-A3B-NVFP4.basalt`** (`32.02 GiB` on disk) activates a sparse slice per token, logging `8.3–8.4 GiB` in CUDA (`10,804 MiB` total `nvidia-smi` peak), `14.1–14.2 GiB` in RAM at `16k` context (up to `16.7 GiB` at `36k`), and `10.7 GiB` for the resident n-gram table (`--ple-io ram`) while sustaining **`265.87 tok/s`** on `W1`.
2. **The 19-layer DDR5 tail brake.** In `llama.cpp b13636`, `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` (`14.61 GiB`, **`4.51 BPW`**) places **`34` of `53` layers** (`52` blocks + output head) in GDDR7 (`9,291.43 MiB`) and maps **`5,655.65 MiB` (`19` layers)** in DDR5. Under the illustrative first-order calculation, streaming `5,655.65 MiB` at `72.0 GB/s` requires `~82.37 ms` versus `~14.50 ms` for the GDDR7 portion (`illustrative ceiling ≈ 10.32 tok/s`). Empirically, both `W1` and `W2` delivered **`9.48 tok/s`** at **`61.5 W`** median GPU power.
3. **Why `33.60 GiB` of Qwen4 GGUF runs `8.43×` faster in the same `llama.cpp` binary.** `qwen4-35b-a3b-q4_K_M.gguf` (`33.60 GiB`, **`5.12 BPW`**) keeps `42/42` attention/shared layers on GPU (`9,070.24 MiB`) and maps `24,794.85 MiB` on CPU (`-ncmoe 24`). Crucially, `13,428.04 MiB` of that CPU buffer holds the `per_layer_token_embd` (`PLE`) table, from which each token reads only `16` rows chosen by the last two or three tokens, while MoE layers read only `8` of `256` routed experts — sustaining **`79.94 tok/s`** on `W1` at `88.6 W`.

---

## Experimental design, targets, and isolation contract (`Contract v1.1`)

Following the verification discipline from my [Lakehouse mutability study](/en/posts/lakehouse-mutability-locality-cloud-latency/), all `C0`–`C4` cells of [glimmer-12gb-bench](https://github.com/guitarsmile/glimmer-12gb-bench) ran in a single continuous non-resumed session (`resumed = false`, `code_sha256 = 909373fd17469497...` across `14` tracked files, with all `7` required checkpoints and `3` runtime archives verified by 64-hex SHA-256 and independently audited with `34 OK | 0 WARN | 0 FAIL`):

| Target ID | Architecture & Checkpoint (`GGUF v3` / `Basalt`) | Engine | Uniform Placement (`16k`–`36k`) | GPU / CPU Buffers (`MiB`) |
|---|---|---|---|---:|
| **`glimmer15_int4_nodraft`** | Glimmer 1.5 (`27.85B` text) · Meta `INT4-Q4_K` (`14.61 GiB`, `4.51 BPW`) | `llama.cpp b13636` | `34 / 53` GPU | `9,291.4` / `5,655.7` |
| **`glimmer15_int4_dflash`** | Glimmer 1.5 `INT4-Q4_K` + **`DFlash-2` (`2.77B`, `1.75 GiB`, `5.44 BPW`)** | `llama.cpp b13636` | `24 / 53` (+`6/6` draft) | `6,694.5 + 1,784.2` / `8,252.6` |
| **`glimmer15_iq2xxs_vram`** | Glimmer 1.5 · Unsloth Dynamic **`UD-IQ2_XXS` (`10.00 GiB`, `3.08 BPW`)** | `llama.cpp b13636` | **`53 / 53` GPU** (`embd` CPU) | `9,679.4` / `551.1` |
| **`qwen4_q4km_moe`** | Qwen4-35B-A3B (`35.88B` + `20.50B` PLE) · `Q4_K_M` (`33.60 GiB`, `5.12 BPW`) | `llama.cpp b13636` | `42 / 42` (`-ncmoe 24`) | `9,070.2` / `24,794.9` |
| **`qwen4_basalt_nvfp4`** | Qwen4-35B-A3B · **`NVFP4` + `DFlash-2`** (`32.02 GiB`) | `Basalt v0.10.0` | Hot cache + draft | `8.4 GiB` CUDA / `14.1G + 10.7G` RAM (`16k`) |

Five points about the method help when reading the numbers:

- **Iso-engine quartet vs. complete `Basalt` configuration:** the first four targets share the exact same `llama.cpp b13636` binary (CUDA `13.5`, NVIDIA driver `595.112.07`, Linux `7.0.0-48-generic`, `-fa on`, `q8_0` KV, `-t 8 -tb 12`, `temperature = 0.0`, `seed = 20261222`, `reasoning_effort = low`, sequential `mmap` pre-read, and advisory `POSIX_FADV_DONTNEED` on teardown). `Basalt v0.10.0` (`--kv int8 --ple-io ram --resident-budget-gib 24`, automatic 7-worker CPU pool, and 8-position `DFlash-2` window vs. 16 on Glimmer) is evaluated as the fastest complete runtime+checkpoint configuration on this platform rather than an isolated single-kernel control.
- **`Basalt` caps reasoning on its own, and `llama.cpp` does not:** to leave room for the answer, it set a thinking cap of `368` of `768` tokens in `C1`, `304` of `640` in `C3`, and `3,056` of `4,096` per turn in `C2`. That cap was reached in `7` of the `10` `C1` speed runs, on one `C4` chart, and on no `C2` task or `C3` question. Keep that in mind when comparing Qwen4 across the two engines.
- **Zero cross-campaign layer fallback (`16k` through `36,864` context):** starting from `862 MiB` idle desktop VRAM and gating every server launch with a full `>512`-token physical `ubatch` prefill probe plus a free-VRAM headroom guard (`>= 220 MiB` at `32k+`), **every target maintained identical GPU layer placement across all cells** — `glimmer15_iq2xxs_vram` kept **`53/53` layers in GDDR7** (with `551.09 MiB` `token_embd.weight` on CPU) across `16k` (`C1` speed & `C3`), `32,768` (`C2`), and `36,864` (`C1` needles).
- **Zero pre-existing swap and zero active swap (`pswpin = 0`, `pswpout = 0`):** per-server fail-closed preflight checks verified that the host's other VM was shut off, the external inference service idle, `54.16 GiB` initial `MemAvailable`, and **`0.0000 GiB` (`0 B`) occupied swap**. Across all **`222` experimental runs** (`C1`–`C4`), `/proc/vmstat` recorded **`0` `pswpin` pages (`0.00 MiB`) and `0` `pswpout` pages (`0.00 MiB`)**.
- **`5×5` Latin square & qualified client SSE metrics:** in `C1`, cyclic schedule `L[r][c] = targets[(r + c) % 5]` (`5` replicates = `50` runs) places each target once in 1st, 2nd, 3rd, 4th, and 5th position. One shared SSE client measures `TTFT` to first event (reasoning, content, or tool call), `effective prefill = prompt_tokens / TTFT`, `decode_tok_s = (completion_tokens - 1) / decode_wall_s`, and `ITL p95` across inter-chunk SSE intervals `> 0.05 ms`. Campaigns `C2`, `C3`, and `C4` ran once per target, in a fixed order.

---

## Speculative batch verification (`DFlash-2`) and mixed `3.08 BPW` quantization

To accelerate Meta's `INT4-Q4_K` checkpoint under 12 GiB VRAM, hosting the `1.75 GiB` `DFlash-2` drafter in GDDR7 (`6/6` layers, `1,784.23 MiB`) required **dropping the target model from `34` to `24` GPU layers** (`6,694.46 MiB` GPU and `8,252.61 MiB` in DDR5).

Why does surrendering 10 GPU layers speed up generation? Under block speculative decoding (`--spec-type draft-dflash2 --spec-draft-n-max 15`), the GPU-resident drafter proposes up to `15` tokens and the `29` DDR5-resident target layers verify up to **`16` positions in one batched `GEMM` pass** instead of `16` serial `GEMV` passes, amortizing DDR5 weight traffic across accepted tokens (Leviathan et al., 2023; Chen et al., 2023).

| Target (`C1` — `5×5` Latin square, `50` runs, `768`-tok fixed budget) | `W1` Code (`tok/s`) | `W2` Fixed-Budget (`tok/s`) | `W1` Speedup vs. INT4 Split | `W1` `ITL p95` (`ms`) | Peak VRAM (`GiB`) | GPU Power (`W`) | Min `MemAvailable` (`GiB`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (`34/53` GPU, no draft)** | **9.48** | **9.48** | 1.00× | 106.81 | 10.59 | 61.5 | 52.92 |
| **Glimmer 1.5 INT4 Split + DFlash-2 (`24/53` GPU)** | **18.23** | **14.16** | **1.92×** | 218.44 *(batch)* | 10.49 | 48.5 | 51.60 |
| **Glimmer 1.5 UD-IQ2_XXS (`53/53` GPU, `3.08 BPW`)** | **49.01** | **48.81** | **5.17×** | **20.80** | 10.98 | **250.0** | 52.78 |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | **79.94** | **79.90*** | **8.43×** | **12.80** | 10.88 | 88.6 | 51.74 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | **265.87** | **253.61** | **28.0×** | 17.61 | 10.55 | 146.3 | 25.27 |

*Notes on `C1` (the asterisk in the table marks Qwen4 GGUF on `W2`): all 50 runs terminated at the `768`-token budget (`finish_reason = length`), with `0.00 MiB` `pswpin` and `0.00 MiB` `pswpout`. On `W2`, `Qwen4` in `llama.cpp` spent `768/768` tokens inside `<think>` across all 5 replicates (`0` visible answer tokens), so `79.90 tok/s` measures raw decode throughput rather than delivered prose. Observed `W1` `min–max` range: `9.23–9.49` (INT4), `17.20–18.37` (DFlash-2), `47.75–49.38` (IQ2), `75.68–80.31` (Qwen4 GGUF), and `256.16–314.31` (Basalt). `MemAvailable` is Linux's host-wide estimate; server-process peak `VmRSS` (`RssAnon`) was `7.12 GiB` (`0.54 GiB`) INT4, `10.12 GiB` (`0.93 GiB`) DFlash-2, `1.40 GiB` (`0.50 GiB`) IQ2, and `18.29 GiB` (`1.62 GiB`) Qwen4 GGUF.*

![DFlash-2 Speculative Batch Amortization on the same Meta INT4-Q4_K target checkpoint: speedup ratios across W2 (1.49×), W1 (1.92×), C3 document QA (2.93×), and C2 agentic coding (2.99×), with zero reduction in observed task pass rates.](/assets/posts/glimmer-12gb/02-dflash-speculative-amortization-en.svg)

`DFlash-2` speedup tracks how many tokens each verification pass yields. On `W2`, that was about `3.1` tokens per pass and a **1.49×** speedup (`9.48 → 14.16 tok/s`). On `W1`, `3.9` tokens and **1.92×** (`9.48 → 18.23 tok/s`). On `C2`, `6.6` tokens (taken from the server logs, which are not in the repository) and **2.99×** over the full cycle (`543.3 → 182.0 s`). On `C3`, `6.9` tokens and **2.93×** (`332.8 → 113.8 s` at `640` tokens; **`3.22×`**, `327.8 → 101.8 s`, at `1,536`). My reading is that answers quoting documents or rewriting existing code are easier to predict than free text. Scores were the same with and without the drafter, although the trajectories are not bit-identical: `4,908` vs. `4,822` tokens on `C2`.

Meanwhile, Unsloth's dynamic **`UD-IQ2_XXS` (`10.00 GiB`)** mixes tensor precisions via an importance matrix, averaging **`3.08 BPW`** across the complete GGUF file. With **`53/53` layers in GDDR7** (`11,239 MiB` peak and `533 MiB` minimum free VRAM in `C1`), the RTX 5070 ran at its power limit, with a **`250.0 W`** median, dropped inter-chunk `ITL p95` to **`20.80 ms`**, and lifted `W1` throughput **5.17×** to **`49.01 tok/s`** (`48.81 tok/s` on `W2`).

---

## Hybrid `3:1 SWA-2048` KV economics (`d_h = 128`) and 2-fact retrieval up to ~32k

Muse Glimmer 1.5's binary `GGUF v3` headers show its hybrid attention geometry: `52` blocks interleaving **`39` local sliding-window layers (`W = 2,048`)** and **`13` global full-context layers** (Beltagy et al., 2020), with `32` query heads, **`2` KV heads (`GQA 16:1`, Ainslie et al., 2023)**, and head dimension **`d_k = d_v = 128`** across every layer.

Setting `M = min(N, 2048)` for sequence length `N`, **theoretical logical KV occupancy** in bytes is:

```text
KV_conv_FP16(N)           =  52 * 2 * 8 * 128 * 2 * N   =  212,992 * N
KV_Glimmer_FP16(N)        =  1,024 * (39 * M + 13 * N)
KV_Glimmer_Q8_0(N)        =    544 * (39 * M + 13 * N)
KV_Glimmer_NVFP4_hyb.(N)  =  1,024 * 39 * M + 288 * 13 * N
```

*(In `Basalt`'s documented hybrid `NVFP4` layout, the `39` local layers stay in `16-bit` = `1,024 B/layer/pos` while the `13` global layers use `NVFP4` = `288 B/layer/pos`; `Q8_0` uses `34 B` per `32` elements = `544 B/layer/pos`.)*

Compared against a conventional `52`-layer `GQA-8` (`d_h = 128`, `FP16`) dense `30B` model, Glimmer 1.5's calculated logical KV occupancy is much smaller:

- **At `32,768` (`32k`) tokens:** from **`6.50 GiB` (`6,656.0 MiB`)** to `494.0 MiB` in `FP16`, `262.4 MiB` in `Q8_0`, and `195.0 MiB` in `NVFP4` (`34.1×`).
- **At `131,072` (`128k`) tokens:** from **`26.00 GiB` (`26,624.0 MiB`)** to **`1.70 GiB` (`1,742.0 MiB`)** in `FP16` (**`15.3×`** smaller), **`925.4 MiB`** in `Q8_0`, and **`546.0 MiB`** in `NVFP4` (**`48.8×`** smaller).
- **At `1,048,576` (`1M`) tokens:** from **`208.00 GiB`** to **`3.73 GiB` (`3,822.0 MiB`)** in `NVFP4` (**`55.7×`** smaller).

These multiples combine two savings: attention and quantization. With both sides in `FP16`, the reduction is `13.5×` at `32k`, `15.3×` at `128k`, and `15.9×` at `1M`. The `GQA-8` reference is hypothetical, and the values are calculated. The longest context I configured was `36,864` tokens, and the `NVFP4` layout requires `Basalt`, which cannot fit Glimmer on this card.

Separating **logical occupancy** from **physical runtime ring allocation**: `Basalt v0.10.0` reserves `4,096`-slot `BF16` circular buffers for the `39` local layers (`156.0 MiB` fixed → `3,900.0 MiB` or **`3.81 GiB`** at `1M` before auxiliary scratch structures), while `llama.cpp b13636` allocated `2,560` SWA cells (`51.80 MiB`) + `36,864` global cells (`248.62 MiB`, totaling `300.42 MiB` in `Q8_0`).

![Logical KV Cache Economics (3:1 SWA-2048 + GQA 16:1, d_h=128) from 8k to 1M tokens and exact anti-contradiction retrieval of 2 distinct facts per depth up to ~32k tokens (40/40 hits).](/assets/posts/glimmer-12gb/03-swa-kv-scaling-and-needles-en.svg)

In `C1`'s fact-retrieval sweep (`ctx = 36,864`, a distinct pair of facts — a 16-hex `GATE-REF-` digest + TCP port `19100..19999` placed at `~22%` and `~71%` block depth — per nominal depth `2k`, `8k`, `16k`, and `32k`, tokenizing to `28,278` Glimmer tokens and `34,692` Qwen4 tokens at `32k`, scored with anti-contradiction grading):

| Target (`C1` 2-Fact Retrieval, `ctx = 36,864`) | GPU Layers | Exact Hits (`2k` / `8k` / `16k` / `32k`) | Effective Prefill @ `~32k` (`tok/s`) | 1st-Event `TTFT` (`s`) | Peak VRAM @ `~32k` (`MiB`) |
|---|---:|:---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (no draft)** | `34 / 53` | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | 861.4 | 32.83 | 10,969.0 |
| **Glimmer 1.5 INT4 Split + DFlash-2** | `24 / 53` | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | 699.9 | 40.40 | 10,655.0 |
| **Glimmer 1.5 UD-IQ2_XXS (`3.08 BPW`)** | **`53 / 53`** | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | **1,550.8** | **18.23** | **11,305.0** |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | `42 / 42` (`-ncmoe 24`) | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | 969.3 | 35.79 | 11,305.0 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | Hot cache | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | **13,081.8** | **2.65** | 10,759.0 |

All five targets retrieved **`40 / 40` exact facts** (`0` contradictory identifiers). Inside `llama.cpp`, Glimmer `UD-IQ2_XXS` (`53/53` GPU) outpaced Qwen4 GGUF on effective prefill (`1,550.8` vs. `969.3 tok/s`, `18.23 s` vs. `35.79 s` `TTFT`), while `Basalt NVFP4` swept `34,692` tokens in **`2.65 s` (`13,081.8 tok/s`)**.

---

## C2 — Unhinted agentic coding: 4/4 versus 3/4, decided by one task

In campaign `C2`, each model received four multi-bug Python modules — **with all `# BUG` hints and explanatory comments stripped** — and operated via `read_file`, `write_file` (allowlisted strictly to the implementation file), and `run_pytest` inside a minimal-root `bwrap --unshare-all --clearenv` sandbox (`/usr`, `/bin`, `/lib*`, `/etc/alternatives` mounted read-only, completely hiding `/home` and `/mnt`). After the agent loop finished, only the candidate implementation file was copied into a fresh clean workspace and graded against **`12` visible tests (`3`/task) and `24` independent hidden oracle tests (`6`/task)**:

- **`t1_ledger_reconciler`:** timezone-aware conversion to UTC calendar dates, `(version, ingested_at)` last-write-wins deduplication, preserving falsy `0.0` fee-waiver amendments, zeroing `cancelled` records, and path containment blocking sibling-prefix and symlink escapes.
- **`t2_wal_frame_parser`:** binary *Write-Ahead Log* parser (`struct >4sIQBHI`, `23`-byte header, oracle-tested with an independent binary packer) requiring `CRC32` excluding the 4-byte `MAGIC` prefix, distinguishing torn EOF headers/CRCs from mid-log corruption (byte `23`), filtering strictly below `max_checkpoint_epoch`, sorting by `(epoch, seq)`, and preserving empty `b""` `PUT` values.
- **`t3_sliding_rate_limiter`:** hierarchical tenant + user sliding-window limiter over `(now - window_s, now]` requiring atomic rejection without polluting the sibling counter when either limit fails, raising `ValueError` on `cost <= 0`, and pruning expired keys.
- **`t4_scd2_batch_merger`:** in-memory `SCD Type 2` micro-batch merger requiring ascending `event_ts` sorting, skipping stale `event_ts < valid_from` arrivals, type-strict JSON equality distinguishing `None`, `""`, `False`, and `0`, deep-copy isolation of nested dicts, and active-index updates within the same batch.

| Target (`C2` — 4 unhinted tasks, `24` hidden oracles, `ctx = 32,768`) | `C2` GPU Placement | Visible Checks | Hidden Oracle | Warm Agent Cycle (`s`) | Speedup vs. INT4 Split | Output Tokens (`Think`) | Tool Calls |
|---|---:|:---:|:---:|---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (no draft)** | `34 / 53` | 4 / 4 | **4 / 4 (100%)** | **543.3** | 1.00× | 4,908 (1,491) | 16 |
| **Glimmer 1.5 INT4 Split + DFlash-2** | `24 / 53` (+draft) | 4 / 4 | **4 / 4 (100%)** | **182.0** | **2.99×** | 4,822 (1,328) | 16 |
| **Glimmer 1.5 UD-IQ2_XXS (`3.08 BPW`)** | **`53 / 53`** | 4 / 4 | **4 / 4 (100%)** | **117.1** | **4.64×** | 5,196 (1,631) | 16 |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | `42 / 42` (`-ncmoe 24`) | 3 / 4 | **3 / 4 (75%)** | **186.9** | **2.91×** | 13,452 (9,318) | 19 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | Hot cache + draft | 4 / 4 | **4 / 4 (100%)** | **36.2** | **15.0×** | 9,713 (4,271) | 18 |

*(Isolated post-run verification in a clean workspace took `0.92–0.93 s` per target, recorded separately from `agent_loop_wall_s`.)*

![Hermetic Agentic Coding Cycle (19/20 tasks passing all 24 hidden oracle checks, 15.0× spread from 543.3 s down to 36.2 s, strictly proportional linear bars, and 53/53 GPU placement on Glimmer IQ2).](/assets/posts/glimmer-12gb/04-agentic-time-to-fix-en.svg)

The total hides what happened task by task:

| Agent time per task (`s`) | Glimmer `IQ2` (`llama.cpp`) | Qwen4 GGUF (`llama.cpp`) | Qwen4 `NVFP4` (`Basalt`) |
|---|---:|---:|---:|
| `T1` ledger | 30.8 | **22.5** | 8.2 |
| `T2` WAL | **31.8** | 34.5 | 9.8 |
| `T3` rate limiter | 31.6 | **16.3** | 4.4 |
| **`T1`–`T3` sum** | 94.2 | **73.3** | 22.3 |
| `T4` SCD2 | **22.9** | 113.6 *(failed)* | 13.9 |

1. **Glimmer did not fail in any of its three configurations (`4/4`, `16` tool calls in each).** Even at `3.08 BPW`, `UD-IQ2_XXS` solved all four tasks on its first edit, with `1,631` thinking tokens. `DFlash-2` accelerated split `INT4` by **`2.99×`** (`543.3 → 182.0 s`). These are four tasks with no original `BF16` model as a reference, so they do not measure quantization loss.
2. **Qwen4 GGUF was `22.2%` faster until it got stuck on `T4`.** The code it submitted already distinguished `False` from `0`. The bug was elsewhere: when creating a new row version, it did not update the active-row index, so the next event for the same key closed the wrong row. The model saw the visible test fail, spent two turns reasoning (`1,711` and `1,470` tokens) without rewriting the file, and on the seventh turn hit the `4,096`-token cap still inside `<think>`. `T4` consumed `7,537` of the campaign's `9,318` thinking tokens. The harness ends a task when a turn finishes without a tool call, so a higher cap could change the outcome.
3. **The same model passed `T4` on `Basalt`.** It needed two edits and `1,866` thinking tokens, without reaching the engine's automatic cap. Overall it completed **`4/4` (`24/24` hidden oracles) in `36.2 s`**, `3.24×` faster than Glimmer `IQ2` and `15.0×` faster than split Glimmer `INT4`. With one run per task, the effects of the engine, the quantization, and chance cannot be separated.

---

## C3 & C4 — The more concise model finishes 14% sooner, at 12/12 on both sides

Campaign **`C3`** evaluates **12 full-context document-grounded QA cases** (all six reference documents supplied in context, with no separate vector retrieval stage), tested under both a constrained **`max_tokens = 640`** primary budget and an unconstrained **`max_tokens = 1,536`** control budget (using boundary-aware semantic validators verified against `12` adversarial counter-proofs, with `100%` full `answer_content` preserved):

| Target (`C3` — 12 document-grounded QA cases, `ctx = 16,384`) | Score (`640`) | Wall `640` (`s`) | Speedup vs. INT4 Split | Emitted Tokens (`Think`) | Mean Tokens / Case | `1,536`-Tok Control (`Score` · `Wall`) |
|---|:---:|---:|---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (`34/53` GPU, no draft)** | 11 / 12* | **332.8** | 1.00× | **3,041** (1,333) | 253.4 | **12 / 12** · 327.8 s |
| **Glimmer 1.5 INT4 Split + DFlash-2 (`24/53` GPU)** | 11 / 12* | **113.8** | **2.93×** | **3,191** (1,437) | 265.9 | **12 / 12** · 101.8 s |
| **Glimmer 1.5 UD-IQ2_XXS (`53/53` GPU, `3.08 BPW`)** | **12 / 12 (100%)** | **68.0** | **4.89×** | **3,063** (1,486) | **255.2** | **12 / 12** · **68.5 s** |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | **12 / 12 (100%)** | **79.1** | **4.21×** | **5,564** (882) | 463.7 *(1.82× IQ2)* | 11 / 12* · 78.2 s |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | **12 / 12 (100%)** | **20.7** | **16.1×** | **5,605** (973) | 467.1 *(1.83× IQ2)* | **12 / 12** · **21.3 s** |

![C3 document QA suite: at identical 12/12 accuracy inside the same llama.cpp b13636 engine, Glimmer 1.5 UD-IQ2_XXS (53/53 GPU, 49.01 tok/s) completes the 12 cases in 14.0% less time than Qwen4-35B-A3B GGUF (79.94 tok/s) and emits 44.9% fewer tokens.](/assets/posts/glimmer-12gb/05-token-efficiency-rag-inversion-en.svg)

The two budgets point in the same direction, with caveats:

1. **The lead was `11.1 s`, and not all of it comes from brevity.** Glimmer 1.5 `UD-IQ2_XXS` finished the 12 cases in `68.01 s` versus `79.09 s` for Qwen4 GGUF. Of those `11.1 s`, `7.7 s` came from generation, where it emitted `44.9%` fewer tokens, and `3.4 s` from reading the prompts faster. Case by case, Glimmer finished first on `9` of the `12` questions.
2. **The faster result used more energy.** The card sat at `250 W` with Glimmer `IQ2` and at `88 W` with Qwen4 GGUF. Multiplying median power by time, the suite used about `17.0 kJ` versus `7.0 kJ`, or `2.4×`. This is a GPU-only estimate: the CPU, which works harder with Qwen4, is left out.
3. **The result held at a `1,536`-token cap.** Without the `3` truncations Qwen4 hit at `640` tokens, all three Glimmer variants scored **`12/12`**, and Glimmer `IQ2` held **`68.50 s` (`3,103` tokens) against Qwen4 GGUF's `78.22 s` (`5,615` tokens — `12.4%` less time and `44.7%` fewer tokens)**, finishing first on `8` of the `12` questions. *(Full-response audit note on the `3` starred misses out of `120` runs, all on `rag_04`: preserved `answer_content` confirms each model computed `11,177 - 620 = 10,557 MiB` and answered `**No**`, missing only the unbolded literal `would not fit` due to Markdown formatting `would **not** fit` / standalone `**No.**`.)*

Completing the experimental matrix, campaign **`C4`** evaluated **`4` deterministic, SHA-256-verified engineering PNG charts** (latency crossover, stacked VRAM admission ceiling, `Shard-3` `p99` regression claim-audit trap, and `Stage-4` DAG bottleneck) across all three vision-capable pipelines:

| Target (`C4` — 4 multimodal technical charts, `ctx = 16,384`, `max = 1,536`) | GPU Placement & Vision Projector | Chart Score | Suite Wall-Clock (`s`) | Emitted Tokens (`Think`) | Peak VRAM (`MiB`) |
|---|---|:---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split + DFlash-2** | `24 / 53` (+`6/6` draft) + `mmproj` INT4 | **4 / 4 (100%)** | **106.0** | 1,323 (831) | 10,534.0 |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | `42 / 42` (`-ncmoe 24`) + `mmproj` BF16 | **4 / 4 (100%)** | **28.2** | 1,556 (1,035) | 11,044.0 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | Hot cache + `--vision dynamic` | **4 / 4 (100%)** | **9.7** | 2,625 (2,024) | 10,786.0 |

All three pipelines scored **`12 / 12` visual inspections (`4/4` each)** while staying at or below `11.05 GiB` peak VRAM (`--no-mmproj-offload` in `llama.cpp` and on-demand `--vision dynamic` in `Basalt`, which finished all four charts in **`9.7 s`**, `10.9×` faster than split `INT4 + DFlash-2`).

---

## Five Linux lab lessons from hardening `Contract v1.1`

Building, independently auditing, and recertifying `glimmer-12gb-bench` yielded five practical rules for reproducible local LLM benchmarks:

1. **Exercise a full `>512`-token physical `ubatch` startup probe with a free-VRAM guard:** a 2-token probe initializes `cublasCreate_v2` but does not instantiate the maximum `n_ubatch = 512` prefill CUDA graph or reserve headroom for `32k+` attention workspaces. Probing `>512` tokens at startup and enforcing `>= 220 MiB` post-probe free VRAM at `32k+` eliminates mid-sweep `cudaGraphInstantiate` OOMs.
2. **Silent `dlopen` fallback between CUDA 13.0 and 13.5:** `llama-b13636` requires symbol `cudaLaunchHostFunc_v2` from **CUDA 13.5** `libcudart`; against CUDA 13.0 libraries, `dlopen("libggml-cuda.so")` fails without crashing startup. Bundling SHA-256-verified `cudart 13.5` and requiring both `CUDA0` and `RTX` in `--list-devices` closes that trap.
3. **Enforce `SwapUsed == 0 B` pre-flight and gate both `pswpin` and `pswpout`:** checking only `pswpout` misses host `pswpin` reads whenever stale desktop pages already sit in swap. Blocking `SwapUsed > 0.05 GiB` before launch delivered `pswpin = 0` and `pswpout = 0` across all `222` windows.
4. **Hermetic `bubblewrap` requires a minimal root, not `--ro-bind / /`:** pairing `--unshare-net` with `--ro-bind / /` isolates networking while leaving `/home` readable inside the sandbox. Mounting only OS system directories under `--unshare-all --clearenv` and grading candidates in a fresh temporary workspace preserves oracle confidentiality.
5. **Preserve `100%` of responses and normalize Unicode typographic punctuation:** tokenizers like Qwen4 frequently emit non-breaking hyphens (`U+2011`, `Shard‑3`) and decimal Markdown tables. Storing complete responses and testing validators against adversarial counter-proofs prevents silent false positives and false negatives alike.

---

## Choosing between Dense and MoE under 12 GiB VRAM

Within the measured boundaries of this workstation (`RTX 5070 12 GiB` + `Ryzen 7 9800X3D`, `temperature = 0.0`, `reasoning_effort = low`):

- **Fastest end-to-end agentic coding, long-prompt prefill (`~35k` tokens in `2.65 s`), and multimodal chart inspection (`9.7 s`):** **`Qwen4-35B-A3B` on `Basalt NVFP4`** (`265.87 tok/s`, `4/4` on `C2` in `36.2 s`, `12/12` on `C3` in `20.7 s`, `4/4` on `C4`), provided the host can give up about `29 GiB` of RAM (`MemAvailable` fell from `54.16` to `25.27 GiB`).
- **Document questions in `llama.cpp` with little RAM to spare:** **`Muse Glimmer 1.5 UD-IQ2_XXS` (`3.08 BPW`, `53/53` GPU)**. The process used `1.40 GiB` of RSS versus `18.29 GiB` for Qwen4 GGUF, delivered `49.01 tok/s` at `20.80 ms` `ITL p95`, and finished `C3` first (`68.0 s` vs. `79.1 s`). If power and heat matter, Qwen4 GGUF uses far less GPU energy.
- **Agentic coding in `llama.cpp`:** this `C2` is not enough to choose. Qwen4 GGUF was faster on the three tasks both solved and failed the fourth, and each task ran only once. Test it on your own.
- **Running Meta's official `INT4-Q4_K` checkpoint on a single 12 GiB GPU:** trading `10` GPU layers (`34 → 24`) to keep the **`1.75 GiB` `DFlash-2`** drafter in GDDR7 cut `C2` agentic time by **2.99× (`182.0 s`, `4/4`)**, and accelerated `C3` by **2.93×–3.22×**. With the drafter, the model also read **`4/4`** charts correctly in `C4`, which I did not run without it.

### Three practical checks {#takeaways}

1. **Measure time to a verified task, and break the total down by task.** On `C3`, `49.01 tok/s` with short answers (`255.2` tokens per case) beat `79.94 tok/s` by `68.0 s` to `79.1 s`. On `C2`, the same kind of total (`117.1 s` to `186.9 s`) hid that Qwen4 won two of the three tasks both models solved and lost everything on the fourth.
2. **When splitting a dense model across GPU and DDR5, trade GPU layers for speculative batch verification.** Lowering `ngl` from `34` to `24` on the RTX 5070 to host `DFlash-2` in VRAM accelerated `W1` by `1.92×`, `C3` by `2.93×`, and `C2` by `2.99×`.
3. **Inspect binary GGUF headers, probe `>512`-token startups, and audit both swap counters.** Extract effective `BPW` and `d_h` directly from checkpoint headers, validate full `ubatch` CUDA graphs on startup, and require `pswpin = pswpout = 0`.

---

## Limitations and threats to validity

The conclusions of this study are bounded by the following constraints:

- **Single-host scope & sample structure:** all measurements reflect one Linux desktop with a `5×5` Latin square (`50` runs) on `C1` speed and a single run (`temperature = 0.0`, `reasoning_effort = low`) per depth in `C1` needles (`20` runs), per task in `C2` (`20` runs), per budget/case in `C3` (`120` runs), and per chart in `C4` (`12` runs). Four Python tasks, twelve full-context document queries, and four engineering charts do not replace multi-repository software benchmarks or end-to-end vector-retrieval RAG evaluations.
- **Sub-4-bit (`3.08 BPW`) quantization generalization:** passing `4/4` systems coding tasks, `12/12` English technical QA cases, and `8/8` needle checks on `UD-IQ2_XXS` shows the model remains useful on these structured tasks. Without running the original in `BF16`, I do not know how much was lost, and nothing here tests open-ended multilingual writing or long arithmetic without tools.
- **Zero temperature did not guarantee repeated answers:** between the two `C3` budgets, with the same question and no truncation, Glimmer `IQ2` repeated its answer in `6` of `12` cases, Qwen4 GGUF in `3` of `9`, and Qwen4 on `Basalt` in `1` of `9`. `Basalt`'s documentation anticipates this variation when experts are split between VRAM and RAM. Small differences in `C2`, `C3`, and `C4` need repeated runs before they become a rule.
- **Settings far from the recommended ones:** for coding and agents, Meta recommends `temperature = 1.0` and `reasoning_effort` at `high` or `xhigh`. I used `0.0` and `low` on both models to keep run time manageable. Other settings change the ratio of thinking to answer and may change the scores.
- **Thinking-token counts:** in `llama.cpp`, the split between thinking and answer tokens is estimated from the character ratio. In `Basalt`, it comes from the server. Token totals are exact in both.

---

## Closing

Under a 12 GiB VRAM ceiling, `tok/s` alone did not predict which model would finish first. On 12 document questions, a dense model at `49.01 tok/s` finished `14.0%` ahead of an MoE at `79.94 tok/s`, with the same score and more GPU energy. In coding, the total favored the same model, but because of one task the other did not finish. And the combination of MoE, `NVFP4`, and a drafter on `Basalt` was the fastest in every campaign, with `265.87 tok/s` on `W1`.

*The next step is to repeat `C2` and `C3` several times and with more tasks. Only then can I tell whether the advantage of short answers belongs to the model or to these 12 questions.*

---

## Primary references and specifications

- **Williams, S., Waterman, A., & Patterson, D. (2009).** *Roofline: An Insightful Visual Performance Model for Multicore Architectures.* Communications of the ACM, 52(4), 65–76. [doi:10.1145/1498765.1498785](https://doi.org/10.1145/1498765.1498785)
- **Leviathan, Y., Kalman, M., & Matias, Y. (2023).** *Fast Inference from Transformers via Speculative Decoding.* Proceedings of ICML 2023, PMLR 202, 19274–19286. [proceedings.mlr.press/v202/leviathan23a](https://proceedings.mlr.press/v202/leviathan23a.html) · [arXiv:2211.17192](https://arxiv.org/abs/2211.17192)
- **Chen, C., Borgeaud, S., Irving, G., Lespiau, J.-B., Sifre, L., & Jumper, J. (2023).** *Accelerating Large Language Model Decoding with Speculative Sampling.* Preprint. [arXiv:2302.01318](https://arxiv.org/abs/2302.01318)
- **Ainslie, J., Lee-Thorp, J., de Jong, M., Zemlyanskiy, Y., Lebrón, F., & Sanghai, S. (2023).** *GQA: Training Generalized Multi-Query Transformer Models from Multi-Head Checkpoints.* Proceedings of EMNLP 2023, 4895–4901. [aclanthology.org/2023.emnlp-main.298](https://aclanthology.org/2023.emnlp-main.298/)
- **Beltagy, I., Peters, M. E., & Cohan, A. (2020).** *Longformer: The Long-Document Transformer.* Preprint. [arXiv:2004.05150](https://arxiv.org/abs/2004.05150)
- **Evaluated checkpoints & technical specifications (December 2026):** [Muse Glimmer 1.5 announcement](https://research.meta.ai/blog/muse-glimmer-1-5) · [Meta Muse Glimmer 1.5 30B GGUF (INT4 QAD & DFlash-2)](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-GGUF) · [Unsloth Muse Glimmer 1.5 Dynamic GGUF (`UD-IQ2_XXS`)](https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF) · [Qwen4 Architecture & PLE Technical Blog](https://huggingface.co/blog/qwen4) · [Qwen4-35B-A3B Basalt NVFP4](https://huggingface.co/jesdga/Qwen4-35B-A3B-Basalt) · [Muse Glimmer Execution Spec in Basalt v0.10.0](https://github.com/jesdga95/basalt/blob/v0.10.0/docs/models/museglimmer.md) · [llama.cpp Release b13636](https://github.com/ggml-org/llama.cpp/releases/tag/b13636) · [Basalt Release v0.10.0](https://github.com/jesdga95/basalt/releases/tag/v0.10.0)
