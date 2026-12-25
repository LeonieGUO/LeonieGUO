#!/usr/bin/env python3
"""Generate dark & light Contribution Activity Timeline SVGs from live GitHub GraphQL data.

Outputs:
  - assets/activity-timeline-dark.svg
  - assets/activity-timeline-light.svg

Uses only public GitHub GraphQL data (privacy: PUBLIC).
Auth: reads GITHUB_TOKEN env var, falling back to `gh auth token` locally.
"""

import calendar
import datetime as dt
import json
import os
import subprocess
import textwrap
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GITHUB_USERNAME", "LeonieGUO")
REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "assets"

WIDTH = 840

THEMES = {
    "dark": {
        "bg": "#09090b",
        "inset_bg": "rgba(255,255,255,0.025)",
        "inset_border": "rgba(231,201,138,0.22)",
        "glow": "#e7c98a",
        "glow_opacity": "0.10",
        "border": "rgba(231,201,138,0.34)",
        "accent_bar": "#e7c98a",
        "accent": "#e7c98a",
        "eyebrow": "#e7c98a",
        "title": "#f7f4ec",
        "heading": "#f2efe8",
        "text": "#d8d6df",
        "muted": "#9a99a6",
        "repo_link": "#ecd199",
        "divider": "rgba(231,201,138,0.16)",
        "spine": "rgba(231,201,138,0.22)",
        "node_bg": "#121216",
        "node_stroke": "rgba(231,201,138,0.36)",
        "pill_bg": "rgba(231,201,138,0.07)",
        "pill_stroke": "rgba(231,201,138,0.28)",
        "pill_text": "#ecd199",
        "bar_track": "rgba(231,201,138,0.12)",
        "bar_fill": "#e7c98a",
        "diff_add": "#3fb950",
        "diff_del": "#f85149",
        "diff_neutral": "rgba(231,201,138,0.18)",
    },
    "light": {
        "bg": "#f8f4ea",
        "inset_bg": "rgba(255,252,245,0.78)",
        "inset_border": "rgba(138,100,32,0.26)",
        "glow": "#c59b46",
        "glow_opacity": "0.10",
        "border": "rgba(138,100,32,0.40)",
        "accent_bar": "#b8892d",
        "accent": "#8a6420",
        "eyebrow": "#7e5816",
        "title": "#181512",
        "heading": "#1f1b17",
        "text": "#332e2a",
        "muted": "#665e55",
        "repo_link": "#7e5816",
        "divider": "rgba(138,100,32,0.18)",
        "spine": "rgba(138,100,32,0.24)",
        "node_bg": "#fffcf5",
        "node_stroke": "rgba(138,100,32,0.40)",
        "pill_bg": "rgba(255,252,245,0.82)",
        "pill_stroke": "rgba(138,100,32,0.34)",
        "pill_text": "#6b4910",
        "bar_track": "rgba(138,100,32,0.13)",
        "bar_fill": "#9a7022",
        "diff_add": "#1a7f37",
        "diff_del": "#cf222e",
        "diff_neutral": "rgba(138,100,32,0.18)",
    },
}

GRAPHQL_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalIssueContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalRepositoryContributions
      commitContributionsByRepository(maxRepositories: 15) {
        repository {
          nameWithOwner
          isPrivate
          primaryLanguage { name color }
        }
        contributions { totalCount }
      }
      repositoryContributions(first: 12) {
        nodes {
          occurredAt
          repository {
            nameWithOwner
            isPrivate
            description
            primaryLanguage { name color }
          }
        }
      }
    }
    repositories(first: 12, privacy: PUBLIC, orderBy: {field: PUSHED_AT, direction: DESC}) {
      nodes {
        nameWithOwner
        description
        pushedAt
        primaryLanguage { name color }
        defaultBranchRef {
          target {
            ... on Commit {
              history(first: 5) {
                nodes {
                  message
                  committedDate
                  additions
                  deletions
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


def get_token() -> str:
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok:
        return tok
    out = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
    if not out:
        raise RuntimeError("No GITHUB_TOKEN found in env or gh CLI.")
    return out


def graphql(query: str, variables: dict, token: str) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "LeonieGUO-Activity-Timeline",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data["data"]


def fmt_short_date(iso_str: str) -> str:
    d = dt.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    return f"{calendar.month_abbr[d.month]} {d.day}"


def truncate(text: str, max_len: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= max_len:
        return text
    cut = text[: max_len - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-(") + "…"


def fetch_activity(token: str) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    period_label = f"{calendar.month_name[now.month]} {now.year}"

    data = graphql(
        GRAPHQL_QUERY,
        {
            "login": USERNAME,
            "from": month_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        token,
    )
    cc = data["user"]["contributionsCollection"]

    # Fallback to last 30 days on the 1st of a new month if no commits yet
    if cc["totalCommitContributions"] == 0 and cc["totalRepositoryContributions"] == 0:
        rolling_start = now - dt.timedelta(days=30)
        period_label = "Last 30 Days"
        data = graphql(
            GRAPHQL_QUERY,
            {
                "login": USERNAME,
                "from": rolling_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            token,
        )
        cc = data["user"]["contributionsCollection"]

    # Public commit breakdown
    commit_repos = []
    for item in cc["commitContributionsByRepository"]:
        repo = item["repository"]
        if repo.get("isPrivate"):
            continue
        cnt = item["contributions"]["totalCount"]
        if cnt > 0:
            commit_repos.append(
                {
                    "name": repo["nameWithOwner"],
                    "count": cnt,
                    "lang": (repo.get("primaryLanguage") or {}).get("name"),
                    "color": (repo.get("primaryLanguage") or {}).get("color"),
                }
            )
    commit_repos.sort(key=lambda r: r["count"], reverse=True)
    public_commit_total = sum(r["count"] for r in commit_repos)

    # Public newly created repositories in this period
    created_repos = []
    for node in cc["repositoryContributions"]["nodes"]:
        repo = node["repository"]
        if repo.get("isPrivate"):
            continue
        lang_obj = repo.get("primaryLanguage") or {}
        created_repos.append(
            {
                "name": repo["nameWithOwner"],
                "lang": lang_obj.get("name") or "Markdown",
                "color": lang_obj.get("color") or "#8a8a98",
                "date": fmt_short_date(node["occurredAt"]),
                "iso": node["occurredAt"],
            }
        )
    created_repos.sort(key=lambda r: r["iso"], reverse=True)

    # Pick most impactful recent public commit (excluding profile README repo itself)
    candidates = []
    for repo in data["user"]["repositories"]["nodes"]:
        rname = repo["nameWithOwner"]
        if rname.lower() == f"{USERNAME}/{USERNAME}".lower():
            continue
        ref = repo.get("defaultBranchRef")
        if not ref or not ref.get("target"):
            continue
        lang_obj = repo.get("primaryLanguage") or {}
        for c in ref["target"]["history"]["nodes"]:
            raw_msg = (c.get("message") or "").strip()
            headline = raw_msg.splitlines()[0].strip() if raw_msg else ""
            if not headline or headline.startswith("Merge "):
                continue
            adds = int(c.get("additions") or 0)
            dels = int(c.get("deletions") or 0)
            total_diff = adds + dels
            # Score: prefer meaningful feature/release commits within recent pushes
            c_dt = dt.datetime.fromisoformat(c["committedDate"].replace("Z", "+00:00"))
            age_days = max(0.0, (now - c_dt).total_seconds() / 86400.0)
            is_release_or_feat = any(
                k in headline.lower() for k in ("release", "feat", "v1.", "v2.", "initial")
            )
            score = (min(total_diff, 6000) / 100.0) + (35.0 if is_release_or_feat else 0.0) - age_days * 2.5
            candidates.append(
                {
                    "score": score,
                    "repo": rname,
                    "description": repo.get("description") or "",
                    "lang": lang_obj.get("name") or "",
                    "lang_color": lang_obj.get("color") or "#e7c98a",
                    "headline": headline,
                    "date": fmt_short_date(c["committedDate"]),
                    "additions": adds,
                    "deletions": dels,
                }
            )
    candidates.sort(key=lambda c: c["score"], reverse=True)
    highlight = candidates[0] if candidates else None

    return {
        "period_label": period_label,
        "total_commits": public_commit_total,
        "commit_repo_count": len(commit_repos),
        "top_commit_repos": commit_repos[:5],
        "created_repos": created_repos[:6],
        "total_created_repos": len(created_repos),
        "total_prs": cc["totalPullRequestContributions"],
        "total_reviews": cc["totalPullRequestReviewContributions"],
        "total_issues": cc["totalIssueContributions"],
        "highlight": highlight,
    }


def diff_squares(adds: int, dels: int, theme: dict) -> list[str]:
    total = adds + dels
    if total == 0:
        return [theme["diff_neutral"]] * 5
    add_blocks = round(5 * adds / total)
    del_blocks = round(5 * dels / total)
    if adds > 0 and add_blocks == 0:
        add_blocks = 1
    if dels > 0 and del_blocks == 0 and add_blocks < 5:
        del_blocks = 1
    while add_blocks + del_blocks > 5:
        if add_blocks >= del_blocks:
            add_blocks -= 1
        else:
            del_blocks -= 1
    neutral = max(0, 5 - add_blocks - del_blocks)
    return (
        [theme["diff_add"]] * add_blocks
        + [theme["diff_del"]] * del_blocks
        + [theme["diff_neutral"]] * neutral
    )


def build_svg(activity: dict, theme_name: str) -> str:
    t = THEMES[theme_name]
    serif = "Georgia, 'Iowan Old Style', 'Palatino Linotype', 'Times New Roman', serif"
    sans = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
    mono = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"

    elements = []
    spine_x = 44
    content_x = 70

    # --- Header ---
    elements.append(
        f'    <text x="28" y="34" font-family="{sans}" font-size="9.5" font-weight="600" letter-spacing="1.8" fill="{t["eyebrow"]}">LIVE GITHUB CHRONICLE</text>'
    )
    elements.append(
        f'    <text x="28" y="59" font-family="{serif}" font-size="20" font-weight="400" fill="{t["title"]}">Contribution activity</text>'
    )

    # Top-right auto-sync pill
    badge_txt = f'AUTO-SYNCED · {activity["period_label"].upper()}'
    badge_w = max(180, int(len(badge_txt) * 6.5) + 34)
    badge_x = 812 - badge_w
    elements.append(
        f'    <g>\n'
        f'      <rect x="{badge_x}" y="26" width="{badge_w}" height="24" rx="6" fill="{t["pill_bg"]}" stroke="{t["pill_stroke"]}" stroke-width="1"/>\n'
        f'      <circle cx="{badge_x + 12}" cy="38" r="3" fill="{t["diff_add"]}"/>\n'
        f'      <text x="{badge_x + 21}" y="41.5" font-family="{mono}" font-size="9.5" font-weight="600" letter-spacing="0.6" fill="{t["pill_text"]}">{escape(badge_txt)}</text>\n'
        f'    </g>'
    )

    # Month header + horizontal rule (just like GitHub Contribution activity)
    y = 84
    period_display = activity["period_label"]
    period_w = len(period_display) * 7.2 + 12
    elements.append(
        f'    <text x="28" y="{y}" font-family="{sans}" font-size="11.5" font-weight="600" fill="{t["text"]}">{escape(period_display)}</text>'
    )
    elements.append(
        f'    <line x1="{28 + period_w:.0f}" y1="{y - 4}" x2="812" y2="{y - 4}" stroke="{t["divider"]}" stroke-width="1"/>'
    )

    # --- Node 1: Commits ---
    y = 114
    node1_y = y - 4
    n_commits = activity["total_commits"]
    n_repos = activity["commit_repo_count"]
    commit_word = "commit" if n_commits == 1 else "commits"
    repo_word = "repository" if n_repos == 1 else "repositories"

    node_overlays = []
    # Commit icon circle
    node_overlays.append(
        f'    <g transform="translate({spine_x}, {node1_y})">\n'
        f'      <circle cx="0" cy="0" r="12.5" fill="{t["node_bg"]}" stroke="{t["node_stroke"]}" stroke-width="1"/>\n'
        f'      <circle cx="0" cy="0" r="2.7" fill="none" stroke="{t["accent"]}" stroke-width="1.4"/>\n'
        f'      <line x1="-6.5" y1="0" x2="-3.1" y2="0" stroke="{t["accent"]}" stroke-width="1.4" stroke-linecap="round"/>\n'
        f'      <line x1="3.1" y1="0" x2="6.5" y2="0" stroke="{t["accent"]}" stroke-width="1.4" stroke-linecap="round"/>\n'
        f'    </g>'
    )
    elements.append(
        f'    <text x="{content_x}" y="{y}" font-family="{sans}" font-size="13.5" font-weight="600" fill="{t["heading"]}">Created {n_commits:,} {commit_word} in {n_repos} {repo_word}</text>'
    )

    top_repos = activity["top_commit_repos"]
    max_cnt = max((r["count"] for r in top_repos), default=1)
    y += 24
    bar_x = 696
    bar_w = 116
    for r in top_repos:
        cnt = r["count"]
        c_lbl = f'{cnt} {"commit" if cnt == 1 else "commits"}'
        fill_w = max(10.0, bar_w * ((cnt / max_cnt) ** 0.65))
        elements.append(
            f'    <g>\n'
            f'      <text x="{content_x}" y="{y}" font-family="{sans}" font-size="12" font-weight="500" fill="{t["repo_link"]}">{escape(r["name"])}</text>\n'
            f'      <text x="{bar_x - 14}" y="{y}" text-anchor="end" font-family="{mono}" font-size="11" fill="{t["muted"]}">{escape(c_lbl)}</text>\n'
            f'      <rect x="{bar_x}" y="{y - 7.5}" width="{bar_w}" height="6" rx="3" fill="{t["bar_track"]}"/>\n'
            f'      <rect x="{bar_x}" y="{y - 7.5}" width="{fill_w:.1f}" height="6" rx="3" fill="{t["bar_fill"]}" opacity="0.88"/>\n'
            f'    </g>'
        )
        y += 22

    # --- Node 2: Created repositories (if any) ---
    created = activity["created_repos"]
    last_node_y = node1_y
    if created:
        y += 14
        node2_y = y - 4
        last_node_y = node2_y
        n_cr = activity["total_created_repos"]
        cr_word = "repository" if n_cr == 1 else "repositories"
        node_overlays.append(
            f'    <g transform="translate({spine_x}, {node2_y})">\n'
            f'      <circle cx="0" cy="0" r="12.5" fill="{t["node_bg"]}" stroke="{t["node_stroke"]}" stroke-width="1"/>\n'
            f'      <rect x="-5" y="-5.5" width="10" height="11" rx="1.6" fill="none" stroke="{t["accent"]}" stroke-width="1.3"/>\n'
            f'      <line x1="-2.2" y1="-2" x2="2.4" y2="-2" stroke="{t["accent"]}" stroke-width="1.1" stroke-linecap="round"/>\n'
            f'      <line x1="-2.2" y1="1.2" x2="1.6" y2="1.2" stroke="{t["accent"]}" stroke-width="1.1" stroke-linecap="round"/>\n'
            f'    </g>'
        )
        elements.append(
            f'    <text x="{content_x}" y="{y}" font-family="{sans}" font-size="13.5" font-weight="600" fill="{t["heading"]}">Created {n_cr} {cr_word}</text>'
        )
        y += 24
        for r in created:
            # Tiny repo icon + repo link + language dot + date
            elements.append(
                f'    <g>\n'
                f'      <rect x="{content_x}" y="{y - 9.5}" width="9.5" height="11" rx="1.5" fill="none" stroke="{t["muted"]}" stroke-width="1.1" opacity="0.82"/>\n'
                f'      <line x1="{content_x + 2.5}" y1="{y - 6}" x2="{content_x + 7}" y2="{y - 6}" stroke="{t["muted"]}" stroke-width="1" stroke-linecap="round" opacity="0.82"/>\n'
                f'      <line x1="{content_x + 2.5}" y1="{y - 3}" x2="{content_x + 6}" y2="{y - 3}" stroke="{t["muted"]}" stroke-width="1" stroke-linecap="round" opacity="0.82"/>\n'
                f'      <text x="{content_x + 17}" y="{y}" font-family="{sans}" font-size="12" font-weight="500" fill="{t["repo_link"]}">{escape(r["name"])}</text>\n'
                f'      <circle cx="642" cy="{y - 3.8}" r="4" fill="{escape(r["color"])}"/>\n'
                f'      <text x="652" y="{y}" font-family="{sans}" font-size="11.5" fill="{t["muted"]}">{escape(r["lang"])}</text>\n'
                f'      <text x="812" y="{y}" text-anchor="end" font-family="{mono}" font-size="11" fill="{t["muted"]}">{escape(r["date"])}</text>\n'
                f'    </g>'
            )
            y += 22

    # --- Node 3: Featured Highlight Card (echoing Weaxs's bordered PR card with diff squares) ---
    hl = activity.get("highlight")
    if hl:
        y += 14
        node3_y = y - 4
        last_node_y = node3_y
        node_overlays.append(
            f'    <g transform="translate({spine_x}, {node3_y})">\n'
            f'      <circle cx="0" cy="0" r="12.5" fill="{t["node_bg"]}" stroke="{t["node_stroke"]}" stroke-width="1"/>\n'
            f'      <path d="M0 -6.2 L1.7 -1.7 L6.2 0 L1.7 1.7 L0 6.2 L-1.7 1.7 L-6.2 0 L-1.7 -1.7 Z" fill="{t["accent"]}" opacity="0.92"/>\n'
            f'    </g>'
        )
        elements.append(
            f'    <text x="{content_x}" y="{y}" font-family="{sans}" font-size="13.5" font-weight="500" fill="{t["text"]}">Latest milestone in <tspan font-weight="600" fill="{t["heading"]}">{escape(hl["repo"])}</tspan></text>'
        )
        elements.append(
            f'    <text x="812" y="{y}" text-anchor="end" font-family="{mono}" font-size="11" fill="{t["muted"]}">{escape(hl["date"])}</text>'
        )

        # Inset milestone card
        card_y = y + 14
        card_w = 812 - content_x
        desc_clean = truncate(hl["description"], 168)
        desc_lines = textwrap.wrap(desc_clean, width=88)[:2]
        if len(desc_lines) == 2 and len(desc_clean) > len(" ".join(desc_lines)):
            desc_lines[1] = truncate(desc_lines[1], 84)
        card_h = 84 + (16 if len(desc_lines) > 1 else 0)

        # Headline
        headline_txt = truncate(hl["headline"], 78)
        adds = hl["additions"]
        dels = hl["deletions"]
        squares = diff_squares(adds, dels, t)

        add_str = f"+{adds:,}"
        del_str = f"-{dels:,}"
        footer_y = card_y + card_h - 15
        # Compute x positions cleanly for +add -del [][][][][] lines changed
        x_cur = content_x + 18
        add_x = x_cur
        del_x = add_x + len(add_str) * 7.2 + 8
        sq_x0 = del_x + len(del_str) * 7.2 + 10
        sq_svg = []
        for idx, sq_col in enumerate(squares):
            sq_svg.append(
                f'      <rect x="{sq_x0 + idx * 10:.1f}" y="{footer_y - 8.5}" width="8" height="8" rx="1.5" fill="{sq_col}"/>'
            )
        meta_x = sq_x0 + 5 * 10 + 8
        lang_suffix = f'  ·  {hl["lang"]}' if hl["lang"] else ""

        desc_svg = []
        for i, line in enumerate(desc_lines):
            desc_svg.append(
                f'      <text x="{content_x + 18}" y="{card_y + 46 + i * 16}" font-family="{sans}" font-size="11.5" fill="{t["muted"]}">{escape(line)}</text>'
            )

        elements.append(
            f'    <g>\n'
            f'      <rect x="{content_x}" y="{card_y}" width="{card_w}" height="{card_h}" rx="8" fill="{t["inset_bg"]}" stroke="{t["inset_border"]}" stroke-width="1"/>\n'
            f'      <circle cx="{content_x + 23}" cy="{card_y + 22}" r="3.2" fill="none" stroke="{t["accent"]}" stroke-width="1.5"/>\n'
            f'      <line x1="{content_x + 16}" y1="{card_y + 22}" x2="{content_x + 19.5}" y2="{card_y + 22}" stroke="{t["accent"]}" stroke-width="1.4" stroke-linecap="round"/>\n'
            f'      <line x1="{content_x + 26.5}" y1="{card_y + 22}" x2="{content_x + 30}" y2="{card_y + 22}" stroke="{t["accent"]}" stroke-width="1.4" stroke-linecap="round"/>\n'
            f'      <text x="{content_x + 38}" y="{card_y + 26}" font-family="{sans}" font-size="13.5" font-weight="600" fill="{t["title"]}">{escape(headline_txt)}</text>\n'
            + "\n".join(desc_svg)
            + "\n"
            f'      <text x="{add_x:.1f}" y="{footer_y}" font-family="{mono}" font-size="11.5" font-weight="600" fill="{t["diff_add"]}">{escape(add_str)}</text>\n'
            f'      <text x="{del_x:.1f}" y="{footer_y}" font-family="{mono}" font-size="11.5" font-weight="600" fill="{t["diff_del"]}">{escape(del_str)}</text>\n'
            + "\n".join(sq_svg)
            + "\n"
            f'      <text x="{meta_x:.1f}" y="{footer_y}" font-family="{sans}" font-size="11.5" fill="{t["muted"]}">lines changed{escape(lang_suffix)}</text>\n'
            f'    </g>'
        )
        y = card_y + card_h

    total_height = y + 26
    spine_top = 92
    spine_bottom = max(last_node_y + 20, total_height - 24)

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {total_height}" width="{WIDTH}" height="{total_height}" role="img" aria-label="GitHub Contribution Activity Timeline for {escape(USERNAME)} ({escape(activity["period_label"])})">
  <defs>
    <radialGradient id="tlAmbient" cx="88%" cy="18%" r="46%">
      <stop offset="0%" stop-color="{t["glow"]}" stop-opacity="{t["glow_opacity"]}"/>
      <stop offset="100%" stop-color="{t["glow"]}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="tlBottomGlow" cx="12%" cy="86%" r="42%">
      <stop offset="0%" stop-color="{t["glow"]}" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="{t["glow"]}" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="tlClip">
      <rect x="0" y="0" width="{WIDTH}" height="{total_height}" rx="12"/>
    </clipPath>
  </defs>

  <g clip-path="url(#tlClip)">
    <rect width="{WIDTH}" height="{total_height}" fill="{t["bg"]}"/>
    <rect width="{WIDTH}" height="{total_height}" fill="url(#tlAmbient)"/>
    <rect width="{WIDTH}" height="{total_height}" fill="url(#tlBottomGlow)"/>
    <rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{total_height - 1}" rx="12" fill="none" stroke="{t["border"]}" stroke-width="1"/>
    <rect x="0" y="22" width="3" height="{total_height - 44}" rx="1.5" fill="{t["accent_bar"]}" opacity="0.82"/>

    <!-- Vertical Timeline Spine -->
    <line x1="{spine_x}" y1="{spine_top}" x2="{spine_x}" y2="{spine_bottom}" stroke="{t["spine"]}" stroke-width="1.5"/>

{chr(10).join(elements)}
{chr(10).join(node_overlays)}
  </g>
</svg>
'''
    return svg


def main():
    token = get_token()
    activity = fetch_activity(token)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("dark", "light"):
        svg_text = build_svg(activity, theme)
        ET.fromstring(svg_text)  # strict XML validation
        out_path = OUT_DIR / f"activity-timeline-{theme}.svg"
        out_path.write_text(svg_text, encoding="utf-8")
        print(f"Wrote & XML-validated {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
