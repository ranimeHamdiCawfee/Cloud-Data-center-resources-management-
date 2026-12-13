"""Demand-weighted latency of each service towards each data center (placement cost of M1).

The network may be incomplete. A missing link is NOT 0 ms: it counts as twice the worst known latency,
so M1 is discouraged from hosting a service far from users who cannot reach it.
"""


def average_latency(demand, links, dc_ids):
    lat = links.set_index(["region_id", "dc_id"]).latency_ms
    missing = 2.0 * float(lat.max())
    out = {}
    for a, g in demand.groupby("service_id"):
        w = g.groupby("region_id").demand.sum()
        for d in dc_ids:
            column = lat[lat.index.get_level_values("dc_id") == d].droplevel("dc_id")
            out[(a, d)] = float((w * column.reindex(w.index).fillna(missing)).sum() / max(w.sum(), 1e-9))
    return out
