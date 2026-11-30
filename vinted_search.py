"""Detecta enlaces nuevos en la primera página de una búsqueda pública."""

import re
import sqlite3
from contextlib import closing
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import urlopen


def search_url(value):
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or parts.netloc not in ("www.vinted.es", "vinted.es") or parts.path.rstrip("/") != "/catalog":
        raise ValueError("Pega el enlace HTTPS de los resultados de búsqueda de Vinted España.")
    filters = [(key, val) for key, val in parse_qsl(parts.query) if key not in {"order", "page", "time"}]
    if not filters:
        raise ValueError("Aplica al menos un filtro en Vinted antes de copiar el enlace.")
    filters.append(("order", "newest_first"))
    return urlunsplit(("https", "www.vinted.es", "/catalog", urlencode(sorted(filters)), ""))


class ListingLinks(HTMLParser):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.items = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        link = urlsplit(urljoin(self.url, dict(attrs).get("href") or ""))
        if link.scheme != "https" or link.netloc not in ("www.vinted.es", "vinted.es"):
            return
        item = re.fullmatch(r"/items/(\d+)(?:-[^/]+)?/?", link.path)
        if item:
            self.items[item[1]] = urlunsplit(("https", "www.vinted.es", link.path, "", ""))


def fetch_items(url):
    with urlopen(url, timeout=15) as response:
        page = response.read(8 * 1024 * 1024 + 1)
        if len(page) > 8 * 1024 * 1024:
            raise ValueError("La página supera el tamaño que admite BargainBot.")
        parser = ListingLinks(url)
        parser.feed(page.decode(response.headers.get_content_charset() or "utf-8", errors="replace"))
    return parser.items


def check_search(url, database, notify):
    return check_items(url, fetch_items(url), database, notify)


def check_saved_page(url, path, database, notify):
    parser = ListingLinks(url)
    parser.feed(path.read_text(encoding="utf-8-sig", errors="replace"))
    return check_items(url, parser.items, database, notify)


def is_recent_upload(text):
    age = " ".join(text.lower().split())
    return bool(re.fullmatch(
        r"(?:ahora(?: mismo)?|hace (?:\d+|un|una|unos|unas) (?:segundos?|minutos?|horas?))",
        age,
    ))


def watch_browser(url, database, notify, *, headless=False, once=False):
    try:
        from playwright.sync_api import Error, TimeoutError, sync_playwright
    except ImportError:
        raise RuntimeError("Instala Playwright con: python -m pip install playwright") from None

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                channel=None if headless else "msedge", headless=headless
            )
            try:
                context = browser.new_context(locale="es-ES")
                page = context.new_page()
                detail = context.new_page()

                def check_age(link):
                    try:
                        response = detail.goto(link, wait_until="domcontentloaded", timeout=5000)
                        if response and not response.ok:
                            return False if response.status in (404, 410) else None
                        if urlsplit(detail.url).path != urlsplit(link).path:
                            return None
                        age = detail.locator('[data-testid="item-attributes-upload_date"] [itemprop="upload_date"]')
                        return is_recent_upload(age.inner_text(timeout=2500))
                    except Error:
                        return None

                response = page.goto(url, wait_until="domcontentloaded")
                while True:
                    if response and not response.ok:
                        raise RuntimeError(f"Vinted respondió con HTTP {response.status} en Edge.")
                    results = page.locator('a[href*="/items/"]:visible')
                    try:
                        results.first.wait_for(timeout=10000)
                    except TimeoutError:
                        if page.get_by_role("heading", name="No hay resultados", exact=True).is_visible():
                            print(check_items(url, {}, database, notify, empty_confirmed=True), flush=True)
                        elif once:
                            raise RuntimeError("La búsqueda no mostró enlaces de anuncios en el navegador.") from None
                        else:
                            print("No se ven anuncios en el navegador.", flush=True)
                    else:
                        parser = ListingLinks(url)
                        for link in results.evaluate_all("(links) => links.map(link => link.href)"):
                            parser.handle_starttag("a", [("href", link)])
                        print(check_items(url, parser.items, database, notify, check_age=check_age), flush=True)
                    if once:
                        return
                    page.wait_for_timeout(120000)
                    response = page.reload(wait_until="domcontentloaded")
            finally:
                browser.close()
    except Error as error:
        raise RuntimeError(f"No se pudo completar la revisión en el navegador: {error}") from None


def check_items(url, items, database, notify, *, empty_confirmed=False, check_age=None):
    if not items and not empty_confirmed:
        return "No pude leer enlaces de anuncios. La búsqueda puede estar vacía o mostrar los resultados de otra forma."
    with closing(sqlite3.connect(database)) as connection:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS search_items (
                    search_url TEXT NOT NULL,
                    listing_id TEXT NOT NULL,
                    PRIMARY KEY (search_url, listing_id)
                )
            """)
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM search_items WHERE search_url = ? LIMIT 1", (url,)
            ).fetchone() is None:
                connection.executemany(
                    "INSERT INTO search_items VALUES (?, ?)", ((url, item_id) for item_id in items)
                )
                if empty_confirmed:
                    connection.execute("INSERT INTO search_items VALUES (?, '')", (url,))
                return f"Primera lectura: {len(items)} anuncios guardados. Vigilando novedades."
        sent = 0
        old = 0
        pending = 0
        for item_id, link in items.items():
            with connection:
                inserted = connection.execute(
                    "INSERT OR IGNORE INTO search_items VALUES (?, ?)", (url, item_id)
                )
                if inserted.rowcount:
                    if check_age is not None:
                        recent = check_age(link)
                        if recent is None:
                            connection.execute(
                                "DELETE FROM search_items WHERE search_url = ? AND listing_id = ?",
                                (url, item_id),
                            )
                            pending += 1
                            continue
                        if not recent:
                            old += 1
                            continue
                    notify(f"Nuevo anuncio en tu búsqueda de Vinted\n{link}")
                    sent += 1
        return f"Revisión completada. Avisos nuevos: {sent}. Antiguos o no disponibles: {old}. Fecha pendiente: {pending}."
