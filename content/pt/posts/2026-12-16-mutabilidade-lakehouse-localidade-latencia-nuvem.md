---
title: O custo de atualizar dados em Delta Lake, Iceberg e DuckLake
translation_key: lakehouse-mutability
date: 2026-12-16
slug: mutabilidade-lakehouse-localidade-latencia-nuvem
reading_time: 16 min
tags: Lakehouse, Delta Lake, Apache Iceberg, DuckLake, DuckDB, Performance
og_image: /assets/posts/lakehouse-mutability/og-pt.png
summary: Medi como a distribuição das alterações e a latência do armazenamento afetam a escrita e a leitura em três formatos de Lakehouse.
abstract: Ao atualizar 0,2% das linhas em Delta Lake, o Spark reescreveu 64 arquivos com alterações dispersas e apenas 9 com alterações concentradas. Em outro teste, adicionar 25 ms de latência ao S3 inverteu a ordem de desempenho entre duas estratégias de escrita do Delta Lake.
---

## Mesmo churn de 0,2%, 7,06× menos reescrita

Pergunte numa sala de engenheiros de dados quando migrar uma tabela Lakehouse de Copy-on-Write (CoW) para Merge-on-Read (MoR), e quase toda resposta começa por um único número: a taxa de *churn* `p` — *"se você atualiza mais de 1% ou 5% da tabela, fique em CoW; abaixo disso, use Deletion Vectors."*

Essa regra de bolso ignora a variável que realmente governa a física do armazenamento.

Pegue uma tabela de 32 milhões de linhas gravada em 64 arquivos Parquet comprimidos com Zstd (1.568,0 MB, cerca de 24,5 MB e 500.000 linhas por arquivo). Atualize **64.000 linhas (`p = 0,2%`)** em um único `MERGE` no Delta Lake Copy-on-Write:

- Quando essas 64.000 mutações estão espalhadas de forma **uniforme** pela tabela, o Spark reescreve **64 de 64 arquivos** — **1.648,8 MB** de payload `PUT` enviados ao S3.
- Quando exatamente as mesmas 64.000 mutações seguem um padrão **concentrado em recência** (uma distribuição Lomax truncada sobre a idade do registro, modelando cargas transacionais em que pedidos recentes mudam muito mais que pedidos antigos), o Spark reescreve **9 de 64 arquivos** — **233,5 MB** de payload `PUT`.

Mesma tabela. Mesmo tamanho de arquivo. Mesmo motor. Mesmo churn de 0,2%. **Uma redução arredondada de 7,06× (7,0603×) nos bytes reescritos** — puramente por causa de *onde* as mutações caem.

Mais chocante ainda é o extremo esquerdo da curva. Altere apenas **64 linhas aleatórias** em 32 milhões (`p = 0,0002%`), e o CoW já reescreve **41 dos 64 arquivos (1.052,9 MB)** — uma amplificação de escrita em linhas de **319.324×**.

![O Abismo da Ocupação: reescritas medidas em Delta CoW sobre 32M de linhas frente à fórmula exata de Yao (1977) no cenário uniforme e à banda Monte Carlo p05–p95 nas fronteiras reais em Lomax.](/assets/posts/lakehouse-mutability/01-occupancy-cliff-pt.svg)

Por que esse abismo aparece tão cedo? A teoria de bancos de dados resolveu esse problema quase cinquenta anos atrás, muito antes de o S3 existir. Embora o object storage permita leituras parciais por intervalo (`HTTP Range`), ele não oferece sobrescrita parcial *in-place* de objetos imutáveis; combinada à codificação e compressão por blocos do Parquet, alterar uma única linha obriga a gravar um objeto novo inteiro. Sob amostragem uniforme sem reposição (`m` linhas distintas em `N` linhas distribuídas por `F` arquivos iguais de `k = N / F` linhas), a **fórmula hipergeométrica exata de Yao (1977)** — aproximada no regime de churn baixo por `F * (1 - exp(-p * k))` — dá o número esperado de arquivos atingidos:

```text
p_0          = C(N - k, m) / C(N, m)
E[arquivos]  = F * (1 - p_0)  ≈  F * (1 - exp(-p * k))
```

Para `N = 32.000.000`, `F = 64`, `k = 500.000` e `m = 64`, Yao prevê **40,64 ± 2,50 arquivos** (já incorporando a covariância negativa entre indicadores numa amostra de tamanho fixo). Nossa execução real no Spark atingiu **41**. Em `m = 640` linhas (0,002% da tabela), o padrão uniforme já satura todos os 64 arquivos. Como **Christodoulakis (1983, 1984)** mostrou para acessos não uniformes, quebrar a uniformidade espacial é o que derruba o abismo — desde que a localidade temporal das mutações esteja alinhada à ordenação física dos arquivos. E repare no detalhe sutil na curva verde acima: a teoria de partições iguais satura em 8,00 arquivos (12,5% × 64), enquanto o `repartitionByRange` do Spark produz fronteiras reais ligeiramente desiguais que empurram a janela quente para um **9º arquivo**. Simular Monte Carlo (`α = 1,6`, janela quente nos 12,5% mais recentes) sobre as fronteiras reais `(lo, hi)` observadas no snapshot prevê `9,00 [9–9]`, e a contagem determinística das chaves sorteadas sobre essas mesmas fronteiras reconcilia exatamente `numTargetFilesRemoved` do Delta em **11 de 11** pontos medidos.

Esse primeiro gráfico é limpo e intuitivo. O que aconteceu na sequência — quando estendemos o experimento para **100 commits consecutivos**, incluímos **Apache Iceberg v2/v3**, **DuckLake 1.1**, um **controle de conector**, **instrumentação do PostgreSQL** e **25 ms de latência S3 de nuvem** — derrubou quase todas as premissas com as quais eu comecei.

---

## O contrato em 60 segundos: como evitei medir meus próprios vieses

Benchmarks de Lakehouse são fáceis de distorcer sem querer: um formato grava Snappy enquanto outro grava Zstd, um motor cria 4 row groups por arquivo enquanto outro cria 1, um cliente acessa o S3 via Hadoop S3A enquanto outro usa `S3FileIO` nativo, ou o cache de páginas do sistema operacional atende leituras "frias" direto da RAM.

Seguindo a mesma disciplina de verificação do meu [artigo sobre o assistente de IA offline](/posts/assistente-ia-local-offline-rag-medicao/), construí o [lakehouse-mutability-bench](https://github.com/guitarsmile/lakehouse-mutability-bench) sob um contrato experimental congelado (`v1.3`, `code_sha256 = 1f90cb8d...`) e submeti o código, os manifestos e os logs brutos a **seis rodadas de auditoria independente somente leitura** antes de publicar os números finais.

O que fica rigorosamente controlado nos **7 alvos** (Delta Lake 4.4.1 CoW e Deletion Vectors, Apache Iceberg 1.12.0 v2 Position Deletes, v3 Puffin DVs sobre `S3FileIO` e um controle v3 sobre `HadoopFileIO/S3A`, além do DuckLake 1.1 com Puffin DVs e com Data Inlining):

- **Largada física idêntica (gate de paridade 32M):** todos os 7 alvos partem exatamente da mesma base determinística de 32M de linhas (`base_manifest_sha256 = d343cd23...`) em **64 arquivos Parquet Zstd** (1.567,7–1.577,7 MB, amplitude < 0,7%) com paridade calibrada de row groups (`TARGET_ROW_GROUP_BYTES = 7,5 MiB` → mediana de 125.000–130.675 linhas/RG, razão máxima/mínima **1,045×**, 256–269 row groups). Ao longo do artigo, `MB = 10⁶ B` e `GB = 10⁹ B` seguem SI decimal, enquanto `MiB = 2²⁰ B` designa parâmetros binários de bloco e sonda.
- **Proxy HTTP L7 de auditoria (4.065.953 linhas brutas):** toda chamada S3 passa por um `nginx 1.27.5` à frente do `RustFS 1.0.7`. Somamos estritamente o **payload de `PUT_OBJECT` bem-sucedido** estratificado por extensão (`.parquet`, `.bin`/`.puffin`, `meta + .other`), excluindo cabeçalhos SigV4, PUTs falhados e corpos de controle de `DeleteObjects`. Cada janela publicada é reconciliada byte a byte contra os offsets do `access.jsonl.gz` bruto com **zero 5xx e zero erros HTTP inesperados nas janelas publicadas**.
- **Manutenção e catálogo dentro da conta:** `delta_cow` executa `VACUUM RETAIN 0 HOURS` a cada 5 commits (trocando retenção de *time travel* por contenção de disco na VM de 60 GiB, enquanto os alvos MoR e Inline preservam os 100 snapshots), com tempo e requisições S3 reportados separadamente ao lado do DML puro. O PostgreSQL 17.12 (catálogo do Iceberg JDBC e do DuckLake) registra avanço global de WAL (`pg_wal_lsn_diff`), contagem real de linhas vivas *inlined* (`WHERE _ducklake_end_snapshot IS NULL`) e controle ocioso de WAL de 3 segundos.
- **Leitor frio unificado e oráculo matemático:** os 7 alvos são lidos pelo **DuckDB 2.0.1** abrindo **1 processo novo por consulta** após `drop_caches` no guest sobre um disco KVM em `cache='none' io='native'` (eliminando vazamento do page cache da RAM do host), além de leituras nativas de controle no **Spark 4.0.5**. Todos os alvos passam por **`EXCEPT ALL` bidirecional** (0 linhas extras, 0 faltantes) contra um oráculo relacional independente no commit 100 e após a compactação.
- **Contrafactual de rede calibrado:** `tc netem` FIFO (`limit 100000`, sem reordenação TCP) injeta 25 ms de RTT no S3, validado antes de cada célula e de cada `--resume` com uma sonda de 16 MiB verificada por SHA-256 ida e volta (mediana `HEAD` 26,01–26,15 ms, PG 0,06 ms com `PG netem = off`).

O hardware é uma sandbox KVM dedicada (8 vCPUs, 16 GiB RAM, `cpuset` pinado, NVMe EXT4) na minha workstation Ryzen 7 9800X3D. Isso torna cada variável determinística e auditável, com fronteiras claras de generalização que explicito no final.

---

## 100 commits em 0 ms: onde o custo da mutabilidade realmente mora

Em 2016, o DASlab de Harvard formulou a **Conjectura RUM**: estruturas de acesso equilibram **Read Overhead (R)**, **Update Overhead (U)** e **Memory/Space Overhead (M)** — minimizar dois eixos tende a empurrar a conta restante para o terceiro. Lakehouses Merge-on-Read herdam essa mecânica diretamente dos **Differential Files** (Severance & Lohman, 1976) e das **Positional Delta Trees** (Héman et al., SIGMOD 2010): em vez de reescrever arquivos principais comprimidos a cada escrita, anexam-se tombstones posicionais reconciliados na leitura.

Rodar **100 commits CDC consecutivos** (`p = 0,2%`/lote = 6,4M mutações acumuladas: 44.800 updates, 12.800 deletes e 6.400 inserts por commit, sem compactação até o commit 100) em `C1` (`uniform`, 0 ms) e `C2` (`lomax_recency`, 0 ms) expõe exatamente para onde cada arquitetura desloca a conta RUM.

| Alvo (32M × 100, 0 ms) | C1 DML+VAC (puro / VAC) | C1 PUT S3 (Parquet / DV / meta) | C1 Reqs DML | C2 DML+VAC (puro / VAC) | C2 PUT S3 (Parquet / DV / meta) | C2 Reqs DML | C2 WAL PG / Compact |
|---|---:|---|---:|---:|---|---:|---|
| **Delta CoW** | 10.072,3 s (9.498,3 / 574,1) | **164,80 GB** (164,79 G / 0 / 10,5 M) | 179.173 | 1.225,4 s (1.075,5 / 149,8) | **21,60 GB** (21,60 G / 0 / 2,1 M) | 87.890 | 0 MB / 0,9 s |
| **Delta DV** | 1.441,9 s | 741,4 MB (293,7 / 370,8 / 76,9 M) | **1.461.735** | 934,4 s | 642,3 MB (277,5 / 297,8 / 67,0 M) | **1.248.596** | 0 MB / 9,1 s |
| **Iceberg v2 MoR** | 977,7 s | 651,9 MB (640,4 / 0 / 11,5 M) | 110.584 | 716,4 s | 602,4 MB (591,3 / 0 / 11,1 M) | 93.053 | 0,0 MB / 4,9 s |
| **Iceberg v3 DV** | 724,6 s | 681,3 MB (300,9 / 368,8 / 11,5 M) | 111.439 | 646,7 s | 373,0 MB (282,5 / 79,2 / 11,3 M) | 93.481 | 0,1 MB / 5,1 s |
| **Iceberg v3 S3A** | 875,2 s | 681,4 MB (300,9 / 368,9 / 11,6 M) | 165.655 | 668,4 s | 373,2 MB (282,6 / 79,3 / 11,3 M) | 130.322 | 0,1 MB / 6,4 s |
| **DuckLake Puffin** | 1.781,6 s | **31,03 GB** (287,6 M / 30,74 G / 0) | 115.914 | 1.462,7 s | **7,44 GB** (290,5 M / 7,15 G / 0) | 66.049 | 6,5 MB / 5,6 s |
| **DuckLake Inline** | **525,2 s** | **0,0 MB** (0 / 0 / 0) | 2.420 | **375,3 s** | **0,0 MB** (0 / 0 / 0) | 758 | **6,94 GB** / **49,4 s** |

*Nota de fronteiras: para `Delta CoW`, o valor principal já é `DML + VACUUM`, seguido entre parênteses da decomposição `(DML puro / 20 VACUUMs)`; os `VACUUM`s emitiram 19.676 (C1) e 3.572 (C2) requisições S3 adicionais fora da coluna `Reqs DML`. A coluna `meta` soma `.json`, `.avro` e `.other`, e a compactação executa a operação nativa de cada motor.*

![Onde o Custo da Mutabilidade Realmente Mora em 0 ms: tráfego PUT S3 estratificado por extensão, requisições DML S3, estoque histórico Puffin e WAL global PostgreSQL em C1 Uniforme vs. C2 Lomax.](/assets/posts/lakehouse-mutability/02-where-cost-lives-pt.svg)

Quatro resultados saltam direto dos logs do proxy e da contabilidade do PostgreSQL:

1. **A localidade domina o Copy-on-Write.** Sair de `uniform` para `lomax_recency` derrubou o `delta_cow` de 164,80 GB e 2h 48m (`10.072,3 s` em DML+`VACUUM`, ou `9.498,3 s` em DML puro) para 21,60 GB e 20,4 min (`1.225,4 s` em DML+`VACUUM`, ou `1.075,5 s` em DML puro) — **7,63× menos bytes e 8,22× mais rápido no ciclo com manutenção** (`8,83×` em DML puro) — mantendo a leitura fria pré-compactação mais limpa em `lomax` (287 ms na `Q2`).
2. **Delta DV e Iceberg v3 DV convergem no volume de bitmaps — o modo Puffin experimental do DuckLake amplifica em três camadas.** Em `uniform`, o tráfego acumulado de DVs ficou quase idêntico entre `delta_dv` (370,8 MB `.bin`) e `iceberg_v3_dv` (368,8 MB `.puffin`), refletindo que ambos encapsulam payloads portáteis `Roaring64Bitmap` em seus contêineres próprios. Já o `ducklake_puffin` (avaliando a opção experimental `WRITE_DELETION_VECTORS` do DuckLake 1.1 com `DATA_INLINING_ROW_LIMIT = 0`) enviou **30,74 GB de `.puffin` na C1** (**83,35×** Iceberg v3) e **7,15 GB na C2** (**90,22×**). Abrir os logs brutos decompõe esse volume em três fatores multiplicativos: (i) **~2,0× de reescrita intra-transação no nosso harness** (`DELETE` seguido de `UPDATE` cria e apaga um `.puffin` intermediário no mesmo lote — `8.251` `DELETE .puffin` na C3, reduzindo o estoque físico retido para **15,38 GB em 16.300 arquivos `.puffin` na C1** e **3,66 GB na C3**); (ii) **~40× de retenção histórica por snapshot** sem expiração; e (iii) **crescimento linear `O(K)` de cada Puffin multi-snapshot ativo** (chegando a `6,58 MB` para um único arquivo de 500k linhas no commit 100, somando `375,3 MB` de Puffins ativos na C1 contra `4,88 MB` do Iceberg v3).
3. **O que o "0 PUT no S3" do `ducklake_inline` elimina, desloca e posterga.** O *data inlining* entregou as escritas mais rápidas em 0 ms (525,2 s na C1, 375,3 s na C2) com 0 B de `PUT` no S3: ele **elimina** dezenas de milhares de viagens HTTP por lote, **desloca** a durabilidade transacional para o PostgreSQL e **posterga** a criação de Parquet para o flush. Ao longo dos 100 commits, a tabela `ducklake_inlined_data_1_1` acumulou exatamente **5.120.000 versões lógicas** tanto na C1 (`232 B/versão`, `4,68M` vivas em `1.189,3 MB` = `254 B/linha viva`) quanto na C2 (`247 B/versão`). Na C2 (`lomax`), como as mesmas linhas recentes são reatualizadas repetidamente, **4.149.924 versões (81,1%) foram encerradas logicamente** (`_ducklake_end_snapshot IS NOT NULL`), deixando `970.076` linhas vivas em `1.266,4 MB` (**1.305 B/linha viva** — um fator de **5,28× explicado em ~94% pelo histórico lógico intencional de snapshots do DuckLake**, enquanto as `4,15M` atualizações de encerramento empurram o WAL global do PostgreSQL de `5,12 GB` para **6,94 GB** e acumulam `3,18 bilhões` de tuplas varridas sequencialmente). Além disso, o flush final gerou outros **1,66–2,07 GB de WAL** na compactação (80,5 s na C1, 49,4 s na C2) e manteve **1,26 GB alocados em disco mesmo com 0 linhas vivas** até um `VACUUM FULL`.
4. **A bomba-relógio escondida nas requisições do `delta_dv`.** Mesmo em 0 ms, o `delta_dv` disparou **1.461.735 requisições S3 de DML na C1** e **1.248.596 na C2** (`195,1` requisições por `1.000` mutações lógicas, contra `14,6` do `iceberg_v3_dv`). Dentro do próprio Iceberg v3, apenas trocar `S3FileIO` por `HadoopFileIO/S3A` elevou as requisições em **+48,7% na C1** e **+39,4% na C2** para bytes praticamente idênticos (< 0,05%), mas quase não mexeu no relógio em 0 ms (+3,36% na C2).

Em 0 ms no loopback, 1,25 milhão de requisições HTTP quase não doem. Agora adicione 25 ms de latência de object storage de nuvem.

---

## A Curva da Dívida — e como 25 ms de atraso no S3 invertem o placar

Antes de olhar os tempos de escrita sob 25 ms, observe o que 100 commits sem compactação fazem com um leitor analítico frio (`Q2`: agregação de faixa recente sobre a cauda quente da tabela no DuckDB 2.0.1, medindo `total_client_ms` com descoberta de catálogo e *attach*).

![A Curva da Dívida de Leitura: evolução da Q2 fria no DuckDB do commit 0 ao 100 e recuperação pós-compactação em 0 ms (linear) e 25 ms (escala log), além da diferença entre recuperação de leitura e eliminação física LGPD pós-REORG.](/assets/posts/lakehouse-mutability/03-debt-and-recovery-pt.svg)

Em 0 ms (C2, painel esquerdo), a dívida de leitura incomoda, mas segue controlável: `delta_dv` sobe de 200 ms para 3,40 s, `ducklake_puffin` para 2,50 s, `ducklake_inline` para 2,30 s, `iceberg_v3_dv` para 800 ms, enquanto `delta_cow` permanece estável em 287 ms.

Em **25 ms de RTT no S3** (C3, painel direito em escala log, espaçamento ordinal de checkpoints), exatamente os mesmos 100 commits revelam outro universo:

- A `Q2` fria do `delta_dv` escala de forma quase linear em commits: 626 ms → 4,71 s (@10) → 19,69 s (@25) → 42,91 s (@50) → **89,708 s (@100)** — **26,39× mais lenta que em 0 ms** e **104,19× pior que `delta_cow` (861 ms)**.
- Executar `REORG APPLY (PURGE)` (`49,3 s`, reescrevendo `218,2 MB` e consolidando `764 → 79` arquivos ativos) derruba a `Q2` fria do `delta_dv` em **86,70×**, voltando para **1,035 s**.
- `iceberg_v3_dv` sobe suavemente de 520 ms para **1,408 s** (1,76× vs. 0 ms) e recupera para 658 ms em 12,1 s (`227,4 MB` reescritos), por dois mecanismos combinados: o escritor gerou **6,45× menos DVs** que o `delta_dv` (`109` em `164` arquivos vs. `703` em `764` arquivos, gravando `1` arquivo de dados por commit contra `~7` do Delta Spark `MERGE`) e o leitor DuckDB acessa o único Puffin de `1,23 MB` por `GET 206` curtos em paralelo (`4,83 MB` transferidos) — enquanto no `delta_dv` os `703` DVs também cabem em apenas **4 contêineres `.bin` (`7,44 MB`)**, mas são baixados por inteiro (`GET 200`) de forma serial (`1,37 GB`).
- `ducklake_puffin` chega a 4,022 s, mas entrega a **melhor `Q2` pós-compactação dos sete alvos sob 25 ms (380 ms)** após 11,6 s (`282,8 MB` reescritos, `164 → 57` arquivos).

Veja agora o placar completo pareado entre C2 (0 ms) e C3 (25 ms) exatamente na mesma carga 32M × 100 `lomax_recency` (`PG netem = off`):

| Alvo (32M × 100 `lomax`) | DML + VAC (0 ms → 25 ms) | Fator | Reqs S3 DML (0 ms vs. 25 ms) | Q2 fria @100 (0 → 25 ms) | Q2 pós-comp | Compact C3 (tempo / PUT) |
|---|---:|---:|---:|---:|---:|---:|
| **Delta CoW (+VAC)** | 1.225,4 s → 1.742,1 s | 1,42× | 87.890 vs. 87.890 | 287 ms → 861 ms | 812 ms | 1,0 s / 0 MB |
| **Delta DV** | **934,4 s → 10.160,0 s** | **10,87×** | **1.248.596 vs. 1.248.594** | **3,40 s → 89,71 s** | 1.035 ms | 49,3 s / 218,2 MB |
| **Iceberg v2 MoR** | 716,4 s → 1.419,9 s | 1,98× | 93.053 vs. 93.056 | 743 ms → 1.261 ms | 736 ms | 19,4 s / 227,6 MB |
| **Iceberg v3 S3FileIO** | **646,7 s → 1.110,6 s** | **1,72×** | 93.481 vs. 93.684 | 800 ms → 1.408 ms | 658 ms | 12,1 s / 227,4 MB |
| **Iceberg v3 S3A** | 668,4 s → 1.457,7 s | 2,18× | 130.322 vs. 130.196 | 749 ms → 1.378 ms | 869 ms | 14,8 s / 227,5 MB |
| **DuckLake Puffin** | 1.462,7 s → 2.349,2 s | 1,61× | 66.049 vs. 66.049 | 2,50 s → 4,02 s | **380 ms** | 11,6 s / 282,8 MB |
| **DuckLake Inline** | **375,3 s → 378,2 s** | **1,01×** | 758 vs. 758 | 2,30 s → 2,71 s | 1.343 ms | 62,6 s / 605,3 MB |

![25 ms de Atraso no S3 Invertem o Ranking: tempos pareados de DML (+VACUUM) em 0 ms vs 25 ms nos 7 alvos, progressão 2M@10 vs 32M@10 vs 32M@100 e assimetria de I/O Q3 vs Q1/Q2 no DuckDB.](/assets/posts/lakehouse-mutability/04-cloud-latency-inversion-pt.svg)

Observe com precisão cirúrgica o que esse contraste sustenta — e onde ele delimita seu escopo entre protocolo, implementação e conector:

1. **Nesta pilha OSS sem compactação intermediária, chattiness vence volume de bytes.** Em 0 ms, `delta_dv` vencia `delta_cow`+`VACUUM` por 1,31× (934,4 s vs. 1.225,4 s). Sob 25 ms, emitindo 1.248.594 requisições de DML (concorrência efetiva `3,81×`), `delta_dv` saltou **10,87×** para **10.160,0 s (2,82 horas)** e perdeu para `delta_cow`+`VACUUM` (`1.742,1 s`) por **5,83×** — ou **6,62× contra o DML puro do CoW (`1.535,1 s`)** — mesmo com o `delta_cow` enviando **33,6× mais bytes** ao S3 (21,60 GB vs. 642,3 MB). Nos logs da C3, **99,9% das 1.248.594 requisições do `delta_dv` são leituras `GET`/`HEAD`** sobre os `764` Parquets ativos e arquivos `.bin` reescaneados a cada `MERGE` (apenas `1.118`, ou `0,09%`, são `PUT`s). Isso mede a interação entre escrita fragmentada no `Delta OSS 4.4.1 / Spark 4.0.5`, `Hadoop S3A` default e ausência de manutenção intermediária — não uma propriedade universal do protocolo Delta nem o comportamento do Databricks Runtime/Photon (que dispõe de *Auto Compaction*, *Optimized Writes* e leitores nativos com cache).
2. **Microbenchmarks curtos escondem a inversão — e em 32M ela chega já no commit 10.** No nosso par *dry-run* de 2M × 10 sob 25 ms (16 arquivos, lotes de 4k linhas, 12 DVs), `delta_dv` (80,1 s) ainda vencia `delta_cow`+`VACUUM` (91,5 s, embora perdesse no DML puro de 71,3 s). Já em 32M sob 25 ms (64 arquivos, lotes de 64k linhas), **no próprio commit 10 (72 DVs)** o `delta_dv` (235,7 s) já fica atrás de `delta_cow` tanto em DML puro (165,9 s) quanto em DML+`VACUUM` (189,4 s), antes de abrir para 5,83× no commit 100. Como 2M e 32M mudam simultaneamente escala, layout e tamanho do lote, essa progressão não isola uma variável única — mas prova que benchmarks curtos em tabelas pequenas podem apontar na direção oposta à de tabelas maiores.
3. **O imposto do conector S3 é real — e isolado dentro do Iceberg v3.** Trocar `S3FileIO` por `HadoopFileIO/S3A` dentro da mesma implementação do Iceberg v3 acrescentou **+347,1 s (+31,25%: 1.110,6 → 1.457,7 s)** e **+38,97% de requisições (93.684 → 130.196)** sob 25 ms — dos `+36.512` chamados extras, **98,4% são `+35.928 HEAD` e `+701 LIST`** emitidos pelo `S3A 3.4.1`. Mesmo compartilhando `S3A`, o `delta_dv` levou **6,97×** o tempo do `iceberg_v3_s3a` (10.160,0 s vs. 1.457,7 s). Essa razão compara duas pilhas completas (planejamento, `764` vs. `164` arquivos ativos, catálogo JDBC em 0,06 ms vs. `_delta_log` no S3 em 25 ms e caminho de `MERGE`), sem atribuir causalidade isolada a um único componente.
4. **Iceberg v3 amplia a vantagem sobre o v2 em nuvem.** Em 25 ms, `iceberg_v3_dv` usou **21,8% menos tempo de DML** (`v2/v3 = 1,278×`, 1.110,6 s vs. 1.419,9 s, substituindo `5.956` position-delete Parquets por `100` Puffins) e compactou **1,61× mais rápido** (12,1 s vs. 19,4 s para ~227 MB reescritos em ambos).
5. **No `ducklake_inline`, o `+0,79%` agregado esconde um cancelamento importante de `n = 1`.** Com `PG netem = off`, o tempo total de DML do `ducklake_inline` passou de `375,3` para `378,2 s` (`+0,79%`, 758 reqs S3, 0 B PUT S3). Abrir os sub-cronômetros mostra, porém, que a leitura dos 100 lotes CDC a partir do S3 (`cdc_load_s`, incluída no relógio do DuckLake) subiu **+29,6 s (`4,6 → 34,2 s`)**, enquanto a transação SQL no PostgreSQL (`dml_tx_s`) oscilou **-26,7 s (`370,7 → 344,0 s`, -7,2%)**, acompanhada de `6,14 GB` de WAL no DML + `1,67 GB` de WAL nos `62,6 s` de flush. O caminho transacional de fato não escreve no S3, mas `+0,79%` não deve ser interpretado como precisão sub-1% — e em nuvem qualquer latência até o RDS incide diretamente sobre o Inline.

---

## Sob o microscópio em `cp=100`: amplificação de leitura de DVs, linha do tempo dos 85 s e LGPD

Quando as leituras frias do `delta_dv` bateram ~90 segundos no commit 100 da C3, eu me recusei a aceitar o número como caixa-preta. Reconciliar as 3,66 milhões de linhas HTTP brutas do `access.jsonl.gz` da C3 — cruzando **DuckDB 2.0.1** e **Spark 4.0.5 nativo** sobre exatamente os mesmos snapshots — revelou a mecânica exata por trás do penhasco.

![Anatomia Forense da Amplificação de Leitura de DVs e Linha do Tempo de 90 s: comparação de 6 pilhas escritor × conector × leitor na Q2 fria da C3 (cp=100, 25 ms) e requisições HTTP por janela de 10 s mostrando max_zero_gap = 0 s.](/assets/posts/lakehouse-mutability/06-dv-read-amplification-pt.svg)

Definindo **DV Request Amplification** como `GETs de DV / contêineres físicos distintos lidos` e **DV Payload Amplification** como `bytes HTTP de DV transferidos / bytes físicos ativos de DV`, veja o que os dois motores fizeram no mesmo `cp=100` sob 25 ms:

| Pilha leitora (`C3 cp=100`, `Q2` fria, 25 ms) | Estado ativo de DVs | Padrão HTTP nos DVs | Bytes DV lidos | Payload Amp | `Q2` fria |
|---|---|---|---:|---:|---:|
| **Spark 4.0.5 + `S3FileIO` · Iceberg v3** | 109 DVs / 1 Puffin (1,23 MB) | 115 `GET 206` delimitados | **1,58 MB** | **1,29×** | 4,58 s |
| **DuckDB 2.0.1 + `httpfs` · Iceberg v3** | 109 DVs / 1 Puffin (1,23 MB) | 318 `GET 206` curtos paralelos | 4,83 MB | 3,92× | **1,41 s** |
| **DuckDB 2.0.1 + `httpfs` · DuckLake Puffin** | 160 DVs / 160 Puffins (93,5 MB) | 157 `GET 206` (1,0× req/arq.) | 90,27 MB | 0,97× | 4,02 s |
| **Spark 4.0.5 + `Hadoop S3A` · Iceberg v3** | 109 DVs / 1 Puffin (1,23 MB) | 115 `GET 206` (`offset → EOF`) + 115 `HEAD` | **78,60 MB** | **63,9×** | 4,74 s |
| **Spark 4.0.5 + `Hadoop S3A` · Delta DV** | 703 DVs / 4 `.bin` (7,44 MB) | 700 `GET 206` (`offset → EOF`) + 700 `HEAD` | **567,18 MB** | **76,2×** | **41,65 s** |
| **DuckDB 2.0.1 + `delta-kernel` · Delta DV** | 703 DVs / 4 `.bin` (7,44 MB) | **700 `GET 200` integrais seriais** | **1.374,05 MB** | **184,6×** | **89,71 s** |

Dois controles cruzados dessa tabela mudam completamente a leitura arquitetural:

- **Mesmo Puffin de 1,23 MB, 49,7× mais bytes só pela troca de conector:** no Spark lendo Iceberg v3, `S3FileIO` transferiu `1,58 MB` (`1,29×`), enquanto `Hadoop S3A` transferiu `78,60 MB` (`63,9×`) porque streams `S3A` em modo sequencial padrão abrem `Range: bytes=offset-` até o EOF do objeto.
- **O penhasco do `delta_dv` não é exclusividade do DuckDB:** lendo a mesma tabela no **próprio Spark 4.0.5**, a `Q2` fria do `delta_dv` levou **41,65 s** — **18,0× mais lenta que o `delta_cow` no Spark (`2,31 s`)**, transferindo `567,2 MB` dos `4` arquivos `.bin` (`76,2×`; na `Q1` pontual do Spark foram `89,00 s` e `1.134,7 MB`!). O leitor DuckDB (`f41762b37b`) dobra essa conta para **89,71 s** porque, em vez de *range reads* paralelos, baixa o contêiner `.bin` inteiro (`GET 200`, `~2 MB` e `p50 = 127 ms` por chamada) **700 vezes em série** (`1,37 GB`, `184,6×` na `Q2` e `185,3×` na `Q1`).

### 1. Por que a `Q3` quente pinada cai de 88,5 s para 2,55 s enquanto `Q1` e `Q2` ficam presas perto de 90 s

No mesmo `cp=100`, medimos o DuckDB 2.0.1 em leituras frias, em leituras quentes com `ATTACH ... (TYPE delta, PIN_SNAPSHOT)` (com cache externo `off` e `on`) e num comparativo entre `delta_scan`, `ATTACH` e `ATTACH PIN_SNAPSHOT`.

| `delta_dv` `cp=100` (703 DVs) | Q1 pontual (ms) | Q2 faixa (ms) | Q3 scan total (ms) | I/O S3 observado por repetição (C3) |
|---|---:|---:|---:|---|
| C2 (0 ms) fria (`total_client_ms`) | 3.371,7 | 3.399,7 | 3.639,7 | 3.470 reqs / 1,547 GB GET na Q3 |
| C2 (0 ms) quente pin, cache ext. `off` | 3.234,5 | 3.222,0 | **981,7** | Q3 cai para 2.745–2.759 reqs / 166–168 MB |
| C2 (0 ms) quente pin, cache ext. `on` | 2.408,2 | 2.352,2 | **194,1** | Reuso de estado na Q3 com snapshot pinado |
| C3 (25 ms) fria (`total_client_ms`) | 90.345,2 | 89.708,0 | 88.518,1 | Q3 fria: 3.471 reqs, 703 GETs `.bin`, 1,547 GB |
| C3 (25 ms) quente pin, cache ext. `off` | 90.052,0 | 89.770,2 | **2.546,7** | **Q3: 0 GETs `.bin`**, 1.995 Parquet `206` + 764 HEADs (166,0 MB) |
| C3 (25 ms) quente pin, cache ext. `on` | 86.610,0 | 86.263,1 | **721,7** | **Q3: 0 GETs** + 764 HEADs; **Q1/Q2: 3 GETs Parquet, mas 703/700 GETs `.bin`** |
| C3 `delta_scan` quente (`nocache`) | 90.318,3 | 89.264,2 | 87.983,7 | 703 GETs `.bin` repetidos em toda consulta |
| C3 `ATTACH` recuperado (`--queries`)† | 89.760,3 | 89.414,7 | 88.186,2 | 703 GETs `.bin` repetidos na Q3 sem pin |
| C3 `ATTACH PIN` recuperado (`--queries`)† | 89.753,5 | 89.210,5 | **2.553,2** | Q2: 4.353 reqs (700 GETs `.bin`); Q3: 2.759 reqs (**0 GETs `.bin`**) |

*† Nota metodológica: os modos recuperados `ATTACH` (`attach_ms = 0,29 ms`) e `ATTACH PIN` (`attach_ms = 0,60 ms`) na C3 rodaram uma consulta por conexão DuckDB isolada via `--queries` e são apresentados como observações descritivas de execuções concluídas.*

Com `ATTACH ... PIN_SNAPSHOT` (lembrando o trade-off operacional: `PIN_SNAPSHOT` congela uma versão estática da tabela, trocando frescor dos dados por reuso de metadados), **a `Q3` quente fez zero `GETs .bin` nas cinco repetições**, caindo de 88,5 s para **2,55 s (`nocache`)** e **721,7 ms (`cached`, zero GETs e 1 `HEAD` de validação por cada um dos 764 Parquets ativos)**.

Já em `Q1` e `Q2` — consultas com predicados `WHERE` — o cache externo do DuckDB funcionou normalmente para os Parquets (`2.917 → 3` GETs Parquet na `Q2` `warm_cached`, poupando ~3,5 s), mas a extensão continuou reemitindo `GET 200` em `0101.json` + **703/700 `GET 200` seriais nos `.bin`** via cliente HTTP próprio (`object_store`), padrão consistente com a reexecução do replay sob pushdown de filtros reportada em `duckdb/duckdb-delta#417` (cujo teste causal isolado com `PUSHDOWN_FILTERS` entra na Parte 2).

### 2. O incidente dos 85 s: consequência de 700 `.bin` seriais, não espera ociosa (RFC 9110 §14.1.2)

Durante `cp=100` do `delta_dv` sob 25 ms, o log bruto da C3 registrou **16 respostas `GET 400`** em `delta_dv/_delta_log/00000000000000000101.json` — **todas estritamente fora das janelas publicadas** — sempre **84–86 s** após um `GET 200` inicial da mesma chave (`1.302.396 B`), enquanto consultas publicadas bem-sucedidas como `Q1`, `Q2` e `Q3` exibiram um par `200 → 206` nessa mesma marca de ~85 s.

Uma pergunta adversarial obrigatória era: *haveria um timeout ocioso de 85 s inflando artificialmente as consultas de ~90 s?* A linha do tempo segundo a segundo do `access.jsonl.gz` (Figura 6B) refuta essa hipótese de forma direta:

- **Zero segundo ocioso (`max_zero_gap = 0 s`):** em todas as consultas lentas e nos ~85 s que antecedem cada um dos 16 `GET 400`, o cliente completa ininterruptamente **71–97 `GET 200` seriais de `.bin` a cada 10 segundos** (`700` chamadas × `~121 ms` médios ≈ `85 s`), enquanto mantém aberto o stream de leitura de `0101.json` (cujo corpo o `nginx` já recebeu do upstream em `0,08–0,23 s`). Consultas abaixo de 85 s (`cp=10/25/50` em `4,7/19,7/42,9 s` e `Q3` pinada em `2,55 s`) têm **zero** `206` e **zero** `400`.
- **Custo da retomada `206` é de 26 ms (0,03% da query):** ao cruzar ~85 s na `Q2` fria, a retomada `GET 206` baixa os `117.845 B` finais de `0101.json` em **26 ms**, liberando nos 5 segundos seguintes (`85–90 s`) a rajada paralela de **3.651 requisições Parquet** (`2.944 GET 206` + `707 HEAD`, concorrência efetiva `>20×`).
- **Por que o EOF exato vira `HTTP 400`:** nos registros de bancada, quando a queda do stream ocorre após consumir todos os `1.302.396 B`, a tentativa de retomada envia `Range: bytes=1302396-1302395` (`first-pos > last-pos`), intervalo sintaticamente inválido pela **RFC 9110 §14.1.2** que o `RustFS 1.0.7` rejeita com `400 InvalidArgument`. Um controle elevando `send_timeout` e `keepalive_timeout` do `nginx` para `300s` manteve `200 → 206` aos 85 s; isolar qual camada (`object_store`/`reqwest`/TCP/upstream) fecha o stream ocioso aos ~85 s será alvo de reprodução mínima na Parte 2.

### 3. Recuperação de leitura não é eliminação física (a armadilha de LGPD/GDPR)

Em armazenamento estilo LSM, o estudo **Lethe** (Sarkar et al., SIGMOD 2020) expôs um risco regulatório frequentemente subestimado em Lakehouses: deleção lógica não apaga dados pessoais do armazenamento.

Na C3, rodar `REORG APPLY (PURGE)` no `delta_dv` levou **49,3 s** (`218,2 MB` reescritos), zerou `active_delete_vectors` de **703 para 0** e derrubou a `Q2` de `89,708 s` para `1,035 s` — poupando `88,7 s` já na primeira `Q2` fria naquele estado degradado (uma ilustração clara da magnitude da dívida em `cp=100`, não uma estimativa da frequência ótima `T*` de produção). Olhando só para o dashboard de latência, o problema parece encerrado. Agora olhe o inventário físico do bucket S3 antes e depois do `REORG`:

- **Antes do `REORG`:** `1.178` objetos (`2.210,3 MB`), com `764` Parquets ativos e `198` arquivos `.bin` (`297,8 MB`).
- **Depois do `REORG`:** `1.198` objetos (`2.428,6 MB`), dos quais apenas `79` Parquets (`1.542,3 MB`) estão ativos — continuam intactos no S3 **713 arquivos `.parquet` históricos não referenciados (`521,3 MB`) contendo fisicamente as linhas logicamente deletadas**, além dos mesmos **198 bitmaps posicionais `.bin` (`297,8 MB`)**.

Remover esses objetos do bucket exige o passo seguinte de coleta de lixo (`VACUUM` no Delta; `expire_snapshots` — complementado periodicamente por `remove_orphan_files` para artefatos órfãos de falhas — no Iceberg), sempre respeitando janelas seguras de retenção para leitores concorrentes (`RETAIN 0 HOURS` é estritamente controle de bancada isolada, nunca configuração de produção). E mesmo após o `VACUUM`, a eliminação efetiva sob LGPD/GDPR — que podemos definir conceitualmente como **Delete Persistence Latency** (`t_eliminação_física - t_exclusão_lógica`) — depende ainda de versionamento de objetos no S3, réplicas, backups imutáveis e prazos/bases legais de retenção.

---

## Matriz qualitativa de decisão arquitetural

Evito deliberadamente inventar limiares mágicos como *"troque de formato em `p = 0,8%`"* — não varremos todos os pontos de `(p, localidade, RTT, taxa de leitura)` neste primeiro artigo, e fabricar fronteiras numéricas é como nasce folclore técnico ruim. Em vez disso, esta é uma **matriz qualitativa ancorada nos regimes observados (C0–C3)** — distinguindo explicitamente os três quadrantes medidos diretamente da recomendação inferida de `C1 + C3` para mutações dispersas em nuvem (`C4`, prevista para a Parte 2):

![Matriz Qualitativa de Decisão Arquitetural ancorada nos regimes observados em C0–C3, separando células medidas de inferência C1+C3 e trazendo três regras operacionais sobre exclusão física LGPD, clientes S3 e observabilidade do catálogo.](/assets/posts/lakehouse-mutability/05-architecture-decision-matrix-pt.svg)

Se você levar apenas três checagens operacionais deste benchmark inteiro, leve estas:

1. **Meça a localidade espacial antes de escolher CoW vs. MoR.** Conhecer o churn `p` sem saber quantos arquivos físicos as mutações atingem é voar no escuro. Quando a grande maioria das mutações incide sobre poucos arquivos recentes ou faixas bem ordenadas (como na nossa janela quente de `12,5%` em `lomax_recency`), CoW com manutenção regular continua altamente competitivo e livre de dívida de leitura por DVs — trocando janela de *time travel* quando acoplado a `VACUUM` frequente.
2. **Audite o cliente S3 e o chattiness, não só o formato da tabela.** Trocar `S3FileIO → HadoopFileIO/S3A` dentro da mesma tabela Iceberg v3 custou `+31,25%` de tempo de DML, `+38,97%` de requisições e `49,7×` mais bytes de Puffin lidos na `Q2` sob 25 ms. Em object storage de nuvem, round-trips e política de `Range` dominam o volume bruto de bytes muito antes do que testes em loopback mostram.
3. **Trate compactação + expiração como um pipeline único e monitore o banco de catálogo.** `REORG PURGE` recupera leitura sem apagar arquivos físicos (`713` Parquets obsoletos com `521,3 MB` + `198 .bin` seguem no S3 até o `VACUUM`). E qualquer arquitetura de "zero PUT no S3" como o DuckLake Inline precisa entrar no orçamento de WAL (`6,14 GB` DML + `1,67 GB` flush), retenção pós-flush (`1,26 GB` até `VACUUM FULL`) e pausa de descarga (`62,6 s`).

---

## Limitações e próximos experimentos

Todo benchmark sério separa o que provou daquilo que permanece delimitado pelo desenho experimental:

- **Execução única (`n = 1`) e ordem fixa dos alvos:** C1, C2 e C3 são trajetórias determinísticas únicas em 32M de linhas; diferenças de grande magnitude (`7,06×`, `8,22×`, `10,87×`, `5,83×`, `184,6×` payload DV, `86,7×` recuperação) superam largamente o ruído de execução (`~5–7%`), mas contrastes finos não têm intervalo de confiança nesta Parte 1.
- **Assimetria operacional e validade interna:** `delta_cow` executou `VACUUM RETAIN 0 HOURS` a cada 5 commits para caber no disco da sandbox (abrindo mão de *time travel*, enquanto os alvos MoR/Inline retiveram os 100 snapshots); a seletividade final de `Q2` variou entre distribuições (`11,80%` na C1 vs. `8,20%` na C2/C3 pelo balanço líquido `D > I`); e os tetos de cgroup de `bench-duckdb`/`bench-rustfs` foram ampliados em runtime durante a C1 sem alterar `SET memory_limit = '5GB'` nem o `code_sha256`.
- **Validade de constructo:** tempo de parede não equivale linearmente à fatura financeira de nuvem; `pg_wal_lsn_diff` mede o WAL global da instância PostgreSQL; e o `+0,79%` do `ducklake_inline` combina `+29,6 s` de leitura CDC no S3 com `-26,7 s` de oscilação transacional no PG sob `PG netem = off`.
- **Rede controlada e nó único OSS:** `RustFS 1.0.7` atrás de `tc netem` FIFO modela RTT constante sem cauda `p99`, TLS ou throttling `503 SlowDown` por prefixo, em um único nó KVM (8 vCPUs / 16 GiB) com versões OSS pinadas (Delta 4.4.1, Iceberg 1.12.0, DuckLake 1.1, Spark 4.0.5, DuckDB 2.0.1, PostgreSQL 17.12) — fora do escopo de clusters multi-nó, contenção OCC multi-escritor e runtimes proprietários (Databricks Photon, Snowflake).

Todo o código, digests Docker, verificador automático de afirmações (`scripts/verify_article_claims.py`), auditor independente (`scripts/audit_artifacts.py --require-article-v1-pack` → `18 OK | 0 WARN | 0 FAIL`) e gerador determinístico dos 6 SVGs (`scripts/generate_editorial_svgs.py`) vivem em [lakehouse-mutability-bench](https://github.com/guitarsmile/lakehouse-mutability-bench). A **Parte 2** prioriza a grade `S3 × PostgreSQL` (C6), 3 réplicas com ordem balanceada (C8), microbenchmarks causais de `PUSHDOWN_FILTERS`, retomada aos 85 s e `S3A fadvise=random`, além dos ciclos independentes `T ∈ {10, 25, 50, 100}` para `T*` (C7), `uniform` a 25 ms (C4) e escala 100M (C5).

---

## Fechamento

Formatos modernos de Lakehouse parecem simples em slides de arquitetura porque slides escondem duas leis físicas: **ocupação de arquivos** e **round-trips HTTP**. Em 0 ms no notebook, *chattiness* é invisível e Deletion Vectors parecem almoço grátis. Adicione 25 ms de latência de nuvem ao longo de 100 commits na pilha OSS padrão, e o ranking vira por 5,83×, uma troca de conector custa +31,25% no DML e 49,7× em bytes de DV lidos, "zero escritas no S3" vira 6,14 GB de WAL no PostgreSQL e um comando de compactação que salva a latência de leitura ainda deixa 521,3 MB de Parquets obsoletos com linhas deletadas (e 297,8 MB de bitmaps `.bin`) aguardando `VACUUM` no S3.

*Boa arquitetura de dados raramente é escolher o formato de tabela mais novo. É saber onde suas mutações caem, contar as viagens de rede e conferir para onde o custo realmente foi.*

---

## Referências primárias e especificações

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
- **Especificações de protocolo:** [Delta Transaction Log Protocol v4.4.1 (Deletion Vectors)](https://github.com/delta-io/delta/blob/v4.4.1/PROTOCOL.md#deletion-vectors) · [Apache Iceberg Table Spec v3 & Puffin Spec](https://iceberg.apache.org/spec/#deletion-vectors) · [DuckLake 1.1 Specification](https://ducklake.select/docs/stable/specification/introduction)
