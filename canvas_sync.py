# Bronnen: Canvas API-documentatie, Python- en requests-documentatie,
# cursusmateriaal KdG (Canvas), hulp van Claude (AI).
import os
import sys
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

load_dotenv()

CANVAS_TOKEN = os.getenv("CANVAS_TOKEN")
API_KEY = os.getenv("API_KEY")

CANVAS_URL = "https://canvas.kdg.be/api/v1"
PLANNER_URL = "http://127.0.0.1:5000"


def stop(bericht):
    # Toont een nette melding en stopt het script (geen traceback)
    print(f"FOUT: {bericht}")
    sys.exit(1)


def planner_get(pad):
    try:
        respons = requests.get(f"{PLANNER_URL}{pad}", timeout=10)
    except requests.ConnectionError:
        stop("start eerst je planner (python app.py)")
    if respons.status_code != 200:
        stop(f"je planner antwoordde {respons.status_code} op GET {pad}")
    return respons.json()


def planner_post(taak):
    try:
        return requests.post(
            f"{PLANNER_URL}/api/taken",
            json=taak,
            headers={"X-API-Key": API_KEY},
            timeout=10,
        )
    except requests.ConnectionError:
        stop("start eerst je planner (python app.py)")


def haal_opdrachten(vak):
    # Geeft de opdrachten van één cursus terug, of None als die cursus overgeslagen wordt
    try:
        respons = requests.get(
            f"{CANVAS_URL}/courses/{vak['canvas_id']}/assignments",
            headers={"Authorization": f"Bearer {CANVAS_TOKEN}"},
            params={"per_page": 100},
            timeout=10,
        )
    except requests.ConnectionError:
        stop("geen verbinding met Canvas, controleer je internet")

    if respons.status_code == 401 and "Invalid access token" in respons.text:
        stop("je CANVAS_TOKEN klopt niet of is verlopen, maak een nieuw token aan in Canvas")

    if respons.status_code in (401, 403):
        print(f"  Overgeslagen: geen toegang tot deze cursus ({respons.status_code})")
        return None

    if respons.status_code != 200:
        print(f"  Overgeslagen: Canvas antwoordde {respons.status_code}")
        return None

    return respons.json()


def naar_lokaal_moment(due_at):
    # Canvas geeft UTC, bv. "2026-11-27T22:59:00Z". We zetten het om naar jouw tijdzone.
    moment = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
    return moment.astimezone()


def main():
    if not CANVAS_TOKEN or not API_KEY:
        stop("CANVAS_TOKEN of API_KEY ontbreekt in je .env")

    vakken = planner_get("/api/vakken")
    bestaande_taken = planner_get("/api/taken")

    # Alle Canvas-id's die al in je planner staan
    bekende_ids = set()
    for taak in bestaande_taken:
        if taak.get("canvas_id") is not None:
            bekende_ids.add(taak["canvas_id"])

    nu = datetime.now(timezone.utc)
    nieuw = 0

    for vak in vakken:
        if vak.get("canvas_id") is None:
            continue

        print(f"Vak: {vak['naam']}")
        opdrachten = haal_opdrachten(vak)
        if opdrachten is None:
            continue

        for opdracht in opdrachten:
            # Enkel opdrachten met een deadline in de toekomst
            if not opdracht.get("due_at"):
                continue
            moment = naar_lokaal_moment(opdracht["due_at"])
            if moment <= nu:
                continue

            # Al in je planner? Dan niet opnieuw toevoegen
            if opdracht["id"] in bekende_ids:
                continue

            taak = {
                "titel": opdracht["name"],
                "deadline": moment.date().isoformat(),
                "vak_id": vak["id"],
                "canvas_id": opdracht["id"],
            }
            respons = planner_post(taak)

            if respons.status_code == 201:
                nieuw += 1
                bekende_ids.add(opdracht["id"])
                print(f"  + {opdracht['name']} ({taak['deadline']})")
            elif respons.status_code == 401:
                stop("API_KEY klopt niet")
            elif respons.status_code == 400:
                detail = respons.json().get("detail", "onbekende fout")
                print(f"  Overgeslagen: {opdracht['name']} -> 400: {detail}")
            else:
                print(f"  Overgeslagen: {opdracht['name']} -> planner antwoordde {respons.status_code}")

    print(f"\nKlaar: {nieuw} nieuwe taken toegevoegd.")


main()