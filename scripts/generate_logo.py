#!/usr/bin/env python3
# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Deterministic vector logo and high-resolution icon generator for Loctran.

Generates:
  - loctran/server/static/logo.svg      (horizontal lockup: cursive L + 9-node mesh + LOCTRAN)
  - loctran/server/static/logo-mark.svg (square 1:1 mark: cursive L + 9-node mesh)
  - loctran/server/static/logo.png      (512x512 transparent RGBA icon via 4x supersampling)
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATIC_DIR = REPO_ROOT / "loctran" / "server" / "static"

# Muted dusty-purple / plum brand tokens (harmonized with muted stone & graphite UI)
LIGHT_INK = "#3F3552"
LIGHT_MESH = "#6B5A8E"
DARK_INK = "#E2DDEC"
DARK_MESH = "#9E8EC2"

# Exact measured 9-node neural mesh centroids (x, y) in canonical 522x287 coordinate space
MESH_NODES: tuple[tuple[float, float], ...] = (
    (106.8, 213.5),  # 0: entry node receiving cursive L tail
    (146.7, 226.5),  # 1: layer-1 upper
    (160.9, 259.4),  # 2: layer-1 lower
    (183.2, 214.3),  # 3: layer-2 upper
    (189.8, 248.1),  # 4: layer-2 lower
    (230.9, 260.4),  # 5: layer-3 lower
    (236.3, 228.7),  # 6: layer-3 upper
    (277.9, 218.6),  # 7: layer-4 upper-right
    (277.4, 244.6),  # 8: layer-4 lower-right
)

NODE_RADIUS = 7.3
MESH_EDGE_WIDTH = 2.35

# Exact 16-edge 5-layer feedforward mesh topology
MESH_EDGES: tuple[tuple[int, int], ...] = (
    (0, 1),
    (0, 2),
    (1, 2),
    (1, 3),
    (1, 4),
    (2, 3),
    (2, 4),
    (3, 4),
    (3, 5),
    (3, 6),
    (4, 5),
    (4, 6),
    (5, 6),
    (5, 7),
    (6, 7),
    (6, 8),
)

# Smooth cubic Bezier segments [(p0, c1, c2, p3), ...] for the calligraphic cursive 'L'
CURSIVE_L_WIDTH = 4.2
CURSIVE_L_SEGMENTS: tuple[
    tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ],
    ...,
] = (
    # Upper-right inward hook rising to right wall of top loop
    ((133.2, 86.2), (144.0, 74.5), (153.8, 57.5), (153.5, 45.0)),
    # Over the top loop apex (crest at y=28.3)
    ((153.5, 45.0), (153.2, 33.0), (146.5, 27.2), (138.5, 28.6)),
    # Upper-left shoulder descending into upper calligraphic stem
    ((138.5, 28.6), (128.0, 30.5), (116.8, 46.5), (110.5, 68.0)),
    # Main descending diagonal stem (upper-mid to lower-mid)
    ((110.5, 68.0), (103.2, 93.0), (98.8, 134.0), (91.5, 160.0)),
    # Lower stem sweeping down-left through self-intersection into bottom eyelet
    ((91.5, 160.0), (85.2, 182.5), (73.0, 204.5), (56.5, 218.5)),
    # Bottom of lower-left eyelet loop curving to leftmost turn (x=17.0)
    ((56.5, 218.5), (44.0, 229.0), (22.0, 231.0), (17.2, 215.5)),
    # Rising around top arch of lower-left eyelet loop
    ((17.2, 215.5), (13.5, 203.0), (28.5, 193.5), (46.5, 194.0)),
    # Flowing across stem intersection smoothly into Node 0 (106.8, 213.5)
    ((46.5, 194.0), (66.0, 194.6), (86.5, 203.2), (106.8, 213.5)),
)

# Geometric sans-serif 'LOCTRAN' wordmark stroke width & vector primitives
WORDMARK_WIDTH = 4.4
KAPPA = 0.55228475


def _ellipse_cubics(
    cx: float, cy: float, rx: float, ry: float
) -> list[
    tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]
]:
    """Return 4 cubic Bezier segments approximating an axis-aligned ellipse."""
    ox = rx * KAPPA
    oy = ry * KAPPA
    return [
        ((cx, cy - ry), (cx + ox, cy - ry), (cx + rx, cy - oy), (cx + rx, cy)),
        ((cx + rx, cy), (cx + rx, cy + oy), (cx + ox, cy + ry), (cx, cy + ry)),
        ((cx, cy + ry), (cx - ox, cy + ry), (cx - rx, cy + oy), (cx - rx, cy)),
        ((cx - rx, cy), (cx - rx, cy - oy), (cx - ox, cy - ry), (cx, cy - ry)),
    ]


def _arc_cubics(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    start_deg: float,
    end_deg: float,
    segments: int = 4,
) -> list[
    tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]
]:
    """Approximate an elliptical arc from start_deg to end_deg with cubic Beziers."""
    out = []
    total_rad = math.radians(end_deg - start_deg)
    step = total_rad / segments
    alpha = (4.0 / 3.0) * math.tan(step / 4.0)
    for i in range(segments):
        t0 = math.radians(start_deg) + i * step
        t1 = t0 + step
        c0, s0 = math.cos(t0), math.sin(t0)
        c1, s1 = math.cos(t1), math.sin(t1)
        p0 = (cx + rx * c0, cy + ry * s0)
        p3 = (cx + rx * c1, cy + ry * s1)
        cp1 = (p0[0] - alpha * rx * s0, p0[1] + alpha * ry * c0)
        cp2 = (p3[0] + alpha * rx * s1, p3[1] - alpha * ry * c1)
        out.append((p0, cp1, cp2, p3))
    return out


def _cubics_to_svg_d(
    cubics: Iterable[
        tuple[
            tuple[float, float],
            tuple[float, float],
            tuple[float, float],
            tuple[float, float],
        ]
    ],
    closed: bool = False,
) -> str:
    segs = list(cubics)
    if not segs:
        return ""
    p0 = segs[0][0]
    parts = [f"M {p0[0]:.2f} {p0[1]:.2f}"]
    for _, c1, c2, p3 in segs:
        parts.append(
            f"C {c1[0]:.2f} {c1[1]:.2f}, {c2[0]:.2f} {c2[1]:.2f}, {p3[0]:.2f} {p3[1]:.2f}"
        )
    if closed:
        parts.append("Z")
    return " ".join(parts)


def get_wordmark_paths() -> list[tuple[str, str, str]]:
    """Return [(svg_d, stroke_linecap, stroke_linejoin), ...] for 'LOCTRAN'."""
    # L: x=158.0 stem, bottom bar to 189.5
    d_l = "M 158.00 123.50 L 158.00 172.50 L 189.50 172.50"

    # O: centered at (220.0, 149.0), rx=24.0, ry=23.5
    d_o = _cubics_to_svg_d(_ellipse_cubics(220.0, 149.0, 24.0, 23.5), closed=True)

    # C: centered at (280.5, 149.0), rx=24.0, ry=23.5, open on right (-43 deg to -317 deg)
    d_c = _cubics_to_svg_d(_arc_cubics(280.5, 149.0, 24.0, 23.5, -43.0, -317.0, 4))

    # T: top bar [303.5..343.5] at y=125.7, stem at x=323.3 to y=174.5
    d_t = "M 303.50 125.70 L 343.50 125.70 M 323.30 125.70 L 323.30 174.50"

    # R: stem at 355.0, smooth bowl (top 125.7, bottom 155.5, right apex 389.0), leg to (390.8, 174.5)
    bowl_top, bowl_bot = 125.70, 155.50
    bowl_cy = (bowl_top + bowl_bot) / 2.0
    bowl_ry = (bowl_bot - bowl_top) / 2.0
    bowl_rx = 14.80
    bx = 374.20
    r_bowl = _arc_cubics(bx, bowl_cy, bowl_rx, bowl_ry, -90.0, 90.0, 2)
    d_r = (
        f"M 355.00 174.50 L 355.00 {bowl_top:.2f} L {bx:.2f} {bowl_top:.2f} "
        + " ".join(
            f"C {c1[0]:.2f} {c1[1]:.2f}, {c2[0]:.2f} {c2[1]:.2f}, {p3[0]:.2f} {p3[1]:.2f}"
            for _, c1, c2, p3 in r_bowl
        )
        + f" L 355.00 {bowl_bot:.2f} M 376.30 155.10 L 390.80 174.50"
    )

    # A: legs from (399.8, 174.5) -> apex (423.0, 125.8) -> (446.2, 174.5), crossbar at y=158.3
    d_a = (
        "M 399.80 174.50 L 423.00 125.80 L 446.20 174.50 "
        "M 407.60 158.30 L 438.40 158.30"
    )

    # N: left stem x=459.8, diagonal to (497.0, 173.2), right stem up to 123.5
    d_n = "M 459.80 174.50 L 459.80 125.80 L 497.00 173.00 L 497.00 123.50"

    return [
        (d_l, "butt", "miter"),
        (d_o, "butt", "round"),
        (d_c, "butt", "round"),
        (d_t, "butt", "miter"),
        (d_r, "butt", "miter"),
        (d_a, "butt", "miter"),
        (d_n, "butt", "miter"),
    ]


def _style_block() -> str:
    return (
        "  <style>\n"
        "    :root {\n"
        f"      --logo-ink: {LIGHT_INK};\n"
        f"      --logo-mesh: {LIGHT_MESH};\n"
        "    }\n"
        "    @media (prefers-color-scheme: dark) {\n"
        "      :root {\n"
        f"        --logo-ink: {DARK_INK};\n"
        f"        --logo-mesh: {DARK_MESH};\n"
        "      }\n"
        "    }\n"
        "  </style>"
    )


def _mesh_and_cursive_svg_elements() -> str:
    cursive_d = _cubics_to_svg_d(CURSIVE_L_SEGMENTS)
    lines = [
        '  <g class="loctran-mesh-edges" '
        f'stroke="var(--logo-mesh, {LIGHT_MESH})" '
        f'stroke-width="{MESH_EDGE_WIDTH:.2f}" stroke-linecap="round">'
    ]
    for i, j in MESH_EDGES:
        x1, y1 = MESH_NODES[i]
        x2, y2 = MESH_NODES[j]
        lines.append(
            f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" />'
        )
    lines.append("  </g>")

    lines.append(
        f'  <path class="loctran-cursive-l" d="{cursive_d}" '
        f'fill="none" stroke="var(--logo-ink, {LIGHT_INK})" '
        f'stroke-width="{CURSIVE_L_WIDTH:.2f}" '
        'stroke-linecap="round" stroke-linejoin="round" />'
    )

    lines.append(
        f'  <g class="loctran-mesh-nodes" fill="var(--logo-mesh, {LIGHT_MESH})">'
    )
    for cx, cy in MESH_NODES:
        lines.append(
            f'    <circle cx="{cx:.2f}" cy="{cy:.2f}" r="{NODE_RADIUS:.2f}" />'
        )
    lines.append("  </g>")
    return "\n".join(lines)


def build_logo_svg() -> str:
    """Build full horizontal vector lockup SVG (cursive L + 9-node mesh + LOCTRAN)."""
    wordmark_lines = [
        '  <g class="loctran-wordmark" fill="none" '
        f'stroke="var(--logo-ink, {LIGHT_INK})" '
        f'stroke-width="{WORDMARK_WIDTH:.2f}" stroke-miterlimit="3">'
    ]
    for d_attr, cap, join in get_wordmark_paths():
        wordmark_lines.append(
            f'    <path d="{d_attr}" stroke-linecap="{cap}" stroke-linejoin="{join}" />'
        )
    wordmark_lines.append("  </g>")

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="8 18 502 256" '
        'role="img" aria-label="Loctran">\n'
        + _style_block()
        + "\n"
        + _mesh_and_cursive_svg_elements()
        + "\n"
        + "\n".join(wordmark_lines)
        + "\n</svg>\n"
    )


def build_logo_mark_svg() -> str:
    """Build square 1:1 vector mark SVG (cursive L + 9-node mesh)."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="6 3 288 288" '
        'width="512" height="512" role="img" aria-label="Loctran Mark">\n'
        + _style_block()
        + "\n"
        + _mesh_and_cursive_svg_elements()
        + "\n</svg>\n"
    )


def _eval_cubic(
    p0: tuple[float, float],
    c1: tuple[float, float],
    c2: tuple[float, float],
    p3: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    mt = 1.0 - t
    w0 = mt * mt * mt
    w1 = 3.0 * mt * mt * t
    w2 = 3.0 * mt * t * t
    w3 = t * t * t
    return (
        w0 * p0[0] + w1 * c1[0] + w2 * c2[0] + w3 * p3[0],
        w0 * p0[1] + w1 * c1[1] + w2 * c2[1] + w3 * p3[1],
    )


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def render_logo_png(output_path: Path, size: int = 512) -> None:
    """Deterministically render 512x512 transparent RGBA logo.png via 4x supersampling."""
    from PIL import Image, ImageDraw

    ss = 4
    canvas_px = size * ss
    vb_x, vb_y, vb_size = 6.0, 3.0, 288.0
    scale = canvas_px / vb_size

    def to_px(pt: tuple[float, float]) -> tuple[float, float]:
        return ((pt[0] - vb_x) * scale, (pt[1] - vb_y) * scale)

    img = Image.new("RGBA", (canvas_px, canvas_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    ink_rgba = _hex_to_rgba(LIGHT_INK)
    mesh_rgba = _hex_to_rgba(LIGHT_MESH)

    # 1. Mesh edges (exact capsule Minkowski sum: line + endpoint discs)
    edge_r = (MESH_EDGE_WIDTH * scale) / 2.0
    edge_w = max(1, round(MESH_EDGE_WIDTH * scale))
    for i, j in MESH_EDGES:
        p1 = to_px(MESH_NODES[i])
        p2 = to_px(MESH_NODES[j])
        draw.line([p1, p2], fill=mesh_rgba, width=edge_w)
        for px, py in (p1, p2):
            draw.ellipse(
                [px - edge_r, py - edge_r, px + edge_r, py + edge_r],
                fill=mesh_rgba,
            )

    # 2. Cursive L smooth cubic Bezier brush sweep (Minkowski sum with round nib)
    stroke_r = (CURSIVE_L_WIDTH * scale) / 2.0
    samples_per_seg = 320
    for p0, c1, c2, p3 in CURSIVE_L_SEGMENTS:
        for s in range(samples_per_seg + 1):
            px, py = to_px(_eval_cubic(p0, c1, c2, p3, s / samples_per_seg))
            draw.ellipse(
                [px - stroke_r, py - stroke_r, px + stroke_r, py + stroke_r],
                fill=ink_rgba,
            )

    # 3. Mesh nodes
    node_r = NODE_RADIUS * scale
    for node in MESH_NODES:
        cx, cy = to_px(node)
        draw.ellipse(
            [cx - node_r, cy - node_r, cx + node_r, cy + node_r],
            fill=mesh_rgba,
        )

    final_img = img.resize((size, size), Image.Resampling.LANCZOS)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(output_path, format="PNG")


def generate_all(static_dir: Path = DEFAULT_STATIC_DIR) -> dict[str, Path]:
    """Write logo.svg, logo-mark.svg, and logo.png into static_dir."""
    static_dir.mkdir(parents=True, exist_ok=True)
    logo_svg = static_dir / "logo.svg"
    logo_mark_svg = static_dir / "logo-mark.svg"
    logo_png = static_dir / "logo.png"

    logo_svg.write_text(build_logo_svg(), encoding="utf-8")
    logo_mark_svg.write_text(build_logo_mark_svg(), encoding="utf-8")
    render_logo_png(logo_png, size=512)

    return {
        "logo_svg": logo_svg,
        "logo_mark_svg": logo_mark_svg,
        "logo_png": logo_png,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate deterministic Loctran vector SVG and PNG brand assets."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_STATIC_DIR,
        help="Target directory for logo.svg, logo-mark.svg, and logo.png",
    )
    args = parser.parse_args()
    outputs = generate_all(args.output_dir)
    for key, path in outputs.items():
        print(f"Generated {key}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
