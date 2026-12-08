# Optimisation des ressources Cloud / Data Center

Projet de recherche opérationnelle — RT3 — 2026–2027

**Équipe** : Baha Zouabi, Khadija Ben Taleb, Lina Cherif, Ons Najjar, Ranim Hamdi, Yosr Dhouibi et Feriel Ferah.

Version consolidée du 8 décembre 2026. Résultats provisoires calculés avec SciPy/HiGHS via le mécanisme de test du projet. La vérification avec Gurobi et les captures réelles de Streamlit restent à effectuer sur un poste équipé.

## 1. Contexte et objectifs

Un opérateur Cloud doit choisir son parc de serveurs, héberger des services répliqués, ajuster la capacité à la demande et répartir le trafic. Il cherche à réduire ses dépenses tout en respectant des contraintes de capacité, de disponibilité et de qualité de service. Les extensions étudient les pannes, la maintenance, la migration et le stockage d'énergie.

## 2. Données et architecture

Le jeu fourni dans data/sample contient quatre centres (Tunis, Sousse, Sfax et Gabès), 20 serveurs, 10 services, 24 régions, 96 liens et 2 880 valeurs de demande sur 12 périodes de deux heures. Les coûts et puissances sont synthétiques. Le PUE est le rapport entre la puissance totale du centre et la puissance IT. La charge est exprimée en équivalent vCPU.

```mermaid
flowchart TD
    A[Données] --> M1[M1 Placement]
    M1 --> M2[M2 Autoscaling]
    M2 --> M3[M3 Routage et énergie]
    M3 -. Rétroaction .-> M2
    M1 --> M4[M4 Résilience]
    M1 --> M5[M5 Maintenance]
    M1 --> M6[M6 Migration]
    S[Scénario] --> M6
    M3 --> M7[M7 Batteries]
```

M1, M2 et M3 constituent une décomposition séquentielle. M3 peut déclencher une nouvelle optimisation ciblée de M2 si une capacité supplémentaire peut réduire la demande non servie. M4 à M7 consomment les résultats de référence de manière indépendante.

## 3. Formulations mathématiques

La PL comporte des variables continues, la PLNE des variables entières (binaires ici) et la PLM combine les deux. Chaque formulation ci-dessous reprend les ensembles, paramètres, variables, objectif et contraintes documentés dans le code source du module correspondant. Les indices parcourent les ensembles indiqués. Les sommes sont linéaires.


### 3.1. M1 — Placement (PLNE)

Sélectionner les serveurs et affecter les répliques en respectant les capacités et les règles de disponibilité.

Source locale : `models/m1_placement.py`.

```text
Sets      A services, C subset of A critical services, D data centers, S servers (minus failed / disabled ones),
          S_d servers of DC d, E conflicting service pairs, X = {(a,s): zone(dc(s)) allowed for a}.
Params    q_a  reserved vCPU of one replica of a  (= max(cpu_a, headroom * peak_a / r_a), computed in the pipeline)
          m_a  RAM of one replica;  K_s^cpu, K_s^ram server capacities;  rho max utilisation
          F_s  amortised fixed cost of server s;  c_{a,s} = licence_a + lat_weight * avglat(a, dc(s))
          r_a  replicas;  B optional capex budget
Variables x_{a,s} in {0,1} replica of a on s ((a,s) in X only);  z_s in {0,1} server used;
          w_{a,d} in {0,1} service a present in DC d

min  sum_s F_s z_s + sum_{(a,s) in X} c_{a,s} x_{a,s}
s.t. (1) sum_s x_{a,s} = r_a                              for all a        replication
     (2) sum_a q_a x_{a,s} <= rho K_s^cpu z_s             for all s        CPU (reserved peak capacity)
     (3) sum_a m_a x_{a,s} <= K_s^ram z_s                 for all s        RAM
     (4) w_{a,d} <= sum_{s in S_d} x_{a,s}                for all a, d     DC presence (upper link)
     (4b) x_{a,s} <= w_{a,dc(s)}                          for all (a,s)    DC presence (lower link: w is exact)
     (5) sum_d w_{a,d} >= min(2, r_a, n_a)                for all a in C   geo-redundancy
                                                          n_a = number of DCs with an eligible server
     (6) x_{a,s} not created if (a,s) not in X                             data residency
     (7) x_{a,s} + x_{b,s} <= 1                           for (a,b) in E, s  anti-affinity
     (8) sum_s F_s z_s <= B                               (if B given)     capex budget
     (9) x_{a,s} <= z_s                                   for all (a,s)    a replica only on a used server
                                                          (also tightens the LP relaxation)
```


### 3.2. M2 — Autoscaling (PLM)

Planifier les états ON/OFF et les charges au cours du temps avec un coût d’énergie et de transition.

Source locale : `models/m2_autoscaling.py`.

```text
Sets      T periods (length dt hours), S servers chosen by M1, A services, D data centers,
          P_a = servers hosting a replica of service a (output of M1), H_s = services hosted on s.
Variables u_st in {0,1} server s ON in period t        v_st in {0,1} s is started at t
          w_st in {0,1} s is shut down at t           l_ast >= 0 vCPU of service a served by s at t
          h_at >= 0  vCPU of service a left unserved at t

min  sum_t dt*pi_t*PUE_d(s) [ sum_s Pidle_s u_st + sum_{a,s} Pdyn_s l_ast ]       energy (grid price)
     + sum_{s,t} kappa_s v_st + sum_{s,t} sigma_s w_st                            start-up / shut-down
     + sum_{a,t} gamma_a h_at                                                     unserved penalty
s.t. (1) sum_{s in P_a} l_ast + h_at = d_at                     demand coverage
     (2) sum_{a in H_s} l_ast <= rho K_s u_st                    capacity only if ON
     (3) sum_{s in P_a} u_st >= min(m_a, |P_a|)                  availability (live replicas)
     (4) u_st - u_s,t-1 = v_st - w_st                            on/off logic (u_s,-1 = initial state,
                                                                 or u_s,T-1 if the day is cyclic)
     (5) sum_{tau=t-L_s+1}^{t} v_s,tau <= u_st                   minimum up time  L_s
     (6) sum_{tau=t-l_s+1}^{t} w_s,tau <= 1 - u_st               minimum down time l_s
     (7) sum_{s in S_d} (Pidle_s u_st + Pdyn_s sum_a l_ast) <= Pcap_d   IT power cap of each DC
```


### 3.3. M3 — Routage et énergie (PL)

Répartir les demandes et choisir les sources d’électricité à chaque période, étant donné le placement et les états ON/OFF.

Source locale : `models/m3_routing_energy.py`.

```text
Sets: A services, R regions, D data centers, G = {grid, solar, green, diesel}, S_t servers ON in t (from M2).
Variables (all continuous >= 0):
    f_ard  traffic of service a from region r served by DC d (vCPU)
    un_ar  unserved demand (slack)          y_gd  power drawn from source g by DC d (kW)
    sla_a  SLA slack (ms x vCPU)            q     renewable-quota shortfall (kW)

min  alpha sum lat_rd f_ard + sum_{g,d} dt c_gt y_gd + sum gamma_a un_ar + beta sum sla_a + dt mu q
s.t. (1) sum_{d in D_a} f_ard + un_ar = lambda_ar               demand (un = unserved slack)
     (2) sum_{a,r} f_ard <= Cap_d ;  sum_r f_ard <= Cap_ad      capacity of the servers that are ON
     (3) sum_a b_a f_ard <= BW_rd                              link bandwidth (no link -> no flow)
     (4) sum_{r,d} lat_rd f_ard <= Lmax_a sum_{r,d} f_ard + sla_a   average-latency SLA (soft)
     (5) Pidle_d + Pdyn_d sum_{a,r} f_ard <= Pcap_d             IT power cap (same rule as M2)
     (6) sum_g y_gd >= PUE_d (Pidle_d + Pdyn_d sum_{a,r} f_ard) energy need of the facility
     (7) y_solar,d <= SolarCap_d * profile_t ; y_grid,d + y_green,d <= PUE_d Pcap_d ;
         y_diesel,d <= 0.3 PUE_d Pcap_d                         source capacities
     (8) sum_{g renewable, d} y_gd + q >= theta sum_{g,d} y_gd   renewable quota (soft)
Renewable sources: solar and green (renewable electricity contract delivered over the grid connection).
Pdyn_d is the capacity-weighted average dynamic power (kW per vCPU) of the servers ON in d.

```


### 3.4. M4 — Résilience (PLM)

Affecter un centre principal et un centre de secours à chaque région et réduire la surcharge dans chaque hypothèse de perte d’un centre.

Source locale : `models/m4_resilience.py`.

```text
Sets      R regions, D active data centers (those with servers selected by M1), F = D + {no failure}
Data      dem_r  peak demand of region r (vCPU),  lat_rd  latency (ms),  cap_d = rho * (CPU of the servers of d)
Variables p_rd in {0,1}  d is the primary of r          b_rd in {0,1}  d is the backup of r
          w_rfd in [0,1] region r is redirected from f to d (linearisation of p_rf * b_rd)
          o_fd  >= 0      overload of d when f fails (vCPU)   (f = "none": normal operation)

min   sum_{r,d} dem_r lat_rd ( p_rd + beta b_rd )  +  Mo * sum_{f,d} o_fd
s.t.  (1) sum_d p_rd = 1                                   one primary per region
      (2) sum_d b_rd = 1                                   one backup per region
      (3) p_rd + b_rd <= 1                                 backup differs from primary
      (4) b_rd = 0 if lat_rd > Lmax                        latency limit towards the backup
      (5) w_rfd >= b_rd + p_rf - 1          (f != d)       redirection when f fails
      (6) sum_r dem_r p_rd                  <= cap_d + o_none,d          normal operation
      (7) sum_r dem_r (p_rd + w_rfd)        <= cap_d + o_fd   (f != d)   after the failure of f
```


### 3.5. M5 — Maintenance (PLM)

Placer une fenêtre obligatoire de maintenance par serveur sans compromettre la capacité disponible.

Source locale : `models/m5_maintenance.py`.

```text
Sets      S selected servers, T periods, D data centers
Data      K_s CPU, rho, d_t total demand, L window length (periods), c_t labour cost of a window starting in t,
          m_a' minimum number of active servers of service a during a maintenance
Variables g_st in {0,1}  maintenance of s starts in t            (t <= T - L)
          y_st = sum_{tau = t-L+1..t} g_s,tau                    s is in maintenance in t   (expression)
          Delta >= 0     largest CPU capacity in maintenance at the same time (continuous)

min   sum_{s,t} c_t g_st  +  kr * sum_{s,t} K_s y_st d_t / mean(d)  +  lam * Delta
s.t.  (1) sum_t g_st = 1                                          one window per server
      (2) sum_s rho K_s (1 - y_st) >= safety * d_t                capacity covers the demand
      (3) sum_{s in P_a} (1 - y_st) >= m_a'          for each a   the service stays available
      (4) sum_{s in d} y_st <= Nmax                  for each d   limited simultaneous work per data center
      (5) Delta >= sum_s K_s y_st                                 definition of the peak of capacity in maintenance
```


### 3.6. M6 — Migration (PLNE)

Adapter le placement initial aux données modifiées en minimisant les achats supplémentaires et les déplacements.

Source locale : `models/m6_migration.py`.

```text
Sets      A services, S servers, D data centers, U0 servers used by the old placement
Data      x0_as old placement, cpu_a reserved CPU per replica (as in M1), ram_a, r_a, F_s capex,
          mig_a = mig_fixed + mig_per_gb * ram_a  cost of moving one replica of a
Variables x_as in {0,1} new placement      z_s in {0,1} server used      w_ad in {0,1} service a present in d
          y_as in {0,1} replica of a newly installed on s (only where x0_as = 0)

min   sum_{s not in U0} F_s z_s  +  sum_{a,s} mig_a y_as
s.t.  (1) sum_s x_as = r_a                                  replication
      (2) sum_a cpu_a x_as <= rho K_s z_s                   CPU
      (3) sum_a ram_a x_as <= RAM_s z_s                     RAM
      (4) w_ad <= sum_{s in d} x_as ;  (5) sum_d w_ad >= min(2, r_a, n_a) for critical a      geo-redundancy
      (6) x_as only if the zone of s is allowed for a                                       data residency
      (7) x_as + x_bs <= 1 for conflicts (a, b)                                              anti-affinity
      (8) y_as >= x_as - x0_as ;  x_as = 0 for failed or disabled servers                    migration count
```


### 3.7. M7 — Stockage (PLM)

Dimensionner les batteries et gérer leur charge et décharge pour minimiser le coût sur le profil de consommation de M3.

Source locale : `models/m7_storage.py`.

```text
Sets      D data centers (those that consume power in the M3 result), T periods of dt hours
Data      L_dt   power consumed by d in period t (kW, taken from the M3 energy table)
          Sa_dt  solar power available = solar_cap_d x profile_t,   G_d = PUE_d x power_cap_d grid limit,
          pi_t grid price,  pi_s solar price,  pi_z diesel price,  eta efficiency,  rate = max charge power / capacity
Variables u_d in {0,1}  a battery is installed in d              E_d >= 0  capacity (kWh)
          c_dt, q_dt >= 0  charge and discharge power (kW)       soc_dt  stored energy (kWh)
          s_dt, g_dt, z_dt >= 0  power taken from solar, grid, diesel (kW)

min   sum_{d,t} dt ( pi_t g_dt + pi_s s_dt + pi_z z_dt )  +  sum_d ( cost_kwh E_d + fixed u_d )  +  wear sum dt q_dt
s.t.  (1) L_dt + c_dt = s_dt + g_dt + z_dt + q_dt                         power balance
      (2) s_dt <= Sa_dt ;  g_dt <= G_d ;  z_dt <= 0.3 G_d                 source limits
      (3) soc_dt = soc_d,t-1 + dt ( eta c_dt - q_dt / eta )   ;  soc_d,-1 = soc0 E_d      battery energy
      (4) (1 - DoD) E_d <= soc_dt <= E_d   ;   soc_d,T-1 >= soc0 E_d                      limits, same state at the end
      (5) c_dt <= rate E_d ;  q_dt <= rate E_d                                            charge / discharge power
      (6) Emin u_d <= E_d <= Emax u_d                                                      installation
      (7) sum_d E_d <= B                                                                   total storage budget (optional)
```


## 4. Implémentation et interface

Python et l’API Gurobi définissent les problèmes avec addVar, addConstr, setObjective et optimize. Pandas lit les tables, NumPy participe à la génération des données et Streamlit fournit l’interface. Les modèles M1 à M3 s’exécutent via core/pipeline.py. Les scénarios utilisent core/scenarios.py et data/scenarios.json. La démonstration en ligne de commande exporte les résultats dans outputs/results.xlsx. Les pages Resilience, Maintenance, Migration et Storage donnent accès aux extensions, dont validation_extensions.py exporte les résultats.

## 5. Étude des scénarios

Chaque scénario utilise une copie indépendante des données et paramètres du cas de base. Le créneau de pointe [16 h, 24 h) s’applique selon le milieu des périodes. Une panne à placement fixe conserve les investissements déjà effectués. Un scénario avec replan relance M1 avant M2 et M3.

Le coût total est le CAPEX augmenté du coût des démarrages, du coût énergétique M3 et de la pénalité sur le trafic non servi. La latence moyenne est pondérée par les flux servis. Les différents objectifs ne sont pas additionnés pour mesurer ce KPI.

### 5.1. Résultats M1–M3 (SciPy)


| Scénario | Coût total | Non servi (%) | Latence (ms) | CO₂ (kg) |
|---|---:|---:|---:|---:|
| Base | 337.45 | 0.000 | 6.59 | 72.0 |
| Traffic peak (x1.5, evening) | 519.34 | 0.000 | 7.70 | 106.9 |
| DC outage Sfax - fixed placement | 336.12 | 0.000 | 7.08 | 67.4 |
| DC outage Sfax - re-planned | 343.56 | 0.000 | 6.78 | 72.2 |
| Energy price shock (+40%) | 356.33 | 0.000 | 6.60 | 72.0 |
| Demand growth +60% on fixed capacity | 490.61 | 1.706 | 6.42 | 102.0 |
| Green policy (50% renewable) | 340.95 | 0.000 | 6.59 | 40.5 |
| Server failures (10%) | 337.85 | 0.000 | 7.19 | 72.6 |

Le cas de base sélectionne 8 serveurs, dont 6 sont actifs en moyenne. Le pic du soir entraîne une sélection de 14 serveurs, tandis que la croissance de 60 % sans replanification crée un déficit de 1,706 %. L’arrêt de Sfax accroît la latence, et le recalcul permet de réduire cette dégradation. La politique verte augmente la part renouvelable de 40,8 % à 66,7 % et réduit les émissions de 72 à 40,5 kg. La part calculée peut dépasser le quota minimal.

### 5.2. Extensions M4–M7 (SciPy)



**M4 parc actif**

| Indicateur | Valeur |
|---|---:|
| avg_latency_primary_ms | 4.94 |
| avg_latency_backup_ms | 9.35 |
| worst_utilisation_pct | 121.5 |
| total_overload | 23.43 |
| resilient | 0.0 |
| active_dcs | 4.0 |

**M4 avec reserve**

| Indicateur | Valeur |
|---|---:|
| avg_latency_primary_ms | 4.73 |
| avg_latency_backup_ms | 8.36 |
| worst_utilisation_pct | 99.8 |
| total_overload | 0.0 |
| resilient | 1.0 |
| active_dcs | 4.0 |

**M5 maintenance**

| Indicateur | Valeur |
|---|---:|
| servers_maintained | 8.0 |
| window_periods | 2.0 |
| window_hours | 4.0 |
| labour_cost | 42.5 |
| max_servers_down | 2.0 |
| min_margin_pct | 29.1 |
| night_windows | 1.0 |

**M6 panne Sfax**

| Indicateur | Valeur |
|---|---:|
| replicas_total | 25.0 |
| replicas_moved | 7.0 |
| stability_pct | 72.0 |
| migration_cost | 11.9 |
| servers_bought | 3.0 |
| capex_new | 82.0 |
| total_cost | 93.9 |
| servers_used | 9.0 |

**M7 batteries**

| Indicateur | Valeur |
|---|---:|
| cost_before | 49.45 |
| cost_after | 36.48 |
| saving | 12.97 |
| saving_pct | 26.2 |
| battery_cost | 6.55 |
| total_capacity_kwh | 72.12 |
| installed_dcs | 3.0 |
| co2_before_kg | 72.0 |
| co2_after_kg | 54.7 |
| solar_used_before_kwh | 110.4 |
| solar_used_after_kwh | 162.3 |

La résilience s'améliore avec le parc de réserve lorsque la capacité après panne suffit. La maintenance doit répartir les interruptions sur les périodes. La migration permet de quantifier la stabilité du placement et les nouveaux achats après la perte de Sfax. Le stockage réduit le coût du profil énergétique à charge fixée, en incluant les coûts de batterie et d'usure.

## 6. Validation, limites et perspectives

Les six fonctions du smoke test, la démo du cas de base et des sept scénarios et les cinq expériences M4–M7 ont été exécutées avec SciPy. La suite pytest complète et l'exécution réelle avec Gurobi sont à confirmer. Commandes sur le poste de démonstration :

```powershell
python -c "import gurobipy as gp; print(gp.gurobi.version())"
python -m pytest -q
python run_demo.py --data data/sample
python validation_extensions.py
python -m streamlit run app.py
```

Limites : données synthétiques, optimisation séquentielle, agrégation des flux et capacité par centre dans les extensions, quota renouvelable et SLA souples. La résilience M4 teste une panne à la fois et n'intègre pas le routage détaillé des services. M5 utilise une capacité globale et une contrainte de disponibilité des répliques, indépendamment du planning M2. M7 utilise un profil de charge fixé avec une référence énergétique distincte à trois sources. Les coûts de batteries sont des valeurs stylisées. Les retours du solveur sous limite de temps peuvent être des solutions réalisables non prouvées optimales.

## Conclusion

L’application met en œuvre trois familles de programmation mathématique pour gérer une infrastructure Cloud. Les scénarios permettent d’étudier les compromis entre coût, disponibilité, latence et énergie. Les quatre extensions élargissent l’analyse à la continuité de service, à la maintenance, à la migration et au stockage. Les résultats doivent être confirmés avec Gurobi avant la remise.

Sources : sujet Projet RO RT3, code et données du dépôt (snapshot 50bd95172 du 8 décembre 2026), docs/NEW_MODULES.md et docs/MODULE_M7.md, exports des essais SciPy.
