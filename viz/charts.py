"""Plotly charts. Owner: Person 6.
Agree these function names with Persons 1-5 before changing them.
`result` = the dict returned by core.pipeline.run_chain; `data` = the dataset dict.
Every function returns a plotly Figure.
"""


def schedule_heatmap(result):
    """Servers ON by hour (server x period)."""
    raise NotImplementedError("TODO Person 6")


def demand_vs_capacity(result, data):
    """Demand versus capacity of the servers that are ON, per period."""
    raise NotImplementedError("TODO Person 6")


def latency_histogram(result, data):
    raise NotImplementedError("TODO Person 6")


def energy_mix_chart(result):
    """Stacked area: kW from grid, solar, green contract, diesel per period."""
    raise NotImplementedError("TODO Person 6")


def scenario_comparison(kpis_df):
    """Bar charts comparing the KPI table of several scenarios."""
    raise NotImplementedError("TODO Person 6")
