"""Data-residency rule shared by the models, the validator and the UI.

A *zone* is a free label chosen by the client for each data center: a country code ("TN", "FR"),
a security zone ("EU-core"), a legal regime... It replaces the old arbitrary North / South split.

A service lists the zones where it may run in `allowed_zones`, separated by "|".
An empty value, "*", "any" or "all" means NO restriction (the service may run in every zone).
"""
ANY = {"*", "any", "all"}


def parse_zones(allowed):
    """Set of zone labels listed in an allowed_zones cell. Empty set = no restriction."""
    if allowed is None or (isinstance(allowed, float) and allowed != allowed):   # None / NaN
        return set()
    return {z.strip() for z in str(allowed).split("|") if z.strip()}


def is_unrestricted(allowed):
    zones = parse_zones(allowed)
    return not zones or bool({z.lower() for z in zones} & ANY)


def zone_allowed(allowed, zone):
    """True if a data center of `zone` may host a service whose allowed_zones cell is `allowed`."""
    return is_unrestricted(allowed) or zone in parse_zones(allowed)


def describe(allowed):
    return "no restriction" if is_unrestricted(allowed) else ", ".join(sorted(parse_zones(allowed)))
