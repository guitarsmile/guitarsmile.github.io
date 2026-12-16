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
    tags: list[str]
    summary: str
    body_html: str
    source_path: Path
    og_image: str = ""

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


def markdown_to_html(md_text: str) -> str:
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
                    '<button type="button" class="copy-btn" onclick="copyCode(this)">Copy</button></div>'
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
            out.append(f"<h{lvl}>{render_inline(m_h.group(2))}</h{lvl}>")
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
            out.append(
                '<div class="table-wrap"><table>'
                f"<thead><tr>{th_html}</tr></thead>"
                f"<tbody>{tr_html}</tbody>"
                "</table></div>"
            )
            continue

        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m_img:
            flush_para()
            alt = html.escape(m_img.group(1).strip())
            src = html.escape(m_img.group(2).strip())
            caption = f"<figcaption>{alt}</figcaption>" if alt else ""
            out.append(
                f'<figure class="article-fig"><img src="{src}" alt="{alt}" decoding="async">{caption}</figure>'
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
    return "\n".join(out)


def load_posts(lang: str) -> list[Post]:
    posts_dir = ROOT / "content" / lang / "posts"
    if not posts_dir.is_dir():
        return []
    posts: list[Post] = []
    for path in sorted(posts_dir.glob("*.md"), reverse=True):
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        tags = [t.strip() for t in meta.get("tags", "").split(",") if t.strip()]
        posts.append(
            Post(
                lang=lang,
                title=meta.get("title", path.stem),
                date=meta.get("date", "2026-12-03"),
                slug=meta.get("slug", path.stem),
                reading_time=meta.get("reading_time", "4 min"),
                tags=tags,
                summary=meta.get("summary", ""),
                body_html=markdown_to_html(body),
                source_path=path,
                og_image=meta.get("og_image", ""),
            )
        )
    posts.sort(key=lambda p: p.date, reverse=True)
    return posts


BASE_CSS = """
:root {
  --bg: #090d16;
  --bg-elev: #111827;
  --bg-card: #131c2e;
  --border: #22304a;
  --text: #e6edf7;
  --muted: #95a4bd;
  --accent: #38bdf8;
  --accent-2: #34d399;
  --accent-soft: rgba(56, 189, 248, 0.12);
  --shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
}
html[data-theme="light"] {
  --bg: #f8fafc;
  --bg-elev: #ffffff;
  --bg-card: #ffffff;
  --border: #dbe3ef;
  --text: #0f172a;
  --muted: #475569;
  --accent: #0284c7;
  --accent-2: #059669;
  --accent-soft: rgba(2, 132, 199, 0.09);
  --shadow: 0 10px 26px rgba(15, 23, 42, 0.07);
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  font-family: Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.container { max-width: 1060px; margin: 0 auto; padding: 0 1.25rem; }

header.site-nav {
  position: sticky; top: 0; z-index: 40;
  backdrop-filter: blur(12px);
  background: color-mix(in srgb, var(--bg) 84%, transparent);
  border-bottom: 1px solid var(--border);
}
.nav-inner {
  display: flex; align-items: center; justify-content: space-between;
  gap: 1rem; padding: 0.85rem 0; flex-wrap: wrap;
}
.brand {
  font-weight: 800; letter-spacing: -0.02em; font-size: 1.05rem;
  color: var(--text); display: inline-flex; align-items: center; gap: 0.5rem;
}
.brand:hover { text-decoration: none; }
.brand-dot {
  width: 9px; height: 9px; border-radius: 50%;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  box-shadow: 0 0 0 4px var(--accent-soft);
}
.nav-links { display: flex; align-items: center; gap: 1.15rem; flex-wrap: wrap; font-size: 0.92rem; }
.nav-links a { color: var(--muted); font-weight: 500; }
.nav-links a:hover { color: var(--text); text-decoration: none; }
.nav-controls { display: flex; align-items: center; gap: 0.5rem; }
.chip-btn {
  display: inline-flex; align-items: center; justify-content: center;
  padding: 0.34rem 0.7rem; border-radius: 8px; font-size: 0.82rem; font-weight: 600;
  border: 1px solid var(--border); background: var(--bg-elev); color: var(--text); cursor: pointer;
}
.chip-btn:hover { border-color: var(--accent); text-decoration: none; }

section.hero {
  padding: 4rem 0 2.5rem;
  background:
    radial-gradient(640px 280px at 15% 0%, rgba(56, 189, 248, 0.14), transparent 70%),
    radial-gradient(520px 260px at 85% 15%, rgba(52, 211, 153, 0.10), transparent 70%);
}
.eyebrow {
  display: inline-flex; align-items: center; gap: 0.5rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.82rem; color: var(--accent-2);
  padding: 0.25rem 0.7rem; border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--accent-2) 35%, transparent);
  background: color-mix(in srgb, var(--accent-2) 10%, transparent);
  margin-bottom: 1.1rem;
}
.hero h1 {
  margin: 0 0 0.85rem;
  font-size: clamp(2rem, 4.4vw, 3.1rem);
  line-height: 1.15; letter-spacing: -0.03em; max-width: 22ch;
}
.hero-lead { font-size: 1.12rem; color: var(--muted); max-width: 66ch; margin: 0 0 1.6rem; }
.hero-cta { display: flex; flex-wrap: wrap; gap: 0.75rem; margin-bottom: 2.4rem; }
.btn {
  display: inline-flex; align-items: center; gap: 0.45rem;
  padding: 0.65rem 1.15rem; border-radius: 10px; font-weight: 600; font-size: 0.94rem;
  border: 1px solid var(--border); background: var(--bg-elev); color: var(--text);
  transition: transform 0.15s ease, border-color 0.15s ease;
}
.btn:hover { transform: translateY(-1px); border-color: var(--accent); text-decoration: none; }
.btn-primary {
  background: linear-gradient(135deg, #0284c7, #0ea5e9);
  border-color: #38bdf8; color: #f8fafc;
}
.btn-primary:hover { filter: brightness(1.06); }

.kpi-strip {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 0.9rem;
}
.kpi-card {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px;
  padding: 1.05rem 1.15rem; box-shadow: var(--shadow);
}
.kpi-num {
  font-size: 1.45rem; font-weight: 800; letter-spacing: -0.02em;
  background: linear-gradient(135deg, var(--accent), var(--accent-2));
  -webkit-background-clip: text; -webkit-text-fill-color: transparent;
}
.kpi-desc { font-size: 0.86rem; color: var(--muted); margin-top: 0.25rem; }

section.block { padding: 2.75rem 0; border-top: 1px solid var(--border); }
.block-head { margin-bottom: 1.5rem; }
.block-head h2 { margin: 0 0 0.35rem; font-size: 1.55rem; letter-spacing: -0.02em; }
.block-head p { margin: 0; color: var(--muted); max-width: 68ch; }

.grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(275px, 1fr)); gap: 1rem; }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 1.1rem; }
.card {
  background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px;
  padding: 1.3rem 1.35rem; box-shadow: var(--shadow);
}
.card h3 { margin: 0 0 0.55rem; font-size: 1.12rem; letter-spacing: -0.01em; }
.card p { margin: 0 0 0.85rem; color: var(--muted); font-size: 0.95rem; }
.tag-row { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-top: 0.65rem; }
.tag {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.76rem; padding: 0.2rem 0.55rem; border-radius: 999px;
  background: var(--accent-soft); color: var(--accent);
  border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
}
.card-meta {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.78rem; color: var(--accent-2); margin-bottom: 0.45rem;
  text-transform: uppercase; letter-spacing: 0.04em;
}

.arch-diagram {
  margin-top: 1.25rem; background: var(--bg-elev); border: 1px solid var(--border);
  border-radius: 14px; padding: 1rem; overflow-x: auto;
}
.arch-diagram svg { width: 100%; height: auto; display: block; min-width: 640px; }

.timeline { display: flex; flex-direction: column; gap: 1rem; }
.tl-item {
  position: relative; padding: 1.2rem 1.35rem;
  border-left: 3px solid var(--accent);
  background: var(--bg-card); border-top: 1px solid var(--border);
  border-right: 1px solid var(--border); border-bottom: 1px solid var(--border);
  border-radius: 0 14px 14px 0;
}
.tl-top { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 0.5rem; }
.tl-role { font-weight: 700; font-size: 1.05rem; }
.tl-org { color: var(--accent); font-weight: 600; font-size: 0.94rem; }
.tl-date { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.8rem; color: var(--muted); }
.tl-list { margin: 0.6rem 0 0; padding-left: 1.15rem; color: var(--muted); font-size: 0.94rem; }
.tl-list li { margin-bottom: 0.35rem; }

.post-card {
  display: block; background: var(--bg-card); border: 1px solid var(--border);
  border-radius: 14px; padding: 1.3rem 1.35rem; color: var(--text);
  transition: border-color 0.15s ease, transform 0.15s ease;
}
.post-card:hover { border-color: var(--accent); transform: translateY(-2px); text-decoration: none; }
.post-card h3 { margin: 0.3rem 0 0.5rem; font-size: 1.15rem; }
.post-card p { margin: 0; color: var(--muted); font-size: 0.94rem; }

article.prose { max-width: 760px; margin: 2.5rem auto 4rem; }
article.prose h1 { font-size: clamp(1.75rem, 3.6vw, 2.45rem); line-height: 1.2; margin: 0.6rem 0 1rem; letter-spacing: -0.025em; }
article.prose h2 { font-size: 1.35rem; margin: 2rem 0 0.7rem; padding-bottom: 0.35rem; border-bottom: 1px solid var(--border); }
article.prose p, article.prose li { color: color-mix(in srgb, var(--text) 90%, var(--muted)); font-size: 1.02rem; }
article.prose code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.87em; padding: 0.12rem 0.38rem; border-radius: 6px;
  background: var(--bg-elev); border: 1px solid var(--border); color: var(--accent-2);
}
article.prose blockquote {
  margin: 1.25rem 0; padding: 0.8rem 1.1rem; border-left: 3px solid var(--accent);
  background: var(--accent-soft); border-radius: 0 10px 10px 0;
}
.table-wrap {
  margin: 1.35rem 0; overflow-x: auto; border: 1px solid var(--border);
  border-radius: 12px; background: var(--bg-card); box-shadow: var(--shadow);
}
article.prose table {
  width: 100%; border-collapse: collapse; font-size: 0.93rem;
}
article.prose th, article.prose td {
  padding: 0.65rem 0.9rem; border-bottom: 1px solid var(--border); text-align: left;
}
article.prose thead th {
  background: var(--bg-elev); color: var(--text); font-weight: 700;
  font-size: 0.84rem; letter-spacing: 0.02em;
}
article.prose tbody tr:last-child td { border-bottom: none; }
article.prose tbody td { color: color-mix(in srgb, var(--text) 90%, var(--muted)); }
.article-fig {
  margin: 1.6rem 0; padding: 0.9rem;
  border: 1px solid var(--border); border-radius: 14px;
  background: #0b1220; box-shadow: var(--shadow);
}
.article-fig img {
  display: block; width: 100%; height: auto; border-radius: 8px;
}
.article-fig figcaption {
  margin-top: 0.7rem; padding: 0 0.25rem;
  font-size: 0.85rem; line-height: 1.45; color: #95a4bd; text-align: center;
}
.code-wrap { margin: 1.15rem 0; border: 1px solid var(--border); border-radius: 12px; overflow: hidden; background: #070b14; }
.code-head {
  display: flex; justify-content: space-between; align-items: center; padding: 0.35rem 0.8rem;
  border-bottom: 1px solid var(--border); font-size: 0.76rem; color: var(--muted);
}
.copy-btn {
  background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
  border-radius: 6px; padding: 0.15rem 0.55rem; font-size: 0.74rem; cursor: pointer;
}
.code-wrap pre { margin: 0; padding: 0.9rem; overflow-x: auto; }
.code-wrap pre code { background: none; border: none; padding: 0; color: #cbd5e1; }

footer.site-foot {
  border-top: 1px solid var(--border); padding: 2rem 0 3rem;
  color: var(--muted); font-size: 0.88rem;
}
.foot-inner { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 1rem; align-items: center; }
"""

BASE_JS = """
(function() {
  const saved = localStorage.getItem('theme');
  if (saved) document.documentElement.setAttribute('data-theme', saved);
})();
function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme') || 'dark';
  const next = cur === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  localStorage.setItem('theme', next);
}
function copyCode(btn) {
  const txt = btn.closest('.code-wrap').querySelector('pre code').innerText;
  navigator.clipboard.writeText(txt).then(() => {
    const prev = btn.innerText;
    btn.innerText = 'Copied!';
    setTimeout(() => { btn.innerText = prev; }, 1400);
  });
}
"""


def arch_svg(lang: str) -> str:
    if lang == "en":
        t1, s1 = "Public Portfolio (24/7)", "GitHub Pages · Static PT/EN"
        t2, s2 = "Zero-Trust Homelab", "Debian 13 · Ansible · Tailscale"
        t3, s3 = "Data & Orchestration", "PostgreSQL 17 + pgvector · n8n"
        t4, s4 = "Local GPU AI (On-Demand)", "RTX 5070 · Local LLM & Graphs"
        t5, s5 = "3-2-1 Backup & QA", "Restic + pg_dumpall · 30 pytest"
    else:
        t1, s1 = "Site Público (24/7)", "GitHub Pages · Estático PT/EN"
        t2, s2 = "Homelab Zero-Trust", "Debian 13 · Ansible · Tailscale"
        t3, s3 = "Dados & Orquestração", "PostgreSQL 17 + pgvector · n8n"
        t4, s4 = "IA Local em GPU", "RTX 5070 · LLM Local & Grafos"
        t5, s5 = "Backup 3-2-1 & QA", "Restic + pg_dumpall · 30 pytest"

    return f"""<svg viewBox="0 0 920 190" role="img" aria-label="Architecture overview">
  <defs>
    <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8"/>
    </marker>
  </defs>
  <rect x="10" y="38" width="195" height="92" rx="12" fill="rgba(56,189,248,0.10)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="107" y="74" text-anchor="middle" fill="currentColor" font-size="13.5" font-weight="700">{t1}</text>
  <text x="107" y="98" text-anchor="middle" fill="#95a4bd" font-size="11">{s1}</text>

  <line x1="205" y1="84" x2="245" y2="84" stroke="#38bdf8" stroke-width="1.6" stroke-dasharray="4 3" marker-start="url(#arr)"/>

  <rect x="248" y="16" width="445" height="158" rx="14" fill="rgba(52,211,153,0.06)" stroke="#34d399" stroke-width="1.4"/>
  <text x="266" y="39" fill="#34d399" font-size="11.5" font-weight="700">{t2} · {s2}</text>

  <rect x="266" y="54" width="196" height="98" rx="10" fill="rgba(19,28,46,0.85)" stroke="#22304a" stroke-width="1.3"/>
  <text x="364" y="92" text-anchor="middle" fill="#e6edf7" font-size="13" font-weight="700">{t3}</text>
  <text x="364" y="114" text-anchor="middle" fill="#95a4bd" font-size="11">{s3}</text>

  <rect x="480" y="54" width="196" height="98" rx="10" fill="rgba(19,28,46,0.85)" stroke="#22304a" stroke-width="1.3"/>
  <text x="578" y="92" text-anchor="middle" fill="#e6edf7" font-size="13" font-weight="700">{t5}</text>
  <text x="578" y="114" text-anchor="middle" fill="#95a4bd" font-size="11">{s5}</text>

  <line x1="693" y1="84" x2="725" y2="84" stroke="#38bdf8" stroke-width="1.6" marker-end="url(#arr)"/>

  <rect x="728" y="38" width="182" height="92" rx="12" fill="rgba(56,189,248,0.10)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="819" y="74" text-anchor="middle" fill="currentColor" font-size="13.5" font-weight="700">{t4}</text>
  <text x="819" y="98" text-anchor="middle" fill="#95a4bd" font-size="11">{s4}</text>
</svg>"""


def render_shell(
    cfg: dict,
    lang: str,
    title: str,
    description: str,
    body: str,
    alt_lang_url: str,
    canonical_path: str,
    og_type: str = "website",
    og_image: str = "",
) -> str:
    home_url = "/en/" if lang == "en" else "/"
    alt_label = "PT-BR" if lang == "en" else "EN"
    nav_labels = (
        ("Expertise", "Projects", "Experience", "Writing")
        if lang == "en"
        else ("Especialidades", "Projetos", "Trajetória", "Artigos")
    )
    rss_url = "/en/feed.xml" if lang == "en" else "/feed.xml"
    site_url = cfg["site_url"].rstrip("/")
    canonical = site_url + canonical_path
    og_img_tags = ""
    if og_image:
        img_url = og_image if og_image.startswith(("http://", "https://")) else site_url + "/" + og_image.lstrip("/")
        og_img_tags = (
            f'\n  <meta property="og:image" content="{html.escape(img_url)}">'
            f'\n  <meta name="twitter:card" content="summary_large_image">'
            f'\n  <meta name="twitter:image" content="{html.escape(img_url)}">'
        )

    return f"""<!doctype html>
<html lang="{'en' if lang == 'en' else 'pt-BR'}" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}">
  <meta property="og:title" content="{html.escape(title)}">
  <meta property="og:description" content="{html.escape(description)}">
  <meta property="og:type" content="{html.escape(og_type)}">
  <meta property="og:url" content="{html.escape(canonical)}">{og_img_tags}
  <link rel="canonical" href="{html.escape(canonical)}">
  <link rel="alternate" type="application/rss+xml" title="RSS" href="{rss_url}">
  <style>{BASE_CSS}</style>
</head>
<body>
  <header class="site-nav">
    <div class="container nav-inner">
      <a class="brand" href="{home_url}"><span class="brand-dot"></span>{html.escape(cfg["author_name"])}</a>
      <nav class="nav-links" aria-label="Primary">
        <a href="{home_url}#expertise">{nav_labels[0]}</a>
        <a href="{home_url}#projects">{nav_labels[1]}</a>
        <a href="{home_url}#experience">{nav_labels[2]}</a>
        <a href="{home_url}#writing">{nav_labels[3]}</a>
      </nav>
      <div class="nav-controls">
        <a class="chip-btn" href="{alt_lang_url}" aria-label="Switch language">{alt_label}</a>
        <button type="button" class="chip-btn" onclick="toggleTheme()" aria-label="Toggle theme">◐</button>
      </div>
    </div>
  </header>

  {body}

  <footer class="site-foot">
    <div class="container foot-inner">
      <span>© {datetime.now().year} {html.escape(cfg["author_name"])} · {html.escape(cfg["location"])}</span>
      <div class="nav-links">
        <a href="{html.escape(cfg["github_url"])}" target="_blank" rel="noopener noreferrer">GitHub</a>
        <a href="{html.escape(cfg["linkedin_url"])}" target="_blank" rel="noopener noreferrer">LinkedIn</a>
        <a href="{rss_url}">RSS</a>
      </div>
    </div>
  </footer>
  <script>{BASE_JS}</script>
</body>
</html>
"""


def render_home(cfg: dict, lang: str, posts: list[Post]) -> str:
    loc = cfg[lang]
    is_en = lang == "en"

    kpis = (
        [
            ("6+ yrs", "Engineering lifecycle: Infrastructure, QA/CI-CD, Microservices & Data Architecture"),
            ("~R$ 20k/mo", "Cloud infrastructure savings leading AAS → Power BI Semantic Models migration (DEV & PRD)"),
            ("UTFPR", "B.Sc. Computer Engineering (GCN/NLP thesis) + Applied GenAI Specialization (2026–2027)"),
            ("Data + AI", "Databricks, Spark, Azure Lakehouse, Semantic Models, pgvector, Agents & Graphs"),
        ]
        if is_en
        else [
            ("+6 anos", "Ciclo completo: Infraestrutura, QA/CI-CD, Microsserviços e Arquitetura de Dados"),
            ("~R$ 20k/mês", "Economia em nuvem liderando migração AAS → Modelos Semânticos Power BI (DEV/PRD)"),
            ("UTFPR", "Engenharia de Computação (TCC em PLN/Grafos) + Esp. IA Generativa Aplicada (2026–2027)"),
            ("Dados + IA", "Databricks, Spark, Azure Lakehouse, Modelos Semânticos, pgvector, Agentes e Grafos"),
        ]
    )

    expertise = (
        [
            (
                "01 · Data & Analytics Architecture",
                "Lakehouse, Governance & Modernization",
                "End-to-end analytical architecture, dimensional modeling, semantic governance, technical leadership, and legacy modernization.",
                ["Databricks", "PySpark", "Azure Synapse", "SQL Server", "Power BI", "Azure Cloud", "ETL / ELT"],
            ),
            (
                "02 · Software Engineering & Quality",
                "Production-Grade Data Systems",
                "Strong engineering fundamentals from enterprise ERP microservices, automated test suites, CI/CD pipelines, and reproducible IaC.",
                ["Python", "Java / Spring Boot", "Angular", "Docker", "Ansible", "pytest", "CI/CD", "SOLID"],
            ),
            (
                "03 · Applied GenAI & Graphs",
                "Data-for-AI, RAG & Graph Models",
                "Academic research in Graph Convolutional Networks (NLP) combined with ongoing Applied Generative AI specialization and local GPU labs.",
                ["GenAI", "LLMs", "pgvector", "Agents", "GraphRAG", "GCN / NLP", "n8n"],
            ),
        ]
        if is_en
        else [
            (
                "01 · Arquitetura de Dados & Analytics",
                "Lakehouse, Governança & Modernização",
                "Desenho arquitetural ponta a ponta, modelagem dimensional, governança de modelos semânticos, liderança técnica e modernização de legados.",
                ["Databricks", "PySpark", "Azure Synapse", "SQL Server", "Power BI", "Azure Cloud", "ETL / ELT"],
            ),
            (
                "02 · Engenharia de Software & Qualidade",
                "Sistemas de Dados com Rigor de Produção",
                "Base sólida vinda de microsserviços ERP, automação de testes, pipelines CI/CD e infraestrutura declarativa idempotente.",
                ["Python", "Java / Spring Boot", "Angular", "Docker", "Ansible", "pytest", "CI/CD", "SOLID"],
            ),
            (
                "03 · IA Generativa Aplicada & Grafos",
                "Data-for-AI, RAG & Modelos em Grafos",
                "Pesquisa acadêmica em Redes Convolucionais em Grafos (PLN) somada à especialização em IA Generativa Aplicada e laboratórios locais em GPU.",
                ["IA Generativa", "LLMs", "pgvector", "Agentes", "GraphRAG", "GCN / PLN", "n8n"],
            ),
        ]
    )

    projects = (
        [
            (
                "Infrastructure as Code · Quality Gate",
                "Declarative Zero-Trust Homelab Platform",
                "Reproducible Debian 13 KVM infrastructure provisioned via idempotent Ansible roles, WireGuard mesh HTTPS (Tailscale + Caddy), encrypted 3-2-1 Restic backups with SHA-256 restore drills, and a 30-test Python pytest + testinfra security & drift gate.",
                ["Ansible", "Docker", "Tailscale", "Caddy", "Restic", "pytest", "testinfra"],
            ),
            (
                "Data Platform · Applied GenAI · Graphs",
                "Local Career Intelligence & Skills Graph Engine",
                "PostgreSQL 17 + pgvector analytical database paired with n8n orchestration and on-demand local GPU LLM inference to score job market trends, extract skill co-occurrence graphs, and draft bilingual engineering write-ups.",
                ["PostgreSQL 17", "pgvector", "n8n", "Local LLM", "Graph Analytics", "Telegram"],
            ),
            (
                "Academic Research · UTFPR",
                "NLP Software Effort Estimation with Graph Convolutional Networks",
                "Computer Engineering thesis applying Graph Convolutional Networks (GCNs) and Natural Language Processing to estimate software development effort directly from textual requirements.",
                ["Python", "NLP", "Graph Neural Networks", "GCN", "Machine Learning"],
            ),
        ]
        if is_en
        else [
            (
                "Infrastructure as Code · Quality Gate",
                "Plataforma Homelab Declarativa & Zero-Trust",
                "Infraestrutura reproduzível em Debian 13 + KVM provisionada por roles Ansible idempotentes, HTTPS privado via Tailscale + Caddy, backup 3-2-1 criptografado (Restic + restore SHA-256) e suíte Python pytest + testinfra com 30 testes de segurança e drift zero.",
                ["Ansible", "Docker", "Tailscale", "Caddy", "Restic", "pytest", "testinfra"],
            ),
            (
                "Plataforma de Dados · IA Aplicada · Grafos",
                "Motor Local de Inteligência de Mercado & Grafo de Skills",
                "Banco analítico PostgreSQL 17 + pgvector integrado ao n8n e inferência local em GPU sob demanda para analisar tendências do mercado de dados, estruturar grafos de coocorrência de competências e gerar rascunhos técnicos bilíngues.",
                ["PostgreSQL 17", "pgvector", "n8n", "LLM Local", "Grafos", "Telegram"],
            ),
            (
                "Pesquisa Acadêmica · UTFPR",
                "Estimativa de Esforço de Software com PLN e Redes Convolucionais em Grafos",
                "Trabalho de Conclusão de Curso em Engenharia de Computação explorando Processamento de Linguagem Natural e Graph Convolutional Networks (GCNs) sobre requisitos textuais de software.",
                ["Python", "PLN", "Redes em Grafos", "GCN", "Machine Learning"],
            ),
        ]
    )

    timeline = (
        [
            (
                "Senior Analytics Engineer",
                "VLI Logística (via MG Info) · Remote",
                "Sep 2023 – Present",
                [
                    "Member of the Analytics Architecture team driving Data Engineering, Analytics Engineering, Solution Architecture, and technical leadership.",
                    "Led the modernization and migration from Azure Analysis Services (AAS) to Power BI Semantic Models across DEV and PRD, decommissioning legacy AAS infrastructure and saving ~R$ 20k/month.",
                    "Architect and deliver Databricks, PySpark, Azure, and Power BI solutions, semantic governance standards, POCs, and critical root-cause troubleshooting.",
                ],
            ),
            (
                "Data & Analytics Engineer",
                "MG Info | Data Driven Culture · Remote",
                "Mar 2023 – Present",
                [
                    "Modernized corporate Data Warehouse and ETL pipelines across SSIS, Azure Data Factory, Azure DevOps, SQL Server, Analysis Services, and Power BI.",
                    "Defined engineering standards, version control workflows, deployment pipelines, and cross-layer analytical integrations.",
                ],
            ),
            (
                "Junior Software Engineer & QA Automation Analyst",
                "VIASOFT · ERP Agribusiness",
                "Nov 2020 – Mar 2023",
                [
                    "Full-stack microservices development with Java, Spring Boot, Angular, and relational SQL databases following SOLID, Clean Code, and unit testing practices.",
                    "Built scalable automated functional/regression suites using Java, Selenium, JUnit, TestNG (Page Object Model) integrated into Jenkins + Docker CI/CD pipelines.",
                ],
            ),
            (
                "Education & Research",
                "UTFPR — Federal University of Technology - Paraná",
                "2018 – 2027",
                [
                    "Specialization in Applied Generative Artificial Intelligence (Apr 2026 – Dec 2027, in progress).",
                    "B.Sc. in Computer Engineering (Dec 2023) — algorithms, data structures (Python, Java, C), Cisco networking certification, and thesis on NLP with Graph Convolutional Networks.",
                ],
            ),
        ]
        if is_en
        else [
            (
                "Senior Analytics Engineer",
                "VLI Logística (via MG Info) · Remoto",
                "Set 2023 – Atual",
                [
                    "Integrante do time de Arquitetura Analytics com foco em Engenharia de Dados, Analytics Engineering, Arquitetura de Soluções e liderança técnica.",
                    "Liderou a modernização e migração de workloads do Azure Analysis Services (AAS) para Modelos Semânticos do Power BI em DEV e PRD, desativando a infraestrutura original com economia próxima a R$ 20 mil/mês.",
                    "Desenha e valida soluções em Databricks, PySpark, Azure e Power BI, padrões de governança semântica, POCs e análise de causa raiz em ambientes críticos.",
                ],
            ),
            (
                "Data & Analytics Engineer",
                "MG Info | Data Driven Culture · Remoto",
                "Mar 2023 – Atual",
                [
                    "Modernização de Data Warehouses e migração de pipelines ETL baseados em SSIS, Azure Data Factory, Azure DevOps, SQL Server, Analysis Services e Power BI.",
                    "Definição de padrões de engenharia, versionamento, pipelines de implantação e integração entre camadas da arquitetura analítica.",
                ],
            ),
            (
                "Engenheiro de Software Júnior & Analista de Testes Automatizados",
                "VIASOFT · ERP Agronegócio",
                "Nov 2020 – Mar 2023",
                [
                    "Desenvolvimento backend e frontend em arquitetura de microsserviços usando Java, Spring Boot, Angular e SQL, aplicando SOLID, Clean Code e testes unitários.",
                    "Estruturação de suítes automatizadas com Java, Selenium, JUnit e TestNG (Page Object Model) integradas a pipelines de CI/CD com Jenkins e Docker.",
                ],
            ),
            (
                "Formação Acadêmica & Pesquisa",
                "UTFPR — Universidade Tecnológica Federal do Paraná",
                "2018 – 2027",
                [
                    "Especialização em Inteligência Artificial Generativa Aplicada (Abr 2026 – Dez 2027, em andamento).",
                    "Bacharelado em Engenharia de Computação (Dez 2023) — algoritmos, estruturas de dados (Python, Java, C), certificação Cisco em redes e TCC em PLN com Redes Convolucionais em Grafos.",
                ],
            ),
        ]
    )

    kpi_html = "".join(
        f'<div class="kpi-card"><div class="kpi-num">{html.escape(n)}</div><div class="kpi-desc">{html.escape(d)}</div></div>'
        for n, d in kpis
    )

    exp_html = "".join(
        f"""<div class="card">
          <div class="card-meta">{html.escape(meta)}</div>
          <h3>{html.escape(h)}</h3>
          <p>{html.escape(desc)}</p>
          <div class="tag-row">{"".join(f'<span class="tag">{html.escape(t)}</span>' for t in tags)}</div>
        </div>"""
        for meta, h, desc, tags in expertise
    )

    proj_html = "".join(
        f"""<div class="card">
          <div class="card-meta">{html.escape(meta)}</div>
          <h3>{html.escape(h)}</h3>
          <p>{html.escape(desc)}</p>
          <div class="tag-row">{"".join(f'<span class="tag">{html.escape(t)}</span>' for t in tags)}</div>
        </div>"""
        for meta, h, desc, tags in projects
    )

    tl_html = "".join(
        f"""<div class="tl-item">
          <div class="tl-top">
            <div><span class="tl-role">{html.escape(role)}</span> · <span class="tl-org">{html.escape(org)}</span></div>
            <span class="tl-date">{html.escape(dt)}</span>
          </div>
          <ul class="tl-list">{"".join(f"<li>{html.escape(b)}</li>" for b in bullets)}</ul>
        </div>"""
        for role, org, dt, bullets in timeline
    )

    posts_html = "".join(
        f"""<a class="post-card" href="{p.url_path}">
          <div class="card-meta">{html.escape(p.date)} · {html.escape(p.reading_time)}</div>
          <h3>{html.escape(p.title)}</h3>
          <p>{html.escape(p.summary)}</p>
          <div class="tag-row">{"".join(f'<span class="tag">{html.escape(t)}</span>' for t in p.tags)}</div>
        </a>"""
        for p in posts
    )

    eyebrow = "Data Architecture · Analytics Engineering · Applied GenAI" if is_en else "Arquitetura de Dados · Analytics Engineering · IA Aplicada"
    cta_proj = "Explore Architectures" if is_en else "Explorar Arquiteturas"
    cta_write = "Read Engineering Notes" if is_en else "Ler Artigos Técnicos"
    sec_exp = ("Core Capabilities", "Combining Software Engineering rigor with modern Data Platforms and Applied AI.") if is_en else ("Especialidades Técnicas", "Unindo disciplina de Engenharia de Software, Plataformas de Dados modernas e IA Aplicada.")
    sec_proj = ("Selected Architectures & Labs", "Personal engineering systems and research — built declaratively and tested in code.") if is_en else ("Arquiteturas & Projetos Públicos", "Sistemas pessoais e pesquisa acadêmica — construídos de forma declarativa e testados em código.")
    sec_tl = ("Experience & Education", "Progression from Infrastructure and QA Automation through Microservices into Data Architecture and Applied GenAI.") if is_en else ("Trajetória & Formação", "Evolução de Infraestrutura e QA/CI-CD passando por Microsserviços até Arquitetura de Dados e IA Generativa Aplicada.")
    sec_write = ("Engineering Notes", "Concise technical write-ups on Data Architecture, Cloud Modernization, IaC, and Applied AI.") if is_en else ("Artigos Técnicos", "Notas práticas sobre Arquitetura de Dados, Modernização em Nuvem, IaC e IA Generativa Aplicada.")

    body = f"""<main>
  <section class="hero">
    <div class="container">
      <div class="eyebrow">{html.escape(eyebrow)}</div>
      <h1>{html.escape(loc["role"])}</h1>
      <p class="hero-lead">{html.escape(loc["tagline"])}</p>
      <div class="hero-cta">
        <a class="btn btn-primary" href="#projects">{cta_proj}</a>
        <a class="btn" href="#writing">{cta_write}</a>
        <a class="btn" href="{html.escape(cfg["github_url"])}" target="_blank" rel="noopener noreferrer">GitHub</a>
        <a class="btn" href="{html.escape(cfg["linkedin_url"])}" target="_blank" rel="noopener noreferrer">LinkedIn</a>
      </div>
      <div class="kpi-strip">{kpi_html}</div>
    </div>
  </section>

  <section id="expertise" class="block">
    <div class="container">
      <div class="block-head"><h2>{sec_exp[0]}</h2><p>{sec_exp[1]}</p></div>
      <div class="grid-3">{exp_html}</div>
    </div>
  </section>

  <section id="projects" class="block">
    <div class="container">
      <div class="block-head"><h2>{sec_proj[0]}</h2><p>{sec_proj[1]}</p></div>
      <div class="grid-3">{proj_html}</div>
      <div class="arch-diagram">{arch_svg(lang)}</div>
    </div>
  </section>

  <section id="experience" class="block">
    <div class="container">
      <div class="block-head"><h2>{sec_tl[0]}</h2><p>{sec_tl[1]}</p></div>
      <div class="timeline">{tl_html}</div>
    </div>
  </section>

  <section id="writing" class="block">
    <div class="container">
      <div class="block-head"><h2>{sec_write[0]}</h2><p>{sec_write[1]}</p></div>
      <div class="grid-2">{posts_html}</div>
    </div>
  </section>
</main>"""

    alt_url = "/" if is_en else "/en/"
    canonical_path = "/en/" if is_en else "/"
    return render_shell(
        cfg=cfg,
        lang=lang,
        title=f'{cfg["author_name"]} — {loc["role"]}',
        description=loc["meta_description"],
        body=body,
        alt_lang_url=alt_url,
        canonical_path=canonical_path,
    )


def render_post(cfg: dict, post: Post, alt_post_url: str) -> str:
    back_href = "/en/#writing" if post.lang == "en" else "/#writing"
    back_label = "← Back to all notes" if post.lang == "en" else "← Voltar para artigos"
    tags_html = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in post.tags)

    body = f"""<main class="container">
  <article class="prose">
    <p><a href="{back_href}">{back_label}</a></p>
    <div class="card-meta">{html.escape(post.date)} · {html.escape(post.reading_time)}</div>
    <h1>{html.escape(post.title)}</h1>
    <div class="tag-row" style="margin-bottom:1.5rem">{tags_html}</div>
    {post.body_html}
  </article>
</main>"""

    return render_shell(
        cfg=cfg,
        lang=post.lang,
        title=f'{post.title} — {cfg["author_name"]}',
        description=post.summary,
        body=body,
        alt_lang_url=alt_post_url,
        canonical_path=post.url_path,
        og_type="article",
        og_image=post.og_image,
    )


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
        f'  <title>{html.escape(cfg["author_name"])} — {html.escape(cfg[lang]["role"])}</title>\n'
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
    for idx, p in enumerate(posts_pt):
        alt = posts_en[idx].url_path if idx < len(posts_en) else "/en/"
        target = DIST / "posts" / p.slug / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_post(cfg, p, alt), encoding="utf-8")
        all_paths.append(p.url_path)

    for idx, p in enumerate(posts_en):
        alt = posts_pt[idx].url_path if idx < len(posts_pt) else "/"
        target = DIST / "en" / "posts" / p.slug / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render_post(cfg, p, alt), encoding="utf-8")
        all_paths.append(p.url_path)

    (DIST / "feed.xml").write_text(render_rss(cfg, "pt", posts_pt), encoding="utf-8")
    (DIST / "en" / "feed.xml").write_text(render_rss(cfg, "en", posts_en), encoding="utf-8")
    (DIST / "sitemap.xml").write_text(render_sitemap(cfg, all_paths), encoding="utf-8")
    print(f"Built {len(all_paths)} pages into {DIST}")


if __name__ == "__main__":
    main()
