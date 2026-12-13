"""Dynamic data loading (CSV folder, Excel workbook, JSON) with validation. Owner: Person 4.

Backward compatible: save_dir, load_dir, load_excel, load_json and validate keep
their names and behaviour. New: load_any, load_files (Streamlit uploads),
save_excel, save_json and diagnose (errors AND warnings).
"""
import json
import os
import pandas as pd

from core.zones import is_unrestricted, parse_zones, zone_allowed

TABLES = ["datacenters", "servers", "services", "conflicts", "regions", "demand", "links", "energy", "meta"]
OPTIONAL = {"conflicts"}
REQUIRED = {
    "datacenters": ["dc_id", "city", "lat", "lon", "zone", "pue", "solar_cap_kw", "power_cap_kw"],
    "servers": ["server_id", "dc_id", "cpu", "ram_gb", "fixed_cost", "p_idle_kw", "p_dyn_kw",
                "startup_cost", "min_up_periods", "initial_on"],
    "services": ["service_id", "name", "cpu", "ram_gb", "replicas", "critical", "min_active", "penalty",
                 "max_latency_ms", "allowed_zones", "base_demand", "profile", "bw_gbps_per_vcpu",
                 "licence_cost"],
    "conflicts": ["service_a", "service_b"],
    "regions": ["region_id", "region_name", "lat", "lon"],     # "weight" (share of traffic) is optional
    "demand": ["service_id", "region_id", "period", "demand"],
    "links": ["region_id", "dc_id", "latency_ms", "bandwidth_gbps"],
    "energy": ["period", "grid_price", "green_price", "diesel_price", "solar_profile", "co2_grid"],
    "meta": ["periods", "hours_per_period"],
}
NUMERIC = {
    "datacenters": ["lat", "lon", "pue", "solar_cap_kw", "power_cap_kw"],
    "servers": ["cpu", "ram_gb", "fixed_cost", "p_idle_kw", "p_dyn_kw", "startup_cost",
                "min_up_periods", "initial_on"],
    "services": ["cpu", "ram_gb", "replicas", "critical", "min_active", "penalty", "max_latency_ms",
                 "base_demand", "bw_gbps_per_vcpu", "licence_cost"],
    "regions": ["lat", "lon"],
    "demand": ["period", "demand"],
    "links": ["latency_ms", "bandwidth_gbps"],
    "energy": ["period", "grid_price", "green_price", "diesel_price", "solar_profile", "co2_grid"],
    "meta": ["periods", "hours_per_period"],
}
NON_NEGATIVE = {
    "datacenters": ["solar_cap_kw", "power_cap_kw"],
    "servers": ["cpu", "ram_gb", "fixed_cost", "p_idle_kw", "p_dyn_kw", "startup_cost"],
    "services": ["cpu", "ram_gb", "penalty", "max_latency_ms", "base_demand", "bw_gbps_per_vcpu",
                 "licence_cost"],
    "demand": ["demand"],
    "links": ["latency_ms", "bandwidth_gbps"],
    "energy": ["grid_price", "green_price", "diesel_price", "co2_grid"],
}
UNIQUE = {
    "datacenters": ["dc_id"], "servers": ["server_id"], "services": ["service_id"],
    "regions": ["region_id"], "demand": ["service_id", "region_id", "period"],
    "links": ["region_id", "dc_id"], "energy": ["period"],
}
GUROBI_WARN_VARS = 1500   # rough M2 lower bound (u and v) before we warn about the restricted license


# --------------------------------------------------------------------------- legacy names
LEGACY_COLUMNS = {"regions": {"governorate": "region_name"}}     # old datasets built for Tunisia only


def normalize(data):
    """Rename legacy column names (e.g. regions.governorate -> region_name). Returns a new dict."""
    out = dict(data)
    for t, ren in LEGACY_COLUMNS.items():
        if t in out:
            cols = {o: n for o, n in ren.items() if o in out[t].columns and n not in out[t].columns}
            if cols:
                out[t] = out[t].rename(columns=cols)
    return out


# --------------------------------------------------------------------------- saving
def save_dir(data, path):
    os.makedirs(path, exist_ok=True)
    for k, df in data.items():
        df.to_csv(os.path.join(path, f"{k}.csv"), index=False)


def save_excel(data, path):
    """One sheet per table, sheet name = table name."""
    d = os.path.dirname(str(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with pd.ExcelWriter(path) as w:
        for k, df in data.items():
            df.to_excel(w, sheet_name=k, index=False)


def save_json(data, path):
    """JSON object {table_name: [records...]}."""
    d = os.path.dirname(str(path))
    if d:
        os.makedirs(d, exist_ok=True)
    raw = {k: json.loads(df.to_json(orient="records")) for k, df in data.items()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------------- loading
def load_dir(path):
    return normalize({k: pd.read_csv(os.path.join(path, f"{k}.csv")) for k in TABLES
                      if os.path.exists(os.path.join(path, f"{k}.csv"))})


def _from_sheets(sheets):
    return normalize({k: v for k, v in sheets.items() if k in TABLES})


def _from_raw(raw):
    if not isinstance(raw, dict):
        raise ValueError("JSON must be an object like {\"servers\": [...], \"demand\": [...]}")
    return normalize({k: pd.DataFrame(v) for k, v in raw.items() if k in TABLES})


def load_excel(path):
    """One sheet per table, sheet name = table name."""
    return _from_sheets(pd.read_excel(path, sheet_name=None))


def load_json(path):
    """JSON object {table_name: [records...]}."""
    with open(path, encoding="utf-8") as f:
        return _from_raw(json.load(f))


def load_any(path):
    """Load a folder of CSVs, an .xlsx workbook or a .json file. Raises ValueError with a clear message."""
    path = str(path)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Path not found: {path}")
    ext = os.path.splitext(path)[1].lower()
    try:
        if os.path.isdir(path):
            data = load_dir(path)
        elif ext in (".xlsx", ".xls"):
            data = load_excel(path)
        elif ext == ".json":
            data = load_json(path)
        else:
            raise ValueError(f"Unsupported file type '{ext}'. Use a CSV folder, .xlsx or .json.")
    except ValueError:
        raise
    except Exception as e:  # unreadable / corrupted file
        raise ValueError(f"Could not read {os.path.basename(path)}: {e}") from e
    if not data:
        raise ValueError(f"No known tables found. Expected: {', '.join(TABLES)}")
    return data


def load_files(files):
    """Load Streamlit uploads (objects with .name and file-like access).

    Accepts several CSVs named <table>.csv, or one .xlsx (sheet per table), or one .json.
    Returns (data, ignored_file_names). Raises ValueError on unreadable input.
    """
    data, ignored = {}, []
    for f in files:
        stem, ext = os.path.splitext(f.name.lower())
        try:
            if ext == ".csv":
                if stem in TABLES:
                    data[stem] = pd.read_csv(f)
                else:
                    ignored.append(f.name)
            elif ext in (".xlsx", ".xls"):
                data.update(_from_sheets(pd.read_excel(f, sheet_name=None)))
            elif ext == ".json":
                data.update(_from_raw(json.load(f)))
            else:
                ignored.append(f.name)
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"Could not read {f.name}: {e}") from e
    if not data:
        raise ValueError(f"No known tables found. CSV files must be named like: "
                         f"{', '.join(t + '.csv' for t in TABLES)}")
    return normalize(data), ignored


# --------------------------------------------------------------------------- validation
def diagnose(data, rho=0.85):
    """Return (errors, warnings), two lists of readable messages. Shown in the UI."""
    errs, warns = [], []
    data = normalize(data)

    # 1. structure
    for t, cols in REQUIRED.items():
        if t not in data:
            if t not in OPTIONAL:
                errs.append(f"Missing table: {t}")
            continue
        miss = [c for c in cols if c not in data[t].columns]
        if miss:
            errs.append(f"Table {t}: missing columns {miss}")
    if errs:
        return errs, warns
    data = {k: v.copy() for k, v in data.items()}   # never modify the caller's data
    for t in REQUIRED:
        if t in data and t not in OPTIONAL and len(data[t]) == 0:
            errs.append(f"Table {t} is empty")
    if errs:
        return errs, warns

    # 2. types and empty cells
    for t, cols in NUMERIC.items():
        for c in cols:
            conv = pd.to_numeric(data[t][c], errors="coerce")
            bad = conv.isna() & data[t][c].notna()
            if bad.any():
                row = int(bad.idxmax()) + 2
                errs.append(f"Table {t}, column {c}: {int(bad.sum())} non-numeric value(s) (first at row {row})")
            else:
                data[t][c] = conv
    for t, cols in REQUIRED.items():
        if t in data:
            for c in cols:
                n = int(data[t][c].isna().sum())
                if n:
                    errs.append(f"Table {t}, column {c}: {n} empty value(s)")
    if errs:
        return errs, warns

    # 3. value ranges
    def chk(t, mask, msg):
        n = int(mask.sum())
        if n:
            errs.append(f"Table {t}: {msg} ({n} row(s))")

    for t, cols in NON_NEGATIVE.items():
        for c in cols:
            chk(t, data[t][c] < 0, f"{c} must be >= 0")
    srv, svc, dcs = data["servers"], data["services"], data["datacenters"]
    chk("datacenters", dcs.pue < 1, "pue must be >= 1")
    for table in ("datacenters", "regions"):
        chk(table, ~data[table].lat.between(-90, 90), "latitude must be between -90 and 90")
        chk(table, ~data[table].lon.between(-180, 180), "longitude must be between -180 and 180")
    chk("energy", (data["energy"].solar_profile < 0) | (data["energy"].solar_profile > 1),
        "solar_profile must be between 0 and 1")
    chk("servers", ~srv.initial_on.isin([0, 1]), "initial_on must be 0 or 1")
    chk("servers", srv.cpu <= 0, "cpu must be > 0")
    chk("servers", srv.min_up_periods < 1, "min_up_periods must be >= 1")
    chk("services", ~svc.critical.isin([0, 1]), "critical must be 0 or 1")
    chk("services", svc.replicas < 1, "replicas must be >= 1")
    chk("services", svc.min_active > svc.replicas, "min_active cannot exceed replicas")
    chk("meta", data["meta"].periods < 1, "periods must be >= 1")
    chk("meta", data["meta"].hours_per_period <= 0, "hours_per_period must be > 0")

    # 4. unique ids / keys
    for t, keys in UNIQUE.items():
        if data[t].duplicated(subset=keys).any():
            errs.append(f"Table {t}: duplicate key {'+'.join(keys)} (must be unique)")

    # 5. cross-table links
    if not set(srv.dc_id) <= set(dcs.dc_id):
        errs.append("servers.dc_id refers to an unknown data center")
    if not set(data["demand"].service_id) <= set(svc.service_id):
        errs.append("demand.service_id refers to an unknown service")
    if not set(data["demand"].region_id) <= set(data["regions"].region_id):
        errs.append("demand.region_id refers to an unknown region")
    if not set(data["links"].dc_id) <= set(dcs.dc_id):
        errs.append("links.dc_id refers to an unknown data center")
    if not set(data["links"].region_id) <= set(data["regions"].region_id):
        errs.append("links.region_id refers to an unknown region")
    if "conflicts" in data and len(data["conflicts"]):
        c = data["conflicts"]
        if not (set(c.service_a) | set(c.service_b)) <= set(svc.service_id):
            errs.append("conflicts refers to an unknown service")
        if (c.service_a == c.service_b).any():
            errs.append("conflicts: a service cannot conflict with itself")
    if errs:
        return errs, warns

    # 6. periods and coverage
    n = int(data["meta"].periods.iloc[0])
    if set(data["demand"].period) != set(range(n)) or set(data["energy"].period) != set(range(n)):
        errs.append(f"demand/energy periods must be exactly 0..{n-1}")
    pairs = set(zip(data["links"].region_id, data["links"].dc_id))
    need = {(r, d) for r in data["regions"].region_id for d in dcs.dc_id}
    cut_off = sorted(set(data["regions"].region_id) - {r for r, _ in pairs})
    if cut_off:
        errs.append(f"links: region(s) {cut_off} have no link to any data center")

    # 7. placement feasibility (residency zones, replicas, geo-redundancy)
    dc_zone = dict(zip(dcs.dc_id, dcs.zone))
    zones = set(dc_zone.values())
    for _, s in svc.iterrows():
        allowed = parse_zones(s.allowed_zones)
        unknown = {z for z in allowed - zones if z.lower() not in ("*", "any", "all")}
        if unknown and not is_unrestricted(s.allowed_zones):
            errs.append(f"Service {s.service_id}: allowed_zones {sorted(unknown)} match no data center zone "
                        f"(zones in use: {sorted(zones)}; use * for no restriction)")
        ok_dcs = {d for d, z in dc_zone.items() if zone_allowed(s.allowed_zones, z)}
        ok_srv = int(srv.dc_id.isin(ok_dcs).sum())
        ok_dc = len(ok_dcs)
        if ok_srv < s.replicas:
            errs.append(f"Service {s.service_id}: needs {int(s.replicas)} replicas but only {ok_srv} "
                        f"server(s) are in its allowed zones")
        if s.critical == 1 and s.replicas >= 2 and ok_dc < 2:
            errs.append(f"Service {s.service_id}: critical service needs 2 data centers "
                        f"(geo-redundancy) but its allowed zones contain {ok_dc}")
    if errs:
        return errs, warns

    # 8. warnings (data is usable but may cause trouble)
    peak = data["demand"].groupby("period").demand.sum().max()
    usable = rho * srv.cpu.sum()
    if peak > usable:
        warns.append(f"Peak demand ({peak:.0f} vCPU) exceeds usable capacity ({usable:.0f} vCPU at {100 * rho:.0f} % "
                     f"utilization): expect unserved demand.")
    if need - pairs:
        warns.append(f"Incomplete network: {len(need - pairs)} (region, data center) pair(s) have no link; "
                     f"no traffic can use them.")
    empty_dcs = sorted(set(dcs.dc_id) - set(srv.dc_id))
    if empty_dcs:
        warns.append(f"Data center(s) without servers: {empty_dcs}")
    if len(srv) * n * 2 > GUROBI_WARN_VARS:
        warns.append(f"{len(srv)} servers x {n} periods may exceed the restricted Gurobi license "
                     f"(2000 variables). Use the academic license.")
    return errs, warns


def validate(data):
    """Return a list of human-readable problems (empty list = OK). Shown in the UI."""
    return diagnose(data)[0]