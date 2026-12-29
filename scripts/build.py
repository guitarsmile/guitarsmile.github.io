#!/usr/bin/env python3
"""Static site generator (PT/EN) for Daniel's Technical Portfolio.

Zero third-party dependencies: reads site.config.json and Markdown articles in
content/{pt,en}/posts/*.md and renders dist/ for GitHub Pages (with RSS + sitemap).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import html
import json
import math
from pathlib import Path
import re
import shutil


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


@dataclass(frozen=True)
class Post:
    lang: str
    title: str
    date: str
    slug: str
    reading_time: str
    translation_key: str
    abstract: str
    headings: list[tuple[str, str]]
    summary: str
    body_html: str
    source_path: Path
    og_image: str = ""
    topic: str = "engineering"
    tags: str = ""
    cover: str = ""

    @property
    def url_path(self) -> str:
        prefix = "/en" if self.lang == "en" else ""
        return f"{prefix}/posts/{self.slug}/"


def parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    if not raw.startswith("---\n"):
        return {}, raw
    parts = raw.split("\n---\n", 1)
    if len(parts) != 2:
        return {}, raw
    meta: dict[str, str] = {}
    for line in parts[0].splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            val = v.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            meta[k.strip()] = val
    return meta, parts[1].strip()


def render_inline(text: str) -> str:
    escaped = html.escape(text)
    code_spans: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        idx = len(code_spans)
        code_spans.append(f"<code>{match.group(1)}</code>")
        return f"\x00CODE{idx}\x00"

    def _img(match: re.Match[str]) -> str:
        alt = match.group(1)
        src = match.group(2)
        return f'<img src="{src}" alt="{alt}" decoding="async">'

    def _link(match: re.Match[str]) -> str:
        label = match.group(1)
        href = match.group(2)
        if href.startswith(("http://", "https://")):
            return f'<a href="{href}" target="_blank" rel="noopener noreferrer">{label}</a>'
        return f'<a href="{href}">{label}</a>'

    escaped = re.sub(r"`([^`]+)`", _stash_code, escaped)
    escaped = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _img, escaped)
    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    for idx, span in enumerate(code_spans):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", span)
    return escaped


def markdown_to_html(md_text: str, lang: str) -> tuple[str, list[tuple[str, str]]]:
    headings: list[tuple[str, str]] = []
    copy_label = "Copy" if lang == "en" else "Copiar"
    zoom_label = "Enlarge figure" if lang == "en" else "Ampliar figura"
    table_label = "Data table" if lang == "en" else "Tabela de dados"
    table_hint = "Scroll sideways to see all columns" if lang == "en" else "Deslize para ver todas as colunas"
    table_count = 0
    lines = md_text.splitlines()
    out: list[str] = []
    para: list[str] = []
    i = 0
    in_code = False
    code_lang = ""
    code_lines: list[str] = []

    def flush_para() -> None:
        if para:
            out.append("<p>" + render_inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        if in_code:
            if line.strip().startswith("```"):
                lang_label = f'<span class="code-lang">{html.escape(code_lang)}</span>' if code_lang else ""
                out.append(
                    '<div class="code-wrap">'
                    f'<div class="code-head">{lang_label}'
                    f'<button type="button" class="copy-btn" aria-live="polite" hidden>{copy_label}</button></div>'
                    f'<pre><code>{html.escape(chr(10).join(code_lines))}</code></pre></div>'
                )
                in_code = False
                code_lang = ""
                code_lines = []
            else:
                code_lines.append(line)
            i += 1
            continue

        stripped = line.strip()
        if stripped.startswith("```"):
            flush_para()
            in_code = True
            code_lang = stripped[3:].strip()
            code_lines = []
            i += 1
            continue

        if not stripped:
            flush_para()
            i += 1
            continue

        if re.match(r"^-{3,}$", stripped):
            flush_para()
            out.append("<hr>")
            i += 1
            continue

        m_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_h:
            flush_para()
            lvl = len(m_h.group(1))
            title = m_h.group(2)
            anchor = ""
            if lvl == 3 and title.endswith(" {#takeaways}"):
                title = title.removesuffix(" {#takeaways}")
                anchor = ' id="takeaways" tabindex="-1"'
            label = render_inline(title)
            if lvl == 2:
                section = f"section-{len(headings) + 1}"
                headings.append((section, label))
                anchor = f' id="{section}"'
            out.append(f"<h{lvl}{anchor}>{label}</h{lvl}>")
            i += 1
            continue

        if stripped.startswith("> "):
            flush_para()
            quotes = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quotes.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>" + "<br>".join(render_inline(q) for q in quotes) + "</blockquote>")
            continue

        if (
            stripped.startswith("|")
            and stripped.endswith("|")
            and i + 1 < len(lines)
            and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip())
        ):
            flush_para()

            def _split_row(row: str) -> list[str]:
                return [cell.strip() for cell in row.strip().strip("|").split("|")]

            headers = _split_row(stripped)
            sep_cells = _split_row(lines[i + 1])
            aligns: list[str] = []
            for cell in sep_cells:
                if cell.startswith(":") and cell.endswith(":"):
                    aligns.append("center")
                elif cell.endswith(":"):
                    aligns.append("right")
                else:
                    aligns.append("left")
            i += 2
            body_rows: list[list[str]] = []
            while i < len(lines):
                s = lines[i].strip()
                if s.startswith("|") and s.endswith("|"):
                    body_rows.append(_split_row(s))
                    i += 1
                else:
                    break

            def _cell_style(idx: int) -> str:
                al = aligns[idx] if idx < len(aligns) else "left"
                return f' style="text-align:{al}"' if al != "left" else ""

            th_html = "".join(f"<th{_cell_style(idx)}>{render_inline(c)}</th>" for idx, c in enumerate(headers))
            tr_html = "".join(
                "<tr>"
                + "".join(f"<td{_cell_style(idx)}>{render_inline(c)}</td>" for idx, c in enumerate(row))
                + "</tr>"
                for row in body_rows
            )
            table_count += 1
            out.append(
                f'<span class="table-hint" id="table-hint-{table_count}" hidden>'
                f'<span aria-hidden="true">↔</span> {table_hint}</span>'
                f'<div class="table-wrap" role="region" tabindex="0" aria-label="{table_label}"><table>'
                f"<thead><tr>{th_html}</tr></thead>"
                f"<tbody>{tr_html}</tbody>"
                "</table></div>"
            )
            continue

        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m_img:
            flush_para()
            alt = html.escape(m_img.group(1).strip())
            raw_src = m_img.group(2).strip()
            src = html.escape(raw_src)
            # Os originais continuam acessíveis sem JavaScript.
            dimensions = ""
            if raw_src.startswith("/assets/") and raw_src.endswith(".svg"):
                svg = (ROOT / raw_src.lstrip("/")).read_text(encoding="utf-8")
                size = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg)
                if size:
                    dimensions = f' width="{size[1]}" height="{size[2]}"'
            out.append(
                f'<figure class="article-fig"><a href="{src}" class="zoom">'
                f'<img src="{src}" alt="{alt}"{dimensions} decoding="async" loading="lazy">'
                f'<span>{zoom_label} <span aria-hidden="true">↗</span></span></a>'
                f'<figcaption>{alt}</figcaption></figure>'
            )
            i += 1
            continue

        if re.match(r"^[-*]\s+", stripped) or re.match(r"^\d+\.\s+", stripped):
            flush_para()
            ordered = bool(re.match(r"^\d+\.\s+", stripped))
            tag = "ol" if ordered else "ul"
            items = []
            while i < len(lines):
                s = lines[i].strip()
                m_u = re.match(r"^[-*]\s+(.+)$", s)
                m_o = re.match(r"^\d+\.\s+(.+)$", s)
                if (not ordered and m_u) or (ordered and m_o):
                    content = (m_o if ordered else m_u).group(1)  # type: ignore[union-attr]
                    items.append(f"<li>{render_inline(content)}</li>")
                    i += 1
                else:
                    break
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue

        para.append(stripped)
        i += 1

    flush_para()
    return "\n".join(out), headings


def estimate_reading_time(body_html: str, abstract: str) -> str:
    """Conta o texto visível e reserva 30 segundos por figura, tabela ou bloco de código."""
    body = re.split(r"<h2\b[^>]*>(?:Referências|(?:Primary )?References)\b", body_html, maxsplit=1, flags=re.I)[0]
    prose, blocks = re.subn(r"<(figure|table|pre)\b.*?</\1>", " ", body, flags=re.S)
    text = abstract + " " + html.unescape(re.sub(r"<[^>]+>", " ", prose))
    words = sum(any(c.isalnum() for c in token) for token in text.split())
    return f"{max(1, math.ceil(words / 200 + blocks / 2))} min"


def load_posts(lang: str) -> list[Post]:
    posts_dir = ROOT / "content" / lang / "posts"
    if not posts_dir.is_dir():
        return []
    posts: list[Post] = []
    for path in sorted(posts_dir.glob("*.md"), reverse=True):
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        body_html, headings = markdown_to_html(body, lang)
        posts.append(
            Post(
                lang=lang,
                title=meta.get("title", path.stem),
                date=meta.get("date", "2026-12-03"),
                slug=meta.get("slug", path.stem),
                reading_time=estimate_reading_time(body_html, meta.get("abstract") or meta.get("summary", "")),
                translation_key=meta.get("translation_key", ""),
                abstract=meta.get("abstract", ""),
                headings=headings,
                summary=meta.get("summary", ""),
                body_html=body_html,
                source_path=path,
                og_image=meta.get("og_image", ""),
                topic=meta.get("topic", "engineering"),
                tags=meta.get("tags", ""),
                cover=meta.get("cover", ""),
            )
        )
    posts.sort(key=lambda p: p.date, reverse=True)
    return posts


def home(lang: str) -> str:
    return "/en/" if lang == "en" else "/"


def archive(lang: str) -> str:
    return "/en/articles/" if lang == "en" else "/artigos/"


def date_label(date: str, lang: str) -> str:
    d = datetime.strptime(date, "%Y-%m-%d")
    if lang == "en":
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        return f"{months[d.month - 1]} {d.day}, {d.year}"
    months = "jan fev mar abr mai jun jul ago set out nov dez".split()
    return f"{d.day} {months[d.month - 1]} {d.year}"


def render_shell(cfg: dict, lang: str, title: str, description: str, body: str,
                 path: str, alternate: str, og_image: str = "", article: bool = False) -> str:
    en = lang == "en"
    locale, other = ("en", "pt-BR") if en else ("pt-BR", "en")
    base = cfg["site_url"].rstrip("/")
    root = home(lang)
    index = archive(lang)
    active = ' aria-current="page"' if path == index else (' aria-current="location"' if article else '')
    archive_assets = ""
    if path == index:
        archive_assets = """
  <link rel="stylesheet" href="/assets/archive.css">
  <script type="module" src="/assets/archive.js"></script>"""
    other_root = home("pt" if en else "en")
    canonical = html.escape(base + path)
    image = html.escape(og_image or f"/assets/profile-{lang}.png")
    if image.startswith("/"):
        image = base + image
    alt_links = f'<link rel="alternate" hreflang="{locale}" href="{canonical}">'
    if alternate:
        alt_links += f'\n  <link rel="alternate" hreflang="{other}" href="{base}{alternate}">'
    name, title, description = map(html.escape, (cfg["author_name"], title, description))
    linkedin = html.escape(cfg["linkedin_url"])
    github = html.escape(cfg["github_url"])
    email = html.escape(cfg[lang]["email"])
    switch_label = "Switch to Portuguese" if en else "Mudar para inglês"
    switch = (f'<a class="language" href="{alternate or other_root}" hreflang="{other}" '
              f'aria-label="{switch_label}">{"PT" if en else "EN"}</a>')
    selected = f'<span aria-current="true">{"EN" if en else "PT"}</span>'
    brand = f'<a class="brand" href="{root}" aria-label="{name}"><span aria-hidden="true"></span></a>'
    return f"""<!doctype html>
<html lang="{locale}" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <meta name="description" content="{description}">
  <meta name="author" content="{name}">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
  <meta property="og:type" content="{'article' if article else 'website'}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{image}">
  <meta property="og:locale" content="{'en_US' if en else 'pt_BR'}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:image" content="{image}">
  <link rel="canonical" href="{canonical}">
  {alt_links}
  <link rel="alternate" type="application/rss+xml" title="RSS" href="{root}feed.xml">
  <link rel="icon" href="/assets/mark.svg" type="image/svg+xml">
  <script>try {{if (localStorage.getItem("theme") === "light") document.documentElement.dataset.theme = "light"}} catch {{}}</script>
  <link rel="preload" href="/assets/fonts/newsreader.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="/assets/fonts/dm-sans.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="/assets/site.css">
  <script defer src="/assets/site.js"></script>{archive_assets}
</head>
<body>
  <a class="skip" href="#main">{"Skip to content" if en else "Pular para o conteúdo"}</a>
  <header class="masthead">
    <div class="wrap bar">
      {brand}
      <nav aria-label="{'Main' if en else 'Principal'}">
        <a href="{root}#projects">{"Study" if en else "Estudo"}</a>
        <a href="{root}#experience">{"Experience" if en else "Trajetória"}</a>
        <a href="{index}"{active}>{"Articles" if en else "Artigos"}</a>
        <a href="{root}#education">{"Education" if en else "Formação"}</a>
      </nav>
      <div class="tools">
        <div class="languages">
          {switch if en else selected}<span aria-hidden="true">/</span>{selected if en else switch}
        </div>
        <button type="button" id="theme" aria-label="{'Light theme' if en else 'Tema claro'}" hidden>
          <svg class="moon" width="19" height="19" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linejoin="round">
            <path d="M20.9 14.1A9.2 9.2 0 0 1 9.9 3.1a9.2 9.2 0 1 0 11 11Z"/>
          </svg>
          <svg class="sun" width="21" height="21" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
            <circle cx="12" cy="12" r="4.4"/><path d="M12 1v2.6M12 20.4V23M1 12h2.6M20.4 12H23M4.25 4.25l1.86 1.86m11.78 11.78 1.86 1.86M4.25 19.75l1.86-1.86M17.89 6.11l1.86-1.86"/>
          </svg>
        </button>
      </div>
    </div>
  </header>
  <main class="{'home' if path == root else 'wrap'}" id="main">{body}</main>
  <footer>
    <div class="wrap foot">
      {brand}
      <span>© {datetime.now().year} {name} · {html.escape(cfg[lang]['location'])}</span>
      <div class="links">
        <a href="mailto:{email}">{email}</a>
        <span class="foot-nav">
          <a href="{linkedin}">LinkedIn</a>
          <a href="{github}">GitHub</a>
          <a href="{root}feed.xml">RSS</a>
        </span>
      </div>
    </div>
  </footer>
</body>
</html>
"""


def arrow(external: bool = False) -> str:
    direction = "M5 15 15 5M5 5h10v10" if external else "M2 10h16m-6-6 6 6-6 6"
    return (f'<svg class="arrow" aria-hidden="true" width="20" height="20" viewBox="0 0 20 20"'
            f' fill="none" stroke="currentColor" stroke-width="1.5"><path d="{direction}"/></svg>')


def render_name(name: str) -> str:
    first, _, last = name.rpartition(" ")
    return f'{html.escape(first)} <em>{html.escape(last)}</em>' if first else html.escape(name)


def render_study(cfg: dict, lang: str, post: Post) -> str:
    en = lang == "en"
    loc = cfg[lang]
    labels = ("Scattered updates", "Clustered updates") if en else ("Alterações dispersas", "Alterações concentradas")
    groups = []
    for count, label in zip((64, 9), labels):
        cells = "".join(f'<i class="{"filled" if i < count else "empty"}"></i>' for i in range(64))
        groups.append(f"""<div class="sample">
          <div class="bar-label"><span>{label}</span>
            <span><strong>{count}</strong> {"of" if en else "de"} 64</span>
          </div>
          <div aria-hidden="true" class="matrix">{cells}</div>
        </div>""")
    return f"""
    <section id="projects" class="study">
      <div class="feature wrap">
        <div>
          <p class="eyebrow">{"Featured study" if en else "Estudo em destaque"} <span>Delta Lake</span></p>
          <h2>{html.escape(loc["question"])}</h2>
          <p>{html.escape(loc["study"])}</p>
          <p class="takeaway">{html.escape(loc["study_takeaway"])}</p>
          <div class="links">
            <a href="{post.url_path}">{"Read the study" if en else "Ler estudo"} {arrow()}</a>
            <a href="{html.escape(cfg['study_code'])}">{"View code" if en else "Ver código"} {arrow(True)}</a>
          </div>
        </div>
        <figure>
          <figcaption><span>{"Files rewritten" if en else "Arquivos reescritos"}</span><span>Fig. 01</span></figcaption>
          {''.join(groups)}
        </figure>
      </div>
    </section>"""


def render_job(job: dict) -> str:
    roles = []
    for role in job["roles"]:
        context = html.escape(role.get("context", ""))
        date = html.escape(role.get("date", ""))
        outcome = ""
        if role.get("impact"):
            outcome = f'<p>{html.escape(role["impact"])} <strong>{html.escape(role["result"])}</strong></p>'
        roles.append(f"""<div class="role">
          <div class="row"><h4>{html.escape(role['title'])}</h4>{f'<small>{date}</small>' if date else ''}</div>
          {f'<p class="client">{context}</p>' if context else ''}
          {outcome}
          <p>{html.escape(role['text'])}</p>
        </div>""")
    return f"""<div class="entry">
        <div class="employer"><h3>{html.escape(job["company"])}</h3><small>{html.escape(job["date"])}</small></div>
        <div>{''.join(roles)}</div>
      </div>"""


def render_home(cfg: dict, lang: str, posts: list[Post]) -> str:
    en = lang == "en"
    loc = cfg[lang]
    role = html.escape(cfg["role"])
    featured = next((p for p in posts if p.translation_key == cfg["study_key"]), None)
    study = render_study(cfg, lang, featured) if featured else '<div id="projects"></div>'
    recent = [p for p in posts if p != featured][:2]
    articles = "".join(f"""<a class="entry note" href="{p.url_path}">
        <small><time datetime="{p.date}">{date_label(p.date, lang)}</time> · {html.escape(p.reading_time)}</small>
        <div><h3>{html.escape(p.title)}</h3><p>{html.escape(p.summary)}</p></div>{arrow()}
      </a>""" for p in recent)
    education = "".join(f"""<div class="entry">
        <small>{html.escape(degree['date'])}</small>
        <div><h3>{html.escape(degree['title'])}</h3><p>{html.escape(degree['text'])}</p></div>
      </div>""" for degree in loc["degrees"])
    jobs = "".join(render_job(job) for job in loc["jobs"])
    body = f"""
    <section class="hero" id="expertise">
      <div class="wrap cover">
        <div class="identity">
          <p lang="en" class="eyebrow">{role}</p>
          <h1>{render_name(cfg["author_name"])}</h1>
        </div>
        <div class="portrait-frame">
          <img class="portrait" src="/assets/daniel-afonso.png" width="460" height="460" alt="" fetchpriority="high">
        </div>
        <div class="intro">
          <p class="tagline">{html.escape(loc["tagline"])}</p>
          <p>{html.escape(loc["intro"])}</p>
          <p class="personal-note">{render_inline(loc["personal_note"])}</p>
          <div class="links">
            <a class="primary" href="{html.escape(cfg['linkedin_url'])}">{"Connect on LinkedIn" if en else "Conversar pelo LinkedIn"} {arrow(True)}</a>
            <a href="{html.escape(cfg['github_url'])}">GitHub {arrow(True)}</a>
            <a href="mailto:{html.escape(loc['email'])}">{html.escape(loc['email'])}</a>
          </div>
        </div>
      </div>
    </section>
    {study}
    <section id="experience" class="wrap listing">
      <h2>{"Experience" if en else "Trajetória"}</h2>
      <p>{html.escape(loc['experience_intro'])}</p>
      {jobs}
    </section>
    <section id="writing" class="wrap listing">
      <header class="writing-heading">
        <h2>{"Technical articles" if en else "Artigos técnicos"}</h2>
        <a href="{archive(lang)}">{"View all articles" if en else "Ver todos os artigos"} {arrow()}</a>
      </header>
      {articles}
    </section>
    <section id="education" class="wrap listing">
      <h2>{"Education" if en else "Formação"}</h2>
      <p>{html.escape(loc['university'])} (UTFPR)</p>
      {education}
    </section>
    """
    return render_shell(cfg, lang, f'{cfg["author_name"]} — {cfg["role"]}', loc["meta_description"],
                        body, home(lang), home("pt" if en else "en"))


def archive_entry(cfg: dict, post: Post, lead: bool) -> str:
    en = post.lang == "en"
    topic = html.escape(cfg["topics"][post.topic][post.lang])
    cover = post.cover or f"/assets/covers/{post.topic}.svg"
    if not post.cover and not (ROOT / cover.lstrip("/")).is_file():
        cover = "/assets/covers/data.svg"
    return f"""<article class="paper{' lead' if lead else ''}" data-topic="{html.escape(post.topic)}"
          data-tags="{html.escape(post.tags)}">
        <a href="{post.url_path}" aria-label="{html.escape(post.title)}">
          <img class="cover-art" alt="" width="880" height="520" src="{html.escape(cover)}"
              {'fetchpriority="high"' if lead else 'loading="lazy"'} decoding="async">
          <div class="paper-copy">
            <div class="paper-info"><span>{topic}</span>
              <small><time datetime="{post.date}">{date_label(post.date, post.lang)}</time> · {post.reading_time}</small>
            </div>
            <h2>{html.escape(post.title)}</h2>
            <p>{html.escape(post.summary)}</p>
            <span class="read">{"Read article" if en else "Ler artigo"} {arrow()}</span>
          </div>
        </a>
      </article>"""


def render_archive(cfg: dict, lang: str, posts: list[Post]) -> str:
    en = lang == "en"
    loc = cfg[lang]
    name = html.escape(cfg["author_name"])
    title = "Technical articles" if en else "Artigos técnicos"
    search = "Search articles" if en else "Buscar artigos"
    filters = []
    topics = {post.topic for post in posts}
    unknown = topics.difference(cfg["topics"])
    if unknown:
        raise ValueError(f"Unknown article topics: {sorted(unknown)}")
    for key, labels in cfg["topics"].items():
        if key not in topics:
            continue
        label = html.escape(labels[lang])
        short = html.escape(labels.get("short_" + lang, ""))
        text = f'<span>{label}</span><span class="short">{short}</span>' if short else label
        filters.append(f'<button type="button" data-topic="{html.escape(key)}" aria-label="{label}" '
                       f'aria-pressed="false">{text}</button>')
    entries = "\n".join(archive_entry(cfg, post, i == 0) for i, post in enumerate(posts))
    base = cfg["site_url"].rstrip("/")
    collection = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": title,
        "url": base + archive(lang),
        "inLanguage": "en" if en else "pt-BR",
        "author": {"@type": "Person", "name": cfg["author_name"], "url": base + home(lang)},
        "mainEntity": {
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": p.title, "url": base + p.url_path}
                for i, p in enumerate(posts, start=1)
            ],
        },
    }
    structured = json.dumps(collection, ensure_ascii=False).replace("<", "\\u003c")
    body = f"""
    <script type="application/ld+json">{structured}</script>
    <div class="archive">
      <header class="archive-head">
        <a class="eyebrow" href="{home(lang)}">{name}</a>
        <h1>{"Technical <em>articles</em>" if en else "Artigos <em>técnicos</em>"}</h1>
        <p>{html.escape(loc["articles_intro"])}</p>
        <a class="rss-link" href="{home(lang)}feed.xml">
          <svg aria-hidden="true" width="17" height="17" viewBox="0 0 20 20" fill="currentColor">
            <circle cx="4" cy="16" r="1.7"/>
            <path d="M2.5 9.5a8 8 0 0 1 8 8M2.5 3a14.5 14.5 0 0 1 14.5 14.5" stroke="currentColor"
              stroke-width="1.7" stroke-linecap="round" fill="none"/>
          </svg>{"RSS feed" if en else "Feed RSS"}
        </a>
      </header>
      <div class="explore" hidden>
        <div class="topics" role="group" aria-label="{'Filter by topic' if en else 'Filtrar por assunto'}">
          <button type="button" data-topic="" aria-pressed="true">{"All" if en else "Todos"}</button>
          {''.join(filters)}
        </div>
        <label class="search">
          <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            stroke-width="1.7" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/></svg>
          <input type="search" aria-label="{search}" placeholder="{search}" maxlength="100" autocomplete="off">
        </label>
      </div>
      <div class="results"><span role="status"></span>
        <button type="button" hidden>{"Clear filters" if en else "Limpar filtros"}</button>
      </div>
      <div class="papers">{entries}</div>
      <button class="more" type="button" hidden>{"Show more articles" if en else "Mostrar mais artigos"} {arrow()}</button>
    </div>"""
    return render_shell(cfg, lang, f'{title} — {cfg["author_name"]}', loc["articles_description"], body,
                        archive(lang), archive("pt" if en else "en"))


def render_post(cfg: dict, post: Post, alt_post_url: str) -> str:
    en = post.lang == "en"
    back = f'<a href="{archive(post.lang)}">← {"All articles" if en else "Todos os artigos"}</a>'
    toc = ""
    jump = ""
    if 'id="takeaways"' in post.body_html:
        label = "Jump to the practical checks" if en else "Ir às três verificações práticas"
        jump = f'<a class="jump" href="#takeaways">{label} <span aria-hidden="true">↓</span></a>'
    if post.headings:
        items = "".join(f'<li><a href="#{key}">{title}</a></li>' for key, title in post.headings)
        toc = f'<details class="toc"><summary>{"Contents" if en else "Sumário"}</summary><ol>{items}</ol></details>'
    dialog = ""
    if 'class="article-fig"' in post.body_html:
        dialog = f"""<dialog id="figure" aria-label="{'Enlarged figure' if en else 'Figura ampliada'}">
          <form method="dialog">
            <button type="button" id="zoom" aria-pressed="false">{"Zoom in" if en else "Aumentar"}</button>
            <button autofocus>{"Close" if en else "Fechar"} ×</button>
          </form>
          <div tabindex="0" class="canvas"><img alt=""></div>
        </dialog>"""
    body = f"""
    <article class="prose">
      <header>
        {back}
        <p class="article-date"><time datetime="{post.date}">{date_label(post.date, post.lang)}</time> · {html.escape(post.reading_time)}</p>
        <h1>{html.escape(post.title)}</h1>
        <div class="byline"><img width="34" height="34" src="/assets/daniel-afonso.png" alt="">{html.escape(cfg["author_name"])}</div>
        <p class="abstract">{html.escape(post.abstract or post.summary)}</p>
        {jump}
        {toc}
      </header>
      {post.body_html}
      <div class="links after-post">{back}
        <div class="links">
          <a href="mailto:{html.escape(cfg[post.lang]['email'])}">{html.escape(cfg[post.lang]['email'])}</a>
          <a href="{html.escape(cfg['linkedin_url'])}">{"Connect on LinkedIn" if en else "Conversar pelo LinkedIn"} {arrow(True)}</a>
        </div>
      </div>
    </article>
    {dialog}
    """
    return render_shell(cfg, post.lang, f'{post.title} — {cfg["author_name"]}', post.summary,
                        body, post.url_path, alt_post_url, post.og_image, article=True)


def translation_index(posts: list[Post]) -> dict[str, str]:
    index = {}
    for post in posts:
        if not post.translation_key:
            continue
        if post.translation_key in index:
            raise ValueError(f"Duplicate translation_key in {post.source_path}")
        index[post.translation_key] = post.url_path
    return index


def render_rss(cfg: dict, lang: str, posts: list[Post]) -> str:
    site_url = cfg["site_url"].rstrip("/")
    link = f"{site_url}/en/" if lang == "en" else f"{site_url}/"
    items = []
    for p in posts:
        pub = datetime.strptime(p.date, "%Y-%m-%d").replace(tzinfo=timezone.utc).strftime("%a, %d %b %Y 12:00:00 +0000")
        items.append(
            f"  <item>\n"
            f"    <title>{html.escape(p.title)}</title>\n"
            f"    <link>{site_url}{p.url_path}</link>\n"
            f"    <guid>{site_url}{p.url_path}</guid>\n"
            f"    <pubDate>{pub}</pubDate>\n"
            f"    <description>{html.escape(p.summary)}</description>\n"
            f"  </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>\n'
        f'  <title>{html.escape(cfg["author_name"])} — {html.escape(cfg["role"])}</title>\n'
        f"  <link>{link}</link>\n"
        f'  <description>{html.escape(cfg[lang]["meta_description"])}</description>\n'
        + "\n".join(items)
        + "\n</channel></rss>\n"
    )


def render_sitemap(cfg: dict, paths: list[str]) -> str:
    site_url = cfg["site_url"].rstrip("/")
    entries = "\n".join(f"  <url><loc>{site_url}{p}</loc></url>" for p in paths)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )


def main() -> None:
    cfg = json.loads((ROOT / "site.config.json").read_text(encoding="utf-8"))
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    (DIST / ".nojekyll").write_text("", encoding="utf-8")
    custom_domain = cfg.get("custom_domain", "").strip()
    if custom_domain:
        (DIST / "CNAME").write_text(f"{custom_domain}\n", encoding="utf-8")
    assets_src = ROOT / "assets"
    if assets_src.is_dir():
        shutil.copytree(assets_src, DIST / "assets")

    posts_pt = load_posts("pt")
    posts_en = load_posts("en")

    (DIST / "index.html").write_text(render_home(cfg, "pt", posts_pt), encoding="utf-8")
    (DIST / "en").mkdir(parents=True, exist_ok=True)
    (DIST / "en" / "index.html").write_text(render_home(cfg, "en", posts_en), encoding="utf-8")

    all_paths = ["/", "/en/"]
    for lang, posts in (("pt", posts_pt), ("en", posts_en)):
        path = archive(lang)
        target = DIST / path.lstrip("/") / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_archive(cfg, lang, posts), encoding="utf-8")
        all_paths.append(path)

    for posts, translations in ((posts_pt, posts_en), (posts_en, posts_pt)):
        alternate = translation_index(translations)
        for p in posts:
            target = DIST / p.url_path.lstrip("/") / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_post(cfg, p, alternate.get(p.translation_key, "")), encoding="utf-8")
            all_paths.append(p.url_path)

    (DIST / "feed.xml").write_text(render_rss(cfg, "pt", posts_pt), encoding="utf-8")
    (DIST / "en" / "feed.xml").write_text(render_rss(cfg, "en", posts_en), encoding="utf-8")
    (DIST / "sitemap.xml").write_text(render_sitemap(cfg, all_paths), encoding="utf-8")
    print(f"Built {len(all_paths)} pages into {DIST}")


if __name__ == "__main__":
    main()
