"""Shared helpers for the three Gurobi models."""
import gurobipy as gp
from gurobipy import GRB


class InfeasibleError(RuntimeError):
    """Raised when a module has no feasible solution (shown as a message in the UI)."""


def new_model(name, params):
    m = gp.Model(name)
    m.Params.OutputFlag = 0
    m.Params.TimeLimit = params.time_limit
    m.Params.MIPGap = params.mip_gap
    return m


def optimize(m, label):
    try:
        m.optimize()
    except gp.GurobiError as e:
        if "size-limited" in str(e).lower() or "too large" in str(e).lower():
            raise RuntimeError(
                f"{label}: model exceeds the size limit of the restricted Gurobi license "
                "(2000 variables / 2000 constraints). Request the free academic license "
                "or use a smaller dataset (generate(size='small')).") from e
        raise
    if m.Status == GRB.INFEASIBLE or m.Status == GRB.INF_OR_UNBD:
        raise InfeasibleError(f"{label}: infeasible with the current data / scenario parameters.")
    if m.SolCount == 0:
        raise InfeasibleError(f"{label}: no solution found (status {m.Status}).")
    return m
