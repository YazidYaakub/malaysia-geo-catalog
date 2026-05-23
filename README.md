# Malaysia Geo Catalog

A static browser-based geospatial dashboard for exploring Malaysia administrative boundaries and Sentinel-2 satellite imagery. Built with vanilla HTML/CSS/JS, MapLibre GL JS, and STAC APIs.

**Live Demo:** https://your-username.github.io/malaysia-geo-catalog/

---

## Project Overview

Malaysia Geo Catalog provides an operational-style interface for discovering Sentinel-2 Level-2A satellite scenes over Malaysia. Features include:

- **Interactive Map:** Dark-themed MapLibre GL visualization with Malaysia state boundaries
- **State Filtering:** Click any state to filter scenes by geographic overlap
- **Scene Catalog:** Browse 7,776 Sentinel-2 scenes from 2025 with metadata
- **Filters:** Cloud cover slider (0-100%), date range selection
- **Dark UI:** OSIRIS-inspired operational dashboard aesthetic

**Architecture:** Fully static — no backend, no API keys in browser, single HTML file.

---

## Data Provenance

### Sentinel-2 Scenes

| Attribute | Value |
|-----------|-------|
| **Provider** | Microsoft Planetary Computer |
| **API** | STAC API v1 |
| **Endpoint** | `https://planetarycomputer.microsoft.com/api/stac/v1` |
| **Collection** | `sentinel-2-l2a` (Level-2A atmospherically corrected) |
| **Query BBOX** | `[99.5, 0.8, 119.5, 7.5]` (Malaysia extent) |
| **Date Range** | 2025-01-01 to 2025-12-31 |
| **Cloud Filter** | `< 50%` via `eo:cloud_cover` property |
| **Total Scenes** | 7,776 |
| **Query Method** | 14-day chunked queries with pagination |

### Admin Boundaries

| Attribute | Value |
|-----------|-------|
| **Source** | Natural Earth |
| **Country** | Admin-0 (50m resolution) |
| **States/FTs** | Admin-1 (10m resolution) — 13 states + 3 Federal Territories |

### State Overlap Computation

Scene-to-state overlap is precomputed at build time using `geopandas.sjoin()` with `predicate="intersects"`:

```python
joined = gpd.sjoin(
    scenes_gdf,
    states_gdf[["gid", "geometry"]],
    how="left",
    predicate="intersects"
)
```

**Limitations:**
- Overlap is geometric intersection (not area-weighted)
- Scenes near borders may match multiple states
- Cloud cover is scene-level metadata (individual tiles may vary)

### Tile ID Extraction

STAC `s2:tile_id` property is often empty. MGRS tile IDs are extracted from scene IDs using regex:
- Pattern: `T\d{2}[A-Z]{3}` (e.g., `T50NQP`)
- Extracted from: `S2A_MSIL2A_20250101T022111_R003_T50NQP_20250101T053246`

---

## Local Development

### Prerequisites

- Python 3.9+
- Modern web browser with WebGL support

### Quick Start

```bash
# Clone and enter directory
cd malaysia-geo-catalog

# Serve dist/ folder
python3 -m http.server 8080 -d dist

# Open in browser
open http://localhost:8080
```

### With Virtual Environment (Optional)

```bash
python3 -m venv .venv
source .venv/bin/activate  # Linux/Mac
# or: .venv\Scripts\activate  # Windows

pip install -r requirements.txt
```

---

## Rebuild Data

### Rebuild Admin Boundaries

```bash
python3 scripts/build_admin.py
```

Outputs:
- `data/admin.parquet`
- `dist/admin.geojson`

### Rebuild Sentinel-2 Index

```bash
python3 scripts/build_stac_index.py
```

Outputs:
- `data/s2_scenes.parquet` (1.1 MB, with geometries)
- `dist/s2_scenes_minimal.json` (4.2 MB, frontend optimized)

**Note:** STAC API queries take 2-3 minutes due to pagination across 14-day chunks.

---

## GitHub Pages Deployment

### Automated Deployment (GitHub Actions)

This repository includes a GitHub Actions workflow that deploys automatically on every push to `main`.

**Setup Steps:**

1. **Create GitHub repository:**
   ```bash
   git init
   git add .
   git commit -m "Initial: Malaysia Geo Catalog"
   gh repo create malaysia-geo-catalog --public --source=. --push
   ```

2. **Enable GitHub Pages:**
   - Go to **Settings → Pages**
   - **Source:** GitHub Actions

3. **Deploy:**
   - Push to `main` triggers automatic deployment
   - Site available at: `https://your-username.github.io/malaysia-geo-catalog/`

### Manual Deployment

```bash
# Build and push
git add dist/
git commit -m "Update dist"
git push origin main
```

---

## Project Structure

```
malaysia-geo-catalog/
├── .github/
│   └── workflows/
│       └── pages.yml          # GitHub Actions deployment
├── data/
│   ├── admin.parquet          # Malaysia boundaries (GeoParquet)
│   └── s2_scenes.parquet      # Sentinel-2 scenes (GeoParquet, 1.1 MB)
├── dist/                      # Static site (deployed to Pages)
│   ├── index.html             # Single-page app
│   ├── style.css              # Dark operational theme
│   ├── admin.geojson          # Boundaries for MapLibre
│   └── s2_scenes_minimal.json # Scene index for frontend
├── scripts/
│   ├── build_admin.py         # Boundary pipeline
│   └── build_stac_index.py    # STAC → Parquet/JSON pipeline
├── .gitignore
├── LICENSE                    # MIT
├── README.md
└── requirements.txt           # Python dependencies
```

---

## Stack

| Layer | Technology |
|-------|------------|
| Map Engine | MapLibre GL JS 3.6.0 |
| Basemap | CARTO Dark (free, no API key) |
| Data Processing | Python, geopandas, requests |
| Data Format | GeoParquet, GeoJSON |
| Frontend | Vanilla HTML/CSS/JS (no bundler) |
| Deployment | GitHub Pages (GitHub Actions) |

---

## Known Limitations

| Limitation | Details |
|------------|---------|
| **Static Data** | 7,776 scenes loaded client-side; suitable for current scale |
| **Table Limit** | Only first 100 rows displayed (performance guardrail) |
| **No Map Overlays** | Scene footprints not rendered on map (JSON size) |
| **No Export** | Cannot download filtered scenes as CSV/GeoJSON |
| **No Search** | No text search for scene IDs or tiles |
| **2025 Only** | Fixed date range in current dataset |
| **State Overlap** | Geometric intersection, not area-weighted |

---

## License

MIT License — see [LICENSE](LICENSE)

---

## Acknowledgments

- [Natural Earth](https://www.naturalearthdata.com/) for administrative boundaries
- [Microsoft Planetary Computer](https://planetarycomputer.microsoft.com/) for Sentinel-2 STAC API
- [CARTO](https://carto.com/basemaps/) for free dark basemap tiles
- [MapLibre](https://maplibre.org/) for open-source mapping engine
