# Technical Portfolio (`danielafonso.dev`)

Bilingual (PT-BR / EN) static technical portfolio and engineering blog built with pure Python 3 stdlib (zero external JS/npm dependencies) and deployed automatically to **GitHub Pages** via GitHub Actions.

## Local build & preview

```bash
python3 -m unittest discover -s tests -v
python3 scripts/build.py
python3 -m http.server 8088 --bind 127.0.0.1 --directory dist
```

Then open `http://127.0.0.1:8088/` (PT-BR) or `http://127.0.0.1:8088/en/` (EN).

## Tema e tipografia

A primeira visita usa o tema escuro. O controle no cabeçalho alterna entre claro e escuro e salva a escolha no navegador. Se o armazenamento estiver bloqueado, o tema escuro continua sendo o padrão. O site segue legível nos dois idiomas sem JavaScript. O monograma e as linhas da capa ficam em `assets/mark.svg` e `assets/curves.svg`. Cada traço no gráfico do estudo representa um arquivo.

As famílias [Newsreader](https://fonts.google.com/specimen/Newsreader) e [DM Sans](https://fonts.google.com/specimen/DM+Sans) são servidas do próprio domínio. Os arquivos WOFF2 do subconjunto latino e as duas licenças SIL Open Font License acompanham o projeto em `assets/fonts/`. Preserve as licenças ao redistribuir as fontes.

## Conteúdo e manutenção

- Edite a apresentação, os vínculos profissionais e a formação em `site.config.json`. A VLI aparece antes da MG Info por ser a alocação atual. Os períodos se sobrepõem e não devem ser somados ao atualizar o tempo de experiência. O valor da economia é uma estimativa da época da migração. A foto em `assets/daniel-afonso.png` é uma cópia local do retrato público do perfil `guitarsmile`. As imagens de compartilhamento da capa estão em `assets/profile-{pt,en}.png` (1200 × 630).
- O campo `personal_note` em cada idioma aceita Markdown em linha. O link para os testes automatizados abre o artigo sobre o laboratório pessoal no mesmo idioma.
- A abertura destaca o estudo indicado por `study_key` e o repositório em `study_code`. A comparação de 64 e 9 arquivos descreve o ensaio Delta Lake com 0,2% das linhas modificadas. Ao trocar de estudo, revise também `render_study` e o teste dos dados apresentados.
- Para publicar um artigo, crie um arquivo Markdown em `content/pt/posts/` ou `content/en/posts/`. Use o cabeçalho de um artigo existente como modelo. Mantenha o `slug` de artigos publicados. O campo `summary` vai para a lista, os metadados e o RSS. O campo `abstract` introduz o artigo. Os títulos de nível 2 formam o sumário.
- Use o mesmo `translation_key` nas duas versões de um artigo. Cada chave deve ser única por idioma. Sem tradução, o seletor abre a página inicial do outro idioma. A ordem e a data dos artigos não determinam os pares.
- O gerador estima o tempo de leitura de cada tradução a 200 palavras por minuto, com 30 segundos por figura, tabela ou bloco de código. Inclui a abertura e exclui a seção final de referências. A estimativa aparece no índice e no artigo.
- Para incluir um atalho na abertura de um estudo longo, marque um único subtítulo de nível 3 com `{#takeaways}` no fim da linha. A marca não altera os endereços do sumário. O aviso de rolagem aparece apenas nas tabelas mais largas que o espaço disponível.
- Salve as figuras em `assets/posts/`. Uma imagem Markdown em linha própria recebe legenda e ampliação. Sem JavaScript, o link abre o original. O CSS e o JavaScript são locais e independentes de bibliotecas externas.

## Acervo de artigos

O menu e os links de retorno dos textos abrem [o acervo em português](http://127.0.0.1:8088/artigos/) ou [em inglês](http://127.0.0.1:8088/en/articles/). O endereço antigo `/#writing` continua apontando para a seleção da capa. Ela exibe os dois artigos mais novos além do estudo em destaque. O acervo reúne todos os textos do idioma, em ordem de publicação, com o mais recente em destaque.

- No cabeçalho Markdown das duas traduções, use a mesma chave em `topic` (`data`, `ai`, `infra` ou `engineering`). Cadastre novos assuntos em `topics` no arquivo `site.config.json`. Só aparecem filtros para os assuntos já publicados.
- Use `tags` para incluir nomes de ferramentas e termos de busca. A pesquisa é feita no navegador, ignora acentos e procura o início das palavras. Um endereço com `?topic=data&q=spark` recupera os filtros.
- A ilustração padrão fica em `assets/covers/<topic>.svg`. Sem uma arte específica, o gerador usa `data.svg`. Para personalizar só um artigo, informe `cover` com o caminho local a partir de `/assets/` e proporção 880 × 520.
- O HTML contém todas as chamadas, inclusive para leitores sem JavaScript. Com JavaScript, o acervo mostra o primeiro artigo e mais seis. Cada clique em “Mostrar mais artigos” revela outros seis. A busca sempre percorre todo o acervo.

## Conferência antes da publicação

Os testes acima geram uma cópia em diretório temporário e verificam links, âncoras, traduções, figuras, metadados, RSS e sitemap. O build normal recria `dist/`. Na prévia, confira ambos os temas e idiomas em 320, 390, 768 e 1440 px. Percorra o menu e o sumário por teclado. Teste a troca de idioma dentro de cada artigo, a ampliação das figuras, o retorno com Esc e a cópia de código. Tabelas e blocos de código devem rolar dentro da própria área.

O fluxo de publicação no GitHub Pages continua associado ao push na `main`. Para reverter uma revisão, restaure a versão anterior dos arquivos de origem, incluindo os recursos correspondentes, e execute novamente testes e build. O resultado da prévia é local.

## Security & privacy boundary

- This repository is **public** and strictly isolated from private infrastructure repositories.
- Never commit secrets, personal hostnames/IPs, or proprietary corporate information.
