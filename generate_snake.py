#!/usr/bin/env python3
"""Generate an animated SVG of a snake that randomly eats GitHub contribution squares."""

from __future__ import annotations

import json
import os
import random
import re
import urllib.request
from collections import deque
from datetime import date, datetime, timedelta

GITHUB_USER = os.environ.get("GITHUB_USER", "Fajarbaharis")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "dist")
MAX_SNAKE_LEN = int(os.environ.get("MAX_SNAKE_LEN", "20"))
INITIAL_SNAKE_LEN = int(os.environ.get("INITIAL_SNAKE_LEN", "4"))
STEP_DURATION_MS = int(os.environ.get("STEP_DURATION_MS", "120"))

CELL_SIZE = 12
CELL_GAP = 3
STEP_PX = CELL_SIZE + CELL_GAP
PADDING_X = 16
PADDING_Y = 16

THEMES = {
    "light": {
        "filename": "github-snake.svg",
        "bg": "#ffffff",
        "border": "#d0d7de",
        "empty": "#ebedf0",
        "levels": {
            1: "#9be9a8",
            2: "#40c463",
            3: "#30a14e",
            4: "#216e39",
        },
        "snake_head": "#6f42c1",
        "snake_body": "#8957e5",
    },
    "dark": {
        "filename": "github-snake-dark.svg",
        "bg": "#0d1117",
        "border": "#30363d",
        "empty": "#161b22",
        "levels": {
            1: "#0e4429",
            2: "#006d32",
            3: "#26a641",
            4: "#39d353",
        },
        "snake_head": "#d2a8ff",
        "snake_body": "#a371f7",
    },
}


def fetch_contributions_html(username: str) -> dict[date, int]:
    """Fetch public contribution levels by scraping GitHub's contributions fragment."""
    url = f"https://github.com/users/{username}/contributions"
    req = urllib.request.Request(url, headers={"User-Agent": "github-random-snake/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        html = resp.read().decode("utf-8")

    matches = re.findall(
        r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-level="(\d)"', html
    )
    if not matches:
        rev = re.findall(
            r'data-level="(\d)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"', html
        )
        matches = [(d, lvl) for lvl, d in rev]

    if not matches:
        raise RuntimeError(f"Could not parse contribution cells for user '{username}'.")

    return {datetime.strptime(d, "%Y-%m-%d").date(): int(lvl) for d, lvl in matches}


def fetch_contributions_graphql(username: str, token: str) -> dict[date, int]:
    """Fetch contribution levels using GitHub's GraphQL API."""
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            weeks {
              contributionDays {
                date
                contributionLevel
              }
            }
          }
        }
      }
    }
    """
    level_map = {
        "NONE": 0,
        "FIRST_QUARTILE": 1,
        "SECOND_QUARTILE": 2,
        "THIRD_QUARTILE": 3,
        "FOURTH_QUARTILE": 4,
    }
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode(
        "utf-8"
    )
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "github-random-snake/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"][
        "weeks"
    ]
    result: dict[date, int] = {}
    for week in weeks:
        for day in week["contributionDays"]:
            d = datetime.strptime(day["date"], "%Y-%m-%d").date()
            result[d] = level_map.get(day["contributionLevel"], 0)
    return result


def build_grid(contrib_by_date: dict[date, int]) -> tuple[int, int, dict[tuple[int, int], int]]:
    """Convert date-keyed contributions into a (cols, rows, grid) structure."""
    min_date = min(contrib_by_date)
    max_date = max(contrib_by_date)

    # Align start to Sunday (weekday() == 6 in Python, where Monday == 0)
    days_since_sunday = (min_date.weekday() + 1) % 7
    start_sunday = min_date - timedelta(days=days_since_sunday)

    total_days = (max_date - start_sunday).days + 1
    cols = (total_days + 6) // 7
    rows = 7

    grid: dict[tuple[int, int], int] = {}
    for d, level in contrib_by_date.items():
        offset = (d - start_sunday).days
        col = offset // 7
        row = offset % 7
        grid[(col, row)] = level

    return cols, rows, grid


def bfs_path(
    start: tuple[int, int],
    target: tuple[int, int],
    blocked: set[tuple[int, int]],
    cols: int,
    rows: int,
) -> list[tuple[int, int]] | None:
    """Find shortest path from start to target avoiding blocked cells."""
    if start == target:
        return []

    queue: deque[tuple[int, int]] = deque([start])
    parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]

    while queue:
        curr = queue.popleft()
        random.shuffle(dirs)
        for dx, dy in dirs:
            nx, ny = curr[0] + dx, curr[1] + dy
            nxt = (nx, ny)
            if not (0 <= nx < cols and 0 <= ny < rows):
                continue
            if nxt in parent:
                continue
            if nxt in blocked and nxt != target:
                continue
            parent[nxt] = curr
            if nxt == target:
                path: list[tuple[int, int]] = []
                node: tuple[int, int] | None = target
                while node is not None and node != start:
                    path.append(node)
                    node = parent[node]
                path.reverse()
                return path
            queue.append(nxt)

    return None


def simulate_random_snake(
    cols: int,
    rows: int,
    grid: dict[tuple[int, int], int],
    seed: int | None = None,
) -> tuple[list[list[tuple[int, int]]], dict[tuple[int, int], int]]:
    """Simulate a snake that picks and eats green squares in random order."""
    if seed is not None:
        random.seed(seed)

    green_cells = {pos for pos, lvl in grid.items() if lvl > 0}
    remaining = set(green_cells)

    # Start snake near top-left or a random edge
    start_row = random.randint(0, rows - 1)
    snake: list[tuple[int, int]] = [
        (max(0, INITIAL_SNAKE_LEN - 1 - i), start_row)
        for i in range(INITIAL_SNAKE_LEN)
    ]

    frames: list[list[tuple[int, int]]] = [list(snake)]
    eaten_at_step: dict[tuple[int, int], int] = {}

    if snake[0] in remaining:
        remaining.remove(snake[0])
        eaten_at_step[snake[0]] = 0

    current_target: tuple[int, int] | None = None
    max_steps = max(500, cols * rows * 3)

    for step in range(1, max_steps + 1):
        if not remaining:
            break

        head = snake[0]
        body_without_tail = set(snake[:-1])

        if current_target not in remaining:
            current_target = random.choice(tuple(remaining))

        path = bfs_path(head, current_target, body_without_tail, cols, rows)

        # If chosen random target is temporarily blocked, try other random green cells
        if path is None:
            candidates = list(remaining)
            random.shuffle(candidates)
            for cand in candidates[:15]:
                path = bfs_path(head, cand, body_without_tail, cols, rows)
                if path is not None:
                    current_target = cand
                    break

        if path:
            next_pos = path[0]
        else:
            # Fallback: move to any safe neighbor, or allow crossing tail if trapped
            neighbors = [
                (head[0] + dx, head[1] + dy)
                for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]
                if 0 <= head[0] + dx < cols and 0 <= head[1] + dy < rows
            ]
            safe = [n for n in neighbors if n not in body_without_tail]
            if safe:
                next_pos = random.choice(safe)
            elif neighbors:
                next_pos = random.choice(neighbors)
            else:
                break

        ate = next_pos in remaining
        if ate:
            remaining.remove(next_pos)
            eaten_at_step[next_pos] = step

        snake.insert(0, next_pos)
        if not (ate and len(snake) < MAX_SNAKE_LEN):
            snake.pop()

        frames.append(list(snake))

    # Add a short pause at the end before the animation loops
    for _ in range(12):
        frames.append(list(snake))

    return frames, eaten_at_step


def render_svg(
    cols: int,
    rows: int,
    grid: dict[tuple[int, int], int],
    frames: list[list[tuple[int, int]]],
    eaten_at_step: dict[tuple[int, int], int],
    theme: dict,
) -> str:
    """Render the simulated snake and contribution grid as a CSS-animated SVG."""
    width = PADDING_X * 2 + cols * STEP_PX - CELL_GAP
    height = PADDING_Y * 2 + rows * STEP_PX - CELL_GAP

    total_frames = len(frames)
    duration_sec = round((total_frames * STEP_DURATION_MS) / 1000.0, 2)
    max_len = max(len(f) for f in frames)

    css_lines: list[str] = []

    # Keyframes for eaten green squares turning into empty cells
    for pos, eat_step in sorted(eaten_at_step.items()):
        col, row = pos
        level = grid[pos]
        orig_color = theme["levels"][level]
        empty_color = theme["empty"]
        pct = (eat_step / max(1, total_frames - 1)) * 100.0
        pct_before = max(0.0, pct - 0.01)
        cls = f"c-{col}-{row}"
        css_lines.append(
            f"@keyframes k-{col}-{row} {{"
            f"0%,{pct_before:.2f}%{{fill:{orig_color}}}"
            f"{pct:.2f}%,99.9%{{fill:{empty_color}}}"
            f"100%{{fill:{orig_color}}}"
            f"}}"
            f".{cls}{{animation:k-{col}-{row} {duration_sec}s linear infinite;}}"
        )

    # Keyframes for each snake segment
    for seg_idx in range(max_len):
        kf_entries: list[str] = []
        last_xy: tuple[int, int] | None = None
        for f_idx, frame in enumerate(frames):
            pos = frame[seg_idx] if seg_idx < len(frame) else frame[-1]
            x = PADDING_X + pos[0] * STEP_PX
            y = PADDING_Y + pos[1] * STEP_PX
            pct = (f_idx / max(1, total_frames - 1)) * 100.0
            if f_idx == 0 or f_idx == total_frames - 1 or (x, y) != last_xy:
                kf_entries.append(f"{pct:.2f}%{{transform:translate({x}px,{y}px)}}")
                last_xy = (x, y)

        css_lines.append(
            f"@keyframes s-{seg_idx}{{{''.join(kf_entries)}}}"
            f".s-{seg_idx}{{animation:s-{seg_idx} {duration_sec}s linear infinite;}}"
        )

    rects: list[str] = []
    for col in range(cols):
        for row in range(rows):
            pos = (col, row)
            if pos not in grid:
                continue
            level = grid[pos]
            x = PADDING_X + col * STEP_PX
            y = PADDING_Y + row * STEP_PX
            if level > 0 and pos in eaten_at_step:
                fill = theme["levels"][level]
                cls_attr = f' class="c-{col}-{row}"'
            elif level > 0:
                fill = theme["levels"][level]
                cls_attr = ""
            else:
                fill = theme["empty"]
                cls_attr = ""
            rects.append(
                f'<rect x="{x}" y="{y}" width="{CELL_SIZE}" height="{CELL_SIZE}" '
                f'rx="2" ry="2" fill="{fill}"{cls_attr}/>'
            )

    snake_rects: list[str] = []
    # Draw tail-to-head so head renders on top
    for seg_idx in range(max_len - 1, -1, -1):
        fill = theme["snake_head"] if seg_idx == 0 else theme["snake_body"]
        opacity = 1.0 if seg_idx == 0 else max(0.45, 1.0 - seg_idx * 0.03)
        pad = 0 if seg_idx == 0 else 1
        size = CELL_SIZE - pad * 2
        snake_rects.append(
            f'<rect x="{pad}" y="{pad}" width="{size}" height="{size}" '
            f'rx="3" ry="3" fill="{fill}" fill-opacity="{opacity:.2f}" '
            f'class="s-{seg_idx}"/>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">\n'
        f"<style>\n{''.join(css_lines)}\n</style>\n"
        f'<rect width="{width}" height="{height}" rx="6" ry="6" '
        f'fill="{theme["bg"]}" stroke="{theme["border"]}" stroke-width="1"/>\n'
        + "\n".join(rects)
        + "\n"
        + "\n".join(snake_rects)
        + "\n</svg>\n"
    )


def main() -> None:
    contrib_by_date: dict[date, int] | None = None
    if GITHUB_TOKEN:
        try:
            contrib_by_date = fetch_contributions_graphql(GITHUB_USER, GITHUB_TOKEN)
        except Exception as exc:
            print(f"GraphQL fetch failed ({exc}), falling back to HTML scrape...")

    if contrib_by_date is None:
        contrib_by_date = fetch_contributions_html(GITHUB_USER)

    cols, rows, grid = build_grid(contrib_by_date)
    frames, eaten_at_step = simulate_random_snake(cols, rows, grid)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    for theme_name, theme in THEMES.items():
        svg = render_svg(cols, rows, grid, frames, eaten_at_step, theme)
        out_path = os.path.join(OUTPUT_DIR, theme["filename"])
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(svg)
        print(
            f"Generated {out_path} ({theme_name}): "
            f"{len(eaten_at_step)} green squares eaten in {len(frames)} frames."
        )


if __name__ == "__main__":
    main()
