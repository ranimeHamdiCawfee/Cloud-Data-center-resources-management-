"""GeoNames country/city catalogue and explicit Open-Meteo lookup.
Coordinates describe real places; generated infrastructure and prices are assumptions.
No API key, and no automatic network request when typing or rerunning.
"""
import json
import math
import unicodedata
from functools import lru_cache
from urllib.parse import urlencode
from urllib.request import urlopen

from core.regions import CATALOG, RegionProfile, _codes

FALLBACK_COUNTRIES = {"TN": "Tunisia", "FR": "France", "DE": "Germany", "MA": "Morocco",
                      "US": "United States", "ES": "Spain", "IT": "Italy", "GR": "Greece"}
# GeoNames, https://www.geonames.org/GR/largest-cities-in-greece.html
GREECE = [("Athens", 37.984, 23.728), ("Thessaloniki", 40.641, 22.935),
          ("Patras", 38.246, 21.735), ("Larissa", 39.628, 22.421),
          ("Heraklion", 35.328, 25.143), ("Piraeus", 37.942, 23.646)]


@lru_cache(maxsize=1)
def _catalogue():
    """Create a lazy GeoNames reader. The city database is not read on startup."""
    try:
        import geonamescache
        return geonamescache.GeonamesCache(min_city_population=1000)
    except ImportError:
        return None


@lru_cache(maxsize=1)
def _countries():
    catalogue = _catalogue()
    return catalogue.get_countries() if catalogue is not None else {}


@lru_cache(maxsize=1)
def _all_cities():
    catalogue = _catalogue()
    return catalogue.get_cities() if catalogue is not None else {}


def country_names():
    return dict(sorted({**FALLBACK_COUNTRIES, **{k: v["name"] for k, v in _countries().items()}}.items(),
                       key=lambda item: item[1].casefold()))


def catalogue_available():
    return bool(_countries())


def normalise(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s).casefold())
                   if not unicodedata.combining(c))


def _record(name, lat, lon, code, population=0, detail="", identifier=""):
    lat, lon = float(lat), float(lon)
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid geographic coordinates.")
    return dict(name=str(name), lat=lat, lon=lon, country=str(code).upper(),
                population=int(population or 0), detail=str(detail or ""), id=str(identifier))


@lru_cache(maxsize=300)
def cities_in_country(code):
    code = code.upper()
    all_cities = _all_cities()
    found = [_record(c["name"], c["latitude"], c["longitude"], code, c.get("population", 0),
                     c.get("admin1code", ""), c.get("geonameid", k))
             for k, c in all_cities.items() if c.get("countrycode") == code]
    if found:
        return sorted(found, key=lambda c: (-c["population"], c["name"]))
    # An offline starter set when the optional catalogue is unavailable.
    rows = GREECE if code == "GR" else [(d[1], d[2], d[3]) for p in CATALOG.values()
                                       for d in p.dcs if d[4] == code]
    seen = set()
    out = []
    for name, lat, lon in rows:
        if name not in seen:
            out.append(_record(name, lat, lon, code, identifier=f"{code}:{name}"))
            seen.add(name)
    return out


def city_matches(code, query="", limit=80):
    q = normalise(query.strip())
    cities = cities_in_country(code)
    if not q:
        return cities[:limit]
    return sorted((c for c in cities if q in normalise(c["name"])),
                  key=lambda c: (normalise(c["name"]) != q, -c["population"]))[:limit]


@lru_cache(maxsize=256)
def online_city_search(query, code):
    """Explicitly requested search: returns choices, not a guessed first match."""
    query, code = query.strip(), code.upper()
    if len(query) < 2:
        raise ValueError("Type at least two letters of the city name.")
    url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
        dict(name=query, count=30, language="en", format="json", countryCode=code))
    try:
        with urlopen(url, timeout=8) as response:
            payload = json.load(response)
    except (OSError, ValueError) as exc:
        raise ValueError("Online search unavailable. Use the local catalogue or enter verified coordinates.") from exc
    return [_record(c["name"], c["latitude"], c["longitude"], c["country_code"],
                    c.get("population", 0), c.get("admin1", ""), c.get("id", ""))
            for c in payload.get("results", []) if c.get("country_code", "").upper() == code]


def country_profile(code):
    """A small simulated fleet distributed among real cities; not an inventory of real facilities."""
    code = code.upper()
    cities = cities_in_country(code)
    if len(cities) < 2:
        raise ValueError("This area has fewer than two catalogue cities. Choose a sample then use Data > Add locations, or enter a custom area.")
    # Prefer geographically distinct locations rather than suburbs of one city.
    from core.generator import haversine
    selected = []
    for c in cities:
        if not selected or all(haversine(c["lat"], c["lon"], x["lat"], x["lon"]) >= 30 for x in selected):
            selected.append(c)
        if len(selected) == 4:
            break
    if len(selected) < 2:
        selected = cities[:min(4, len(cities))]
    ids = _codes([c["name"] for c in selected])
    sites = [(i, c["name"], c["lat"], c["lon"], code, 1.4, 6.0) for i, c in zip(ids, selected)]
    demand = selected + [c for c in cities[:8] if c not in selected]
    regs = [(f"R{i+1:02d}", c["name"], c["lat"], c["lon"], 1.0) for i, c in enumerate(demand)]
    distances = [haversine(a[2], a[3], b[2], b[3]) for a in sites for b in sites]
    factor = min(3.0, max(1.0, max(distances, default=0) / 1000))
    return RegionProfile(f"world:{code}", country_names().get(code, code), sites, regs,
                         co2_grid=0.45, regulated_zones=code, latency_factor=factor,
                         note="Real city coordinates, simulated facilities, equal demand weights and illustrative prices/carbon factor.")
