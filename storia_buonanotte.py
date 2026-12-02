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


def scrivi_json(percorso, dati):
    with open(percorso, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False, indent=2)


def leggi_json(percorso):
    if not os.path.exists(percorso):
        return None
    with open(percorso, "r", encoding="utf-8") as f:
        return json.load(f)


def storia_gia_inviata_oggi():
    try:
        dati = leggi_json(STATO_INVIO_FILE)
        return isinstance(dati, dict) and dati.get("data") == data_oggi_iso()
    except Exception as e:
        print(f"[WARN] Impossibile leggere {STATO_INVIO_FILE}: {e}")
        return False


def segna_storia_inviata_oggi():
    try:
        scrivi_json(
            STATO_INVIO_FILE,
            {
                "data": data_oggi_iso(),
                "inviato_alle": adesso_locale().strftime("%H:%M:%S"),
            },
        )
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
        scrivi_json(
            ARCHIVIO_VANGELO_FILE,
            {
                "data": data_oggi_iso(),
                "titolo": titolo,
                "testo": testo,
            },
        )
    except Exception as e:
        print(f"[WARN] Impossibile salvare {ARCHIVIO_VANGELO_FILE}: {e}")


def carica_archivio_vangelo():
    try:
        dati = leggi_json(ARCHIVIO_VANGELO_FILE)
        if not isinstance(dati, dict):
            return "", ""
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
            return re.sub(r"\s+", " ", rif).strip()
    return ""


def e_titolo_generico(titolo):
    t_pulito = re.sub(r"\s+", " ", (titolo or "")).strip().lower()
    if not t_pulito:
        return True
    if t_pulito in TITOLI_GENERICI:
        return True
    return any(t_pulito.startswith(g) and len(t_pulito) <= len(g) + 12 for g in TITOLI_GENERICI)


def formatta_intestazione_vangelo(titolo, testo):
    rif = estrai_riferimento(titolo, testo)
    if e_titolo_generico(titolo):
        return f"Vangelo del giorno ({rif})" if rif else "Vangelo del giorno"
    if rif and rif.lower() not in (titolo or "").lower():
        return f"{titolo} ({rif})"
    return titolo


def isola_passo_vangelo(testo):
    if not testo:
        return ""
    idx_tempo = testo.lower().find("in quel tempo")
    if idx_tempo != -1:
        return testo[idx_tempo:idx_tempo + 2800].strip()
    return testo[:2800].strip()


def corrisponde_a_oggi(testo_controllo, ora=None):
    rif = ora or adesso_locale()
    giorno_num = str(rif.day)
    mese_pad = rif.strftime("%m")
    anno = rif.strftime("%Y")
    formati = (
        rif.strftime("%d/%m/%Y"),
        rif.strftime("%Y-%m-%d"),
        rif.strftime("%d-%m-%Y"),
        f"{giorno_num}/{mese_pad}/{anno}",
    )
    low = testo_controllo.lower()
    if any(f.lower() in low for f in formati):
        return True
    mesi_it = {
        1: "gennaio",
        2: "febbraio",
        3: "marzo",
        4: "aprile",
        5: "maggio",
        6: "giugno",
        7: "luglio",
        8: "agosto",
        9: "settembre",
        10: "ottobre",
        11: "novembre",
        12: "dicembre",
    }
    nome_mese = mesi_it[rif.month]
    return bool(re.search(rf"\b0?{rif.day}\s+{nome_mese}(?:\s+{anno})?\b", low))


def estrai_json_ld(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            dati = json.loads(raw)
        except Exception:
            continue
        oggetti = dati if isinstance(dati, list) else [dati]
        for obj in oggetti:
            if isinstance(obj, dict):
                titolo = pulisci(obj.get("headline") or obj.get("name") or "")
                corpo = pulisci(obj.get("articleBody") or obj.get("description") or "")
                if len(corpo) >= 120 and e_contenuto_vangelo_valido(titolo, corpo):
                    return titolo or "Vangelo del giorno", isola_passo_vangelo(corpo)
    return "", ""


def estrai_html(html_content):
    soup = BeautifulSoup(html_content, "html.parser")
    titolo_j, corpo_j = estrai_json_ld(soup)
    if len(corpo_j) >= 120:
        return titolo_j, corpo_j

    h1 = soup.find("h1")
    titolo = pulisci(h1.get_text()) if h1 and pulisci(h1.get_text()) else "Vangelo del giorno"

    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "noscript"]):
        tag.decompose()

    righe = []
    for el in soup.find_all(["p", "h2", "h3", "blockquote"]):
        testo = pulisci(el.get_text())
        if len(testo) >= 20 and testo not in righe:
            righe.append(testo)

    testo_unito = "\n\n".join(righe).strip()
    if len(testo_unito) >= 120 and e_contenuto_vangelo_valido(titolo, testo_unito):
        return titolo, isola_passo_vangelo(testo_unito)
    return titolo, ""


def trova_link_vangelo(base_url, html_content):
    soup = BeautifulSoup(html_content, "html.parser
