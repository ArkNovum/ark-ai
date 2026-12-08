"""Herramientas web: buscar y leer páginas. Todo lo que devuelven es contenido NO confiable."""
from __future__ import annotations

import asyncio
import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote_plus, urlsplit

from ark_ai.net.fetch import FetchError, safe_fetch
from ark_ai.tools.base import Tool, ToolContext, ToolError, ToolResult

MAX_PAGE_CHARS = 12_000


# ------------------------------------------------------------ HTML -> texto
class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "iframe", "template", "aside"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str, limit: int = MAX_PAGE_CHARS) -> tuple[str, str]:
    p = _TextExtractor()
    try:
        p.feed(html)
        p.close()
    except Exception:  # HTML muy roto: devolvemos lo que haya
        pass
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return p.title.strip(), text[:limit]


# ------------------------------------------------------------ DuckDuckGo
class _DDGParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._target: str | None = None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            url = _decode_ddg_url(a.get("href") or "")
            self.results.append({"title": "", "url": url, "snippet": ""})
            self._target, self._depth = "title", 1
        elif tag == "a" and "result__snippet" in classes and self.results:
            self._target, self._depth = "snippet", 1
        elif self._target:
            self._depth += 1

    def handle_endtag(self, tag):
        if self._target:
            self._depth -= 1
            if self._depth <= 0:
                self._target = None

    def handle_data(self, data):
        if self._target and self.results:
            self.results[-1][self._target] += data


def _decode_ddg_url(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    q = parse_qs(urlsplit(href).query)
    if "uddg" in q:
        return q["uddg"][0]
    return href


def parse_ddg(html: str, limit: int = 8) -> list[dict]:
    p = _DDGParser()
    p.feed(html)
    out = []
    for r in p.results:
        if "duckduckgo.com/y.js" in r["url"] or not r["url"].startswith("http"):
            continue  # anuncios o enlaces internos
        out.append({k: re.sub(r"\s+", " ", v).strip() for k, v in r.items()})
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ tools
def _fetch(ctx: ToolContext):
    return ctx.fetch or safe_fetch


class WebSearch(Tool):
    name = "web_search"
    description = "Search the web. Returns titles, URLs and snippets (untrusted content)."
    parameters = {"type": "object",
                  "properties": {"query": {"type": "string", "maxLength": 300}},
                  "required": ["query"]}

    async def run(self, args, ctx):
        query = args["query"].strip()
        if not query:
            raise ToolError("La búsqueda está vacía.")
        engine = ctx.settings()["search_engine"]
        fetch = _fetch(ctx)
        try:
            if engine == "brave":
                key = ctx.get_secret("api_key:brave")
                if not key:
                    raise ToolError("Falta la clave de Brave Search (Ajustes > Permisos).")
                res = await asyncio.to_thread(
                    fetch, f"https://api.search.brave.com/res/v1/web/search?q={quote_plus(query)}&count=8",
                    headers={"X-Subscription-Token": key, "Accept": "application/json"}, max_bytes=500_000)
                if res.status >= 400:
                    raise ToolError(f"Brave Search respondió con el error {res.status}.")
                items = [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
                         for r in json.loads(res.text()).get("web", {}).get("results", [])[:8]]
            else:
                res = await asyncio.to_thread(
                    fetch, "https://html.duckduckgo.com/html/", method="POST",
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    data=f"q={quote_plus(query)}".encode(), max_bytes=800_000)
                if res.status >= 400:
                    raise ToolError(f"El buscador respondió con el error {res.status}.")
                items = parse_ddg(res.text())
        except FetchError as e:
            raise ToolError(str(e)) from e
        except ValueError as e:
            raise ToolError("El buscador devolvió una respuesta que no entiendo.") from e
        if not items:
            return ToolResult("Sin resultados.", untrusted=True, source="web_search")
        text = "\n\n".join(f"{i}. {r['title']}\n{r['url']}\n{r['snippet']}" for i, r in enumerate(items, 1))
        return ToolResult(text, untrusted=True, source="web_search")


class FetchPage(Tool):
    name = "fetch_page"
    description = "Download a web page and return its readable text (untrusted content)."
    parameters = {"type": "object",
                  "properties": {"url": {"type": "string", "maxLength": 2000}},
                  "required": ["url"]}

    async def run(self, args, ctx):
        try:
            res = await asyncio.to_thread(_fetch(ctx), args["url"])
        except FetchError as e:
            raise ToolError(str(e)) from e
        if res.status >= 400:
            raise ToolError(f"La página respondió con el error {res.status}.")
        ctype = res.content_type.lower()
        if "html" in ctype or not ctype:
            title, text = html_to_text(res.text())
            text = f"{title}\n\n{text}" if title else text
        elif ctype.startswith("text/") or "json" in ctype or "xml" in ctype:
            text = res.text()[:MAX_PAGE_CHARS]
        else:
            raise ToolError(f"Tipo de contenido no soportado: {res.content_type or 'desconocido'}")
        note = "\n[... recortado ...]" if res.truncated or len(text) >= MAX_PAGE_CHARS else ""
        return ToolResult((text or "(sin texto)") + note, untrusted=True, source=res.url)
