# -*- coding: utf-8 -*-
# Author: Dr. Hesham Ezz (ezz.hisham@gmail.com). Free for academic use; consulting or commercial use requires a one-time fee (see LICENSE.md).
"""Class codes shared by both engines: ESA WorldCover to NRCS land use, and soil raster value to hydrologic soil group."""
WC_TO_NRCS_LU = {
    10: "Tree cover", 20: "Shrubland", 30: "Grassland", 40: "Agricultural", 50: "Commercial", 60: "Bare soil / desert",
    70: "Bare soil / desert", 80: "Water", 90: "Grassland", 95: "Tree cover", 100: "Bare soil / desert",
}
HSG_CODE_MAP = {1: "A", 2: "B", 3: "C", 4: "D"}

SNAP_TESTS_M = (30.0, 90.0, 150.0, 250.0, 400.0, 600.0, 1000.0)


def choose_snap(options):
    """Snapping distance (m) from {distance: drainage area in km2}.
    90 m is kept unless it reaches less than 1 km2 while a channel at least 20 times larger lies within 400 m. Then the
    smallest distance that reaches at least half of the 400 m area is used. A small tributary beside a large channel can
    look the same, so the choice must be shown to the user."""
    a90, a400 = options["90"], options["400"]
    if a90 < 1.0 and a400 >= 20.0 * max(a90, 1e-6):
        return next(float(q) for q in ("150", "250", "400") if options[q] >= 0.5 * a400)
    return 90.0
