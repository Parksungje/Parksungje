import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUTPUT = ROOT / "assets" / "stats"
API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")

FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Apple SD Gothic Neo', 'Malgun Gothic', Helvetica, Arial, sans-serif"
BACKGROUND = "#0D1117"
BORDER = "#30363D"
TITLE = "#FFFFFF"
TEXT = "#B0B0B0"
MUTED = "#8B949E"
ACCENT = "#58A6FF"
OTHER = "#6E7681"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
LANGUAGE_COLORS = {
    "C#": "#178600",
    "C++": "#f34b7d",
    "C": "#555555",
    "Python": "#3572A5",
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "ShaderLab": "#222c37",
    "HLSL": "#aace60",
    "GLSL": "#5686a5",
    "Shell": "#89e051",
    "Batchfile": "#C1F12E",
    "PowerShell": "#012456",
    "Dockerfile": "#384d54",
    "Java": "#b07219",
    "Kotlin": "#A97BFF",
    "Objective-C": "#438eff",
    "Objective-C++": "#6866fb",
    "Lua": "#000080",
    "Go": "#00ADD8",
    "Rust": "#dea584",
    "CMake": "#DA3434",
    "Makefile": "#427819",
    "Smalltalk": "#596706",
    "Mathematica": "#dd1100",
    "Jupyter Notebook": "#DA5B0B",
}


class GitHub:
    def __init__(self, token):
        self.token = token

    def request(self, path, params=None):
        url = path if path.startswith("http") else API + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "profile-stats",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            return json.load(response), response.headers.get("Link", "")

    def pages(self, path, params):
        data, link = self.request(path, {**params, "per_page": 100})
        items = list(data)
        while True:
            following = self.link(link, "next")
            if not following:
                return items
            data, link = self.request(following)
            items.extend(data)

    def count(self, path, params):
        try:
            data, link = self.request(path, {**params, "per_page": 1})
        except urllib.error.HTTPError as error:
            if error.code in (404, 409):
                return 0
            raise
        last = self.link(link, "last")
        if last:
            return int(urllib.parse.parse_qs(urllib.parse.urlparse(last).query)["page"][0])
        return len(data)

    @staticmethod
    def link(header, relation):
        for part in header.split(","):
            match = re.search(r'<([^>]+)>;\s*rel="([^"]+)"', part)
            if match and match.group(2) == relation:
                return match.group(1)
        return None


def safe(action, fallback):
    try:
        return action()
    except (urllib.error.URLError, KeyError, ValueError, TypeError) as error:
        print(f"warning: {error}", file=sys.stderr)
        return fallback


def collect(config):
    user = config["user"]
    personal = os.environ.get("STATS_TOKEN", "").strip()
    github = GitHub(personal or os.environ.get("GITHUB_TOKEN", "").strip())
    if personal:
        listed = github.pages("/user/repos", {"affiliation": "owner", "visibility": "all", "sort": "pushed"})
    else:
        listed = github.pages(f"/users/{user}/repos", {"type": "owner", "sort": "pushed"})
    featured = {entry["repo"].lower() for entry in config.get("featured", [])}
    repos = []
    languages = {}
    for item in listed:
        if item.get("fork") or item["owner"]["login"].lower() != user.lower() or item["name"].lower() == user.lower():
            continue
        full = item["full_name"]
        for name, size in safe(lambda: github.request(f"/repos/{full}/languages")[0], {}).items():
            languages[name] = languages.get(name, 0) + size
        repos.append({
            "name": item["name"],
            "description": item.get("description") or "",
            "language": item.get("language"),
            "stars": item.get("stargazers_count", 0),
            "forks": item.get("forks_count", 0),
            "pushed": item.get("pushed_at"),
            "mine": safe(lambda: github.count(f"/repos/{full}/commits", {"author": user}), None),
            "commits": safe(lambda: github.count(f"/repos/{full}/commits", {}), None) if item["name"].lower() in featured else None,
        })
    since = (datetime.now(timezone.utc) - timedelta(days=365)).date().isoformat()
    year = safe(lambda: github.request("/search/commits", {"q": f"author:{user} author-date:>={since}", "per_page": 1})[0]["total_count"], None)
    return {"user": user, "private": bool(personal), "repos": repos, "languages": languages, "year": year}


def measure(value, size):
    total = 0.0
    for character in value:
        if ord(character) >= 0x1100:
            total += 1.0
        elif character in "ijlI.,:;'|!·":
            total += 0.3
        elif character in "mwMW@%":
            total += 0.86
        elif character == " ":
            total += 0.3
        elif character.isupper() or character.isdigit():
            total += 0.64
        else:
            total += 0.54
    return total * size


def clip(value, size, limit):
    if measure(value, size) <= limit:
        return value
    while value and measure(value + "…", size) > limit:
        value = value[:-1]
    return value.rstrip() + "…"


def wrap(value, size, limit, lines):
    rows = []
    current = ""
    for word in value.split():
        candidate = f"{current} {word}".strip()
        if not current or measure(candidate, size) <= limit:
            current = candidate
        else:
            rows.append(current)
            current = word
    if current:
        rows.append(current)
    if len(rows) > lines:
        rows = rows[:lines - 1] + [" ".join(rows[lines - 1:])]
    return [clip(row, size, limit) for row in rows]


def number(value):
    if value is None:
        return "–"
    if value >= 10000:
        return f"{value / 1000:.1f}k".replace(".0k", "k")
    return f"{value:,}"


def month(stamp):
    if not stamp:
        return "–"
    when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return f"{MONTHS[when.month - 1]} {when.year}"


def language_color(name):
    color = LANGUAGE_COLORS.get(name)
    if not color:
        return f"hsl({sum(map(ord, name)) % 360}, 55%, 62%)"
    red, green, blue = (int(color[index:index + 2], 16) for index in (1, 3, 5))
    if 0.2126 * red + 0.7152 * green + 0.0722 * blue >= 70:
        return color
    lift = lambda channel: int(channel + (255 - channel) * 0.45)
    return f"#{lift(red):02x}{lift(green):02x}{lift(blue):02x}"


def text(x, y, value, size, color, weight=400, anchor="start"):
    return (f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" font-weight="{weight}" fill="{color}" '
            f'text-anchor="{anchor}">{escape(value)}</text>')


def dot(x, y, color, radius=5):
    return f'<circle cx="{x:g}" cy="{y:g}" r="{radius:g}" fill="{color}"/>'


def star(x, y, color):
    points = []
    for index in range(10):
        radius = 6 if index % 2 == 0 else 2.6
        angle = math.radians(-90 + index * 36)
        points.append(f"{x + radius * math.cos(angle):.2f},{y + radius * math.sin(angle):.2f}")
    return f'<polygon points="{" ".join(points)}" fill="{color}"/>'


def fork(x, y, color):
    return (f'<g fill="none" stroke="{color}" stroke-width="1.4" stroke-linecap="round">'
            f'<circle cx="{x - 3.5:g}" cy="{y - 4:g}" r="1.7"/><circle cx="{x + 3.5:g}" cy="{y - 4:g}" r="1.7"/>'
            f'<circle cx="{x:g}" cy="{y + 4.5:g}" r="1.7"/>'
            f'<path d="M{x - 3.5:g} {y - 2.3:g}v1.1c0 1.7 1.2 2.4 3.5 2.4s3.5-.7 3.5-2.4v-1.1M{x:g} {y + 1.2:g}v1.6"/></g>')


def commit(x, y, color):
    return (f'<g fill="none" stroke="{color}" stroke-width="1.4" stroke-linecap="round">'
            f'<circle cx="{x:g}" cy="{y:g}" r="3"/><path d="M{x - 7:g} {y:g}h4M{x + 3:g} {y:g}h4"/></g>')


def card(width, height, label, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
            f'role="img" aria-label="{escape(label, {chr(34): "&quot;"})}"><title>{escape(label)}</title>'
            f"<style>text{{font-family:{FONT}}}</style>"
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="{BACKGROUND}" stroke="{BORDER}"/>'
            f"{body}</svg>\n")


def ranked(languages, settings):
    hidden = {name.lower() for name in settings.get("hide", [])}
    items = [(name, size) for name, size in languages.items() if size > 0 and name.lower() not in hidden]
    return sorted(items, key=lambda item: item[1], reverse=True)


def overview(config, snapshot):
    user = config["user"]
    title = f"{user}'s GitHub Stats"
    if snapshot is None:
        return card(467, 195, title, text(25, 36, title, 18, TITLE, 600) + text(25, 72, "Updating…", 14, MUTED))
    repos = snapshot["repos"]
    mine = [repo["mine"] for repo in repos if repo["mine"] is not None]
    languages = ranked(snapshot["languages"], config.get("languages", {}))
    rows = (
        ("Repositories", number(len(repos))),
        ("Stars earned", number(sum(repo["stars"] for repo in repos))),
        ("Commits · last 12 months", number(snapshot["year"])),
        ("Commits · all time", number(sum(mine) if mine else None)),
        ("Top language", languages[0][0] if languages else "–"),
    )
    scope = "incl. private repos" if snapshot["private"] else "public repos"
    body = [text(25, 36, title, 18, TITLE, 600), text(442, 36, scope, 11, MUTED, anchor="end")]
    for index, (label, value) in enumerate(rows):
        y = 72 + index * 25
        body.append(dot(30, y - 4.5, ACCENT, 3))
        body.append(text(42, y, label, 14, TEXT))
        body.append(text(442, y, value, 14, TITLE, 600, "end"))
    return card(467, 195, title, "".join(body))


def languages_card(config, snapshot):
    title = "Most Used Languages"
    if snapshot is None:
        return card(360, 195, title, text(25, 36, title, 18, TITLE, 600) + text(25, 72, "Updating…", 14, MUTED))
    settings = config.get("languages", {})
    items = ranked(snapshot["languages"], settings)
    shown = items[:settings.get("count", 6)]
    total = sum(size for _, size in items)
    body = [text(25, 36, title, 18, TITLE, 600)]
    if not total:
        body.append(text(25, 72, "No language data yet", 14, MUTED))
        return card(360, 195, title, "".join(body))
    segments = [(size, language_color(name)) for name, size in shown]
    if len(items) > len(shown):
        segments.append((total - sum(size for _, size in shown), OTHER))
    x = 25.0
    bar = []
    for size, color in segments:
        span = 310 * size / total
        bar.append(f'<rect x="{x:.2f}" y="52" width="{span:.2f}" height="10" fill="{color}"/>')
        x += span
    body.append(f'<clipPath id="bar"><rect x="25" y="52" width="310" height="10" rx="5"/></clipPath>'
                f'<g clip-path="url(#bar)">{"".join(bar)}</g>')
    for index, (name, size) in enumerate(shown):
        left = 25 + (index % 2) * 160
        y = 94 + (index // 2) * 28
        body.append(dot(left + 5, y - 4.5, language_color(name)))
        body.append(text(left + 16, y, clip(name, 13, 88), 13, TITLE))
        body.append(text(left + 150, y, f"{100 * size / total:.1f}%", 13, MUTED, anchor="end"))
    body.append(text(25, 182, "Share of code size across my repositories", 11, MUTED))
    return card(360, 195, title, "".join(body))


def repo_card(entry, repo, pending):
    name = entry.get("title") or entry["repo"]
    description = entry.get("description") or (repo or {}).get("description") or ""
    body = [text(20, 32, clip(name, 15, 360), 15, ACCENT, 600)]
    for index, line in enumerate(wrap(description, 12.5, 360, 2)):
        body.append(text(20, 56 + index * 18, line, 12.5, TEXT))
    y = 102
    if repo is None:
        body.append(text(20, y, "Updating…" if pending else "Repository not found", 12, MUTED))
        return card(400, 120, name, "".join(body))
    x = 20.0
    if repo["language"]:
        body.append(dot(x + 5, y - 4, language_color(repo["language"])))
        body.append(text(x + 15, y, repo["language"], 12, TEXT))
        x += 15 + measure(repo["language"], 12) + 16
    for icon, value in ((star, repo["stars"]), (fork, repo["forks"]), (commit, repo["commits"])):
        offset = 9 if icon is commit else 6
        body.append(icon(x + offset, y - 4.5, MUTED))
        label = number(value)
        body.append(text(x + offset * 2 + 4, y, label, 12, TEXT))
        x += offset * 2 + 4 + measure(label, 12) + 16
    body.append(text(380, y, f"Updated {month(repo['pushed'])}", 12, MUTED, anchor="end"))
    return card(400, 120, name, "".join(body))


def write(name, content):
    path = OUTPUT / name
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.write_text(content, encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")


def main():
    config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    snapshot = None if "--placeholder" in sys.argv else collect(config)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    write("overview.svg", overview(config, snapshot))
    write("languages.svg", languages_card(config, snapshot))
    repos = {repo["name"].lower(): repo for repo in (snapshot or {}).get("repos", [])}
    for entry in config.get("featured", []):
        write(f"repo-{entry['repo']}.svg", repo_card(entry, repos.get(entry["repo"].lower()), snapshot is None))


if __name__ == "__main__":
    main()
