"""Both modes define the same colours, and the state colours can be told apart."""

import itertools
import json
import math
import re
from pathlib import Path

import pytest

WEB = Path(__file__).parent.parent / "src" / "terracognita" / "web"
THEMES = json.loads((WEB / "theme.json").read_text())
STATES = ["grey", "orange", "red", "blue", "purple"]
# How colours look with each kind of colour blindness (Machado et al. 2009, full severity).
VISION = {
    "normal": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    "protanopia": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216],
                   [-0.003882, -0.048116, 1.051998]],
    "deuteranopia": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413],
                     [-0.011820, 0.042940, 0.968881]],
    "tritanopia": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602],
                   [0.004733, 0.691367, 0.303900]],
}


def lab(colour, vision):
    """CIE L*a*b* of a hex colour as seen with the given vision."""
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
              for c in (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    r, g, b = (min(1, max(0, sum(m * c for m, c in zip(row, linear)))) for row in VISION[vision])
    xyz = [(0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b,
           (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883]
    x, y, z = (v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def test_both_modes_have_the_same_colours():
    assert THEMES["light"].keys() == THEMES["dark"].keys()


@pytest.mark.parametrize("mode", THEMES)
def test_state_colours_are_distinct(mode):
    close = [f"{a}/{b} {vision}: {distance:.0f}"
             for vision in VISION for a, b in itertools.combinations(STATES, 2)
             if (distance := math.dist(lab(THEMES[mode][a], vision),
                                       lab(THEMES[mode][b], vision))) < 20]
    assert close == []


def test_colours_are_only_in_the_theme_file():
    for path in WEB.glob("*"):
        if path.suffix in (".js", ".css", ".html"):
            found = re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b|hsl\(", path.read_text())
            assert found == [], path.name
