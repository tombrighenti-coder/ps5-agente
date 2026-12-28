"""
Agente PS5 - controlla Vinted e Subito e manda su Telegram
solo gli annunci che valgono la pena.

Gira da solo su GitHub Actions (gratis). Vedi README.md per il setup.
"""

import base64
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

# Sul PC le chiavi stanno in chiavi.txt (righe NOME=valore), mai su GitHub.
_CHIAVI = Path(__file__).with_name("chiavi.txt")
if _CHIAVI.exists():
    for _riga in _CHIAVI.read_text(encoding="utf-8").splitlines():
        if "=" in _riga and not _riga.strip().startswith("#"):
            _k, _v = _riga.split("=", 1)
            if _v.strip():
                os.environ.setdefault(_k.strip(), _v.strip())

# Quali siti controllare: "vinted,subito" (default), "subito" su GitHub, "vinted" sul PC
SITI = os.getenv("SITI", "vinted,subito").lower()

# ------------------------------------------------------------------
# IMPOSTAZIONI (cambiale qui)
# ------------------------------------------------------------------
RICERCHE = ["ps5 slim", "playstation 5 slim", "ps5 lettore disco"]

PREZZO_MIN = 200          # sotto questa cifra quasi sempre truffa o accessorio
# Prezzo massimo DELL'ANNUNCIO (senza commissione e spedizione) in base ai controller inclusi
TETTI_PREZZO = {1: 300, 2: 330, 3: 340}   # 3 o più controller -> 340

# Costi extra stimati per Vinted
VINTED_SPEDIZIONE = 9.0
VINTED_VERIFICA = 5.0

# Parole che escludono subito l'annuncio
ESCLUDI = [
    "digital", "digitale", "senza lettore", "no lettore",
    "cover", "skin", "custodia", "cuffie", "headset", "portal",
    "volante", "cerco", "scambio", "guasta", "guasto",
    "non funzionante", "non funziona", "ricambi", "solo scatola",
    "scatola vuota", "solo controller", "solo pad",
]

# Parole che devono esserci (almeno una)
DEVE_CONTENERE = ["ps5", "playstation 5", "playstation5", "play station 5"]

# Tutto ciò che porta fuori da Vinted -> annuncio scartato.
# (Nota: Mondial Relay è anche un corriere ufficiale di Vinted; lo escludiamo
#  perché l'hai chiesto tu. Toglilo da qui se vuoi tenerlo.)
FUORI_PIATTAFORMA = [
    # pagamenti esterni
    "bonifico", "iban", "paypal", "pay pal", "amici e famiglia", "amici e familiari",
    "friends and family", "postepay", "poste pay", "ricarica", "satispay", "revolut",
    "western union", "moneygram", "gift card", "carta regalo", "buono amazon",
    "pagamento a parte", "pago a parte", "contanti",
    # contatti esterni
    "whatsapp", "whats app", "wa.me", "telegram", "instagram", "insta", "messenger",
    "chiamami", "contattami al", "scrivimi al", "scrivimi su", "scrivimi in privato",
    "in privato", "numero di telefono", "mio numero", "cellulare", "email", "e-mail", "mail",
    # inviti a uscire da Vinted
    "fuori da vinted", "fuori vinted", "al di fuori di vinted", "non comprare",
    "non acquistare", "non cliccare", "non usare acquista", "scrivimi prima di comprare",
    "trattativa privata", "spedizione a parte", "link",
    # corrieri esterni richiesti da te
    "mondial relay",
]
TELEFONO = re.compile(r"(\+?\d[\d\s.\-/]{7,}\d)")   # 9+ cifre di fila, anche con spazi
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

# Subito: regioni accettate (vuoto = tutta Italia)
SUBITO_REGIONI = ["emilia-romagna", "lombardia"]

# Modello AI gratuito (Google Gemini). Se non metti la chiave, usa solo le regole.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
VOTO_MINIMO_AI = 6        # da 0 a 10

FILE_VISTI = Path(__file__).with_name(os.getenv("FILE_VISTI", "seen.json"))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


# ------------------------------------------------------------------
# Utilita
# ------------------------------------------------------------------
def carica_visti():
    if FILE_VISTI.exists():
        return set(json.loads(FILE_VISTI.read_text()))
    return None  # primo avvio


def salva_visti(visti):
    # tiene solo gli ultimi 3000 per non far crescere il file all'infinito
    FILE_VISTI.write_text(json.dumps(sorted(visti)[-3000:]))


def num(x):
    try:
        return float(str(x).replace(",", ".").replace("€", "").strip())
    except (TypeError, ValueError):
        return None


def fuori_piattaforma(testo):
    """Ritorna il motivo se il testo rimanda fuori da Vinted, altrimenti None."""
    t = testo.lower()
    for parola in FUORI_PIATTAFORMA:
        if re.search(r"(?<!\w)" + re.escape(parola) + r"(?!\w)", t):
            return f"rimanda fuori da Vinted ('{parola}')"
    if EMAIL.search(t):
        return "contiene un indirizzo email"
    for m in TELEFONO.findall(t):
        if len(re.sub(r"\D", "", m)) >= 9:
            return "contiene un numero di telefono"
    return None


NUMERI = {"un": 1, "uno": 1, "1": 1, "due": 2, "2": 2, "tre": 3, "3": 3,
          "quattro": 4, "4": 4}
CONTROLLER_RE = re.compile(
    r"(?<!\w)(un|uno|due|tre|quattro|[1-4])\s*(?:x\s*)?"
    r"(?:controller|controllers|joystick|joypad|pad|dualsense|controlli)(?!\w)")


def conta_controller(testo):
    """Quanti controller sono inclusi (se non è scritto, la PS5 ne ha 1)."""
    t = testo.lower()
    trovati = [NUMERI[m] for m in CONTROLLER_RE.findall(t)]
    n = max(trovati) if trovati else 1
    if n < 2 and re.search(r"(secondo|doppio|altro)\s+(controller|joystick|pad)|"
                           r"(controller|joystick|pad)\s+(extra|aggiuntiv|in pi)", t):
        n = 2
    return n


def tetto_per(n_controller):
    return TETTI_PREZZO[min(max(n_controller, 1), 3)]


def passa_regole(testo, prezzo, totale, vinted=True, tetto=None):
    t = testo.lower()
    if not any(p in t for p in DEVE_CONTENERE):
        return False, "non è una PS5"
    for parola in ESCLUDI:
        if re.search(r"(?<!un )(?<!uno )\b" + re.escape(parola) + r"\b", t):
            return False, f"esclusa per '{parola}'"
    if prezzo is None or prezzo < PREZZO_MIN:
        return False, "prezzo troppo basso o mancante"
    if tetto is None:
        tetto = max(TETTI_PREZZO.values())
    if prezzo > tetto:
        return False, f"prezzo {prezzo:.0f} € oltre il tetto di {tetto} €"
    # su Subito si tratta di persona, quindi contanti/telefono sono normali
    motivo = fuori_piattaforma(testo) if vinted else None
    if motivo:
        return False, motivo
    return True, "ok"


# ------------------------------------------------------------------
# Vinted
# ------------------------------------------------------------------
def cerca_vinted():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9"})
    try:
        s.get("https://www.vinted.it/", timeout=20)  # prende il cookie anonimo
    except requests.RequestException as e:
        print("Vinted non raggiungibile:", e)
        return []

    annunci = []
    for q in RICERCHE:
        try:
            r = s.get(
                "https://www.vinted.it/api/v2/catalog/items",
                params={"search_text": q, "order": "newest_first", "per_page": 40},
                timeout=20,
            )
            if r.status_code != 200:
                print(f"Vinted ha risposto {r.status_code} per '{q}'")
                continue
            for it in r.json().get("items", []):
                prezzo_raw = it.get("price")
                prezzo = num(prezzo_raw.get("amount") if isinstance(prezzo_raw, dict) else prezzo_raw)
                if prezzo is None:
                    continue
                protezione = 0.70 + prezzo * 0.05
                totale = prezzo + protezione + VINTED_SPEDIZIONE + VINTED_VERIFICA
                annunci.append({
                    "id": f"vinted-{it.get('id')}",
                    "sito": "Vinted",
                    "titolo": it.get("title", ""),
                    "testo": f"{it.get('title', '')} {it.get('brand_title', '')} {it.get('status', '')}",
                    "condizioni": it.get("status") or "",
                    "prezzo": prezzo,
                    "totale": totale,
                    "dove": (it.get("user") or {}).get("login", ""),
                    "link": it.get("url") or f"https://www.vinted.it/items/{it.get('id')}",
                    "foto": [u for u in [(it.get("photo") or {}).get("url")] if u],
                })
        except (requests.RequestException, ValueError) as e:
            print("Errore Vinted:", e)
        time.sleep(2)
    for a in annunci:
        a["_sessione"] = s
    return annunci


def descrizione_vinted(a):
    """Scarica la descrizione completa di un annuncio Vinted (la lista non la contiene)."""
    s = a.get("_sessione")
    if not s:
        return ""
    item_id = a["id"].split("-", 1)[1]
    for url in (f"https://www.vinted.it/api/v2/items/{item_id}/details",
                f"https://www.vinted.it/api/v2/items/{item_id}"):
        try:
            r = s.get(url, timeout=20)
            if r.status_code == 200:
                dati = r.json()
                item = dati.get("item", dati)
                desc = item.get("description")
                foto = [ph.get("full_size_url") or ph.get("url")
                        for ph in item.get("photos") or [] if isinstance(ph, dict)]
                if foto:
                    a["foto"] = [u for u in foto if u][:4]
                if desc:
                    return desc
        except (requests.RequestException, ValueError):
            pass
    # piano B: legge la pagina dell'annuncio
    try:
        r = s.get(a["link"], timeout=20)
        m = re.search(r'"description"\s*:\s*"(.*?)"(?=\s*,)', r.text)
        if m:
            return m.group(1).encode().decode("unicode_escape", errors="ignore")
    except requests.RequestException:
        pass
    return ""


# ------------------------------------------------------------------
# Subito
# ------------------------------------------------------------------
def cerca_subito():
    annunci = []
    headers = {"User-Agent": UA, "X-Subito-Channel": "web"}
    for q in RICERCHE:
        try:
            r = requests.get(
                "https://hades.subito.it/v1/search/items",
                params={"q": q, "t": "s", "sort": "datedesc", "lim": 30, "start": 0},
                headers=headers, timeout=20,
            )
            if r.status_code != 200:
                print(f"Subito ha risposto {r.status_code} per '{q}'")
                continue
            for ad in r.json().get("ads", []):
                prezzo = None
                for f in ad.get("features", []):
                    if f.get("uri") == "/price" and f.get("values"):
                        prezzo = num(f["values"][0].get("key"))
                if prezzo is None:
                    continue
                geo = ad.get("geo") or {}
                regione = ((geo.get("region") or {}).get("value") or "")
                citta = ((geo.get("city") or {}).get("value") or "")
                if SUBITO_REGIONI and regione.lower() not in SUBITO_REGIONI:
                    continue
                annunci.append({
                    "id": f"subito-{ad.get('urn')}",
                    "sito": "Subito",
                    "titolo": ad.get("subject", ""),
                    "testo": f"{ad.get('subject', '')} {ad.get('body', '')}",
                    "prezzo": prezzo,
                    "totale": prezzo,  # di persona, niente commissioni
                    "dove": f"{citta} ({regione})",
                    "link": (ad.get("urls") or {}).get("default", ""),
                    "foto": [img.get("cdnBaseUrl") + "?rule=gallery-desktop-1x-auto"
                             for img in ad.get("images") or []
                             if isinstance(img, dict) and img.get("cdnBaseUrl")][:4],
                })
        except (requests.RequestException, ValueError) as e:
            print("Errore Subito:", e)
        time.sleep(2)
    return annunci


# ------------------------------------------------------------------
# Valutazione AI (facoltativa, gratis con Gemini)
# ------------------------------------------------------------------
PROMPT_AI = """Sei un esperto di compravendita di console usate in Italia.
Valuta questo annuncio per un acquirente che vuole una PS5 (meglio Slim) CON lettore disco,
funzionante e in buone condizioni. Prezzo massimo dell'annuncio: 300 € con 1 controller,
330 € con 2, 340 € con 3 o più.
Segnali di truffa: prezzo troppo basso, richiesta di pagare fuori piattaforma, WhatsApp,
bonifico anticipato, foto prese da internet, storie strane, urgenza.
REGOLA FERMA: se il testo invita in qualsiasi modo a pagare o contattarsi fuori da Vinted
(bonifico, PayPal, WhatsApp, Telegram, numero di telefono, email, Mondial Relay, "non comprare,
scrivimi", link esterni, anche scritti in modo nascosto come "w4tsapp" o "tre tre nove..."),
imposta "fuori_piattaforma": true.

Ti allego anche le FOTO dell'annuncio (se ci sono). Guardale per:
- contare quanti controller DualSense sono inclusi (conta quelli nelle foto, ma se il testo dice
  che un controller non è incluso, non contarlo);
- capire se la console ha il lettore disco (Slim: fessura e tasto espulsione in basso davanti;
  modello originale: fascia nera con fessura sul lato) o è Digital;
- notare foto da catalogo/internet, schermate di altri siti o watermark (possibile truffa).

Annuncio ({sito}):
Titolo: {titolo}
Testo: {testo}
Prezzo: {prezzo} euro, totale stimato {totale:.0f} euro
Luogo/venditore: {dove}

Rispondi SOLO con JSON: {{"voto": 0-10, "digital": true/false/null, "truffa_probabile": true/false, "fuori_piattaforma": true/false, "controller": numero di controller inclusi, "modello": "Slim/Standard/Pro/non chiaro", "giochi": ["titoli dei giochi inclusi, vuoto se nessuno"], "condizioni": "nuova/come nuova/buone/usurata/non chiaro", "motivo": "max 20 parole in italiano"}}"""


def parti_foto(a, massimo=4):
    """Scarica le foto dell'annuncio e le prepara per Gemini."""
    parti = []
    for url in (a.get("foto") or [])[:massimo]:
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=20)
            if r.status_code == 200 and len(r.content) < 4_000_000:
                tipo = r.headers.get("Content-Type", "image/jpeg").split(";")[0]
                if not tipo.startswith("image/"):
                    tipo = "image/jpeg"
                parti.append({"inline_data": {"mime_type": tipo,
                                              "data": base64.b64encode(r.content).decode()}})
        except requests.RequestException:
            pass
    return parti


def valuta_ai(a):
    chiave = os.getenv("GEMINI_API_KEY")
    if not chiave:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    corpo = {
        "contents": [{"parts": [{"text": PROMPT_AI.format(**a)}] + parti_foto(a)}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    try:
        r = requests.post(url, params={"key": chiave}, json=corpo, timeout=40)
        r.raise_for_status()
        testo = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(testo)
    except Exception as e:  # se l'AI non risponde, decidono le regole
        print("AI non disponibile:", e)
        return None


# ------------------------------------------------------------------
# Telegram
# ------------------------------------------------------------------
FILE_CHAT = Path(__file__).with_name("chat_id.txt")


def trova_chat_id(token):
    """Se TELEGRAM_CHAT_ID non è impostato, lo ricava dal primo messaggio
    privato ricevuto dal bot (basta scrivergli /start) e lo salva."""
    if FILE_CHAT.exists() and FILE_CHAT.read_text().strip():
        return FILE_CHAT.read_text().strip()
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20)
        dati = r.json()
        if not dati.get("ok"):
            print("Telegram rifiuta il token:", dati.get("description"))
            return None
        for upd in dati.get("result", []):
            chat = (upd.get("message") or {}).get("chat") or {}
            if chat.get("type") == "private" and chat.get("id"):
                FILE_CHAT.write_text(str(chat["id"]))
                print("Chat Telegram trovata e salvata")
                return str(chat["id"])
    except (requests.RequestException, ValueError) as e:
        print("Errore Telegram:", e)
    print("Nessuna chat trovata: scrivi /start al bot su Telegram")
    return None


def manda_telegram(testo):
    token = os.getenv("TELEGRAM_TOKEN")
    chat = os.getenv("TELEGRAM_CHAT_ID") or (trova_chat_id(token) if token else None)
    if not token or not chat:
        print("[Telegram non configurato]\n" + testo)
        return
    requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat, "text": testo, "disable_web_page_preview": False},
        timeout=20,
    )


NUM_PAROLE = {"un": 1, "uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5,
              "sei": 6, "sette": 7, "otto": 8, "nove": 9, "dieci": 10}


def lettore_disco(testo, ai):
    """'sì', 'no' o 'non specificato'."""
    if ai and ai.get("digital") is True:
        return "no (Digital)"
    if ai and ai.get("digital") is False:
        return "sì"
    t = testo.lower()
    if re.search(r"lettore|disco|disc\b|standard edition|blu.?ray|fisic", t):
        return "sì"
    return "non specificato"


def giochi_inclusi(testo, ai):
    """Testo breve sui giochi inclusi."""
    if ai and isinstance(ai.get("giochi"), list) and ai["giochi"]:
        titoli = [str(g) for g in ai["giochi"]][:6]
        return f"{len(ai['giochi'])} ({', '.join(titoli)})"
    t = testo.lower()
    m = re.search(r"(\d+|" + "|".join(NUM_PAROLE) + r")\s+(giochi|game|videogiochi)", t)
    if m:
        n = m.group(1)
        return str(NUM_PAROLE.get(n, n))
    if re.search(r"\bcon (il )?gioco\b|\bgioco incluso\b|\+ ?gioco\b", t):
        return "1"
    return "nessuno indicato"


def messaggio(a, ai):
    testo = a.get("testo", "")
    modello = (ai or {}).get("modello") or ""
    condizioni = (ai or {}).get("condizioni") or a.get("condizioni") or "non indicate"
    righe = [
        f"🎮 {a['titolo']}",
        f"💶 {a['prezzo']:.0f} € (totale stimato {a['totale']:.0f} €) · {a['sito']}",
        f"💿 Lettore disco: {lettore_disco(testo, ai)}"
        + (f" · Modello: {modello}" if modello and modello != "non chiaro" else ""),
        f"🕹️ Controller: {a.get('controller', '?')}",
        f"🎲 Giochi: {giochi_inclusi(testo, ai)}",
        f"✨ Condizioni: {condizioni}",
    ]
    if a["dove"]:
        righe.append(f"📍 {a['dove']}")
    descr = testo[len(a['titolo']):].strip()
    if descr:
        righe.append(f"📝 {descr[:220]}{'…' if len(descr) > 220 else ''}")
    if ai:
        righe.append(f"🤖 Voto {ai.get('voto')}/10 – {ai.get('motivo', '')}")
    righe.append(a["link"])
    return "\n".join(righe)


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------
def main():
    visti = carica_visti()
    primo_avvio = visti is None
    visti = visti or set()

    # primo collegamento a Telegram: manda un messaggio di prova
    if os.getenv("TELEGRAM_TOKEN") and not os.getenv("TELEGRAM_CHAT_ID") and not FILE_CHAT.exists():
        manda_telegram("✅ Agente PS5 collegato a Telegram. Da ora ti scrivo qui le offerte buone.")

    annunci = ((cerca_vinted() if "vinted" in SITI else [])
               + (cerca_subito() if "subito" in SITI else []))
    print(f"Trovati {len(annunci)} annunci")

    inviati = 0
    for a in annunci:
        if a["id"] in visti:
            continue
        visti.add(a["id"])
        if primo_avvio:
            continue  # al primo giro segna tutto come visto, senza notifiche

        # primo filtro veloce sul titolo e prezzo
        ok, motivo = passa_regole(a["testo"], a["prezzo"], a["totale"], a["sito"] == "Vinted")
        if not ok:
            print(f"Scartato: {a['titolo']} -> {motivo}")
            continue

        # poi legge la descrizione completa e ricontrolla
        if a["sito"] == "Vinted":
            a["testo"] = f"{a['titolo']} {descrizione_vinted(a)}"
            time.sleep(1)
        ok, motivo = passa_regole(a["testo"], a["prezzo"], a["totale"], a["sito"] == "Vinted")
        if not ok:
            print(f"Scartato: {a['titolo']} -> {motivo}")
            continue
        a["controller"] = conta_controller(a["testo"])

        ai = valuta_ai(a)  # guarda anche le foto (se c'è la chiave Gemini)
        if ai:
            if (ai.get("digital") is True or ai.get("truffa_probabile") is True
                    or ai.get("fuori_piattaforma") is True):
                print(f"Scartato da AI: {a['titolo']} -> {ai.get('motivo')}")
                continue
            n_ai = num(ai.get("controller"))
            if n_ai:
                a["controller"] = max(a["controller"], int(n_ai))
            if (num(ai.get("voto")) or 0) < VOTO_MINIMO_AI:
                print(f"Voto basso: {a['titolo']} -> {ai.get('voto')}")
                continue

        # tetto finale in base ai controller (testo + foto)
        if a["prezzo"] > tetto_per(a["controller"]):
            print(f"Scartato: {a['titolo']} -> {a['prezzo']:.0f} € troppo per "
                  f"{a['controller']} controller (tetto {tetto_per(a['controller'])} €)")
            continue

        manda_telegram(messaggio(a, ai))
        inviati += 1

    salva_visti(visti)
    if primo_avvio:
        manda_telegram(f"✅ Agente PS5 attivo. Segnati {len(visti)} annunci già esistenti, "
                       "da ora ti scrivo solo per quelli nuovi e buoni.")
    print(f"Notifiche inviate: {inviati}")


if __name__ == "__main__":
    sys.exit(main())
