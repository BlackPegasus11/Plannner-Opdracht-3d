import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()

NOTION_TOKEN = os.getenv("NOTION_TOKEN")
DATABASE_ID = os.getenv("DATABASE_ID")

NOTION_URL = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"

# Veld om een pagina naar de prullenbak te sturen.
# Geeft Notion hier een 400 op, zet het dan op "archived".
TRASH_VELD = "in_trash"


class NotionFout(Exception):
    # Een fout van Notion, met statuscode, leesbare melding en foutcode
    def __init__(self, status, melding, code=None):
        super().__init__(melding)
        self.status = status
        self.melding = melding
        self.code = code


def notion_aanvraag(methode, pad, body=None):
    # Doet één aanroep naar Notion. Geeft de JSON terug als het 200 is,
    # anders wordt er een NotionFout opgegooid.
    if not NOTION_TOKEN or not DATABASE_ID:
        raise NotionFout(500, "NOTION_TOKEN of DATABASE_ID ontbreekt in je .env", "config")

    headers = {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_VERSION,
    }

    for poging in range(2):
        try:
            respons = requests.request(
                methode, f"{NOTION_URL}{pad}", headers=headers, json=body, timeout=10
            )
        except requests.RequestException:
            raise NotionFout(502, "Notion is niet bereikbaar, controleer je internet", "geen_verbinding")

        # Te veel aanvragen: even wachten en één keer opnieuw proberen
        if respons.status_code == 429 and poging == 0:
            time.sleep(float(respons.headers.get("Retry-After", 1)))
            continue
        break

    if respons.status_code != 200:
        try:
            fout = respons.json()
        except ValueError:
            fout = {}
        raise NotionFout(
            respons.status_code,
            fout.get("message", "Onbekende fout van Notion"),
            fout.get("code"),
        )

    return respons.json()


def pagina_naar_taak(pagina):
    # Zet een Notion-rij om naar dezelfde dictionary als vroeger in db.json.
    # Met .get() en standaardwaarden: een lege cel geeft nooit een KeyError.
    eigenschappen = pagina.get("properties", {})

    # Titel: lijst met stukjes tekst, we plakken ze aan elkaar
    titel = ""
    for stuk in eigenschappen.get("Titel", {}).get("title", []):
        titel += stuk.get("plain_text", "")
    titel = titel.strip()
    if titel == "":
        titel = "onbekend"

    # Deadline: kan leeg zijn, of een datum met uur erbij ("2026-12-10T10:00...")
    deadline = "onbekend"
    datum = eigenschappen.get("Deadline", {}).get("date")
    if datum and datum.get("start"):
        deadline = datum["start"][:10]

    vak_id = eigenschappen.get("Vak-id", {}).get("number")
    if vak_id is not None:
        vak_id = int(vak_id)

    canvas_id = eigenschappen.get("Canvas-id", {}).get("number")
    if canvas_id is not None:
        canvas_id = int(canvas_id)

    klaar = bool(eigenschappen.get("Klaar", {}).get("checkbox", False))

    return {
        "id": pagina["id"],  # nu een tekst: het id van de Notion-pagina
        "titel": titel,
        "vak_id": vak_id,
        "deadline": deadline,
        "klaar": klaar,
        "canvas_id": canvas_id,
    }


def maak_eigenschappen(velden):
    # Zet enkel de meegegeven velden om naar het formaat van Notion.
    # Zo wijzig je bij een PATCH echt enkel wat je wil wijzigen.
    eigenschappen = {}
    if "titel" in velden:
        eigenschappen["Titel"] = {"title": [{"text": {"content": velden["titel"]}}]}
    if "vak_id" in velden:
        eigenschappen["Vak-id"] = {"number": velden["vak_id"]}
    if "deadline" in velden:
        eigenschappen["Deadline"] = {"date": {"start": velden["deadline"]}}
    if "klaar" in velden:
        eigenschappen["Klaar"] = {"checkbox": velden["klaar"]}
    if "canvas_id" in velden:
        eigenschappen["Canvas-id"] = {"number": velden["canvas_id"]}
    return eigenschappen


# ---------------------------------------------------------------
# De functies die je planner gebruikt
# ---------------------------------------------------------------

def lees_taken():
    # Alle taken uit de database (Notion geeft er maximaal 100 per keer)
    taken = []
    body = {"page_size": 100}
    while True:
        antwoord = notion_aanvraag("POST", f"/databases/{DATABASE_ID}/query", body)
        for pagina in antwoord["results"]:
            taken.append(pagina_naar_taak(pagina))
        if not antwoord.get("has_more"):
            break
        body["start_cursor"] = antwoord["next_cursor"]
    return taken


def lees_taak(taak_id):
    pagina = notion_aanvraag("GET", f"/pages/{taak_id}")
    # Een pagina in de prullenbak behandelen we als niet bestaand
    if pagina.get("archived") or pagina.get("in_trash"):
        raise NotionFout(404, "Deze taak bestaat niet (meer)", "object_not_found")
    return pagina_naar_taak(pagina)


def maak_taak(velden):
    body = {
        "parent": {"database_id": DATABASE_ID},
        "properties": maak_eigenschappen(velden),
    }
    pagina = notion_aanvraag("POST", "/pages", body)
    return pagina_naar_taak(pagina)


def wijzig_taak(taak_id, velden):
    body = {"properties": maak_eigenschappen(velden)}
    pagina = notion_aanvraag("PATCH", f"/pages/{taak_id}", body)
    return pagina_naar_taak(pagina)


def verwijder_taak(taak_id):
    # Notion verwijdert niet echt: de pagina gaat naar de prullenbak
    notion_aanvraag("PATCH", f"/pages/{taak_id}", {TRASH_VELD: True})