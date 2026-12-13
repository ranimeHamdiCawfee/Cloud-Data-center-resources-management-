"""Explicit estimated location additions/corrections, keeping foreign keys consistent."""
import pandas as pd
from core.generator import haversine
from core.regions import _codes


def _new_id(name, existing):
    base = _codes([name])[0]
    key, i = base, 2
    while key in set(existing):
        key, i = f"{base}{i}", i + 1
    return key


def _append(df, rows):
    return pd.concat([df, pd.DataFrame(rows)], ignore_index=True)


def _links_for(data, dc_id=None, region_id=None, bandwidth=0.8, update_existing=False):
    links = data["links"].copy()
    extra = []
    for r in data["regions"].itertuples():
        for d in data["datacenters"].itertuples():
            if not (d.dc_id == dc_id or r.region_id == region_id):
                continue
            latency = round(3 + 0.04 * haversine(r.lat, r.lon, d.lat, d.lon), 2)
            mask = (links.dc_id == d.dc_id) & (links.region_id == r.region_id)
            if mask.any():
                if update_existing:
                    links.loc[mask, "latency_ms"] = latency
            else:
                extra.append(dict(dc_id=d.dc_id, region_id=r.region_id,
                                  latency_ms=latency, bandwidth_gbps=bandwidth))
    data["links"] = _append(links, extra) if extra else links


def add_or_correct_dc(data, location, template, dc_id=None, add_servers=True, update_links=True):
    """Copy the explicitly selected site's equipment assumptions; preserve all unrelated data."""
    out = {k: v.copy() for k, v in data.items()}
    dcs, servers = out["datacenters"], out["servers"]
    source = dcs[dcs.dc_id == template]
    if source.empty:
        raise ValueError("Choose an existing data center as the infrastructure template.")
    row = source.iloc[0].to_dict()
    if dc_id is None:
        dc_id = _new_id(location["name"], dcs.dc_id)
        row.update(dc_id=dc_id, city=location["name"], lat=location["lat"], lon=location["lon"],
                   zone=location["country"])
        out["datacenters"] = _append(dcs, [row])
    else:
        mask = dcs.dc_id == dc_id
        if not mask.any():
            raise ValueError("Unknown data center.")
        for col, value in dict(city=location["name"], lat=location["lat"], lon=location["lon"],
                               zone=location["country"]).items():
            dcs.loc[mask, col] = value
    if add_servers and not (servers.dc_id == dc_id).any():
        copies = servers[servers.dc_id == template].copy()
        if copies.empty:
            raise ValueError("The template must have servers.")
        copies["dc_id"] = dc_id
        existing = set(servers.server_id)
        ids = []
        for i in range(len(copies)):
            n = i+1
            code = f"{dc_id}-{n:02d}"
            while code in existing:
                n += 1
                code = f"{dc_id}-{n:02d}"
            ids.append(code); existing.add(code)
        copies["server_id"] = ids
        if "owned" in copies:
            copies["owned"] = 0  # new purchases, never inherit ownership
        out["servers"] = _append(servers, copies.to_dict("records"))
    bandwidth = float(out["links"].bandwidth_gbps.median()) if len(out["links"]) else 0.8
    _links_for(out, dc_id=dc_id, bandwidth=bandwidth, update_existing=update_links)
    return out


def add_or_correct_region(data, location, template, region_id=None, scale=1.0, update_links=True):
    out = {k: v.copy() for k, v in data.items()}
    regs, demand = out["regions"], out["demand"]
    if region_id is None:
        region_id = _new_id(location["name"], regs.region_id)
        source = regs[regs.region_id == template]
        if source.empty:
            raise ValueError("Choose a reference demand region.")
        row = source.iloc[0].to_dict()
        row.update(region_id=region_id, region_name=location["name"], lat=location["lat"], lon=location["lon"])
        if "weight" in row:
            row["weight"] = float(row["weight"]) * scale
        out["regions"] = _append(regs, [row])
        copies = demand[demand.region_id == template].copy()
        copies["region_id"] = region_id
        copies["demand"] = copies.demand * scale
        out["demand"] = _append(demand, copies.to_dict("records"))
    else:
        mask = regs.region_id == region_id
        if not mask.any():
            raise ValueError("Unknown region.")
        for col, value in dict(region_name=location["name"], lat=location["lat"], lon=location["lon"]).items():
            regs.loc[mask, col] = value
    bandwidth = float(out["links"].bandwidth_gbps.median()) if len(out["links"]) else 0.8
    _links_for(out, region_id=region_id, bandwidth=bandwidth, update_existing=update_links)
    return out


def cascade_deleted(before, after):
    """Remove only references to explicitly removed parent IDs, not arbitrary invalid IDs.
    Residency constraints are never silently relaxed; validation will explain any conflict."""
    out = {k: v.copy() for k, v in after.items()}
    refs = {"datacenters": ("dc_id", [("servers", "dc_id"), ("links", "dc_id")]),
            "regions": ("region_id", [("demand", "region_id"), ("links", "region_id")]),
            "services": ("service_id", [("demand", "service_id"), ("conflicts", "service_a"),
                                       ("conflicts", "service_b")])}
    for parent, (id_col, children) in refs.items():
        removed = set(before[parent][id_col]) - set(out[parent][id_col])
        if removed:
            for table, key in children:
                if table in out:
                    out[table] = out[table][~out[table][key].isin(removed)].reset_index(drop=True)
    return out
