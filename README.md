# Agente PS5 – setup in 15 minuti

Ogni 7 minuti controlla Vinted e Subito, scarta Digital, accessori, truffe e annunci troppo cari,
e ti scrive su Telegram solo quando trova qualcosa di buono. Tutto gratis.

## 1. Crea il bot Telegram (3 min)
1. Su Telegram apri **@BotFather** e scrivi `/newbot`.
2. Scegli un nome (es. "Agente PS5") e uno username che finisce in `bot`.
3. BotFather ti dà un **token** tipo `123456:ABC...`. Copialo.
4. Apri il tuo nuovo bot e scrivigli "ciao".
5. Apri nel browser `https://api.telegram.org/botIL_TUO_TOKEN/getUpdates`
   e cerca `"chat":{"id":123456789` → quel numero è il tuo **chat id**.

## 2. (Facoltativo) Chiave AI gratuita di Google Gemini (2 min)
1. Vai su **aistudio.google.com**, accedi con Google e premi "Get API key".
2. Copia la chiave. Senza chiave l'agente funziona lo stesso, ma usa solo le regole (niente voto AI).

## 3. Metti il progetto su GitHub (5 min)
1. Crea un account su github.com se non ce l'hai.
2. Nuovo repository → nome `agente-ps5` → **Public** (così i minuti di GitHub Actions sono illimitati;
   le chiavi restano segrete comunque).
3. "Add file" → "Upload files" → carica `agent.py` e `README.md`.
4. Per il workflow (la cartella `.github` non si carica bene dal telefono):
   "Add file" → **"Create new file"** → come nome scrivi esattamente `.github/workflows/agente.yml`
   → incolla dentro il contenuto del file `agente.yml` → "Commit changes".

## 4. Inserisci le chiavi segrete
Nel repository: **Settings → Secrets and variables → Actions → New repository secret**:
- `TELEGRAM_TOKEN` = token di BotFather
- `TELEGRAM_CHAT_ID` = facoltativo: se manca, il bot lo trova da solo dal tuo /start
- `GEMINI_API_KEY` = chiave Gemini (facoltativa)

## 5. Accendilo
1. Tab **Actions** → se chiede, abilita i workflow.
2. Apri "Agente PS5" → **Run workflow**.
3. Al primo giro ti arriva "✅ Agente PS5 attivo": da lì in poi ti scrive solo per annunci nuovi.

## Cambiare i criteri
In cima a `agent.py`: ricerche, tetti di prezzo (`TETTI_PREZZO`), parole escluse, regioni di Subito.

## Se non arriva niente
- Tab Actions → apri l'ultimo giro → guarda il log.
- Se vedi "Vinted ha risposto 403", Vinted sta bloccando i server di GitHub: succede, è il limite dello scraping.
  Subito continua a funzionare; per Vinted si può far girare lo script dal tuo PC.
- Nota: cercare annunci in automatico va contro le regole di Vinted e Subito. Tienilo a uso personale e
  non abbassare l'intervallo sotto i 7 minuti: più spesso aumenta il rischio di blocchi.

## Spegnerlo
Tab Actions → "Agente PS5" → menu "..." → **Disable workflow**.

## Filtro "solo dentro Vinted"
Su Vinted l'agente legge anche la **descrizione completa** e scarta ogni annuncio che parla di
bonifico, IBAN, PayPal, Postepay, WhatsApp, Telegram, Instagram, numeri di telefono, email,
"non comprare / scrivimi prima", link esterni o Mondial Relay. La lista è `FUORI_PIATTAFORMA`
in cima ad `agent.py`. Con la chiave Gemini l'AI fa un secondo controllo e becca anche i trucchi
tipo "w4tsapp" o i numeri scritti a parole. Su Subito questo filtro è spento, perché lì si tratta
di persona.

## Continuarlo con Claude Code
1. Metti la cartella `ps5-agente` sul PC e aprila nel terminale con `claude`.
2. Chiedigli: "esegui python agent.py e dimmi se Vinted e Subito rispondono".
   Da lì può provarlo dal vivo e sistemare quello che non va.

## Tetti di prezzo e controller
Il tetto è sul **prezzo dell'annuncio** (senza commissione e spedizione), in base ai controller inclusi:
1 controller → 300 €, 2 → 330 €, 3 o più → 340 €. Li cambi in `TETTI_PREZZO`.
I controller li conta dal testo ("2 controller", "due joystick", "controller extra"...) e, se hai
messo la chiave Gemini, anche **guardando le foto**: l'AI conta i DualSense, controlla se la
console ha il lettore disco e segnala foto prese da internet. Senza chiave, conta solo dal testo.
