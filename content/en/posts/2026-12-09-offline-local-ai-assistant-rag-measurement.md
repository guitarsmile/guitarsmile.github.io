---
title: How I evaluated my local AI assistant with 66 questions
translation_key: offline-assistant
topic: ai
date: 2026-12-09
slug: offline-local-ai-assistant-rag-measurement
tags: Local AI, RAG, Ollama, Retrieval, Agents, Security
og_image: /assets/posts/assistente-ia-local/og-en.png
summary: I changed the prompt to fix one question. When I reran the tests, average retrieval quality dropped. I rolled back the change.
abstract: Hybrid search improved retrieval, especially on follow-up questions, at the cost of a longer wait for the first token. I reverted a prompt change meant to fix one question because it hurt overall retrieval. A narrower rule worked better.
---

## Why offline, and why measure

My homelab already had what most companies keep in scattered spreadsheets: runbooks, architecture decisions (ADRs), a living inventory, and operational state, all versioned in Markdown. The question that motivated the assistant was simple: **what if I could talk to my own infrastructure, with citations, without sending anything anywhere?**

The answer could not be "subscribe to a cloud API". Three reasons, in this order:

1. **Sovereignty and privacy:** the questions I ask are about my network, my data, and my studies. None of it leaves my own hardware.
2. **Real availability:** the assistant must work with the main homelab server VM off, without internet, and without quotas.
3. **Engineering, not demo:** the market is full of pretty local-AI demos. I wanted a system **measured like any other software**, with an evaluation set, a retrieval metric, recorded latency, automated tests, and documented trade-offs.

The result runs on a desktop with a **Ryzen 7 9800X3D, 64 GB of RAM (~59 GiB usable in Linux), and a 12 GB RTX 5070**, served by **Ollama** in userspace. There is no external dependency in the core server: only the Python 3 standard library, SQLite, and Ollama's local HTTP API.

## The base: a 35B MoE at 39–52 tok/s on a 12 GB GPU

The core model is a **Mixture-of-Experts (`qwen4:35b-a3b`)**: 35 billion total parameters (~36 GB on disk), with only **~3 billion active per token**. It does not fit wholly inside 12 GB of VRAM; Ollama runs it with hybrid GPU/RAM offloading (~21.8 GB combined, roughly ~7.6 GB in VRAM). Two settings make the difference within that budget: `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0`, whose quantized KV cache frees VRAM headroom for the **32k-token** context. In daily use, generation stays between **38.9 and 52.0 tok/s**.

On top of it, a dedicated `Modelfile` creates `daniel-assistant` with permanent behavior rules: **answer with evidence and citations**, clearly separate what was *observed live* from what is *documented*, present trade-offs alongside a rollback plan, and stay strictly within the homelab's least-privilege boundary. Technical facts live in the indexed documents: the prompt sets behavior, and the RAG brings the knowledge.

![100% offline architecture: Python stdlib core, hybrid GPU/RAM offloading of qwen4:35b-a3b, 0 MB VRAM CPU voice worker, and least-privilege security boundary.](/assets/posts/assistente-ia-local/architecture-hardware-en.svg)

## How I measured hybrid retrieval quality

Retrieval fuses **BM25 (SQLite FTS5)** and **vectors (`embeddinggemma`, 768d)** with *Reciprocal Rank Fusion* (`k=60`). Each question goes through up to four queries: the original one; one with the last conversation message concatenated (carries the topic without depending on the LLM); an LLM **rewrite** (temperature 0) that swaps colloquial language for the names actually used in the documents; and a fixed query for questions about the assistant itself. After fusion comes a cap of 6 chunks per file and, only on conversation continuations, the LLM reorders the top chunks, placing documentation ahead of code.

The index only reads **Git-tracked files** from my repositories, updated by a `post-commit` hook and incrementally by SHA-256. Secrets are defensively redacted, `.env` never enters, and **the evaluation set stays out of the index** so the model cannot read the answer key.

Here is what separates this project from "I spun up a RAG and it works": I maintain a **golden set of 66 questions** (38 direct, 10 vague, and 14 conversation continuations, plus 3 about the assistant itself and 1 control case) and measure `MRR@10`, `hit@5`, and `hit@10`. The turning-point numbers, on the index in use:

| Configuration | MRR@10 | hit@5 | hit@10 |
|---|---:|---:|---:|
| Baseline (previous embedder, question only, no rewrite; 61 cases) | 0.439 | 0.672 | 0.689 |
| After hybrid RAG + rewrite (62 cases) | 0.778 | 0.855 | 0.968 |
| Current, adding self-reference and control cases (66 cases) | 0.774 | 0.894 | 0.970 |

By question style, the biggest wins came on **vague queries** (MRR from `0.087` to `0.612`) and **continuations** (`0.246 → 0.836`), exactly where naive retrieval failed. The embedder shootout was measured too: `embeddinggemma` (`0.620` without rewrite) beat `bge-m3` (`0.584`), `qwen3-embedding` (`0.566`), and both `nomic-embed-text` variants (`0.535`/`0.531`).

![4-query hybrid RAG pipeline (BM25 + embeddinggemma + RRF + selective rerank) alongside measured MRR@10 gains by question style and embedder.](/assets/posts/assistente-ia-local/hybrid-rag-mrr-en.svg)

**And the cost?** Honest answer: the extra search steps cost latency. Time to first token (measured with reasoning/`think` turned off) went from 7.2 s to 9.5 s on a new question, and from 7.9 s to 15.0 s on a continuation. Attempts to cut that cost measurably hurt quality: shrinking candidates dropped the continuations' MRR from `0.836` to `0.690`, and turning off the rewrite dropped it to `0.482`. I decided to pay the seconds. I also learned that **there is noise between runs** (across the 62 previous cases, the same index yielded MRR between `0.784` and `0.800`): comparisons only count between consecutive runs, case by case.

## Approval-card agent, born from real failures

Agent mode uses native *tool calling* over a **closed allowlist**: zero `shell=True`, zero `sudo`, and access restricted strictly to explicitly allowlisted homelab targets. Read-only tools run when needed; **mutable actions generate a single-use approval card on screen**. Nothing executes without the click.

That design was not born at a whiteboard; it came from two real incidents:

- **In the first incident**, the assistant could not see inside a media VM and read a Docker `Exited (127)` as "missing command". I built a read-only diagnostic tool over SSH (host key verified, no `sudo`) that returns container state, the recorded startup error, and a deterministic diagnosis.
- **In the next incident**, a "start the VM" card was approved and the service stayed down, because mounting the disk, starting the container, and opening the SSH tunnel were manual steps. The card evolved: today a single card brings the service up end to end (checks free RAM before starting the VM, waits for the IP, mounts the library after verifying its UUID, brings up Compose, reopens the local SSH tunnel, and only declares ready when the healthcheck is green).

Following the same verification discipline from the [previous article](/en/posts/declarative-homelab-automated-testing/), the tool allowlist, check catalog, approval cards, and CSRF hardening of the local panel (`HttpOnly; SameSite=Strict` + `Sec-Fetch-Site` enforcement) are guarded by **`pytest` suites and mutation tests** that inject deliberate regressions (such as writing without approval or leaking a secret) to prove the test suite actually catches them.

The security lesson is the same in both cases: **the tool surface is both an attack surface and a UX surface**. Closed allowlist, human approval for everything that mutates, and deterministic diagnosis for everything that reads.

![Agent Mode security flow: read-only path with a closed allowlist vs. mutable path gated by a single-use approval card and final healthcheck.](/assets/posts/assistente-ia-local/agent-approval-en.svg)

## Beyond chat: CPU voice, checks, daily briefings, and coding agent

- **Voice 100% on CPU (`0 MB` VRAM):** local transcription with `faster-whisper` (`large-v3-turbo` int8) and neural PT-BR synthesis with `kokoro-onnx` (5 voices with style blending and per-sentence streaming output), with *auto-unload* after 10 minutes. Zero VRAM, zero `sudo`, isolated in its own directory.
- **Daily briefing without an LLM:** at 07:30 a user service assembles the day's summary using reads only (checks from the catalog, repository state, the last 24 h of usage, and reminders). A VM being off does not count as failure, since the homelab VMs start on demand.
- **Versioned check catalog:** every part of the homelab has a declarative definition of how to verify health, executed through an allowlist of exact `argv` formats. The agent itself queries that catalog before answering about state.
- **Telemetry without conversation text:** 👍/👎 ratings, median and p90 latency, and tools with errors. Exporting candidates for evaluation is **refused inside Git repositories**, since conversations are personal.
- **Offline coding agent (`OpenCode`):** a second terminal profile with `edit` and `bash` in "ask first" mode. It started on Ollama (`qwen4-coder`, `64k` context), where it fixed 3 subtle bugs (timezones, `0.0` falsy value, and *symlink traversal*) validated with `pytest` 4/4, and later gained an on-demand launcher on `Basalt` (up to `256k` context) for longer sessions.

## Costs and decisions I revisited

Not everything worked, and that is exactly what I documented:

- **LLM reordering on every question** brought no gain on direct questions and cost `+3.9 s` per query; today it only runs on continuations.
- **Changing the rewrite prompt to fix one case broke the others:** across the 62 previous cases, MRR fell from `0.800` to `0.758`. The solution was a narrow fixed pattern, not a "smarter" prompt.
- **The fastest runtime stayed out of the daily assistant.** Running `Qwen4-35B-A3B` in NVFP4 on `Basalt` cut first-token time from `15.33 s` to `1.01 s` on long prompts (~11.5k tokens) and is already validated up to a **`256k` context** (`100%` accuracy on needle-in-a-haystack checks up to `184k` tokens, at `101–132 tok/s`) for the on-demand `OpenCode` profile. Even so, it stayed **out of the daily assistant routing**: it pins ~25 GiB of RAM and consumes almost all VRAM, leaving the embeddings (used on every question) fighting for the GPU. The right tool for one workload profile can be the wrong choice for another; knowing when *not* to use the fastest new thing matters as much as using it.

## Closing

Digital sovereignty in this project is not a slogan. It is a set of unglamorous, verifiable decisions: **measure retrieval with a golden set, close the tool surface with an allowlist, require approval for everything that mutates, guard contracts with mutation tests, record latency and trade-offs, and undo what does not hold up**. The assistant answers with citations because every claim has a versioned source; and whenever I change my mind, the rollback is already written before the deploy.

The next steps follow the same rule: move embeddings out of GPU contention, periodically review 👎 candidates to grow the golden set, and connect the index to the rest of the automations, always with acceptance criteria up front.

*Reliable infrastructure does not depend on luck. A reliable AI assistant does not either: it depends on metrics, boundaries, and rollback.*
