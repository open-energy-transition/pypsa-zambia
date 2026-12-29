# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Identify reservoir outlets and their contributing GloFAS cells."""

import logging

import numpy as np

logger = logging.getLogger(__name__)

# PCRaster LDD directions: latitude and longitude offsets.
DIRECTIONS = {
    1: (-1, -1),
    2: (-1, 0),
    3: (-1, 1),
    4: (0, -1),
    6: (0, 1),
    7: (1, -1),
    8: (1, 0),
    9: (1, 1),
}


def standardise_grid(data):
    """Standardise spatial coordinate names."""
    return data.rename(
        {
            k: v
            for k, v in {"lat": "latitude", "lon": "longitude"}.items()
            if k in data.dims
        }
    )


def grid_value(data, cell):
    """Read a static map value without accepting a displaced grid."""
    return float(
        data.sel(
            latitude=cell[0],
            longitude=cell[1],
            method="nearest",
            tolerance=1e-6,
        ).item()
    )


def upstream_cells(cell, drainage):
    """Return adjacent cells draining directly into the target cell."""
    dy = abs(float(np.diff(drainage.latitude.values)[0]))
    dx = abs(float(np.diff(drainage.longitude.values)[0]))

    upstream = []

    for y, x in DIRECTIONS.values():
        candidate = (cell[0] + y * dy, cell[1] + x * dx)

        try:
            code = grid_value(drainage, candidate)
        except KeyError:
            continue

        if DIRECTIONS.get(code) == (-y, -x):
            upstream.append(candidate)

    return upstream


def resolve_reservoir_cells(
    glofas,
    locations,
    drainage,
    reservoirs,
    upstream_area,
    area_tolerance=0.20,
):
    """Match reservoir plants to hydrologically connected outlet cells."""
    drainage = standardise_grid(drainage)
    reservoirs = standardise_grid(reservoirs)
    upstream_area = standardise_grid(upstream_area)

    matches = {}

    for plant, row in locations.iterrows():
        technology = row.get("technology", row.get("Technology", ""))

        if str(technology).strip().lower() != "reservoir":
            continue

        cell = (
            float(glofas.latitude.sel(latitude=row.lat, method="nearest")),
            float(glofas.longitude.sel(longitude=row.lon, method="nearest")),
        )

        reservoir_id = grid_value(reservoirs, cell)

        if not (np.isfinite(reservoir_id) and reservoir_id > 0):
            area = grid_value(upstream_area, cell)
            candidates = []

            neighbours = upstream_cells(cell, drainage)
            direction = DIRECTIONS.get(grid_value(drainage, cell))
            if direction is not None:
                dy = abs(float(np.diff(drainage.latitude.values)[0]))
                dx = abs(float(np.diff(drainage.longitude.values)[0]))
                y, x = direction
                neighbours.append((cell[0] + y * dy, cell[1] + x * dx))

            for candidate in neighbours:
                try:
                    rid = grid_value(reservoirs, candidate)
                    candidate_area = grid_value(upstream_area, candidate)
                except KeyError:
                    continue

                if (
                    np.isfinite(rid)
                    and rid > 0
                    and np.isfinite(area)
                    and area > 0
                    and abs(candidate_area - area) / area <= area_tolerance
                ):
                    candidates.append((candidate, rid))

            if len(candidates) != 1:
                if candidates:
                    logger.warning("Ambiguous reservoir match for %s", plant)
                continue

            cell, reservoir_id = candidates[0]

        incoming = upstream_cells(cell, drainage)

        if not incoming:
            raise ValueError(f"No upstream cells for reservoir {reservoir_id}")

        matches[plant] = {
            "reservoir_id": int(reservoir_id),
            "outlet": cell,
            "inlets": incoming,
        }

    return matches
