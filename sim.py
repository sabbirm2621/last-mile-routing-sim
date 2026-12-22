"""
Last-mile delivery simulation: dispatcher zones vs. optimized routing.

Builds a city street network, drops 560 delivery stops, then plans routes for
4 vans two ways:
  1. Baseline  - how many dispatchers do it: split the map into fixed zones,
                 one van per zone, driver goes to the nearest stop next.
  2. Optimized - Google OR-Tools vehicle routing solver on real street
                 distances, with vans balanced so no driver gets slammed.

Outputs routes.json, which render2.py turns into the video.

USE_REAL_STREETS = True pulls a real neighborhood from OpenStreetMap with
OSMnx (needs internet and `pip install osmnx`).
"""
import json, math, random
import numpy as np
import networkx as nx
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

USE_REAL_STREETS = False
PLACE = "Park Slope, Brooklyn, New York, USA"   # used only when USE_REAL_STREETS = True

N_STOPS = 560
N_VANS = 4
SEED = 7

# Cost assumptions
AVG_MPH = 12.0          # city driving incl. lights
MIN_PER_STOP = 2.0      # parcel drop: park, walk, scan
COST_PER_MILE = 0.85    # fuel + maintenance, cargo van
DRIVER_PER_HOUR = 28.0  # loaded driver wage
WORK_DAYS = 300

rng = random.Random(SEED)
nrng = np.random.default_rng(SEED)


# ---------------------------------------------------------------- network
def synthetic_city():
    """Brooklyn-style grid: short blocks N-S, long blocks E-W, two diagonal
    avenues, a waterfront edge and a big park. Units are miles."""
    W, H = 3.0, 4.0
    lines = []
    x = 0.0
    while x <= W + 1e-9:
        lines.append(((x, -0.1), (x, H + 0.1), "ave")); x += 0.16
    y = 0.0
    while y <= H + 1e-9:
        lines.append(((-0.1, y), (W + 0.1, y), "st")); y += 0.06
    lines.append(((0.0, 0.6), (3.0, 3.3), "diag"))
    lines.append(((0.4, 4.0), (2.6, 0.0), "diag"))

    def inter(a, b):
        (x1, y1), (x2, y2), _ = a; (x3, y3), (x4, y4), _ = b
        d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(d) < 1e-12: return None
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / d
        u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / d
        if 0 <= t <= 1 and 0 <= u <= 1:
            return (x1 + t * (x2 - x1), y1 + t * (y2 - y1)), t
        return None

    pts_on = [[] for _ in lines]
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            r = inter(lines[i], lines[j])
            if r is None: continue
            p, t = r
            pts_on[i].append((t, p))
            r2 = inter(lines[j], lines[i])
            pts_on[j].append((r2[1], p))

    def key(p): return (round(p[0], 5), round(p[1], 5))

    def inside(p):
        x, y = p
        if not (0 <= x <= W and 0 <= y <= H): return False
        # waterfront: wavy west edge
        if x < 0.25 + 0.18 * math.sin(y * 2.1) + 0.12 * math.sin(y * 5.3): return False
        # park
        if 1.55 < x < 2.25 and 1.9 < y < 2.75: return False
        # a cut-off corner (rail yard)
        if x > 2.55 and y < 0.55: return False
        return True

    G = nx.Graph()
    for i, pl in enumerate(pts_on):
        pl.sort()
        kind = lines[i][2]
        for (t1, p1), (t2, p2) in zip(pl, pl[1:]):
            if inside(p1) and inside(p2):
                a, b = key(p1), key(p2)
                if a == b: continue
                G.add_node(a, x=a[0], y=a[1]); G.add_node(b, x=b[0], y=b[1])
                G.add_edge(a, b, length=math.dist(a, b), kind=kind)
    G = G.subgraph(max(nx.connected_components(G), key=len)).copy()
    return G


def real_city():
    import osmnx as ox
    g = ox.graph_from_place(PLACE, network_type="drive")
    g = ox.project_graph(g).to_undirected()
    G = nx.Graph()
    for u, v, d in g.edges(data=True):
        L = d["length"] / 1609.34
        if G.has_edge(u, v) and G[u][v]["length"] <= L: continue
        G.add_edge(u, v, length=L, kind="st")
    xs = np.array([g.nodes[n]["x"] for n in G]); ys = np.array([g.nodes[n]["y"] for n in G])
    x0, y0 = xs.min(), ys.min()
    for n in G:
        G.nodes[n]["x"] = (g.nodes[n]["x"] - x0) / 1609.34
        G.nodes[n]["y"] = (g.nodes[n]["y"] - y0) / 1609.34
    return G.subgraph(max(nx.connected_components(G), key=len)).copy()


G = real_city() if USE_REAL_STREETS else synthetic_city()
nodes = list(G.nodes)
XY = {n: (G.nodes[n]["x"], G.nodes[n]["y"]) for n in nodes}
xs = np.array([XY[n][0] for n in nodes]); ys = np.array([XY[n][1] for n in nodes])
print(f"network: {G.number_of_nodes()} intersections, {G.number_of_edges()} street segments")

# ---------------------------------------------------------------- demand
# Orders cluster in dense residential pockets, with a sprinkle everywhere.
W, H = xs.max(), ys.max()
centers = [(0.35 * W, 0.8 * H, 0.25), (0.7 * W, 0.75 * H, 0.3), (0.5 * W, 0.35 * H, 0.35),
           (0.85 * W, 0.2 * H, 0.25), (0.3 * W, 0.25 * H, 0.2)]
wts = np.full(len(nodes), 0.15)
for cx, cy, s in centers:
    wts += np.exp(-((xs - cx) ** 2 + (ys - cy) ** 2) / (2 * s * s))
wts /= wts.sum()
if N_STOPS > len(nodes):  # each stop needs its own intersection
    print(f"only {len(nodes)} intersections on this map: using {len(nodes)} stops instead of {N_STOPS}")
    N_STOPS = len(nodes)
stop_idx = nrng.choice(len(nodes), size=N_STOPS, replace=False, p=wts)
stops = [nodes[i] for i in stop_idx]

# depot: warehouse near the southwest waterfront
depot = min(nodes, key=lambda n: (XY[n][0] - 0.0) ** 2 + (XY[n][1] - 0.15 * H) ** 2)
pts = [depot] + stops

# ---------------------------------------------------------------- distances
print("computing street distances...")
D = np.zeros((len(pts), len(pts)))
paths = {}
for i, s in enumerate(pts):
    dist, path = nx.single_source_dijkstra(G, s, weight="length")
    for j, t in enumerate(pts):
        D[i, j] = dist[t]
        paths[(i, j)] = path[t]


def route_miles(r): return sum(D[a, b] for a, b in zip(r, r[1:]))


# ---------------------------------------------------------------- baseline
def baseline():
    # fixed zones = vertical strips, equal width, one van each
    edges = np.linspace(xs.min(), xs.max() + 1e-6, N_VANS + 1)
    zones = [[] for _ in range(N_VANS)]
    for i in range(1, len(pts)):
        x = XY[pts[i]][0]
        z = min(N_VANS - 1, int(np.searchsorted(edges, x, side="right") - 1))
        zones[z].append(i)
    routes = []
    for z in zones:
        r, left, cur = [0], set(z), 0
        while left:
            nxt = min(left, key=lambda j: D[cur, j]); r.append(nxt); left.remove(nxt); cur = nxt
        r.append(0); routes.append(r)
    return routes


# ---------------------------------------------------------------- optimized
def optimized(seconds=40):
    scale = 10000
    M = (D * scale).astype(int)
    mgr = pywrapcp.RoutingIndexManager(len(pts), N_VANS, 0)
    rt = pywrapcp.RoutingModel(mgr)
    cb = rt.RegisterTransitCallback(lambda a, b: int(M[mgr.IndexToNode(a), mgr.IndexToNode(b)]))
    rt.SetArcCostEvaluatorOfAllVehicles(cb)
    # each van must serve a fair share of stops
    dem = rt.RegisterUnaryTransitCallback(lambda a: 0 if mgr.IndexToNode(a) == 0 else 1)
    cap = math.ceil(N_STOPS / N_VANS * 1.15)
    rt.AddDimensionWithVehicleCapacity(dem, 0, [cap] * N_VANS, True, "Load")
    rt.AddDimension(cb, 0, 10 ** 9, True, "Dist")
    rt.GetDimensionOrDie("Dist").SetGlobalSpanCostCoefficient(20)
    p = pywrapcp.DefaultRoutingSearchParameters()
    p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    p.time_limit.seconds = seconds
    sol = rt.SolveWithParameters(p)
    routes = []
    for v in range(N_VANS):
        i = rt.Start(v); r = []
        while not rt.IsEnd(i):
            r.append(mgr.IndexToNode(i)); i = sol.Value(rt.NextVar(i))
        r.append(0); routes.append(r)
    return routes


def summarize(routes):
    miles = sum(route_miles(r) for r in routes)
    n = sum(len(r) - 2 for r in routes)
    van_hours = [route_miles(r) / AVG_MPH + (len(r) - 2) * MIN_PER_STOP / 60 for r in routes]
    hours = sum(van_hours)
    cost = miles * COST_PER_MILE + hours * DRIVER_PER_HOUR
    return dict(miles=miles, hours=hours, cost=cost, stops=n,
                van_miles=[route_miles(r) for r in routes], van_hours=van_hours,
                last_van_back_h=max(van_hours))


def polyline(route):
    out = []
    for a, b in zip(route, route[1:]):
        seg = [XY[n] for n in paths[(a, b)]]
        if out: seg = seg[1:]
        out.extend(seg)
    return out


def stop_marks(route):
    """cumulative miles at which each stop on the route is reached"""
    marks, acc = [], 0.0
    for a, b in zip(route, route[1:]):
        acc += D[a, b]
        if b != 0: marks.append([int(b), acc])
    return marks


base = baseline()
print("solving optimized routes...")
opt = optimized(120)
sb, so = summarize(base), summarize(opt)
for k in ("miles", "hours", "cost", "last_van_back_h"):
    print(f"{k:16s} baseline {sb[k]:8.1f}   optimized {so[k]:8.1f}   saved {100 * (1 - so[k] / sb[k]):5.1f}%")

out = dict(
    edges=[[XY[a], XY[b], d["kind"]] for a, b, d in G.edges(data=True)],
    depot=XY[depot], stops=[XY[p] for p in pts],
    baseline=dict(routes=[polyline(r) for r in base], marks=[stop_marks(r) for r in base], summary=sb),
    optimized=dict(routes=[polyline(r) for r in opt], marks=[stop_marks(r) for r in opt], summary=so),
    assumptions=dict(avg_mph=AVG_MPH, min_per_stop=MIN_PER_STOP, cost_per_mile=COST_PER_MILE,
                     driver_per_hour=DRIVER_PER_HOUR, work_days=WORK_DAYS),
    bounds=[float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())],
)
json.dump(out, open("routes.json", "w"))
print("saved routes.json")
