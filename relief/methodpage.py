"""The method and validation documents as pages of the site: doctrine/method.md and validation.md, written in a small Markdown subset, rendered to
HTML inside the site's own header and footer. Standard library only.

The subset is what method.md uses: `#`, `##` and `###` headings, paragraphs, one level of `- ` bullets (a bullet's
text continues on lines indented two spaces, and a blank line followed by an indented line starts a new paragraph
inside the same bullet), `**bold**`, `` `code` `` and `[text](https://...)` links. Anything else is shown as
plain text, and tests/test_method_page.py fails when Markdown markers are left in the rendered page, so a new
construct in method.md is noticed.
"""
from __future__ import annotations

import html
import re

HEADING = re.compile(r"(#{1,3}) +(.+)")
CODE = re.compile(r"`([^`]+)`")
BOLD = re.compile(r"\*\*(.+?)\*\*")
LINK = re.compile(r"\[([^\]]+)\]\((https://[^\s)]+|[\w./#-]+)\)")


def inline(text: str) -> str:
    """Escape the text, then turn code, bold and links into elements. Code spans are set aside first, so `**` or
    brackets inside one stay as written."""
    kept: list[str] = []

    def keep(m: re.Match) -> str:
        kept.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(kept) - 1}\x00"

    out = html.escape(CODE.sub(keep, text), quote=True)
    out = BOLD.sub(r"<strong>\1</strong>", out)

    def link(m: re.Match) -> str:
        url = m.group(2)
        rel = ' rel="noopener"' if url.startswith("https://") else ""
        return f'<a href="{url}"{rel}>{m.group(1)}</a>'

    out = LINK.sub(link, out)
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], out)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"[`*]", "", text).lower()).strip("-")


def blocks(md: str) -> list[tuple]:
    """("h", level, text), ("p", text) and ("ul", [[paragraph, ...], ...]) in document order."""
    lines = md.splitlines()
    n = len(lines)
    out: list[tuple] = []

    def indented(k: int) -> bool:
        return k < n and lines[k].startswith("  ") and bool(lines[k].strip())

    i = 0
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m = HEADING.fullmatch(line.rstrip())
        if m:
            out.append(("h", len(m.group(1)), m.group(2).strip()))
            i += 1
            continue
        if line.startswith("- "):
            items: list[list[str]] = []
            while i < n:
                if lines[i].startswith("- "):
                    paras = [[lines[i][2:].strip()]]
                    i += 1
                    while i < n:
                        if indented(i):
                            paras[-1].append(lines[i].strip())
                            i += 1
                        elif not lines[i].strip() and indented(i + 1):
                            paras.append([])
                            i += 1
                        else:
                            break
                    items.append([" ".join(p) for p in paras])
                elif not lines[i].strip() and i + 1 < n and lines[i + 1].startswith("- "):
                    i += 1
                else:
                    break
            out.append(("ul", items))
            continue
        para = [line.strip()]
        i += 1
        while i < n and lines[i].strip() and not lines[i].startswith("- ") and not HEADING.fullmatch(lines[i].rstrip()):
            para.append(lines[i].strip())
            i += 1
        out.append(("p", " ".join(para)))
    return out


def body(md: str) -> tuple[str, str]:
    """(title, HTML of everything under it). The title is the document's first `#` heading."""
    title, parts, seen = "", [], set()
    for b in blocks(md):
        if b[0] == "h":
            level, text = b[1], b[2]
            if level == 1 and not title:
                title = re.sub(r"[`*]", "", text)
                continue
            anchor = slug(text)
            while anchor in seen:
                anchor += "-2"
            seen.add(anchor)
            tag = "h2" if level <= 2 else "h3"
            parts.append(f'<{tag} id="{anchor}">{inline(text)}</{tag}>')
        elif b[0] == "p":
            parts.append(f"<p>{inline(b[1])}</p>")
        else:
            lis = []
            for paras in b[1]:
                lis.append("<li>" + (inline(paras[0]) if len(paras) == 1 else
                                     "".join(f"<p>{inline(p)}</p>" for p in paras)) + "</li>")
            parts.append("<ul>\n" + "\n".join(lis) + "\n</ul>")
    return title, "\n".join(parts)


# The page sits in doctrine/ beside method.md, so its links to the site's own files go one level up. No inline
# style or script: the site's Content-Security-Policy allows neither.
PAGE = """<!doctype html>
<html lang="en" data-tic-layer="human">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%23142235'/%3E%3Ccircle cx='16' cy='16' r='9' fill='none' stroke='%23e3a83b' stroke-width='3'/%3E%3Ccircle cx='16' cy='16' r='3' fill='%23e3a83b'/%3E%3C/svg%3E">
<title>{title} · Relief</title>
<meta name="description" content="{description}">
<link rel="stylesheet" href="../style.css">
<link rel="stylesheet" href="../tic-nav.css">
<link rel="stylesheet" href="../tic-shell.css">
<script src="../tic-nav.js" defer data-current="relief"></script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top">
  <div class="wrap top-row">
    <div class="brand"><strong><a href="../">Relief</a></strong><a class="tic-layer" href="https://theintelligence.company/#layers">Human layer</a><span class="muted">The Intelligence Company</span></div>
    <nav class="top-nav" aria-label="Site"><a href="../">Back to Relief</a></nav>
  </div>
</header>
<main id="main" class="wrap">
  <section class="hero">
    <h1>{title}</h1>
    <p class="small muted"><a href="../">Relief's page</a> shows the records this document describes. It is
      also kept as <a href="{source}">plain Markdown</a>.</p>
  </section>
  <article class="card prose method">
{body}
  </article>
</main>
<footer class="wrap foot small muted">
  <p>Relief, The Intelligence Company. Public information only, non-commercial. Not
    affiliated with the IFRC, WHO, OCHA or ReliefWeb. <a href="https://theintelligence.company/tradecraft/">Tradecraft</a>.</p>
  <nav class="tic-data" aria-label="Data and downloads"><span class="tic-data-k">Data and downloads</span>
    <a href="../data/feed.geojson">Feed (GeoJSON)</a>
    <a href="https://github.com/metacog-osint/relief">Source code</a>
    <a href="https://theintelligence.company/glossary/">Plain-language glossary</a></nav>
</footer>
<script type="module" src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{{"token": "b57ed2949a6842e5a45837b0b6f8aef2", "spa": false}}'></script>
</body>
</html>
"""


DESCRIPTIONS = {
    "method.md": "How Relief reads IFRC appeals, WHO outbreak notices, UN-coordinated plans and ReliefWeb's disasters: "
                 "what it measures, what counts as unusual for a place, what it cannot show, and each publisher's terms.",
    "validation.md": "How often Relief's six rules mark something unusual, how often chance alone would, and a case "
                     "where a mark was wrong.",
}


def render(md: str, source: str = "method.md") -> str:
    title, inner = body(md)
    return PAGE.format(title=html.escape(title or "Method"), body=inner, source=source,
                       description=html.escape(DESCRIPTIONS[source], quote=False))
