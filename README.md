# Technical Portfolio (`guitarsmile.github.io`)

Bilingual (PT-BR / EN) static technical portfolio and engineering blog built with pure Python 3 stdlib (zero external JS/npm dependencies) and deployed automatically to **GitHub Pages** via GitHub Actions.

## Local build & preview

```bash
python3 scripts/build.py
python3 -m http.server 8088 --bind 127.0.0.1 --directory dist
```

Then open `http://127.0.0.1:8088/` (PT-BR) or `http://127.0.0.1:8088/en/` (EN).

## Publishing a new article

1. Create a Markdown file in `content/pt/posts/YYYY-MM-DD-slug.md` (and optional English counterpart in `content/en/posts/`).
2. Run `python3 scripts/build.py` to verify locally.
3. Commit and push to `main` — `.github/workflows/pages.yml` builds and deploys automatically.

## Security & privacy boundary

- This repository is **public** and strictly isolated from private infrastructure repositories.
- Never commit secrets, personal hostnames/IPs, or proprietary corporate information.
