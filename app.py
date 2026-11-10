from flask import Flask, render_template, request, jsonify
from urllib.parse import urlparse, parse_qs
from datetime import datetime
import re
import requests
from bs4 import BeautifulSoup

app = Flask(__name__)
ALLOWED_HOSTS = {"www.educationleague.es", "educationleague.es"}
USER_AGENT = "Mozilla/5.0 (compatible; FutbaseImporter/0.2)"


def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def fetch_league_page(url):
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("Introduce una URL válida de www.educationleague.es.")

    # No seguir redirecciones a otros dominios.
    response = requests.get(
        url, timeout=30, headers={"User-Agent": USER_AGENT}, allow_redirects=False
    )
    if response.is_redirect:
        destination = urlparse(response.headers.get("Location", ""))
        if destination.hostname not in ALLOWED_HOSTS:
            raise ValueError("Liga Educa ha redirigido a un dominio no permitido.")
        response = requests.get(
            requests.compat.urljoin(url, response.headers["Location"]),
            timeout=30, headers={"User-Agent": USER_AGENT}, allow_redirects=False
        )
    response.raise_for_status()
    return parsed, BeautifulSoup(response.text, "html.parser")


def extract_competition(url, soup):
    params = parse_qs(urlparse(url).query)
    ids = {key: values[0] for key, values in params.items() if values}

    lines = [clean_text(line) for line in soup.get_text("\n").splitlines()]
    lines = [line for line in lines if line]
    heading = soup.find(["h1", "h2"])

    # Los enlaces de equipo de Liga Educa incluyen id_tea_sea o id_clu.
    team_links = []
    seen = set()
    for link in soup.find_all("a", href=True):
        name = clean_text(link.get_text(" ", strip=True))
        href = link.get("href", "")
        if not name or not re.search(r"(?:id_tea_sea|id_clu)=", href):
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        team_links.append({
            "name": name,
            "profile_url": requests.compat.urljoin(url, href)
        })

    # Construimos un índice de las líneas que corresponden a enlaces de equipo.
    anchor_lines = []
    cursor = 0
    for link in soup.find_all("a", href=True):
        href = link.get("href", "")
        name = clean_text(link.get_text(" ", strip=True))
        if not name or not re.search(r"(?:id_tea_sea|id_clu)=", href):
            continue
        try:
            line_index = lines.index(name, cursor)
        except ValueError:
            try:
                line_index = lines.index(name)
            except ValueError:
                continue
        anchor_lines.append((line_index, name, requests.compat.urljoin(url, href)))
        cursor = line_index + 1

    round_positions = []
    for index, line in enumerate(lines):
        match = re.search(r"Jornada\s+(\d+)\s*\(([^)]+)\)", line, re.I)
        if match:
            round_positions.append((index, int(match.group(1)), match.group(2)))

    rounds = []
    for pos, (start, number, date_label) in enumerate(round_positions):
        end = round_positions[pos + 1][0] if pos + 1 < len(round_positions) else len(lines)
        current_anchors = [
            item for item in anchor_lines if start < item[0] < end
        ]
        matches = []
        # En el calendario de Liga Educa, los equipos de cada encuentro aparecen
        # como dos enlaces consecutivos. El texto entre ellos contiene hora/estado/resultado.
        for pair_index in range(0, len(current_anchors) - 1, 2):
            first = current_anchors[pair_index]
            second = current_anchors[pair_index + 1]

            # En la página real, día/hora/estado aparecen justo ANTES
            # del enlace del equipo local; el marcador queda entre ambos equipos.
            before_home = " ".join(lines[max(start, first[0] - 3):first[0]])
            between = " ".join(lines[first[0] + 1:second[0]])

            time_match = re.search(r"\b(\d{1,2}:\d{2})\b", before_home)
            day_match = re.search(
                r"\b(Lun|Mar|Mié|Mie|Jue|Vie|Sáb|Sab|Dom)\s+\d{1,2}\b",
                before_home, re.I
            )
            score_match = re.search(r"\b(\d{1,2})\s*-\s*(\d{1,2})\b", between)
            status_match = re.search(
                r"\b(Finalizado|Suspendido|Aplazado|En juego|En directo|Por jugar)\b",
                before_home, re.I
            )

            matches.append({
                "home": first[1],
                "away": second[1],
                "home_url": first[2],
                "away_url": second[2],
                "day_label": day_match.group(0) if day_match else "",
                "time": time_match.group(1) if time_match else "",
                "score": (
                    f"{score_match.group(1)} - {score_match.group(2)}"
                    if score_match else ""
                ),
                "status": status_match.group(1) if status_match else "",
                "date": date_label
            })

        # Detecta el equipo que descansa, si la página lo publica.
        section_lines = lines[start:end]
        resting = ""
        for line_index, line in enumerate(section_lines):
            if line.lower().startswith("descansa:"):
                resting = line.split(":", 1)[1].strip()
                if not resting and line_index + 1 < len(section_lines):
                    resting = section_lines[line_index + 1]
                break

        rounds.append({
            "number": number,
            "date": date_label,
            "matches": matches,
            "resting_team": resting
        })

    title = soup.title.get_text(" ", strip=True) if soup.title else "Liga Educa"
    return {
        "title": title,
        "heading": clean_text(heading.get_text(" ", strip=True)) if heading else "",
        "params": ids,
        "teams": team_links,
        "rounds": rounds,
        "team_count": len(team_links),
        "round_count": len(rounds),
        "fetched_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "note": (
            "Datos leídos de la página pública de Liga Educa. "
            "Comprueba los encuentros y resultados antes de incorporarlos a Futbase."
        )
    }


def inspect_league(url):
    parsed, soup = fetch_league_page(url)
    return extract_competition(url, soup)


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "futbase-liga-educa-connector"})


@app.post("/api/inspect")
def api_inspect():
    data = request.get_json(silent=True) or {}
    try:
        result = inspect_league(data.get("url", ""))
        return jsonify({"ok": True, "data": result})
    except requests.Timeout:
        return jsonify({"ok": False, "error": "Liga Educa ha tardado demasiado en responder. Inténtalo de nuevo."}), 504
    except requests.RequestException as error:
        return jsonify({"ok": False, "error": f"No se pudo consultar Liga Educa: {error}"}), 502
    except Exception as error:
        return jsonify({"ok": False, "error": str(error)}), 400


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
