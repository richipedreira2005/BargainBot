"""Filtra anuncios y envía las coincidencias nuevas a Telegram o a la consola."""

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from contextlib import closing
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from vinted_search import check_saved_page, check_search, search_url, watch_browser


def normalize(value):
    text = unicodedata.normalize("NFKD", str(value).casefold())
    return "".join(char for char in text if not unicodedata.combining(char)).strip()


def matches(alert, listing):
    return (
        listing["price_cents"] <= alert["max_price_cents"]
        and normalize(alert["query"]) in normalize(listing["title"])
        and all(
            normalize(alert[field]) == normalize(listing.get(field, ""))
            for field in ("brand", "size", "condition")
            if field in alert
        )
    )


def telegram_request(token, method, payload):
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
    except HTTPError as error:
        error.close()
        raise RuntimeError(f"Telegram respondió con HTTP {error.code}.") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("No se pudo obtener una respuesta válida de Telegram.") from None
    if not result.get("ok"):
        raise RuntimeError("Telegram rechazó la solicitud.")
    return result["result"]


def scan(alerts, listings, database, notify):
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                alert_id TEXT NOT NULL,
                listing_id TEXT NOT NULL,
                PRIMARY KEY (alert_id, listing_id)
            )
        """)
        for alert in alerts:
            for listing in listings:
                if not matches(alert, listing):
                    continue
                with connection:
                    inserted = connection.execute(
                        "INSERT OR IGNORE INTO notifications VALUES (?, ?)",
                        (alert["id"], listing["id"]),
                    )
                    if not inserted.rowcount:
                        continue
                    euros, cents = divmod(listing["price_cents"], 100)
                    message = (
                        f'[{alert["id"]}] {listing["title"]} · {euros},{cents:02d} €'
                        f' · Talla {listing.get("size") or "sin indicar"} · {listing["url"]}'
                    )
                    if listing.get("photo_url"):
                        message += f'\nFoto: {listing["photo_url"]}'
                    notify(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alerts", nargs="?", type=Path, help="Archivo JSON de alertas")
    parser.add_argument("listings", nargs="?", type=Path, help="Archivo JSON de anuncios")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--vinted", metavar="ENLACE", help="Vigila una búsqueda pública de Vinted España")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--vinted-html", type=Path, metavar="ARCHIVO",
                        help="Lee una página guardada desde el navegador sin consultar Vinted")
    source.add_argument("--vinted-edge", action="store_true", help="Revisa la búsqueda abierta en Edge")
    source.add_argument("--vinted-headless", action="store_true", help="Revisa la búsqueda en Chromium sin ventana")
    parser.add_argument("--once", action="store_true", help="Realiza una sola revisión en el navegador")
    parser.add_argument("--watch", type=int, metavar="SEGUNDOS",
                        help="Vuelve a leer alertas y anuncios con este intervalo")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--telegram", action="store_true", help="Envía los avisos por Telegram")
    mode.add_argument("--telegram-chats", action="store_true", help="Muestra los IDs de chats privados recientes")
    args = parser.parse_args()
    if args.once and not (args.vinted_edge or args.vinted_headless):
        parser.error("--once requiere --vinted-edge o --vinted-headless.")
    try:
        token = os.environ.get("BARGAINBOT_TELEGRAM_TOKEN", "").strip()
        if args.telegram or args.telegram_chats:
            token_format = r"[0-9]+:[A-Za-z0-9_-]+"
            if not re.fullmatch(token_format, token) and sys.stdin.isatty():
                token = getpass("Pega el token de BotFather y pulsa Enter: ").strip()
            if not re.fullmatch(token_format, token):
                parser.error("Copia solo el token completo de BotFather, incluidos los dos puntos.")
        if args.telegram_chats:
            updates = telegram_request(token, "getUpdates", {"allowed_updates": ["message"]})
            chats = {
                update["message"]["chat"]["id"]: update["message"]["chat"].get("first_name", "")
                for update in updates
                if update.get("message", {}).get("chat", {}).get("type") == "private"
            }
            for chat_id, name in chats.items():
                print(f"{chat_id}  {name}")
            if not chats:
                print("Abre tu bot en Telegram, pulsa Iniciar y vuelve a ejecutar este comando.")
            return
        if args.vinted_headless and not args.vinted:
            args.vinted = os.environ.get("BARGAINBOT_VINTED_URL")
        if (args.vinted_html or args.vinted_edge or args.vinted_headless) and not args.vinted:
            parser.error("Indica el enlace de búsqueda en --vinted o en BARGAINBOT_VINTED_URL para Chromium.")
        if args.vinted and (args.alerts is not None or args.listings is not None or args.watch is not None):
            parser.error("--vinted usa los filtros del enlace y funciona sin los archivos JSON ni --watch.")
        url = search_url(args.vinted) if args.vinted else None
        if not url and (args.alerts is None or args.listings is None):
            parser.error("Indica los archivos JSON de alertas y anuncios.")
        if args.watch is not None and args.watch < 1:
            parser.error("--watch debe ser al menos 1 segundo.")
        if args.telegram:
            chat_id = os.environ.get("BARGAINBOT_TELEGRAM_CHAT_ID", "")
            if not chat_id and sys.stdin.isatty():
                chat_id = input("Pega el número de tu chat de Telegram: ").strip()
            if not chat_id.isascii() or not chat_id.isdecimal():
                parser.error("Configura BARGAINBOT_TELEGRAM_CHAT_ID con el ID de tu chat privado.")

            def notify(message):
                telegram_request(token, "sendMessage", {"chat_id": chat_id, "text": message})

            database = args.db or Path(f"bargainbot-telegram-{chat_id}.sqlite3")
        else:
            def notify(message):
                print(message, flush=True)

            database = args.db or Path("bargainbot.sqlite3")
        if url and args.vinted_html:
            print(check_saved_page(url, args.vinted_html, database, notify), flush=True)
            return
        if url and (args.vinted_edge or args.vinted_headless):
            watch_browser(url, database, notify, headless=args.vinted_headless, once=args.once)
            return
        if url:
            while True:
                print(check_search(url, database, notify), flush=True)
                time.sleep(120)
        while True:
            try:
                alerts = json.loads(args.alerts.read_text(encoding="utf-8"))
                listings = json.loads(args.listings.read_text(encoding="utf-8"))
                scan(alerts, listings, database, notify)
            except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as error:
                if args.watch is None:
                    raise
                print(f"Error: {error}. Se volverá a intentar.", file=sys.stderr, flush=True)
            if args.watch is None:
                break
            time.sleep(args.watch)
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
