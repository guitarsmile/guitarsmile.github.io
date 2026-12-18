---
title: Como avaliei meu assistente de IA local com 66 perguntas
translation_key: offline-assistant
topic: ai
date: 2026-12-09
slug: assistente-ia-local-offline-rag-medicao
tags: IA Local, RAG, Ollama, Retrieval, Agentes, Segurança
og_image: /assets/posts/assistente-ia-local/og-pt.png
summary: Mudei o prompt para corrigir uma pergunta. Quando repeti os testes, a qualidade média da busca caiu. Desfiz a mudança.
abstract: A busca híbrida melhorou os resultados, sobretudo nas continuações de conversa, mas aumentou o tempo até a primeira resposta. Uma tentativa de corrigir uma pergunta no prompt piorou o resultado geral. Desfiz a mudança e adotei uma regra específica.
---

## Por que offline, e por que medir

Meu homelab já tinha o que a maioria das empresas só guarda em planilhas espalhadas: runbooks, decisões de arquitetura (ADRs), inventário vivo e estado operacional, tudo versionado em Markdown. A pergunta que motivou o assistente foi simples: **e se eu conseguisse conversar com a minha própria infraestrutura, com citações, sem enviar nada para lugar nenhum?**

A resposta não podia ser "assinar uma API de nuvem". Três razões, nesta ordem:

1. **Soberania e privacidade:** as perguntas que faço dizem respeito à minha rede, aos meus dados e aos meus estudos. Nada disso sai do hardware próprio.
2. **Disponibilidade real:** o assistente precisa funcionar com a VM do servidor principal desligada, sem internet e sem quota.
3. **Engenharia, não demonstração:** o mercado está cheio de demos bonitas de IA local. Eu queria um sistema **medido como qualquer outro software**, com conjunto de avaliação, métrica de recuperação, latência registrada, testes automatizados e trade-offs documentados.

O resultado roda num desktop com **Ryzen 7 9800X3D, 64 GB de RAM (~59 GiB úteis no Linux) e uma RTX 5070 de 12 GB**, sobre **Ollama** em userspace. Não há dependência externa no servidor principal: apenas biblioteca padrão do Python 3, SQLite e a API HTTP local do Ollama.

## A base: um MoE de 35B a 39–52 tok/s numa GPU de 12 GB

O modelo central é um **Mixture-of-Experts (`qwen4:35b-a3b`)**: 35 bilhões de parâmetros totais (~36 GB em disco), mas apenas **~3 bilhões ativos por token**. Ele não cabe inteiro nos 12 GB de VRAM; o Ollama roda o modelo em offloading híbrido entre GPU e RAM (~21,8 GB combinados, com ~7,6 GB na VRAM). Dois ajustes fazem a diferença nesse orçamento: `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0`, cujo cache de KV quantizado libera VRAM para o contexto de **32k tokens**. No uso diário, a geração fica entre **38,9 e 52,0 tok/s**.

Sobre ele, um `Modelfile` dedicado cria o `daniel-assistant` com regras permanentes de comportamento: **responder com evidência e citações**, separar claramente o que foi *observado ao vivo* do que está *documentado*, oferecer trade-offs com plano de reversão e operar estritamente dentro da fronteira de menor privilégio do homelab. Fatos técnicos ficam nos documentos indexados: o prompt define postura, o RAG traz o conhecimento.

![Arquitetura 100% offline: núcleo Python stdlib, offloading híbrido GPU/RAM do qwen4:35b-a3b, voz em 0 MB de VRAM na CPU e fronteira de menor privilégio sem acesso externo.](/assets/posts/assistente-ia-local/arquitetura-hardware-pt.svg)

## Como medi a qualidade da busca híbrida

A recuperação funde **BM25 (SQLite FTS5)** e **vetores (`embeddinggemma`, 768d)** com *Reciprocal Rank Fusion* (`k=60`). Cada pergunta passa por até quatro consultas: a original; uma com a última mensagem da conversa concatenada (leva o assunto sem depender do LLM); uma **reescrita** do próprio modelo (temperatura 0) que troca linguagem coloquial pelos nomes usados nos documentos; e uma consulta fixa para perguntas sobre o próprio assistente. Depois da fusão entra um limite de 6 trechos por arquivo e, somente em continuações, o LLM reordena os melhores trechos, com documentação antes de código.

O índice só lê **arquivos rastreados pelo Git** dos meus repositórios, atualizado por hook `post-commit` e de forma incremental por SHA-256. Segredos são redigidos defensivamente, `.env` nunca entra, e **o conjunto de avaliação fica fora do índice** para o modelo não ler o gabarito.

Aqui está o que separa este projeto de "subi um RAG e ficou bom": mantenho um **conjunto-ouro de 66 perguntas** (38 diretas, 10 vagas e 14 continuações de conversa, mais 3 sobre o próprio assistente e 1 caso de controle) e meço `MRR@10`, `hit@5` e `hit@10`. Os números da virada, no índice em uso:

| Configuração | MRR@10 | hit@5 | hit@10 |
|---|---:|---:|---:|
| Linha de base (embedder anterior, só a pergunta, sem reescrita; 61 casos) | 0,439 | 0,672 | 0,689 |
| Após RAG híbrido + reescrita (62 casos) | 0,778 | 0,855 | 0,968 |
| Atual, com casos sobre o próprio assistente e controle (66 casos) | 0,774 | 0,894 | 0,970 |

Por estilo de pergunta, a maior vitória foi nas **vagas** (MRR de `0,087` para `0,612`) e nas **continuações** (`0,246 → 0,836`), exatamente os casos em que a busca ingênua falhava. O comparativo de embedders também foi medido: `embeddinggemma` (`0,620` sem reescrita) venceu `bge-m3` (`0,584`), `qwen3-embedding` (`0,566`) e os dois `nomic-embed-text` (`0,535`/`0,531`).

![Pipeline de 4 consultas do RAG híbrido (BM25 + embeddinggemma + RRF + rerank seletivo) e evolução medida de MRR@10 por estilo de pergunta e por embedder.](/assets/posts/assistente-ia-local/rag-hibrido-mrr-pt.svg)

**E o custo?** Honestidade: a busca a mais custa latência. O tempo até o primeiro token (medido com raciocínio/`think` desligado) foi de 7,2 s para 9,5 s numa pergunta nova, e de 7,9 s para 15,0 s numa continuação. Tentativas de cortar esse custo pioraram a qualidade de forma mensurável: reduzir candidatos derrubou o MRR das continuações de `0,836` para `0,690`, e desligar a reescrita derrubou para `0,482`. Decidi pagar os segundos. Também aprendi que **entre execuções existe ruído** (nos 62 casos anteriores, o mesmo índice rendeu MRR entre `0,784` e `0,800`): comparação só vale entre execuções seguidas, caso a caso.

## Agente com cartões de aprovação, nascido de falha real

O modo agente usa *tool calling* nativo sobre uma **allowlist fechada**: zero `shell=True`, zero `sudo`, e acesso restrito exclusivamente aos alvos explícitos do homelab. Ferramentas somente leitura rodam quando necessário; **ações mutáveis geram um cartão de aprovação de uso único na tela**. Nada executa sem o clique.

Esse desenho não nasceu na mesa; nasceu de dois incidentes reais:

- **Num primeiro incidente**, o assistente não enxergava dentro de uma VM de mídia e leu um `Exited (127)` do Docker como "comando ausente". Criei uma ferramenta somente leitura de diagnóstico por SSH (chave de host conferida, sem `sudo`) que devolve estado dos contêineres, erro de partida registrado e diagnóstico determinístico.
- **No incidente seguinte**, um cartão de "ligar a VM" foi aprovado e o serviço continuou fora do ar, porque montagem do disco, contêiner e túnel SSH eram passos manuais. O cartão evoluiu: hoje um único cartão sobe o serviço ponta a ponta (confere a RAM livre antes de ligar a VM, espera o IP, monta a biblioteca conferindo UUID, sobe o Compose, reabre o túnel SSH local e só declara pronto com o healthcheck verde).

Seguindo a mesma disciplina de qualidade do [artigo anterior](/posts/homelab-declarativo-testes-automatizados/), a allowlist, o catálogo de checagens, os cartões de aprovação e o endurecimento CSRF do painel local (`HttpOnly; SameSite=Strict` + verificação `Sec-Fetch-Site`) são cobertos por **suítes `pytest` e testes de mutação** que injetam falhas deliberadas (como gravar sem aprovação ou vazar segredo) para provar que os testes realmente barram regressões.

A lição de segurança é a mesma nos dois casos: **a superfície de ferramentas é uma superfície de ataque e de UX**. Allowlist fechada, aprovação humana para tudo que muta e diagnóstico determinístico para tudo que lê.

![Fluxo de segurança do Modo Agente: via somente leitura com allowlist fechada vs. via mutável bloqueada por cartão de aprovação de uso único e healthcheck final.](/assets/posts/assistente-ia-local/agente-aprovacao-pt.svg)

## Além do chat: voz na CPU, checagens, briefing e agente de código

- **Voz 100% na CPU (`0 MB` de VRAM):** transcrição local com `faster-whisper` (`large-v3-turbo` int8) e síntese neural PT-BR com `kokoro-onnx` (5 vozes com blending de estilo e geração frase a frase em streaming), com *auto-unload* após 10 minutos. Zero VRAM, zero `sudo`, isolado em diretório próprio.
- **Briefing diário sem LLM:** às 07:30 um serviço do usuário monta o resumo do dia só com leituras (checagens do catálogo, estado dos repositórios, uso das últimas 24 h e lembretes). VM desligada não conta como falha, porque as VMs do homelab sobem sob demanda.
- **Catálogo de checagens versionado:** cada parte do homelab tem uma definição declarativa de como verificar saúde, executada com allowlist de formatos exatos de `argv`. O próprio agente consulta esse catálogo antes de responder sobre estado.
- **Telemetria sem texto de conversa:** avaliações 👍/👎, medianas e p90 de latência e ferramentas com erro. A exportação de candidatos a avaliação é **recusada dentro de repositórios Git**, já que as conversas são pessoais.
- **Agente de código offline (`OpenCode`):** um segundo perfil de terminal com `edit` e `bash` em modo "perguntar antes". Começou no Ollama (`qwen4-coder`, `64k` de contexto), onde corrigiu 3 bugs sutis (timezones, valor `0.0` *falsy* e *symlink traversal*) validados com `pytest` 4/4, e depois ganhou um lançador sob demanda sobre `Basalt` (até `256k` de contexto) para sessões longas.

## Custos e decisões que revi

Nem tudo funcionou, e é isso que documentei:

- **Reordenação pelo LLM em todas as perguntas** não trouxe ganho nas diretas e custava `+3,9 s` por consulta; hoje roda só em continuações.
- **Mudar o prompt de reescrita para consertar um caso quebrou os outros:** nos 62 casos anteriores, o MRR caiu de `0,800` para `0,758`. A solução foi um padrão fixo estreito, não um prompt mais "esperto".
- **O runtime mais rápido ficou fora do assistente diário.** O `Basalt` com `Qwen4-35B-A3B` em NVFP4 derrubou o primeiro token de `15,33 s` para `1,01 s` em prompts longos (~11,5k tokens) e foi validado até **`256k` de contexto** (`100%` de acerto em testes *needle-in-a-haystack* até `184k` tokens, a `101–132 tok/s`) no perfil sob demanda do `OpenCode`. Mesmo assim, ficou **fora do roteamento do assistente diário**: fixa ~25 GiB de RAM e ocupa quase toda a VRAM, deixando os embeddings (usados em toda pergunta) disputando GPU. A ferramenta certa para um perfil de carga pode ser a escolha errada para outro; saber quando *não* usar a novidade mais rápida importa tanto quanto usá-la.

## Fechamento

Soberania digital, neste projeto, não é slogan. É um conjunto de decisões chatas e verificáveis: **medir a recuperação com conjunto-ouro, fechar a superfície de ferramentas por allowlist, pedir aprovação para tudo que muta, proteger contratos com testes de mutação, registrar latência e trade-offs e desfazer o que não se sustenta**. O assistente responde com citações porque cada afirmação tem uma fonte versionada; e quando eu mudar de ideia, a reversão já estava escrita antes do deploy.

Os próximos passos seguem o mesmo critério: tirar os embeddings da disputa de GPU, revisar periodicamente os candidatos com 👎 para evoluir o conjunto-ouro e conectar o índice ao resto das automações, sempre com critério de aceite antes, não depois.

*Infraestrutura confiável não depende de sorte. Assistente de IA confiável, também não: depende de métrica, fronteira e reversão.*
