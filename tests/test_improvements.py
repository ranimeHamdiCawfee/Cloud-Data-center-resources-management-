"""Tests of the improvements: investment budget, M7 economics, incomplete network, maintenance check."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import gurobipy  # noqa: F401
except ImportError:
    from tests import gp_shim
    gp_shim.install()

import pytest

from core import data_loader as dl
from core.generator import generate
from core.latency import average_latency
from core.pipeline import Params, check_maintenance, run_chain
from models.common import InfeasibleError
from models.m4_resilience import solve_m4
from models.m5_maintenance import solve_m5
from models.m6_migration import solve_m6
from models.m7_storage import solve_m7


@pytest.fixture(scope="module")
def base():
    data, params = generate(7, "small"), Params()
    return data, params, run_chain(data, params)


def test_budget_too_small_says_how_much_is_needed(base):
    data = base[0]
    with pytest.raises(InfeasibleError, match="At least"):
        run_chain(data, Params(invest_budget=1000.0))


def test_batteries_only_get_what_servers_left(base):
    data, _, res = base
    spent = res["m1"]["investment"]
    for extra in (0.0, 5000.0):
        k = solve_m7(data, res, Params(invest_budget=spent + extra))["kpis"]
        assert k["investment"] <= extra + 1e-2
    assert solve_m7(data, res, Params(invest_budget=spent))["kpis"]["installed_dcs"] == 0


def test_owned_servers_cost_no_investment(base):
    data = dict(base[0])
    data["servers"] = data["servers"].assign(owned=1)
    assert run_chain(data, Params(invest_budget=0.0))["m1"]["investment"] == 0


def test_migration_respects_investment_budget(base):
    data, _, res = base
    changed = dict(data, demand=data["demand"].assign(demand=data["demand"].demand * 1.2))
    p = Params(invest_budget=res["m1"]["investment"])          # nothing left to buy new servers
    try:
        assert solve_m6(changed, res["m1"]["placement"], p)["bought"] == []
    except InfeasibleError:
        pass                                                   # also a valid answer: it cannot be done


def test_m7_reference_uses_the_green_contract(base):
    data = base[0]
    p = Params(renewable_share=0.6)
    res = run_chain(data, p)
    r = solve_m7(data, res, p)
    k = r["kpis"]
    assert r["schedule"].green_kw.sum() > 0
    assert k["quota_shortfall_after_kwh"] == 0
    assert k["co2_before_kg"] == pytest.approx(res["kpis"]["co2_kg"], rel=0.02)     # same basis as M3


def test_no_simultaneous_charge_and_discharge(base):
    data, params, res = base
    sc = solve_m7(data, res, params)["schedule"]
    assert not ((sc.charge_kw > 1e-3) & (sc.discharge_kw > 1e-3)).any()


def test_incomplete_network(base):
    data = dict(base[0])
    links = data["links"]
    first = links.iloc[0]
    data["links"] = links.iloc[1:]
    errors, warnings = dl.diagnose(data)
    assert errors == [] and any("Incomplete network" in w for w in warnings)
    res = run_chain(data, Params())
    used = set(zip(res["tables"]["flows"].region_id, res["tables"]["flows"].dc_id))
    assert (first.region_id, first.dc_id) not in used
    a = solve_m4(data, res, Params())["assignment"]
    pairs = set(zip(a.region_id, a.primary)) | set(zip(a.region_id, a.backup))
    assert (first.region_id, first.dc_id) not in pairs


def test_missing_link_is_not_zero_latency(base):
    data = base[0]
    links = data["links"]
    d = links.dc_id.iloc[0]
    full = average_latency(data["demand"], links, [d])
    cut = average_latency(data["demand"], links.iloc[1:], [d])
    assert all(cut[k] >= full[k] for k in full)


def test_maintenance_check(base):
    data, params, res = base
    cal = solve_m5(data, res, params)["calendar"]
    out = check_maintenance(data, params, res, cal)
    assert set(out) == {"clashes", "normal", "maintenance"}
    empty = check_maintenance(data, params, res, cal.iloc[0:0])
    assert empty["clashes"] == [] and empty["normal"] == empty["maintenance"]


def test_migration_then_batteries_share_one_purchase_budget(base):
    from dataclasses import replace
    from core.investment import investment_of
    from core.scenarios import apply
    data, p, res = base
    spent = res['m1']['investment']
    p = replace(p, invest_budget=spent + 300000.0)
    changed, q = apply(data, p, {'demand_mult': 1.5, 'demand_window': [8, 11]})
    m6 = solve_m6(changed, res['m1']['placement'], q)
    used = sorted({s for ss in m6['placement'].values() for s in ss})
    servers = changed['servers'].set_index('server_id')
    extra = investment_of(servers, m6['bought'], q.server_lifetime_days)
    assert m6['kpis']['investment_new'] == extra
    assert extra > 0
    m1_like = dict(placement=m6['placement'], used=used,
                   capex=float(servers.loc[used, 'fixed_cost'].sum()), investment=spent + extra)
    post = run_chain(changed, q, placement=m1_like)
    k = solve_m7(changed, post, q)['kpis']
    assert spent + extra + k['investment'] <= q.invest_budget + 0.01
    assert k['budget_left'] == pytest.approx(q.invest_budget - spent - extra - k['investment'], abs=0.02)
    zero = solve_m7(changed, post, replace(q, invest_budget=spent + extra))['kpis']
    assert zero['investment'] == 0 and zero['budget_left'] == 0
