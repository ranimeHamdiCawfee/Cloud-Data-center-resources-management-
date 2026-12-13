"""Seeded synthetic dataset generator for ANY country or area (see core/regions.py for the profiles).

All numbers are stylised and meant to be edited: the app must load its data from
files (see data_loader.py); this generator only produces realistic sample files.
Demand is expressed directly in vCPU-equivalents.
"""
import math
import numpy as np
import pandas as pd

# service_id, name, ram_gb/replica, replicas, critical, max_latency_ms, regulated?, base_demand(vCPU peak), profile, bw Gbps/vCPU
# "regulated" services (data residency) are limited to the profile's regulated zones when residency="preset";
# every other service, and every service when residency="none", has no zone restriction ("*").
SERVICES = [("S01", "Web-Frontend", 8, 3, 1, 25, 0, 55, "diurnal", 0.004),
            ("S02", "API-Gateway", 8, 3, 1, 20, 0, 40, "diurnal", 0.004),
            ("S03", "Auth", 4, 2, 1, 20, 0, 12, "diurnal", 0.002),
            ("S04", "Banking-API", 16, 3, 1, 20, 1, 10, "diurnal", 0.002),
            ("S05", "Database", 32, 3, 1, 30, 0, 28, "diurnal", 0.004),
            ("S06", "Video-Streaming", 16, 3, 0, 40, 0, 85, "evening", 0.020),
            ("S07", "ML-Inference", 24, 2, 0, 60, 0, 40, "diurnal", 0.003),
            ("S08", "Backup", 8, 2, 0, 120, 0, 12, "night", 0.008),
            ("S09", "Analytics-Batch", 16, 2, 0, 200, 0, 35, "night", 0.003),
            ("S10", "Email", 8, 2, 0, 100, 0, 8, "diurnal", 0.002)]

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


def generate(seed=7, size="small", region=None, residency="preset", profile=None):
    """Build a complete dataset (dict of tables) for one region profile.

    region     key of a profile of core.regions.CATALOG (default: Tunisia, the original sample)
    profile    a RegionProfile (e.g. from regions.custom_profile); overrides `region`
    residency  "preset": regulated services (Banking-API) stay in the profile's regulated zones;
               "none":   no residency restriction at all (allowed_zones = "*")
    size       'small' fits the restricted Gurobi license (12 periods of 2 h);
               'medium' uses 24 hourly periods and needs a full/academic license.
    Note: prices and the solar profile follow one local clock for the whole dataset.
    """
    from core.regions import DEFAULT, get_profile
    if residency not in ("preset", "none"):
        raise ValueError("residency must be 'preset' or 'none'")
    prof = profile if profile is not None else get_profile(region or DEFAULT)
    rng = np.random.default_rng(seed)
    n_per, dt = (12, 2.0) if size == "small" else (24, 1.0)

    dcs = pd.DataFrame(prof.dcs, columns=["dc_id", "city", "lat", "lon", "zone", "pue", "solar_cap_kw"])

    per_dc = prof.servers_per_dc or max(5, math.ceil(20 / len(dcs)))     # keep the total fleet comparable
    servers = []
    for d in dcs.dc_id:
        for i in range(per_dc):
            big = i < max(2, per_dc * 2 // 5)
            servers.append(dict(server_id=f"{d}-{i+1:02d}", dc_id=d,
                                cpu=64 if big else 32, ram_gb=256 if big else 128,
                                fixed_cost=38.0 if big else 22.0,
                                p_idle_kw=0.8 if big else 0.5, p_dyn_kw=0.018 if big else 0.020,
                                startup_cost=2.5 if big else 1.5, min_up_periods=1 if dt == 2.0 else 2,
                                initial_on=1))
    servers = pd.DataFrame(servers)
    peak_it = servers.assign(pw=lambda x: x.p_idle_kw + x.p_dyn_kw * x.cpu).groupby("dc_id").pw.sum()
    dcs["power_cap_kw"] = (0.85 * dcs.dc_id.map(peak_it)).round(2)

    services = pd.DataFrame([s[:6] + ("*",) + s[7:] for s in SERVICES],
                            columns=["service_id", "name", "ram_gb", "replicas", "critical",
                                     "max_latency_ms", "allowed_zones", "base_demand",
                                     "profile", "bw_gbps_per_vcpu"])
    if residency == "preset" and prof.regulated_zones:
        regulated = [bool(s[6]) for s in SERVICES]
        services.loc[regulated, "allowed_zones"] = prof.regulated_zones
    services["max_latency_ms"] = (services.max_latency_ms * prof.latency_factor).round(1)   # area-size adjustment
    services["cpu"] = 2.0                                  # minimum reservation per replica
    services["min_active"] = np.where(services.critical == 1, 2, 1)
    services["penalty"] = np.where(services.critical == 1, 5.0, 2.0)   # cost per unserved vCPU-period
    services["licence_cost"] = np.round(services.ram_gb * 0.3, 2)

    conflicts = pd.DataFrame(CONFLICTS, columns=["service_a", "service_b"])
    regions = pd.DataFrame(prof.regions, columns=["region_id", "region_name", "lat", "lon", "weight"])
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
        en.append((t, h, grid, round(grid + 0.05, 3), 0.9, round(solar, 3), prof.co2_grid))
    energy = pd.DataFrame(en, columns=["period", "hour", "grid_price", "green_price", "diesel_price",
                                       "solar_profile", "co2_grid"])
    meta = pd.DataFrame([dict(periods=n_per, hours_per_period=dt, seed=seed, size=size,
                              region=prof.key, region_label=prof.label, residency=residency, currency="CU")])
    return dict(datacenters=dcs, servers=servers, services=services, conflicts=conflicts,
                regions=regions, demand=demand, links=links, energy=energy, meta=meta)
