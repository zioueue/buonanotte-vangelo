from datetime import datetime
import html
import json
import os
import re
from urllib.parse import urljoin
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
import feedparser
import requests

FUSO_ORARIO_LOCALE = ZoneInfo("Europe/Rome")
ARCHIVIO_VANGELO_FILE = "ultimo_vangelo.json"

PAGINE_VANGELO = [
    "https://www.vaticannews.va/it/vangelo-del-giorno-e-parola-del-giorno.html",
    "https://www.vaticannews.va/it/vangelo-del-giorno.html",
    "https://www.chiesacattolica.it/liturgia-del-giorno/",
]

FEED_VANGELO = [
    "https://vangelodelgiorno.org/IT/rss",
    "https://vangelodelgiorno.org/rss.xml",
    "https://www.vaticannews.va/it/rss.xml",
    "https://www.chiesacattolica.it/feed/",
]

VANGELO_RISERVA_TITOLO = "Vangelo del giorno (Lc 21,28)"
VANGELO_RISERVA_TESTO = (
    "In quel tempo, Gesù disse ai suoi discepoli: «Quando cominceranno ad accadere "
    "queste cose, risollevatevi e alzate il capo, perché la vostra liberazione è vicina». "
    "Gesù invita i suoi amici a non lasciarsi spaventare dalle difficoltà e a guardare "
    "con fiducia verso il cielo, sapendo che Dio è vicino e porta pace e salvezza."
)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_CHAT_URL = f"{GROQ_BASE_URL}/chat/completions"
GROQ_MODELS_URL = f"{GROQ_BASE_URL}/models"

PROFILES_HEADERS = [
    {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
    },
    {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 13; Pixel 7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Mobile Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "it-IT,it;q=0.9",
    },
]

RIFERIMENTO_BIBLICO_RE = re.compile(
    r"\b(?:Mt|Mc|Lc|Gv|Matteo|Marco|Luca|Giovanni)\s+\d{1,2}\s*,\s*\d{1,3}(?:\s*[-–]\s*\d{1,3})?",
    re.IGNORECASE,
)

VIRGOLETTE_RE = re.compile(r"[«“\"][^»”\"\n]{8,220}[»”\"]")

TITOLI_GENERICI = (
    "messa del giorno",
    "vangelo del giorno",
    "parola del giorno",
    "liturgia del giorno",
    "vangelo del giorno e parola del giorno",
    "vatican news",
    "chiesa cattolica",
)

TERMINATORI_BLOCCANTI = (
    "card.",
    "cardinale",
    "vescovo",
    "papa ",
    "convegno",
    "corso di formazione",
    "generazioni in rete",
    "elezioni",
    "nomina",
    "intervista",
    "podcast",
    "giornata mondiale",
    "gente di mare",
)


def log(msg):
    print(msg, flush=True)


def adesso_locale():
    return datetime.now(FUSO_ORARIO_LOCALE)


def pulisci(valore):
    testo = html.unescape(valore or "")
    testo = re.sub(r"<[^>]+>", " ", testo)
    return re.sub(r"\s+", " ", testo).strip()


def scarica_url(url, timeout=9):
    ultimo_errore = None
    for headers in PROFILES_HEADERS:
        try:
            r = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
            if r.status_code in (401, 403, 404, 406, 429, 500, 502, 503, 504):
                ultimo_errore = RuntimeError(f"HTTP {r.status_code} su {url}")
                if r.status_code == 404:
                    break
                continue
            r.raise_for_status()
            if r.content:
                return r
        except requests.exceptions.ConnectTimeout as e:
            ultimo_errore = e
            break
        except Exception as e:
            ultimo_errore = e
            continue
    if ultimo_errore:
        raise ultimo_errore
    raise RuntimeError(f"Impossibile scaricare {url}")


def salva_archivio_vangelo(titolo, testo):
    try:
        payload = {
            "data": adesso_locale().strftime("%Y-%m-%d"),
            "titolo": titolo,
            "testo": testo,
        }
        with open(ARCHIVIO_VANGELO_
                  
