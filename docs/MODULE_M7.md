> Version 2: purchase prices, global investment budget, green contract and renewable quota were added. The up to date model is in the docstring of `models/m7_storage.py`.

# Module M7: battery storage (PLM)

Seventh module of the project (M1-M3 chain, M4-M6 in `docs/NEW_MODULES.md`).

**Question:** solar power is free at midday but the grid costs 0.45 in the evening against 0.20 at night.
Is it worth installing a battery in a data center, how big, and when should it charge and discharge?

**Files:** `models/m7_storage.py`, `pages/10_Storage.py`, `tests/test_m7_storage.py`.
M7 reads the power consumed per data center and period from the M3 result (`result["tables"]["energy"]`).
It does not change M1, M2 or M3.

## Model (for report section 3)
- Sets: D data centers that consume power, T periods of dt hours.
- Data: consumption L_dt (kW, from M3), solar available = solar capacity x solar profile, grid limit = PUE x power cap,
  prices of grid / solar / diesel, efficiency eta, rate (maximum charge power = rate x capacity), depth of discharge.
- Variables: u_d (battery installed, binary), E_d (capacity, kWh), c_dt and q_dt (charge and discharge, kW),
  soc_dt (stored energy, kWh), s_dt, g_dt, z_dt (power from solar, grid, diesel).
- Objective: energy cost + battery cost (price per kWh and per day x E_d + fixed cost x u_d) + wear cost of the discharge.
- Constraints: (1) power balance, (2) source limits, (3) battery energy balance with efficiency, (4) stored energy between
  (1 - DoD) E and E and same level at the end of the day, (5) charge and discharge power, (6) installation (linking E and u),
  (7) optional total storage budget.
- Sample data: 222 variables, 189 constraints.

## Sample results (test solver; recheck with Gurobi)
Energy cost 46.97 without battery, 32.67 with batteries (battery cost included): saving 30.4 %.
Batteries in 3 data centers (Gabes has no load), 70.9 kWh in total. CO2 from 67.6 to 46.3 kg,
solar energy used goes from 101.9 to 162.3 kWh (the midday surplus was wasted before).
Saving as a function of the storage budget: 10 kWh -> 4.2 %, 20 -> 9.8 %, 40 -> 19.3 %, 80 (not fully used) -> 30.4 %.

Battery prices (0.07 per kWh and per day, 0.5 fixed per day, wear 0.02 per kWh) and efficiency 92 % are stylised
values: say so in the limits section and change them in the page to study other prices.

## Tests
```
python -m pytest -q tests/test_m7_storage.py
```
5 tests: a hand example (cost 0.8 without battery, 0.5 with a 1 kWh battery; battery too expensive: none installed;
budget 0.5 kWh: cost 0.65), an empty result, and checks on the generated dataset (the load is always served,
energy discharged <= energy charged x efficiency squared, saving never negative).
