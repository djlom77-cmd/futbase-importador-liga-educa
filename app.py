from flask import Flask, render_template, request, jsonify
from urllib.parse import urlparse, parse_qs
import requests, re
from bs4 import BeautifulSoup

app = Flask(__name__)
ALLOWED_HOSTS = {"www.educationleague.es", "educationleague.es"}

def inspect_league(url):
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("Introduce una URL válida de www.educationleague.es.")
    response = requests.get(url, timeout=25, headers={"User-Agent": "Mozilla/5.0 (compatible; FutbaseImporter/0.1)"})
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    params = parse_qs(parsed.query)
    ids = {key: values[0] for key, values in params.items() if values}
    teams, seen = [], set()
    for link in soup.find_all("a", href=True):
        name = link.get_text(" ", strip=True)
        href = link["href"]
        if not name or not ("id_tea_sea=" in href or "id_clu=" in href):
            continue
        key = re.sub(r"\s+", " ", name).casefold()
        if key not in seen:
            seen.add(key)
            teams.append({"name": name, "profile_url": requests.compat.urljoin(url, href)})
    lines = [line.strip() for line in soup.get_text("\n").splitlines() if line.strip()]
    rounds = []
    for line in lines:
        match = re.search(r"Jornada\s+(\d+)\s*\(([^)]+)\)", line, re.I)
        if match:
            rounds.append({"number": int(match.group(1)), "date": match.group(2)})
    heading = soup.find(["h1", "h2"])
    return {
        "title": soup.title.get_text(" ", strip=True) if soup.title else "Liga Educa",
        "heading": heading.get_text(" ", strip=True) if heading else "",
        "params": ids, "teams": teams, "rounds": rounds,
        "team_count": len(teams), "round_count": len(rounds),
        "note": "Lectura inicial de la página. La extracción de partidos, resultados y escudos debe validarse antes de utilizarla en producción."
    }

@app.get("/")
def home():
    return render_template("index.html")

@app.post("/api/inspect")
def api_inspect():
    data = request.get_json(silent=True) or {}
    try:
        return jsonify({"ok": True, "data": inspect_league(data.get("url", ""))})
    except Exception as error:
        return jsonify({"ok": False, "error": str(error)}), 400

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
