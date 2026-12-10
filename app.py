## Bronnen
# Flask-documentatie: https://flask.palletsprojects.com/ 20/11/2026
# kdg-json-server: https://kdg-json-server.vercel.app/ 20/11/2026
# Requests-documentatie: https://requests.readthedocs.io/ 20/11/2026
# Claude als hulpmiddel: https://claude.ai 20/11/2026
# Cursusmateriaal KdG (Canvas): JSON, Flask-templates 20/11/2026
# notion API-documentatie: voor het aanmaken van een database: https://developers.notion.com/ 06/12/2026
import json
import os
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

import notion_api
from notion_api import NotionFout

load_dotenv()

app = Flask(__name__)

DB_PAD = Path(__file__).parent / "db.json"  # bevat enkel nog de vakken
API_KEY = os.getenv("API_KEY")


# ---------------------------------------------------------------
# Vakken lezen (blijven in db.json)
# ---------------------------------------------------------------

def lees_db():
    with open(DB_PAD, "r", encoding="utf-8") as bestand:
        return json.load(bestand)


def zoek_vak(db, vak_id):
    for vak in db["vakken"]:
        if vak["id"] == vak_id:
            return vak
    return None


# ---------------------------------------------------------------
# Hulpfuncties
# ---------------------------------------------------------------

def fout(status, detail):
    return jsonify({"fout": status, "detail": detail}), status


def controleer_sleutel():
    sleutel = request.headers.get("X-API-Key")
    if not API_KEY or sleutel != API_KEY:
        return fout(401, "Ongeldige of ontbrekende X-API-Key")
    return None


def zoek_taak(taak_id):
    # Geeft de taak terug, of None als ze niet bestaat.
    # Een id dat geen geldig Notion-id is (validation_error) telt ook als 'bestaat niet'.
    try:
        return notion_api.lees_taak(taak_id)
    except NotionFout as probleem:
        if probleem.status == 404 or probleem.code == "validation_error":
            return None
        raise


def geef_deadline(taak):
    return taak["deadline"]


def voeg_info_toe(taak, vakken_per_id):
    vandaag = date.today().isoformat()
    vak = vakken_per_id.get(taak["vak_id"])
    taak["vak_naam"] = vak["naam"] if vak else "Onbekend vak"
    heeft_datum = taak["deadline"] != "onbekend"
    taak["te_laat"] = heeft_datum and taak["deadline"] < vandaag and not taak["klaar"]
    return taak


# ---------------------------------------------------------------
# Controle van de invoer (foutmelding als tekst, of None als alles klopt)
# ---------------------------------------------------------------

def controleer_titel(titel):
    if not isinstance(titel, str) or titel.strip() == "":
        return "titel is verplicht en mag niet leeg zijn"
    return None


def controleer_deadline(deadline):
    if not isinstance(deadline, str) or len(deadline) != 10:
        return "deadline moet de vorm JJJJ-MM-DD hebben"
    try:
        datetime.strptime(deadline, "%Y-%m-%d")
    except ValueError:
        return "deadline moet een geldige datum zijn in de vorm JJJJ-MM-DD"
    return None


def controleer_vak_id(db, vak_id):
    if not isinstance(vak_id, int) or isinstance(vak_id, bool):
        return "vak_id moet een getal zijn"
    if zoek_vak(db, vak_id) is None:
        return f"vak_id {vak_id} bestaat niet"
    return None


def controleer_klaar(klaar):
    if not isinstance(klaar, bool):
        return "klaar moet true of false zijn"
    return None


def controleer_canvas_id(canvas_id):
    if canvas_id is None:
        return None
    if not isinstance(canvas_id, int) or isinstance(canvas_id, bool):
        return "canvas_id moet een getal of null zijn"
    return None


# ---------------------------------------------------------------
# API-routes (GET is open, POST/PATCH/DELETE vragen de X-API-Key)
# ---------------------------------------------------------------

@app.route("/api/vakken", methods=["GET"])
def api_vakken():
    db = lees_db()
    return jsonify(db["vakken"]), 200


@app.route("/api/taken", methods=["GET"])
def api_taken():
    taken = notion_api.lees_taken()

    vak_id = request.args.get("vak_id")
    if vak_id is not None:
        if not vak_id.isdigit():
            return fout(400, "vak_id moet een getal zijn")
        taken = [taak for taak in taken if taak["vak_id"] == int(vak_id)]

    klaar = request.args.get("klaar")
    if klaar is not None:
        if klaar not in ("true", "false"):
            return fout(400, "klaar moet true of false zijn")
        gewenst = klaar == "true"
        taken = [taak for taak in taken if taak["klaar"] == gewenst]

    return jsonify(taken), 200


@app.route("/api/taken/<taak_id>", methods=["GET"])
def api_taak(taak_id):
    taak = zoek_taak(taak_id)
    if taak is None:
        return fout(404, f"Taak {taak_id} bestaat niet")
    return jsonify(taak), 200


@app.route("/api/taken", methods=["POST"])
def api_taak_toevoegen():
    geweigerd = controleer_sleutel()
    if geweigerd:
        return geweigerd

    gegevens = request.get_json(silent=True)
    if not isinstance(gegevens, dict):
        return fout(400, "Stuur een JSON-object mee als body")

    for veld in ("titel", "vak_id", "deadline"):
        if veld not in gegevens:
            return fout(400, f"{veld} ontbreekt")

    db = lees_db()
    klaar = gegevens.get("klaar", False)
    canvas_id = gegevens.get("canvas_id")

    probleem = (
        controleer_titel(gegevens["titel"])
        or controleer_deadline(gegevens["deadline"])
        or controleer_vak_id(db, gegevens["vak_id"])
        or controleer_klaar(klaar)
        or controleer_canvas_id(canvas_id)
    )
    if probleem:
        return fout(400, probleem)

    taak = notion_api.maak_taak({
        "titel": gegevens["titel"].strip(),
        "vak_id": gegevens["vak_id"],
        "deadline": gegevens["deadline"],
        "klaar": klaar,
        "canvas_id": canvas_id,
    })

    return jsonify(taak), 201


@app.route("/api/taken/<taak_id>", methods=["PATCH"])
def api_taak_wijzigen(taak_id):
    geweigerd = controleer_sleutel()
    if geweigerd:
        return geweigerd

    if zoek_taak(taak_id) is None:
        return fout(404, f"Taak {taak_id} bestaat niet")

    gegevens = request.get_json(silent=True)
    if not isinstance(gegevens, dict):
        return fout(400, "Stuur een JSON-object mee als body")

    te_wijzigen = [veld for veld in ("titel", "deadline", "klaar") if veld in gegevens]
    if not te_wijzigen:
        return fout(400, "Geef minstens één van deze velden mee: titel, deadline, klaar")

    if "titel" in gegevens:
        probleem = controleer_titel(gegevens["titel"])
        if probleem:
            return fout(400, probleem)
    if "deadline" in gegevens:
        probleem = controleer_deadline(gegevens["deadline"])
        if probleem:
            return fout(400, probleem)
    if "klaar" in gegevens:
        probleem = controleer_klaar(gegevens["klaar"])
        if probleem:
            return fout(400, probleem)

    wijzigingen = {}
    if "titel" in gegevens:
        wijzigingen["titel"] = gegevens["titel"].strip()
    if "deadline" in gegevens:
        wijzigingen["deadline"] = gegevens["deadline"]
    if "klaar" in gegevens:
        wijzigingen["klaar"] = gegevens["klaar"]

    taak = notion_api.wijzig_taak(taak_id, wijzigingen)
    return jsonify(taak), 200


@app.route("/api/taken/<taak_id>", methods=["DELETE"])
def api_taak_verwijderen(taak_id):
    geweigerd = controleer_sleutel()
    if geweigerd:
        return geweigerd

    taak = zoek_taak(taak_id)
    if taak is None:
        return fout(404, f"Taak {taak_id} bestaat niet")

    notion_api.verwijder_taak(taak_id)

    return jsonify({"detail": f"Taak {taak_id} verwijderd", "taak": taak}), 200


# ---------------------------------------------------------------
# Pagina's
# ---------------------------------------------------------------

@app.route("/")
def overzicht():
    db = lees_db()
    vakken_per_id = {vak["id"]: vak for vak in db["vakken"]}

    taken = notion_api.lees_taken()
    taken = [voeg_info_toe(taak, vakken_per_id) for taak in taken]
    taken.sort(key=geef_deadline)

    return render_template("index.html", taken=taken)


@app.route("/taken/<taak_id>")
def taak_detail(taak_id):
    taak = zoek_taak(taak_id)
    if taak is None:
        abort(404)

    db = lees_db()
    vak = zoek_vak(db, taak["vak_id"])
    if vak is None:
        vak = {"id": 0, "naam": "Onbekend vak", "docent": "onbekend"}

    taak = voeg_info_toe(taak, {vak["id"]: vak})

    return render_template("taak.html", taak=taak, vak=vak)


@app.route("/taken/<taak_id>/klaar", methods=["POST"])
def taak_afvinken(taak_id):
    # Gewone pagina-route: geen sleutel nodig, en het past enkel het vinkje aan
    if zoek_taak(taak_id) is None:
        abort(404)

    notion_api.wijzig_taak(taak_id, {"klaar": True})

    return redirect(url_for("taak_detail", taak_id=taak_id))


@app.route("/vakken/<int:vak_id>")
def vak_detail(vak_id):
    db = lees_db()
    vak = zoek_vak(db, vak_id)
    if vak is None:
        abort(404)

    taken = [taak for taak in notion_api.lees_taken() if taak["vak_id"] == vak_id]
    taken = [voeg_info_toe(taak, {vak["id"]: vak}) for taak in taken]
    taken.sort(key=geef_deadline)

    return render_template("vak.html", vak=vak, taken=taken)


# ---------------------------------------------------------------
# Foutpagina's: JSON voor /api, HTML voor de rest
# ---------------------------------------------------------------

@app.errorhandler(NotionFout)
def notion_fout(probleem):
    if request.path.startswith("/api"):
        return fout(502, f"Notion antwoordde {probleem.status}: {probleem.melding}")

    hint = None
    if probleem.code == "object_not_found":
        hint = ("Misschien heeft je integratie geen toegang tot de database. "
                "Open de database in Notion, klik op ... > Connections en voeg je integratie toe. "
                "Controleer ook of DATABASE_ID klopt.")
    elif probleem.status == 401:
        hint = "Je NOTION_TOKEN klopt niet. Controleer je .env en herstart de planner."

    return render_template(
        "fout.html", code=probleem.status, melding=probleem.melding, hint=hint
    ), probleem.status


@app.errorhandler(404)
def niet_gevonden(fout_object):
    if request.path.startswith("/api"):
        return fout(404, "Dit pad bestaat niet")
    return render_template(
        "fout.html", code=404, melding="Deze pagina, taak of dit vak bestaat niet.", hint=None
    ), 404


@app.errorhandler(405)
def methode_niet_toegestaan(fout_object):
    if request.path.startswith("/api"):
        return fout(405, "Deze methode is niet toegestaan voor dit pad")
    return render_template(
        "fout.html", code=405, melding="Je kan deze pagina niet op die manier gebruiken.", hint=None
    ), 405


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)