"""Seeded synthetic dataset generator (Tunisian data centers, 24 governorates).

All numbers are stylised and meant to be edited: the app must load its data from
files (see data_loader.py); this generator only produces realistic sample files.
Demand is expressed directly in vCPU-equivalents.
"""
import math
import numpy as np
import pandas as pd

# dc_id, city, lat, lon, residency zone, PUE, solar capacity (kW)
DCS = [("TUN", "Tunis", 36.8065, 10.1815, "N", 1.35, 6.0),
       ("SOU", "Sousse", 35.8256, 10.6084, "N", 1.40, 7.0),
       ("SFX", "Sfax", 34.7406, 10.7603, "S", 1.45, 8.0),
       ("GAB", "Gabès", 33.8815, 10.0982, "S", 1.50, 8.0)]

# region_id, governorate, lat, lon, population weight (relative)
REGIONS = [("R01", "Tunis", 36.81, 10.18, 3.0), ("R02", "Ariana", 36.86, 10.19, 1.5),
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
           ("R23", "Médenine", 33.35, 10.50, 0.8), ("R24", "Tataouine", 32.93, 10.45, 0.3)]

# service_id, name, ram_gb/replica, replicas, critical, max_latency_ms, zones, base_demand(vCPU peak), profile, bw Gbps/vCPU
SERVICES = [("S01", "Web-Frontend", 8, 3, 1, 25, "N|S", 55, "diurnal", 0.004),
            ("S02", "API-Gateway", 8, 3, 1, 20, "N|S", 40, "diurnal", 0.004),
            ("S03", "Auth", 4, 2, 1, 20, "N|S", 12, "diurnal", 0.002),
            ("S04", "Banking-API", 16, 3, 1, 20, "N", 10, "diurnal", 0.002),
            ("S05", "Database", 32, 3, 1, 30, "N|S", 28, "diurnal", 0.004),
            ("S06", "Video-Streaming", 16, 3, 0, 40, "N|S", 85, "evening", 0.020),
            ("S07", "ML-Inference", 24, 2, 0, 60, "N|S", 40, "diurnal", 0.003),
            ("S08", "Backup", 8, 2, 0, 120, "N|S", 12, "night", 0.008),
            ("S09", "Analytics-Batch", 16, 2, 0, 200, "N|S", 35, "night", 0.003),
            ("S10", "Email", 8, 2, 0, 100, "N|S", 8, "diurnal", 0.002)]

CONFLICTS = [("S05", "S09"), ("S06", "S07"), ("S04", "S06")]


def haversine(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def _profile(kind, hour):
    day = 0.6 * math.exp(-((hour - 13) ** 2) / 18) + 0.9 * math.exp(-((hour - 21) ** 2) / 10)
    base = 0.45 + 0.55 * day / 0.9
    if kind == "evening":
        base = 0.35 + 0.65 * math.exp(-((hour - 21) ** 2) / 8)
    elif kind == "night":
        base = 0.35 + 0.65 * math.exp(-((hour - 3) ** 2) / 12) + 0.2 * math.exp(-((hour - 27) ** 2) / 12)
    return min(base, 1.0)


def generate(seed=7, size="small"):
    """size 'small' fits the restricted Gurobi license (12 periods of 2 h);
    'medium' uses 24 hourly periods and needs a full/academic license."""
    rng = np.random.default_rng(seed)
    n_per, dt = (12, 2.0) if size == "small" else (24, 1.0)

    dcs = pd.DataFrame(DCS, columns=["dc_id", "city", "lat", "lon", "zone", "pue", "solar_cap_kw"])

    servers = []
    for d in dcs.dc_id:
        for i in range(5):
            big = i < 2
            servers.append(dict(server_id=f"{d}-{i+1:02d}", dc_id=d,
                                cpu=64 if big else 32, ram_gb=256 if big else 128,
                                fixed_cost=38.0 if big else 22.0,
                                p_idle_kw=0.8 if big else 0.5, p_dyn_kw=0.018 if big else 0.020,
                                startup_cost=2.5 if big else 1.5, min_up_periods=1 if dt == 2.0 else 2,
                                initial_on=1))
    servers = pd.DataFrame(servers)
    peak_it = servers.assign(pw=lambda x: x.p_idle_kw + x.p_dyn_kw * x.cpu).groupby("dc_id").pw.sum()
    dcs["power_cap_kw"] = (0.85 * dcs.dc_id.map(peak_it)).round(2)

    services = pd.DataFrame(SERVICES, columns=["service_id", "name", "ram_gb", "replicas", "critical",
                                               "max_latency_ms", "allowed_zones", "base_demand",
                                               "profile", "bw_gbps_per_vcpu"])
    services["cpu"] = 2.0                                  # minimum reservation per replica
    services["min_active"] = np.where(services.critical == 1, 2, 1)
    services["penalty"] = np.where(services.critical == 1, 5.0, 2.0)   # cost per unserved vCPU-period
    services["licence_cost"] = np.round(services.ram_gb * 0.3, 2)

    conflicts = pd.DataFrame(CONFLICTS, columns=["service_a", "service_b"])
    regions = pd.DataFrame(REGIONS, columns=["region_id", "governorate", "lat", "lon", "weight"])
    share = regions.weight.values * rng.lognormal(0, 0.15, len(regions))
    share = share / share.sum()

    rows = []
    for _, s in services.iterrows():
        for ri, r in enumerate(regions.region_id):
            for t in range(n_per):
                hour = t * dt + dt / 2
                noise = rng.normal(1, 0.04)
                rows.append((s.service_id, r, t, round(s.base_demand * share[ri] * _profile(s.profile, hour) * noise, 4)))
    demand = pd.DataFrame(rows, columns=["service_id", "region_id", "period", "demand"])

    links = []
    for _, r in regions.iterrows():
        for _, d in dcs.iterrows():
            km = haversine(r.lat, r.lon, d.lat, d.lon)
            links.append((r.region_id, d.dc_id, round(3 + 0.04 * km, 2), round(rng.uniform(0.4, 1.2), 3)))
    links = pd.DataFrame(links, columns=["region_id", "dc_id", "latency_ms", "bandwidth_gbps"])

    en = []
    for t in range(n_per):
        h = (t * dt + dt / 2) % 24
        grid = 0.20 if (h < 7 or h >= 23) else (0.45 if 18 <= h < 22 else 0.30)
        solar = max(0.0, math.sin(math.pi * (h - 6) / 12)) if 6 <= h <= 18 else 0.0
        en.append((t, h, grid, round(grid + 0.05, 3), 0.9, round(solar, 3), 0.45))
    energy = pd.DataFrame(en, columns=["period", "hour", "grid_price", "green_price", "diesel_price",
                                       "solar_profile", "co2_grid"])
    meta = pd.DataFrame([dict(periods=n_per, hours_per_period=dt, seed=seed, size=size)])
    return dict(datacenters=dcs, servers=servers, services=services, conflicts=conflicts,
                regions=regions, demand=demand, links=links, energy=energy, meta=meta)
