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
STATO_INVIO_FILE = "ultimo_invio.json"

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


def adesso_locale():
    return datetime.now(FUSO_ORARIO_LOCALE)


def data_oggi_iso():
    return adesso_locale().strftime("%Y-%m-%d")


def storia_gia_inviata_oggi():
    if not os.path.exists(STATO_INVIO_FILE):
        return False
    try:
        with open(STATO_INVIO_FILE, "r", encoding="utf-8") as f:
            dati = json.load(f)
        return dati.get("data") == data_oggi_iso()
    except Exception as e:
        print(f"[WARN] Impossibile leggere {STATO_INVIO_FILE}: {e}")
        return False


def segna_storia_inviata_oggi():
    try:
        payload = {
            "data": data_oggi_iso(),
            "inviato_alle": adesso_locale().strftime("%H:%M:%S"),
        }
        with open(STATO_INVIO_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[WARN] Impossibile salvare {STATO_INVIO_FILE}: {e}")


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
            "data": data_oggi_iso(),
            "titolo": titolo,
            "testo": testo,
        }
        with open(ARCHIVIO_VANGELO_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[WARN] Impossibile salvare {ARCHIVIO_VANGELO_FILE}: {e}")


def carica_archivio_vangelo():
    if not os.path.exists(ARCHIVIO_VANGELO_FILE):
        return "", ""
    try:
        with open(ARCHIVIO_VANGELO_FILE, "r", encoding="utf-8") as f:
            dati = json.load(f)
        titolo = pulisci(dati.get("titolo") or "Vangelo del giorno")
        testo = pulisci(dati.get("testo") or "")
        if len(testo) >= 100:
            print(f"[INFO] Recuperato brano da archivio locale ({ARCHIVIO_VANGELO_FILE}): {titolo}")
            return titolo, testo
    except Exception as e:
        print(f"[WARN] Errore lettura {ARCHIVIO_VANGELO_FILE}: {e}")
    return "", ""


def e_contenuto_vangelo_valido(titolo, testo):
    t_low = (titolo or "").lower()
    insieme = f"{titolo} {testo}".lower()
    if any(bad in t_low for bad in TERMINATORI_BLOCCANTI):
        return False
    if any(bad in insieme for bad in ("corso di formazione", "generazioni in rete", "giornata mondiale")):
        return False
    ha_riferimento = bool(RIFERIMENTO_BIBLICO_RE.search(f"{titolo} {testo[:600]}"))
    ha_inizio_liturgico = "in quel tempo" in insieme or any(
        k in t_low for k in ("vangelo", "parola del giorno", "liturgia del giorno", "messa del giorno", "luca ", "matteo ", "marco ", "giovanni ")
    )
    return ha_riferimento or ha_inizio_liturgico


def estrai_riferimento(titolo, testo):
    for porzione in (titolo or "", (testo or "")[:600]):
        m = RIFERIMENTO_BIBLICO_RE.search(porzione)
        if m:
            rif = re.sub(r"\s*,\s*", ",", m.group(0))
            rif = re.sub(r"\s*([-–])\s*", r"\1", rif)
            return re.sub(r"\s+",
    
