# SPDX-FileCopyrightText: PyPSA-Earth and PyPSA-Eur Authors
#
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retrieve native daily GloFAS reanalysis directly from EWDS."""

import hashlib
import json
import logging
import tempfile
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZipFile, is_zipfile

import cdsapi
import numpy as np
import pandas as pd
import xarray as xr

logger = logging.getLogger(__name__)

DATASET = "cems-glofas-historical"
VERSIONS = {"4.0": "version_4_0", "5.0": "version_5_0"}


def requested_dates(snapshots):
    """Return EWDS request dates (start of each daily averaging interval)."""
    hours = pd.date_range(
        snapshots["start"],
        snapshots["end"],
        freq="h",
        inclusive=snapshots.get("inclusive", "left"),
    )
    if hours.empty:
        raise ValueError("Empty GloFAS snapshot period")
    return pd.date_range(hours[0].normalize(), hours[-1].normalize(), freq="D")


def download_area(powerplants, search_radius_km):
    """Cover hydro plants and the grid matching/reservoir inlet neighbourhood."""
    hydro = powerplants.loc[
        powerplants.Fueltype.str.casefold().eq("hydro"), ["lat", "lon"]
    ].dropna()
    if hydro.empty:
        raise ValueError("No hydro plant coordinates for GloFAS retrieval")
    lat, lon = hydro.lat, hydro.lon
    if not lat.between(-60, 90).all() or not lon.between(-180, 180).all():
        raise ValueError("Invalid or unsupported hydro plant coordinates")
    pad_lat = search_radius_km / 110 + 0.15
    pad_lon = pad_lat / max(np.cos(np.deg2rad(abs(lat).max())), 0.01)
    return [
        min(90.0, lat.max() + pad_lat),
        max(-180.0, lon.min() - pad_lon),
        max(-60.0, lat.min() - pad_lat),
        min(180.0, lon.max() + pad_lon),
    ]


def native_discharge(dataset, expected_dates):
    """Normalize native EWDS names while preserving end-of-day labels."""
    variable = next(
        (name for name in ("avg_dis", "dis24", "discharge") if name in dataset), None
    )
    if variable is None:
        raise ValueError("No daily river discharge variable in EWDS response")
    data = dataset[variable].rename(
        {
            name: canonical
            for name, canonical in {
                "lat": "latitude",
                "lon": "longitude",
                "valid_time": "time",
            }.items()
            if name in dataset[variable].dims
        }
    )
    data = data.transpose("time", "latitude", "longitude")
    actual = pd.DatetimeIndex(data.time.values)
    if not actual.equals(expected_dates):
        raise ValueError(
            f"Unexpected native GloFAS time axis: expected {len(expected_dates)} "
            f"intervals from {expected_dates[0]} to {expected_dates[-1]}, "
            f"received {len(actual)} from {actual.min()} to {actual.max()}"
        )
    for coordinate in ("latitude", "longitude"):
        values = data[coordinate].values
        if len(values) < 2 or not np.allclose(
            abs(np.diff(values)), 0.05, atol=1e-6, rtol=0
        ):
            raise ValueError("Unexpected native GloFAS grid")
    data = data.drop_vars([name for name in data.coords if name not in data.dims])
    data.attrs["units"] = "m3 s-1"
    return data.rename("dis24").to_dataset()


def request_periods(dates):
    """Use one request per complete calendar year, otherwise monthly subsets."""
    for year in dates.year.unique():
        selected = dates[dates.year == year]
        full_year = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
        if selected.equals(full_year):
            yield selected, [f"{m:02d}" for m in range(1, 13)], [
                f"{d:02d}" for d in range(1, 32)
            ]
        else:
            for period in selected.to_period("M").unique():
                days = selected[selected.to_period("M") == period]
                yield days, [f"{period.month:02d}"], days.strftime("%d").tolist()


def retrieve_glofas(version, snapshots, area, output):
    """Download native discharge, retaining validated chunks for subsequent runs."""
    dates = requested_dates(snapshots)
    output = Path(output)
    cache = output.parent / ".ewds_cache"
    cache.mkdir(parents=True, exist_ok=True)
    client = None
    paths = []
    for days, months, month_days in request_periods(dates):
        request = {
            "system_version": [VERSIONS[version]],
            "hydrological_model": ["lisflood"],
            "product_type": ["consolidated"],
            "variable": ["average_river_discharge_in_the_last_24_hours"],
            "timespan": ["time_mean"],
            "year": [str(days[0].year)],
            "month": months,
            "day": month_days,
            "area": list(map(float, area)),
            "data_format": "netcdf",
            "download_format": "zip",
        }
        # The request, including source version, area and period, identifies
        # the cache entry. Validate the returned end labels, not request dates.
        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = cache / f"{key}.nc"
        expected = days + pd.Timedelta(days=1)
        if path.exists():
            with xr.open_dataset(path) as ds:
                native_discharge(ds, expected)
            logger.info("Reusing validated EWDS chunk %s", path)
        else:
            if client is None:
                client = cdsapi.Client(url="https://ewds.climate.copernicus.eu/api")
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                root = Path(tmp)
                target = root / "response.download"
                logger.info(
                    "Retrieving GloFAS %s for %s to %s (%d daily intervals)",
                    version,
                    days[0].date(),
                    days[-1].date(),
                    len(days),
                )
                client.retrieve(DATASET, request, str(target))
                if is_zipfile(target):
                    with ZipFile(target) as archive:
                        names = [
                            name for name in archive.namelist() if name.endswith(".nc")
                        ]
                        if len(names) != 1:
                            raise ValueError(
                                "Expected one NetCDF discharge file in EWDS archive"
                            )
                        raw = root / "response.nc"
                        with archive.open(names[0]) as source, raw.open("wb") as dest:
                            copyfileobj(source, dest)
                else:
                    raw = target
                normalized = root / "normalized.nc"
                with xr.open_dataset(raw) as ds:
                    native_discharge(ds, expected).to_netcdf(normalized)
                normalized.replace(path)
        paths.append(path)
    with xr.open_mfdataset(paths, combine="by_coords", join="exact") as ds:
        result = native_discharge(ds, dates + pd.Timedelta(days=1))
        result.attrs.update(
            glofas_version=version,
            product_type="consolidated",
            timestamp_convention="end of preceding 24-hour averaging interval",
        )
        result.to_netcdf(output)


if __name__ == "__main__":
    from _helpers import configure_logging

    configure_logging(snakemake)
    plants = pd.read_csv(snakemake.input.powerplants)
    retrieve_glofas(
        snakemake.params.version,
        snakemake.params.snapshots,
        download_area(plants, snakemake.params.search_radius_km),
        snakemake.output[0],
    )
