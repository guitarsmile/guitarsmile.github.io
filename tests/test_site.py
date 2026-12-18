"""Testes do site estático. Não usam rede nem alteram a pasta dist do projeto."""

import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from scripts import build


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.nodes = []
        self.text = text
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.nodes.append((tag, dict(attrs)))

    def find(self, tag, **attrs):
        return [a for name, a in self.nodes if name == tag and all(a.get(k) == v for k, v in attrs.items())]

    def one(self, tag, **attrs):
        node, = self.find(tag, **attrs)
        return node


class Portfolio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dist = Path(tmp.name) / "site"
        with patch.object(build, "DIST", cls.dist):
            build.main()
        cls.config = json.loads((build.ROOT / "site.config.json").read_text(encoding="utf-8"))
        cls.base = cls.config["site_url"]
        cls.pages = {
            "/" + p.relative_to(cls.dist).as_posix().removesuffix("index.html"):
            Page(p.read_text(encoding="utf-8")) for p in cls.dist.rglob("index.html")
        }

    def test_metadata(self):
        for path, page in self.pages.items():
            with self.subTest(path=path):
                page.one("h1")
                self.assertEqual(page.one("link", rel="canonical")["href"], self.base + path)
                self.assertEqual(page.one("html")["lang"], "en" if path.startswith("/en/") else "pt-BR")
                image = page.one("meta", property="og:image")["content"]
                self.assertTrue(image.startswith(self.base + "/assets/"))
                self.assertTrue((self.dist / image.removeprefix(self.base + "/")).is_file())
                self.assertEqual(page.one("meta", name="twitter:image")["content"], image)
                self.assertTrue(all("alt" in img for img in page.find("img")))

    def test_theme_assets(self):
        css = (self.dist / "assets/site.css").read_text(encoding="utf-8")
        for family in ("newsreader", "dm-sans"):
            license_file = self.dist / f"assets/fonts/{family}-OFL.txt"
            self.assertIn("SIL OPEN FONT LICENSE", license_file.read_text(encoding="utf-8").upper())
        for font in ("newsreader", "newsreader-italic", "dm-sans"):
            path = f"assets/fonts/{font}.woff2"
            self.assertIn("/" + path, css)
            self.assertEqual((self.dist / path).read_bytes()[:4], b"wOF2")
        for asset in ("mark", "curves"):
            src = f"assets/{asset}.svg"
            self.assertIn("/" + src, css)
            ElementTree.parse(self.dist / src)
        for page in self.pages.values():
            self.assertEqual(page.one("html")["data-theme"], "dark")
            page.one("button", id="theme")
            page.one("link", rel="stylesheet", href="/assets/site.css")
            for element in ("link", "script", "img"):
                for node in page.find(element):
                    resource = node.get("src") or node.get("href")
                    if resource:
                        self.assertEqual(urlsplit(urljoin(self.base, resource)).netloc, urlsplit(self.base).netloc)

    def test_internal_links(self):
        for path, page in self.pages.items():
            ids = [a["id"] for _, a in page.nodes if "id" in a]
            self.assertEqual(len(ids), len(set(ids)), path)
            for _, attrs in page.nodes:
                url = attrs.get("href") or attrs.get("src")
                if not url:
                    continue
                target = urlsplit(urljoin(self.base + path, url))
                if target.netloc != urlsplit(self.base).netloc:
                    continue
                with self.subTest(path=path, url=url):
                    if target.path in self.pages:
                        if target.fragment:
                            self.assertIn(target.fragment, [a.get("id") for _, a in self.pages[target.path].nodes])
                    else:
                        self.assertTrue((self.dist / target.path.lstrip("/")).is_file())

    def test_translations(self):
        for lang, other in (("pt", "en"), ("en", "pt")):
            pairs = build.translation_index(build.load_posts(other))
            current, alt = build.home(lang), build.home(other)
            self.assertEqual(self.pages[current].one("a", **{"class": "language"})["href"], alt)
            for post in build.load_posts(lang):
                page = self.pages[post.url_path]
                translation = pairs.get(post.translation_key)
                self.assertEqual(page.one("a", **{"class": "language"})["href"], translation or alt)
                alternate = page.find("link", hreflang="en" if lang == "pt" else "pt-BR")
                self.assertEqual([a["href"] for a in alternate], [self.base + translation] if translation else [])
                if translation:
                    back = self.pages[translation].one("a", **{"class": "language"})["href"]
                    self.assertEqual(back, post.url_path)

    def test_translation_order_and_missing_post(self):
        posts = build.load_posts("pt")
        if not posts:
            self.skipTest("Sem artigos")
        index = build.translation_index(list(reversed(posts)))
        self.assertEqual(index, build.translation_index(posts))
        missing = Page(build.render_post(self.config, posts[0], ""))
        self.assertFalse(missing.find("link", hreflang="en"))
        self.assertEqual(missing.one("a", **{"class": "language"})["href"], "/en/")
        if posts[0].translation_key:
            with self.assertRaises(ValueError):
                build.translation_index([posts[0], posts[0]])

    def test_figures_and_contents(self):
        for path, page in self.pages.items():
            if "/posts/" not in path:
                continue
            with self.subTest(path=path):
                contents = [a["href"][1:] for a in page.find("a") if a["href"].startswith("#section-")]
                self.assertEqual(contents, [h["id"] for h in page.find("h2")])
                links = page.find("a", **{"class": "zoom"})
                self.assertEqual(len(links), len(page.find("figure")))
                for link in links:
                    img = page.one("img", src=link["href"])
                    self.assertTrue(img["alt"] and int(img["width"]) and int(img["height"]))
                    ElementTree.parse(self.dist / link["href"].lstrip("/"))

    def test_reading_time(self):
        prose = "<p>" + "texto " * 180 + "</p>"
        self.assertEqual(build.estimate_reading_time(prose, "abertura " * 20), "1 min")
        self.assertEqual(build.estimate_reading_time(prose, "abertura " * 21), "2 min")
        for heading in ("Referências primárias", "Primary references"):
            refs = f'<h2 id="section-9">{heading}</h2>' + prose * 4
            blocks = "".join(f"<{tag}>{prose}</{tag}>" for tag in ("figure", "table", "pre"))
            self.assertEqual(build.estimate_reading_time(prose + blocks + refs, ""), "3 min")

    def test_article_navigation_and_reading_time(self):
        for lang in ("pt", "en"):
            homepage = self.pages[build.home(lang)]
            for post in build.load_posts(lang):
                with self.subTest(path=post.url_path):
                    page = self.pages[post.url_path]
                    self.assertIn(f' · {post.reading_time}</p>', page.text)
                    entry = homepage.text.split(f'class="entry note" href="{post.url_path}">')[1].split("</a>")[0]
                    self.assertIn(f' · {post.reading_time}</small>', entry)
                    self.assertNotIn("{#takeaways}", page.text)
                    links = page.find("a", href="#takeaways")
                    self.assertEqual(len(links), len(page.find("h3", id="takeaways")))
                    if post.translation_key == "lakehouse-mutability":
                        page.one("a", href="#takeaways")
                        page.one("h3", id="takeaways", tabindex="-1")
                        self.assertLess(page.text.index('href="#takeaways"'), page.text.index('<details class="toc">'))
                        self.assertGreater(int(post.reading_time.split()[0]), 20)

    def test_table_hints(self):
        for path, page in self.pages.items():
            hints = page.find("span", **{"class": "table-hint"})
            tables = page.find("table")
            self.assertEqual(len(tables), len(hints), path)
            self.assertEqual(len(tables), len(page.find("div", role="region", tabindex="0")), path)
            for index, hint in enumerate(hints, start=1):
                self.assertIn("hidden", hint)
                self.assertEqual(hint["id"], f"table-hint-{index}")
                self.assertIn("Scroll sideways" if path.startswith("/en/") else "Deslize", page.text)

    def test_feeds_and_sitemap(self):
        sitemap = ElementTree.parse(self.dist / "sitemap.xml")
        self.assertCountEqual([e.text for e in sitemap.findall(".//{*}loc")], [self.base+p for p in self.pages])
        for prefix in ("/", "/en/"):
            rss = ElementTree.parse(self.dist / prefix.lstrip("/") / "feed.xml")
            self.assertCountEqual([item.text for item in rss.findall(".//item/link")],
                                  [self.base+p for p in self.pages if p.startswith(prefix+"posts/")])

    def test_profile(self):
        for lang in ("pt", "en"):
            with self.subTest(lang=lang):
                page = self.pages[build.home(lang)]
                page.one("p", **{"class": "tagline"})
                hero = page.text.split('id="expertise">', 1)[1].split("</section>", 1)[0]
                experience = page.text.split('<section id="experience"', 1)[1]
                experience = experience.split('<section id="writing"', 1)[0]
                self.assertIn("ETL", hero)
                self.assertNotIn("VLI", hero)
                homelab = next(post for post in build.load_posts(lang) if post.translation_key == "homelab")
                self.assertIn(f'href="{homelab.url_path}"', hero)
                vli = experience.index("<h3>VLI Logística</h3>")
                mg = experience.index("<h3>MG Info</h3>")
                self.assertLess(vli, mg)
                self.assertIn("<h4>Senior Analytics Engineer</h4>", experience[vli:mg])
                self.assertIn("MG Info", experience[vli:mg])
                self.assertIn("<h4>Data &amp; Analytics Engineer</h4>", experience[mg:])
                self.assertIn(self.config[lang]["jobs"][0]["roles"][0]["result"], experience[vli:mg])
                self.assertLess(experience.index("Azure Analysis Services"), experience.index("Databricks"))

    def test_study_and_contact(self):
        for path in ["/", "/en/"]:
            page = self.pages[path]
            hrefs = [a["href"] for a in page.find("a")]
            for field in ("linkedin_url", "github_url", "study_code"):
                self.assertIn(self.config[field], hrefs)
            self.assertEqual(len(page.find("i", **{"class": "filled"})), 64+9)
            self.assertEqual(len(page.find("i", **{"class": "empty"})), 64-9)
            page.one("p", **{"class": "takeaway"})
            for section in ("expertise", "experience", "projects", "writing", "education"):
                page.one("section", id=section)


if __name__ == "__main__":
    unittest.main()
