#!/usr/bin/env python3
"""Render the 8-bit bug hunting bird scene as plain SVG.

The board is the contribution calendar of the year, laid out like the graph
on the GitHub profile: one cell per day, columns are weeks and rows are
weekdays (Sunday first).  Every day with contributions gets a pixel bug whose
colour deepens with the amount of contributions of that day (four levels, the
same grouping the calendar does).  A pixel bird hops from bug to bug in
chronological order eating them; when the last bug is gone the level banner
shows up, the bird flies away and the scene starts again.

The header of the scene only shows the total number of contributions of the
year (``2,242 commits``).  Everything is declarative (SMIL + CSS), so the SVG
animates inside an ``<img>`` tag with no JavaScript at all.

Usage
-----
    python3 scripts/build_bird_bugs.py [--data-dir data] [--out-dir assets]
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"

PALETTES = {
    "light": {
        "frame": "#052E16", "frame_inner": "#86EFAC",
        "sky_top": "#BBF7D0", "sky_bottom": "#4ADE80",
        "hill": "#22C55E", "hill_far": "#16A34A",
        "ground": "#22C55E", "ground_top": "#4ADE80",
        "ground_alt": "#1FAE55",
        "cell_empty": "#15803D", "cell_active": "#14532D",
        "tree_dark": "#166534", "tree_mid": "#15803D", "tree_light": "#4ADE80",
        "trunk": "#6B3F17", "trunk_light": "#8B5A2B",
        "grass": "#15803D", "cloud": "#F0FDF4",
        "hud_bg": "#052E16", "hud_text": "#F0FDF4", "hud_dim": "#BBF7D0",
        "hud_border": "#86EFAC",
        "bug_dark": "#1C1917", "bug_spot": "#7F1D1D",
        "bug_l1": "#FCA5A5", "bug_l2": "#F87171",
        "bug_l3": "#EF4444", "bug_l4": "#DC2626",
        "bird_body": "#38BDF8", "bird_dark": "#0284C7", "bird_wing": "#0369A1",
        "bird_belly": "#E0F2FE", "bird_eye": "#0F172A", "bird_beak": "#F59E0B",
        "track": "#052E16", "bar": "#FACC15", "spark": "#FEF08A",
        "banner": "#052E16", "banner_text": "#FDE68A",
    },
    "dark": {
        "frame": "#022C22", "frame_inner": "#065F46",
        "sky_top": "#022C22", "sky_bottom": "#065F46",
        "hill": "#064E3B", "hill_far": "#065F46",
        "ground": "#064E3B", "ground_top": "#047857",
        "ground_alt": "#053F32",
        "cell_empty": "#0F766E", "cell_active": "#022C22",
        "tree_dark": "#065F46", "tree_mid": "#047857", "tree_light": "#10B981",
        "trunk": "#3F2410", "trunk_light": "#5A3518",
        "grass": "#10B981", "cloud": "#134E4A",
        "hud_bg": "#01261C", "hud_text": "#ECFDF5", "hud_dim": "#6EE7B7",
        "hud_border": "#0F766E",
        "bug_dark": "#0C0A09", "bug_spot": "#B91C1C",
        "bug_l1": "#FCA5A5", "bug_l2": "#F87171",
        "bug_l3": "#EF4444", "bug_l4": "#DC2626",
        "bird_body": "#38BDF8", "bird_dark": "#0284C7", "bird_wing": "#0369A1",
        "bird_belly": "#E0F2FE", "bird_eye": "#0F172A", "bird_beak": "#F59E0B",
        "track": "#022C22", "bar": "#FDE047", "spark": "#FEF9C3",
        "banner": "#01261C", "banner_text": "#FDE68A",
    },
}


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return "#%02X%02X%02X" % rgb


def mix(a: str, b: str, t: float) -> str:
    """Blend two hex colours (``t`` in 0..1)."""
    ra, rb = _hex_to_rgb(a), _hex_to_rgb(b)
    return _rgb_to_hex(tuple(round(ra[i] + (rb[i] - ra[i]) * t) for i in range(3)))


def rect(x, y, w, h, fill, **attrs) -> str:
    extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in attrs.items())
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" '
            f'fill="{fill}"{extra}/>')


def sprite_rects(rows: list[str], legend: dict[str, str]) -> list[str]:
    """Turn an ASCII pixel map into horizontal-run ``<rect>`` elements."""
    out: list[str] = []
    for r, row in enumerate(rows):
        c = 0
        while c < len(row):
            ch = row[c]
            if ch in legend:
                start = c
                while c < len(row) and row[c] == ch:
                    c += 1
                out.append(f'<rect x="{start}" y="{r}" width="{c - start}" '
                           f'height="1" fill="{legend[ch]}"/>')
            else:
                c += 1
    return out


BUG_ROWS = [
    "..K..K..",
    ".KKBBKK.",
    "KBBBBBBK",
    "KBSBBSBK",
    "KBBBBBBK",
    ".KKKKKK.",
    ".K.KK.K.",
]

BIRD_ROWS = [
    "......BBBBBB.....",
    "....BBBBBBBBBB...",
    "...BBBBBBBWKBB...",
    "...BBBBBBBWKBB...",
    "...BBBBBBBBBBBO..",
    "..bBBBBBBBBBBBOO.",
    "..bbBBBBBBBBBB...",
    "..bbbBBBBBBBB....",
    "...bbbBBBBBB.....",
    "....bbWWWWW......",
    ".....WWWWW.......",
    ".....O...O.......",
]

WING_ROWS = [
    ".DDDD..",
    "DDDDDDD",
    "DDDDDDD",
    ".DDDDD.",
    "..DDD..",
]

TUFT_ROWS = [".L.", "L.L"]
CLOUD_ROWS = ["..FFFF..", ".FFFFFF.", "FFFFFFFF"]


def tree_rows(width: int = 20, height: int = 26) -> list[str]:
    """Procedural pixel tree: round canopy, highlight and a trunk."""
    rows: list[str] = []
    for y in range(height):
        row = []
        for x in range(width):
            ch = "."
            dx, dy = (x - 9.5) / 9.6, (y - 9.0) / 8.2
            if dx * dx + dy * dy <= 1.0:
                ch = "G"
                dx2, dy2 = (x - 9.0) / 6.4, (y - 8.6) / 5.4
                if dx2 * dx2 + dy2 * dy2 <= 1.0:
                    ch = "g"
                dx3, dy3 = (x - 7.6) / 2.9, (y - 6.8) / 2.3
                if dx3 * dx3 + dy3 * dy3 <= 1.0:
                    ch = "l"
            if 16 <= y <= 24 and 8 <= x <= 11:
                ch = "T"
            if 16 <= y <= 24 and x in (10, 11) and y >= 18:
                ch = "t"
            if y in (22, 23) and x in (7, 12):
                ch = "T"
            row.append(ch)
        rows.append("".join(row))
    return rows


# Scene geometry -----------------------------------------------------------
SCENE_W, SCENE_H = 960, 500
SKY_H = 224
BOARD_Y = 266                      # top of the contribution calendar grid
PITCH_X, PITCH_Y = 16, 18          # cell pitch (columns x rows)
CELL = 14                          # day tile side
BUG_SCALE = 2
BUG_SW, BUG_SH = 8 * BUG_SCALE, 7 * BUG_SCALE      # 16 x 14
BIRD_SCALE = 2
BIRD_W, BIRD_H = 17 * BIRD_SCALE, 12 * BIRD_SCALE  # 34 x 24
TARGET_LOOP_SECONDS = 60.0


def calendar_grid(year: int, by_day: dict[str, int]) -> dict:
    """Lay out the year on GitHub's calendar: weeks x weekdays."""
    first = date(year, 1, 1)
    last = date(year, 12, 31)
    grid_start = first - timedelta(days=(first.weekday() + 1) % 7)  # Sunday
    ncols = ((last - grid_start).days // 7) + 1
    ox = (SCENE_W - ncols * PITCH_X) // 2

    days: list[tuple[int, int]] = []
    cursor = first
    while cursor <= last:
        days.append((cursor.weekday(), (cursor - grid_start).days // 7))
        cursor += timedelta(days=1)

    cells: list[dict] = []
    for iso in sorted(by_day):
        try:
            day = date.fromisoformat(iso)
        except ValueError:
            continue
        if day.year != year:
            continue
        count = int(by_day[iso] or 0)
        cells.append({
            "date": iso,
            "count": count,
            "col": (day - grid_start).days // 7,
            "row": (day.weekday() + 1) % 7,
        })
    return {"ncols": ncols, "ox": ox, "days": days, "cells": cells,
            "grid_start": grid_start}


def assign_levels(cells: list[dict]) -> None:
    """Bucket the per-day counts in four levels (quartiles), like the graph."""
    counts = sorted(c["count"] for c in cells if c["count"] > 0)
    if not counts:
        return
    n = len(counts)
    t1, t2, t3 = counts[n // 4], counts[n // 2], counts[(3 * n) // 4]
    for cell in cells:
        count = cell["count"]
        if count <= 0:
            cell["level"] = 0
        elif count <= t1:
            cell["level"] = 1
        elif count <= t2:
            cell["level"] = 2
        elif count <= t3:
            cell["level"] = 3
        else:
            cell["level"] = 4


def defs_block(p: dict[str, str]) -> str:
    parts = ["<defs>"]
    for level in (1, 2, 3, 4):
        parts.append(f'<g id="bug{level}">' + "".join(sprite_rects(BUG_ROWS, {
            "K": p["bug_dark"], "B": p[f"bug_l{level}"],
            "S": p["bug_spot"]})) + "</g>")
    parts.append('<g id="bird-body">' + "".join(sprite_rects(BIRD_ROWS, {
        "B": p["bird_body"], "b": p["bird_dark"], "W": p["bird_belly"],
        "K": p["bird_eye"], "O": p["bird_beak"]})) + "</g>")
    parts.append('<g id="bird-wing">' + "".join(sprite_rects(WING_ROWS, {
        "D": p["bird_wing"]})) + "</g>")
    parts.append('<g id="tuft">' + "".join(sprite_rects(TUFT_ROWS, {
        "L": p["grass"]})) + "</g>")
    parts.append('<g id="cloud">' + "".join(sprite_rects(CLOUD_ROWS, {
        "F": p["cloud"]})) + "</g>")
    parts.append('<g id="tree">' + "".join(sprite_rects(tree_rows(), {
        "G": p["tree_dark"], "g": p["tree_mid"], "l": p["tree_light"],
        "T": p["trunk"], "t": p["trunk_light"]})) + "</g>")
    parts.append("</defs>")
    return "\n".join(parts)


def _lcg(seed: int):
    state = [seed]

    def nxt() -> float:
        state[0] = (state[0] * 1103515245 + 12345) % (2 ** 31)
        return state[0] / (2 ** 31)

    return nxt


def scene_backdrop(p: dict[str, str]) -> list[str]:
    """Sky bands, pixel hills, meadow and grass."""
    out: list[str] = []
    bands = 7
    band_h = SKY_H / bands
    for i in range(bands):
        color = mix(p["sky_top"], p["sky_bottom"], i / (bands - 1))
        out.append(rect(0, round(i * band_h), SCENE_W, math.ceil(band_h),
                        color))
    for x in range(0, SCENE_W, 16):
        h = 24 + 15 * math.sin(x / 95.0 + 0.7) + 6 * math.sin(x / 41.0 + 2.1)
        h = max(8, round(h / 4) * 4)
        out.append(rect(x, SKY_H - h, 16, h, p["hill_far"]))
    for x in range(0, SCENE_W, 16):
        h = 10 + 9 * math.sin(x / 62.0 + 2.6) + 4 * math.sin(x / 29.0 + 0.4)
        h = max(4, round(h / 4) * 4)
        out.append(rect(x, SKY_H - h, 16, h, p["hill"]))
    out.append(rect(0, SKY_H, SCENE_W, SCENE_H - SKY_H, p["ground"]))
    out.append(rect(0, SKY_H, SCENE_W, 32, p["ground_top"]))
    out.append('<rect x="0" y="256" width="960" height="244" '
               f'fill="{p["ground_alt"]}" opacity="0.35"/>')
    out.append('<rect x="0" y="256" width="960" height="244" '
               'fill="url(#checker)" opacity="0.18"/>')
    rnd = _lcg(20260101)
    for _ in range(34):
        tx = round(rnd() * (SCENE_W - 40)) + 8
        ty = 228 + round(rnd() * 18)
        out.append(f'<use href="#tuft" xlink:href="#tuft" '
                   f'transform="translate({tx},{ty}) scale(2)"/>')
    for _ in range(26):
        side = rnd() < 0.5
        tx = round(rnd() * 44) + 6 if side else 910 + round(rnd() * 40)
        ty = 264 + round(rnd() * 200)
        out.append(f'<use href="#tuft" xlink:href="#tuft" '
                   f'transform="translate({tx},{ty}) scale(2)"/>')
    for _ in range(18):
        tx = 24 + round(rnd() * 900)
        ty = 462 + round(rnd() * 8)
        out.append(f'<use href="#tuft" xlink:href="#tuft" '
                   f'transform="translate({tx},{ty}) scale(2)"/>')
    return out


def escape_text(text: str) -> str:
    """Escape text nodes so the SVG stays readable without UTF-8 surprises."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def bird_bugs_svg(doc: dict, p: dict[str, str]) -> str:
    """8-bit scene: a bird hops over the contribution calendar eating bugs."""
    year = int(doc.get("year") or datetime.now(timezone.utc).year)
    total = int(doc.get("total_contributions") or 0)
    by_day = doc.get("by_day") or {}
    grid = calendar_grid(year, by_day)
    assign_levels(grid["cells"])
    ox = grid["ox"]
    active = sorted((c for c in grid["cells"] if c["count"] > 0),
                    key=lambda c: c["date"])
    n = len(active)

    def bug_xy(cell: dict) -> tuple[int, int]:
        return (ox + cell["col"] * PITCH_X,
                BOARD_Y + cell["row"] * PITCH_Y + (PITCH_Y - BUG_SH) // 2)

    def anchor(cell: dict) -> tuple[int, int]:
        bx, by = bug_xy(cell)
        return bx + BUG_SW // 2 - BIRD_W // 2, by + BUG_SH + 2

    intro, fly_out, hold = 1.2, 1.6, 1.8
    weights: list[float] = []
    for k in range(1, n):
        prev, cur = active[k - 1], active[k]
        dr = cur["row"] - prev["row"]
        if cur["col"] == prev["col"]:
            weights.append(1.0 + 0.35 * max(0, dr - 1))
        else:
            weights.append(3.0 + 0.25 * abs(dr))
    units = sum(weights)
    per = (TARGET_LOOP_SECONDS - intro - fly_out - hold) / max(1.0, units)
    per = min(0.8, max(0.06, per))
    times: list[float] = []
    if n:
        times.append(intro)
        for weight in weights:
            times.append(times[-1] + per * weight)
    t_last = times[-1] if n else 0.0
    t_banner = t_last + fly_out
    total_t = t_banner + hold
    eats = [t + per * 0.55 for t in times]

    print(f"  bird-bugs: {year} grid {grid['ncols']}x7 days, {n} active day(s), "
          f"{total} contributions, per bug {per:.3f}s, loop {total_t:.1f}s")
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" '
           f'xmlns:xlink="http://www.w3.org/1999/xlink" width="{SCENE_W}" '
           f'height="{SCENE_H}" viewBox="0 0 {SCENE_W} {SCENE_H}" role="img" '
           f'aria-labelledby="t d" shape-rendering="crispEdges" '
           f'font-family="{MONO}">']
    out.append(f'<title id="t">Cazador de bugs {year}</title>')
    out.append(f'<desc id="d">Un ave de 8 bits come un bug por cada dia con '
               f'contribuciones de {year} ({n} dias, {total} commits) sobre la '
               f'cuadricula del calendario de GitHub. Al terminar, la escena '
               f'se repite.</desc>')
    out.append(defs_block(p))
    far_legend = {c: p["hill_far"] for c in "Ggl"}
    far_legend["T"] = p["trunk"]
    far_legend["t"] = p["trunk"]
    out.append('<defs>')
    out.append('<pattern id="checker" width="24" height="24" '
               'patternUnits="userSpaceOnUse">'
               f'<rect x="0" y="0" width="12" height="12" '
               f'fill="{p["ground_alt"]}"/>'
               f'<rect x="12" y="12" width="12" height="12" '
               f'fill="{p["ground_alt"]}"/></pattern>')
    out.append('<g id="far-tree">' + "".join(
        sprite_rects(tree_rows(), far_legend)) + '</g>')
    out.append('</defs>')
    out.append("<style>"
               ".sway{animation:sway 6s steps(1,end) infinite}"
               "@keyframes sway{0%,100%{transform:translateX(0px)}"
               "25%{transform:translateX(2px)}50%{transform:translateX(0px)}"
               "75%{transform:translateX(-2px)}}"
               f".wing{{animation:flap {max(0.08, per * 1.5):.3f}s "
               f"steps(1,end) infinite}}"
               "@keyframes flap{0%,100%{transform:translateY(0px)}"
               "50%{transform:translateY(-4px)}}"
               ".fly{animation:floaty 4s ease-in-out infinite}"
               "@keyframes floaty{0%,100%{transform:translate(0px,0px);"
               "opacity:.25}50%{transform:translate(3px,-7px);opacity:.95}}"
               "</style>")
    out.extend(scene_backdrop(p))
    for tx in (140, 330, 520, 700, 822):
        out.append(f'<use href="#far-tree" xlink:href="#far-tree" '
                   f'transform="translate({tx},206) scale(2)"/>')
    rnd = _lcg(4242)
    for _ in range(12):
        fx, fy = 40 + round(rnd() * 880), 70 + round(rnd() * 120)
        out.append(f'<rect class="fly" x="{fx}" y="{fy}" width="3" '
                   f'height="3" fill="{p["spark"]}" '
                   f'style="animation-duration:{2.6 + rnd() * 3:.1f}s;'
                   f'animation-delay:-{rnd() * 4:.1f}s"/>')
    for cy, cs, dur, begin in ((52, 4, 94, 0), (104, 3, 131, -45),
                               (24, 3, 112, -80)):
        out.append(f'<g transform="translate({260 + cy * 4},{cy})">'
                   f'<animateTransform attributeName="transform" '
                   f'type="translate" values="-90 {cy};1010 {cy}" '
                   f'dur="{dur}s" begin="{begin}s" repeatCount="indefinite"/>'
                   f'<use href="#cloud" xlink:href="#cloud" '
                   f'transform="scale({cs})"/></g>')
    for tx, ty, sc, dur, delay in ((0, 394, 3, "7.3s", "-1.2s"),
                                   (900, 394, 3, "8.6s", "-3.4s"),
                                   (470, 424, 2, "6.1s", "-2.2s")):
        out.append(f'<g class="sway" style="animation-duration:{dur};'
                   f'animation-delay:{delay}"><use href="#tree" '
                   f'xlink:href="#tree" transform="translate({tx},{ty}) '
                   f'scale({sc})"/></g>')

    # Contribution calendar grid: one tile per day of the year.
    empty_d, active_d = [], []
    for iso_date in sorted(by_day):
        try:
            day = date.fromisoformat(iso_date)
        except ValueError:
            continue
        if day.year != year:
            continue
        col = (day - grid["grid_start"]).days // 7
        row = (day.weekday() + 1) % 7
        tx = ox + col * PITCH_X
        ty = BOARD_Y + row * PITCH_Y + (PITCH_Y - CELL) // 2
        segment = f"M{tx} {ty}h{CELL}v{CELL}h-{CELL}z"
        if int(by_day.get(iso_date) or 0) > 0:
            active_d.append(segment)
        else:
            empty_d.append(segment)
    if empty_d:
        out.append(f'<path d="{" ".join(empty_d)}" '
                   f'fill="{p["cell_empty"]}" opacity="0.22"/>')
    if active_d:
        out.append(f'<path d="{" ".join(active_d)}" '
                   f'fill="{p["cell_active"]}" opacity="0.55"/>')

    for k, cell in enumerate(active):
        bx, by = bug_xy(cell)
        out.append(f'<use href="#bug{cell["level"]}" '
                   f'xlink:href="#bug{cell["level"]}" '
                   f'transform="translate({bx},{by}) scale({BUG_SCALE})">'
                   f'<animate attributeName="opacity" calcMode="discrete" '
                   f'values="1;0" keyTimes="0;{eats[k] / total_t:.6f}" '
                   f'dur="{total_t:.3f}s" repeatCount="indefinite"/></use>')

    commit_label = escape_text(f"{total:,} commits")
    if n:
        tb = t_banner / total_t
        th = (total_t - 0.12) / total_t
        out.append('<g opacity="0">'
                   f'<animate attributeName="opacity" calcMode="discrete" '
                   f'values="0;1;0;0" keyTimes="0;{tb:.6f};{th:.6f};1" '
                   f'dur="{total_t:.3f}s" repeatCount="indefinite"/>'
                   f'<text x="480" y="114" text-anchor="middle" '
                   f'font-size="30" font-weight="800" letter-spacing="2" '
                   f'fill="{p["banner_text"]}" stroke="{p["banner"]}" '
                   f'stroke-width="8" paint-order="stroke">'
                   f'&#161;NIVEL COMPLETADO!</text>'
                   f'<text x="480" y="142" text-anchor="middle" '
                   f'font-size="13" fill="{p["hud_text"]}" '
                   f'stroke="{p["banner"]}" stroke-width="5" '
                   f'paint-order="stroke">{commit_label}</text></g>')

    anchors = [anchor(cell) for cell in active]
    rest = (f'translate({anchors[0][0]},{anchors[0][1]})' if n
            else f'translate({SCENE_W // 2 - BIRD_W // 2},'
                 f'{BOARD_Y + 72 - BIRD_H})')
    out.append(f'<g transform="{rest}">')
    if n:
        start = (-60, anchors[0][1] - 44)
        end = (SCENE_W + 52, anchors[-1][1] - 104)
        kt = (["0"] + [f"{t / total_t:.6f}" for t in times]
              + [f"{tb:.6f}", "1"])
        vals = ([f"{start[0]} {start[1]}"]
                + [f"{x} {y}" for x, y in anchors]
                + [f"{end[0]} {end[1]}"] * 2)
        out.append(f'<animateTransform attributeName="transform" '
                   f'type="translate" keyTimes="{";".join(kt)}" '
                   f'values="{";".join(vals)}" dur="{total_t:.3f}s" '
                   f'repeatCount="indefinite"/>')
    out.append('<g>' + (f'<animateTransform attributeName="transform" '
                        f'type="translate" values="0 0;0 -8;0 0" '
                        f'dur="{per:.3f}s" repeatCount="indefinite"/>'
                        if n else "") +
               f'<g transform="translate({-BIRD_W // 2},{-BIRD_H}) '
               f'scale({BIRD_SCALE})">'
               '<use href="#bird-body" xlink:href="#bird-body"/>'
               '<g class="wing"><use href="#bird-wing" xlink:href="#bird-wing"'
               ' transform="translate(3,3)"/></g></g></g></g>')

    hud_w = 36 + round(len(commit_label) * 10.6)
    out.append(rect(20, 14, hud_w, 38, p["hud_bg"], opacity=0.86,
                    stroke=p["hud_border"], stroke_width=1.5))
    out.append(f'<text x="36" y="39" font-size="15" font-weight="800" '
               f'letter-spacing="1.6" fill="{p["hud_text"]}">'
               f'{commit_label}</text>')
    out.append(rect(24, 476, 912, 10, p["track"], opacity=0.85))
    bar_w = 910
    if n:
        bvals = ["0"] + [f"{bar_w * (k + 1) / n:.1f}" for k in range(n)]
        bkt = ["0"] + [f"{eats[k] / total_t:.6f}" for k in range(n)]
        out.append(f'<rect x="25" y="477" width="1" height="8" '
                   f'fill="{p["bar"]}">'
                   f'<animate attributeName="width" calcMode="discrete" '
                   f'values="{";".join(bvals)}" keyTimes="{";".join(bkt)}" '
                   f'dur="{total_t:.3f}s" repeatCount="indefinite"/></rect>')
    else:
        out.append(f'<text x="480" y="240" text-anchor="middle" '
                   f'font-size="15" fill="{p["hud_text"]}">'
                   f'Sin commits en {year} todavia</text>')
    out.append(f'<rect x="2" y="2" width="{SCENE_W - 4}" '
               f'height="{SCENE_H - 4}" fill="none" stroke="{p["frame"]}" '
               f'stroke-width="4"/>')
    out.append(f'<rect x="6" y="6" width="{SCENE_W - 12}" '
               f'height="{SCENE_H - 12}" fill="none" '
               f'stroke="{p["frame_inner"]}" stroke-width="2" opacity="0.7"/>')
    out.append("</svg>")
    return "\n".join(out)


def pick_year(data_dir: Path, requested: int | None) -> int:
    """Use the requested year, or the newest contributions file available."""
    if requested:
        return requested
    candidates = sorted(data_dir.glob("contributions-*.json"))
    if not candidates:
        return datetime.now(timezone.utc).year
    return int(candidates[-1].stem.split("-")[-1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", default=str(ROOT / "data"))
    parser.add_argument("--out-dir", default=str(ROOT / "assets"))
    parser.add_argument("--year", type=int, default=None)
    args = parser.parse_args(argv)
    data_dir, out_dir = Path(args.data_dir), Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    year = pick_year(data_dir, args.year)
    doc_path = data_dir / f"contributions-{year}.json"
    if not doc_path.exists():
        print(f"No contribution calendar at {doc_path}: run "
              "scripts/fetch_contributions.py first", flush=True)
        return 1
    doc = json.loads(doc_path.read_text(encoding="utf-8"))
    written: list[Path] = []
    for variant, palette in PALETTES.items():
        suffix = "" if variant == "light" else "-dark"
        path = out_dir / f"bird-bugs{suffix}.svg"
        path.write_text(bird_bugs_svg(doc, palette), encoding="utf-8")
        written.append(path)
    for stale in out_dir.glob("bird-bugs-20*.svg"):
        stale.unlink()
    for path in written:
        print(f"Wrote {path.name}: {path.stat().st_size / 1024:.1f} kB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
