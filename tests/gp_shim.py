"""TEST-ONLY stand-in for gurobipy, backed by scipy.optimize.milp (HiGHS).

Implements just the subset of the gurobipy API used by the models, so the model logic
can be smoke-tested on machines without Gurobi. Real runs must use real gurobipy.
"""
import sys
import types
import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds
from scipy.sparse import coo_matrix


class GurobiError(Exception):
    pass


class GRB:
    BINARY, CONTINUOUS, INTEGER = "B", "C", "I"
    MINIMIZE, MAXIMIZE = 1, -1
    OPTIMAL, INFEASIBLE, INF_OR_UNBD, TIME_LIMIT = 2, 3, 4, 9
    INFINITY = float("inf")


class LinExpr:
    def __init__(self, terms=None, const=0.0):
        self.t, self.c = dict(terms or {}), const

    @staticmethod
    def wrap(o):
        if isinstance(o, LinExpr): return o
        if isinstance(o, Var): return LinExpr({o.i: 1.0})
        return LinExpr({}, float(o))

    def __add__(self, o):
        o = LinExpr.wrap(o); t = dict(self.t)
        for k, v in o.t.items(): t[k] = t.get(k, 0.0) + v
        return LinExpr(t, self.c + o.c)
    __radd__ = __add__
    def __neg__(self): return LinExpr({k: -v for k, v in self.t.items()}, -self.c)
    def __sub__(self, o): return self + (-LinExpr.wrap(o))
    def __rsub__(self, o): return LinExpr.wrap(o) + (-self)
    def __mul__(self, k): return LinExpr({i: v * k for i, v in self.t.items()}, self.c * k)
    __rmul__ = __mul__
    def __le__(self, o): return Constr(self - LinExpr.wrap(o), "<")
    def __ge__(self, o): return Constr(self - LinExpr.wrap(o), ">")
    def __eq__(self, o): return Constr(self - LinExpr.wrap(o), "=")
    __hash__ = object.__hash__


class Var:
    def __init__(self, i, lb, ub, vt): self.i, self.lb, self.ub, self.vt, self.X = i, lb, ub, vt, 0.0
    def _e(self): return LinExpr({self.i: 1.0})
    def __add__(self, o): return self._e() + o
    __radd__ = __add__
    def __sub__(self, o): return self._e() - o
    def __rsub__(self, o): return LinExpr.wrap(o) - self._e()
    def __neg__(self): return -self._e()
    def __mul__(self, k): return self._e() * k
    __rmul__ = __mul__
    def __le__(self, o): return self._e() <= o
    def __ge__(self, o): return self._e() >= o
    def __eq__(self, o): return self._e() == o
    __hash__ = object.__hash__


class Constr:
    def __init__(self, expr, sense): self.e, self.s = expr, sense


class _Params:
    OutputFlag, TimeLimit, MIPGap = 0, 60, 0.01


class Model:
    def __init__(self, name=""):
        self.vars, self.cons, self.obj, self.sense, self.Params = [], [], LinExpr(), 1, _Params()
        self.Status, self.SolCount, self.ObjVal = 0, 0, None

    def addVar(self, lb=0.0, ub=float("inf"), vtype="C", name=""):
        if vtype == "B": lb, ub = 0.0, 1.0
        v = Var(len(self.vars), lb, ub, vtype); self.vars.append(v); return v

    def addConstr(self, c, name=""):
        self.cons.append(c); return c

    def setObjective(self, e, sense=1):
        self.obj, self.sense = LinExpr.wrap(e), sense

    def optimize(self):
        n = len(self.vars)
        cvec = np.zeros(n)
        for i, v in self.obj.t.items(): cvec[i] = v * self.sense
        r, cc, vv, lo, hi = [], [], [], [], []
        for k, c in enumerate(self.cons):
            for i, v in c.e.t.items(): r.append(k); cc.append(i); vv.append(v)
            rhs = -c.e.c
            lo.append(rhs if c.s in ("=", ">") else -np.inf)
            hi.append(rhs if c.s in ("=", "<") else np.inf)
        A = coo_matrix((vv, (r, cc)), shape=(len(self.cons), n)).tocsr()
        res = milp(cvec, constraints=LinearConstraint(A, lo, hi) if self.cons else None,
                   integrality=np.array([1 if v.vt in ("B", "I") else 0 for v in self.vars]),
                   bounds=Bounds([v.lb for v in self.vars], [v.ub for v in self.vars]),
                   options=dict(time_limit=float(self.Params.TimeLimit), mip_rel_gap=float(self.Params.MIPGap)))
        if res.x is None:
            self.Status, self.SolCount = (3 if res.status == 2 else 9), 0
            return
        self.Status, self.SolCount = 2 if res.status == 0 else 9, 1
        for v, x in zip(self.vars, res.x): v.X = float(x)
        self.ObjVal = float(res.fun) * self.sense + self.obj.c


def quicksum(it):
    out = LinExpr()
    for e in it: out = out + e
    return out


def install():
    m = types.ModuleType("gurobipy")
    m.Model, m.GRB, m.quicksum, m.GurobiError, m.LinExpr = Model, GRB, quicksum, GurobiError, LinExpr
    sys.modules["gurobipy"] = m
