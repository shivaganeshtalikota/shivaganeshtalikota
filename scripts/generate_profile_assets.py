#!/usr/bin/env python3
"""Generate the profile README's SVG assets from live GitHub data.

Why this exists
---------------
Every popular profile-README widget (github-readme-stats, profile-trophy,
streak-stats, capsule-render, readme-typing-svg) is a shared free Vercel/Heroku
instance. They rate-limit, lapse on billing, and intermittently return HTTP 200
with an empty body -- which renders as a broken image. GitHub's camo proxy then
caches that failure, so the image stays broken long after the upstream recovers.

This script removes the dependency: it pulls the data from GitHub's own API and
writes plain SVG files into assets/, which the README references by relative
path. GitHub serves them from the repo itself, so they cannot 503.

Stdlib only, so CI needs no pip install. Runs unauthenticated; set GITHUB_TOKEN
to get the higher rate limit in Actions.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

USER = os.environ.get("PROFILE_USER", "shivaganeshtalikota")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"

# Palette — matches the README's indigo/violet scheme, tuned to read on both
# GitHub themes (the cards carry their own dark background).
BG = "#05070f"
BORDER = "#1b2747"
TEXT = "#e6f1ff"
MUTED = "#7d8bab"
ACCENT = "#22d3ee"      # neon cyan
ACCENT2 = "#f472b6"     # neon pink
DEEP = "#a855f7"        # violet

FONT = "'Segoe UI',Ubuntu,'Helvetica Neue',Helvetica,sans-serif"
MONO = "'JetBrains Mono','Fira Code',ui-monospace,'SF Mono',Consolas,monospace"

# GitHub's own language colours, for the languages we actually use.
LANG_COLORS = {
    "Python": "#3572A5",
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "Java": "#b07219",
    "Kotlin": "#A97BFF",
    "Solidity": "#AA6746",
    "C": "#555555",
    "C++": "#f34b7d",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "Jupyter Notebook": "#DA5B0B",
    "Shell": "#89e051",
    "Dart": "#00B4AB",
    "Go": "#00ADD8",
}


# --------------------------------------------------------------------------
# fetching
# --------------------------------------------------------------------------

def _get(url: str, raw: bool = False):
    headers = {
        "User-Agent": f"{USER}-profile-generator",
        "Accept": "application/vnd.github+json",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as resp:
        body = resp.read().decode("utf-8", "replace")
    return body if raw else json.loads(body)


def fetch_profile() -> dict:
    """Collect the numbers we're willing to show. Deliberately no star or
    follower count: on a young account those read as weak, and a metric that
    undersells you is worse than no metric."""
    user = _get(f"https://api.github.com/users/{USER}")
    repos = _get(f"https://api.github.com/users/{USER}/repos?per_page=100&sort=pushed")

    owned = [r for r in repos if not r.get("fork")]

    # Language mix, weighted by actual bytes rather than repo count, so one
    # tiny throwaway repo doesn't outweigh a real project.
    byte_totals: Counter[str] = Counter()
    for repo in owned:
        try:
            langs = _get(repo["languages_url"])
        except urllib.error.HTTPError:
            continue
        for name, count in langs.items():
            byte_totals[name] += count

    try:
        prs = _get(
            f"https://api.github.com/search/issues?q=author:{USER}+type:pr&per_page=1"
        ).get("total_count", 0)
    except urllib.error.HTTPError:
        prs = 0

    days, total_contribs = fetch_contributions()

    return {
        "name": user.get("name") or USER,
        "public_repos": user.get("public_repos", 0),
        "owned_repos": len(owned),
        "prs": prs,
        "languages": byte_totals,
        "days": days,
        "contributions": total_contribs,
        "generated": datetime.now(timezone.utc).strftime("%d %b %Y"),
    }


def fetch_contributions() -> tuple[list[tuple[str, int, int, int]], int]:
    """Scrape the public contributions calendar. No token required, and it is
    the same data GitHub renders on the profile page.

    The calendar markup is row-major by weekday -- one <tr> per weekday, so the
    first seven cells are seven consecutive *Sundays*, not the first week. The
    cell id encodes the real grid position as
    contribution-day-component-<row>-<col>, so read it rather than inferring it
    from document order (inferring it column-major scrambles the month labels).
    """
    html = _get(f"https://github.com/users/{USER}/contributions", raw=True)

    days = [
        (m.group("date"), int(m.group("level")), int(m.group("row")), int(m.group("col")))
        for m in re.finditer(
            r'data-date="(?P<date>\d{4}-\d{2}-\d{2})"\s+'
            r'id="contribution-day-component-(?P<row>\d+)-(?P<col>\d+)"\s+'
            r'data-level="(?P<level>\d)"',
            html,
        )
    ]
    if not days:
        raise RuntimeError("could not parse the contributions calendar")

    total = 0
    m = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", html)
    if m:
        total = int(m.group(1).replace(",", ""))

    return days, total


# --------------------------------------------------------------------------
# svg helpers
# --------------------------------------------------------------------------

def esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def write(name: str, svg: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(svg.strip() + "\n", encoding="utf-8")
    print(f"  wrote {path.relative_to(ROOT)}  ({path.stat().st_size:,} bytes)")


def _stars(n: int, w: float, h: float, seed: int) -> str:
    """Twinkling starfield. Seeded, so the SVG is byte-stable between runs and
    the daily Action only commits when real data changes."""
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        r = rnd.choice((0.6, 0.8, 1.0, 1.3))
        dur, beg = rnd.uniform(2.5, 6.0), rnd.uniform(0, 6)
        out.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="#dbeafe">'
            f'<animate attributeName="opacity" values=".12;1;.12" dur="{dur:.1f}s" '
            f'begin="-{beg:.1f}s" repeatCount="indefinite"/></circle>'
        )
    return "".join(out)


def _grid_floor(w: float, horizon: float, bottom: float, vx: float, color: str,
                n_h: int = 9, dur: float = 3.6, spread: float = 2800, n_v: int = 36) -> str:
    """Synthwave floor. Verticals converge on (vx, horizon); horizontals slide
    toward the viewer with an ease-in curve, which is what makes it read as
    perspective rather than lines scrolling down a flat plane."""
    parts = []
    for i in range(n_v + 1):
        bx = vx - spread / 2 + i * spread / n_v
        parts.append(f'<line x1="{vx}" y1="{horizon}" x2="{bx:.1f}" y2="{bottom}"/>')
    spline = 'calcMode="spline" keyTimes="0;1" keySplines="0.55 0 1 1"'
    for i in range(n_h):
        beg = -dur * i / n_h
        common = f'dur="{dur}s" begin="{beg:.2f}s" repeatCount="indefinite"'
        parts.append(
            f'<line x1="0" x2="{w}" y1="{horizon}" y2="{horizon}">'
            f'<animate attributeName="y1" values="{horizon};{bottom}" {common} {spline}/>'
            f'<animate attributeName="y2" values="{horizon};{bottom}" {common} {spline}/>'
            f'<animate attributeName="stroke-opacity" values="0;1" {common}/>'
            "</line>"
        )
    return f'<g stroke="{color}" stroke-width="1.1" fill="none">{"".join(parts)}</g>'


def _corners(w: float, h: float, inset: float = 10, size: float = 18,
             color: str = ACCENT, opacity: float = 0.8) -> str:
    """HUD corner brackets."""
    i, s = inset, size
    paths = (
        f"M{i} {i + s}V{i}H{i + s}",
        f"M{w - i - s} {i}H{w - i}V{i + s}",
        f"M{i} {h - i - s}V{h - i}H{i + s}",
        f"M{w - i - s} {h - i}H{w - i}V{h - i - s}",
    )
    return "".join(
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6" stroke-opacity="{opacity}"/>'
        for d in paths
    )


SCANLINES_DEFS = (
    '<pattern id="scan" width="4" height="3" patternUnits="userSpaceOnUse">'
    '<rect width="4" height="1" fill="#000" fill-opacity="0.28"/></pattern>'
    '<linearGradient id="scanbar" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#fff" stop-opacity="0"/>'
    '<stop offset=".5" stop-color="#fff" stop-opacity="0.07"/>'
    '<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
)


def _scanlines(w: float, h: float) -> str:
    """CRT overlay: static scanlines plus one slow bright band rolling down."""
    return (
        f'<rect width="{w}" height="{h}" fill="url(#scan)"/>'
        f'<rect x="0" y="-80" width="{w}" height="80" fill="url(#scanbar)">'
        f'<animate attributeName="y" values="-80;{h}" dur="6.5s" repeatCount="indefinite"/></rect>'
    )


def hud_frame(w: float, h: float, title: str, sub: str | None = None, title_y: float = 34) -> str:
    """Shared panel chrome for the data cards: grid texture, corner brackets,
    a mono uppercase title and a cyan-to-pink rule."""
    sub_svg = rule = ""
    if sub is not None:
        sub_svg = (
            f'<text x="24" y="{title_y + 18}" font-family="{MONO}" font-size="10.5" '
            f'fill="{MUTED}">{esc(sub)}</text>'
        )
        rule = f'<rect x="24" y="{title_y + 25}" width="{w - 48}" height="1.2" fill="url(#hudline)"/>'
    return f"""
  <defs>
    <pattern id="hudgrid" width="22" height="22" patternUnits="userSpaceOnUse"><path d="M22 0H0V22" fill="none" stroke="#ffffff" stroke-opacity="0.04"/></pattern>
    <linearGradient id="hudline" x1="0" x2="1"><stop offset="0" stop-color="{ACCENT}"/><stop offset=".6" stop-color="{ACCENT2}" stop-opacity=".6"/><stop offset="1" stop-color="{ACCENT2}" stop-opacity="0"/></linearGradient>
  </defs>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="{BG}" stroke="{BORDER}"/>
  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="10" fill="url(#hudgrid)"/>
  {_corners(w, h, inset=6, size=13)}
  <text x="24" y="{title_y}" font-family="{MONO}" font-size="13.5" font-weight="700" letter-spacing="1.4" fill="{ACCENT}">&#9613; {esc(title)}</text>
  {sub_svg}
  {rule}"""


# --------------------------------------------------------------------------
# cards
# --------------------------------------------------------------------------

def render_header(data: dict) -> str:
    """Synthwave banner: retro sun, wireframe mountains, a perspective grid
    floor rushing toward the viewer, a glitching name, and HUD chrome."""
    w, h = 1000, 290
    hz = 198                                  # horizon
    sx, sr = 812, 116                         # sun centre x / radius (centre sits on horizon)

    # Sun bands: thicker toward the horizon, the classic outrun look.
    bands = "".join(
        f'<rect x="{sx - sr}" y="{y}" width="{2 * sr}" height="{bh}" fill="#000"/>'
        for y, bh in ((134, 2.5), (150, 3.5), (164, 4.5), (176, 5.5), (187, 7))
    )
    mountains = (
        "560,198 610,176 648,186 702,152 748,180 800,138 846,170 "
        "898,148 944,174 1000,160 1000,198"
    )
    name = "SHIVA GANESH TALIKOTA"
    chips = [
        ("FOUNDER @ matriXO", "#c084fc", False),
        ("2,000+ USERS · 99.9% UPTIME", ACCENT, False),
        ("OPEN TO ROLES + FREELANCE", "#4ade80", True),
    ]
    chip_svg, cx = [], 56
    for label, color, live in chips:
        cw = len(label) * 7.35 + (40 if live else 26)
        dot = ""
        tx = cx + 13
        if live:
            dot = (
                f'<circle cx="{cx + 15}" cy="236" r="4" fill="{color}">'
                f'<animate attributeName="opacity" values="1;.25;1" dur="1.6s" repeatCount="indefinite"/></circle>'
            )
            tx = cx + 27
        chip_svg.append(
            f'<rect x="{cx}" y="223" width="{cw:.0f}" height="26" rx="4" fill="#05070f" fill-opacity=".86" '
            f'stroke="{color}" stroke-opacity=".85"/>{dot}'
            f'<text x="{tx}" y="240.5" font-family="{MONO}" font-size="12" font-weight="700" '
            f'letter-spacing=".6" fill="{color}">{esc(label)}</text>'
        )
        cx += cw + 12

    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Shiva Ganesh Talikota: ROC Specialist at Amazon (primary role); Founder &amp; Product Engineer at matriXO">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#03040b"/>
      <stop offset=".55" stop-color="#0c0726"/>
      <stop offset="1" stop-color="#2a0b4a"/>
    </linearGradient>
    <linearGradient id="ground" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#14062b"/>
      <stop offset="1" stop-color="#03040b"/>
    </linearGradient>
    <linearGradient id="sun" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#fde047"/>
      <stop offset=".45" stop-color="#fb7185"/>
      <stop offset="1" stop-color="#c026d3"/>
    </linearGradient>
    <mask id="sunmask">
      <circle cx="{sx}" cy="{hz}" r="{sr}" fill="#fff"/>
      {bands}
      <rect x="0" y="{hz}" width="{w}" height="{h}" fill="#000"/>
    </mask>
    <linearGradient id="floorfade" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#fff" stop-opacity="0"/>
      <stop offset=".35" stop-color="#fff" stop-opacity=".9"/>
      <stop offset="1" stop-color="#fff" stop-opacity="1"/>
    </linearGradient>
    <mask id="floormask"><rect x="0" y="{hz}" width="{w}" height="{h - hz}" fill="url(#floorfade)"/></mask>
    <filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="14"/></filter>
    <filter id="soft"><feGaussianBlur stdDeviation="1.6"/></filter>
    <linearGradient id="rim" x1="0" x2="1"><stop offset="0" stop-color="{ACCENT}"/><stop offset=".5" stop-color="{ACCENT2}"/><stop offset="1" stop-color="{DEEP}"/></linearGradient>
    {SCANLINES_DEFS}
  </defs>
  <style>
    .g1 {{ animation: g1 4.8s steps(1) infinite; }}
    .g2 {{ animation: g2 4.8s steps(1) infinite; }}
    @keyframes g1 {{ 0%,86%,100% {{ transform: translate(-1.6px,0); }} 87% {{ transform: translate(-6px,2px); }} 89% {{ transform: translate(4px,-1px); }} 91% {{ transform: translate(-3px,0); }} 93% {{ transform: translate(-1.6px,0); }} }}
    @keyframes g2 {{ 0%,86%,100% {{ transform: translate(1.6px,0); }} 87% {{ transform: translate(6px,-2px); }} 89% {{ transform: translate(-4px,1px); }} 91% {{ transform: translate(3px,0); }} 93% {{ transform: translate(1.6px,0); }} }}
    .blink {{ animation: blink 1.05s steps(1) infinite; }}
    @keyframes blink {{ 50% {{ opacity: 0; }} }}
    .rise {{ opacity: 0; animation: rise .9s ease-out forwards; }}
    .d1 {{ animation-delay: .1s; }} .d2 {{ animation-delay: .35s; }} .d3 {{ animation-delay: .6s; }} .d4 {{ animation-delay: .85s; }}
    @keyframes rise {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: translateY(0); }} }}
  </style>

  <rect width="{w}" height="{hz}" fill="url(#sky)"/>
  <g>{_stars(70, w, hz - 30, seed=7)}</g>

  <circle cx="{sx}" cy="{hz - 20}" r="{sr}" fill="#f472b6" opacity=".38" filter="url(#glow)">
    <animate attributeName="opacity" values=".28;.5;.28" dur="5s" repeatCount="indefinite"/>
  </circle>
  <rect x="{sx - sr}" y="{hz - sr}" width="{2 * sr}" height="{sr}" fill="url(#sun)" mask="url(#sunmask)"/>
  <polygon points="{mountains}" fill="#07051a" stroke="{ACCENT}" stroke-opacity=".55" stroke-width="1.2" stroke-linejoin="round"/>

  <rect x="0" y="{hz}" width="{w}" height="{h - hz}" fill="url(#ground)"/>
  <g mask="url(#floormask)">{_grid_floor(w, hz, h, sx, "#d946ef")}</g>
  <rect x="0" y="{hz - 1}" width="{w}" height="2" fill="url(#rim)"/>
  <rect x="0" y="{hz - 3}" width="{w}" height="6" fill="url(#rim)" opacity=".5" filter="url(#soft)"/>

  <text class="rise d1" x="56" y="52" font-family="{MONO}" font-size="12" letter-spacing="1.2" fill="{ACCENT}">// sys.boot &#183; hyd-in &#183; 17.385&#176;N 78.487&#176;E &#183; v{datetime.now(timezone.utc):%Y.%m}</text>

  <g class="rise d2" font-family="{FONT}" font-size="46" font-weight="800" letter-spacing="1">
    <text class="g1" x="56" y="108" fill="{ACCENT}" fill-opacity=".85">{name}</text>
    <text class="g2" x="56" y="108" fill="{ACCENT2}" fill-opacity=".85">{name}</text>
    <text x="56" y="108" fill="#ffffff">{name}</text>
  </g>
  <g class="rise d3">
    <text x="57" y="141" font-family="{FONT}" font-size="19" font-weight="800" letter-spacing="2.4" fill="#fbbf24">ROC SPECIALIST @ AMAZON</text>
    <rect x="392" y="125" width="138" height="22" rx="4" fill="#fbbf24" fill-opacity=".12" stroke="#fbbf24" stroke-opacity=".9"/>
    <circle cx="405" cy="136" r="3.6" fill="#fbbf24"><animate attributeName="opacity" values="1;.25;1" dur="1.4s" repeatCount="indefinite"/></circle>
    <text x="415" y="140.5" font-family="{MONO}" font-size="11.5" font-weight="700" letter-spacing=".8" fill="#fde68a">PID 1 &#183; PRIMARY</text>
  </g>
  <g class="rise d4">
    <text x="57" y="170" font-family="{MONO}" font-size="13.5" fill="#67e8f9">&gt; founder @ matriXO &#183; agentic AI &#183; multi-agent systems &#183; full-stack product</text>
    <rect class="blink" x="616" y="158" width="8" height="15" fill="#67e8f9"/>
  </g>

  {''.join(chip_svg)}

  <g font-family="{MONO}" font-size="11" letter-spacing="1">
    <circle cx="902" cy="32" r="4" fill="#f43f5e"><animate attributeName="opacity" values="1;.2;1" dur="1.2s" repeatCount="indefinite"/></circle>
    <text x="912" y="36" fill="#fda4af">LIVE</text>
    <text x="944" y="36" fill="{MUTED}">2026</text>
  </g>

  {_scanlines(w, h)}
  {_corners(w, h)}
</svg>
"""


def render_typing(data: dict) -> str:
    """A terminal window that types a boot command, then prints a boot log of
    the systems I run. Replaces readme-typing-svg."""
    w = 1000
    lh, top = 27, 82
    cw = 8.43                          # advance of the 14px mono face, approx
    cmd = "./boot --profile --verbose"
    green, blue, amber = "#4ade80", "#60a5fa", "#fbbf24"
    rows = [
        ("[MAIN]", amber, "amazon.roc_specialist", "primary role · pid 1 · since Oct 2026", amber),
        ("[ OK ]", green, "mount /dev/brain", "agentic AI · multi-agent systems · RAG", ACCENT),
        ("[ OK ]", green, "matriXO.service", "active · 2,000+ users · 99.9% uptime", ACCENT),
        ("[ OK ]", green, "afterself.service", "AI twin · per-twin AES-256-GCM keys", ACCENT),
        ("[ OK ]", green, "automapp.policy", "assert model.proposes() and not model.executes()", "#fde68a"),
        ("[ OK ]", green, "pAIr.agents[7]", "310 docs · FAISS · 15+ languages · SAP runner-up", ACCENT),
        ("[LIVE]", ACCENT2, "freelance.socket", "listening · shivaganesht@icloud.com", ACCENT2),
    ]
    h = top + len(rows) * lh + lh + 34

    total = 15.0
    pct = lambda t: t / total * 100                       # noqa: E731
    t0, t1 = 0.7, 2.3                                     # command typing window
    starts = [2.7 + i * 0.55 for i in range(len(rows))]
    t_final = starts[-1] + 0.45
    prompt = "shiva@matrixo:~$ "
    cmd_x = 28 + len(prompt) * cw
    cmd_w = len(cmd) * cw

    css = [
        f".scene {{ animation: scene {total}s linear infinite; }}",
        f"@keyframes scene {{ 0%, 90% {{ opacity: 1; }} 94%, 100% {{ opacity: 0; }} }}",
        f"#cmdclip rect {{ animation: typecmd {total}s steps({len(cmd)},end) infinite; }}",
        f"@keyframes typecmd {{ 0%, {pct(t0):.2f}% {{ width: 0; }} {pct(t1):.2f}%, 100% {{ width: {cmd_w:.1f}px; }} }}",
        f".cur1 {{ animation: cur1move {total}s steps({len(cmd)},end) infinite, cur1hide {total}s linear infinite; }}",
        f"@keyframes cur1move {{ 0%, {pct(t0):.2f}% {{ transform: translateX(0); }} {pct(t1):.2f}%, 100% {{ transform: translateX({cmd_w:.1f}px); }} }}",
        f"@keyframes cur1hide {{ 0%, {pct(starts[0]):.2f}% {{ opacity: 1; }} {pct(starts[0]) + 0.01:.2f}%, 100% {{ opacity: 0; }} }}",
        ".blink { animation: blink 1s steps(1) infinite; }",
        "@keyframes blink { 50% { opacity: 0; } }",
    ]
    body = []
    for i, row in enumerate(rows):
        tag, tag_c, name, detail, det_c = row
        dots = "." * (24 - len(name))
        y = top + (i + 1) * lh
        css.append(f".l{i} {{ opacity: 0; animation: l{i} {total}s linear infinite; }}")
        css.append(f"@keyframes l{i} {{ 0%, {pct(starts[i]):.2f}% {{ opacity: 0; }} {pct(starts[i]) + 0.01:.2f}%, 100% {{ opacity: 1; }} }}")
        body.append(
            f'<text class="l{i}" x="28" y="{y}" xml:space="preserve" font-family="{MONO}" font-size="14">'
            f'<tspan fill="{tag_c}" font-weight="700">{esc(tag)}</tspan>'
            f'<tspan fill="{TEXT}"> {esc(name)} </tspan>'
            f'<tspan fill="#334155">{dots}</tspan>'
            f'<tspan fill="{det_c}"> {esc(detail)}</tspan></text>'
        )

    y_final = top + (len(rows) + 1) * lh
    css.append(f".lf {{ opacity: 0; animation: lf {total}s linear infinite; }}")
    css.append(f"@keyframes lf {{ 0%, {pct(t_final):.2f}% {{ opacity: 0; }} {pct(t_final) + 0.01:.2f}%, 100% {{ opacity: 1; }} }}")

    def prompt_svg() -> str:
        return (
            f'<tspan fill="#4ade80" font-weight="700">shiva@matrixo</tspan>'
            f'<tspan fill="{MUTED}">:</tspan><tspan fill="{ACCENT}">~</tspan>'
            f'<tspan fill="{MUTED}">$ </tspan>'
        )

    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Terminal boot log: Amazon ROC Specialist as the primary process, then matriXO, afterself, automapp, pAIr, and freelance">
  <defs>
    <clipPath id="win"><rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="12"/></clipPath>
    <clipPath id="cmdclip"><rect x="{cmd_x:.1f}" y="{top - 18}" width="0" height="26"/></clipPath>
    <linearGradient id="bar" x1="0" x2="1"><stop offset="0" stop-color="#0f172a"/><stop offset="1" stop-color="#111827"/></linearGradient>
    <linearGradient id="edge" x1="0" x2="1"><stop offset="0" stop-color="{ACCENT}"/><stop offset=".5" stop-color="{ACCENT2}"/><stop offset="1" stop-color="{DEEP}"/></linearGradient>
    {SCANLINES_DEFS}
  </defs>
  <style>
    {chr(10).join('    ' + c for c in css)}
  </style>
  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="12" fill="#060a14" stroke="url(#edge)" stroke-width="1.5"/>
  <path d="M1 13 a12 12 0 0 1 12 -12 H{w - 13} a12 12 0 0 1 12 12 V38 H1 Z" fill="url(#bar)"/>
  <line x1="1" y1="38" x2="{w - 1}" y2="38" stroke="#1e293b"/>
  <circle cx="24" cy="20" r="6" fill="#ff5f57"/><circle cx="44" cy="20" r="6" fill="#febc2e"/><circle cx="64" cy="20" r="6" fill="#28c840"/>
  <text x="{w / 2}" y="24" text-anchor="middle" font-family="{MONO}" font-size="12" fill="{MUTED}">shiva@matrixo: ~/profile &#8212; zsh &#8212; 120&#215;32</text>

  <g class="scene">
    <text x="28" y="{top}" xml:space="preserve" font-family="{MONO}" font-size="14">{prompt_svg()}</text>
    <g clip-path="url(#cmdclip)"><text x="{cmd_x:.1f}" y="{top}" font-family="{MONO}" font-size="14" fill="{TEXT}">{esc(cmd)}</text></g>
    <g class="cur1"><rect x="{cmd_x:.1f}" y="{top - 13}" width="8" height="17" fill="{ACCENT}"/></g>
    {''.join(body)}
    <g class="lf">
      <text x="28" y="{y_final}" xml:space="preserve" font-family="{MONO}" font-size="14">{prompt_svg()}</text>
      <rect class="blink" x="{cmd_x:.1f}" y="{y_final - 13}" width="8" height="17" fill="{ACCENT}"/>
    </g>
  </g>
  <g clip-path="url(#win)">{_scanlines(w, h)}</g>
</svg>
"""


def render_stats(data: dict) -> str:
    """Key metrics. Replaces the github-readme-stats card."""
    w, h = 480, 195
    langs = data["languages"]
    top_lang = langs.most_common(1)[0][0] if langs else "Python"

    metrics = [
        ("Contributions", f"{data['contributions']:,}", "last 12 months"),
        ("Pull requests", f"{data['prs']:,}", "opened"),
        ("Repositories", f"{data['owned_repos']:,}", "public, authored"),
        ("Primary language", top_lang, "by volume"),
    ]

    rows = []
    for i, (label, value, sub) in enumerate(metrics):
        y = 74 + i * 28
        rows.append(
            f"""
  <g class="row r{i}">
    <circle cx="30" cy="{y - 5}" r="3" fill="{ACCENT}"/>
    <text x="44" y="{y}" font-family="{FONT}" font-size="13.5" fill="{MUTED}">{esc(label)}</text>
    <text x="300" y="{y}" font-family="{MONO}" font-size="15" font-weight="700" fill="{TEXT}" text-anchor="end">{esc(value)}</text>
    <text x="312" y="{y}" font-family="{FONT}" font-size="11" fill="#6b7280">{esc(sub)}</text>
  </g>"""
        )

    delays = "".join(
        f"    .r{i} {{ animation-delay: {0.12 * i + 0.15:.2f}s; }}\n" for i in range(len(metrics))
    )

    frame = hud_frame(w, h, "GITHUB.ACTIVITY", f"@{USER} · refreshed {data['generated']}")
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub activity summary">
  <style>
    .row {{ opacity: 0; animation: slide .6s ease-out forwards; }}
{delays}    @keyframes slide {{ from {{ opacity: 0; transform: translateX(-8px); }} to {{ opacity: 1; transform: translateX(0); }} }}
  </style>
{frame}
{''.join(rows)}
</svg>
"""


def render_languages(data: dict) -> str:
    """Language split by bytes. Replaces the top-langs card."""
    w, h = 480, 195
    # Anything under 1% is config noise (a stray Batchfile, a CI PowerShell
    # script) and reads as padding on a card a recruiter is scanning.
    grand = sum(data["languages"].values()) or 1
    langs = [(n, c) for n, c in data["languages"].most_common(6) if c / grand >= 0.01]
    total = sum(c for _, c in langs) or 1

    bar_x, bar_w, bar_y = 24, w - 48, 74
    segs, legend, offset = [], [], 0.0

    for i, (name, count) in enumerate(langs):
        frac = count / total
        seg_w = frac * bar_w
        color = LANG_COLORS.get(name, ACCENT2)
        segs.append(
            f'  <rect class="seg s{i}" x="{bar_x + offset:.2f}" y="{bar_y}" '
            f'width="{max(seg_w - 1.5, 1):.2f}" height="12" rx="2" fill="{color}"/>'
        )
        offset += seg_w

        col, row = i % 2, i // 2
        lx = 26 + col * 224
        ly = 118 + row * 25
        legend.append(
            f"""
  <g class="seg s{i}">
    <circle cx="{lx + 4}" cy="{ly - 4}" r="4.5" fill="{color}"/>
    <text x="{lx + 16}" y="{ly}" font-family="{FONT}" font-size="12.5" fill="{TEXT}">{esc(name)}</text>
    <text x="{lx + 200}" y="{ly}" font-family="{MONO}" font-size="12" fill="{MUTED}" text-anchor="end">{frac * 100:.1f}%</text>
  </g>"""
        )

    delays = "".join(
        f"    .s{i} {{ animation-delay: {0.09 * i + 0.15:.2f}s; }}\n" for i in range(len(langs))
    )

    frame = hud_frame(w, h, "LANGUAGES", "by bytes written across public repos")
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Language distribution across public repositories">
  <style>
    .seg {{ opacity: 0; animation: pop .55s ease-out forwards; }}
{delays}    @keyframes pop {{ from {{ opacity: 0; transform: translateY(5px); }} to {{ opacity: 1; transform: translateY(0); }} }}
  </style>
{frame}
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="12" rx="2" fill="#111a30"/>
{chr(10).join(segs)}
{''.join(legend)}
</svg>
"""


def render_activity(data: dict) -> str:
    """Contribution heatmap. Replaces the activity-graph widget."""
    days = data["days"]
    cell, gap = 11, 3
    pitch = cell + gap
    grid_x, grid_y = 48, 58

    rows = max(d[2] for d in days) + 1
    cols = max(d[3] for d in days) + 1
    w = grid_x + cols * pitch + 20
    h = grid_y + rows * pitch + 40      # leave room for the legend below

    shades = ["#0f1629", "#0e4a5c", "#0891b2", "#22d3ee", "#f472b6"]   # dark -> cyan -> hot pink

    squares, month_labels, seen = [], [], set()
    last_label_x = -999.0
    for date, level, row, col in days:
        x = grid_x + col * pitch
        y = grid_y + row * pitch
        squares.append(
            f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" '
            f'fill="{shades[level]}" class="c" style="animation-delay:{col * 0.006:.3f}s"><title>{date}</title></rect>'
        )

        # Label a month at the first column whose top-row date falls in it.
        dt = datetime.strptime(date, "%Y-%m-%d")
        key = (dt.year, dt.month)
        if row == 0 and key not in seen:
            seen.add(key)
            # A partial first month gets a label one column before the next
            # month's, and the two collide ("NovDec"). Drop the cramped one.
            if x - last_label_x < 3 * pitch:
                month_labels.pop()
            last_label_x = x
            month_labels.append(
                f'<text x="{x}" y="50" font-family="{FONT}" font-size="10" fill="{MUTED}">{dt.strftime("%b")}</text>'
            )

    day_labels = "".join(
        f'<text x="{grid_x - 8}" y="{grid_y + i * pitch + 9}" font-family="{FONT}" font-size="9.5" fill="{MUTED}" text-anchor="end">{lbl}</text>'
        for i, lbl in ((1, "Mon"), (3, "Wed"), (5, "Fri"))
    )

    legend_y = grid_y + rows * pitch + 20
    legend_x = w - 150
    legend = "".join(
        f'<rect x="{legend_x + 32 + i * 15}" y="{legend_y - 9}" width="{cell}" height="{cell}" rx="2.5" fill="{s}"/>'
        for i, s in enumerate(shades)
    )

    frame = hud_frame(w, h, f"{data['contributions']:,} CONTRIBUTIONS · LAST 12 MONTHS", title_y=30)
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{data['contributions']} contributions in the last year">
  <style>
    .c {{ opacity: 0; animation: in .5s ease-out forwards; }}
    @keyframes in {{ from {{ opacity: 0; transform: scale(.4); transform-origin: center; }} to {{ opacity: 1; transform: scale(1); }} }}
  </style>
{frame}
  {''.join(month_labels)}
  {day_labels}
  {''.join(squares)}
  <text x="{legend_x}" y="{legend_y}" font-family="{FONT}" font-size="10" fill="{MUTED}">Less</text>
  {legend}
  <text x="{legend_x + 114}" y="{legend_y}" font-family="{FONT}" font-size="10" fill="{MUTED}">More</text>
</svg>
"""


def render_footer(data: dict) -> str:
    """Closing scene: the terminal session ends, the grid keeps running."""
    w, h = 1000, 210
    hz = 128
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Open to full-time roles and freelance work. Building from Hyderabad, India.">
  <defs>
    <linearGradient id="fsky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#03040b"/><stop offset="1" stop-color="#1e0838"/>
    </linearGradient>
    <linearGradient id="fground" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#14062b"/><stop offset="1" stop-color="#03040b"/>
    </linearGradient>
    <linearGradient id="ffade" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".4" stop-color="#fff" stop-opacity=".9"/><stop offset="1" stop-color="#fff"/>
    </linearGradient>
    <mask id="fmask"><rect x="0" y="{hz}" width="{w}" height="{h - hz}" fill="url(#ffade)"/></mask>
    <linearGradient id="frim" x1="0" x2="1"><stop offset="0" stop-color="{DEEP}" stop-opacity="0"/><stop offset=".25" stop-color="{ACCENT}"/><stop offset=".75" stop-color="{ACCENT2}"/><stop offset="1" stop-color="{DEEP}" stop-opacity="0"/></linearGradient>
    {SCANLINES_DEFS}
  </defs>
  <style>
    .blink {{ animation: blink 1.05s steps(1) infinite; }}
    @keyframes blink {{ 50% {{ opacity: 0; }} }}
  </style>
  <rect width="{w}" height="{hz}" fill="url(#fsky)"/>
  <g>{_stars(40, w, hz - 10, seed=11)}</g>
  <rect x="0" y="{hz}" width="{w}" height="{h - hz}" fill="url(#fground)"/>
  <g mask="url(#fmask)">{_grid_floor(w, hz, h, w / 2, ACCENT, n_h=7, dur=3.2, spread=2400, n_v=30)}</g>
  <rect x="0" y="{hz - 1}" width="{w}" height="2" fill="url(#frim)"/>

  <text x="{w / 2}" y="38" text-anchor="middle" font-family="{MONO}" font-size="12.5" fill="{MUTED}">shiva@matrixo:~$ <tspan fill="{TEXT}">exit</tspan>  <tspan fill="#334155">&#8212;</tspan>  <tspan fill="#4ade80">session kept alive</tspan></text>
  <text x="{w / 2}" y="74" text-anchor="middle" font-family="{FONT}" font-size="25" font-weight="800" letter-spacing=".6" fill="#ffffff">Let&#8217;s build something that actually ships.</text>
  <text x="{w / 2}" y="102" text-anchor="middle" font-family="{MONO}" font-size="12.5" letter-spacing=".5" fill="#67e8f9">open to full-time roles + freelance &#183; shivaganesht@icloud.com &#183; hyderabad, in</text>
  <rect class="blink" x="{w / 2 + 300}" y="91" width="7" height="13" fill="#67e8f9"/>
  {_scanlines(w, h)}
</svg>
"""


def _ellipse_path(cx: float, cy: float, rx: float, ry: float, rot: float, reverse: bool = False) -> str:
    """A closed, rotated ellipse as two arcs, usable as an animateMotion path."""
    t = math.radians(rot)
    dx, dy = rx * math.cos(t), rx * math.sin(t)
    x1, y1, x2, y2 = cx - dx, cy - dy, cx + dx, cy + dy
    sweep = 0 if reverse else 1
    return (
        f"M{x1:.1f} {y1:.1f} A{rx} {ry} {rot} 1 {sweep} {x2:.1f} {y2:.1f} "
        f"A{rx} {ry} {rot} 1 {sweep} {x1:.1f} {y1:.1f} Z"
    )


def render_orbit(data: dict) -> str:
    """The stack as an atom: three tilted orbits around a pulsing core.
    Labels ride the orbits with animateMotion, so they translate without
    rotating and stay readable the whole way round."""
    w, h = 1000, 430
    cx, cy = 500, 215
    rings = [
        # rx, ry, tilt, seconds per lap, reverse, colour, labels
        (195, 64, -14, 22, False, ACCENT,
         ["Agentic AI", "Multi-agent", "RAG", "FAISS", "Gemini", "Claude"]),
        (322, 112, 9, 34, True, ACCENT2,
         ["Next.js", "React", "TypeScript", "FastAPI", "Node.js", "Firebase", "Postgres", "Zod"]),
        (452, 168, -4, 48, False, "#c084fc",
         ["Python", "Java", "Swift", "Kotlin", "Solidity", "SQL", "GCP", "Azure", "AWS", "Vercel"]),
    ]

    orbits, riders = [], []
    for rx, ry, rot, dur, rev, color, labels in rings:
        path = _ellipse_path(cx, cy, rx, ry, rot, rev)
        orbits.append(
            f'<path d="{path}" fill="none" stroke="{color}" stroke-opacity=".28" stroke-width="1.2" stroke-dasharray="3 7">'
            f'<animate attributeName="stroke-dashoffset" values="0;-100" dur="{dur / 3:.0f}s" repeatCount="indefinite"/></path>'
        )
        for k, label in enumerate(labels):
            pw = len(label) * 7.6 + 22
            begin = -dur * k / len(labels)
            riders.append(
                f'<g><animateMotion dur="{dur}s" begin="{begin:.2f}s" repeatCount="indefinite" path="{path}"/>'
                f'<rect x="{-pw / 2:.1f}" y="-12" width="{pw:.1f}" height="24" rx="12" fill="#070a16" stroke="{color}" stroke-opacity=".9"/>'
                f'<circle cx="{-pw / 2 + 11:.1f}" cy="0" r="2.6" fill="{color}"/>'
                f'<text x="{4:.1f}" y="4.3" text-anchor="middle" font-family="{MONO}" font-size="12" font-weight="600" fill="{TEXT}">{esc(label)}</text></g>'
            )

    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Tech stack orbiting a core: AI, web, and languages and cloud">
  <defs>
    <radialGradient id="core" cx=".5" cy=".42" r=".6">
      <stop offset="0" stop-color="#ffffff"/><stop offset=".25" stop-color="#a5f3fc"/><stop offset=".6" stop-color="{DEEP}"/><stop offset="1" stop-color="#1e0838"/>
    </radialGradient>
    <radialGradient id="halo" cx=".5" cy=".5" r=".5">
      <stop offset="0" stop-color="{DEEP}" stop-opacity=".55"/><stop offset="1" stop-color="{DEEP}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="space" cx=".5" cy=".5" r=".75">
      <stop offset="0" stop-color="#0d0826"/><stop offset="1" stop-color="#03040b"/>
    </radialGradient>
  </defs>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="14" fill="url(#space)" stroke="{BORDER}"/>
  <g>{_stars(60, w, h, seed=3)}</g>
  {_corners(w, h, inset=8, size=16)}
  <text x="26" y="36" font-family="{MONO}" font-size="13" font-weight="700" letter-spacing="1.4" fill="{ACCENT}">&#9613; TECH.ORBIT</text>
  <text x="26" y="54" font-family="{MONO}" font-size="10.5" fill="{MUTED}">everything here has shipped in something</text>

  <circle cx="{cx}" cy="{cy}" r="120" fill="url(#halo)"/>
  {''.join(orbits)}
  <circle cx="{cx}" cy="{cy}" r="44" fill="none" stroke="{ACCENT}" stroke-width="1.5">
    <animate attributeName="r" values="44;96" dur="3s" repeatCount="indefinite"/>
    <animate attributeName="stroke-opacity" values=".7;0" dur="3s" repeatCount="indefinite"/>
  </circle>
  <circle cx="{cx}" cy="{cy}" r="44" fill="none" stroke="{ACCENT2}" stroke-width="1.2">
    <animate attributeName="r" values="44;96" dur="3s" begin="1.5s" repeatCount="indefinite"/>
    <animate attributeName="stroke-opacity" values=".6;0" dur="3s" begin="1.5s" repeatCount="indefinite"/>
  </circle>
  <circle cx="{cx}" cy="{cy}" r="42" fill="url(#core)"/>
  <text x="{cx}" y="{cy + 2}" text-anchor="middle" font-family="{FONT}" font-size="15" font-weight="800" letter-spacing="2" fill="#0b0420">SHIVA</text>
  <text x="{cx}" y="{cy + 16}" text-anchor="middle" font-family="{MONO}" font-size="8.5" fill="#1e0838">core.v2026</text>
  {''.join(riders)}

  <g font-family="{MONO}" font-size="11" fill="{MUTED}">
    <circle cx="{w - 268}" cy="{h - 26}" r="4" fill="{ACCENT}"/><text x="{w - 258}" y="{h - 22}">ai</text>
    <circle cx="{w - 224}" cy="{h - 26}" r="4" fill="{ACCENT2}"/><text x="{w - 214}" y="{h - 22}">web &amp; backend</text>
    <circle cx="{w - 104}" cy="{h - 26}" r="4" fill="#c084fc"/><text x="{w - 94}" y="{h - 22}">lang &amp; cloud</text>
  </g>
</svg>
"""


def render_processes(data: dict) -> str:
    """htop, but the processes are what I'm actually doing. The meters are
    decorative motion -- there are deliberately no numbers on them."""
    w = 1000
    rows = [
        ("001", "shiva", "amazon.roc_specialist", "PRIMARY", "#fbbf24", "day job · since Oct 2026"),
        ("002", "shiva", "matriXO.service", "RUNNING", "#4ade80", "recommendation quality"),
        ("003", "shiva", "afterself", "SHIPPING", "#f472b6", "AI twin, live in production"),
        ("004", "shiva", "automapp", "HARDENING", "#fbbf24", "connector layer + docs"),
        ("005", "shiva", "devagentic.workshops", "RUNNING", "#4ade80", "agentic-AI series, DraperU India"),
        ("006", "shiva", "topmate.mentor", "RUNNING", "#4ade80", "1:1s for students chasing a first role"),
        ("007", "shiva", "webgl.learn", "LEARNING", "#c084fc", "shaders by hand, no library"),
        ("008", "shiva", "agent-eval.research", "LEARNING", "#c084fc", "evaluating agent systems"),
        ("009", "root", "freelance.socket", "LISTENING", ACCENT, "accepting projects on :443"),
    ]
    lh, top = 27, 112
    h = top + len(rows) * lh + 58
    rnd = random.Random(42)

    states = Counter(r[3] for r in rows)
    summary = " · ".join(f"{n} {s.lower()}" for s, n in states.most_common())

    body = []
    for i, (pid, user, proc, state, color, note) in enumerate(rows):
        y = top + i * lh
        base = y + 4
        bars = []
        for j in range(18):
            hs = [rnd.uniform(3, 17) for _ in range(4)]
            hs.append(hs[0])
            dur = rnd.uniform(0.9, 2.3)
            hv = ";".join(f"{v:.1f}" for v in hs)
            yv = ";".join(f"{base - v:.1f}" for v in hs)
            bx = 366 + j * 7
            bars.append(
                f'<rect x="{bx}" y="{base - hs[0]:.1f}" width="5" height="{hs[0]:.1f}" fill="{color}" fill-opacity="{0.45 + j / 40:.2f}">'
                f'<animate attributeName="height" values="{hv}" dur="{dur:.2f}s" repeatCount="indefinite"/>'
                f'<animate attributeName="y" values="{yv}" dur="{dur:.2f}s" repeatCount="indefinite"/></rect>'
            )
        if state == "PRIMARY":
            # htop's "selected row": the focused process gets the highlight bar
            stripe = (
                f'<rect x="14" y="{y - 17}" width="{w - 28}" height="{lh}" fill="#fbbf24" fill-opacity=".13"/>'
                f'<rect x="14" y="{y - 17}" width="3" height="{lh}" fill="#fbbf24"/>'
            )
        elif i % 2 == 0:
            stripe = f'<rect x="14" y="{y - 17}" width="{w - 28}" height="{lh}" fill="#ffffff" fill-opacity=".025"/>'
        else:
            stripe = ""
        user_c = "#f87171" if user == "root" else "#93c5fd"
        body.append(
            f'{stripe}<g font-family="{MONO}" font-size="13">'
            f'<text x="26" y="{y}" fill="{MUTED}">{pid}</text>'
            f'<text x="72" y="{y}" fill="{user_c}">{user}</text>'
            f'<text x="128" y="{y}" fill="{TEXT}" font-weight="600">{esc(proc)}</text>'
            f'<text x="348" y="{y}" fill="#334155">[</text>'
            f'<text x="492" y="{y}" fill="#334155">]</text>'
            f'<text x="516" y="{y}" fill="{color}" font-weight="700">{state}</text>'
            f'<text x="626" y="{y}" fill="{MUTED}">{esc(note)}</text></g>'
            + "".join(bars)
        )

    keys = [("F1", "Hire"), ("F2", "Freelance"), ("F3", "Talk"), ("F4", "Topmate"), ("F5", "matriXO"), ("F10", "Quit (never)")]
    kx, key_svg = 18, []
    fy = h - 22
    for k, label in keys:
        kw = len(k) * 8.2 + 4
        lw = len(label) * 8.2 + 12
        key_svg.append(
            f'<text x="{kx}" y="{fy}" font-family="{MONO}" font-size="13" font-weight="700" fill="{TEXT}">{k}</text>'
            f'<rect x="{kx + kw:.1f}" y="{fy - 14}" width="{lw:.1f}" height="19" fill="{ACCENT}" fill-opacity=".9"/>'
            f'<text x="{kx + kw + 6:.1f}" y="{fy}" font-family="{MONO}" font-size="13" font-weight="700" fill="#03040b">{label}</text>'
        )
        kx += kw + lw + 10

    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="What I am doing now, shown as htop: Amazon ROC Specialist (primary), matriXO, afterself, automapp, DevAgentic, Topmate, learning WebGL and agent evaluation, open to freelance">
  <defs>
    <clipPath id="win"><rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="12"/></clipPath>
    <linearGradient id="edge" x1="0" x2="1"><stop offset="0" stop-color="{ACCENT}"/><stop offset=".5" stop-color="{ACCENT2}"/><stop offset="1" stop-color="{DEEP}"/></linearGradient>
    {SCANLINES_DEFS}
  </defs>
  <style>
    .blink {{ animation: blink 1s steps(1) infinite; }}
    @keyframes blink {{ 50% {{ opacity: 0; }} }}
  </style>
  <rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="12" fill="#060a14" stroke="url(#edge)" stroke-width="1.5"/>
  <g font-family="{MONO}" font-size="13">
    <text x="26" y="34" fill="{ACCENT}" font-weight="700">shiva-os</text>
    <text x="104" y="34" fill="{MUTED}">htop &#8212; what's running right now</text>
    <circle cx="{w - 120}" cy="30" r="4" fill="#4ade80"><animate attributeName="opacity" values="1;.25;1" dur="1.4s" repeatCount="indefinite"/></circle>
    <text x="{w - 108}" y="34" fill="#86efac">uptime 2023&#8594;</text>
    <text x="26" y="58" fill="{MUTED}">Tasks: <tspan fill="{TEXT}" font-weight="700">{len(rows)}</tspan>  <tspan fill="#334155">|</tspan>  {esc(summary)}  <tspan fill="#334155">|</tspan>  load: <tspan fill="{ACCENT2}">building</tspan>  <tspan fill="#334155">|</tspan>  host: hyderabad-in</text>
  </g>
  <rect x="14" y="70" width="{w - 28}" height="22" fill="{ACCENT}"/>
  <g font-family="{MONO}" font-size="13" font-weight="700" fill="#03040b">
    <text x="26" y="86">PID</text><text x="72" y="86">USER</text><text x="128" y="86">PROCESS</text>
    <text x="348" y="86">ACTIVITY</text><text x="516" y="86">STATE</text><text x="626" y="86">NOTE</text>
  </g>
  {''.join(body)}
  <line x1="14" y1="{h - 44}" x2="{w - 14}" y2="{h - 44}" stroke="#1e293b"/>
  {''.join(key_svg)}
  <rect class="blink" x="{kx + 4:.1f}" y="{fy - 13}" width="8" height="16" fill="{ACCENT}"/>
  <g clip-path="url(#win)">{_scanlines(w, h)}</g>
</svg>
"""


def render_timeline(data: dict) -> str:
    """Career as `git log --graph`. Main branch is the job history with Amazon
    at HEAD; matriXO is a long-running branch that never merged (still
    running); KPRIT branches off at the root and merges back as `graduated`.
    Commits replay bottom-up, the way the history was actually written."""
    w = 1000
    top, step = 84, 36
    X0, X1, X2 = 52, 84, 116                 # lanes: main, matriXO, kprit
    C0, C1, C2 = "#fbbf24", "#c084fc", ACCENT
    green, yellow = "#4ade80", "#fde047"

    rows = [
        # lane, refs, message, date, kind
        (0, [("HEAD -> primary", ACCENT), ("amazon", green)], "feat(career): ROC Specialist @ Amazon", "Oct 2026 → now", "head"),
        (0, [], "feat: Tech & Media Team Ambassador @ Dell Technologies India", "Mar–Jun 2026", "commit"),
        (0, [("tag: graduated", yellow)], "merge: B.Tech CSE (AI & ML) @ KPRIT", "May 2026", "merge"),
        (0, [], "feat: Media & Marketing @ Student Tribe · Prost. Campus Hero", "2025", "commit"),
        (0, [], "feat: AI Intern Trainee @ Intel® Unnati", "Apr–Jul 2024", "commit"),
        (0, [], "perf: Intern @ TurboHire · +20% operational efficiency", "2024", "commit"),
        (0, [], "feat: Core Team @ Wission Talks", "2024", "commit"),
        (0, [], "feat: Technical Lead @ OSSEB · IoT / Arduino", "Oct 2023 – Mar 2024", "commit"),
        (1, [("matriXO", green)], "init(matriXO): Founder & Product Engineer · still running", "2023 → now", "branch"),
        (0, [("kprit", green)], "init: B.Tech CSE (AI & ML) @ KPRIT", "Nov 2022", "root"),
    ]
    n = len(rows)
    y = lambda i: top + i * step                                  # noqa: E731
    h = y(n - 1) + 40
    lane_x = (X0, X1, X2)
    lane_c = (C0, C1, C2)

    # Branch geometry
    main_path = f"M{X0} {y(n - 1)} V{y(0)}"
    edu_path = (
        f"M{X0} {y(n - 1)} C{X0} {y(n - 1) - 16} {X2} {y(n - 1) - 16} {X2} {y(n - 1) - 30} "
        f"V{y(2) + 30} C{X2} {y(2) + 16} {X0} {y(2) + 16} {X0} {y(2)}"
    )
    mtx_path = (
        f"M{X0} {y(n - 1)} C{X0} {y(n - 1) - 18} {X1} {y(n - 2) + 18} {X1} {y(n - 2)} V{top - 34}"
    )

    def draw(path: str, color: str, delay: float) -> str:
        return (
            f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round" '
            f'pathLength="100" stroke-dasharray="100" stroke-dashoffset="100" class="draw" '
            f'style="animation-delay:{delay:.2f}s"/>'
        )

    graph = [
        draw(edu_path, C2, 0.2),
        draw(mtx_path, C1, 0.35),
        draw(main_path, C0, 0.1),
        # matriXO never merged: keep data flowing up its lane
        f'<path d="M{X1} {y(n - 2)} V{top - 34}" fill="none" stroke="#f5d0fe" stroke-width="2" '
        f'stroke-dasharray="3 14" stroke-linecap="round">'
        f'<animate attributeName="stroke-dashoffset" values="0;-34" dur="1.1s" repeatCount="indefinite"/></path>',
    ]

    body = []
    for i, (lane, refs, msg, date, kind) in enumerate(rows):
        yy = y(i)
        cx, color = lane_x[lane], lane_c[lane]
        delay = 0.35 + (n - 1 - i) * 0.17
        sha = hashlib.sha1(msg.encode("utf-8")).hexdigest()[:7]

        if kind == "head":
            node = (
                f'<circle cx="{cx}" cy="{yy}" r="9" fill="none" stroke="{color}" stroke-width="2">'
                f'<animate attributeName="r" values="9;20" dur="2s" repeatCount="indefinite"/>'
                f'<animate attributeName="stroke-opacity" values=".8;0" dur="2s" repeatCount="indefinite"/></circle>'
                f'<circle cx="{cx}" cy="{yy}" r="8" fill="{color}"/>'
                f'<circle cx="{cx}" cy="{yy}" r="3" fill="#05070f"/>'
            )
        elif kind == "merge":
            node = (
                f'<circle cx="{cx}" cy="{yy}" r="7.5" fill="#05070f" stroke="{C2}" stroke-width="2.4"/>'
                f'<circle cx="{cx}" cy="{yy}" r="3.4" fill="{color}"/>'
            )
        else:
            node = f'<circle cx="{cx}" cy="{yy}" r="6" fill="#05070f" stroke="{color}" stroke-width="2.6"/>'

        hl = ""
        if kind == "head":
            hl = (
                f'<rect x="14" y="{yy - 17}" width="{w - 28}" height="34" rx="6" fill="{C0}" fill-opacity=".09"/>'
                f'<rect x="14" y="{yy - 17}" width="3" height="34" rx="1.5" fill="{C0}"/>'
            )

        tx = 152
        parts = [f'<text x="{tx}" y="{yy + 4.5}" font-family="{MONO}" font-size="13" fill="#ca8a04">{sha}</text>']
        tx += 7 * 7.83 + 12
        for label, rc in refs:
            pw = len(label) * 7.1 + 16
            parts.append(
                f'<rect x="{tx:.1f}" y="{yy - 9.5}" width="{pw:.1f}" height="19" rx="9.5" fill="{rc}" fill-opacity=".14" stroke="{rc}" stroke-opacity=".9"/>'
                f'<text x="{tx + pw / 2:.1f}" y="{yy + 4}" text-anchor="middle" font-family="{MONO}" font-size="11.5" font-weight="700" fill="{rc}">{esc(label)}</text>'
            )
            tx += pw + 7
        if refs:
            tx += 5
        weight = ' font-weight="700"' if kind == "head" else ""
        msg_c = "#ffffff" if kind == "head" else TEXT
        parts.append(
            f'<text x="{tx:.1f}" y="{yy + 4.5}" font-family="{MONO}" font-size="13"{weight} fill="{msg_c}">{esc(msg)}</text>'
        )
        date_c = C0 if kind == "head" else MUTED
        parts.append(
            f'<text x="{w - 26}" y="{yy + 4.5}" text-anchor="end" font-family="{MONO}" font-size="12" fill="{date_c}">{esc(date)}</text>'
        )
        body.append(f'<g class="row" style="animation-delay:{delay:.2f}s">{hl}{node}{"".join(parts)}</g>')

    legend = "".join(
        f'<circle cx="{lx}" cy="30" r="4.5" fill="{c}"/>'
        f'<text x="{lx + 10}" y="34" font-family="{MONO}" font-size="11" fill="{MUTED}">{t}</text>'
        for lx, c, t in ((w - 250, C0, "main"), (w - 196, C1, "matriXO"), (w - 112, C2, "kprit"))
    )

    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Career as a git graph. HEAD: ROC Specialist at Amazon, Oct 2026 to now (primary). Earlier: Dell Technologies India ambassador, graduated B.Tech CSE (AI and ML) from KPRIT in May 2026, Student Tribe, Intel Unnati, TurboHire, Wission Talks, OSSEB. matriXO, founded 2023, is a long-running branch that is still running.">
  <defs>
    <linearGradient id="fadeup" x1="0" y1="1" x2="0" y2="0">
      <stop offset="0" stop-color="#05070f" stop-opacity="0"/><stop offset="1" stop-color="#05070f"/>
    </linearGradient>
  </defs>
  <style>
    .draw {{ animation: draw 1.8s ease-out forwards; }}
    @keyframes draw {{ to {{ stroke-dashoffset: 0; }} }}
    .row {{ opacity: 0; animation: pop .5s ease-out forwards; }}
    @keyframes pop {{ from {{ opacity: 0; transform: translateX(-10px); }} to {{ opacity: 1; transform: translateX(0); }} }}
  </style>
  {hud_frame(w, h, "git log --graph --oneline --career", title_y=34).replace('&#9613; git', '&#9613; $ git')}
  {legend}
  {''.join(graph)}
  <rect x="{X1 - 8}" y="{top - 40}" width="16" height="22" fill="url(#fadeup)"/>
  <text x="{X1 + 12}" y="{top - 24}" font-family="{MONO}" font-size="10.5" fill="{C1}">&#8593; still running</text>
  {''.join(body)}
</svg>
"""


def render_divider(data: dict) -> str:
    """Section break: a neon rail with a data packet running along it."""
    w, h = 1000, 30
    mid = h / 2
    ticks = "".join(
        f'<rect x="{x}" y="{mid - 3}" width="1" height="6" fill="{ACCENT}" fill-opacity=".25"/>'
        for x in range(40, w - 39, 40)
    )
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="section divider">
  <defs>
    <linearGradient id="rail" x1="0" x2="1">
      <stop offset="0" stop-color="{ACCENT}" stop-opacity="0"/><stop offset=".2" stop-color="{ACCENT}" stop-opacity=".7"/>
      <stop offset=".8" stop-color="{ACCENT2}" stop-opacity=".7"/><stop offset="1" stop-color="{ACCENT2}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="packet" x1="0" x2="1">
      <stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".85" stop-color="#e0f2fe"/><stop offset="1" stop-color="#fff"/>
    </linearGradient>
    <filter id="pg" x="-20%" y="-300%" width="140%" height="700%"><feGaussianBlur stdDeviation="2.2"/></filter>
  </defs>
  <rect x="0" y="{mid - 0.6}" width="{w}" height="1.2" fill="url(#rail)"/>
  {ticks}
  <g>
    <rect x="-120" y="{mid - 1.5}" width="120" height="3" rx="1.5" fill="url(#packet)" filter="url(#pg)"/>
    <rect x="-120" y="{mid - 1}" width="120" height="2" rx="1" fill="url(#packet)"/>
    <animateTransform attributeName="transform" type="translate" values="0 0;{w + 120} 0" dur="3.4s" repeatCount="indefinite"/>
  </g>
  <rect x="{w / 2 - 5}" y="{mid - 5}" width="10" height="10" fill="#060a14" stroke="{ACCENT2}" stroke-width="1.4" transform="rotate(45 {w / 2} {mid})">
    <animate attributeName="stroke" values="{ACCENT2};{ACCENT};{ACCENT2}" dur="3.4s" repeatCount="indefinite"/>
  </rect>
</svg>
"""


DEPLOYS = [
    # name, domain, kind, stack
    ("Phone Revive", "phonerevive.in", "client", "Next.js · Sheets DB"),
    ("VIPL Constructions", "viplconstructions.com", "client", "React · Vite"),
    ("Talikota Hari Krishna", "talikotaharikrishna.com", "client", "React · Vite · te/en"),
    ("iTDP Telangana", "itdptelangana.com", "client", "React · Vite · te/en"),
    ("Afterself", "afterself-pink.vercel.app", "product", "Next.js · Claude"),
    ("matriXO", "matrixo.in", "product", "Next.js · Firebase"),
    ("BookADev", "matrixo-ondemand.vercel.app", "product", "Next.js"),
    ("pAIr", "pair-code-unnati-proj.vercel.app", "product", "FastAPI · Gemini"),
    ("ScanSeq", "scanseqjs.vercel.app", "lab", "Web Audio · camera"),
    ("NEXUS", "realtime-3d-moving-model-ai.vercel.app", "lab", "Three.js · MediaPipe"),
    ("Tetris 3D", "tetris-3d-game.vercel.app", "lab", "3D · leaderboard"),
    ("Invoice dApp", "infinova-hackathon.vercel.app", "lab", "Algorand"),
    ("Snake", "snake-game-beige-mu.vercel.app", "lab", "Canvas"),
]


def render_deploys(data: dict) -> str:
    """Everything live, as a production deploy board. Client sites first,
    because that is what someone hiring a freelancer wants to see."""
    w = 1000
    top, step = 96, 29
    n = len(DEPLOYS)
    h = top + n * step + 46
    kind_c = {"client": "#4ade80", "product": ACCENT, "lab": "#c084fc"}
    cols = (("NAME", 52), ("DOMAIN", 236), ("KIND", 580), ("STACK", 672), ("STATUS", 976))

    head = "".join(
        f'<text x="{x}" y="{top - 18}" font-family="{MONO}" font-size="10.5" letter-spacing="1.2" '
        f'fill="{MUTED}"{" text-anchor=" + chr(34) + "end" + chr(34) if c == "STATUS" else ""}>{c}</text>'
        for c, x in cols
    )
    rows = []
    for i, (name, dom, kind, stack) in enumerate(DEPLOYS):
        y = top + i * step
        kc = kind_c[kind]
        delay = 0.25 + i * 0.12
        band = (
            f'<rect x="20" y="{y - 18}" width="{w - 40}" height="{step - 2}" rx="5" fill="#ffffff" fill-opacity=".025"/>'
            if i % 2 == 0 else ""
        )
        rows.append(
            f'<g class="row" style="animation-delay:{delay:.2f}s">{band}'
            f'<circle cx="36" cy="{y - 4.5}" r="3.6" fill="{kc}">'
            f'<animate attributeName="opacity" values="1;.35;1" dur="2.4s" begin="{(i * 0.37) % 2.4:.2f}s" repeatCount="indefinite"/></circle>'
            f'<text x="52" y="{y}" font-family="{MONO}" font-size="13" font-weight="700" fill="{TEXT}">{esc(name)}</text>'
            f'<text x="236" y="{y}" font-family="{MONO}" font-size="12.5" fill="{ACCENT}">{esc(dom)}</text>'
            f'<text x="580" y="{y}" font-family="{MONO}" font-size="12" fill="{kc}">{kind}</text>'
            f'<text x="672" y="{y}" font-family="{MONO}" font-size="12" fill="{MUTED}">{esc(stack)}</text>'
            f'<text x="976" y="{y}" text-anchor="end" font-family="{MONO}" font-size="12" font-weight="700" fill="#4ade80">&#9679; live</text>'
            f'</g>'
        )
    counts = {k: sum(1 for d in DEPLOYS if d[2] == k) for k in kind_c}
    foot = (
        f'<text x="24" y="{h - 18}" font-family="{MONO}" font-size="11.5" fill="{MUTED}">'
        f'{n} production deployments · {counts["client"]} client · {counts["product"]} product · {counts["lab"]} lab'
        f'<tspan fill="{ACCENT2}">  ·  your site could be row {n + 1}</tspan></text>'
        f'<rect x="{w - 34}" y="{h - 30}" width="8" height="14" fill="{ACCENT}">'
        f'<animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.5;.5;1" dur="1.1s" repeatCount="indefinite"/></rect>'
    )
    return f"""
<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Live production deployments: {n} sites. Client work: phonerevive.in, viplconstructions.com, talikotaharikrishna.com, itdptelangana.com. Products: Afterself, matriXO, BookADev, pAIr. Lab: ScanSeq, NEXUS, Tetris 3D, Invoice dApp, Snake.">
  <style>
    .row {{ opacity: 0; animation: in .45s ease-out forwards; }}
    @keyframes in {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: translateY(0); }} }}
  </style>
  {hud_frame(w, h, "vercel ls --prod --all-clients", sub="every row is a real domain you can open right now", title_y=30)}
  {head}
  {''.join(rows)}
  {foot}
</svg>
"""


def main() -> int:
    print(f"Fetching GitHub data for @{USER} ...")
    try:
        data = fetch_profile()
    except urllib.error.HTTPError as exc:
        print(f"GitHub API error: {exc.code} {exc.reason}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"Network error: {exc.reason}", file=sys.stderr)
        return 1

    print(
        f"  {data['contributions']:,} contributions | {data['prs']} PRs | "
        f"{data['owned_repos']} authored repos | {len(data['languages'])} languages"
    )

    print("Rendering assets ...")
    write("header.svg", render_header(data))
    write("typing.svg", render_typing(data))
    write("stats.svg", render_stats(data))
    write("languages.svg", render_languages(data))
    write("activity.svg", render_activity(data))
    write("footer.svg", render_footer(data))
    write("orbit.svg", render_orbit(data))
    write("processes.svg", render_processes(data))
    write("divider.svg", render_divider(data))
    write("timeline.svg", render_timeline(data))
    write("deploys.svg", render_deploys(data))
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
