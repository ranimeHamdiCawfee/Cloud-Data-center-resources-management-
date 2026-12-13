"""Investment (CAPEX) accounting shared by M1, M6 and M7.

`servers.fixed_cost` is a DAILY amortised cost (operating view). The global investment budget needs a
PURCHASE price: the optional column `servers.purchase_price`, otherwise fixed_cost x lifetime (an assumption).
Servers with `owned` = 1 are already paid and never count against the budget.
"""


def purchase_prices(servers, lifetime_days):
    """{server_id: money to pay now to use this server}. `servers` is indexed by server_id."""
    out = {}
    for s, row in servers.iterrows():
        price = row.get("purchase_price")
        if price is None or price != price:                      # column absent or empty cell
            price = row["fixed_cost"] * lifetime_days
        owned = row.get("owned", 0)
        out[s] = 0.0 if owned == 1 else float(price)
    return out


def investment_of(servers, used, lifetime_days):
    price = purchase_prices(servers, lifetime_days)
    return float(sum(price[s] for s in used))
