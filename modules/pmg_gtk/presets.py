# SPDX-License-Identifier: BSD-3-Clause
"""Canonical colorblind-safe palettes and background presets for SilMOriL."""

OKABE_ITO_RGB = [
    ("oi_orange", [0.90, 0.62, 0.00]),
    ("oi_skyblue", [0.34, 0.71, 0.91]),
    ("oi_green", [0.00, 0.62, 0.45]),
    ("oi_yellow", [0.94, 0.89, 0.26]),
    ("oi_blue", [0.00, 0.45, 0.70]),
    ("oi_vermilion", [0.84, 0.37, 0.00]),
    ("oi_purple", [0.80, 0.47, 0.65]),
]

BACKGROUNDS = [
    ("White (Publication)", "white"),
    ("Light Slate", "grey90"),
    ("Deep Midnight", "0x111827"),
    ("Black (Presentation)", "black"),
]

ALPHAFOLD_PLDDT_BANDS = [
    ("plddt_vhigh", [0.00, 0.33, 0.84], "b > 90 or b = 90"),
    ("plddt_conf", [0.40, 0.80, 0.95], "b < 90 and (b > 70 or b = 70)"),
    ("plddt_low", [1.00, 0.86, 0.07], "b < 70 and (b > 50 or b = 50)"),
    ("plddt_vlow", [1.00, 0.49, 0.27], "b < 50"),
]

COMMAND_ALIASES = [
    ("Color by Chain", "util.cbc"),
    ("Color by Element", "util.cbaw"),
    ("Publication Cartoon", "as cartoon; set ray_shadows, 1; bg_color white"),
    ("Binding Pocket Focus", "show sticks, byres (organic expand 5); zoom organic, 6"),
]
