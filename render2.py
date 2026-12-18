"""
Animation: route maps and stats table on top, simulated terminal log below.
Usage: python render2.py          -> route_sim.mp4
       python render2.py 5 12 26  -> stills
"""
import json, math, sys, subprocess
import numpy as np
import cairocffi as cairo

R = json.load(open("routes.json"))
A = R["assumptions"]
W, H, FPS = 1080, 1920, 30

T_INTRO, T_DRIVE = 2.2, 17.5
DAY_H = max(R["baseline"]["summary"]["last_van_back_h"], R["optimized"]["summary"]["last_van_back_h"])
T_DRIVE_END = T_INTRO + T_DRIVE
T_SUM = T_DRIVE_END + 0.6
DURATION = T_SUM + 7.5

SANS, MONO = "DejaVu Sans", "DejaVu Sans Mono"
TAB = [(0.122, 0.467, 0.706), (1.0, 0.498, 0.055), (0.173, 0.627, 0.173), (0.839, 0.153, 0.157)]
FIG_BG = (0.98, 0.98, 0.97)
TERM_BG = (0.118, 0.118, 0.118)
T_GRAY, T_WHITE, T_GREEN, T_YEL, T_BLUE, T_ORG = (0.6, 0.6, 0.6), (0.86, 0.86, 0.86), (0.42, 0.75, 0.42), (0.86, 0.86, 0.6), (0.34, 0.61, 0.84), (0.81, 0.57, 0.47)

BAR_H = 64
MAP_Y, MAP_W, MAP_H = 232, 488, 650
TERM_Y = 1262
PANELS = [dict(key="baseline", x=62, title="(a) zone dispatch"),
          dict(key="optimized", x=W - 30 - MAP_W, title="(b) OR-Tools VRP")]

x0, y0, x1, y1 = R["bounds"]
S = min((MAP_W - 24) / (x1 - x0), (MAP_H - 24) / (y1 - y0))
OX = (MAP_W - (x1 - x0) * S) / 2
OY = (MAP_H - (y1 - y0) * S) / 2


def to_px(p, P): return (P["x"] + OX + (p[0] - x0) * S, MAP_Y + MAP_H - OY - (p[1] - y0) * S)


def hhmm(h):
    m = int(round(8 * 60 + h * 60)); return f"{m // 60:02d}:{m % 60:02d}"


def dur(h):
    m = int(round(h * 60)); return f"{m // 60}h {m % 60:02d}m"


# ------------------------------------------------------------- motion (same model as sim)
PAUSE_H = A["min_per_stop"] / 60
NS = len(R["stops"]) - 1
for P in PANELS:
    vans = []
    for poly, marks in zip(R[P["key"]]["routes"], R[P["key"]]["marks"]):
        pts = np.array(poly)
        cum = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
        tb, mb, arr = [0.0], [0.0], []
        for k, (s, m) in enumerate(marks):
            ta = m / A["avg_mph"] + k * PAUSE_H
            tb += [ta, ta + PAUSE_H]; mb += [m, m]; arr.append((s, ta))
        tb.append(cum[-1] / A["avg_mph"] + len(marks) * PAUSE_H); mb.append(cum[-1])
        vans.append(dict(cum=cum, px=np.array([to_px(p, P) for p in pts]), tb=np.array(tb), mb=np.array(mb),
                         arr=arr, end_h=tb[-1], miles=cum[-1], last_m=0.0))
    P["vans"] = vans
    P["arr"] = {s: (ta, vi) for vi, v in enumerate(vans) for s, ta in v["arr"]}
    P["end_h"] = max(v["end_h"] for v in vans)


def sim_h(t): return 0.0 if t < T_INTRO else min(DAY_H, (t - T_INTRO) / T_DRIVE * DAY_H)
def h_to_t(h): return T_INTRO + h / DAY_H * T_DRIVE
def vm(v, h): return float(np.interp(h, v["tb"], v["mb"]))
def pt(v, m): return (float(np.interp(m, v["cum"], v["px"][:, 0])), float(np.interp(m, v["cum"], v["px"][:, 1])))


# ------------------------------------------------------------- terminal script
sb, so = R["baseline"]["summary"], R["optimized"]["summary"]
LOG = [(0.15, [("$ ", T_GREEN), (f"python route_sim.py --stops {NS} --trucks 4", T_WHITE)]),
       (0.55, [(f"loaded street network: {len(R['edges'])} segments", T_GRAY)]),
       (0.95, [("(a) zone dispatch: 4 fixed zones, nearest-stop-next", T_GRAY)]),
       (1.35, [("(b) OR-Tools VRP: guided local search, 120s limit ... ok", T_GRAY)]),
       (1.85, [("simulating day from 08:00", T_WHITE)])]
for tag, P in (("(a)", PANELS[0]), ("(b)", PANELS[1])):
    order = sorted(ta for ta, _ in P["arr"].values())
    for n in (NS // 4, NS // 2, 3 * NS // 4):
        ta = order[n - 1]
        LOG.append((h_to_t(ta), [(f"[{hhmm(ta)}] ", T_GRAY), (tag, T_ORG if tag == "(a)" else T_BLUE), (f" {n}/{NS} delivered", T_WHITE)]))
    for vi, v in enumerate(P["vans"]):
        LOG.append((h_to_t(v["end_h"]), [(f"[{hhmm(v['end_h'])}] ", T_GRAY), (tag, T_ORG if tag == "(a)" else T_BLUE),
                                         (f" truck {vi + 1} back at depot, {v['miles']:.1f} mi", T_WHITE)]))
    LOG.append((h_to_t(P["end_h"]) + 0.01, [(f"[{hhmm(P['end_h'])}] ", T_GRAY), (tag, T_ORG if tag == "(a)" else T_BLUE),
                                             (f" all {NS} stops complete", T_GREEN)]))
pct = (1 - so["miles"] / sb["miles"]) * 100
yearly = (sb["cost"] - so["cost"]) * A["work_days"]
SUMMARY = [
    [("$ ", T_GREEN), ("python compare.py", T_WHITE)],
    [("miles          ", T_GRAY), (f"{sb['miles']:.1f} -> {so['miles']:.1f}  ", T_WHITE), (f"(-{pct:.1f}%)", T_YEL)],
    [("last truck in  ", T_GRAY), (f"{hhmm(sb['last_van_back_h'])} -> {hhmm(so['last_van_back_h'])}  ", T_WHITE),
     (f"({dur(sb['last_van_back_h'] - so['last_van_back_h'])} sooner)", T_YEL)],
    [("cost/day       ", T_GRAY), (f"${sb['cost']:.0f} -> ${so['cost']:.0f}", T_WHITE)],
    [("saved/yr 4 trucks   ", T_GRAY), (f"${yearly:,.0f}", T_GREEN)],
    [("saved/yr 100 trucks ", T_GRAY), (f"${yearly * 25:,.0f}", T_GREEN)],
]
for i, line in enumerate(SUMMARY):
    LOG.append((T_SUM + i * 0.45, line))
LOG.sort(key=lambda e: e[0])
LINE_H, TERM_PAD, TERM_LINES = 38, 30, 14


# ------------------------------------------------------------- drawing helpers
def txt(c, s, x, y, size, col, font=SANS, bold=False, align="left", alpha=1.0):
    c.select_font_face(font, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    c.set_font_size(size)
    w = c.text_extents(s)[4]
    if align == "center": x -= w / 2
    elif align == "right": x -= w
    c.set_source_rgba(*col, alpha); c.move_to(x, y); c.show_text(s)
    return w


def make_static():
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); c = cairo.Context(s)
    c.set_source_rgb(*FIG_BG); c.paint()
    # window bar
    c.set_source_rgb(0.17, 0.17, 0.17); c.rectangle(0, 0, W, BAR_H); c.fill()
    txt(c, "route_sim.py", 28, 42, 25, (0.88, 0.88, 0.88), MONO)
    # figure titles
    txt(c, f"Last-mile routing: {NS} stops, 4 trucks", 30, 122, 34, (0.1, 0.1, 0.1), bold=True)
    txt(c, f"simulated city grid | {A['avg_mph']:.0f} mph avg | {A['min_per_stop']:.0f} min/stop | depot = black square",
        30, 160, 21, (0.4, 0.4, 0.4))
    c.set_line_cap(cairo.LINE_CAP_BUTT)
    for P in PANELS:
        px = P["x"]
        txt(c, P["title"], px + MAP_W / 2, MAP_Y - 16, 25, (0.1, 0.1, 0.1), align="center")
        c.set_source_rgb(1, 1, 1); c.rectangle(px, MAP_Y, MAP_W, MAP_H); c.fill()
        c.save(); c.rectangle(px, MAP_Y, MAP_W, MAP_H); c.clip()
        for kind, g, lw in (("st", 0.84, 0.7), ("ave", 0.76, 1.0), ("diag", 0.66, 1.5)):
            c.set_source_rgb(g, g, g); c.set_line_width(lw)
            for a, b, k in R["edges"]:
                if k == kind: c.move_to(*to_px(a, P)); c.line_to(*to_px(b, P))
            c.stroke()
        c.restore()
        c.set_source_rgb(0.1, 0.1, 0.1); c.set_line_width(1.2); c.rectangle(px, MAP_Y, MAP_W, MAP_H); c.stroke()
        # ticks in miles
        for mi in range(int(math.floor(x1 - x0)) + 1):
            tx = px + OX + mi * S
            c.move_to(tx, MAP_Y + MAP_H); c.line_to(tx, MAP_Y + MAP_H + 7); c.stroke()
            txt(c, str(mi), tx, MAP_Y + MAP_H + 28, 18, (0.25, 0.25, 0.25), align="center")
        for mi in range(int(math.floor(y1 - y0)) + 1):
            ty = MAP_Y + MAP_H - OY - mi * S
            c.move_to(px, ty); c.line_to(px - 7, ty); c.stroke()
            if P is PANELS[0]: txt(c, str(mi), px - 12, ty + 6, 18, (0.25, 0.25, 0.25), align="right")
        dx, dy = to_px(R["depot"], P)
        c.set_source_rgb(0, 0, 0); c.rectangle(dx - 7, dy - 7, 14, 14); c.fill()
    txt(c, "mi", PANELS[0]["x"] - 26, MAP_Y + 12, 17, (0.4, 0.4, 0.4), align="right")
    # legend
    lx, ly = 62, MAP_Y + MAP_H + 70
    for i, col in enumerate(TAB):
        c.set_source_rgb(*col); c.set_line_width(3); c.move_to(lx, ly - 7); c.line_to(lx + 34, ly - 7); c.stroke()
        lx += 44 + txt(c, f"truck {i + 1}", lx + 44, ly, 20, (0.2, 0.2, 0.2)) + 30
    # table header
    tx = 62
    txt(c, "(a) zones", 610, 985, 24, (0.25, 0.25, 0.25), MONO, align="right")
    txt(c, "(b) VRP", 860, 985, 24, (0.25, 0.25, 0.25), MONO, align="right")
    c.set_source_rgb(0.2, 0.2, 0.2); c.set_line_width(1)
    c.move_to(tx, 1000); c.line_to(W - 62, 1000); c.stroke()
    for i, lab in enumerate(("delivered", "miles", "cost ($)", "last truck in")):
        txt(c, lab, tx, 1045 + i * 50, 26, (0.15, 0.15, 0.15), MONO)
    # terminal
    c.set_source_rgb(*TERM_BG); c.rectangle(0, TERM_Y, W, H - TERM_Y); c.fill()
    c.set_source_rgb(0.24, 0.24, 0.24); c.rectangle(0, TERM_Y, W, 40); c.fill()
    txt(c, "bash", 28, TERM_Y + 27, 19, (0.75, 0.75, 0.75), MONO)
    return s


STATIC = make_static()
TRAILS = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
TC = cairo.Context(TRAILS); TC.set_line_cap(cairo.LINE_CAP_ROUND); TC.set_line_join(cairo.LINE_JOIN_ROUND)


def advance(h):
    for P in PANELS:
        for vi, v in enumerate(P["vans"]):
            m = vm(v, h)
            if m <= v["last_m"] + 1e-9: continue
            i0, i1 = np.searchsorted(v["cum"], [v["last_m"], m])
            pts = [pt(v, v["last_m"])] + [tuple(p) for p in v["px"][i0:i1]] + [pt(v, m)]
            TC.set_source_rgba(*TAB[vi], 0.85); TC.set_line_width(2.4)
            TC.move_to(*pts[0])
            for p in pts[1:]: TC.line_to(*p)
            TC.stroke(); v["last_m"] = m


def draw_truck(c, x, y, col, face):
    """little side-view box truck centered on (x, y), facing right if face=1"""
    c.save(); c.translate(x, y - 5); c.scale(1.3 * face, 1.3)
    c.set_line_width(1.3); c.set_line_join(cairo.LINE_JOIN_ROUND)
    # cargo box
    c.rectangle(-13, -9, 17, 13); c.set_source_rgb(*col); c.fill_preserve()
    c.set_source_rgb(0.05, 0.05, 0.05); c.stroke()
    # cab
    c.move_to(4, -4); c.line_to(10, -4); c.line_to(13, 0); c.line_to(13, 4); c.line_to(4, 4); c.close_path()
    c.set_source_rgb(*col); c.fill_preserve(); c.set_source_rgb(0.05, 0.05, 0.05); c.stroke()
    # window
    c.move_to(6, -2.5); c.line_to(9.5, -2.5); c.line_to(11.3, 0); c.line_to(6, 0); c.close_path()
    c.set_source_rgb(0.85, 0.93, 1.0); c.fill()
    # wheels
    for wx in (-8, 8):
        c.arc(wx, 5, 2.8, 0, 2 * math.pi); c.set_source_rgb(0.08, 0.08, 0.08); c.fill()
        c.arc(wx, 5, 1.1, 0, 2 * math.pi); c.set_source_rgb(0.8, 0.8, 0.8); c.fill()
    c.restore()


def frame(t):
    h = sim_h(t); advance(h)
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); c = cairo.Context(s)
    c.set_source_surface(STATIC); c.paint()
    c.set_source_surface(TRAILS); c.paint()
    driving = t >= T_INTRO
    txt(c, f"t = {hhmm(h)}", W - 28, 42, 25, (0.88, 0.88, 0.88) if driving else (0.5, 0.5, 0.5), MONO, align="right")

    vals = []
    for P in PANELS:
        c.save(); c.rectangle(P["x"], MAP_Y, MAP_W, MAP_H); c.clip()
        c.set_line_width(1)
        for si, sp in enumerate(R["stops"][1:], start=1):
            ta, vi = P["arr"][si]; x, y = to_px(sp, P)
            if driving and h >= ta:
                c.set_source_rgb(*TAB[vi]); c.arc(x, y, 3.0, 0, 2 * math.pi); c.fill_preserve()
                c.set_source_rgb(0.1, 0.1, 0.1); c.stroke()
            else:
                c.set_source_rgb(1, 1, 1); c.arc(x, y, 2.7, 0, 2 * math.pi); c.fill_preserve()
                c.set_source_rgb(0.2, 0.2, 0.2); c.stroke()
        if driving:
            for vi, v in enumerate(P["vans"]):
                if h >= v["end_h"]: continue
                m = vm(v, h)
                x, y = pt(v, m)
                dx = pt(v, min(v["miles"], m + 0.03))[0] - pt(v, max(0, m - 0.03))[0]
                if abs(dx) > 0.5: v["face"] = 1 if dx > 0 else -1
                draw_truck(c, x, y, TAB[vi], v.get("face", 1))
        c.restore()
        delivered = sum(1 for ta, _ in P["arr"].values() if driving and h >= ta)
        miles = sum(vm(v, h) for v in P["vans"]) if driving else 0.0
        dh = sum(min(h, v["end_h"]) for v in P["vans"]) if driving else 0.0
        cost = miles * A["cost_per_mile"] + dh * A["driver_per_hour"]
        done = driving and h >= P["end_h"] - 1e-6
        vals.append((f"{delivered}/{NS}", f"{miles:.1f}", f"{cost:,.0f}", hhmm(P["end_h"]) if done else "--"))
    for col_x, v in zip((610, 860), vals):
        for i, s_ in enumerate(v):
            colr = (0.1, 0.1, 0.1)
            txt(c, s_, col_x, 1045 + i * 50, 26, colr, MONO, bold=(i == 3 and s_ != "--"), align="right")

    # terminal
    shown = [e for e in LOG if e[0] <= t]
    shown = shown[-TERM_LINES:]
    y = TERM_Y + 40 + TERM_PAD + 18
    for _, segs in shown:
        x = 28
        for s_, col in segs:
            x += txt(c, s_, x, y, 24, col, MONO)
        y += LINE_H
    if int(t * 2) % 2 == 0:  # cursor
        c.set_source_rgb(*T_WHITE); c.rectangle(28, y - 20, 13, 24); c.fill()
    s.flush()
    return s


def reset():
    TC.set_operator(cairo.OPERATOR_CLEAR); TC.paint(); TC.set_operator(cairo.OPERATOR_OVER)
    for P in PANELS:
        for v in P["vans"]: v["last_m"] = 0.0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        for sec in map(float, sys.argv[1:]):
            reset()
            for f in range(0, int(sec * FPS), 3): frame(f / FPS)
            frame(sec).write_to_png(f"v2_{sec:05.1f}.png"); print("wrote", sec)
        sys.exit()
    n = int(DURATION * FPS)
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                           "-pix_fmt", "yuv420p", "-movflags", "+faststart", "route_sim.mp4"], stdin=subprocess.PIPE)
    for f in range(n):
        s = frame(f / FPS); ff.stdin.write(bytes(s.get_data()))
        if f == n - 1: s.write_to_png("route_sim_cover.png")
    ff.stdin.close(); ff.wait(); print("done", DURATION)
