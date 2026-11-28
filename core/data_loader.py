"""Dynamic data loading (CSV folder, Excel workbook, JSON) with validation."""
import json
import os
import pandas as pd

TABLES = ["datacenters", "servers", "services", "conflicts", "regions", "demand", "links", "energy", "meta"]
REQUIRED = {
    "datacenters": ["dc_id", "city", "lat", "lon", "zone", "pue", "solar_cap_kw", "power_cap_kw"],
    "servers": ["server_id", "dc_id", "cpu", "ram_gb", "fixed_cost", "p_idle_kw", "p_dyn_kw",
                "startup_cost", "min_up_periods", "initial_on"],
    "services": ["service_id", "name", "cpu", "ram_gb", "replicas", "critical", "min_active", "penalty",
                 "max_latency_ms", "allowed_zones", "base_demand", "profile", "bw_gbps_per_vcpu",
                 "licence_cost"],
    "conflicts": ["service_a", "service_b"],
    "regions": ["region_id", "governorate", "lat", "lon"],
    "demand": ["service_id", "region_id", "period", "demand"],
    "links": ["region_id", "dc_id", "latency_ms", "bandwidth_gbps"],
    "energy": ["period", "grid_price", "green_price", "diesel_price", "solar_profile", "co2_grid"],
    "meta": ["periods", "hours_per_period"],
}


def save_dir(data, path):
    os.makedirs(path, exist_ok=True)
    for k, df in data.items():
        df.to_csv(os.path.join(path, f"{k}.csv"), index=False)


def load_dir(path):
    return {k: pd.read_csv(os.path.join(path, f"{k}.csv")) for k in TABLES
            if os.path.exists(os.path.join(path, f"{k}.csv"))}


def load_excel(path):
    """One sheet per table, sheet name = table name."""
    sheets = pd.read_excel(path, sheet_name=None)
    return {k: v for k, v in sheets.items() if k in TABLES}


def load_json(path):
    """JSON object {table_name: [records...]}."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    return {k: pd.DataFrame(v) for k, v in raw.items() if k in TABLES}


def validate(data):
    """Return a list of human-readable problems (empty list = OK). Shown in the UI."""
    errs = []
    for t, cols in REQUIRED.items():
        if t not in data:
            if t != "conflicts":
                errs.append(f"Missing table: {t}")
            continue
        miss = [c for c in cols if c not in data[t].columns]
        if miss:
            errs.append(f"Table {t}: missing columns {miss}")
    if errs:
        return errs
    dcs, srv, svc = set(data["datacenters"].dc_id), data["servers"], data["services"]
    if not set(srv.dc_id) <= dcs:
        errs.append("servers.dc_id refers to an unknown data center")
    if srv.server_id.duplicated().any():
        errs.append("servers.server_id must be unique")
    if not set(data["demand"].service_id) <= set(svc.service_id):
        errs.append("demand.service_id refers to an unknown service")
    if not set(data["demand"].region_id) <= set(data["regions"].region_id):
        errs.append("demand.region_id refers to an unknown region")
    if (data["demand"].demand < 0).any():
        errs.append("demand must be non-negative")
    if "conflicts" in data and len(data["conflicts"]):
        c = data["conflicts"]
        if not (set(c.service_a) | set(c.service_b)) <= set(svc.service_id):
            errs.append("conflicts refers to an unknown service")
    n = int(data["meta"].periods.iloc[0])
    if set(data["demand"].period) != set(range(n)) or set(data["energy"].period) != set(range(n)):
        errs.append(f"demand/energy periods must be exactly 0..{n-1}")
    pairs = set(zip(data["links"].region_id, data["links"].dc_id))
    need = {(r, d) for r in data["regions"].region_id for d in dcs}
    if not need <= pairs:
        errs.append("links must cover every (region, data center) pair")
    return errs
