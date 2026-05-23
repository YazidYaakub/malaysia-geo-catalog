#!/usr/bin/env python3
"""
Build Sentinel-2 STAC scene index for Malaysia:

  1. Query Microsoft Planetary Computer STAC for S2-L2A scenes (2025)
  2. Post-filter by cloud_cover < 50%
  3. Spatial join against Malaysia admin states (precomputed overlap)
  4. Output: data/s2_scenes.parquet + dist/s2_scenes_minimal.json

Run:  python scripts/build_stac_index.py
"""

import os
import sys
import json
import requests
import geopandas as gpd
import pandas as pd
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA_DIR = os.path.join(ROOT, "data")
DIST_DIR = os.path.join(ROOT, "dist")
ADMIN_PARQUET = os.path.join(DATA_DIR, "admin.parquet")
OUT_PARQUET = os.path.join(DATA_DIR, "s2_scenes.parquet")
OUT_JSON = os.path.join(DIST_DIR, "s2_scenes_minimal.json")

# Malaysia bounding box (full extent, includes both Peninsular and East Malaysia)
MALAYSIA_BBOX = [99.5, 0.8, 119.5, 7.5]
YEAR = 2025
STAC_API = "https://planetarycomputer.microsoft.com/api/stac/v1"
MAX_CLOUD_COVER = 50  # %

CHUNK_DAYS = 14  # query in monthly chunks to avoid timeouts


def stac_search(bbox, datetime_str, limit=500):
    """Search STAC API via POST /search with paging."""
    url = f"{STAC_API}/search"
    items = []
    next_token = None

    while True:
        body = {
            "collections": ["sentinel-2-l2a"],
            "bbox": bbox,
            "datetime": datetime_str,
            "limit": limit,
            "sortby": [{"field": "properties.datetime", "direction": "asc"}],
        }
        if next_token:
            body["token"] = next_token

        r = requests.post(url, json=body, timeout=120,
                          headers={"User-Agent": "hermes-build/1.0"})
        r.raise_for_status()
        data = r.json()

        items.extend(data.get("features", []))
        got = len(data.get("features", []))

        nxt = None
        for link in data.get("links", []):
            if link.get("rel") == "next":
                # PC uses 'token' in body, not 'page'
                if "body" in link and "token" in link["body"]:
                    nxt = link["body"]["token"]
                elif "href" in link.get("body", {}).get("token", {}):
                    nxt = link["body"]["token"]
                break
        # Also check top-level context token
        if not nxt and "context" in data:
            ctx = data["context"] if isinstance(data["context"], dict) else {}
            returned = ctx.get("returned", got)
            matched = ctx.get("matched", returned)
            if next_token is None and returned > 0:
                # No explicit next link — try cursor-based token from response
                pass

        # If we got less than limit, we're done
        if got < limit:
            break
        next_token = nxt

    return items


def extract_tile_id(scene_id):
    """Extract MGRS tile ID from Sentinel-2 scene ID (e.g., T50NQP from S2A_MSIL2A_..._T50NQP_...)."""
    import re
    # Match pattern: T + 2 digits + 3 letters (e.g., T50NQP, T48NWF)
    match = re.search(r'T\d{2}[A-Z]{3}', scene_id)
    return match.group(0) if match else ""


def flatten_scene(item):
    """Extract key fields from a STAC Feature into a flat dict."""
    from shapely.geometry import shape
    props = item.get("properties", {})
    geom_raw = item.get("geometry", {})
    assets = item.get("assets", {})

    # Build thumbnail URL from rendered preview
    thumbnail = None
    for key in ["rendered_preview", "thumbnail", "visual"]:
        if key in assets:
            thumbnail = assets[key].get("href")
            break

    scene_id = item.get("id", "")
    dt_str = props.get("datetime")
    if dt_str:
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    else:
        dt = None

    # Convert GeoJSON dict → shapely geometry
    try:
        geom = shape(geom_raw) if geom_raw.get("type") else None
    except Exception:
        geom = None

    # Extract tile ID from scene_id (STAC doesn't always have s2:tile_id populated)
    tile_id = extract_tile_id(scene_id)

    return {
        "scene_id": scene_id,
        "datetime": dt,
        "cloud_cover": props.get("eo:cloud_cover", None),
        "tile_id": tile_id,
        "mgrs": tile_id,
        "sensing_orbit": props.get("sat:orbit_state", None) or props.get("s2:sensing_orbit_number", None),
        "processing_level": props.get("s2:processing_level", ""),
        "thumbnail_url": thumbnail or "",
        "geometry": geom,
    }


def chunk_date_range(year, days=14):
    """Yield (start, end) ISO strings for date chunks."""
    start = datetime(year, 1, 1)
    end = datetime(year, 12, 31)
    current = start
    while current < end:
        chunk_end = min(current + timedelta(days=days), end)
        yield (current.strftime("%Y-%m-%dT00:00:00Z"),
               chunk_end.strftime("%Y-%m-%dT23:59:59Z"))
        current = chunk_end + timedelta(days=1)


def compute_state_overlap(scenes_gdf, states_gdf):
    """
    Spatial join: for each scene, find which states it overlaps.
    Uses intersection predicate and aggregates to a list per scene.
    """
    if scenes_gdf.empty:
        return scenes_gdf

    print(f"  Running spatial join ({len(scenes_gdf)} scenes × {len(states_gdf)} states)...")

    scenes_gdf = scenes_gdf.to_crs(epsg=4326)
    states_gdf = states_gdf.to_crs(epsg=4326)

    joined = gpd.sjoin(
        scenes_gdf,
        states_gdf[["gid", "name", "geometry"]].copy(),
        how="left",
        predicate="intersects",
    )

    # Build scene → state overlap lookup from joined table
    state_idx_to_gid = dict(zip(states_gdf.index, states_gdf["gid"]))
    state_idx_to_name = dict(zip(states_gdf.index, states_gdf["name"]))

    scene_states = {}
    for _, row in joined.iterrows():
        sid = row["scene_id"]
        if sid not in scene_states:
            scene_states[sid] = {"gids": set(), "names": set()}
        if pd.notna(row.get("index_right")):
            sidx = int(row["index_right"])
            g = state_idx_to_gid.get(sidx)
            n = state_idx_to_name.get(sidx)
            if g:
                scene_states[sid]["gids"].add(g)
            if n:
                scene_states[sid]["names"].add(n)

    # Add arrays to scenes
    scenes_gdf["states"] = scenes_gdf["scene_id"].map(
        lambda sid: sorted(scene_states.get(sid, {"gids": []})["gids"])
    )
    scenes_gdf["state_names"] = scenes_gdf["scene_id"].map(
        lambda sid: sorted(scene_states.get(sid, {"names": []})["names"])
    )

    filled = scenes_gdf["states"].notna().sum()
    print(f"  Scenes with state overlap: {filled}/{len(scenes_gdf)} ("
          f"{scenes_gdf['states'].apply(len).sum()} total overlaps)")
    return scenes_gdf


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(DIST_DIR, exist_ok=True)

    # ── Load admin states for spatial join ─────────────────────────────────
    print("=== Loading admin boundaries ===")
    if not os.path.exists(ADMIN_PARQUET):
        sys.exit("  ERROR: admin.parquet not found. Run scripts/build_admin.py first.")
    states_gdf = gpd.read_parquet(ADMIN_PARQUET)
    states_gdf = states_gdf[states_gdf["level"] == "state"].copy()
    states_gdf = states_gdf.to_crs(epsg=4326)
    print(f"  Loaded {len(states_gdf)} states from admin.parquet")

    # ── Query STAC — chunked by month ──────────────────────────────────────
    print(f"\n=== Querying PC STAC (Sentinel-2 L2A, {YEAR}) ===")
    all_items = []
    for s_start, s_end in chunk_date_range(YEAR, CHUNK_DAYS):
        dt_str = f"{s_start}/{s_end}"
        try:
            items = stac_search(MALAYSIA_BBOX, dt_str)
            print(f"  {s_start[:10]}..{s_end[:10]}: {len(items)} scenes")
            all_items.extend(items)
        except Exception as e:
            print(f"  {s_start[:10]}..{s_end[:10]}: FAILED - {e}")
            continue

    print(f"\n  Total fetched: {len(all_items)} scenes")

    if len(all_items) == 0:
        sys.exit("  ERROR: No scenes fetched. Check STAC API.")

    # ── Flatten ──────────────────────────────────────────────────────────────
    print("\n=== Flattening features ===")
    rows = [flatten_scene(item) for item in all_items if item.get("geometry")]
    gdf = gpd.GeoDataFrame(
        rows, geometry="geometry", crs="EPSG:4326",
    )
    print(f"  Scene DataFrame: {len(gdf)} rows")

    # ── Filter by cloud cover ────────────────────────────────────────────────
    print(f"\n=== Filtering: cloud_cover < {MAX_CLOUD_COVER}% ===")
    before = len(gdf)
    gdf = gdf[gdf["cloud_cover"].notna() & (gdf["cloud_cover"] < MAX_CLOUD_COVER)].copy()
    print(f"  {before} → {len(gdf)} scenes")

    # ── Spatial join ─────────────────────────────────────────────────────────
    print("\n=== Computing state overlap ===")
    gdf = compute_state_overlap(gdf, states_gdf)

    # ── Write GeoParquet ─────────────────────────────────────────────────────
    print(f"\n=== Writing GeoParquet ===")
    gdf.to_parquet(OUT_PARQUET)
    pq_size = os.path.getsize(OUT_PARQUET)
    print(f"  -> {OUT_PARQUET}  ({pq_size / 1024:.0f} KB)")

    # ── Write minimal JSON (frontend fallback without DuckDB) ────────────────
    print(f"\n=== Writing minimal JSON ===")
    json_features = []
    for _, row in gdf.iterrows():
        feat = {
            "scene_id": row["scene_id"],
            "datetime": row["datetime"].isoformat() if pd.notna(row["datetime"]) else None,
            "cloud_cover": float(row["cloud_cover"]) if pd.notna(row["cloud_cover"]) else None,
            "tile_id": str(row.get("tile_id", "")),
            "mgrs": str(row.get("mgrs", "")),
            "thumbnail_url": str(row.get("thumbnail_url", "")),
            "states": list(row.get("states", [])),
            "state_names": list(row.get("state_names", [])),
        }
        json_features.append(feat)

    out_data = {"type": "SceneList", "scenes": json_features}
    with open(OUT_JSON, "w") as f:
        json.dump(out_data, f, indent=2, default=str)
    json_size = os.path.getsize(OUT_JSON)
    print(f"  -> {OUT_JSON}  ({json_size / 1024:.0f} KB)")

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f"\n=== Done ===")
    print(f"  Total scenes: {len(gdf)}")
    print(f"  data/s2_scenes.parquet:       {pq_size / 1024:.0f} KB")
    print(f"  dist/s2_scenes_minimal.json:  {json_size / 1024:.0f} KB")

    # Stats
    uniq_states = set()
    for _, row in gdf.iterrows():
        uniq_states.update(row.get("states", []))
    print(f"  States covered: {len(uniq_states)}/{len(states_gdf)}")
    print(f"  Scene dates: {gdf['datetime'].min().strftime('%Y-%m-%d')} .. {gdf['datetime'].max().strftime('%Y-%m-%d')}")


if __name__ == "__main__":
    main()
