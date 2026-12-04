"""
survey_io.py - Save / open WiFi surveys as JSON, and export the heat map as a PNG.

Survey file layout (JSON):
{
  "version": 1,
  "saved_at": 1764870000.0,               # when the file was saved (Unix time)
  "floor_plan": "iVBORw0KGgo...",          # the floor plan picture, PNG bytes as base64 text
  "samples": [
    {"x": 120, "y": 85, "timestamp": 1764869000.0,
     "readings": [{"ssid": "HomeNet", "bssid": "aa:bb:...", "signal_percent": 80,
                   "dbm": -60.0, "channel": 36, "band": "5 GHz", "connected": true}, ...]},
    ...
  ]
}
The picture is stored inside the file, so one .json file holds the whole survey.
"""

from __future__ import annotations

import base64
import io
import json
import time
from dataclasses import asdict

from PIL import Image, ImageDraw, ImageFont

from heatmap import (GOOD_DBM, WEAK_DBM, classify, coverage_summary, idw_grid,
                     make_overlay, signal_at)
from wifi_scanner import APReading, Sample


FILE_VERSION = 1        # bump this if the file layout ever changes
FOOTER_HEIGHT = 70      # white strip under the map in the exported PNG (pixels)
DOT_RADIUS = 6
DOT_COLORS = {"good": "#1a9850", "weak": "#fdae61", "dead": "#d73027"}


# ---------------------------------------------------------------------------
# Picture <-> text (JSON can only hold text, so the PNG bytes become base64)
# ---------------------------------------------------------------------------

def image_to_text(img: Image.Image) -> str:
    buffer = io.BytesIO()                  # an in-memory "file"
    img.save(buffer, format="PNG")         # PNG is lossless: the plan comes back exactly
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def text_to_image(text: str) -> Image.Image:
    data = base64.b64decode(text)
    return Image.open(io.BytesIO(data)).convert("RGB")


# ---------------------------------------------------------------------------
# Save / open a survey
# ---------------------------------------------------------------------------

def save_survey(path: str, samples: list[Sample], plan: Image.Image) -> None:
    """Write the floor plan and every survey point to a JSON file."""
    data = {
        "version": FILE_VERSION,
        "saved_at": time.time(),
        "floor_plan": image_to_text(plan),
        # asdict() turns a Sample (and the APReadings inside it) into plain dicts.
        "samples": [asdict(s) for s in samples],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_survey(path: str) -> tuple[list[Sample], Image.Image]:
    """
    Read a survey file written by save_survey().
    Returns (samples, floor_plan). Raises ValueError if the file isn't a valid survey.
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)                # raises ValueError if it isn't JSON at all

    if not isinstance(data, dict) or data.get("version") != FILE_VERSION:
        raise ValueError("This isn't a WiFi heat map survey file (or it's from another version).")

    try:
        plan = text_to_image(data["floor_plan"])
        samples = [
            Sample(x=s["x"], y=s["y"], timestamp=s["timestamp"],
                   # APReading(**r) fills each field from the dict key of the same name.
                   readings=[APReading(**r) for r in s["readings"]])
            for s in data["samples"]
        ]
    except (KeyError, TypeError, OSError) as err:
        # Missing key, wrong field names, or a broken picture: the file is damaged.
        raise ValueError(f"The survey file is damaged: {err}") from err
    return samples, plan


# ---------------------------------------------------------------------------
# Export the heat map as a PNG report
# ---------------------------------------------------------------------------

def _font(size: int):
    """Segoe UI if Windows has it, otherwise Pillow's built-in font."""
    try:
        return ImageFont.truetype("segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default()


def export_png(path: str, plan: Image.Image, samples: list[Sample],
               mode: str, target: str, description: str) -> None:
    """
    Save a PNG of the floor plan + heat map + survey dots, with a footer that
    says what was mapped and how much of the area is good / weak / dead.

    mode, target: passed to signal_at() (same as the GUI's dropdowns).
    description:  human-readable text for the footer, e.g. "SSID: HomeNet".
    """
    if not samples:
        raise ValueError("There are no survey points to export.")

    width, height = plan.size
    values = [signal_at(s, mode, target) for s in samples]
    grid = idw_grid([(s.x, s.y, v) for s, v in zip(samples, values)], width, height)
    cover = coverage_summary(grid)

    # 1. Floor plan with the heat map on top (same as the screen).
    heat = Image.alpha_composite(plan.convert("RGBA"), make_overlay(grid, width, height))

    # 2. Bigger white canvas: the map on top, room for the footer underneath.
    report = Image.new("RGB", (width, height + FOOTER_HEIGHT), "white")
    report.paste(heat.convert("RGB"), (0, 0))
    draw = ImageDraw.Draw(report)
    small, big = _font(12), _font(16)

    # 3. A dot + dBm label for every survey point.
    r = DOT_RADIUS
    for s, v in zip(samples, values):
        draw.ellipse([s.x - r, s.y - r, s.x + r, s.y + r],
                     fill=DOT_COLORS[classify(v)], outline="black")
        draw.text((s.x, s.y - r - 2), f"{v:.0f} dBm", fill="black", font=small, anchor="mb")

    # 4. Footer: what was mapped, coverage numbers, color key, date.
    top = height + 8
    draw.line([(0, height), (width, height)], fill="#999999")
    draw.text((10, top), f"WiFi Heat Map - {description}", fill="black", font=big)
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime())
    draw.text((10, top + 26),
              f"{len(samples)} point(s)    Good {cover['good']:.0f}%    "
              f"Weak {cover['weak']:.0f}%    Dead {cover['dead']:.0f}%    Exported {when}",
              fill="black", font=small)

    key = [("good", f"Good (>= {GOOD_DBM:.0f} dBm)"),
           ("weak", f"Weak ({WEAK_DBM:.0f} to {GOOD_DBM:.0f})"),
           ("dead", f"Dead (< {WEAK_DBM:.0f} dBm)")]
    x = 10
    for label, text in key:
        draw.rectangle([x, top + 46, x + 12, top + 58], fill=DOT_COLORS[label], outline="black")
        draw.text((x + 18, top + 45), text, fill="black", font=small)
        x += 180

    report.save(path, format="PNG")
