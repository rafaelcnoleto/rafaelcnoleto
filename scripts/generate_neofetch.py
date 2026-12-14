#!/usr/bin/env python3
"""Generate Light and Dark Mode neofetch SVG cards for a GitHub Profile README."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

FONT_FAMILY = (
    "'JetBrains Mono', 'Fira Code', ui-monospace, "
    "SFMono-Regular, Menlo, Consolas, monospace"
)

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "bg": "#0d1117",
        "titlebar": "#161b22",
        "border": "#30363d",
        "fg": "#c9d1d9",
        "muted": "#8b949e",
        "accent": "#58a6ff",
        "accent2": "#3fb950",
        "ascii": "#58a6ff",
        "ascii_alt": "#79c0ff",
        "ascii_colors": {
            "S": "#c9d1d9",
            "B": "#388bfd",
            "G": "#e3b341",
            "R": "#f85149",
        },
        "palette_row1": [
            "#21262d",
            "#ff7b72",
            "#3fb950",
            "#d29922",
            "#58a6ff",
            "#bc8cff",
            "#39c5cf",
            "#b1bac4",
        ],
        "palette_row2": [
            "#6e7681",
            "#ffa198",
            "#56d364",
            "#e3b341",
            "#79c0ff",
            "#d2a8ff",
            "#56d4dd",
            "#f0f6fc",
        ],
    },
    "light": {
        "bg": "#ffffff",
        "titlebar": "#f6f8fa",
        "border": "#d0d7de",
        "fg": "#24292f",
        "muted": "#57606a",
        "accent": "#0969da",
        "accent2": "#1a7f37",
        "ascii": "#0969da",
        "ascii_alt": "#0550ae",
        "ascii_colors": {
            "S": "#57606a",
            "B": "#0969da",
            "G": "#9a6700",
            "R": "#cf222e",
        },
        "palette_row1": [
            "#24292f",
            "#cf222e",
            "#1a7f37",
            "#9a6700",
            "#0969da",
            "#8250df",
            "#1b7c83",
            "#6e7781",
        ],
        "palette_row2": [
            "#57606a",
            "#fa4549",
            "#2da44e",
            "#bf8700",
            "#218bff",
            "#a475f9",
            "#3192aa",
            "#d0d7de",
        ],
    },
}

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    name
    createdAt
    avatarUrl
    followers {
      totalCount
    }
    following {
      totalCount
    }
    allPublicRepos: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
    }
    ownedRepos: repositories(
      first: 100
      ownerAffiliations: OWNER
      privacy: PUBLIC
      isFork: false
      orderBy: { field: UPDATED_AT, direction: DESC }
    ) {
      nodes {
        name
        stargazerCount
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
    }
  }
}
"""


def xml_text(value: str) -> str:
    """Escape text safely for XML attributes and elements."""
    return escape(value, {'"': "&quot;", "'": "&apos;"})


def truncate(text: str, max_len: int) -> str:
    """Truncate text cleanly to prevent SVG horizontal overflow."""
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    return text[: max_len - 3].rstrip() + "..."


def compute_uptime(created_at: str) -> str:
    """Compute human-readable account uptime in years and months (UTC)."""
    try:
        dt = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return "unknown"

    now = datetime.now(timezone.utc)
    months_total = (now.year - dt.year) * 12 + (now.month - dt.month)
    if now.day < dt.day:
        months_total -= 1
    months_total = max(0, months_total)
    years, months = divmod(months_total, 12)

    parts: list[str] = []
    if years:
        parts.append(f"{years} year" + ("s" if years != 1 else ""))
    if months or not parts:
        parts.append(f"{months} month" + ("s" if months != 1 else ""))
    return ", ".join(parts)


def http_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
    timeout: int = 10,
) -> Any:
    """Perform an HTTP GET/POST JSON request using urllib."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_graphql_stats(username: str, token: str) -> dict[str, Any]:
    """Fetch live user and contribution stats via GitHub GraphQL API."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "rafaelcnoleto-neofetch",
    }
    resp = http_json(
        "https://api.github.com/graphql",
        headers=headers,
        payload={"query": GRAPHQL_QUERY, "variables": {"login": username}},
        timeout=12,
    )
    if resp.get("errors"):
        raise RuntimeError(f"GraphQL errors: {resp['errors']}")
    user = (resp.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' not found in GraphQL response")

    nodes = (user.get("ownedRepos") or {}).get("nodes") or []
    total_stars = sum(int(node.get("stargazerCount") or 0) for node in nodes)

    lang_bytes: dict[str, int] = {}
    for node in nodes:
        edges = (node.get("languages") or {}).get("edges") or []
        for edge in edges:
            lang_name = ((edge.get("node") or {}).get("name") or "").strip()
            size = int(edge.get("size") or 0)
            if lang_name and size > 0:
                lang_bytes[lang_name] = lang_bytes.get(lang_name, 0) + size

    total_bytes = sum(lang_bytes.values()) or 1
    top_languages = [
        {"name": name, "pct": round(size * 100.0 / total_bytes, 1)}
        for name, size in sorted(lang_bytes.items(), key=lambda item: -item[1])[:4]
    ]

    contrib = user.get("contributionsCollection") or {}
    commits_last_year = int(contrib.get("totalCommitContributions") or 0) + int(
        contrib.get("restrictedContributionsCount") or 0
    )

    created_at = user.get("createdAt") or ""
    return {
        "source": "graphql",
        "name": user.get("name"),
        "avatar_url": user.get("avatarUrl"),
        "created_at": created_at,
        "uptime": compute_uptime(created_at),
        "public_repos": int((user.get("allPublicRepos") or {}).get("totalCount") or 0),
        "commits_last_year": commits_last_year,
        "total_stars": total_stars,
        "followers": int((user.get("followers") or {}).get("totalCount") or 0),
        "following": int((user.get("following") or {}).get("totalCount") or 0),
        "top_languages": top_languages,
    }


def fetch_rest_stats(username: str, fallback: dict[str, Any]) -> dict[str, Any]:
    """Fetch public profile and repo metrics via unauthenticated GitHub REST API."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "rafaelcnoleto-neofetch",
    }
    user = http_json(f"https://api.github.com/users/{username}", headers=headers, timeout=6)
    repos = http_json(
        f"https://api.github.com/users/{username}/repos?per_page=100&type=owner",
        headers=headers,
        timeout=6,
    )

    non_fork = [r for r in repos if not r.get("fork") and r.get("name") != username]
    total_stars = sum(int(r.get("stargazers_count") or 0) for r in repos)

    lang_counts: dict[str, int] = {}
    for repo in non_fork:
        lang = repo.get("language")
        if lang:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1

    total_counted = sum(lang_counts.values()) or 1
    top_languages = [
        {"name": name, "pct": round(count * 100.0 / total_counted, 1)}
        for name, count in sorted(lang_counts.items(), key=lambda item: -item[1])[:4]
    ]
    if not top_languages:
        top_languages = fallback.get("top_languages") or []

    created_at = user.get("created_at") or fallback.get("created_at", "")
    return {
        "source": "rest",
        "name": user.get("name"),
        "avatar_url": user.get("avatar_url"),
        "created_at": created_at,
        "uptime": compute_uptime(created_at),
        "public_repos": int(user.get("public_repos") or fallback.get("public_repos", 0)),
        "commits_last_year": fallback.get("commits_last_year"),
        "total_stars": total_stars,
        "followers": int(user.get("followers") or fallback.get("followers", 0)),
        "following": int(user.get("following") or fallback.get("following", 0)),
        "top_languages": top_languages,
    }


def build_fallback_stats(fallback: dict[str, Any], avatar_url: str | None) -> dict[str, Any]:
    """Build stats dictionary from config.json fallback_stats for offline preview."""
    created_at = str(fallback.get("created_at") or "")
    return {
        "source": "fallback",
        "name": None,
        "avatar_url": avatar_url,
        "created_at": created_at,
        "uptime": compute_uptime(created_at),
        "public_repos": int(fallback.get("public_repos") or 0),
        "commits_last_year": fallback.get("commits_last_year"),
        "total_stars": int(fallback.get("total_stars") or 0),
        "followers": int(fallback.get("followers") or 0),
        "following": int(fallback.get("following") or 0),
        "top_languages": fallback.get("top_languages") or [],
    }


def fetch_github_stats(
    username: str,
    token: str,
    fallback: dict[str, Any],
    default_avatar_url: str | None,
    offline: bool = False,
) -> dict[str, Any]:
    """Resolve GitHub metrics with GraphQL -> REST -> local fallback cascade."""
    if offline:
        print("[info] Running in --offline preview mode using config.json fallback_stats.")
        return build_fallback_stats(fallback, default_avatar_url)

    if token:
        try:
            stats = fetch_graphql_stats(username, token)
            print(f"[info] Loaded live GraphQL metrics for '{username}'.")
            return stats
        except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError) as exc:
            print(f"[warn] GraphQL request failed ({exc}); falling back to public REST API.")
    else:
        print("[info] GITHUB_TOKEN not set; attempting public REST API preview.")

    try:
        stats = fetch_rest_stats(username, fallback)
        print(f"[info] Loaded public REST metrics for '{username}'.")
        return stats
    except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError) as exc:
        print(f"[warn] REST API unavailable ({exc}); using config.json fallback_stats.")
        return build_fallback_stats(fallback, default_avatar_url)


def normalize_ascii_lines(lines: list[str], width: int) -> list[str]:
    """Pad or trim ASCII art lines to uniform width."""
    if not lines:
        return [" " * width]
    target_w = max(width, max(len(line) for line in lines))
    return [line.ljust(target_w)[:target_w] for line in lines]


def image_bytes_to_ascii(
    image_bytes: bytes,
    width: int,
    height: int,
    charset: str,
    invert: bool,
) -> list[str]:
    """Convert raw image bytes into a fixed-dimension ASCII art block."""
    from PIL import Image

    chars = charset if charset else "@%#*+=-:. "
    if invert:
        chars = chars[::-1]

    with Image.open(io.BytesIO(image_bytes)) as img:
        gray = img.convert("L").resize((width, height), Image.Resampling.LANCZOS)
        pixels = list(gray.getdata())

    lines: list[str] = []
    max_idx = len(chars) - 1
    for row in range(height):
        row_pixels = pixels[row * width : (row + 1) * width]
        line = "".join(chars[(px * max_idx) // 255] for px in row_pixels)
        lines.append(line)
    return lines


def get_ascii_art(
    config: dict[str, Any],
    stats: dict[str, Any],
    repo_root: Path,
    theme_mode: str,
    ascii_mode_override: str | None = None,
    offline: bool = False,
) -> list[str]:
    """Return ASCII art lines according to configured ascii_mode."""
    mode = (ascii_mode_override or config.get("ascii_mode") or "static").strip().lower()
    width = int(config.get("ascii_width") or 34)
    height = int(config.get("ascii_height") or 23)
    charset = str(config.get("ascii_charset") or "@%#*+=-:. ")
    static_lines = list(config.get("static_ascii") or [])

    if mode == "static":
        return normalize_ascii_lines(static_lines, width)

    if mode not in {"avatar", "avatar_github"}:
        print(f"[warn] Unknown ascii_mode '{mode}'; falling back to static_ascii.")
        return normalize_ascii_lines(static_lines, width)

    try:
        import PIL.Image  # noqa: F401
    except ImportError:
        print("[warn] Pillow not installed; falling back to static_ascii.")
        return normalize_ascii_lines(static_lines, width)

    avatar_rel = str(config.get("avatar_path") or "assets/avatar.png")
    avatar_file = repo_root / avatar_rel
    avatar_url = stats.get("avatar_url") or config.get("avatar_url")
    image_bytes: bytes | None = None

    if mode == "avatar" and avatar_file.is_file():
        image_bytes = avatar_file.read_bytes()
    elif not offline and avatar_url:
        try:
            req = urllib.request.Request(
                str(avatar_url), headers={"User-Agent": "rafaelcnoleto-neofetch"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                image_bytes = resp.read()
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            print(f"[warn] Could not fetch avatar from URL ({exc}).")
            if avatar_file.is_file():
                image_bytes = avatar_file.read_bytes()
    elif avatar_file.is_file():
        image_bytes = avatar_file.read_bytes()

    if not image_bytes:
        print("[warn] Avatar image unavailable; falling back to static_ascii.")
        return normalize_ascii_lines(static_lines, width)

    # On dark background, bright pixels should use dense chars; on light, invert.
    invert = theme_mode == "dark"
    return image_bytes_to_ascii(image_bytes, width, height, charset, invert=invert)


def format_top_languages(top_languages: list[dict[str, Any]]) -> str:
    """Format top languages list for compact display."""
    if not top_languages:
        return "N/A"
    parts = [f"{item['name']} {item['pct']}%" for item in top_languages[:3]]
    return " · ".join(parts)


def build_info_rows(config: dict[str, Any], stats: dict[str, Any]) -> list[tuple[str, str]]:
    """Build ordered (label, value) rows for the neofetch info panel."""
    name = str(config.get("name") or stats.get("name") or config.get("username") or "")
    title = str(config.get("title") or "")
    focus = str(config.get("focus") or "")
    interests = str(config.get("interests") or "")
    sec_tools = ", ".join(config.get("sec_tools") or [])
    languages = ", ".join(config.get("languages") or [])
    dev_tools = ", ".join(config.get("dev_tools") or config.get("tools") or [])

    commits_val = stats.get("commits_last_year")
    if commits_val is None:
        commits_str = "Sync via Action (needs token)"
    else:
        commits_str = f"{int(commits_val):,} (last year)"

    rows: list[tuple[str, str]] = [
        ("Name", name),
        ("Role", title),
        ("Focus", focus),
        ("SecTools", sec_tools),
        ("Languages", languages),
        ("DevTools", dev_tools),
        ("Interests", interests),
        ("__DIVIDER__", "GitHub Metrics"),
        ("Uptime", str(stats.get("uptime") or "unknown")),
        ("Repos", f"{int(stats.get('public_repos') or 0)} public"),
        ("Commits", commits_str),
        ("Stars", f"{int(stats.get('total_stars') or 0)} total"),
        (
            "Followers",
            f"{int(stats.get('followers') or 0)} followers · {int(stats.get('following') or 0)} following",
        ),
        ("Top Langs", format_top_languages(stats.get("top_languages") or [])),
    ]
    return [(k, v) for k, v in rows if v or k == "__DIVIDER__"]


def render_colored_ascii_line(
    line: str,
    color_line: str | None,
    color_map: dict[str, str],
    default_color: str,
) -> str:
    """Render an ASCII art line with grouped <tspan> color runs when color codes are provided."""
    if not color_line:
        return xml_text(line)

    padded_colors = color_line.ljust(len(line))[: len(line)]
    spans: list[str] = []
    run_color: str | None = None
    run_chars: list[str] = []

    for ch, code in zip(line, padded_colors):
        resolved = color_map.get(code, default_color) if ch != " " else default_color
        if run_color is None:
            run_color = resolved
            run_chars = [ch]
        elif resolved == run_color or ch == " ":
            run_chars.append(ch)
        else:
            spans.append(f'<tspan fill="{run_color}">{xml_text("".join(run_chars))}</tspan>')
            run_color = resolved
            run_chars = [ch]

    if run_chars and run_color is not None:
        spans.append(f'<tspan fill="{run_color}">{xml_text("".join(run_chars))}</tspan>')

    return "".join(spans)


def render_svg(
    config: dict[str, Any],
    stats: dict[str, Any],
    ascii_lines: list[str],
    theme_name: str,
    ascii_color_lines: list[str] | None = None,
) -> str:
    """Render a Camo-safe pure SVG neofetch terminal card."""
    t = THEMES[theme_name]
    username = str(config.get("username") or "user")
    host = str(config.get("host") or "github")
    header_id = f"{username}@{host}"
    window_title = f"{header_id}: ~ — neofetch"

    info_rows = build_info_rows(config, stats)

    svg_width = 920
    ascii_x = 26
    info_x = 344
    start_y = 94
    ascii_start_y = 92
    ascii_line_step = 16
    line_step = 20

    ascii_bottom = ascii_start_y + max(0, len(ascii_lines) - 1) * ascii_line_step
    # Header + separator + info_rows + gap + 2 palette rows
    info_line_count = 2 + len(info_rows)
    info_text_bottom = start_y + (info_line_count - 1) * line_step
    palette_y1 = info_text_bottom + 18
    palette_y2 = palette_y1 + 18
    palette_bottom = palette_y2 + 14

    svg_height = max(ascii_bottom + 24, palette_bottom + 24)

    lines_out: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="0 0 {svg_width} {svg_height}" width="100%" '
            f'role="img" aria-label="{xml_text(header_id)} GitHub neofetch profile">'
        ),
        "  <defs>",
        "    <style>",
        (
            "      text { "
            f"font-family: {FONT_FAMILY}; "
            "font-size: 13.5px; "
            "}"
        ),
        "      .title { font-size: 12.5px; font-weight: 600; }",
        "      .bold { font-weight: 700; }",
        "      .ascii { font-size: 13px; font-weight: 600; }",
        "    </style>",
        "  </defs>",
        "",
        "  <!-- Terminal window -->",
        (
            f'  <rect x="1" y="1" width="{svg_width - 2}" height="{svg_height - 2}" '
            f'rx="12" ry="12" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1.5"/>'
        ),
        (
            f'  <path d="M 1 13 A 12 12 0 0 1 13 1 L {svg_width - 13} 1 '
            f'A 12 12 0 0 1 {svg_width - 1} 13 L {svg_width - 1} 36 L 1 36 Z" '
            f'fill="{t["titlebar"]}"/>'
        ),
        (
            f'  <line x1="1" y1="36" x2="{svg_width - 1}" y2="36" '
            f'stroke="{t["border"]}" stroke-width="1"/>'
        ),
        "",
        "  <!-- Window controls -->",
        '  <circle cx="22" cy="18.5" r="6" fill="#ff5f56"/>',
        '  <circle cx="42" cy="18.5" r="6" fill="#ffbd2e"/>',
        '  <circle cx="62" cy="18.5" r="6" fill="#27c93f"/>',
        (
            f'  <text x="{svg_width // 2}" y="23" text-anchor="middle" '
            f'class="title" fill="{t["muted"]}" xml:space="preserve">'
            f"{xml_text(window_title)}</text>"
        ),
        "",
        "  <!-- Command prompt -->",
        (
            f'  <text x="{ascii_x}" y="62" xml:space="preserve">'
            f'<tspan class="bold" fill="{t["accent2"]}">{xml_text(header_id)}</tspan>'
            f'<tspan fill="{t["muted"]}">:</tspan>'
            f'<tspan class="bold" fill="{t["accent"]}">~</tspan>'
            f'<tspan fill="{t["fg"]}">$ neofetch --github</tspan></text>'
        ),
        "",
        "  <!-- Left column: ASCII art -->",
    ]

    ascii_color_map = t.get("ascii_colors") or {}
    for idx, ascii_line in enumerate(ascii_lines):
        y = ascii_start_y + idx * ascii_line_step
        default_color = t["ascii"] if idx % 2 == 0 else t["ascii_alt"]
        color_line = (
            ascii_color_lines[idx]
            if ascii_color_lines and idx < len(ascii_color_lines)
            else None
        )
        inner_markup = render_colored_ascii_line(
            ascii_line, color_line, ascii_color_map, default_color
        )
        lines_out.append(
            f'  <text x="{ascii_x}" y="{y}" class="ascii" fill="{default_color}" '
            f'xml:space="preserve">{inner_markup}</text>'
        )

    lines_out.append("")
    lines_out.append("  <!-- Right column: Profile & GitHub stats -->")
    lines_out.append(
        f'  <text x="{info_x}" y="{start_y}" class="bold" fill="{t["accent"]}" '
        f'xml:space="preserve">{xml_text(username)}'
        f'<tspan fill="{t["muted"]}">@</tspan>'
        f'<tspan fill="{t["accent2"]}">{xml_text(host)}</tspan></text>'
    )
    sep_rule = "-" * max(len(header_id) + 8, 28)
    lines_out.append(
        f'  <text x="{info_x}" y="{start_y + line_step}" fill="{t["border"]}" '
        f'xml:space="preserve">{xml_text(sep_rule)}</text>'
    )

    max_value_chars = 56
    for row_idx, (label, value) in enumerate(info_rows):
        y = start_y + (row_idx + 2) * line_step
        if label == "__DIVIDER__":
            divider_text = f"-- {value} " + ("-" * max(4, 34 - len(value)))
            lines_out.append(
                f'  <text x="{info_x}" y="{y}" fill="{t["muted"]}" '
                f'xml:space="preserve">{xml_text(divider_text)}</text>'
            )
            continue

        padded_label = f"{label:<9}"
        safe_val = truncate(value, max_value_chars)
        lines_out.append(
            f'  <text x="{info_x}" y="{y}" xml:space="preserve">'
            f'<tspan class="bold" fill="{t["accent"]}">{xml_text(padded_label)}</tspan>'
            f'<tspan fill="{t["muted"]}">: </tspan>'
            f'<tspan fill="{t["fg"]}">{xml_text(safe_val)}</tspan></text>'
        )

    lines_out.append("")
    lines_out.append("  <!-- Terminal color palette bar -->")
    block_w = 26
    block_h = 14
    block_gap = 4
    for row_y, palette in ((palette_y1, t["palette_row1"]), (palette_y2, t["palette_row2"])):
        for col_idx, color in enumerate(palette):
            bx = info_x + col_idx * (block_w + block_gap)
            lines_out.append(
                f'  <rect x="{bx}" y="{row_y}" width="{block_w}" height="{block_h}" '
                f'rx="2" fill="{color}"/>'
            )

    lines_out.append("</svg>")
    return "\n".join(lines_out) + "\n"


def validate_svg_xml(svg_path: Path) -> None:
    """Validate that a generated SVG file is well-formed XML and Camo-safe."""
    tree = ET.parse(svg_path)
    root = tree.getroot()
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError(f"{svg_path} root tag is {root.tag}, expected SVG namespace")
    raw = svg_path.read_text(encoding="utf-8")
    lowered = raw.lower()
    if "<script" in lowered or "<foreignobject" in lowered:
        raise ValueError(f"{svg_path} contains forbidden <script> or <foreignObject>")


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Generate dark_mode.svg and light_mode.svg neofetch profile cards."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=repo_root / "config.json",
        help="Path to config.json (default: <repo>/config.json)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=repo_root / "assets",
        help="Output directory for generated SVGs (default: <repo>/assets)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip GitHub API calls and use fallback_stats from config.json.",
    )
    parser.add_argument(
        "--ascii-mode",
        choices=["static", "avatar", "avatar_github"],
        default=None,
        help="Override ascii_mode from config.json for testing.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config_path = args.config.resolve()
    repo_root = config_path.parent

    if not config_path.is_file():
        print(f"[error] Config file not found: {config_path}", file=sys.stderr)
        return 1

    config = json.loads(config_path.read_text(encoding="utf-8"))
    username = os.getenv("GITHUB_USER") or str(config.get("username") or "").strip()
    if not username:
        print("[error] Username missing in GITHUB_USER and config.json", file=sys.stderr)
        return 1

    config["username"] = username
    token = os.getenv("GITHUB_TOKEN", "").strip()
    fallback = dict(config.get("fallback_stats") or {})

    stats = fetch_github_stats(
        username=username,
        token=token,
        fallback=fallback,
        default_avatar_url=config.get("avatar_url"),
        offline=args.offline,
    )

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    outputs = {
        "dark": output_dir / "dark_mode.svg",
        "light": output_dir / "light_mode.svg",
    }

    active_mode = (args.ascii_mode or config.get("ascii_mode") or "static").strip().lower()
    raw_color_lines = config.get("static_ascii_colors") if active_mode == "static" else None
    ascii_color_lines = list(raw_color_lines) if raw_color_lines else None

    for theme_name, out_path in outputs.items():
        ascii_lines = get_ascii_art(
            config=config,
            stats=stats,
            repo_root=repo_root,
            theme_mode=theme_name,
            ascii_mode_override=args.ascii_mode,
            offline=args.offline,
        )
        svg_content = render_svg(
            config=config,
            stats=stats,
            ascii_lines=ascii_lines,
            theme_name=theme_name,
            ascii_color_lines=ascii_color_lines,
        )
        out_path.write_text(svg_content, encoding="utf-8")
        validate_svg_xml(out_path)
        print(f"[ok] Generated and validated {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
