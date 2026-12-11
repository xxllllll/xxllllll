#!/usr/bin/env python3
"""
零依赖 GitHub Profile SVG 生成器（仅使用 Python 3 标准库）。

核心能力：
1. 优先通过 PROFILE_TOKEN（Fine-grained PAT 或 Classic PAT）调用 GitHub GraphQL
   拉取账号下全部原创仓库（含私有仓库）的语言字节占比、仓库计数与注册年份。
2. 真实 365 天贡献日历三层获取策略：
   - 优先使用 GraphQL contributionsCollection（关闭 Private Profile 时单次请求完成）；
   - 若账号开启了「Make profile private and hide activity」导致标准日历返回 0，
     则自动使用 PROFILE_TOKEN 聚合全部近一年有推送的原创仓库提交历史（仅统计按日期汇总数，
     绝不泄露任何私有仓库名称或提交信息）；
   - 无 PROFILE_TOKEN 时回退到公开贡献墙 HTML 与 data/stats.json 缓存。
3. 渲染深/浅双主题统一视觉风格 SVG（零 <script>、零外部 CDN，100% 兼容 GitHub README）：
   - assets/banner-{dark,light}.svg          固定高度零抖动纯 CSS 打字机 Banner
   - assets/snake-{dark,light}.svg           纯 CSS 丝滑贪吃蛇吃真实贡献墙动画
   - assets/skyline-{dark,light}.svg         横平竖直斜二测 3D 贡献地形图
   - assets/languages-{dark,light}.svg       左下角真实语言占比与概览卡
   - assets/projects-header-{dark,light}.svg & assets/project-<i>-{dark,light}.svg
4. 按 config.json 自动同步生成 README.md。
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
DATA_DIR = ROOT / "data"
STATS_PATH = DATA_DIR / "stats.json"
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"

FONT_SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
FONT_MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace"

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "card_bg": "#0d1117",
        "panel_bg": "#121822",
        "subtle_bg": "#18202c",
        "border": "#263042",
        "border_soft": "#212936",
        "fg": "#e6edf3",
        "fg_muted": "#8b949e",
        "fg_subtle": "#6e7681",
        "accent": "#58a6ff",
        "accent_bg": "#13233a",
        "accent_border": "#1f4b82",
        "online": "#3fb950",
        "grid_line": "rgba(148,163,184,0.06)",
        "bar_track": "#21262d",
        "base_top": "#151c27",
        "base_front": "#0f151f",
        "base_side": "#0a0f16",
        "base_stroke": "#263244",
        "levels": [
            {"top": "#212936", "front": "#161b22", "side": "#0f141b"},
            {"top": "#1f7a34", "front": "#165b26", "side": "#0e411b"},
            {"top": "#2ea043", "front": "#238636", "side": "#196c2e"},
            {"top": "#3fb950", "front": "#2ea043", "side": "#238636"},
            {"top": "#56d364", "front": "#3fb950", "side": "#2ea043"},
        ],
        "snake_cells": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
        "snake_head": "#a855f7",
        "snake_body": "#818cf8",
    },
    "light": {
        "card_bg": "#ffffff",
        "panel_bg": "#f8fafc",
        "subtle_bg": "#f1f5f9",
        "border": "#d8dee4",
        "border_soft": "#e5e9ef",
        "fg": "#1f2328",
        "fg_muted": "#59636e",
        "fg_subtle": "#6e7781",
        "accent": "#0969da",
        "accent_bg": "#ddf4ff",
        "accent_border": "#80ccff",
        "online": "#1a7f37",
        "grid_line": "rgba(15,23,42,0.045)",
        "bar_track": "#eaeef2",
        "base_top": "#f1f5f9",
        "base_front": "#e2e8f0",
        "base_side": "#cbd5e1",
        "base_stroke": "#cbd5e1",
        "levels": [
            {"top": "#edf2f7", "front": "#dde4ec", "side": "#cbd5e1"},
            {"top": "#9be9a8", "front": "#7ad88c", "side": "#5fc473"},
            {"top": "#40c463", "front": "#31ac51", "side": "#259142"},
            {"top": "#30a14e", "front": "#24873e", "side": "#1c6f32"},
            {"top": "#216e39", "front": "#18572c", "side": "#124221"},
        ],
        "snake_cells": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
        "snake_head": "#7c3aed",
        "snake_body": "#6366f1",
    },
}

DEFAULT_LANG_COLORS: dict[str, str] = {
    "Python": "#3572A5",
    "TypeScript": "#3178c6",
    "Go": "#00ADD8",
    "Rust": "#dea584",
    "Dart": "#00B4AB",
    "JavaScript": "#f1e05a",
    "Vue": "#41b883",
    "C": "#555555",
    "C++": "#f34b7d",
    "Swift": "#F05138",
    "Kotlin": "#A97BFF",
}


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def http_json(url: str, payload: dict[str, Any], token: str) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": "xxllllll-profile-generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get_text(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; xxllllll-profile-generator)",
            "Accept": "text/html,application/xhtml+xml",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="replace")


def build_weeks_from_daily_counts(
    daily_counts: dict[str, int],
    end_date: dt.date,
    num_weeks: int = 52,
) -> tuple[int, list[list[dict[str, Any]]]]:
    """把按日期聚合的每日提交数转为标准 52×7 贡献网格并按分位数计算 0..4 热力等级。"""
    # 找到包含 end_date 的最后一周周日作为起点基准
    end_sunday = end_date - dt.timedelta(days=(end_date.weekday() + 1) % 7)
    start_sunday = end_sunday - dt.timedelta(weeks=num_weeks - 1)

    nonzero = sorted(c for d_str, c in daily_counts.items() if c > 0 and d_str >= start_sunday.isoformat())
    if nonzero:
        q1 = nonzero[max(0, int(len(nonzero) * 0.25) - 1)]
        q2 = nonzero[max(0, int(len(nonzero) * 0.55) - 1)]
        q3 = nonzero[max(0, int(len(nonzero) * 0.82) - 1)]
    else:
        q1, q2, q3 = 1, 3, 6

    def to_level(cnt: int) -> int:
        if cnt <= 0:
            return 0
        if cnt <= q1:
            return 1
        if cnt <= q2:
            return 2
        if cnt <= q3:
            return 3
        return 4

    weeks: list[list[dict[str, Any]]] = []
    total = 0
    for w in range(num_weeks):
        week_days: list[dict[str, Any]] = []
        for d in range(7):
            cur = start_sunday + dt.timedelta(days=w * 7 + d)
            if cur > end_date:
                continue
            ds = cur.isoformat()
            cnt = int(daily_counts.get(ds, 0))
            total += cnt
            week_days.append({"date": ds, "count": cnt, "level": to_level(cnt)})
        if week_days:
            weeks.append(week_days)
    return total, weeks


def fetch_repo_commit_calendar(
    token: str,
    viewer_id: str,
    owner: str,
    active_repo_names: list[str],
    since_iso: str,
    end_date: dt.date,
) -> tuple[int, list[list[dict[str, Any]]]]:
    """当账号启用 Private Profile 时，直接分页聚合近一年原创仓库提交历史（按北京时间+08:00归日）。"""
    repo_query = """
    query($owner: String!, $name: String!, $since: GitTimestamp!, $authorId: ID!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        defaultBranchRef {
          target {
            ... on Commit {
              history(first: 100, after: $cursor, since: $since, author: {id: $authorId}) {
                pageInfo {
                  hasNextPage
                  endCursor
                }
                nodes {
                  committedDate
                }
              }
            }
          }
        }
      }
    }
    """

    tz_cn = dt.timezone(dt.timedelta(hours=8))
    daily_counts: dict[str, int] = {}

    for repo_name in active_repo_names:
        cursor: str | None = None
        pages = 0
        while pages < 35:  # 单仓上限 3500 条近一年提交，防极端超大仓超时
            pages += 1
            res = http_json(
                "https://api.github.com/graphql",
                {
                    "query": repo_query,
                    "variables": {
                        "owner": owner,
                        "name": repo_name,
                        "since": since_iso,
                        "authorId": viewer_id,
                        "cursor": cursor,
                    },
                },
                token,
            )
            repo = (res.get("data") or {}).get("repository") or {}
            target = (repo.get("defaultBranchRef") or {}).get("target") or {}
            hist = target.get("history") or {}
            for node in hist.get("nodes") or []:
                ts = node.get("committedDate")
                if not ts:
                    continue
                parsed = dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(tz_cn)
                day_key = parsed.date().isoformat()
                daily_counts[day_key] = daily_counts.get(day_key, 0) + 1

            pi = hist.get("pageInfo") or {}
            if pi.get("hasNextPage") and pi.get("endCursor"):
                cursor = pi["endCursor"]
            else:
                break

    return build_weeks_from_daily_counts(daily_counts, end_date, num_weeks=52)


def fetch_graphql_stats(token: str, exclude_langs: set[str], max_langs: int) -> dict[str, Any] | None:
    """使用 PROFILE_TOKEN 拉取全部原创仓库语言占比、仓库计数与贡献日历。"""
    query = """
    query($cursor: String) {
      viewer {
        id
        login
        createdAt
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                contributionLevel
              }
            }
          }
        }
        allRepos: repositories(first: 1, ownerAffiliations: OWNER) {
          totalCount
        }
        repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false, orderBy: {field: PUSHED_AT, direction: DESC}) {
          totalCount
          pageInfo {
            hasNextPage
            endCursor
          }
          nodes {
            name
            isPrivate
            pushedAt
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node {
                  name
                  color
                }
              }
            }
          }
        }
      }
    }
    """

    lang_totals: dict[str, dict[str, Any]] = {}
    cursor: str | None = None
    viewer_id = ""
    viewer_login = ""
    total_repos = 0
    original_repos = 0
    has_private_seen = False
    created_year: int | None = None
    calendar_weeks: list[list[dict[str, Any]]] = []
    calendar_total = 0
    active_repos: list[str] = []

    now_utc = dt.datetime.now(dt.timezone.utc)
    one_year_ago = now_utc - dt.timedelta(days=366)
    since_iso = one_year_ago.strftime("%Y-%m-%dT00:00:00Z")

    level_map = {
        "NONE": 0,
        "FIRST_QUARTILE": 1,
        "SECOND_QUARTILE": 2,
        "THIRD_QUARTILE": 3,
        "FOURTH_QUARTILE": 4,
    }

    while True:
        res = http_json(
            "https://api.github.com/graphql",
            {"query": query, "variables": {"cursor": cursor}},
            token,
        )
        if res.get("errors") and not res.get("data"):
            print(f"[warn] GraphQL errors: {res['errors']}", file=sys.stderr)
            return None

        viewer = (res.get("data") or {}).get("viewer")
        if not viewer:
            return None

        viewer_id = viewer.get("id") or viewer_id
        viewer_login = viewer.get("login") or viewer_login
        if created_year is None and viewer.get("createdAt"):
            created_year = int(viewer["createdAt"][:4])
        total_repos = (viewer.get("allRepos") or {}).get("totalCount", total_repos)
        repos = viewer.get("repositories") or {}
        original_repos = repos.get("totalCount", original_repos)

        if not calendar_weeks:
            cal = (viewer.get("contributionsCollection") or {}).get("contributionCalendar") or {}
            calendar_total = int(cal.get("totalContributions") or 0)
            for w in cal.get("weeks") or []:
                days = [
                    {
                        "date": d["date"],
                        "count": int(d["contributionCount"]),
                        "level": level_map.get(d["contributionLevel"], 0),
                    }
                    for d in (w.get("contributionDays") or [])
                ]
                if days:
                    calendar_weeks.append(days)

        for node in repos.get("nodes") or []:
            if not node:
                continue
            if node.get("isPrivate"):
                has_private_seen = True
            pushed_at = node.get("pushedAt") or ""
            if pushed_at >= since_iso and node.get("name"):
                active_repos.append(node["name"])
            for edge in (node.get("languages") or {}).get("edges") or []:
                name = edge["node"]["name"]
                if name in exclude_langs:
                    continue
                size = int(edge["size"] or 0)
                if size <= 0:
                    continue
                color = edge["node"].get("color") or DEFAULT_LANG_COLORS.get(name, "#8b949e")
                if name not in lang_totals:
                    lang_totals[name] = {"name": name, "color": color, "size": 0}
                lang_totals[name]["size"] += size

        page_info = repos.get("pageInfo") or {}
        if page_info.get("hasNextPage") and page_info.get("endCursor"):
            cursor = page_info["endCursor"]
        else:
            break

    # 若账号开启了「Make profile private」，contributionsCollection 返回 0，则直接聚合近一年提交历史
    if calendar_total == 0 and viewer_id and viewer_login and active_repos:
        print(
            f"[info] Standard contributionsCollection is 0 (private profile enabled); "
            f"aggregating commit history across {len(active_repos)} active original repos..."
        )
        end_date = now_utc.astimezone(dt.timezone(dt.timedelta(hours=8))).date()
        calendar_total, calendar_weeks = fetch_repo_commit_calendar(
            token, viewer_id, viewer_login, active_repos, since_iso, end_date
        )

    total_bytes = sum(item["size"] for item in lang_totals.values())
    ranked = sorted(lang_totals.values(), key=lambda x: x["size"], reverse=True)[:max_langs]
    languages = [
        {
            "name": item["name"],
            "color": item["color"],
            "percent": round((item["size"] / total_bytes) * 100, 1) if total_bytes > 0 else 0.0,
        }
        for item in ranked
    ]

    return {
        "has_private_seen": has_private_seen,
        "created_year": created_year,
        "total_repos": total_repos,
        "original_repos": original_repos,
        "languages": languages,
        "calendar_total": calendar_total,
        "calendar_weeks": calendar_weeks,
    }


def fetch_public_contributions(username: str) -> tuple[int, list[list[dict[str, Any]]]] | None:
    """无私仓 token 时，尝试解析公开贡献墙 HTML。"""
    url = f"https://github.com/users/{username}/contributions"
    try:
        page = http_get_text(url)
    except Exception as exc:
        print(f"[warn] Failed to fetch public contributions HTML: {exc}", file=sys.stderr)
        return None

    tip_counts: dict[str, int] = {}
    for m in re.finditer(
        r'<tool-tip[^>]*\bfor="(contribution-day-component-[^"]+)"[^>]*>([^<]+)</tool-tip>',
        page,
    ):
        comp_id, text = m.group(1), m.group(2).strip()
        num_match = re.match(r"^([\d,]+)\s+contribution", text)
        tip_counts[comp_id] = int(num_match.group(1).replace(",", "")) if num_match else 0

    day_entries: list[dict[str, Any]] = []
    for m in re.finditer(r'<td\b[^>]*class="ContributionCalendar-day"[^>]*>', page):
        tag = m.group(0)
        date_m = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        level_m = re.search(r'data-level="([0-4])"', tag)
        id_m = re.search(r'id="(contribution-day-component-[^"]+)"', tag)
        if not (date_m and level_m):
            continue
        comp_id = id_m.group(1) if id_m else ""
        level = int(level_m.group(1))
        count = tip_counts.get(comp_id, [0, 1, 4, 8, 14][level])
        day_entries.append({"date": date_m.group(1), "level": level, "count": count})

    if not day_entries:
        return None

    day_entries.sort(key=lambda x: x["date"])
    weeks: list[list[dict[str, Any]]] = []
    current_week: list[dict[str, Any]] = []
    for item in day_entries:
        d = dt.date.fromisoformat(item["date"])
        if d.weekday() == 6 and current_week:
            weeks.append(current_week)
            current_week = []
        current_week.append(item)
    if current_week:
        weeks.append(current_week)

    total = sum(d["count"] for d in day_entries)
    return total, weeks


def load_cached_stats() -> dict[str, Any]:
    if STATS_PATH.exists():
        try:
            return json.loads(STATS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def collect_data(
    config: dict[str, Any],
    from_cache: bool = False,
) -> tuple[dict[str, Any], list[list[dict[str, Any]]]]:
    username = config["username"]
    exclude_langs = set(config.get("exclude_languages") or [])
    max_langs = int(config.get("max_languages", 5))
    cached = load_cached_stats()

    if from_cache and cached.get("languages") and cached.get("daily_counts"):
        end_date = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
        _, weeks = build_weeks_from_daily_counts(cached["daily_counts"], end_date, num_weeks=52)
        print("[info] Loaded stats and daily calendar directly from data/stats.json cache.")
        return cached, weeks

    token = os.environ.get("PROFILE_TOKEN", "").strip() or os.environ.get("GH_TOKEN", "").strip()
    gql: dict[str, Any] | None = None
    if token:
        try:
            gql = fetch_graphql_stats(token, exclude_langs, max_langs)
            if gql:
                print(
                    f"[info] GraphQL loaded: repos={gql['total_repos']} "
                    f"(original={gql['original_repos']}, private_seen={gql['has_private_seen']}, "
                    f"yearly_contribs={gql['calendar_total']})"
                )
        except Exception as exc:
            print(f"[warn] GraphQL fetch failed, falling back to cache: {exc}", file=sys.stderr)

    stats: dict[str, Any] = {
        "since_year": int(config.get("since_year", 2018)),
        "total_repos": cached.get("total_repos", 0),
        "original_repos": cached.get("original_repos", 0),
        "languages": cached.get("languages", []),
        "yearly_contributions": cached.get("yearly_contributions", 0),
        "daily_counts": cached.get("daily_counts", {}),
        "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
    }

    if gql:
        if gql.get("created_year"):
            stats["since_year"] = gql["created_year"]
        if gql["has_private_seen"] or not stats["languages"]:
            stats["total_repos"] = gql["total_repos"]
            stats["original_repos"] = gql["original_repos"]
            stats["languages"] = gql["languages"]
        else:
            print("[info] Token has no private repo access; keeping cached multi-repo language mix.")

    weeks: list[list[dict[str, Any]]] = []
    if gql and gql.get("calendar_total", 0) > 0 and gql.get("calendar_weeks"):
        stats["yearly_contributions"] = gql["calendar_total"]
        weeks = gql["calendar_weeks"]
        # 仅保存“日期 -> 提交数”纯数值映射（绝不含任何仓库名或隐私）
        stats["daily_counts"] = {
            day["date"]: day["count"]
            for w in weeks
            for day in w
            if day.get("count", 0) > 0
        }
    else:
        pub = fetch_public_contributions(username)
        if pub and pub[0] > 0:
            stats["yearly_contributions"], weeks = pub
            stats["daily_counts"] = {
                day["date"]: day["count"]
                for w in weeks
                for day in w
                if day.get("count", 0) > 0
            }
        elif stats.get("daily_counts"):
            print("[info] Using cached daily contribution counts.")
            end_date = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
            stats["yearly_contributions"], weeks = build_weeks_from_daily_counts(
                stats["daily_counts"], end_date, num_weeks=52
            )

    if not weeks:
        end_date = dt.date.today()
        _, weeks = build_weeks_from_daily_counts({}, end_date, num_weeks=52)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return stats, weeks


def normalize_grid(weeks: list[list[dict[str, Any]]], max_weeks: int = 52) -> list[list[dict[str, Any]]]:
    recent = weeks[-max_weeks:]
    grid: list[list[dict[str, Any]]] = []
    for week in recent:
        slots: list[dict[str, Any]] = [{"date": "", "level": 0, "count": 0} for _ in range(7)]
        for day in week:
            if not day.get("date"):
                continue
            row = (dt.date.fromisoformat(day["date"]).weekday() + 1) % 7
            slots[row] = day
        grid.append(slots)
    return grid


def render_banner_svg(config: dict[str, Any], theme_name: str) -> str:
    """渲染固定尺寸、零换行抖动的纯 CSS 打字机 SVG Banner。"""
    t = THEMES[theme_name]
    W, H = 840, 126
    status_line = esc(config["status_line"])
    greeting = esc(config["greeting"])
    lines: list[str] = config["typing_lines"]
    n = len(lines)
    sec_per_line = 4.2
    total_sec = round(n * sec_per_line, 2)

    char_w = 9.05
    text_x = 46.0
    text_y = 97.0

    css_rules: list[str] = [
        "@keyframes pulseDot{0%,100%{opacity:1}50%{opacity:.35}}",
        "@keyframes blinkCaret{0%,49%{opacity:1}50%,100%{opacity:0}}",
        ".dot{animation:pulseDot 2.2s ease-in-out infinite}",
        ".caret-blink{animation:blinkCaret .9s steps(1) infinite}",
    ]

    clip_defs: list[str] = []
    line_nodes: list[str] = []

    for idx, raw_line in enumerate(lines):
        chars = len(raw_line)
        full_w = round(chars * char_w + 4, 1)
        seg = 100.0 / n
        p0 = idx * seg
        p_in = p0 + seg * 0.02
        p_typed = p0 + seg * 0.32
        p_hold = p0 + seg * 0.72
        p_erased = p0 + seg * 0.94
        p_end = (idx + 1) * seg

        css_rules.append(
            f"@keyframes clipLine{idx}{{"
            f"0%,{p0:.3f}%{{width:0px}}"
            f"{p_in:.3f}%{{width:0px;animation-timing-function:steps({chars},end)}}"
            f"{p_typed:.3f}%{{width:{full_w}px;animation-timing-function:linear}}"
            f"{p_hold:.3f}%{{width:{full_w}px;animation-timing-function:steps({chars},end)}}"
            f"{p_erased:.3f}%,100%{{width:0px}}"
            f"}}"
        )
        if idx == 0:
            vis_kf = f"0%,{p_end - 0.05:.3f}%{{opacity:1}}{p_end:.3f}%,100%{{opacity:0}}"
        elif idx == n - 1:
            vis_kf = f"0%,{p0 - 0.05:.3f}%{{opacity:0}}{p0:.3f}%,99.950%{{opacity:1}}100%{{opacity:0}}"
        else:
            vis_kf = (
                f"0%,{p0 - 0.05:.3f}%{{opacity:0}}"
                f"{p0:.3f}%,{p_end - 0.05:.3f}%{{opacity:1}}"
                f"{p_end:.3f}%,100%{{opacity:0}}"
            )
        css_rules.append(f"@keyframes visLine{idx}{{{vis_kf}}}")
        css_rules.append(
            f"@keyframes caretLine{idx}{{"
            f"0%,{p0:.3f}%{{transform:translateX(0px)}}"
            f"{p_in:.3f}%{{transform:translateX(0px);animation-timing-function:steps({chars},end)}}"
            f"{p_typed:.3f}%{{transform:translateX({full_w}px);animation-timing-function:linear}}"
            f"{p_hold:.3f}%{{transform:translateX({full_w}px);animation-timing-function:steps({chars},end)}}"
            f"{p_erased:.3f}%,100%{{transform:translateX(0px)}}"
            f"}}"
        )
        css_rules.append(f".clip-rect-{idx}{{animation:clipLine{idx} {total_sec}s infinite}}")
        css_rules.append(f".line-grp-{idx}{{opacity:0;animation:visLine{idx} {total_sec}s infinite}}")
        css_rules.append(f".caret-move-{idx}{{animation:caretLine{idx} {total_sec}s infinite}}")

        clip_defs.append(
            f'<clipPath id="cp{idx}">'
            f'<rect class="clip-rect-{idx}" x="{text_x}" y="76" width="0" height="28"/>'
            f"</clipPath>"
        )
        line_nodes.append(
            f'<g class="line-grp-{idx}">'
            f'<text x="{text_x}" y="{text_y}" clip-path="url(#cp{idx})" '
            f'fill="{t["accent"]}" font-size="15" font-weight="500" '
            f'font-family="{FONT_MONO}" xml:space="preserve">{esc(raw_line)}</text>'
            f'<g class="caret-move-{idx}">'
            f'<rect class="caret-blink" x="{text_x + 2}" y="83" width="2.2" height="17" rx="1" fill="{t["accent"]}"/>'
            f"</g></g>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{greeting}">
  <defs>
    <pattern id="grid-{theme_name}" width="24" height="24" patternUnits="userSpaceOnUse">
      <path d="M 24 0 L 0 0 0 24" fill="none" stroke="{t['grid_line']}" stroke-width="1"/>
    </pattern>
    <radialGradient id="glow-{theme_name}" cx="92%" cy="18%" r="48%">
      <stop offset="0%" stop-color="{t['accent']}" stop-opacity="{0.14 if theme_name == 'dark' else 0.08}"/>
      <stop offset="100%" stop-color="{t['accent']}" stop-opacity="0"/>
    </radialGradient>
    {"".join(clip_defs)}
  </defs>
  <style>{" ".join(css_rules)}</style>

  <rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="14" fill="{t['panel_bg']}" stroke="{t['border']}"/>
  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="13.5" fill="url(#grid-{theme_name})"/>
  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="13.5" fill="url(#glow-{theme_name})"/>

  <circle class="dot" cx="30" cy="31" r="4" fill="{t['online']}"/>
  <text x="42" y="35" fill="{t['fg_muted']}" font-size="12" font-weight="500" font-family="{FONT_MONO}" letter-spacing="0.04em">{status_line}</text>

  <text x="26" y="68" fill="{t['fg']}" font-size="26" font-weight="700" font-family="{FONT_SANS}" letter-spacing="-0.02em">{greeting}</text>

  <text x="26" y="{text_y}" fill="{t['accent']}" fill-opacity="0.65" font-size="15" font-weight="600" font-family="{FONT_MONO}">&gt;</text>
  {"".join(line_nodes)}
</svg>
"""


def render_snake_svg(weeks: list[list[dict[str, Any]]], theme_name: str) -> str:
    """渲染纯 CSS 动画贪吃蛇吃真实贡献墙 SVG（零 <script>，100% 兼容 GitHub README）。"""
    t = THEMES[theme_name]
    W, H = 840, 162
    grid = normalize_grid(weeks, max_weeks=51)
    cols = len(grid)
    cell, gap = 12.0, 3.4
    pitch = cell + gap
    grid_w = cols * pitch - gap
    grid_h = 7 * pitch - gap
    ox = (W - grid_w) / 2.0
    oy = 44.0

    # 构建 S 型等速蛇行拐点路径（仅 cols*2 个拐点，linear 匀速丝滑移动）
    waypoints: list[tuple[int, int, int]] = []  # (dist_units, col, row)
    dist = 0
    for c in range(cols):
        if c % 2 == 0:
            waypoints.append((dist, c, 0))
            dist += 6
            waypoints.append((dist, c, 6))
        else:
            waypoints.append((dist, c, 6))
            dist += 6
            waypoints.append((dist, c, 0))
        if c < cols - 1:
            dist += 1
    total_units = max(dist, 1)

    active_pct = 94.0  # 0%..94% 走完整图，94%..100% 短暂淡出后平滑重置
    duration = 28.0
    unit_sec = (duration * (active_pct / 100.0)) / total_units

    # 单份共享蛇形位移动画 keyframes
    kf_steps: list[str] = []
    for u, c, r in waypoints:
        pct = (u / total_units) * active_pct
        tx = ox + c * pitch
        ty = oy + r * pitch
        kf_steps.append(f"{pct:.3f}%{{transform:translate({tx:.1f}px,{ty:.1f}px);opacity:1}}")
    last_x = ox + waypoints[-1][1] * pitch
    last_y = oy + waypoints[-1][2] * pitch
    first_x = ox
    first_y = oy
    kf_steps.append(f"95.500%{{transform:translate({last_x:.1f}px,{last_y:.1f}px);opacity:0}}")
    kf_steps.append(f"98.000%{{transform:translate({first_x:.1f}px,{first_y:.1f}px);opacity:0}}")
    kf_steps.append(f"100.000%{{transform:translate({first_x:.1f}px,{first_y:.1f}px);opacity:1}}")

    css_parts: list[str] = [f"@keyframes snkMove{{{''.join(kf_steps)}}}"]

    base_cells: list[str] = []
    green_cells: list[str] = []
    active_days = 0

    for c in range(cols):
        for r in range(7):
            x = ox + c * pitch
            y = oy + r * pitch
            base_cells.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell:.0f}" height="{cell:.0f}" '
                f'rx="2.6" fill="{t["snake_cells"][0]}"/>'
            )
            lv = grid[c][r]["level"]
            if lv > 0:
                active_days += 1
                # 蛇头经过 (c, r) 时的精确路程单位
                step_u = c * 7 + (r if c % 2 == 0 else (6 - r))
                p_eat = (step_u / total_units) * active_pct
                p_before = max(0.0, p_eat - 0.12)
                p_after = min(95.0, p_eat + 0.18)
                cls = f"e{step_u}"
                css_parts.append(
                    f"@keyframes {cls}{{0%,{p_before:.2f}%{{opacity:1}}"
                    f"{p_after:.2f}%,96.5%{{opacity:0}}99%,100%{{opacity:1}}}}"
                    f".{cls}{{animation:{cls} {duration:.1f}s linear infinite}}"
                )
                green_cells.append(
                    f'<rect class="{cls}" x="{x:.1f}" y="{y:.1f}" width="{cell:.0f}" height="{cell:.0f}" '
                    f'rx="2.6" fill="{t["snake_cells"][lv]}"/>'
                )

    # 6 节渐变蛇身：通过精确负延迟紧随蛇头同步转弯
    snake_nodes: list[str] = []
    segments = 6
    for idx in range(segments - 1, -1, -1):
        # idx=0 是蛇头，delay=0s；idx=1..5 依次落后 idx * unit_sec
        delay = -(duration - idx * unit_sec) if idx > 0 else 0.0
        shrink = idx * 0.75
        size = cell - shrink
        pad = shrink / 2.0
        fill = t["snake_head"] if idx == 0 else t["snake_body"]
        op = max(0.42, 1.0 - idx * 0.11)
        snake_nodes.append(
            f'<g style="animation:snkMove {duration:.1f}s linear {delay:.3f}s infinite">'
            f'<rect x="{pad:.2f}" y="{pad:.2f}" width="{size:.2f}" height="{size:.2f}" '
            f'rx="3.4" fill="{fill}" fill-opacity="{op:.2f}"/>'
            f"</g>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Contribution Snake">
  <style>{"".join(css_parts)}</style>
  <rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="14" fill="{t['panel_bg']}" stroke="{t['border']}"/>
  <text x="24" y="29" fill="{t['fg']}" font-size="12" font-weight="700" font-family="{FONT_SANS}" letter-spacing="0.06em">CONTRIBUTION SNAKE</text>
  <text x="{W - 24}" y="29" text-anchor="end" fill="{t['fg_muted']}" font-size="12" font-family="{FONT_MONO}">{active_days} active days · synced daily</text>
  {"".join(base_cells)}
  {"".join(green_cells)}
  {"".join(snake_nodes)}
</svg>
"""


def render_skyline_svg(
    weeks: list[list[dict[str, Any]]],
    yearly_total: int,
    theme_name: str,
) -> str:
    """渲染横平竖直的斜二测 3D 贡献地形图 SVG（严格居中 + 3D 托盘底座 + 真实月份刻度）。"""
    t = THEMES[theme_name]
    W, H = 840, 290

    grid = normalize_grid(weeks, max_weeks=52)
    num_w = len(grid)
    max_count = max((day["count"] for week in grid for day in week), default=1)
    max_count = max(max_count, 1)

    wx, wy = 13.0, 0.0
    dx, dy = -6.0, 6.0

    def raw_proj(w: float, d: float) -> tuple[float, float]:
        return (w * wx + d * dx, w * wy + d * dy)

    corners = [raw_proj(0, 0), raw_proj(num_w - 1, 0), raw_proj(0, 6), raw_proj(num_w - 1, 6)]
    min_x = min(p[0] for p in corners)
    max_x = max(p[0] for p in corners)
    max_y = max(p[1] for p in corners)

    origin_x = (W - (max_x - min_x)) / 2.0 - min_x
    origin_y = 228.0 - max_y

    def P(w: float, d: float) -> tuple[float, float]:
        return (origin_x + w * wx + d * dx, origin_y + w * wy + d * dy)

    ux, uy = wx * 0.37, wy * 0.37
    vx, vy = dx * 0.37, dy * 0.37

    parts: list[str] = [
        f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="14" '
        f'fill="{t["panel_bg"]}" stroke="{t["border"]}"/>',
        f'<text x="24" y="34" fill="{t["fg"]}" font-size="12" font-weight="700" '
        f'font-family="{FONT_SANS}" letter-spacing="0.06em">3D CONTRIBUTION SKYLINE</text>',
    ]

    legend_x = 240
    parts.append(
        f'<text x="{legend_x}" y="34" fill="{t["fg_muted"]}" font-size="12" font-family="{FONT_MONO}">Less</text>'
    )
    for i, lv in enumerate(t["levels"]):
        parts.append(
            f'<rect x="{legend_x + 36 + i * 14}" y="24" width="10" height="10" rx="2" fill="{lv["top"]}"/>'
        )
    parts.append(
        f'<text x="{legend_x + 110}" y="34" fill="{t["fg_muted"]}" font-size="12" font-family="{FONT_MONO}">More</text>'
    )
    parts.append(
        f'<text x="{W - 24}" y="34" text-anchor="end" fill="{t["fg_muted"]}" font-size="12" '
        f'font-family="{FONT_MONO}">{yearly_total:,} commits · last 12 months</text>'
    )

    pad_w, pad_d = 0.85, 0.85
    b_bl = P(-pad_w, -pad_d)
    b_br = P(num_w - 1 + pad_w, -pad_d)
    b_fr = P(num_w - 1 + pad_w, 6 + pad_d)
    b_fl = P(-pad_w, 6 + pad_d)
    thick = 11.0

    parts.append(
        f'<polygon points="{b_fl[0]:.1f},{b_fl[1]:.1f} {b_fr[0]:.1f},{b_fr[1]:.1f} '
        f'{b_fr[0]:.1f},{b_fr[1] + thick:.1f} {b_fl[0]:.1f},{b_fl[1] + thick:.1f}" '
        f'fill="{t["base_front"]}" stroke="{t["base_stroke"]}" stroke-width="0.7"/>'
    )
    parts.append(
        f'<polygon points="{b_fr[0]:.1f},{b_fr[1]:.1f} {b_br[0]:.1f},{b_br[1]:.1f} '
        f'{b_br[0]:.1f},{b_br[1] + thick:.1f} {b_fr[0]:.1f},{b_fr[1] + thick:.1f}" '
        f'fill="{t["base_side"]}" stroke="{t["base_stroke"]}" stroke-width="0.7"/>'
    )
    parts.append(
        f'<polygon points="{b_bl[0]:.1f},{b_bl[1]:.1f} {b_br[0]:.1f},{b_br[1]:.1f} '
        f'{b_fr[0]:.1f},{b_fr[1]:.1f} {b_fl[0]:.1f},{b_fl[1]:.1f}" '
        f'fill="{t["base_top"]}" stroke="{t["base_stroke"]}" stroke-width="0.8"/>'
    )

    max_bar_h = 112.0
    log_denom = math.log1p(max_count)

    for d in range(7):
        for w in range(num_w):
            day = grid[w][d]
            cnt = day["count"]
            lv = day["level"]
            if cnt <= 0 and lv == 0:
                h = 3.2
            else:
                effective = cnt if cnt > 0 else [0, 1, 3, 6, 12][lv]
                ratio = math.log1p(effective) / log_denom if log_denom > 0 else 0.0
                h = 9.0 + ratio * (max_bar_h - 9.0)

            cx, cy = P(w, d)
            c = t["levels"][min(max(lv, 0), 4)]

            bl = (cx - ux - vx, cy - uy - vy)
            br = (cx + ux - vx, cy + uy - vy)
            fr = (cx + ux + vx, cy + uy + vy)
            fl = (cx - ux + vx, cy - uy + vy)

            p_side = (
                f"{fr[0]:.1f},{fr[1] - h:.1f} {br[0]:.1f},{br[1] - h:.1f} "
                f"{br[0]:.1f},{br[1]:.1f} {fr[0]:.1f},{fr[1]:.1f}"
            )
            p_front = (
                f"{fl[0]:.1f},{fl[1] - h:.1f} {fr[0]:.1f},{fr[1] - h:.1f} "
                f"{fr[0]:.1f},{fr[1]:.1f} {fl[0]:.1f},{fl[1]:.1f}"
            )
            p_top = (
                f"{bl[0]:.1f},{bl[1] - h:.1f} {br[0]:.1f},{br[1] - h:.1f} "
                f"{fr[0]:.1f},{fr[1] - h:.1f} {fl[0]:.1f},{fl[1] - h:.1f}"
            )

            parts.append(
                f'<g><polygon points="{p_side}" fill="{c["side"]}"/>'
                f'<polygon points="{p_front}" fill="{c["front"]}"/>'
                f'<polygon points="{p_top}" fill="{c["top"]}"/></g>'
            )

    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    last_month = -1
    last_label_x = -999.0
    for w in range(num_w):
        first_valid = next((day["date"] for day in grid[w] if day["date"]), "")
        if not first_valid:
            continue
        m_num = int(first_valid[5:7])
        if m_num != last_month:
            mx, my = P(w, 6 + pad_d)
            if mx - last_label_x >= 44.0:
                parts.append(
                    f'<text x="{mx:.1f}" y="{my + thick + 20:.1f}" text-anchor="middle" '
                    f'fill="{t["fg_muted"]}" font-size="12" font-family="{FONT_MONO}">{month_names[m_num - 1]}</text>'
                )
                last_label_x = mx
            last_month = m_num

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" role="img" aria-label="3D Contribution Skyline">\n  '
        + "\n  ".join(parts)
        + "\n</svg>\n"
    )


def render_languages_svg(stats: dict[str, Any], theme_name: str) -> str:
    """渲染左下角：真实语言占比 + 仓库/提交/年份概览卡。"""
    t = THEMES[theme_name]
    W, H = 408, 368
    langs = stats.get("languages") or []
    orig_repos = stats.get("original_repos", 0)
    total_repos = stats.get("total_repos", 0)
    yearly = stats.get("yearly_contributions", 0)
    since_year = stats.get("since_year", 2018)

    parts: list[str] = [
        f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="12" '
        f'fill="{t["panel_bg"]}" stroke="{t["border"]}"/>',
        f'<text x="20" y="32" fill="{t["fg"]}" font-size="12" font-weight="700" '
        f'font-family="{FONT_SANS}" letter-spacing="0.06em">CODE &amp; LANGUAGES</text>',
        f'<text x="{W - 20}" y="32" text-anchor="end" fill="{t["fg_muted"]}" font-size="12" '
        f'font-family="{FONT_MONO}">{orig_repos} Original Repos</text>',
    ]

    bar_x = 20
    bar_w = W - 40
    y = 64
    for item in langs[:5]:
        name = esc(item["name"])
        color = item.get("color") or DEFAULT_LANG_COLORS.get(item["name"], "#8b949e")
        pct = float(item.get("percent", 0.0))
        fill_w = max(4.0, round(bar_w * min(pct, 100.0) / 100.0, 1))

        parts.append(f'<circle cx="{bar_x + 5}" cy="{y - 4}" r="4.5" fill="{color}"/>')
        parts.append(
            f'<text x="{bar_x + 16}" y="{y}" fill="{t["fg"]}" font-size="13" '
            f'font-weight="500" font-family="{FONT_MONO}">{name}</text>'
        )
        parts.append(
            f'<text x="{W - 20}" y="{y}" text-anchor="end" fill="{t["fg_muted"]}" '
            f'font-size="12" font-family="{FONT_MONO}">{pct:.1f}%</text>'
        )
        parts.append(
            f'<rect x="{bar_x}" y="{y + 8}" width="{bar_w}" height="8" rx="4" fill="{t["bar_track"]}"/>'
        )
        parts.append(
            f'<rect x="{bar_x}" y="{y + 8}" width="{fill_w}" height="8" rx="4" fill="{color}"/>'
        )
        y += 42

    div_y = 282
    parts.append(
        f'<line x1="20" y1="{div_y}" x2="{W - 20}" y2="{div_y}" stroke="{t["border_soft"]}" stroke-width="1"/>'
    )

    cards = [
        (f"{total_repos}", "Total Repos"),
        (f"{yearly:,}", "Year Commits"),
        (f"{since_year}", "Since"),
    ]
    gap = 10
    card_w = (bar_w - gap * 2) / 3.0
    card_y = 298
    card_h = 52
    for idx, (val, label) in enumerate(cards):
        cx = bar_x + idx * (card_w + gap)
        mid = cx + card_w / 2.0
        parts.append(
            f'<rect x="{cx:.1f}" y="{card_y}" width="{card_w:.1f}" height="{card_h}" rx="8" '
            f'fill="{t["subtle_bg"]}" stroke="{t["border_soft"]}" stroke-width="0.8"/>'
        )
        parts.append(
            f'<text x="{mid:.1f}" y="{card_y + 22}" text-anchor="middle" fill="{t["fg"]}" '
            f'font-size="15" font-weight="700" font-family="{FONT_MONO}">{esc(val)}</text>'
        )
        parts.append(
            f'<text x="{mid:.1f}" y="{card_y + 40}" text-anchor="middle" fill="{t["fg_muted"]}" '
            f'font-size="12" font-family="{FONT_SANS}">{esc(label)}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" role="img" aria-label="Code and Languages">\n  '
        + "\n  ".join(parts)
        + "\n</svg>\n"
    )


def render_projects_header_svg(theme_name: str) -> str:
    t = THEMES[theme_name]
    W, H = 408, 36
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Featured Projects">
  <text x="6" y="23" fill="{t['fg']}" font-size="12" font-weight="700" font-family="{FONT_SANS}" letter-spacing="0.06em">FEATURED PROJECTS</text>
  <text x="{W - 6}" y="23" text-anchor="end" fill="{t['fg_muted']}" font-size="12" font-family="{FONT_MONO}">Selected Works</text>
</svg>
"""


def render_project_card_svg(project: dict[str, Any], theme_name: str) -> str:
    """渲染单张独立项目卡片 SVG（私有标 Private，公开标 Public ↗）。"""
    t = THEMES[theme_name]
    W, H = 408, 76
    name = esc(project["name"])
    stack = esc(project["stack"])
    desc = esc(project["description"])
    color = project.get("color") or "#58a6ff"
    is_public = project.get("visibility") == "public" and bool(project.get("url"))

    name_color = t["accent"] if is_public else t["fg"]
    badge_text = "Public ↗" if is_public else "Private"
    badge_bg = t["accent_bg"] if is_public else t["subtle_bg"]
    badge_border = t["accent_border"] if is_public else t["border"]
    badge_fg = t["accent"] if is_public else t["fg_muted"]
    badge_w = 84 if is_public else 86
    badge_x = W - 16 - badge_w

    lock_icon = ""
    if is_public:
        badge_label = (
            f'<text x="{badge_x + badge_w / 2.0:.1f}" y="30" text-anchor="middle" '
            f'fill="{badge_fg}" font-size="12" font-weight="500" font-family="{FONT_MONO}">{badge_text}</text>'
        )
    else:
        lx = badge_x + 11
        ly = 21
        lock_icon = (
            f'<g stroke="{badge_fg}" stroke-width="1.3" fill="none" stroke-linecap="round">'
            f'<rect x="{lx}" y="{ly + 4}" width="8" height="6" rx="1.2"/>'
            f'<path d="M{lx + 1.8} {ly + 4} V{ly + 2.2} a2.2 2.2 0 0 1 4.4 0 V{ly + 4}"/>'
            f"</g>"
        )
        badge_label = (
            f'<text x="{lx + 14}" y="30" text-anchor="start" '
            f'fill="{badge_fg}" font-size="12" font-weight="500" font-family="{FONT_MONO}">{badge_text}</text>'
        )

    name_px = len(project["name"]) * 8.6
    stack_x = min(210.0, 34.0 + name_px + 10.0)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{name}">
  <rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="11" fill="{t['panel_bg']}" stroke="{t['border']}"/>

  <circle cx="21" cy="27" r="4.5" fill="{color}"/>
  <text x="33" y="31" fill="{name_color}" font-size="14" font-weight="700" font-family="{FONT_SANS}">{name}</text>
  <text x="{stack_x:.1f}" y="31" fill="{t['fg_muted']}" font-size="12" font-family="{FONT_MONO}">{stack}</text>

  <rect x="{badge_x}" y="15" width="{badge_w}" height="22" rx="11" fill="{badge_bg}" stroke="{badge_border}" stroke-width="0.9"/>
  {lock_icon}
  {badge_label}

  <text x="18" y="56" fill="{t['fg_muted']}" font-size="12" font-family="{FONT_SANS}">{desc}</text>
</svg>
"""


def picture_tag(dark_path: str, light_path: str, alt: str, width: str = "100%") -> str:
    return (
        "<picture>"
        f'<source media="(prefers-color-scheme: dark)" srcset="{dark_path}" />'
        f'<source media="(prefers-color-scheme: light)" srcset="{light_path}" />'
        f'<img alt="{esc(alt)}" src="{dark_path}" width="{width}" />'
        "</picture>"
    )


def render_readme(config: dict[str, Any]) -> str:
    project_blocks: list[str] = []
    for idx, proj in enumerate(config["projects"]):
        pic = picture_tag(
            f"./assets/project-{idx}-dark.svg",
            f"./assets/project-{idx}-light.svg",
            proj["name"],
        )
        url = (proj.get("url") or "").strip()
        block = f'<a href="{esc(url)}">{pic}</a>' if url else pic
        project_blocks.append(block)

    projects_html = "<br />\n".join(project_blocks)

    return f"""<!-- Auto-generated by scripts/generate_profile.py from config.json -->
<div align="center">
{picture_tag("./assets/banner-dark.svg", "./assets/banner-light.svg", config["greeting"])}
<br />
{picture_tag("./assets/snake-dark.svg", "./assets/snake-light.svg", "Contribution Snake")}
<br />
{picture_tag("./assets/skyline-dark.svg", "./assets/skyline-light.svg", "3D Contribution Skyline")}
</div>

<table width="100%">
<tr>
<td width="50%" valign="top">
{picture_tag("./assets/languages-dark.svg", "./assets/languages-light.svg", "Code and Languages")}
</td>
<td width="50%" valign="top">
{picture_tag("./assets/projects-header-dark.svg", "./assets/projects-header-light.svg", "Featured Projects")}<br />
{projects_html}
</td>
</tr>
</table>
"""


def main() -> None:
    from_cache = "--from-cache" in sys.argv[1:]
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    stats, weeks = collect_data(config, from_cache=from_cache)

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    for theme in ("dark", "light"):
        (ASSETS_DIR / f"banner-{theme}.svg").write_text(
            render_banner_svg(config, theme), encoding="utf-8"
        )
        (ASSETS_DIR / f"snake-{theme}.svg").write_text(
            render_snake_svg(weeks, theme), encoding="utf-8"
        )
        (ASSETS_DIR / f"skyline-{theme}.svg").write_text(
            render_skyline_svg(weeks, stats.get("yearly_contributions", 0), theme),
            encoding="utf-8",
        )
        (ASSETS_DIR / f"languages-{theme}.svg").write_text(
            render_languages_svg(stats, theme), encoding="utf-8"
        )
        (ASSETS_DIR / f"projects-header-{theme}.svg").write_text(
            render_projects_header_svg(theme), encoding="utf-8"
        )
        for idx, proj in enumerate(config["projects"]):
            (ASSETS_DIR / f"project-{idx}-{theme}.svg").write_text(
                render_project_card_svg(proj, theme), encoding="utf-8"
            )

    README_PATH.write_text(render_readme(config), encoding="utf-8")
    print("[ok] All 18 dark/light SVGs and README.md generated successfully.")


if __name__ == "__main__":
    main()
