"""Folium maps. Owner: Person 6.
Agree these function names with Persons 1-5 before changing them.
`result` = the dict returned by core.pipeline.run_chain; `data` = the dataset dict.
"""


def placement_map(result, data):
    """Map of the data centers, with the services hosted in each one. Returns a folium.Map."""
    raise NotImplementedError("TODO Person 6")


def flows_map(result, data, period):
    """Arrows from regions to data centers for one period. Returns a folium.Map."""
    raise NotImplementedError("TODO Person 6")
