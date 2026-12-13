"""Catalog of region profiles: where the data centers are and where the users are.

A profile is everything the generator needs to build a dataset for ANY country or area:
  - data center sites (with a residency zone, usually the country code),
  - demand regions (cities, provinces, states... with a relative weight, i.e. the expected share of
    the client's traffic, NOT the population),
  - the carbon intensity of the local grid,
  - the zones where regulated services (e.g. Banking-API) must stay when the "preset" residency rule is chosen.

All numbers are stylised starting points. Replace them with the client's real sites and traffic
(Data page > edit the tables, or build a custom area).
"""
from dataclasses import dataclass, field


@dataclass
class RegionProfile:
    key: str
    label: str
    dcs: list                      # (dc_id, city, lat, lon, zone, pue, solar_cap_kw)
    regions: list                  # (region_id, name, lat, lon, weight)
    co2_grid: float = 0.45         # kg CO2 per kWh of the local grid (indicative)
    regulated_zones: str = ""      # zones allowed for regulated services under the "preset" rule ("" = none)
    note: str = ""
    servers_per_dc: int = 0        # 0 = automatic (keeps ~20 servers in total)
    latency_factor: float = 1.0    # scales every service's latency limit: bigger areas need looser limits

    @property
    def zones(self):
        return sorted({d[4] for d in self.dcs})


def _regions(rows):
    return [(f"R{i + 1:02d}", n, la, lo, w) for i, (n, la, lo, w) in enumerate(rows)]


TUNISIA = RegionProfile(
    key="tunisia", label="Tunisia (24 governorates)", co2_grid=0.45, regulated_zones="TN",
    note="Original sample: 4 data centers, 24 governorates. One country, so one residency zone.",
    dcs=[("TUN", "Tunis", 36.8065, 10.1815, "TN", 1.35, 6.0), ("SOU", "Sousse", 35.8256, 10.6084, "TN", 1.40, 7.0),
         ("SFX", "Sfax", 34.7406, 10.7603, "TN", 1.45, 8.0), ("GAB", "Gabès", 33.8815, 10.0982, "TN", 1.50, 8.0)],
    regions=[("R01", "Tunis", 36.81, 10.18, 3.0), ("R02", "Ariana", 36.86, 10.19, 1.5),
             ("R03", "Ben Arous", 36.75, 10.23, 1.5), ("R04", "Manouba", 36.81, 10.10, 0.8),
             ("R05", "Nabeul", 36.45, 10.74, 1.2), ("R06", "Zaghouan", 36.40, 10.14, 0.4),
             ("R07", "Bizerte", 37.27, 9.87, 1.0), ("R08", "Béja", 36.73, 9.18, 0.6),
             ("R09", "Jendouba", 36.50, 8.78, 0.6), ("R10", "Le Kef", 36.17, 8.71, 0.5),
             ("R11", "Siliana", 36.08, 9.37, 0.4), ("R12", "Kairouan", 35.68, 10.10, 1.0),
             ("R13", "Kasserine", 35.17, 8.84, 0.8), ("R14", "Sidi Bouzid", 35.04, 9.49, 0.8),
             ("R15", "Sousse", 35.83, 10.64, 2.0), ("R16", "Monastir", 35.78, 10.83, 1.2),
             ("R17", "Mahdia", 35.50, 11.06, 0.7), ("R18", "Sfax", 34.74, 10.76, 2.5),
             ("R19", "Gafsa", 34.43, 8.78, 0.7), ("R20", "Tozeur", 33.92, 8.13, 0.3),
             ("R21", "Kébili", 33.70, 8.97, 0.3), ("R22", "Gabès", 33.88, 10.10, 0.8),
             ("R23", "Médenine", 33.35, 10.50, 0.8), ("R24", "Tataouine", 32.93, 10.45, 0.3)])

FRANCE = RegionProfile(
    key="france", label="France (13 regions)", co2_grid=0.06, regulated_zones="FR",
    note="Low-carbon nuclear grid: a very different energy and CO2 picture from the other profiles.",
    dcs=[("PAR", "Paris", 48.8566, 2.3522, "FR", 1.30, 5.0), ("LYS", "Lyon", 45.7640, 4.8357, "FR", 1.35, 6.0),
         ("MRS", "Marseille", 43.2965, 5.3698, "FR", 1.40, 8.0), ("BOD", "Bordeaux", 44.8378, -0.5792, "FR", 1.35, 7.0)],
    regions=_regions([("Île-de-France", 48.86, 2.35, 5.0), ("Hauts-de-France", 50.63, 3.06, 1.8),
                      ("Normandie", 49.44, 1.10, 1.0), ("Bretagne", 48.11, -1.68, 1.2),
                      ("Pays de la Loire", 47.22, -1.55, 1.3), ("Centre-Val de Loire", 47.90, 1.91, 0.8),
                      ("Grand Est", 48.58, 7.75, 1.6), ("Bourgogne-Franche-Comté", 47.32, 5.04, 0.8),
                      ("Nouvelle-Aquitaine", 44.84, -0.58, 1.7), ("Auvergne-Rhône-Alpes", 45.76, 4.84, 2.4),
                      ("Occitanie", 43.60, 1.44, 1.6), ("Provence-Alpes-Côte d'Azur", 43.30, 5.37, 1.7),
                      ("Corse", 41.93, 8.74, 0.1)]))

GERMANY = RegionProfile(
    key="germany", label="Germany (12 states)", co2_grid=0.35, regulated_zones="DE",
    note="Large country with a strong Frankfurt hub.",
    dcs=[("FRA", "Frankfurt", 50.1109, 8.6821, "DE", 1.30, 4.0), ("BER", "Berlin", 52.5200, 13.4050, "DE", 1.35, 5.0),
         ("MUC", "Munich", 48.1351, 11.5820, "DE", 1.35, 6.0), ("HAM", "Hamburg", 53.5511, 9.9937, "DE", 1.30, 4.0)],
    regions=_regions([("Nordrhein-Westfalen", 51.23, 6.78, 4.0), ("Bayern", 48.14, 11.58, 3.0),
                      ("Baden-Württemberg", 48.78, 9.18, 2.6), ("Niedersachsen", 52.37, 9.73, 1.8),
                      ("Hessen", 50.11, 8.68, 2.0), ("Sachsen", 51.05, 13.74, 1.1),
                      ("Rheinland-Pfalz", 50.00, 8.27, 1.0), ("Berlin", 52.52, 13.40, 1.6),
                      ("Schleswig-Holstein", 54.32, 10.14, 0.8), ("Brandenburg", 52.40, 13.07, 0.8),
                      ("Hamburg", 53.55, 9.99, 1.0), ("Sachsen-Anhalt", 52.13, 11.63, 0.6)]))

MOROCCO = RegionProfile(
    key="morocco", label="Morocco (12 regions)", co2_grid=0.65, regulated_zones="MA",
    note="High solar potential and a carbon-intensive grid.",
    dcs=[("CAS", "Casablanca", 33.5731, -7.5898, "MA", 1.40, 9.0), ("RAB", "Rabat", 34.0209, -6.8416, "MA", 1.40, 9.0),
         ("MAR", "Marrakech", 31.6295, -7.9811, "MA", 1.50, 12.0), ("TNG", "Tangier", 35.7595, -5.8340, "MA", 1.40, 8.0)],
    regions=_regions([("Casablanca-Settat", 33.57, -7.59, 4.0), ("Rabat-Salé-Kénitra", 34.02, -6.84, 2.6),
                      ("Tanger-Tétouan-Al Hoceïma", 35.76, -5.83, 1.8), ("Fès-Meknès", 34.03, -5.00, 1.8),
                      ("Marrakech-Safi", 31.63, -7.98, 2.0), ("Oriental", 34.68, -1.91, 1.0),
                      ("Souss-Massa", 30.43, -9.60, 1.3), ("Béni Mellal-Khénifra", 32.34, -6.35, 1.0),
                      ("Drâa-Tafilalet", 31.93, -4.43, 0.6), ("Guelmim-Oued Noun", 28.99, -10.06, 0.3),
                      ("Laâyoune-Sakia El Hamra", 27.15, -13.20, 0.3), ("Dakhla-Oued Ed-Dahab", 23.68, -15.96, 0.1)]))

USA = RegionProfile(
    key="usa", label="United States (8 areas)", co2_grid=0.37, regulated_zones="US", latency_factor=3.0,
    note="Continental scale: distances are large, so the latency limits of the services are 3x looser.",
    dcs=[("NYC", "New York", 40.7128, -74.0060, "US", 1.35, 4.0), ("CHI", "Chicago", 41.8781, -87.6298, "US", 1.30, 5.0),
         ("DAL", "Dallas", 32.7767, -96.7970, "US", 1.40, 9.0), ("SJC", "San Jose", 37.3382, -121.8863, "US", 1.25, 8.0)],
    regions=_regions([("Northeast", 40.71, -74.01, 4.0), ("Southeast", 33.75, -84.39, 3.0),
                      ("Midwest", 41.88, -87.63, 2.8), ("Texas", 30.27, -97.74, 2.4),
                      ("Mountain West", 39.74, -104.99, 1.2), ("California", 34.05, -118.24, 3.4),
                      ("Pacific Northwest", 47.61, -122.33, 1.4), ("Florida", 25.76, -80.19, 1.6)]))

EUROPE = RegionProfile(
    key="europe", label="Europe (multi-country)", co2_grid=0.25, regulated_zones="FR|DE", latency_factor=2.0,
    note="Four countries, one residency zone per country. Banking-API is restricted to FR and DE "
         "under the preset rule: a ready-made multi-country residency example.",
    dcs=[("PAR", "Paris", 48.8566, 2.3522, "FR", 1.30, 5.0), ("FRA", "Frankfurt", 50.1109, 8.6821, "DE", 1.30, 4.0),
         ("MAD", "Madrid", 40.4168, -3.7038, "ES", 1.40, 10.0), ("MIL", "Milan", 45.4642, 9.1900, "IT", 1.35, 7.0)],
    regions=_regions([("Paris", 48.86, 2.35, 3.0), ("Lyon", 45.76, 4.84, 1.2), ("Marseille", 43.30, 5.37, 1.0),
                      ("Berlin", 52.52, 13.40, 2.2), ("Munich", 48.14, 11.58, 1.6), ("Hamburg", 53.55, 9.99, 1.2),
                      ("Madrid", 40.42, -3.70, 2.2), ("Barcelona", 41.39, 2.17, 1.6), ("Valencia", 39.47, -0.38, 0.8),
                      ("Milan", 45.46, 9.19, 1.8), ("Rome", 41.90, 12.50, 1.6), ("Naples", 40.85, 14.27, 0.9),
                      ("Amsterdam", 52.37, 4.90, 1.3), ("Brussels", 50.85, 4.35, 0.9), ("Vienna", 48.21, 16.37, 0.9),
                      ("Warsaw", 52.23, 21.01, 1.1)]))

CATALOG = {p.key: p for p in [TUNISIA, FRANCE, GERMANY, MOROCCO, USA, EUROPE]}
DEFAULT = "tunisia"
CUSTOM = "custom"


def get_profile(key):
    if key not in CATALOG:
        raise KeyError(f"Unknown region profile '{key}'. Available: {', '.join(CATALOG)}")
    return CATALOG[key]


def labels():
    """{key: label} for a selector."""
    return {k: p.label for k, p in CATALOG.items()}


def _codes(names, size=3):
    out, seen = [], set()
    for n in names:
        base = "".join(c for c in str(n).upper() if c.isalnum())[:size] or "DC"
        code, i = base, 2
        while code in seen:
            code, i = f"{base}{i}", i + 1
        seen.add(code)
        out.append(code)
    return out


def custom_profile(sites, demand_regions, name="Custom area", co2_grid=0.45, regulated_zones=""):
    """Build a profile from two plain tables (what the user edits in the app).

    sites:           columns city, lat, lon, zone (optional), pue (optional), solar_cap_kw (optional)
    demand_regions:  columns name, lat, lon, weight (optional)
    Raises ValueError with a readable message if the tables are unusable.
    """
    import pandas as pd
    s = pd.DataFrame(sites).dropna(how="all").reset_index(drop=True)
    r = pd.DataFrame(demand_regions).dropna(how="all").reset_index(drop=True)
    if s.empty:
        raise ValueError("Add at least one data center site (city, lat, lon).")
    if len(s) < 2:
        raise ValueError("Add at least 2 data centers: critical services are replicated in 2 different sites "
                         "(geo-redundancy). With a single site, mark those services as non-critical on the Data page.")
    if r.empty:
        raise ValueError("Add at least one demand region (name, lat, lon).")
    for df, what, name_col in ((s, "site", "city"), (r, "region", "name")):
        if df[name_col].isna().any() or df[name_col].astype(str).str.strip().eq("").any():
            raise ValueError(f"Every {what} needs a name.")
        for c in ("lat", "lon"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        if df[["lat", "lon"]].isna().any().any():
            raise ValueError(f"Every {what} needs a numeric latitude and longitude.")
        if not df.lat.between(-90, 90).all() or not df.lon.between(-180, 180).all():
            raise ValueError(f"A {what} has coordinates out of range (lat -90..90, lon -180..180).")
    ids = _codes(s.city)
    dcs = []
    for i, row in s.iterrows():
        zone = str(row.get("zone", "")).strip() if pd.notna(row.get("zone")) else "ZONE1"
        zone = zone or "ZONE1"
        pue = float(row["pue"]) if pd.notna(row.get("pue")) else 1.4
        sol = float(row["solar_cap_kw"]) if pd.notna(row.get("solar_cap_kw")) else 6.0
        dcs.append((ids[i], str(row.city), float(row.lat), float(row.lon), zone, max(pue, 1.0), max(sol, 0.0)))
    w = pd.to_numeric(r.get("weight", 1.0), errors="coerce").fillna(1.0).clip(lower=0.01) \
        if "weight" in r else pd.Series(1.0, index=r.index)
    regions = [(f"R{i + 1:02d}", str(row["name"]), float(row.lat), float(row.lon), float(w[i]))
               for i, row in r.iterrows()]
    # the latency limits grow with the size of the area (1x up to ~1000 km, 3x beyond ~3000 km)
    span = max(max(abs(a[2] - b[2]), abs(a[3] - b[3])) for a in dcs for b in dcs) * 111      # rough km
    factor = round(min(3.0, max(1.0, span / 1000.0)), 1)
    return RegionProfile(key=CUSTOM, label=name or "Custom area", dcs=dcs, regions=regions, co2_grid=co2_grid,
                         regulated_zones=regulated_zones.strip(), latency_factor=factor)
