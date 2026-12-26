---
title: Muse Glimmer 1.5 vs. Qwen4 MoE no limite de 12 GiB de VRAM
translation_key: glimmer-12gb
topic: ai
date: 2026-12-26
slug: muse-glimmer-15-vs-qwen4-moe-limite-12gb-vram
tags: IA Local, Muse Glimmer 1.5, Qwen4, MoE, Speculative Decoding, Quantização, llama.cpp, Basalt, GPU, Performance
og_image: /assets/posts/glimmer-12gb/og-pt.png
summary: Numa placa de 12 GiB, um modelo de 49 tok/s respondeu a 12 perguntas sobre documentos antes de outro de 80 tok/s. Em código, a vantagem dependeu de uma única tarefa.
abstract: Comparei o Muse Glimmer 1.5, um modelo denso, com o Qwen4-35B-A3B, um MoE, numa RTX 5070 de 12 GiB. No mesmo llama.cpp, o Glimmer comprimido a 3,08 bits por parâmetro gerou 49 tok/s e respondeu a 12 perguntas sobre documentos em 68,0 s. O Qwen4, a 80 tok/s, levou 79,1 s, porque escreveu mais e demorou mais para ler os prompts. O Glimmer, porém, gastou cerca de 2,4 vezes a energia de GPU. Nas três tarefas de código que os dois resolveram, o Qwen4 foi 22% mais rápido. No Basalt, o mesmo Qwen4 chegou a 266 tok/s.
---

## Quando 49,01 tok/s terminam antes de 79,94 tok/s, e quando não terminam

No dia 18 de dezembro de 2026, a Meta publicou o **Muse Glimmer 1.5** sob licença Apache 2.0: um modelo multimodal de `~29,6B` parâmetros totais (**`27,85 bilhões` de parâmetros textuais densos** em `52` camadas + um encoder visual `ViT-G/14` de `~1,8B`). Ele vem com checkpoints oficiais **INT4** treinados por destilação ciente de quantização (*Quantization-Aware Distillation*, QAD), um *drafter* especulativo não causal **DFlash-2** (`2,77B`, `5` camadas, `1,75 GiB`) e atenção híbrida `3:1`, que contém o crescimento do cache de KV. A Meta também afirma que ele raciocina com menos tokens. Este teste permite conferir isso em pequena escala.

Quem roda inferência local numa GPU de **12 GiB de VRAM** — caso de uma workstation com **GeForce RTX 5070** (`12.227 MiB` totais, `~11,94 GiB`) — esbarra de imediato numa barreira aritmética. Em `INT4-Q4_K` (`4,51` bits efetivos por parâmetro no arquivo completo), os pesos textuais do Glimmer 1.5 ocupam **14,61 GiB**. Eles não cabem inteiros na VRAM.

No meu [estudo anterior sobre o assistente de IA local offline](/posts/assistente-ia-local-offline-rag-medicao/), contornei esse limite de 12 GiB escolhendo uma arquitetura **Sparse Mixture-of-Experts (`Qwen4-35B-A3B`)**: o arquivo `Q4_K_M` carrega `56,38B` elementos totais (`35,88B` na espinha dorsal MoE/atenção + `20,50B` no bloco de *Per-Layer N-gram Embeddings*, `PLE`), mas ativa apenas **`~3,8 bilhões` de parâmetros por token**. Isso levantou uma pergunta concreta de engenharia de sistemas: como um modelo **denso de `27,85B` parâmetros textuais** se comporta na mesma placa de 12 GiB — e, entre as três rotas viáveis (split híbrido GPU+DDR5, verificação especulativa em lote com `DFlash-2` ou quantização dinâmica mista `UD-IQ2_XXS` a `3,08 BPW`), quando escrever menos compensa gerar mais devagar?

Rodei cinco campanhas (`C0`–`C4`), com `222` medições e `0 B` de swap. A velocidade da `C1` seguiu um quadrado latino `5×5`, e o código da `C2` rodou numa sandbox `bwrap --unshare-all`. Três resultados se destacam:

- **Em perguntas sobre documentos, o modelo mais lento por token terminou antes.** No mesmo binário `llama.cpp b13636`, o `Qwen4-35B-A3B Q4_K_M` gera **`63,1%` mais tokens por segundo** em `W1` (`79,94` vs. `49,01 tok/s`). Na `C3`, com 12 perguntas e teto de `640` tokens, os dois acertaram **`12/12`**, mas o **Glimmer 1.5 `UD-IQ2_XXS` (`53/53` camadas na GPU) terminou em `68,0 s` contra `79,1 s` (`14,0%` menos tempo)**. Ele emitiu **`44,9%` menos tokens** (`3.063` vs. `5.564`; o Qwen4 escreveu `1,82×` o volume) e leu os prompts mais rápido. O preço foi cerca de `2,4×` a energia de GPU.
- **Em código, a vantagem do Glimmer vem de uma única tarefa.** Na `C2`, com quatro tarefas e `24` testes ocultos, o Glimmer `IQ2` passou em **`4/4`** em `117,1 s`, e o Qwen4 GGUF em `3/4` em `186,9 s`. Nas três tarefas que os dois resolveram, porém, o Qwen4 foi mais rápido: **`73,3 s` contra `94,2 s`**. O total se inverte porque ele gastou `113,6 s` e `7.537` tokens de raciocínio na quarta tarefa e não a concluiu.
- **Com `NVFP4` nativo da Blackwell e cache residente (`Basalt v0.10.0`), o MoE abre outra distância.** O **`Qwen4-35B-A3B NVFP4 + DFlash-2`** sustentou **`265,87 tok/s`** em `W1`, leu `34.692` tokens em **`2,65 s`** (`13.081,8 tok/s`), aprovou **`4/4`** na `C2` em **`36,2 s`** (`15,0×` sobre o Glimmer `INT4` split e `3,24×` sobre o Glimmer `IQ2`), **`12/12`** na `C3` em **`20,7 s`** e **`4/4`** na inspeção visual `C4` em **`9,7 s`**.

![O Abismo dos 12 GiB de VRAM: vazão sustentada de geração com orçamento fixo (W1, quadrado latino 5×5 balanceado, 0 B swap-in / 0 B swap-out), pico de VRAM, potência mediana da GPU e inviabilidade orçamentária do pacote NVFP4 denso em placa única.](/assets/posts/glimmer-12gb/01-vram-bandwidth-cliff-pt.svg)

`Tokens por segundo` mede só a velocidade da esteira. **O tempo até uma resposta verificada soma a leitura do prompt e o tempo por token multiplicado pelos tokens emitidos.**

---

## Modelo de sensibilidade de memória: GDDR7 vs. DDR5 em 12 GiB

A decodificação autorregressiva de fluxo único (`batch = 1`) possui baixa intensidade aritmética e forte sensibilidade à **largura de banda de memória** (Williams, Waterman & Patterson, 2009). Na workstation avaliada (**AMD Ryzen 7 9800X3D**, `59,2 GiB` úteis de DDR5 dual-channel e **NVIDIA GeForce RTX 5070** Blackwell `sm_120` com `12.227 MiB` de GDDR7 e `250 W` de TDP), os dois níveis de memória operam quase uma ordem de grandeza distantes (`GB/s = 10⁹ B/s`, `MiB = 2²⁰ B`, `GiB = 2³⁰ B`):

- **GDDR7 na RTX 5070:** `672,0 GB/s` nominais.
- **DDR5 dual-channel no host:** `72,0 GB/s` de leitura sustentada, valor adotado no modelo. Não medi a banda desta máquina na campanha.

Quando um modelo denso ultrapassa a VRAM e divide camadas sequencialmente entre buffers na GPU (`B_vram`) e buffers mapeados na RAM do host (`B_ram`), um modelo analítico de primeira ordem aproxima o limite superior ilustrativo de vazão pela soma dos tempos mínimos de transferência:

```text
T_passo  ≳  (B_vram / BW_gddr7) + (B_ram / BW_ddr5)
tok/s    ≲  k / T_passo
```

onde `k = 1` sem especulação (ou `k > 1` tokens aceitos por passo de verificação em lote, abstraindo despacho de kernels, leitura de KV e reuso nos `96 MiB` de 3D V-Cache). Cruzar os cabeçalhos binários `GGUF v3` com os logs dos servidores explica três fenômenos observados:

1. **Orçamento de admissão em GPU única no `Basalt v0.10.0` (`NVFP4`).** Nos checkpoints textuais do Glimmer 1.5, todas as `52` camadas (`27.854.794.240` elementos, sem carregar o encoder visual nas células textuais) são densas e ativadas a cada token. Segundo a especificação oficial do `Basalt v0.10.0` para o Glimmer, o pacote `Muse-Glimmer-1.5-30B-NVFP4.basalt` exige **`14,6 GiB` de pesos densos residentes na GPU principal** mais **`1,74 GiB` para o drafter `DFlash-2`** — tornando-o inviável por orçamento nos `11,94 GiB` físicos de uma única RTX 5070 sem `--gpu-mode split` multi-GPU (inviabilidade aferida pelo orçamento documentado do runtime; admissão não sondada ao vivo nesta campanha). Já o **`Qwen4-35B-A3B-NVFP4.basalt`** (`32,02 GiB` em disco) ativa apenas uma fatia esparsa por token, alocando `8,3–8,4 GiB` em CUDA (`10.804 MiB` de pico total no `nvidia-smi`), `14,1–14,2 GiB` em RAM com contexto de `16k` (até `16,7 GiB` com `36k`) e `10,7 GiB` para a tabela de n-gramas residente (`--ple-io ram`), sustentando **`265,87 tok/s`** em `W1`.
2. **O freio das 19 camadas densas em DDR5.** No `llama.cpp b13636`, o `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` (`14,61 GiB`, **`4,51 BPW`**) acomoda **`34` das `53` camadas** (`52` blocos + cabeça de saída) na GDDR7 (`9.291,43 MiB`) e deixa **`5.655,65 MiB` (`19` camadas)** mapeados na DDR5. Na estimativa ilustrativa de primeira ordem, transferir `5.655,65 MiB` a `72,0 GB/s` exige `~82,37 ms` contra `~14,50 ms` da porção em GDDR7 (`teto ilustrativo ≈ 10,32 tok/s`). Na medição real, o alvo entregou **`9,48 tok/s`** em `W1` e `W2` com potência mediana da GPU em **`61,5 W`**.
3. **Por que `33,60 GiB` do Qwen4 GGUF rodam `8,43×` mais rápido no mesmo `llama.cpp`.** O `qwen4-35b-a3b-q4_K_M.gguf` (`33,60 GiB`, **`5,12 BPW`**) mantém `42/42` camadas de atenção/compartilhadas na GPU (`9.070,24 MiB`) e mapeia `24.794,85 MiB` na CPU (`-ncmoe 24`). Desse buffer em CPU, `13.428,04 MiB` correspondem à tabela `per_layer_token_embd` (`PLE`), da qual cada token lê só `16` linhas, escolhidas pelos dois ou três últimos tokens, e o restante são *experts* MoE dos quais apenas `8` de `256` são acionados por camada — sustentando **`79,94 tok/s`** em `W1` a `88,6 W`.

---

## Desenho experimental, alvos e contrato de isolamento (`Contract v1.1`)

Seguindo a disciplina de verificação do [estudo de mutabilidade em Lakehouse](/posts/mutabilidade-lakehouse-localidade-latencia-nuvem/), todas as células `C0`–`C4` do [glimmer-12gb-bench](https://github.com/guitarsmile/glimmer-12gb-bench) foram executadas numa única sessão contínua sem retomadas (`resumed = false`, `code_sha256 = 909373fd17469497...` sobre `14` arquivos rastreados, com os `7` checkpoints obrigatórios e `3` pacotes de runtime verificados por SHA-256 completo de 64 hexadecimais e auditados de forma independente com `34 OK | 0 WARN | 0 FAIL`):

| ID do Alvo | Arquitetura e Checkpoint (`GGUF v3` / `Basalt`) | Motor | Alocação Uniforme (`16k`–`36k`) | Buffers GPU / CPU (`MiB`) |
|---|---|---|---|---:|
| **`glimmer15_int4_nodraft`** | Glimmer 1.5 (`27,85B` texto) · Meta `INT4-Q4_K` (`14,61 GiB`, `4,51 BPW`) | `llama.cpp b13636` | `34 / 53` GPU | `9.291,4` / `5.655,7` |
| **`glimmer15_int4_dflash`** | Glimmer 1.5 `INT4-Q4_K` + **`DFlash-2` (`2,77B`, `1,75 GiB`, `5,44 BPW`)** | `llama.cpp b13636` | `24 / 53` (+`6/6` draft) | `6.694,5 + 1.784,2` / `8.252,6` |
| **`glimmer15_iq2xxs_vram`** | Glimmer 1.5 · Unsloth Dynamic **`UD-IQ2_XXS` (`10,00 GiB`, `3,08 BPW`)** | `llama.cpp b13636` | **`53 / 53` GPU** (`embd` CPU) | `9.679,4` / `551,1` |
| **`qwen4_q4km_moe`** | Qwen4-35B-A3B (`35,88B` + `20,50B` PLE) · `Q4_K_M` (`33,60 GiB`, `5,12 BPW`) | `llama.cpp b13636` | `42 / 42` (`-ncmoe 24`) | `9.070,2` / `24.794,9` |
| **`qwen4_basalt_nvfp4`** | Qwen4-35B-A3B · **`NVFP4` + `DFlash-2`** (`32,02 GiB`) | `Basalt v0.10.0` | Cache quente + draft | `8,4 GiB` CUDA / `14,1G + 10,7G` RAM (`16k`) |

Cinco pontos do método ajudam a ler os números:

- **Pareamento iso-engine vs. configuração completa `Basalt`:** os quatro primeiros alvos rodam no mesmo binário `llama.cpp b13636` (CUDA `13.5`, driver `595.112.07`, kernel `7.0.0-48-generic`, `-fa on`, KV `q8_0`, `-t 8 -tb 12`, `temperature = 0.0`, `seed = 20261222`, `reasoning_effort = low`, `mmap` com pré-leitura sequencial e chamada consultiva `POSIX_FADV_DONTNEED` no encerramento). O `Basalt v0.10.0` (`--kv int8 --ple-io ram --resident-budget-gib 24`, pool automático de `7` workers CPU e janela `DFlash-2` de `8` posições vs. `16` no Glimmer) avalia a configuração completa mais rápida disponível nesta plataforma, não um controle isolado de um único kernel.
- **O `Basalt` limita o raciocínio sozinho, e o `llama.cpp` não:** para reservar espaço à resposta, ele fixou o teto de raciocínio em `368` de `768` tokens na `C1`, `304` de `640` na `C3` e `3.056` de `4.096` por turno na `C2`. Esse teto foi atingido em `7` das `10` corridas de velocidade da `C1`, em um gráfico da `C4` e em nenhuma tarefa da `C2` ou pergunta da `C3`. Vale lembrar disso ao comparar o Qwen4 entre os dois motores.
- **Alocação uniforme em todas as células (`16k` a `36.864` tokens):** partindo de `862 MiB` de VRAM ociosa no desktop e validando cada servidor com uma sonda de prefill `ubatch` completo (`>512` tokens) e guarda de margem livre (`>= 220 MiB` em `32k+`), **nenhum alvo sofreu fallback de camadas entre campanhas** — o `glimmer15_iq2xxs_vram` manteve **`53/53` camadas na GDDR7** (com `token_embd.weight` de `551,09 MiB` em CPU) tanto em `16k` (`C1` velocidade e `C3`) quanto em `32.768` (`C2`) e `36.864` (`C1` needles).
- **Zero swap prévio e zero swap ativo (`pswpin = 0`, `pswpout = 0`):** o preflight *fail-closed* antes de cada servidor confirmou a outra VM do host desligada, o daemon externo de inferência ocioso, `54,16 GiB` de `MemAvailable` inicial e **`0,0000 GiB` (`0 B`) de swap ocupado**. Nas **`222` execuções** somadas de `C1` a `C4`, os contadores `/proc/vmstat` registraram exatamente **`0` páginas de `pswpin` (`0,00 MiB`) e `0` páginas de `pswpout` (`0,00 MiB`)**.
- **Quadrado latino `5×5` e métricas SSE qualificadas:** na `C1`, a matriz cíclica `L[r][c] = alvos[(r + c) % 5]` (`5` réplicas = `50` corridas) posiciona cada alvo exatamente uma vez em 1º, 2º, 3º, 4º e 5º lugar. Um único cliente SSE mede `TTFT` até o primeiro evento (raciocínio, texto ou ferramenta), `prefill efetivo = prompt_tokens / TTFT`, `decode_tok_s = (completion_tokens - 1) / decode_wall_s` e `ITL p95` sobre intervalos `> 0,05 ms` entre chunks SSE. As campanhas `C2`, `C3` e `C4` rodaram uma vez por alvo, em ordem fixa.

---

## Verificação especulativa em lote (`DFlash-2`) e quantização mista a `3,08 BPW`

Para acelerar o checkpoint `INT4-Q4_K` em 12 GiB de VRAM, hospedar o drafter `DFlash-2` (`1,75 GiB`) inteiramente na GPU (`6/6` camadas, `1.784,23 MiB`) exigiu **reduzir o modelo principal de `34` para `24` camadas na GDDR7** (`6.694,46 MiB` GPU e `8.252,61 MiB` em DDR5).

Por que ceder 10 camadas da GPU acelera a execução? Na verificação especulativa por blocos (`--spec-type draft-dflash2 --spec-draft-n-max 15`), o drafter propõe até `15` tokens candidatos na VRAM e as `29` camadas do modelo principal em DDR5 verificam até **`16` posições num único passo matricial (`GEMM`)** em vez de `16` leituras vetoriais seriais (`GEMV`), amortizando o tráfego na DDR5 pelos tokens aceitos por ciclo (Leviathan et al., 2023; Chen et al., 2023).

| Alvo (`C1` — quadrado latino `5×5`, `50` corridas, orçamento `768` tok) | `W1` Código (`tok/s`) | `W2` Orç. Fixo (`tok/s`) | Ganho `W1` vs. INT4 Split | `ITL p95` `W1` (`ms`) | Pico VRAM (`GiB`) | Potência GPU (`W`) | `MemAvailable` Mín. (`GiB`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (`34/53` GPU, sem draft)** | **9,48** | **9,48** | 1,00× | 106,81 | 10,59 | 61,5 | 52,92 |
| **Glimmer 1.5 INT4 Split + DFlash-2 (`24/53` GPU)** | **18,23** | **14,16** | **1,92×** | 218,44 *(lote)* | 10,49 | 48,5 | 51,60 |
| **Glimmer 1.5 UD-IQ2_XXS (`53/53` GPU, `3,08 BPW`)** | **49,01** | **48,81** | **5,17×** | **20,80** | 10,98 | **250,0** | 52,78 |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | **79,94** | **79,90*** | **8,43×** | **12,80** | 10,88 | 88,6 | 51,74 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | **265,87** | **253,61** | **28,0×** | 17,61 | 10,55 | 146,3 | 25,27 |

*Notas sobre a `C1` (o asterisco da tabela marca o `W2` do Qwen4 GGUF): todas as 50 execuções encerraram no orçamento fixo de `768` tokens (`finish_reason = length`), com `0,00 MiB` de `pswpin` e `0,00 MiB` de `pswpout`. Em `W2`, o `Qwen4` no `llama.cpp` consumiu `768/768` tokens dentro de `<think>` nas 5 réplicas (`0` tokens de resposta visível), portanto `79,90 tok/s` mede vazão bruta de decodificação, não prosa entregue. Faixa `mín–máx` observada em `W1`: `9,23–9,49` (INT4), `17,20–18,37` (DFlash-2), `47,75–49,38` (IQ2), `75,68–80,31` (Qwen4 GGUF) e `256,16–314,31` (Basalt). `MemAvailable` é a estimativa global do kernel Linux; o pico de `VmRSS` (`RssAnon`) do processo servidor foi `7,12 GiB` (`0,54 GiB`) no INT4, `10,12 GiB` (`0,93 GiB`) no DFlash-2, `1,40 GiB` (`0,50 GiB`) no IQ2 e `18,29 GiB` (`1,62 GiB`) no Qwen4 GGUF.*

![Amortização em Lote com DFlash-2 sobre o mesmo checkpoint principal Meta INT4-Q4_K: fatores de aceleração em W2 (1,49×), W1 (1,92×), C3 QA sobre documentos (2,93×) e C2 código agêntico (2,99×), sem queda na taxa de aprovação observada.](/assets/posts/glimmer-12gb/02-dflash-speculative-amortization-pt.svg)

O ganho do `DFlash-2` acompanha quantos tokens cada verificação aproveita. Em `W2`, foram cerca de `3,1` tokens por passo e **1,49×** de aceleração (`9,48 → 14,16 tok/s`). Em `W1`, `3,9` tokens e **1,92×** (`9,48 → 18,23 tok/s`). Na `C2`, `6,6` tokens (valor tirado dos logs do servidor, que não estão no repositório) e **2,99×** no ciclo completo (`543,3 → 182,0 s`). Na `C3`, `6,9` tokens e **2,93×** (`332,8 → 113,8 s` em `640` tokens; **`3,22×`**, `327,8 → 101,8 s`, em `1.536`). Minha leitura é que respostas que citam documentos ou reescrevem código existente são mais fáceis de prever do que texto livre. O placar foi o mesmo com e sem o drafter, embora as trajetórias não sejam idênticas bit a bit: `4.908` vs. `4.822` tokens na `C2`.

Já o checkpoint **`UD-IQ2_XXS` (`10,00 GiB`)** combina precisões por tensor via matriz de importância, resultando em **`3,08 BPW`** médios no GGUF completo. Com **`53/53` camadas na GDDR7** (`11.239 MiB` de pico e `533 MiB` livres mínimos na `C1`), a RTX 5070 operou no limite de potência, com **`250,0 W` medianos**, reduziu o `ITL p95` para **`20,80 ms`** e elevou a vazão `W1` por **5,17×**, para **`49,01 tok/s`** (`48,81 tok/s` em `W2`).

---

## Economia de KV cache (`3:1 SWA-2048`, `d_h = 128`) e recuperação de 2 fatos até ~32k

Os cabeçalhos binários `GGUF v3` do Muse Glimmer 1.5 mostram a geometria da atenção híbrida: `52` blocos intercalando **`39` camadas locais de janela deslizante (`W = 2.048`)** e **`13` camadas globais** (Beltagy et al., 2020), com `32` cabeças de query, **`2` cabeças de KV (`GQA 16:1`, Ainslie et al., 2023)** e dimensão **`d_k = d_v = 128`** em todas as camadas.

Definindo `M = min(N, 2048)` para uma sequência de `N` tokens, a **ocupação lógica teórica do cache de KV** em bytes é:

```text
KV_conv_FP16(N)           =  52 * 2 * 8 * 128 * 2 * N   =  212.992 * N
KV_Glimmer_FP16(N)        =  1.024 * (39 * M + 13 * N)
KV_Glimmer_Q8_0(N)        =    544 * (39 * M + 13 * N)
KV_Glimmer_NVFP4_híb.(N)  =  1.024 * 39 * M + 288 * 13 * N
```

*(No layout híbrido `NVFP4` documentado pelo `Basalt`, as `39` camadas locais permanecem em `16 bits` = `1.024 B/camada/pos`, enquanto as `13` camadas globais usam `NVFP4` = `288 B/camada/pos`; `Q8_0` ocupa `34 B` a cada `32` elementos = `544 B/camada/pos`.)*

Frente a um transformador denso convencional de `52` camadas com `GQA-8` (`d_h = 128`, `FP16`), a ocupação lógica calculada do Glimmer 1.5 é bem menor:

- **Em `32.768` (`32k`) tokens:** de **`6,50 GiB` (`6.656,0 MiB`)** para `494,0 MiB` em `FP16`, `262,4 MiB` em `Q8_0` e `195,0 MiB` em `NVFP4` (`34,1×`).
- **Em `131.072` (`128k`) tokens:** de **`26,00 GiB` (`26.624,0 MiB`)** para **`1,70 GiB` (`1.742,0 MiB`)** em `FP16` (**`15,3×`** menor), **`925,4 MiB`** em `Q8_0` e **`546,0 MiB`** em `NVFP4` (**`48,8×`** menor).
- **Em `1.048.576` (`1M`) tokens:** de **`208,00 GiB`** para **`3,73 GiB` (`3.822,0 MiB`)** em `NVFP4` (**`55,7×`** menor).

Esses múltiplos misturam duas economias: a da atenção e a da quantização. Com os dois lados em `FP16`, a redução é de `13,5×` em `32k`, `15,3×` em `128k` e `15,9×` em `1M`. A referência `GQA-8` é hipotética, e os valores são calculados. O maior contexto que configurei foi `36.864` tokens, e o layout `NVFP4` depende do `Basalt`, que não comporta o Glimmer nesta placa.

Separando a **ocupação lógica** da **alocação física de buffers circulares** por runtime: o `Basalt v0.10.0` reserva anéis de `4.096` posições `BF16` nas `39` camadas locais (`156,0 MiB` fixos → `3.900,0 MiB` ou **`3,81 GiB`** em `1M` antes de estruturas auxiliares), enquanto o `llama.cpp b13636` alocou `2.560` células SWA (`51,80 MiB`) + `36.864` células globais (`248,62 MiB`, somando `300,42 MiB` em `Q8_0`).

![Economia Lógica de KV Cache (3:1 SWA-2048 + GQA 16:1, d_h=128) de 8k a 1M tokens e recuperação exata sem contradição de 2 fatos distintos por profundidade até ~32k tokens (40/40 acertos).](/assets/posts/glimmer-12gb/03-swa-kv-scaling-and-needles-pt.svg)

Na varredura `C1` de recuperação de fatos (`ctx = 36.864`, um par distinto de fatos — digest hexadecimal `GATE-REF-` de `16` dígitos + porta TCP `19100..19999` posicionados a `~22%` e `~71%` dos blocos — para cada profundidade `2k`, `8k`, `16k` e `32k`, tokenizando em `28.278` tokens no Glimmer e `34.692` tokens no Qwen4 no maior nível, com avaliação anti-contradição):

| Alvo (`C1` Recuperação de 2 Fatos, `ctx = 36.864`) | Camadas GPU | Acertos (`2k` / `8k` / `16k` / `32k`) | Prefill Efetivo @ `~32k` (`tok/s`) | `TTFT` 1º Evento (`s`) | Pico VRAM @ `~32k` (`MiB`) |
|---|---:|:---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (sem draft)** | `34 / 53` | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | 861,4 | 32,83 | 10.969,0 |
| **Glimmer 1.5 INT4 Split + DFlash-2** | `24 / 53` | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | 699,9 | 40,40 | 10.655,0 |
| **Glimmer 1.5 UD-IQ2_XXS (`3,08 BPW`)** | **`53 / 53`** | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | **1.550,8** | **18,23** | **11.305,0** |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | `42 / 42` (`-ncmoe 24`) | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | 969,3 | 35,79 | 11.305,0 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | Cache quente | `2/2` · `2/2` · `2/2` · `2/2` (**8/8**) | **13.081,8** | **2,65** | 10.759,0 |

Os cinco alvos recuperaram **`40 / 40` fatos exatos** (`0` valores contraditórios). Dentro do `llama.cpp`, o Glimmer `UD-IQ2_XXS` (`53/53` GPU) superou o prefill efetivo do Qwen4 GGUF (`1.550,8` vs. `969,3 tok/s`, `TTFT` de `18,23 s` vs. `35,79 s`), enquanto o `Basalt NVFP4` processou `34.692` tokens em **`2,65 s` (`13.081,8 tok/s`)**.

---

## C2 — Programação agêntica sem dicas: 4/4 contra 3/4, com a diferença em uma tarefa

Na campanha `C2`, cada modelo recebeu quatro módulos Python com múltiplos defeitos funcionais — **sem nenhum comentário `# BUG` ou dica no código-fonte** — e operou via `read_file`, `write_file` (restrito ao arquivo de implementação) e `run_pytest` dentro de uma sandbox hermética `bwrap --unshare-all --clearenv` com raiz mínima somente leitura (`/usr`, `/bin`, `/lib*`, `/etc/alternatives`, ocultando `/home` e `/mnt`). Ao término do ciclo do agente, o código candidato foi copiado para um diretório limpo separado e avaliado contra **`12` testes visíveis (`3`/tarefa) e `24` testes independentes de oráculo oculto (`6`/tarefa)**:

- **`t1_ledger_reconciler`:** conversão de timestamps com fuso para data calendário UTC, deduplicação *last-write-wins* por `(version, ingested_at)`, preservação de emendas `0.0` (*falsy*), anulação de eventos `cancelled` e contenção de caminho contra escape por prefixo irmão e symlinks.
- **`t2_wal_frame_parser`:** parser binário de *Write-Ahead Log* (`struct >4sIQBHI`, header de `23` bytes, testado no oráculo com empacotador binário independente) exigindo `CRC32` sem os `4` bytes iniciais de `MAGIC`, distinção entre cauda truncada/corrompida no EOF e corrupção no meio do arquivo (byte `23`), filtragem pelo maior `epoch` de `CHECKPOINT`, ordenação por `(epoch, seq)` e valores `PUT` vazios (`b""`).
- **`t3_sliding_rate_limiter`:** *rate limiter* hierárquico por tenant e usuário na janela `(now - window_s, now]`, rejeição atômica sem poluir o contador irmão quando um limite falha, `ValueError` para `cost <= 0` e expurgo de chaves expiradas em `prune()`.
- **`t4_scd2_batch_merger`:** *merger* em memória de dimensões `SCD Tipo 2` exigindo ordenação cronológica do lote, descarte de eventos atrasados (`event_ts < valid_from`), igualdade estrita de tipos JSON diferenciando `None`, `""`, `False` e `0`, cópia profunda de estruturas aninhadas e atualização do índice ativo no mesmo micro-lote.

| Alvo (`C2` — 4 tarefas sem dicas, `24` oráculos, `ctx = 32.768`) | Alocação GPU | Testes Visíveis | Oráculo Oculto | Ciclo Agêntico (`s`) | Aceleração vs. INT4 Split | Tokens Gerados (`Think`) | Tool Calls |
|---|---:|:---:|:---:|---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (sem draft)** | `34 / 53` | 4 / 4 | **4 / 4 (100%)** | **543,3** | 1,00× | 4.908 (1.491) | 16 |
| **Glimmer 1.5 INT4 Split + DFlash-2** | `24 / 53` (+draft) | 4 / 4 | **4 / 4 (100%)** | **182,0** | **2,99×** | 4.822 (1.328) | 16 |
| **Glimmer 1.5 UD-IQ2_XXS (`3,08 BPW`)** | **`53 / 53`** | 4 / 4 | **4 / 4 (100%)** | **117,1** | **4,64×** | 5.196 (1.631) | 16 |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | `42 / 42` (`-ncmoe 24`) | 3 / 4 | **3 / 4 (75%)** | **186,9** | **2,91×** | 13.452 (9.318) | 19 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | Cache quente + draft | 4 / 4 | **4 / 4 (100%)** | **36,2** | **15,0×** | 9.713 (4.271) | 18 |

*(A verificação hermética final em diretório isolado levou `0,92–0,93 s` adicionais por alvo, registrados separadamente de `agent_loop_wall_s`.)*

![Ciclo de Código Agêntico Hermético (19/20 tarefas aprovadas nos 24 testes de oráculo oculto, 15,0× de amplitude entre 543,3 s e 36,2 s, com barras lineares proporcionais e alocação 53/53 no Glimmer IQ2).](/assets/posts/glimmer-12gb/04-agentic-time-to-fix-pt.svg)

O total esconde o que aconteceu tarefa a tarefa:

| Tempo do agente por tarefa (`s`) | Glimmer `IQ2` (`llama.cpp`) | Qwen4 GGUF (`llama.cpp`) | Qwen4 `NVFP4` (`Basalt`) |
|---|---:|---:|---:|
| `T1` ledger | 30,8 | **22,5** | 8,2 |
| `T2` WAL | **31,8** | 34,5 | 9,8 |
| `T3` rate limiter | 31,6 | **16,3** | 4,4 |
| **Soma `T1`–`T3`** | 94,2 | **73,3** | 22,3 |
| `T4` SCD2 | **22,9** | 113,6 *(falhou)* | 13,9 |

1. **O Glimmer não falhou em nenhuma das três configurações (`4/4`, `16` chamadas de ferramenta em cada uma).** Mesmo a `3,08 BPW`, o `UD-IQ2_XXS` resolveu as quatro tarefas na primeira escrita, com `1.631` tokens de raciocínio. O `DFlash-2` acelerou o `INT4` split em **`2,99×`** (`543,3 → 182,0 s`). São quatro tarefas, sem o modelo original em `BF16` como referência, então isso não mede a perda causada pela quantização.
2. **O Qwen4 GGUF foi `22,2%` mais rápido até travar na `T4`.** O código que ele entregou já distinguia `False` de `0`. O erro estava em outro ponto: ao criar uma nova versão da linha, ele não atualizava o índice da versão ativa, e o evento seguinte da mesma chave fechava a linha errada. O modelo viu o teste visível falhar, passou dois turnos raciocinando (`1.711` e `1.470` tokens) sem reescrever o arquivo e, no sétimo, atingiu o teto de `4.096` tokens ainda dentro de `<think>`. A `T4` consumiu `7.537` dos `9.318` tokens de raciocínio da campanha. O harness encerra a tarefa quando um turno termina sem chamada de ferramenta, então um teto maior poderia mudar o desfecho.
3. **O mesmo modelo, no `Basalt`, passou na `T4`.** Precisou de duas escritas e `1.866` tokens de raciocínio, sem atingir o limite automático do motor. No total, concluiu **`4/4` (`24/24` oráculos) em `36,2 s`**, `3,24×` mais rápido que o Glimmer `IQ2` e `15,0×` mais rápido que o Glimmer `INT4` split. Com uma execução por tarefa, não dá para separar o efeito do motor, o da quantização e o do acaso.

---

## C3 e C4 — O modelo mais conciso termina 14% antes, com 12/12 dos dois lados

A campanha **`C3`** avalia **12 casos de perguntas e respostas fundamentadas em documentos com contexto integral** (todos os seis documentos de referência entregues em cada consulta, sem estágio separado de busca vetorial), testados sob orçamento primário **`max_tokens = 640`** e sob um controle sem truncamento em **`max_tokens = 1.536`** (com validadores semânticos verificados contra `12` contraprovas adversariais e preservação de `100%` do `answer_content`):

| Alvo (`C3` — 12 casos QA sobre documentos, `ctx = 16.384`) | Placar (`640`) | Tempo `640` (`s`) | Aceleração vs. INT4 Split | Tokens Emitidos (`Think`) | Média Tokens / Caso | Controle `1.536` (`Placar` · `Tempo`) |
|---|:---:|---:|---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split (`34/53` GPU, sem draft)** | 11 / 12* | **332,8** | 1,00× | **3.041** (1.333) | 253,4 | **12 / 12** · 327,8 s |
| **Glimmer 1.5 INT4 Split + DFlash-2 (`24/53` GPU)** | 11 / 12* | **113,8** | **2,93×** | **3.191** (1.437) | 265,9 | **12 / 12** · 101,8 s |
| **Glimmer 1.5 UD-IQ2_XXS (`53/53` GPU, `3,08 BPW`)** | **12 / 12 (100%)** | **68,0** | **4,89×** | **3.063** (1.486) | **255,2** | **12 / 12** · **68,5 s** |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | **12 / 12 (100%)** | **79,1** | **4,21×** | **5.564** (882) | 463,7 *(1,82× IQ2)* | 11 / 12* · 78,2 s |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | **12 / 12 (100%)** | **20,7** | **16,1×** | **5.605** (973) | 467,1 *(1,83× IQ2)* | **12 / 12** · **21,3 s** |

![Bateria C3 de perguntas sobre documentos: com placar idêntico de 12/12 no mesmo llama.cpp b13636, o Glimmer 1.5 UD-IQ2_XXS (53/53 GPU, 49,01 tok/s) conclui os 12 casos em 14,0% menos tempo que o Qwen4-35B-A3B GGUF (79,94 tok/s) e emite 44,9% menos tokens.](/assets/posts/glimmer-12gb/05-token-efficiency-rag-inversion-pt.svg)

Os dois orçamentos apontam na mesma direção, com ressalvas:

1. **A vantagem foi de `11,1 s`, e nem toda ela vem da concisão.** O Glimmer 1.5 `UD-IQ2_XXS` concluiu os 12 casos em `68,01 s` contra `79,09 s` do Qwen4 GGUF. Desses `11,1 s`, `7,7 s` vieram da geração, em que ele emitiu `44,9%` menos tokens, e `3,4 s` da leitura mais rápida dos prompts. Caso a caso, o Glimmer terminou antes em `9` das `12` perguntas.
2. **A resposta mais rápida custou mais energia.** A placa ficou em `250 W` com o Glimmer `IQ2` e em `88 W` com o Qwen4 GGUF. Multiplicando a potência mediana pelo tempo, a bateria consumiu cerca de `17,0 kJ` contra `7,0 kJ`, ou `2,4×`. É uma estimativa só da GPU: a CPU, que trabalha mais no Qwen4, ficou fora da conta.
3. **O resultado se manteve com teto de `1.536` tokens.** Sem os `3` truncamentos que o Qwen4 sofreu em `640` tokens, as três variantes do Glimmer marcaram **`12/12`**, e o Glimmer `IQ2` manteve **`68,50 s` (`3.103` tokens) contra `78,22 s` (`5.615` tokens) do Qwen4 GGUF (`12,4%` menos tempo e `44,7%` menos tokens)**, terminando antes em `8` das `12` perguntas. *(Nota de auditoria sobre os `3` asteriscos em `120` execuções, todos no `rag_04`: o `answer_content` integral preservado mostra que os três calcularam `11.177 - 620 = 10.557 MiB` e responderam `**No**`, deixando de casar apenas o literal sem negrito `would not fit` por escreverem `would **not** fit` ou `**No.**` isolado.)*

Para completar o pacote experimental, a campanha **`C4`** submeteu **`4` gráficos PNG determinísticos verificados por SHA-256** (cruzamento de latência, orçamento empilhado de VRAM, auditoria de regressão `p99` no `Shard-3` e gargalo de DAG em `Stage-4`) aos três pipelines com suporte multimodal ativo:

| Alvo (`C4` — 4 gráficos técnicos multimodais, `ctx = 16.384`, `max = 1.536`) | Alocação GPU e Projetor Visual | Placar Visual | Tempo Total (`s`) | Tokens Emitidos (`Think`) | Pico VRAM (`MiB`) |
|---|---|:---:|---:|---:|---:|
| **Glimmer 1.5 INT4 Split + DFlash-2** | `24 / 53` (+`6/6` draft) + `mmproj` INT4 | **4 / 4 (100%)** | **106,0** | 1.323 (831) | 10.534,0 |
| **Qwen4-35B-A3B MoE (`llama.cpp` Q4_K_M)** | `42 / 42` (`-ncmoe 24`) + `mmproj` BF16 | **4 / 4 (100%)** | **28,2** | 1.556 (1.035) | 11.044,0 |
| **Qwen4-35B-A3B MoE (`Basalt` NVFP4)** | Cache quente + `--vision dynamic` | **4 / 4 (100%)** | **9,7** | 2.625 (2.024) | 10.786,0 |

Os três pipelines acertaram **`12 / 12` leituras visuais (`4/4` cada)** sem ultrapassar `11,05 GiB` de VRAM (`--no-mmproj-offload` no `llama.cpp` e `--vision dynamic` sob demanda no `Basalt`, que encerrou os quatro gráficos em **`9,7 s`**, `10,9×` mais rápido que o split `INT4 + DFlash-2`).

---

## Cinco lições de engenharia de bancada em Linux

Construir, auditar independentemente e recertificar o `glimmer-12gb-bench` deixou cinco práticas concretas para benchmarks locais reproduzíveis:

1. **Sonda `ubatch` completo (`>512` tokens) e guarda de VRAM livre na partida:** uma sonda de `2` tokens valida `cublasCreate_v2`, mas não instancia o grafo CUDA do micro-batch físico máximo (`n_ubatch = 512`) nem reserva folga para grafos de atenção em `32k+`. Exercitar `>512` tokens na partida e exigir margem livre (`>= 220 MiB` em `32k+`) evita OOM tardio em `cudaGraphInstantiate`.
2. **Falha silenciosa de `dlopen` entre CUDA 13.0 e 13.5:** o `llama-b13636` requer o símbolo `cudaLaunchHostFunc_v2` do `libcudart` **CUDA 13.5**; contra bibliotecas `13.0`, o `dlopen("libggml-cuda.so")` falha sem abortar o processo. Empacotar o `cudart 13.5` verificado por SHA-256 e exigir `CUDA0` + `RTX` em `--list-devices` fecha essa brecha.
3. **`SwapUsed == 0 B` no preflight e auditoria dupla de `pswpin` + `pswpout`:** monitorar apenas `pswpout` esconde leituras `pswpin` quando já existem páginas antigas do desktop estacionadas no swap. Bloquear `SwapUsed > 0,05 GiB` antes da campanha garantiu `pswpin = 0` e `pswpout = 0` nas `222` janelas.
4. **Isolamento real no `bubblewrap` exige raiz mínima, não `--ro-bind / /`:** `--unshare-net` com `--ro-bind / /` isola a rede, mas deixa `/home` legível ao processo testado. Montar apenas diretórios do sistema operacional sob `--unshare-all --clearenv` e pontuar o candidato em workspace temporário separado garante confidencialidade dos oráculos.
5. **Preserve `100%` das respostas e normalize pontuação tipográfica Unicode:** modelos como o Qwen4 emitem hífen não separável `U+2011` (`Shard‑3`) e tabelas Markdown com decimais. Preservar o texto completo e testar cada validador contra contraprovas sintéticas evita tanto falsos positivos quanto falsos negativos silenciosos.

---

## Como escolher entre Denso e MoE em 12 GiB de VRAM

Dentro das fronteiras medidas nesta workstation (`RTX 5070 12 GiB` + `Ryzen 7 9800X3D`, `temperature = 0.0`, `reasoning_effort = low`):

- **Máxima velocidade ponta a ponta em código agêntico, prefill longo (`~35k` tokens em `2,65 s`) e visão multimodal (`9,7 s`):** **`Qwen4-35B-A3B` no `Basalt NVFP4`** (`265,87 tok/s`, `4/4` na `C2` em `36,2 s`, `12/12` na `C3` em `20,7 s`, `4/4` na `C4`), desde que a estação possa ceder cerca de `29 GiB` de RAM (o `MemAvailable` caiu de `54,16` para `25,27 GiB`).
- **Perguntas sobre documentos no `llama.cpp`, com pouca RAM disponível:** **`Muse Glimmer 1.5 UD-IQ2_XXS` (`3,08 BPW`, `53/53` GPU)**. O processo usou `1,40 GiB` de RSS, contra `18,29 GiB` do Qwen4 GGUF, entregou `49,01 tok/s` com `ITL p95` de `20,80 ms` e terminou a `C3` antes (`68,0 s` vs. `79,1 s`). Se consumo e calor pesam, o Qwen4 GGUF gasta bem menos energia de GPU.
- **Código agêntico no `llama.cpp`:** esta `C2` não basta para escolher. O Qwen4 GGUF foi mais rápido nas três tarefas em comum e falhou na quarta, e cada tarefa rodou uma única vez. Vale testar com as suas.
- **Execução do checkpoint `INT4-Q4_K` oficial da Meta numa única GPU de 12 GiB:** ceder `10` camadas da GPU (`34 → 24`) ao drafter **`DFlash-2` (`1,75 GiB`)** reduziu o ciclo agêntico em **2,99× (`182,0 s`, `4/4`)** e a `C3` em **2,93×–3,22×**. Com o drafter, o modelo também acertou **`4/4`** gráficos na `C4`, que não rodei sem ele.

### Três verificações práticas {#takeaways}

1. **Meça o tempo até a tarefa verificada, e abra o total por tarefa.** Na `C3`, `49,01 tok/s` com respostas curtas (`255,2` tokens por caso) venceram `79,94 tok/s` por `68,0 s` a `79,1 s`. Na `C2`, o mesmo tipo de total (`117,1 s` a `186,9 s`) escondia que o Qwen4 venceu duas das três tarefas que ambos resolveram e perdeu tudo na quarta.
2. **Em split GPU+DDR5 de modelo denso, troque camadas por verificação especulativa em lote.** Reduzir `ngl` de `34` para `24` na RTX 5070 para manter o `DFlash-2` em GDDR7 acelerou `W1` em `1,92×`, `C3` em `2,93×` e `C2` em `2,99×`.
3. **Audite cabeçalhos GGUF, alocação por contexto e ambos os contadores de swap.** Extraia `BPW` e `d_h` direto do binário, valide a partida com sonda `ubatch > 512` tokens e exija `pswpin = pswpout = 0`.

---

## Limitações e ameaças à validade

As conclusões deste estudo estão estritamente delimitadas pelas seguintes condições:

- **Hardware único e estrutura amostral:** todas as medições provêm de uma única estação Linux, com quadrado latino `5×5` (`50` corridas) em `C1` velocidade e uma única execução (`temperature = 0.0`, `reasoning_effort = low`) por profundidade em `C1` needles (`20` corridas), por tarefa em `C2` (`20` corridas), por orçamento/caso em `C3` (`120` corridas) e por gráfico em `C4` (`12` corridas). Quatro tarefas Python, doze consultas em contexto integral e quatro gráficos técnicos não substituem avaliação em repositórios multi-arquivo ou pipelines RAG com busca vetorial.
- **Generalização de quantização sub-4-bit (`3,08 BPW`):** aprovar `4/4` tarefas de sistemas, `12/12` consultas técnicas em inglês e `8/8` *needles* no `UD-IQ2_XXS` mostra que o modelo continua útil nesses fluxos estruturados. Sem rodar o original em `BF16`, não sei quanto se perdeu, e nada aqui testa redação multilíngue aberta ou aritmética longa sem ferramentas.
- **Temperatura zero não garantiu respostas repetidas:** entre os dois orçamentos da `C3`, com a mesma pergunta e sem truncamento, o Glimmer `IQ2` repetiu a resposta em `6` de `12` casos, o Qwen4 GGUF em `3` de `9` e o Qwen4 no `Basalt` em `1` de `9`. A documentação do `Basalt` prevê essa variação quando os *experts* se dividem entre VRAM e RAM. Diferenças pequenas em `C2`, `C3` e `C4` pedem repetição antes de virar regra.
- **Configuração distante da recomendada:** para código e agentes, a Meta recomenda `temperature = 1.0` e `reasoning_effort` em `high` ou `xhigh`. Usei `0.0` e `low` nos dois modelos para conter o tempo de execução. Outra configuração muda a proporção entre raciocínio e resposta e pode mudar o placar.
- **Contagem de raciocínio:** no `llama.cpp`, a divisão entre tokens de raciocínio e de resposta é estimada pela proporção de caracteres. No `Basalt`, ela vem do servidor. Os totais de tokens são exatos nos dois.

---

## Fechamento

Sob um teto de 12 GiB de VRAM, `tok/s` não bastou para prever quem terminaria primeiro. Em 12 perguntas sobre documentos, um modelo denso de `49,01 tok/s` terminou `14,0%` antes de um MoE de `79,94 tok/s`, com o mesmo acerto e mais energia de GPU. Em código, o total favoreceu o mesmo modelo, mas por causa de uma tarefa que o outro não concluiu. E a combinação de MoE, `NVFP4` e *drafter* no `Basalt` foi a mais rápida em todas as campanhas, com `265,87 tok/s` em `W1`.

*O próximo passo é repetir a `C2` e a `C3` várias vezes e com mais tarefas. Só assim dá para saber se a vantagem das respostas curtas é do modelo ou destas 12 perguntas.*

---

## Referências primárias e especificações

- **Williams, S., Waterman, A., & Patterson, D. (2009).** *Roofline: An Insightful Visual Performance Model for Multicore Architectures.* Communications of the ACM, 52(4), 65–76. [doi:10.1145/1498765.1498785](https://doi.org/10.1145/1498765.1498785)
- **Leviathan, Y., Kalman, M., & Matias, Y. (2023).** *Fast Inference from Transformers via Speculative Decoding.* Proceedings of ICML 2023, PMLR 202, 19274–19286. [proceedings.mlr.press/v202/leviathan23a](https://proceedings.mlr.press/v202/leviathan23a.html) · [arXiv:2211.17192](https://arxiv.org/abs/2211.17192)
- **Chen, C., Borgeaud, S., Irving, G., Lespiau, J.-B., Sifre, L., & Jumper, J. (2023).** *Accelerating Large Language Model Decoding with Speculative Sampling.* Preprint. [arXiv:2302.01318](https://arxiv.org/abs/2302.01318)
- **Ainslie, J., Lee-Thorp, J., de Jong, M., Zemlyanskiy, Y., Lebrón, F., & Sanghai, S. (2023).** *GQA: Training Generalized Multi-Query Transformer Models from Multi-Head Checkpoints.* Proceedings of EMNLP 2023, 4895–4901. [aclanthology.org/2023.emnlp-main.298](https://aclanthology.org/2023.emnlp-main.298/)
- **Beltagy, I., Peters, M. E., & Cohan, A. (2020).** *Longformer: The Long-Document Transformer.* Preprint. [arXiv:2004.05150](https://arxiv.org/abs/2004.05150)
- **Checkpoints e especificações técnicas (dezembro de 2026):** [Anúncio do Muse Glimmer 1.5](https://research.meta.ai/blog/muse-glimmer-1-5) · [Meta Muse Glimmer 1.5 30B GGUF (INT4 QAD & DFlash-2)](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-GGUF) · [Unsloth Muse Glimmer 1.5 Dynamic GGUF (`UD-IQ2_XXS`)](https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF) · [Arquitetura e PLE do Qwen4](https://huggingface.co/blog/qwen4) · [Qwen4-35B-A3B Basalt NVFP4](https://huggingface.co/jesdga/Qwen4-35B-A3B-Basalt) · [Especificação Muse Glimmer no Basalt v0.10.0](https://github.com/jesdga95/basalt/blob/v0.10.0/docs/models/museglimmer.md) · [llama.cpp Release b13636](https://github.com/ggml-org/llama.cpp/releases/tag/b13636) · [Basalt Release v0.10.0](https://github.com/jesdga95/basalt/releases/tag/v0.10.0)
