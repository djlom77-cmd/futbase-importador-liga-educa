import os
import hmac
import re
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)
ALLOWED_HOSTS = {"www.educationleague.es", "educationleague.es"}
USER_AGENT = "Mozilla/5.0 (compatible; FutbaseImporter/1.0)"
TIMEOUT = (10, 35)


def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def validate_league_url(url):
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("La URL debe pertenecer a www.educationleague.es.")
    return parsed


def fetch_league_page(url):
    parsed = validate_league_url(url)
    response = requests.get(
        url, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT},
        allow_redirects=False
    )
    if response.is_redirect:
        target = requests.compat.urljoin(url, response.headers.get("Location", ""))
        target_parsed = urlparse(target)
        if target_parsed.hostname not in ALLOWED_HOSTS:
            raise ValueError("Liga Educa ha redirigido a un dominio no permitido.")
        response = requests.get(
            target, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT},
            allow_redirects=False
        )
    response.raise_for_status()
    return parsed, BeautifulSoup(response.text, "html.parser")


def extract_competition(url, soup):
    params = parse_qs(urlparse(url).query)
    ids = {key: values[0] for key, values in params.items() if values}
    lines = [clean_text(x) for x in soup.get_text("\\n").splitlines()]
    lines = [x for x in lines if x]
    heading = soup.find(["h1", "h2"])

    teams, anchor_lines, seen = [], [], set()
    for link in soup.find_all("a", href=True):
        href = link.get("href", "")
        if not re.search(r"(?:id_tea_sea|id_clu)=", href):
            continue
        name = clean_text(link.get_text(" ", strip=True))
        if not name:
            continue
        profile_url = requests.compat.urljoin(url, href)
        image = link.find("img")
        crest_url = ""
        if image:
            crest_url = image.get("data-src") or image.get("src") or ""
            if crest_url:
                crest_url = requests.compat.urljoin(url, crest_url)
        if name.casefold() not in seen:
            seen.add(name.casefold())
            teams.append({"name": name, "profile_url": profile_url, "crest_url": crest_url})
        try:
            line_index = lines.index(name)
        except ValueError:
            continue
        anchor_lines.append((line_index, name, profile_url))

    # Evita emparejar enlaces repetidos del mismo equipo por orden de aparición.
    round_positions = []
    for index, line in enumerate(lines):
        match = re.search(r"Jornada\s+(\d+)\s*\(([^)]+)\)", line, re.I)
        if match:
            round_positions.append((index, int(match.group(1)), match.group(2)))

    rounds = []
    for pos, (start, number, date_label) in enumerate(round_positions):
        end = round_positions[pos + 1][0] if pos + 1 < len(round_positions) else len(lines)
        anchors = [a for a in anchor_lines if start < a[0] < end]
        matches = []
        for i in range(0, len(anchors) - 1, 2):
            home, away = anchors[i], anchors[i + 1]
            before = " ".join(lines[max(start, home[0] - 4):home[0]])
            between = " ".join(lines[home[0] + 1:away[0]])
            tm = re.search(r"\b(\d{1,2}:\d{2})\b", before)
            day = re.search(r"\b(Lun|Mar|Mié|Mie|Jue|Vie|Sáb|Sab|Dom)\s+\d{1,2}\b", before, re.I)
            score = re.search(r"\b(\d{1,2})\s*[-:]\s*(\d{1,2})\b", between)
            status = re.search(r"\b(Finalizado|Suspendido|Aplazado|En juego|En directo|Por jugar)\b", before, re.I)
            matches.append({
                "home": home[1], "away": away[1],
                "home_url": home[2], "away_url": away[2],
                "day_label": day.group(0) if day else "",
                "time": tm.group(1) if tm else "",
                "score": f"{score.group(1)} - {score.group(2)}" if score else "",
                "status": status.group(1) if status else "",
                "date": date_label
            })
        section = lines[start:end]
        resting = ""
        for j, line in enumerate(section):
            if line.lower().startswith("descansa:"):
                resting = line.split(":", 1)[1].strip()
                if not resting and j + 1 < len(section):
                    resting = section[j + 1]
                break
        rounds.append({"number": number, "date": date_label, "matches": matches, "resting_team": resting})

    return {
        "source": "liga_educa",
        "title": soup.title.get_text(" ", strip=True) if soup.title else "Liga Educa",
        "heading": clean_text(heading.get_text(" ", strip=True)) if heading else "",
        "params": ids,
        "teams": teams,
        "rounds": rounds,
        "team_count": len(teams),
        "round_count": len(rounds),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def inspect_league(url):
    _, soup = fetch_league_page(url)
    return extract_competition(url, soup)


def perform_sync():
    """Fetch Liga Educa and forward only competition data to Futbase's private API."""
    league_url = os.getenv("FUTBASE_LEAGUE_URL", "").strip()
    sync_url = os.getenv("FUTBASE_SYNC_URL", "").strip()
    token = os.getenv("FUTBASE_SYNC_TOKEN", "").strip()
    if not league_url:
        raise RuntimeError("Falta configurar FUTBASE_LEAGUE_URL en Render.")
    if not sync_url:
        raise RuntimeError("Falta configurar FUTBASE_SYNC_URL: endpoint receptor de Futbase.")
    if not token:
        raise RuntimeError("Falta configurar FUTBASE_SYNC_TOKEN en ambos servidores.")
    data = inspect_league(league_url)
    payload = {
        "source": "liga_educa",
        "competition_params": data["params"],
        "teams": data["teams"],
        "rounds": data["rounds"],
        "fetched_at": data["fetched_at"],
    }
    response = requests.post(
        sync_url, json=payload, timeout=TIMEOUT,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    )
    response.raise_for_status()
    try:
        receiver = response.json()
    except ValueError:
        receiver = {"response": response.text[:500]}
    return {
        "ok": True, "fetched_at": data["fetched_at"],
        "teams": data["team_count"], "rounds": data["round_count"],
        "matches": sum(len(r["matches"]) for r in data["rounds"]),
        "receiver": receiver
    }


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "futbase-liga-educa-connector"})


@app.post("/api/inspect")
def api_inspect():
    body = request.get_json(silent=True) or {}
    try:
        return jsonify({"ok": True, "data": inspect_league(body.get("url", ""))})
    except requests.Timeout:
        return jsonify({"ok": False, "error": "Liga Educa ha tardado demasiado en responder."}), 504
    except requests.RequestException:
        app.logger.exception("Error consultando Liga Educa")
        return jsonify({"ok": False, "error": "No se pudo consultar Liga Educa."}), 502
    except Exception as error:
        return jsonify({"ok": False, "error": str(error)}), 400


@app.post("/api/cron-sync")
def cron_sync():
    # Render Cron Job debe enviar: X-Cron-Secret: <CRON_SECRET>
    expected = os.getenv("CRON_SECRET", "")
    supplied = request.headers.get("X-Cron-Secret", "")
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        return jsonify({"ok": False, "error": "No autorizado."}), 401
    try:
        return jsonify(perform_sync())
    except requests.Timeout:
        app.logger.exception("Timeout durante sincronización automática")
        return jsonify({"ok": False, "error": "Timeout durante la sincronización."}), 504
    except requests.RequestException:
        app.logger.exception("Fallo al enviar datos a Futbase")
        return jsonify({"ok": False, "error": "No se pudo completar la sincronización con Futbase."}), 502
    except Exception as error:
        app.logger.exception("Fallo durante sincronización automática")
        return jsonify({"ok": False, "error": str(error)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
