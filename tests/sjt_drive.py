"""End-to-end tests for SJT driven by real X input events (XTEST).

Run from a desktop session:  python3 tests/sjt_drive.py ["path/to/SJT file"]
Takes over the mouse and keyboard for ~5 minutes (SJT_N=0 skips the 100-serial
volume run and takes ~1 minute; SJT_N=300 runs a bigger shift). Needs libXtst (and grim for
failure screenshots). The app runs unmodified; sjt_probe.py only reports its state.
"""
import ctypes, json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "..", "SJT 1.1")
OUT = tempfile.mkdtemp(prefix="sjt-test-")
WORK = os.path.join(OUT, "run")
STATE = os.path.join(WORK, "state.json")
SHOTS = os.path.join(OUT, "shots")

x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
xt = ctypes.cdll.LoadLibrary("libXtst.so.6")
x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XStringToKeysym.restype = ctypes.c_ulong
x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
for f in (xt.XTestFakeKeyEvent, xt.XTestFakeButtonEvent, xt.XTestFakeMotionEvent):
    f.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * (3 if f is xt.XTestFakeMotionEvent else 2) + [ctypes.c_ulong]
x11.XFlush.argtypes = [ctypes.c_void_p]
dpy = x11.XOpenDisplay(os.environ.get("DISPLAY", ":0").encode())
assert dpy, "cannot open X display"

def kc(name):
    return x11.XKeysymToKeycode(dpy, x11.XStringToKeysym(name.encode()))

def key(name, mods=(), hold=0.03):
    for m in mods: xt.XTestFakeKeyEvent(dpy, kc(m), 1, 0)
    xt.XTestFakeKeyEvent(dpy, kc(name), 1, 0); x11.XFlush(dpy); time.sleep(hold)
    xt.XTestFakeKeyEvent(dpy, kc(name), 0, 0)
    for m in reversed(mods): xt.XTestFakeKeyEvent(dpy, kc(m), 0, 0)
    x11.XFlush(dpy); time.sleep(0.05)

SYM = {" ": "space", ",": "comma", "-": "minus", "\n": "Return"}
def type_text(s):
    for ch in s:
        if ch.isupper(): key(ch.lower(), ("Shift_L",), hold=0.01)
        else: key(SYM.get(ch, ch), hold=0.01)

def click(x, y, mods=()):
    xt.XTestFakeMotionEvent(dpy, -1, int(x), int(y), 0); x11.XFlush(dpy); time.sleep(0.08)
    for m in mods: xt.XTestFakeKeyEvent(dpy, kc(m), 1, 0)
    xt.XTestFakeButtonEvent(dpy, 1, 1, 0); x11.XFlush(dpy); time.sleep(0.04)
    xt.XTestFakeButtonEvent(dpy, 1, 0, 0)
    for m in mods: xt.XTestFakeKeyEvent(dpy, kc(m), 0, 0)
    x11.XFlush(dpy); time.sleep(0.15)

def wheel(x, y, down=True, clicks=1):
    """Real mouse-wheel notches (X11 buttons 4/5) over a point."""
    xt.XTestFakeMotionEvent(dpy, -1, int(x), int(y), 0); x11.XFlush(dpy); time.sleep(0.05)
    for _ in range(clicks):
        b = 5 if down else 4
        xt.XTestFakeButtonEvent(dpy, b, 1, 0); xt.XTestFakeButtonEvent(dpy, b, 0, 0)
        x11.XFlush(dpy); time.sleep(0.02)
    time.sleep(0.2)

CLIP_OWNER = r"""
import sys, tkinter as tk
r = tk.Tk(); r.withdraw(); r.clipboard_clear(); r.clipboard_append(sys.stdin.read())
r.after(int(sys.argv[1]) * 1000, r.destroy); r.mainloop()
"""
def put_on_clipboard(text, seconds=20):
    """Own the X clipboard from a helper process (like copying a column in Excel)."""
    p = subprocess.Popen([sys.executable, "-c", CLIP_OWNER, str(seconds)], stdin=subprocess.PIPE, text=True)
    p.stdin.write(text); p.stdin.close(); time.sleep(0.8)
    return p

def state():
    for _ in range(40):
        try:
            with open(STATE) as f: return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError): time.sleep(0.05)
    raise RuntimeError("no state")

def fresh(dt=0.15):
    time.sleep(dt); return state()

def widget(text=None, cls=None):
    for w in state()["widgets"]:
        if w["geom"] and (text is None or (w["text"] or "").startswith(text)) and (cls is None or w["cls"] == cls):
            return w
    raise LookupError(f"widget {text!r}/{cls!r} not visible")

def click_widget(text=None, cls=None, mods=()):
    x, y, w, h = widget(text, cls)["geom"]; click(x + w / 2, y + h / 2, mods)

def wait_for(pred, timeout=5, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        s = state()
        try:
            if pred(s): return s
        except (KeyError, TypeError): pass
        time.sleep(0.05)
    raise TimeoutError(f"timed out waiting for {what}")

def dialog_open(s, title):
    return any(t["title"] == title and t["mapped"] for t in s["toplevels"])

def click_row(idx, mods=()):
    s = state(); r = s["rows"][idx]; bx, by, bw, bh = r["bbox"]; tx, ty = s["tree_root"]
    click(tx + bx + 40, ty + by + bh / 2, mods)

space_times = []   # when each Space went down, to compare against logged stage times
def space():
    space_times.append(time.monotonic()); key("space"); time.sleep(0.35)   # stay outside the 300ms debounce

# ---------------------------------------------------------------- harness
results, proc = [], None
EXPECT_FAIL = False   # set by the self-check while it deliberately hides SJT
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else ("EXPECTED FAIL " if EXPECT_FAIL else "FAIL ")) + name + (f"  [{detail}]" if detail and not cond else ""), flush=True)
    if not cond and not name.startswith("[screen]"): shot(name)

# ---------------------------------------------------------------- what a human can see
# The input above goes straight into XWayland, so it reaches the app even if the compositor
# is not showing its window. These checks read the real screen (grim) and fail when what the
# app reports is not what is drawn there. Every checkpoint is saved for a person to look at.
import io
from PIL import Image

gallery = []   # (file, caption, [(check name, ok, detail)])

def shot(name, caption=None, checks=None):
    os.makedirs(SHOTS, exist_ok=True)
    fn = f"{len(gallery) + 1:03d}_" + "".join(c if c.isalnum() else "_" for c in name)[:50] + ".jpg"
    r = subprocess.run(["grim", "-t", "ppm", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:   # never carry on without the picture
        raise RuntimeError(f"screenshot failed: {r.stderr.decode().strip()}")
    Image.open(io.BytesIO(r.stdout)).convert("RGB").save(os.path.join(SHOTS, fn), quality=80)
    gallery.append((fn, caption or ("FAILED: " + name), checks or []))
    write_gallery()

def write_gallery():
    import html
    parts = ["<!doctype html><meta charset=utf-8><title>SJT test screenshots</title>",
             "<style>body{font:15px sans-serif;background:#222;color:#eee;margin:20px}"
             "figure{margin:0 0 28px}img{width:100%;max-width:1200px;border:1px solid #555}"
             ".ok{color:#6c6}.bad{color:#f66}</style><h1>SJT test screenshots</h1>"]
    for fn, cap, checks in gallery:
        lines = "".join(f"<div class={'ok' if ok else 'bad'}>{'✔' if ok else '✘'} {html.escape(n)}"
                        f"{'' if ok else ' — ' + html.escape(str(d))}</div>" for n, ok, d in checks)
        parts.append(f"<figure><h3>{html.escape(fn[:3])}. {html.escape(cap)}</h3>{lines}"
                     f"<a href='{fn}'><img src='{fn}' loading=lazy></a></figure>")
    with open(os.path.join(SHOTS, "index.html"), "w") as f:
        f.write("\n".join(parts))

def grab(geom):
    x, y, w, h = geom
    r = subprocess.run(["grim", "-g", f"{x},{y} {w}x{h}", "-t", "ppm", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(f"screen capture failed: {r.stderr.decode().strip()}")
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")

def rgb(hexcol):
    h = hexcol.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

def frac(img, colour, tol=24):
    want = rgb(colour) if isinstance(colour, str) else colour
    px = list(img.getdata())
    return sum(1 for p in px if all(abs(a - b) <= tol for a, b in zip(p, want))) / max(1, len(px))

def wgeom(path):
    return next((w["geom"] for w in state()["widgets"] if w["path"] == path), None)

def seen(caption, table=False, save=True):
    """Check the real screen shows what the app reports; save a screenshot for a person."""
    s = state(); checks = []
    def c(name, ok, detail=""):
        checks.append((name, bool(ok), detail)); check("[screen] " + name, ok, detail)
    if "ui" in s:
        bg, status = s["ui"]["bg"], s["ui"]["status"]
        fg = wgeom(".!frame")
        f = frac(grab(fg), bg) if fg else 0
        c(f"display shows {status} colour {bg}", f >= 0.6, f"{f:.0%} of display area matched")
        tg = wgeom(".!frame.!label2")
        fgc = s["ui"].get("timer_fg") or "#00ff00"
        g = frac(grab(tg), fgc, tol=40) if tg else 0
        c(f"timer digits '{s['ui']['timer']}' drawn in {fgc}", g >= 0.02, f"{g:.1%} pixels in {fgc}")
        if table:
            tv = next((w["geom"] for w in s["widgets"] if w["cls"] == "Treeview"), None)
            img = grab(tv) if tv else None
            sel = s["ui"].get("sel_bg") or "#4a6984"
            t = (frac(img, "#ffffff", 8) + (frac(img, sel, 16) if s["selection"] else 0)) if img else 0
            c(f"table drawn ({len(s['rows'])} rows, {len(s['selection'])} selected)", t >= 0.7, f"{t:.0%} table pixels")
    if save:
        shot(caption, caption, checks)
    return all(ok for _, ok, _ in checks)

# ---------------------------------------------------------------- starting SJT
# Known Raspberry Pi desktop bug (labwc + XWayland, not SJT, and not present on Windows): now and
# then a newly shown X11 window is mapped in X but never drawn, so the app runs where nobody can
# see it. Measured at ~20-25% of SJT launches; the original SJT does it too. We check the real
# screen after every launch, and if the desktop lost the window we say so, screenshot it, and
# start SJT again (up to 3 times). A window that vanishes AFTER it was shown still fails seen().
MAX_TRIES = 3
relaunches = []

def _start_process():
    global proc
    stop()
    shutil.rmtree(WORK, ignore_errors=True); os.makedirs(WORK)
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "sjt_probe.py"), APP, STATE], cwd=WORK,
                            stdout=open(os.path.join(WORK, "app.log"), "w"), stderr=subprocess.STDOUT)

def _drawn(path, colour, need, timeout=2.5):
    """True once the widget's screen area really shows its colour."""
    end = time.time() + timeout
    while time.time() < end:
        g = wgeom(path)
        if g and frac(grab(g), colour) >= need:
            return True
        time.sleep(0.25)
    return False

def _desktop_lost(what):
    relaunches.append(what)
    print(f"NOTE  desktop lost the new {what} window (labwc/XWayland bug, Pi only) - "
          f"screenshotted, relaunching SJT", flush=True)
    shot("desktop_lost_" + what, f"NOTE: the Pi desktop lost the new {what} window - SJT relaunched")

def launch():
    """Start SJT and wait until its setup dialog is really on screen."""
    for _ in range(MAX_TRIES):
        _start_process()
        wait_for(lambda s: any(w["text"] == "Simple Batch (Increment)" for w in s["widgets"] if w["geom"]),
                 what="setup dialog"); time.sleep(0.4)
        if _drawn(".!toplevel", "#1a1a1a", 0.3):
            return
        _desktop_lost("Job Setup")
    raise RuntimeError(f"desktop lost the setup window {MAX_TRIES} times in a row")

def open_main(setup_steps, timeout=5):
    """Start SJT, run setup_steps (real clicks/typing in the setup dialog), and wait until the
    main window is really on screen. Starts over if the desktop lost the main window."""
    for _ in range(MAX_TRIES):
        launch()
        setup_steps()
        wait_for(lambda s: "engine" in s, timeout=timeout, what="main window")
        if _drawn(".!frame", state()["ui"]["bg"], 0.6):
            time.sleep(0.3)
            return state()
        _desktop_lost("main")
    raise RuntimeError(f"desktop lost the main window {MAX_TRIES} times in a row")

def stop():
    global proc
    if proc and proc.poll() is None:
        proc.terminate(); proc.wait(5)
    proc = None

def section(t): print(f"\n== {t}", flush=True)

def num(v): return float(v.rstrip("s"))

# ---------------------------------------------------------------- tests
def test_empty_list_warning():
    section("Setup: Serialized List with empty box")
    launch()
    click_widget("Serialized List")
    s = wait_for(lambda s: dialog_open(s, "Warning"), what="warning dialog")
    check("empty serial list shows Warning", True)
    key("Return")
    s = wait_for(lambda s: not dialog_open(s, "Warning"), what="warning closed")
    check("setup dialog still open after warning", any(w["text"] == "Simple Batch (Increment)" and w["geom"] for w in s["widgets"]))

def test_serial_workflow():
    section("Serialized workflow")
    def setup():
        click_widget(cls="Text")
        type_text("001, 002\n003")
        click_widget("Serialized List")
    open_main(setup)
    time.sleep(0.2); s = state()
    sw, sh = s["screen"]
    for label in ("⏸ PAUSE", "EXPORT CSV"):
        x, y, w, h = widget(label)["geom"]
        check(f"{label} button fully on screen", x >= 0 and y >= 0 and x + w <= sw and y + h <= sh, (x, y, w, h, sw, sh))
    check("queue parsed from typed list", s["engine"]["queue"] == ["001", "002", "003"], s["engine"]["queue"])
    check("active serial shows 001", s["ui"]["serial"] == "001", s["ui"]["serial"])
    check("starts READY", s["ui"]["status"] == "READY", s["ui"]["status"])
    seen("Main window after pasting 001, 002, 003 - READY")
    check("idle display shows 0:00.0 and 0.0 s", (s["ui"]["timer"], s["ui"]["timer_s"]) == ("0:00.0", "0.0 s"),
          (s["ui"]["timer"], s["ui"]["timer_s"]))

    space(); s = state()
    check("Space -> LOADING", s["engine"]["state"] == "LOADING" and s["ui"]["status"] == "LOADING", s["ui"]["status"])
    seen("Space pressed once: LOADING 001")
    time.sleep(0.6); space(); s = state()
    check("Space -> RUNNING", s["ui"]["status"] == "RUNNING", s["ui"]["status"])
    seen("Second Space: RUNNING 001")
    time.sleep(0.6); space(); s = state()
    check("Space -> UNLOADING", s["ui"]["status"] == "UNLOADING", s["ui"]["status"])
    seen("Third Space: UNLOADING 001")
    time.sleep(0.6); space(); s = state()
    check("Space -> row logged, READY", s["ui"]["status"] == "READY" and len(s["rows"]) == 1, s["ui"]["status"])
    seen("Fourth Space: 001 logged in the table, next serial 002", table=True)
    vals = s["rows"][0]["values"] if s["rows"] else []
    check("logged serial keeps leading zeros ('001')", vals[:1] == ["001"], vals)
    if vals:
        l, r, u, t = map(num, vals[1:])
        gaps = [b - a for a, b in zip(space_times[-4:], space_times[-3:])]
        check("stage times match the real gaps between Space presses (±0.15s)",
              all(abs(x - g) <= 0.15 for x, g in zip((l, r, u), gaps)), (vals, [round(g, 2) for g in gaps]))
        check("total = load+run+unload", abs(t - (l + r + u)) < 0.15, vals)
    check("next serial 002, queue shows 2", s["ui"]["serial"] == "002" and s["ui"]["queue"].endswith("2"), (s["ui"]["serial"], s["ui"]["queue"]))

    section("Debounce")
    key("space"); time.sleep(0.1); key("space"); time.sleep(0.4); s = state()
    check("two Spaces 100ms apart advance only once", s["engine"]["state"] == "LOADING", s["engine"]["state"])

    section("Pause")
    space(); s = state()  # -> RUNNING
    key("p"); time.sleep(0.2); s1 = state(); time.sleep(1.0); s2 = state()
    check("P pauses: status PAUSED, yellow", s1["ui"]["status"] == "PAUSED" and s1["ui"]["bg"] == "#f1c40f", s1["ui"]["status"])
    seen("P pressed during RUNNING 002: PAUSED (yellow)", save=False)
    check("timer frozen while paused", s1["ui"]["timer"] == s2["ui"]["timer"], (s1["ui"]["timer"], s2["ui"]["timer"]))
    seen(f"Still paused 1s later - timer frozen at {s2['ui']['timer']}")
    time.sleep(0.2); key("space"); time.sleep(0.4); s = state()
    check("Space ignored while paused", s["engine"]["state"] == "RUNNING" and s["engine"]["paused"], s["engine"])
    key("P", ("Shift_L",)); time.sleep(0.6); s = state()
    check("Shift+P resumes", not s["engine"]["paused"] and s["ui"]["status"] == "RUNNING", s["ui"]["status"])
    seen("Shift+P: resumed, RUNNING again (green)", save=False)
    click_widget("⏸ PAUSE"); time.sleep(0.3); s = state()
    check("PAUSE button pauses", s["engine"]["paused"], s["engine"])
    seen("PAUSE button clicked: PAUSED")
    click_widget("⏸ PAUSE"); time.sleep(0.3); s = state()
    check("PAUSE button resumes", not s["engine"]["paused"], s["engine"])

    section("P then Space quickly")
    key("p"); time.sleep(0.4); key("p"); time.sleep(0.1); key("space"); time.sleep(0.4); s = state()
    check("Space 100ms after un-pausing is accepted", s["engine"]["state"] == "UNLOADING", s["engine"]["state"])
    if s["engine"]["state"] != "UNLOADING": space()
    space(); s = state()
    check("second batch logged (002)", len(s["rows"]) == 2 and s["rows"][0]["values"][0] == "002", [r["values"] for r in s["rows"]])

    section("Auto-Start")
    click_widget("Auto-Start"); time.sleep(0.3); s = state()
    check("Auto-Start checkbox ticked by click", s["ui"]["auto"], s["ui"])
    for _ in range(4): space()
    s = state()
    check("queue finished -> COMPLETE", s["ui"]["serial"] == "COMPLETE", s["ui"]["serial"])
    check("3 rows logged", len(s["rows"]) == 3, len(s["rows"]))
    check("no auto-start after last serial", s["engine"]["state"] == "IDLE", s["engine"]["state"])
    seen("All 3 serials done: COMPLETE, 3 rows in the table", table=True)

    key("space")
    s = wait_for(lambda s: dialog_open(s, "Job Done"), what="Job Done dialog")
    check("Space after COMPLETE shows 'Job Done'", True)
    seen("Space after COMPLETE: 'Job Done' message on screen")
    key("Return"); wait_for(lambda s: not dialog_open(s, "Job Done"), what="Job Done closed")

    section("Copy rows")
    time.sleep(0.4)
    # table is newest first: row0=003, row1=002, row2=001; select 003 then ctrl-click 001
    click_row(0); click_row(2, ("Control_L",)); time.sleep(0.2)
    s = state()
    check("click + Ctrl-click selects 2 rows", len(s["selection"]) == 2, s["selection"])
    seen("Rows 003 and 001 selected (click + Ctrl-click) before Ctrl+C", table=True)
    key("c", ("Control_L",)); time.sleep(0.3); s = state()
    clip = s["clipboard"] or ""
    lines = clip.split("\n")
    check("Ctrl+C put 2 rows on clipboard", len(lines) == 2, repr(clip))
    firsts = [l.split("\t")[0] for l in lines]
    check("clipboard rows in chronological order (001 before 003, per README)", firsts == ["001", "003"], firsts)

    section("Export")
    click_widget("EXPORT CSV")
    s = wait_for(lambda s: dialog_open(s, "Done"), what="export Done dialog")
    time.sleep(0.3); seen("EXPORT CSV clicked: 'Exported to production_log.csv' message")
    key("Return"); time.sleep(0.3)
    p = os.path.join(WORK, "production_log.csv")
    rows = open(p).read().splitlines() if os.path.exists(p) else []
    check("production_log.csv written with header + 3 rows", len(rows) == 4, rows)
    check("CSV keeps serial '001'", any(r.startswith("001,") for r in rows), rows)
    check("CSV rows oldest first (001, 002, 003)", [r.split(",")[0] for r in rows[1:]] == ["001", "002", "003"], rows)

def test_simple_mode():
    section("Simple Batch mode")
    open_main(lambda: click_widget("Simple Batch"))
    s = state()
    check("simple mode starts at serial 1", s["ui"]["serial"] == "1", s["ui"]["serial"])
    for _ in range(4): space()
    s = state()
    check("simple mode increments to 2", s["ui"]["serial"] == "2" and len(s["rows"]) == 1, s["ui"]["serial"])
    seen("Simple mode: batch 1 logged, active serial 2", table=True)
    key("p"); time.sleep(0.4); s = state()
    check("P in READY does nothing", not s["engine"]["paused"] and s["ui"]["status"] == "READY", s["ui"]["status"])

def test_volume(n):
    """A realistic shift: n serials pasted from a spreadsheet, random stage lengths,
    pauses, Auto-Start switched on midway, then bulk select/copy/export by mouse."""
    import random
    rnd = random.Random(7)
    section(f"Volume: {n} serials pasted from a spreadsheet")
    serials = [f"SN24-{i:05d}" for i in range(1, n + 1)]
    def setup():
        clip = put_on_clipboard("\r\n".join(serials) + "\r\n")   # Excel-style CRLF column
        click_widget(cls="Text"); key("v", ("Control_L",)); time.sleep(0.5)
        clip.terminate()
        click_widget("Serialized List")
    open_main(setup)
    s = state()
    check(f"all {n} pasted serials queued in order", s["engine"]["queue"] == serials,
          f"{len(s['engine']['queue'])} queued, first {s['engine']['queue'][:2]}")
    check("queue label shows full count", s["ui"]["queue"].endswith(str(n)), s["ui"]["queue"])
    seen(f"{n} serials pasted from the clipboard - queue shows {n}")

    expected = {}           # serial -> [load, run, unload] measured between real key presses
    worst = 0.0
    t0 = time.time()
    auto = False
    for i, sn in enumerate(serials):
        if not auto and i == n // 2:
            click_widget("Auto-Start"); time.sleep(0.3); auto = True
        presses = []
        if not (auto and i > n // 2):          # with Auto-Start, LOADING begins on its own
            key("space"); presses.append(time.monotonic()); time.sleep(0.32)
        else:
            presses.append(last_press)          # loading started at the previous final press
        paused_for = [0.0, 0.0, 0.0]
        for stage in range(3):
            time.sleep(rnd.uniform(0.0, 0.5))
            if rnd.random() < 0.08:             # occasional stoppage mid-stage
                key("p"); p0 = time.monotonic(); time.sleep(rnd.uniform(0.4, 1.0)); key("p")
                paused_for[stage] = time.monotonic() - p0; time.sleep(0.32)
            key("space"); presses.append(time.monotonic()); time.sleep(0.32)
        last_press = presses[-1]
        expected[sn] = [presses[k + 1] - presses[k] - paused_for[k] for k in range(3)]
        if (i + 1) % 25 == 0:
            print(f"   {i + 1}/{n} batches ({time.time() - t0:.0f}s)", flush=True)
            seen(f"Volume run: {i + 1} of {n} batches done", table=True)
    time.sleep(0.4); s = state()

    rows = s["rows"]
    check(f"{n} rows logged", len(rows) == n, len(rows))
    check("queue ends COMPLETE / 0 remaining", s["ui"]["serial"] == "COMPLETE" and s["ui"]["queue"].endswith(" 0"), (s["ui"]["serial"], s["ui"]["queue"]))
    check("table newest first, every serial once", [r["values"][0] for r in rows] == serials[::-1],
          [r["values"][0] for r in rows[:3]])
    bad_t, bad_sum = [], []
    for r in rows:
        sn, *t = r["values"]; t = [num(v) for v in t]
        err = max(abs(a - b) for a, b in zip(t[:3], expected.get(sn, [0, 0, 0])))
        worst = max(worst, err)
        if err > 0.2: bad_t.append((sn, t[:3], [round(x, 2) for x in expected.get(sn, [])]))
        if abs(t[3] - sum(t[:3])) > 0.16: bad_sum.append((sn, t))
    check(f"stage times match real key-press gaps within 0.2s (worst {worst:.2f}s)", not bad_t, bad_t[:3])
    check("every total = load+run+unload (±rounding)", not bad_sum, bad_sum[:3])

    section("Volume: select all by mouse, copy, export")
    click_row(0)                                   # newest at top
    tx, ty = s["tree_root"]; bx, by, bw, bh = rows[0]["bbox"]
    for _ in range(40):                            # scroll to the bottom with the wheel
        wheel(tx + 200, ty + by + 60, down=True, clicks=5)
        if state()["rows"][-1]["bbox"]: break
    s = state()
    check("wheel scrolls oldest row into view", s["rows"][-1]["bbox"] is not None)
    click_row(len(rows) - 1, ("Shift_L",)); time.sleep(0.3); s = state()
    check(f"click + Shift-click selects all {n}", len(s["selection"]) == n, len(s["selection"]))
    seen(f"All {n} rows selected, scrolled to the oldest", table=True)
    key("c", ("Control_L",)); time.sleep(0.5); s = state()
    lines = (s["clipboard"] or "").split("\n")
    check(f"clipboard has {n} lines, oldest first, serials intact",
          [l.split("\t")[0] for l in lines] == serials, lines[:2])
    check("clipboard values match table", sorted(l.split("\t") for l in lines) == sorted(r["values"] for r in rows))

    click_widget("EXPORT CSV")
    wait_for(lambda s: dialog_open(s, "Done"), what="export Done dialog"); key("Return"); time.sleep(0.3)
    import csv as _csv
    with open(os.path.join(WORK, "production_log.csv"), newline="") as f:
        data = list(_csv.reader(f))
    check(f"CSV has header + {n} rows, oldest first", len(data) == n + 1 and [d[0] for d in data[1:]] == serials,
          (len(data), data[1:3]))
    check("CSV values match table", sorted(data[1:]) == sorted(r["values"] for r in rows))

if __name__ == "__main__":
    try:
        n = int(os.environ.get("SJT_N", "100"))   # SJT_N=0 skips the volume run
        tests = [test_empty_list_warning, test_serial_workflow, test_simple_mode]
        if n: tests.append(lambda: test_volume(n))
        for t in tests:
            try: t()
            except Exception as e:
                check(f"{getattr(t, '__name__', 'test')} crashed: {type(e).__name__}: {e}", False); shot(getattr(t, "__name__", "test"))
    finally:
        stop()
    passed = sum(ok for _, ok, _ in results)
    if relaunches:
        print(f"\nNOTE  the Pi desktop lost SJT's new window {len(relaunches)} time(s) at launch "
              f"({', '.join(relaunches)}); SJT was relaunched each time - see the gallery")
    print(f"\n{passed}/{len(results)} passed" + ("" if passed == len(results) else f"  (screenshots: {SHOTS})"))
    for n, ok, d in results:
        if not ok: print(f"  FAIL {n}  {d}")
    if gallery: print(f"Screenshots for review: {os.path.join(SHOTS, 'index.html')}")
    sys.exit(0 if passed == len(results) else 1)
