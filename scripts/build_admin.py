#!/usr/bin/env python3
"""
Build Malaysia admin boundaries dataset (HYBRID Natural Earth):
  - Country outline: NE 50m admin-0 (small, fast)
  - States/FTs:      NE 10m admin-1 (full coverage)
  Output: data/admin.parquet + dist/admin.geojson
"""

import os
import zipfile
import tempfile
import subprocess
import geopandas as gpd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA_DIR = os.path.join(ROOT, "data")
DIST_DIR = os.path.join(ROOT, "dist")
RAW_DIR = os.path.join(DATA_DIR, "raw")

NE_URL_0 = "https://naturalearth.s3.amazonaws.com/50m_cultural/ne_50m_admin_0_countries.zip"
NE_URL_1 = "https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_admin_1_states_provinces.zip"
ZIP_0 = os.path.join(RAW_DIR, "ne_50m_admin_0_countries.zip")
ZIP_1 = os.path.join(RAW_DIR, "ne_10m_admin_1_states_provinces.zip")


def download(url, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        print(f"  cached: {path}")
        return
    print(f"  fetching {url} ...")
    r = requests.get(url, timeout=120, headers={"User-Agent": "hermes-build/1.0"})
    r.raise_for_status()
    with open(path, "wb") as f:
        f.write(r.content)
    print(f"  saved {len(r.content) / 1024 / 1024:.1f} MB -> {path}")


def read_admin_0():
    """Country outline from 50m dataset (ISO_A2 = 'MY')."""
    with zipfile.ZipFile(ZIP_0) as zf:
        shp = next(f.filename for f in zf.infolist() if f.filename.endswith(".shp"))
        with tempfile.TemporaryDirectory() as td:
            zf.extractall(td)
            gdf = gpd.read_file(os.path.join(td, shp))
    gdf = gdf[gdf["ISO_A2"] == "MY"].copy()
    gdf["gid"] = "MY"
    gdf["name"] = gdf["ADMIN"]
    gdf["level"] = "country"
    gdf["country_iso"] = "MY"
    gdf = gdf[["gid", "name", "country_iso", "level", "geometry"]]
    gdf = gdf.to_crs(epsg=4326)
    gdf["geometry"] = gdf["geometry"].buffer(0)
    gdf = gdf[gdf.is_valid].reset_index(drop=True)
    return gdf


def read_admin_1():
    """States from 10m dataset (iso_a2 = 'MY') — covers all 13 states + 3 FTs."""
    with zipfile.ZipFile(ZIP_1) as zf:
        shp = next(f.filename for f in zf.infolist() if f.filename.endswith(".shp"))
        with tempfile.TemporaryDirectory() as td:
            zf.extractall(td)
            gdf = gpd.read_file(os.path.join(td, shp))
    gdf = gdf[gdf["iso_a2"] == "MY"].copy()
    gdf["gid"] = "MY-" + gdf["name"].str.strip().str.replace(" ", "_")
    gdf["level"] = "state"
    gdf["country_iso"] = "MY"
    gdf = gdf[["gid", "name", "country_iso", "level", "geometry"]]
    gdf = gdf.to_crs(epsg=4326)
    gdf["geometry"] = gdf["geometry"].buffer(0)
    gdf = gdf[gdf.is_valid].reset_index(drop=True)
    print(f"  states: {sorted(gdf['name'].tolist())}")
    return gdf


def build_combined():
    print("\n=== Admin 0 (country) ===")
    gdf0 = read_admin_0()
    print(f"  {gdf0['name'].tolist()}")
    print(f"  features: {len(gdf0)}")
    print("\n=== Admin 1 (states) ===")
    gdf1 = read_admin_1()
    print(f"  features: {len(gdf1)}")
    import pandas as pd
    gdf = gpd.GeoDataFrame(
        pd.concat([gdf0, gdf1], ignore_index=True),
        geometry="geometry", crs="EPSG:4326",
    )
    return gdf


def write_parquet(gdf, path):
    """Save as GeoParquet using geopandas built-in."""
    gdf.to_parquet(path)
    print(f"  -> {path}  ({os.path.getsize(path) / 1024:.0f} KB)")


def write_geojson(gdf, path):
    gdf.to_file(path, driver="GeoJSON")
    print(f"  -> {path}  ({os.path.getsize(path) / 1024:.0f} KB)")


def validate_parquet(path):
    import duckdb
    con = duckdb.connect()
    cols = [c[0] for c in con.execute(f'DESCRIBE SELECT * FROM "{path}"').fetchall()]
    rows, = con.execute(f'SELECT COUNT(*) FROM read_parquet("{path}")').fetchone()
    con.close()
    print(f"  columns: {cols}")
    print(f"  rows: {rows}")


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(DIST_DIR, exist_ok=True)

    print("=== Download Natural Earth ===")
    download(NE_URL_0, ZIP_0)
    download(NE_URL_1, ZIP_1)

    print("\n=== Build dataset ===")
    combined = build_combined()
    print(f"  Total features: {len(combined)}")

    print("\n=== GeoParquet ===")
    pq_path = os.path.join(DATA_DIR, "admin.parquet")
    write_parquet(combined, pq_path)
    validate_parquet(pq_path)

    print("\n=== GeoJSON (dist/ — MapLibre source) ===")
    geojson_path = os.path.join(DIST_DIR, "admin.geojson")
    write_geojson(combined, geojson_path)

    print("\n=== Done ===")
    print(f"  data/admin.parquet     {os.path.getsize(pq_path) / 1024:.0f} KB")
    print(f"  dist/admin.geojson     {os.path.getsize(geojson_path) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
