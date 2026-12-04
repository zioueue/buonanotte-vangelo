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

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
}

RIFERIMENTO_BIBLICO_RE = re.compile(
    r"\b(?:Mt|Mc|Lc|Gv|Matteo|Marco|Luca|Giovanni)\s+\d{1,2}\s*,\s*\d{1,3}(?:\s*[-–]\s*\d{1,3})?",
    re.IGNORECASE,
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
    resp = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()
    return resp


def salva_archivio_vangelo(titolo, testo):
    try:
        dati = {
            "data": adesso_locale().strftime("%Y-%m-%d"),
            "titolo": titolo,
            "testo": testo,
        }
        with open(ARCHIVIO_VANGELO_FILE, "w", encoding="utf-8") as f:
            json.dump(dati, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log(f"[WARN] Impossibile salvare {ARCHIVIO_VANGELO_FILE}: {e}")


def carica_archivio_vangelo():
    if not os.path.exists(ARCHIVIO_VANGELO_FILE):
        return "", ""
    try:
        with open(ARCHIVIO_VANGELO_FILE, "r", encoding="utf-8") as f:
            dati = json.load(f)
        titolo = pulisci(dati.get("titolo") or "Vangelo del giorno")
        testo = pulisci(dati.get("testo") or "")
        if len(testo) >= 100:
            log(f"[INFO] Recuperato brano da archivio: {titolo}")
            return titolo, testo
    except Exception as e:
        log(f"[WARN] Errore lettura {ARCHIVIO_VANGELO_FILE}: {e}")
    return "", ""


def estrai_riferimento(titolo, testo):
    for porzione in (titolo or "", (testo or "")[:600]):
        m = RIFERIMENTO_BIBLICO_RE.search(porzione)
        if m:
            rif = re.sub(r"\s*,\s*", ",", m.group(0))
            rif = re.sub(r"\s*([-–])\s*", r"\1", rif)
            return re.sub(r"\s+", " ", rif).strip()
    return ""


def isola_passo_vangelo(testo):
    if not testo:
        return ""
    idx = testo.lower().find("in quel tempo")
    if idx != -1:
        return testo[idx:idx + 2800].strip()
    return testo[:2800].strip()


def estrai_html(html_content):
    soup = BeautifulSoup(html_content, "html.parser")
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
    if len(testo_unito) >= 120:
        rif = estrai_riferimento(titolo, testo_unito)
        intestazione = f"{titolo} ({rif})" if rif and rif.lower() not in titolo.lower() else titolo
        return intestazione, isola_passo_vangelo(testo_unito)
    return titolo, ""


def recupera_da_feed():
    for feed_url in FEED_VANGELO:
        try:
            r = scarica_url(feed_url, timeout=9)
            parsed = feedparser.parse(r.content)
            for voce in parsed.entries[:10]:
                titolo = pulisci(voce.get("title") or "Vangelo del giorno")
                grezzo = (
                    voce.get("summary")
                    or voce.get("description")
                    or (voce.get("content", [{}])[0].get("value", ""))
                    or ""
                )
                testo = pulisci(grezzo)
                link_voce = pulisci(voce.get("link") or "")

                if len(testo) < 180 and link_voce:
                    try:
                        pagina_voce = scarica_url(link_voce, timeout=8)
                        tit_p, testo_p = estrai_html(pagina_voce.text)
                        if len(testo_p) > len(testo):
                            testo = testo_p
                            if tit_p and tit_p != "Vangelo del giorno":
                                titolo = tit_p
                    except Exception:
                        pass

                passo = isola_passo_vangelo(testo)
                if len(passo) >= 80:
                    rif = estrai_riferimento(titolo, passo)
                    intestazione = f"{titolo} ({rif})" if rif and rif.lower() not in titolo.lower() else titolo
                    log(f"[INFO] Fonte Vangelo trovata su feed: {feed_url} | {intestazione}")
                    return intestazione, passo[:3200]
        except Exception as e:
            log(f"[WARN] Feed non disponibile ({feed_url}): {e}")
    return "", ""


def recupera_da_pagine():
    candidati = []
    for url in PAGINE_VANGELO:
        try:
            r = scarica_url(url, timeout=9)
            titolo, testo = estrai_html(r.text)
            if len(testo) >= 150:
                log(f"[INFO] Fonte Vangelo trovata su pagina: {url} | {titolo}")
                return titolo, testo[:3200]
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                full = urljoin(url, a["href"].strip()).split("#")[0]
                if ("vaticannews.va/it/" in full or "chiesacattolica.it" in full) and any(
                    k in full.lower() for k in ("vangelo", "parola-del-giorno", "liturgia")
                ):
                    if full not in candidati:
                        candidati.append(full)
        except Exception as e:
            log(f"[WARN] Pagina non disponibile ({url}): {e}")

    for link in candidati[:6]:
        try:
            r = scarica_url(link, timeout=8)
            titolo, testo = estrai_html(r.text)
            if len(testo) >= 150:
                log(f"[INFO] Fonte Vangelo trovata su articolo: {link} | {titolo}")
                return titolo, testo[:3200]
        except Exception:
            continue

    return "", ""


def recupera_vangelo():
    titolo, testo = recupera_da_feed()
    if testo:
        salva_archivio_vangelo(titolo, testo)
        return titolo, testo

    titolo, testo = recupera_da_pagine()
    if testo:
        salva_archivio_vangelo(titolo, testo)
        return titolo, testo

    titolo_arch, testo_arch = carica_archivio_vangelo()
    if testo_arch:
        return titolo_arch, testo_arch

    log("[WARN] Uso brano evangelico di riserva.")
    return VANGELO_RISERVA_TITOLO, VANGELO_RISERVA_TESTO


def modelli_candidati_groq(groq_key):
    headers = {"Authorization": f"Bearer {groq_key}"}
    resp = requests.get(GROQ_MODELS_URL, headers=headers, timeout=15)
    resp.raise_for_status()
    dati = resp.json().get("data", [])
    ids = [m.get("id") for m in dati if isinstance(m, dict) and m.get("id")]
    esclusi = ("whisper", "guard", "tts", "embed", "orpheus", "playai")
    modelli = [mid for mid in ids if not any(bad in mid.lower() for bad in esclus
    
