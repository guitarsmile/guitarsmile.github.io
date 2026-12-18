---
title: Por que escrevi 30 testes automatizados para o meu homelab
translation_key: homelab
topic: infra
date: 2026-12-03
slug: homelab-declarativo-testes-automatizados
tags: Infrastructure as Code, Ansible, pytest, Zero-Trust, Engenharia de Dados
summary: Queria saber se conseguiria reconstruir meu laboratório do zero. Hoje os testes detectam até configurações alteradas à mão fora do Git.
abstract: Dividi os testes em três grupos. O primeiro inspeciona o código antes da implantação. O segundo verifica o ambiente em execução. O terceiro detecta diferenças entre a configuração declarada e a real.
---

## O problema do "servidor artesanal"

Quem trabalha com plataformas de dados conhece bem o antipadrão do ambiente artesanal: alguém instala pacotes na mão, ajusta um firewall aqui, sobe um container ali e, seis meses depois, ninguém consegue reconstruir o ambiente sem dor de cabeça.

Quando comecei a construir meu laboratório pessoal para estudar **Engenharia de Dados, Automação e IA Generativa local**, decidi aplicar o mesmo rigor arquitetural que uso em plataformas corporativas — começando pela fundação antes de subir o primeiro serviço.

## Decisões arquiteturais (documentadas em ADRs)

Em vez de empilhar ferramentas sem critério, cada camada nasceu versionada em Git com critério objetivo de aceite (*Definition of Done*):

1. **Isolamento por design:** rede virtual dedicada (`KVM/libvirt` + `cloud-init`), zero portas expostas na rede local ou no roteador e acesso HTTPS privado via VPN mesh (Tailscale + Caddy com certificados Let's Encrypt automáticos).
2. **Automação idempotente:** todo o provisionamento do nó base (hardening SSH, UFW *default deny*, Docker Engine com rotação de logs e pools isolados, Caddy, backup e stacks) roda via roles **Ansible** que precisam encerrar com **`changed=0`**.
3. **Containers com fronteira rígida:** toda imagem em produção interna usa tag de versão pinada (nunca `:latest`) e todo bind de porta fica restrito a `127.0.0.1` para evitar o clássico bypass do Docker sobre regras de firewall (`UFW`).
4. **Backup 3-2-1 só existe depois do restore testado:** criptografia na origem com `restic`, escopo OAuth mínimo (`drive.file`), dump lógico consistente (`pg_dumpall`) antes do snapshot, alertas reais de falha via Telegram e teste de restauração validado byte a byte por **SHA-256**.

![Visão do homelab. As verificações cobrem os serviços privados de dados e os backups. A publicação no GitHub Pages é independente do ambiente privado.](/assets/posts/homelab/architecture-pt.svg)

## O que os testes verificam

Trazendo minha bagagem de engenharia de software e automação de testes, adicionei uma suíte determinística em **Python (`pytest` + `testinfra`)** dividida em três camadas:

- **`static` (< 1 s):** bloqueia arquivos `.env` ou chaves privadas rastreadas no Git, valida `shellcheck`, `yamllint`, sintaxe Ansible e garante que nenhum `compose.yaml` use `:latest` ou exponha portas fora de `127.0.0.1`.
- **`core` (testes positivos e negativos ao vivo):** verifica hardening efetivo do `sshd -T`, validade do certificado Let's Encrypt, saúde de containers, extensão `pgvector` no PostgreSQL, backup recente (< 48h) e **testes negativos de rede** provando que portas internas (`5432`, `5678`, `8090`, `8443`) recusam conexão fora da interface segura.
- **`drift`:** executa `ansible-playbook --check` e falha o teste caso qualquer alteração manual fora do Git tenha introduzido desvio de configuração.

## Próxima fronteira: Dados + IA Generativa + Grafos

Com a fundação testada e monitorada, a camada de workloads entrou no ar sobre **PostgreSQL 17 + `pgvector`** e **n8n**, pronta para alimentar pipelines reais de inteligência de mercado de vagas, análise em grafo de competências e experimentos de IA local com GPU sob demanda.

Infraestrutura confiável não depende de sorte — depende de contratos explícitos, automação idempotente e verificação contínua.
