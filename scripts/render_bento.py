#!/usr/bin/env python3
"""Render light/dark Bento Grid SVGs (including a real cumulative Star curve) for ashshay's GitHub profile README.

Stdlib-only so GitHub Actions can run it directly with zero pip installs.
Usage:
  python scripts/render_bento.py --from-cache   # render from data/profile_cache.json
  python scripts/render_bento.py --fetch        # fetch live GitHub API data, update cache, render SVGs
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import os
import pathlib
import subprocess
import urllib.error
import urllib.request
from collections import Counter
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
ICONS_DIR = ROOT / "assets" / "icons"
OUT_DIR = ROOT / "assets" / "generated"
CACHE_PATH = ROOT / "data" / "profile_cache.json"

OWNER = "ashshay"
REPOS = ["TiebaFrosted", "hobo", "bifu", "Fotext", "tubatoolsPlugin"]
BIO_ZH = "兴趣使然的土木工程师"
BIO_EN = "A civil engineer coding for fun."

FONT_SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif"
FONT_MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "card_bg": "#ffffff",
        "card_bg_alt": "#f7f9fc",
        "border": "#e2e8f0",
        "border_soft": "#edf2f7",
        "fg": "#0f172a",
        "fg_muted": "#475569",
        "fg_subtle": "#64748b",
        "pill_bg": "#f1f5f9",
        "pill_border": "#e2e8f0",
        "track": "#e2e8f0",
        "grid": "#e2e8f0",
        "accent": "#0969da",
        "spark_off": "#e2e8f0",
        "tint_alpha": "0.11",
        "area_top": "0.24",
        "area_bot": "0.02",
        "shadow_color": "#0f172a",
        "shadow_op": "0.04",
        "total_line": "#0f172a",
        "badge_bg": "#eff6ff",
        "badge_border": "#bfdbfe",
        "badge_fg": "#1d4ed8",
    },
    "dark": {
        "card_bg": "#131922",
        "card_bg_alt": "#161d28",
        "border": "#263041",
        "border_soft": "#1f2937",
        "fg": "#f1f5f9",
        "fg_muted": "#94a3b8",
        "fg_subtle": "#7c8ea6",
        "pill_bg": "#1e2633",
        "pill_border": "#2d3a4f",
        "track": "#222c3c",
        "grid": "#1f2937",
        "accent": "#58a6ff",
        "spark_off": "#1f2937",
        "tint_alpha": "0.16",
        "area_top": "0.32",
        "area_bot": "0.02",
        "shadow_color": "#000000",
        "shadow_op": "0.30",
        "total_line": "#f1f5f9",
        "badge_bg": "#172554",
        "badge_border": "#1e40af",
        "badge_fg": "#93c5fd",
    },
}

APPS = [
    {
        "key": "TiebaFrosted",
        "name": "TiebaFrosted",
        "tag": "贴吧 · MD Glass",
        "desc": "手机 / 平板双适配，清爽无广告",
        "platform": "Android",
        "color": "#1394F2",
        "site": "ashshay.github.io/TiebaFrosted",
        "has_schematic": True,
    },
    {
        "key": "hobo",
        "name": "Hobo",
        "tag": "微博 · MD Glass",
        "desc": "Android & iOS 原生流畅，无开屏推广",
        "platform": "Android & iOS",
        "color": "#E6454E",
        "site": "ashshay.github.io/hobo",
        "has_schematic": False,
    },
    {
        "key": "bifu",
        "name": "Bifu",
        "tag": "知乎 · Zhihu++",
        "desc": "纯 Dart 签名链路，默认过滤广告盐选",
        "platform": "Android",
        "color": "#1A66E5",
        "site": "ashshay.github.io/bifu",
        "has_schematic": False,
    },
    {
        "key": "Fotext",
        "name": "Fotext",
        "tag": "AI 写作 · 酒馆",
        "desc": "书稿与 API Key 100% 本地 SQLite 存储",
        "platform": "Android",
        "color": "#5B4FD9",
        "site": "长篇创作与阅读",
        "has_schematic": False,
    },
]

LANG_COLORS = {
    "Dart": "#00B4AB",
    "Kotlin": "#A97BFF",
    "GLSL": "#5686A5",
    "Swift": "#F05138",
    "C++": "#F34B7D",
    "Python": "#3572A5",
}


def esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def icon_data_uri(key: str) -> str:
    raw = (ICONS_DIR / f"{key}.png").read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def text_width_px(s: str, font_size: float = 12.0) -> float:
    scale = font_size / 12.0
    total = 0.0
    for ch in s:
        if ord(ch) > 127:
            total += 12.4 * scale
        elif ch.isupper():
            total += 8.0 * scale
        elif ch in "ilI.,:/·- ":
            total += 4.2 * scale
        else:
            total += 6.9 * scale
    return total


def hex_rgba(hex_color: str, alpha: str | float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


# ---------------- Live GitHub Fetcher ----------------

def _http_json(url: str, accept: str = "application/vnd.github+json", method: str = "GET", body: dict | None = None) -> Any:
    token = os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    headers = {
        "Accept": accept,
        "User-Agent": "ashshay-profile-renderer",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _api_get_json(path: str, accept: str = "application/vnd.github+json") -> Any:
    if os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
        return _http_json(f"https://api.github.com/{path.lstrip('/')}", accept=accept)
    p = subprocess.run(
        ["gh", "api", "-H", f"Accept: {accept}", path],
        capture_output=True, text=True, encoding="utf-8"
    )
    if p.returncode != 0:
        raise RuntimeError(f"gh api {path} failed: {p.stderr.strip()}")
    return json.loads(p.stdout)


def _today_cst() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")


def fetch_live_data(fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        user = _api_get_json(f"users/{OWNER}")
        followers = int(user.get("followers", fallback.get("profile", {}).get("followers", 0)))
        following = int(user.get("following", fallback.get("profile", {}).get("following", 0)))
    except Exception as exc:
        print(f"[warn] user fetch failed: {exc}")
        followers = fallback.get("profile", {}).get("followers", 0)
        following = fallback.get("profile", {}).get("following", 0)

    cached_by_repo: dict[str, list[str]] = fallback.get("star_history", {}).get("by_repo", {})
    cached_repos: dict[str, Any] = fallback.get("repos", {})
    today = _today_cst()

    repo_info: dict[str, Any] = {}
    star_by_repo: dict[str, list[str]] = {}
    lang_totals: Counter[str] = Counter()
    stargazers_accessible = True

    for r in REPOS:
        prev = cached_repos.get(r, {})
        info = _api_get_json(f"repos/{OWNER}/{r}")
        try:
            rels = _api_get_json(f"repos/{OWNER}/{r}/releases?per_page=1")
        except Exception as exc:
            print(f"[warn] releases fetch failed for {r}: {exc}")
            rels = []
        try:
            tags = _api_get_json(f"repos/{OWNER}/{r}/tags?per_page=1")
        except Exception as exc:
            print(f"[warn] tags fetch failed for {r}: {exc}")
            tags = []
        try:
            langs = _api_get_json(f"repos/{OWNER}/{r}/languages") or {}
        except Exception as exc:
            print(f"[warn] languages fetch failed for {r}: {exc}")
            langs = prev.get("languages", {})
        for k, v in langs.items():
            lang_totals[k] += int(v)

        live_stars = int(info.get("stargazers_count", prev.get("stars", 0)))

        # Try full stargazers timestamps (requires user PAT / GH_STATS_TOKEN);
        # on 401/403 from repo-scoped GITHUB_TOKEN, reconcile deltas onto cached history.
        dates: list[str] | None = None
        if stargazers_accessible:
            try:
                fetched: list[str] = []
                page = 1
                while page <= 200:
                    chunk = _api_get_json(
                        f"repos/{OWNER}/{r}/stargazers?per_page=100&page={page}",
                        accept="application/vnd.github.star+json",
                    )
                    if not chunk:
                        break
                    for row in chunk:
                        ts = row.get("starred_at")
                        if ts:
                            fetched.append(ts[:10])
                    if len(chunk) < 100:
                        break
                    page += 1
                fetched.sort()
                dates = fetched
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    print(f"[info] /stargazers restricted (HTTP {exc.code}); using incremental cache sync.")
                    stargazers_accessible = False
                else:
                    print(f"[warn] /stargazers failed for {r}: {exc}")
            except Exception as exc:
                print(f"[warn] /stargazers failed for {r}: {exc}")

        if dates is None:
            dates = list(cached_by_repo.get(r, []))
            delta = live_stars - len(dates)
            if delta > 0:
                dates.extend([today] * delta)
            elif delta < 0:
                dates = dates[:live_stars]
            dates.sort()
        star_by_repo[r] = dates

        repo_info[r] = {
            "stars": live_stars,
            "forks": int(info.get("forks_count", prev.get("forks", 0))),
            "issues": int(info.get("open_issues_count", prev.get("issues", 0))),
            "license": (info.get("license") or {}).get("spdx_id") or prev.get("license"),
            "desc": info.get("description") or prev.get("desc", ""),
            "homepage": info.get("homepage") or prev.get("homepage", ""),
            "language": info.get("language") or prev.get("language", ""),
            "pushed_at": info.get("pushed_at") or prev.get("pushed_at", ""),
            "latest_release": rels[0].get("tag_name") if rels else prev.get("latest_release"),
            "latest_release_date": (rels[0].get("published_at") or "")[:10] if rels else prev.get("latest_release_date"),
            "latest_tag": tags[0].get("name") if tags else prev.get("latest_tag"),
            "languages": langs,
        }

    daily_counts: Counter[str] = Counter()
    for dates in star_by_repo.values():
        for d in dates:
            daily_counts[d] += 1

    # Contributions via GraphQL (fallback gracefully if token lacks scope)
    contributions = fallback.get("contributions", {})
    max_streak = fallback.get("max_streak", 0)
    active_streak = fallback.get("active_streak", 0)
    try:
        q = """query($login: String!) {
          user(login: $login) {
            contributionsCollection {
              totalCommitContributions
              restrictedContributionsCount
              totalPullRequestContributions
              totalIssueContributions
              contributionCalendar {
                totalContributions
                weeks { contributionDays { date contributionCount contributionLevel } }
              }
            }
          }
        }"""
        if os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
            gql = _http_json(
                "https://api.github.com/graphql",
                method="POST",
                body={"query": q, "variables": {"login": OWNER}},
            )
        else:
            p = subprocess.run(
                ["gh", "api", "graphql", "-f", f"query={q}", "-f", f"login={OWNER}"],
                capture_output=True, text=True, encoding="utf-8",
            )
            if p.returncode != 0:
                raise RuntimeError(p.stderr.strip())
            gql = json.loads(p.stdout)

        cc = gql["data"]["user"]["contributionsCollection"]
        contributions = cc
        days = [d for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
        cur = 0
        max_streak = 0
        for d in days:
            if d.get("contributionCount", 0) > 0:
                cur += 1
                max_streak = max(max_streak, cur)
            else:
                cur = 0
        active_streak = 0
        for d in reversed(days):
            if d.get("contributionCount", 0) > 0:
                active_streak += 1
            elif active_streak == 0:
                continue
            else:
                break
    except Exception as exc:
        print(f"[warn] GraphQL contributions fetch failed (using cache): {exc}")

    return {
        "total_stars": sum(v["stars"] for v in repo_info.values()),
        "total_forks": sum(v["forks"] for v in repo_info.values()),
        "max_streak": max_streak,
        "active_streak": active_streak,
        "lang_totals": dict(lang_totals),
        "repos": repo_info,
        "contributions": contributions,
        "star_history": {
            "by_repo": star_by_repo,
            "daily_counts": dict(sorted(daily_counts.items())),
        },
        "profile": {
            "login": OWNER,
            "followers": followers,
            "following": following,
            "bio_zh": BIO_ZH,
            "bio_en": BIO_EN,
        },
        "updated_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M CST"),
    }


# ---------------- Curve Math ----------------

def monotone_cubic_path(points: list[tuple[float, float]]) -> str:
    """Fritsch-Carlson monotone cubic Hermite spline -> SVG path string.

    Guarantees cumulative curves never overshoot or dip below previous values.
    """
    n = len(points)
    if n == 0:
        return ""
    if n == 1:
        return f"M {points[0][0]:.2f} {points[0][1]:.2f}"
    if n == 2:
        return f"M {points[0][0]:.2f} {points[0][1]:.2f} L {points[1][0]:.2f} {points[1][1]:.2f}"

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    dx = [xs[i + 1] - xs[i] for i in range(n - 1)]
    dy = [ys[i + 1] - ys[i] for i in range(n - 1)]
    m = [dy[i] / dx[i] if dx[i] != 0 else 0.0 for i in range(n - 1)]

    t = [0.0] * n
    t[0] = m[0]
    t[-1] = m[-1]
    for i in range(1, n - 1):
        if m[i - 1] * m[i] <= 0:
            t[i] = 0.0
        else:
            t[i] = (m[i - 1] + m[i]) * 0.5

    for i in range(n - 1):
        if m[i] == 0:
            t[i] = 0.0
            t[i + 1] = 0.0
        else:
            a = t[i] / m[i]
            b = t[i + 1] / m[i]
            s = a * a + b * b
            if s > 9.0:
                tau = 3.0 / (s ** 0.5)
                t[i] = tau * a * m[i]
                t[i + 1] = tau * b * m[i]

    cmds = [f"M {xs[0]:.2f} {ys[0]:.2f}"]
    for i in range(n - 1):
        h = dx[i] / 3.0
        c1x = xs[i] + h
        c1y = ys[i] + t[i] * h
        c2x = xs[i + 1] - h
        c2y = ys[i + 1] - t[i + 1] * h
        cmds.append(f"C {c1x:.2f} {c1y:.2f} {c2x:.2f} {c2y:.2f} {xs[i + 1]:.2f} {ys[i + 1]:.2f}")
    return " ".join(cmds)


def nice_ceil(v: int) -> int:
    if v <= 100:
        return 100
    if v <= 250:
        return ((v + 49) // 50) * 50
    if v <= 600:
        return ((v + 99) // 100) * 100
    if v <= 1200:
        # Show 1000 cleanly when between 800 and 1000!
        if 800 <= v <= 1000:
            return 1000
        return ((v + 199) // 200) * 200
    return ((v + 499) // 500) * 500


# ---------------- SVG Components ----------------

# Vertical row gap baked inside viewBox bottom of rows 1-4.
# Inside GitHub's single <p> (14px font, line-height 1.5), inline images add ~4px descender space,
# so 8 SVG units (~7.5px) + ~4.5px ≈ 12px, matching the exact 12px measured horizontal gap on an 848px column.
ROW_PAD_BOTTOM = 8


def render_hero(data: dict[str, Any], theme_name: str) -> str:
    th = THEMES[theme_name]
    w, h = 900, 168
    vh = h + ROW_PAD_BOTTOM
    total_stars = int(data["total_stars"])
    total_forks = int(data["total_forks"])
    followers = int(data.get("profile", {}).get("followers", 0))

    milestone = 1000 if total_stars < 1000 else ((total_stars // 500) + 1) * 500
    remain = max(0, milestone - total_stars)
    pct = min(100.0, (total_stars / milestone) * 100.0)
    bar_w = 276
    fill_w = max(8.0, bar_w * (pct / 100.0))

    # Left tile: 560 x 168, gap: 14, Right tile: 326 x 168
    lw, rx, rw = 560, 574, 326

    pill_text = "Flutter · MD Glass"
    pill_w = round(text_width_px(pill_text, 12.0) + 32, 1)
    pill_x = lw - 26 - pill_w

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{vh}" viewBox="0 0 {w} {vh}" role="img" aria-label="ashshay · {esc(BIO_ZH)} · {total_stars} Stars">
  <defs>
    <linearGradient id="heroWash-{theme_name}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1394F2" stop-opacity="{th['tint_alpha']}"/>
      <stop offset="52%" stop-color="#5B4FD9" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="#E6454E" stop-opacity="0.08"/>
    </linearGradient>
    <linearGradient id="goalGrad-{theme_name}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#1394F2"/>
      <stop offset="52%" stop-color="#E6454E"/>
      <stop offset="100%" stop-color="#5B4FD9"/>
    </linearGradient>
    <clipPath id="heroLeftClip-{theme_name}">
      <rect x="0.5" y="0.5" width="{lw - 1}" height="{h - 1}" rx="20"/>
    </clipPath>
  </defs>

  <!-- Left Bento Tile: Identity & Bilingual Bio -->
  <rect x="0.5" y="0.5" width="{lw - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>
  <g clip-path="url(#heroLeftClip-{theme_name})">
    <rect x="0" y="0" width="{lw}" height="{h}" fill="url(#heroWash-{theme_name})"/>
    <circle cx="515" cy="24" r="96" fill="#1394F2" fill-opacity="0.09"/>
    <circle cx="445" cy="162" r="78" fill="#5B4FD9" fill-opacity="0.08"/>
  </g>

  <g font-family="{FONT_MONO}" font-size="12" fill="{th['fg_subtle']}">
    <text x="28" y="34">// github.com/ashshay</text>
  </g>
  <rect x="{pill_x:.1f}" y="18" width="{pill_w:.1f}" height="24" rx="12" fill="{th['pill_bg']}" stroke="{th['pill_border']}" stroke-width="1"/>
  <circle cx="{pill_x + 14:.1f}" cy="30" r="4" fill="#22c55e"/>
  <text x="{pill_x + 24:.1f}" y="34" font-family="{FONT_SANS}" font-size="12" font-weight="500" fill="{th['fg_muted']}">{pill_text}</text>

  <text x="28" y="84" font-family="{FONT_SANS}" font-size="38" font-weight="700" letter-spacing="-0.8" fill="{th['fg']}">ashshay</text>

  <text x="28" y="118" font-family="{FONT_SANS}" font-size="16" font-weight="600" fill="{th['fg']}">{esc(BIO_ZH)}</text>
  <text x="28" y="142" font-family="{FONT_SANS}" font-size="13.5" font-weight="400" fill="{th['fg_muted']}">{esc(BIO_EN)}</text>

  <!-- Right Bento Tile: Total Stars Milestone -->
  <rect x="{rx + 0.5}" y="0.5" width="{rw - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>
  <text x="{rx + 25}" y="34" font-family="{FONT_MONO}" font-size="12" font-weight="500" fill="{th['fg_subtle']}">TOTAL STARS</text>
  <text x="{rx + rw - 25}" y="34" text-anchor="end" font-family="{FONT_MONO}" font-size="12" fill="{th['fg_muted']}">{total_forks} forks · {followers} followers</text>

  <text x="{rx + 25}" y="94" font-family="{FONT_SANS}" font-size="50" font-weight="700" letter-spacing="-1.5" fill="{th['fg']}">{total_stars:,}</text>
  <text x="{rx + rw - 25}" y="88" text-anchor="end" font-family="{FONT_SANS}" font-size="13" font-weight="600" fill="{th['accent']}">距 {milestone:,} ★ 仅差 {remain}</text>

  <rect x="{rx + 25}" y="116" width="{bar_w}" height="10" rx="5" fill="{th['track']}"/>
  <rect x="{rx + 25}" y="116" width="{fill_w:.1f}" height="10" rx="5" fill="url(#goalGrad-{theme_name})"/>
  <text x="{rx + 25}" y="145" font-family="{FONT_MONO}" font-size="12" fill="{th['fg_muted']}">{pct:.1f}% to {milestone:,} stars</text>
  <text x="{rx + rw - 25}" y="145" text-anchor="end" font-family="{FONT_MONO}" font-size="12" fill="{th['fg_subtle']}">5 public repos</text>
</svg>
'''


def render_star_curve(data: dict[str, Any], theme_name: str) -> str:
    th = THEMES[theme_name]
    w, h = 900, 300
    vh = h + ROW_PAD_BOTTOM
    pad_l, pad_r, pad_t, pad_b = 58, 30, 68, 42
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    sh = data["star_history"]
    by_repo: dict[str, list[str]] = sh["by_repo"]
    daily_total: dict[str, int] = sh["daily_counts"]

    all_dates = sorted(daily_total.keys())
    if not all_dates:
        all_dates = [dt.date.today().isoformat()]

    d_start = dt.date.fromisoformat(all_dates[0])
    d_end = dt.date.fromisoformat(all_dates[-1])
    total_days = max(1, (d_end - d_start).days)
    date_list = [(d_start + dt.timedelta(days=i)).isoformat() for i in range(total_days + 1)]

    # Build cumulative series for total + 3 main repos
    repo_series: dict[str, list[int]] = {}
    repo_daily: dict[str, Counter[str]] = {}
    for r_key in ["TiebaFrosted", "hobo", "bifu"]:
        cnt = Counter(by_repo.get(r_key, []))
        repo_daily[r_key] = cnt
        cum = 0
        arr = []
        for d in date_list:
            cum += cnt.get(d, 0)
            arr.append(cum)
        repo_series[r_key] = arr

    total_series = []
    cum = 0
    for d in date_list:
        cum += daily_total.get(d, 0)
        total_series.append(cum)

    y_max = nice_ceil(max(total_series[-1], 100))

    def to_xy(idx: int, val: int) -> tuple[float, float]:
        x = pad_l + (idx / max(1, len(date_list) - 1)) * plot_w
        y = pad_t + plot_h - (val / y_max) * plot_h
        return (x, y)

    # Grid lines (4 steps)
    ticks = [0, y_max // 4, y_max // 2, (y_max * 3) // 4, y_max]
    grid_parts = []
    for tv in ticks:
        gy = pad_t + plot_h - (tv / y_max) * plot_h
        grid_parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="{th["grid"]}" stroke-width="1" '
            f'{"stroke-dasharray=\"4 4\"" if tv > 0 else ""}/>'
        )
        grid_parts.append(
            f'<text x="{pad_l - 10}" y="{gy + 4:.1f}" text-anchor="end" font-family="{FONT_MONO}" font-size="12" fill="{th["fg_subtle"]}">{tv}</text>'
        )

    # X axis ticks (~6 evenly spaced dates)
    n_xticks = min(6, len(date_list))
    x_parts = []
    for k in range(n_xticks):
        idx = round(k * (len(date_list) - 1) / max(1, n_xticks - 1))
        lx, _ = to_xy(idx, 0)
        label = date_list[idx][5:].replace("-", "/")
        anchor = "start" if k == 0 else ("end" if k == n_xticks - 1 else "middle")
        x_parts.append(
            f'<text x="{lx:.1f}" y="{h - 14}" text-anchor="{anchor}" font-family="{FONT_MONO}" font-size="12" fill="{th["fg_subtle"]}">{label}</text>'
        )

    # Paths
    pts_total = [to_xy(i, v) for i, v in enumerate(total_series)]
    path_total = monotone_cubic_path(pts_total)
    area_total = f"{path_total} L {pts_total[-1][0]:.2f} {pad_t + plot_h:.2f} L {pts_total[0][0]:.2f} {pad_t + plot_h:.2f} Z"

    pts_tieba = [to_xy(i, v) for i, v in enumerate(repo_series["TiebaFrosted"])]
    pts_hobo = [to_xy(i, v) for i, v in enumerate(repo_series["hobo"])]
    pts_bifu = [to_xy(i, v) for i, v in enumerate(repo_series["bifu"])]

    path_tieba = monotone_cubic_path(pts_tieba)
    path_hobo = monotone_cubic_path(pts_hobo)
    path_bifu = monotone_cubic_path(pts_bifu)

    # Peak daily spike callout (placed cleanly above the rising curve with a short vertical leader)
    peak_date, peak_gain = max(daily_total.items(), key=lambda kv: kv[1])
    peak_idx = date_list.index(peak_date)
    pk_x, pk_y = to_xy(peak_idx, total_series[peak_idx])
    pk_label = f"峰值 {peak_date[5:].replace('-', '/')} (+{peak_gain}★)"
    pk_bw = round(text_width_px(pk_label, 12.0) + 22, 1)
    # Center above peak dot, clamped inside plot bounds, lifted well above the rising curve
    pk_bx = min(w - pad_r - pk_bw, max(pad_l + 6, pk_x - pk_bw * 0.25))
    pk_by = max(pad_t + 10, pk_y - 96)

    # Right endpoint circles
    end_dots = []
    for pts, color in [
        (pts_bifu, "#1A66E5"),
        (pts_hobo, "#E6454E"),
        (pts_tieba, "#1394F2"),
        (pts_total, th["total_line"]),
    ]:
        ex, ey = pts[-1]
        end_dots.append(f'<circle cx="{ex:.2f}" cy="{ey:.2f}" r="4.5" fill="{color}" stroke="{th["card_bg"]}" stroke-width="2"/>')

    # Legend items top-right
    legend = [
        ("总计", total_series[-1], th["total_line"]),
        ("TiebaFrosted", repo_series["TiebaFrosted"][-1], "#1394F2"),
        ("Hobo", repo_series["hobo"][-1], "#E6454E"),
        ("Bifu", repo_series["bifu"][-1], "#1A66E5"),
    ]
    lx_cursor = w - pad_r
    leg_parts = []
    for name, val, col in reversed(legend):
        txt = f"{name} {val}"
        pill_w = round(29 + text_width_px(txt, 12.0), 1)
        lx_cursor -= pill_w
        leg_parts.append(
            f'<rect x="{lx_cursor:.1f}" y="20" width="{pill_w:.1f}" height="24" rx="12" fill="{th["pill_bg"]}" stroke="{th["pill_border"]}" stroke-width="1"/>'
            f'<circle cx="{lx_cursor + 12:.1f}" cy="32" r="4" fill="{col}"/>'
            f'<text x="{lx_cursor + 21:.1f}" y="36" font-family="{FONT_SANS}" font-size="12" font-weight="500" fill="{th["fg"]}">{esc(txt)}</text>'
        )
        lx_cursor -= 7

    # Subtitle with date span
    span_label = f"{date_list[0]} ~ {date_list[-1]} · 真实 starred_at 累计曲线（{total_days + 1} 天）"

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{vh}" viewBox="0 0 {w} {vh}" role="img" aria-label="Star 增长曲线：{total_series[-1]} Stars">
  <defs>
    <linearGradient id="totalArea-{theme_name}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#1394F2" stop-opacity="{th['area_top']}"/>
      <stop offset="100%" stop-color="#5B4FD9" stop-opacity="{th['area_bot']}"/>
    </linearGradient>
    <linearGradient id="totalStroke-{theme_name}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#1394F2"/>
      <stop offset="55%" stop-color="#E6454E"/>
      <stop offset="100%" stop-color="{th['total_line']}"/>
    </linearGradient>
  </defs>

  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>

  <text x="26" y="34" font-family="{FONT_SANS}" font-size="16" font-weight="700" fill="{th['fg']}">Star 增长曲线</text>
  <text x="26" y="54" font-family="{FONT_MONO}" font-size="12" fill="{th['fg_subtle']}">{esc(span_label)}</text>

  {"".join(leg_parts)}
  {"".join(grid_parts)}
  {"".join(x_parts)}

  <!-- Area & Lines -->
  <path d="{area_total}" fill="url(#totalArea-{theme_name})"/>
  <path d="{path_bifu}" fill="none" stroke="#1A66E5" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" opacity="0.9"/>
  <path d="{path_hobo}" fill="none" stroke="#E6454E" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" opacity="0.92"/>
  <path d="{path_tieba}" fill="none" stroke="#1394F2" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" opacity="0.95"/>
  <path d="{path_total}" fill="none" stroke="url(#totalStroke-{theme_name})" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>

  <!-- Peak Day Marker -->
  <line x1="{pk_x:.2f}" y1="{pk_by + 24:.2f}" x2="{pk_x:.2f}" y2="{pad_t + plot_h:.2f}" stroke="{th['accent']}" stroke-width="1" stroke-dasharray="3 3" opacity="0.55"/>
  <circle cx="{pk_x:.2f}" cy="{pk_y:.2f}" r="4.5" fill="{th['accent']}" stroke="{th['card_bg']}" stroke-width="2"/>
  <rect x="{pk_bx:.1f}" y="{pk_by:.1f}" width="{pk_bw}" height="24" rx="12" fill="{th['badge_bg']}" stroke="{th['badge_border']}" stroke-width="1"/>
  <text x="{pk_bx + pk_bw / 2:.1f}" y="{pk_by + 16:.1f}" text-anchor="middle" font-family="{FONT_SANS}" font-size="12" font-weight="600" fill="{th['badge_fg']}">{esc(pk_label)}</text>

  {"".join(end_dots)}
</svg>
'''


def render_app_card(app: dict[str, Any], repo: dict[str, Any], theme_name: str, side: str) -> str:
    """Render one half-width clickable Bento card (450 x 148 + bottom gap) with 7px inner gutter baked in."""
    th = THEMES[theme_name]
    w, h = 450, 148
    vh = h + ROW_PAD_BOTTOM
    pad_l = 0 if side == "left" else 7
    pad_r = 7 if side == "left" else 0
    cw = w - pad_l - pad_r
    x0 = pad_l

    color = app["color"]
    stars = int(repo.get("stars", 0))
    ver = repo.get("latest_release") or repo.get("latest_tag") or "dev"
    key = app["key"]
    b64 = icon_data_uri(key)

    schematic = ""
    if app["has_schematic"]:
        # Compact phone + tablet dual-pane schematic in bottom-right corner
        sx, sy = x0 + cw - 110, h - 54
        schematic = f'''
  <g opacity="0.92">
    <rect x="{sx}" y="{sy + 8}" width="22" height="34" rx="4.5" fill="{th['card_bg']}" stroke="{color}" stroke-width="1.4"/>
    <rect x="{sx + 3.5}" y="{sy + 13}" width="15" height="4" rx="1.5" fill="{hex_rgba(color, 0.30)}"/>
    <rect x="{sx + 3.5}" y="{sy + 19}" width="15" height="12" rx="1.5" fill="{hex_rgba(color, 0.14)}"/>
    <rect x="{sx + 3.5}" y="{sy + 35}" width="15" height="3" rx="1.2" fill="{hex_rgba(color, 0.45)}"/>
    <rect x="{sx + 28}" y="{sy + 4}" width="60" height="38" rx="5.5" fill="{th['card_bg']}" stroke="{color}" stroke-width="1.4"/>
    <rect x="{sx + 32}" y="{sy + 8.5}" width="10" height="29" rx="2" fill="{hex_rgba(color, 0.24)}"/>
    <rect x="{sx + 44.5}" y="{sy + 8.5}" width="18" height="29" rx="2" fill="{hex_rgba(color, 0.14)}"/>
    <rect x="{sx + 65}" y="{sy + 8.5}" width="19" height="29" rx="2" fill="{hex_rgba(color, 0.32)}"/>
  </g>'''

    desc_max_tag = f'{esc(app["site"])}'
    star_pill_w = 56 + (len(str(stars)) - 1) * 7.5
    ver_pill_w = max(56, 18 + len(ver) * 7.6)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{vh}" viewBox="0 0 {w} {vh}" role="img" aria-label="{esc(app['name'])} - {esc(app['tag'])} - {stars} Stars">
  <defs>
    <linearGradient id="wash-{key}-{theme_name}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{color}" stop-opacity="0"/>
      <stop offset="55%" stop-color="{color}" stop-opacity="0.03"/>
      <stop offset="100%" stop-color="{color}" stop-opacity="{th['tint_alpha']}"/>
    </linearGradient>
    <clipPath id="cardClip-{key}-{theme_name}">
      <rect x="{x0 + 0.5}" y="0.5" width="{cw - 1}" height="{h - 1}" rx="20"/>
    </clipPath>
    <clipPath id="iconClip-{key}-{theme_name}">
      <rect x="{x0 + 22}" y="22" width="54" height="54" rx="13"/>
    </clipPath>
  </defs>

  <rect x="{x0 + 0.5}" y="0.5" width="{cw - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>
  <g clip-path="url(#cardClip-{key}-{theme_name})">
    <rect x="{x0}" y="0" width="{cw}" height="{h}" fill="url(#wash-{key}-{theme_name})"/>
    <circle cx="{x0 + cw - 12}" cy="18" r="72" fill="{color}" fill-opacity="0.08"/>
  </g>

  <!-- Real App Icon -->
  <image href="{b64}" x="{x0 + 22}" y="22" width="54" height="54" clip-path="url(#iconClip-{key}-{theme_name})" preserveAspectRatio="xMidYMid slice"/>
  <rect x="{x0 + 22}" y="22" width="54" height="54" rx="13" fill="none" stroke="{hex_rgba(color, 0.25)}" stroke-width="1"/>

  <!-- Title & Subtitle -->
  <text x="{x0 + 90}" y="44" font-family="{FONT_SANS}" font-size="20" font-weight="700" letter-spacing="-0.3" fill="{th['fg']}">{esc(app['name'])}</text>
  <text x="{x0 + 90}" y="66" font-family="{FONT_SANS}" font-size="13" font-weight="500" fill="{th['fg_muted']}">{esc(app['tag'])}</text>

  <!-- Star Pill -->
  <rect x="{x0 + cw - 20 - star_pill_w:.1f}" y="22" width="{star_pill_w:.1f}" height="26" rx="13" fill="{hex_rgba(color, 0.14)}" stroke="{hex_rgba(color, 0.28)}" stroke-width="1"/>
  <text x="{x0 + cw - 20 - star_pill_w / 2:.1f}" y="39" text-anchor="middle" font-family="{FONT_SANS}" font-size="13" font-weight="700" fill="{th['fg']}"><tspan fill="{color}">★</tspan> {stars}</text>

  <!-- Description -->
  <text x="{x0 + 22}" y="100" font-family="{FONT_SANS}" font-size="13" fill="{th['fg_muted']}">{esc(app['desc'])}</text>

  <!-- Bottom Meta Pills -->
  <rect x="{x0 + 22}" y="114" width="{ver_pill_w:.1f}" height="22" rx="11" fill="{th['pill_bg']}" stroke="{th['pill_border']}" stroke-width="1"/>
  <text x="{x0 + 22 + ver_pill_w / 2:.1f}" y="129" text-anchor="middle" font-family="{FONT_MONO}" font-size="12" font-weight="500" fill="{th['fg']}">{esc(ver)}</text>

  <text x="{x0 + 22 + ver_pill_w + 10:.1f}" y="129" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_subtle']}">{esc(app['platform'])}{' · 手机/平板' if app['has_schematic'] else ' · ' + desc_max_tag}</text>
  {schematic}
</svg>
'''


def render_bottom_row(data: dict[str, Any], theme_name: str) -> str:
    """Three-tile bottom Bento row (900 x 136): Principles | Tech Stack | 14-Week Activity."""
    th = THEMES[theme_name]
    w, h = 900, 136
    # Tiles: 290 | 14 | 292 | 14 | 290
    t1x, t1w = 0, 290
    t2x, t2w = 304, 292
    t3x, t3w = 610, 290

    # Activity bars from last 14 weeks
    weeks = data.get("contributions", {}).get("contributionCalendar", {}).get("weeks", [])[-14:]
    w_totals = [sum(d.get("contributionCount", 0) for d in wk.get("contributionDays", [])) for wk in weeks]
    if not w_totals:
        w_totals = [0] * 14
    max_w = max(1, max(w_totals))
    bar_area_x = t3x + 22
    bar_area_y = 58
    bar_area_h = 46
    n_b = len(w_totals)
    gap = 4.5
    bw = (t3w - 44 - gap * (n_b - 1)) / n_b
    bars_svg = []
    for i, val in enumerate(w_totals):
        bh = 6.0 if val == 0 else max(8.0, (val / max_w) * bar_area_h)
        bx = bar_area_x + i * (bw + gap)
        by = bar_area_y + bar_area_h - bh
        fill = th["spark_off"] if val == 0 else hex_rgba(th["accent"], f"{0.42 + 0.58 * (val / max_w):.2f}")
        bars_svg.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{fill}"/>')

    total_contrib = data.get("contributions", {}).get("contributionCalendar", {}).get("totalContributions", 0)
    active_streak = data.get("active_streak", 0)
    max_streak = data.get("max_streak", 0)
    tuba_stars = int(data["repos"].get("tubatoolsPlugin", {}).get("stars", 1))

    # Stack pills (2 rows of 3)
    stack_items = [
        ("Flutter", "#02569B"),
        ("Dart", LANG_COLORS["Dart"]),
        ("GLSL", LANG_COLORS["GLSL"]),
        ("Kotlin", LANG_COLORS["Kotlin"]),
        ("Swift", LANG_COLORS["Swift"]),
        ("Python", LANG_COLORS["Python"]),
    ]
    pills = []
    for idx, (label, col) in enumerate(stack_items):
        row = idx // 3
        col_i = idx % 3
        px = t2x + 20 + col_i * 86
        py = 46 + row * 31
        pills.append(
            f'<rect x="{px}" y="{py}" width="80" height="24" rx="12" fill="{th["pill_bg"]}" stroke="{th["pill_border"]}" stroke-width="1"/>'
            f'<circle cx="{px + 13}" cy="{py + 12}" r="3.5" fill="{col}"/>'
            f'<text x="{px + 22}" y="{py + 16}" font-family="{FONT_SANS}" font-size="12" font-weight="500" fill="{th["fg"]}">{label}</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="设计原则、技术栈与最近 14 周活跃度">
  <!-- Tile 1: Principles -->
  <rect x="{t1x + 0.5}" y="0.5" width="{t1w - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>
  <text x="{t1x + 22}" y="30" font-family="{FONT_MONO}" font-size="12" font-weight="500" fill="{th['fg_subtle']}">DESIGN PRINCIPLES</text>

  <g text-anchor="middle">
    <text x="{t1x + 54}" y="72" font-family="{FONT_SANS}" font-size="26" font-weight="700" fill="{th['fg']}">0</text>
    <text x="{t1x + 54}" y="93" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_muted']}">广告 / 遥测</text>

    <line x1="{t1x + 100}" y1="50" x2="{t1x + 100}" y2="98" stroke="{th['border_soft']}" stroke-width="1"/>

    <text x="{t1x + 148}" y="72" font-family="{FONT_SANS}" font-size="24" font-weight="700" fill="{th['fg']}">100%</text>
    <text x="{t1x + 148}" y="93" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_muted']}">本地凭据</text>

    <line x1="{t1x + 196}" y1="50" x2="{t1x + 196}" y2="98" stroke="{th['border_soft']}" stroke-width="1"/>

    <text x="{t1x + 240}" y="72" font-family="{FONT_SANS}" font-size="26" font-weight="700" fill="{th['fg']}">2</text>
    <text x="{t1x + 240}" y="93" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_muted']}">手机 / 平板</text>
  </g>
  <text x="{t1x + 22}" y="121" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_subtle']}">致谢 TiebaLite · Zhihu++ · Cobo · MD Glass</text>

  <!-- Tile 2: Tech Stack -->
  <rect x="{t2x + 0.5}" y="0.5" width="{t2w - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>
  <text x="{t2x + 22}" y="30" font-family="{FONT_MONO}" font-size="12" font-weight="500" fill="{th['fg_subtle']}">TECH STACK</text>
  {"".join(pills)}
  <text x="{t2x + 22}" y="121" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_subtle']}">另：tubatoolsPlugin · Python · ★ {tuba_stars}</text>

  <!-- Tile 3: Activity Sparkline -->
  <rect x="{t3x + 0.5}" y="0.5" width="{t3w - 1}" height="{h - 1}" rx="20" fill="{th['card_bg']}" stroke="{th['border']}" stroke-width="1"/>
  <text x="{t3x + 22}" y="30" font-family="{FONT_MONO}" font-size="12" font-weight="500" fill="{th['fg_subtle']}">ACTIVITY · 14W</text>
  <text x="{t3x + t3w - 22}" y="30" text-anchor="end" font-family="{FONT_MONO}" font-size="12" font-weight="600" fill="{th['accent']}">{total_contrib} / yr</text>
  {"".join(bars_svg)}
  <text x="{t3x + 22}" y="121" font-family="{FONT_SANS}" font-size="12" fill="{th['fg_muted']}">连续 <tspan font-weight="600" fill="{th['fg']}">{active_streak} 天</tspan> · 最长 {max_streak} 天</text>
</svg>
'''


def render_all(data: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        (OUT_DIR / f"bento-hero-{theme}.svg").write_text(render_hero(data, theme), encoding="utf-8")
        (OUT_DIR / f"bento-stars-{theme}.svg").write_text(render_star_curve(data, theme), encoding="utf-8")
        (OUT_DIR / f"bento-bottom-{theme}.svg").write_text(render_bottom_row(data, theme), encoding="utf-8")
        for idx, app in enumerate(APPS):
            side = "left" if idx % 2 == 0 else "right"
            svg = render_app_card(app, data["repos"][app["key"]], theme, side)
            (OUT_DIR / f"card-{app['key']}-{theme}.svg").write_text(svg, encoding="utf-8")
    print(f"Rendered {2 * (3 + len(APPS))} SVGs into {OUT_DIR}")


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--from-cache", action="store_true")
    group.add_argument("--fetch", action="store_true")
    args = parser.parse_args()

    cache = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}
    if args.fetch:
        data = fetch_live_data(cache)
        CACHE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        data = cache
    render_all(data)


if __name__ == "__main__":
    main()
