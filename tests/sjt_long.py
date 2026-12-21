"""Long-running SJT tests, driven by real X input like sjt_drive.py.

  python3 tests/sjt_long.py ["path/to/SJT file"]

Part A, long stages: one batch with Load 2 min, Run 10 min (with a 3 min pause inside), Unload 2 min.
  The on-screen timer is compared with an independent clock every 30s.
Part B, long shift: 1000 batches back to back with Auto-Start, then select all / copy / export.
  Memory, CPU and UI responsiveness are recorded every 100 batches.

Env: SJT_STAGE_SCALE (default 1.0; 0.1 makes Part A ~1.5 min), SJT_BATCHES (default 1000; 0 skips B),
     SJT_SKIP_A=1 skips Part A. Takes the mouse and keyboard for the whole run (~35 min by default).
"""
import csv, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sjt_drive as d

SCALE = float(os.environ.get("SJT_STAGE_SCALE", "1.0"))
BATCHES = int(os.environ.get("SJT_BATCHES", "1000"))
GAP = 0.33          # just over the 300ms debounce
TOL = 0.2           # seconds


def sample_timer(stage_start, paused_total):
    """Read the on-screen timer and what it should say at the moment the probe captured it."""
    s = d.state()
    shown = clock_to_seconds(s["ui"]["timer"])
    small = float(s["ui"]["timer_s"].rstrip(" s"))
    if abs(shown - small) > 0.051:
        d.check(f"clock {s['ui']['timer']} agrees with seconds line {s['ui']['timer_s']}", False)
    expected = s["t"] - stage_start - paused_total
    return s, shown, expected


def clock_to_seconds(text):
    """'9:59.9' or '1:05:00.0' -> seconds."""
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def timer_fits(s):
    w = {x["path"]: x for x in s["widgets"]}
    lbl = next(x for x in s["widgets"] if x["cls"] == "Label" and x["text"] == s["ui"]["timer"] and x["geom"])
    frame = w[lbl["path"].rsplit(".", 1)[0]]
    lx, ly, lw, lh = lbl["geom"]; fx, fy, fw, fh = frame["geom"]
    return lx >= fx and lx + lw <= fx + fw, (lbl["geom"], frame["geom"])


def hold_stage(name, minutes, stage_start, pause_at=None, pause_min=0.0):
    """Wait out a stage, checking the timer every 30s; optionally pause partway through.
    Returns seconds spent paused."""
    paused_total = 0.0
    end = stage_start + minutes * 60 + pause_min * 60
    worst = 0.0
    paused_ok = True
    did_pause = pause_at is None
    while time.monotonic() < end:
        now = time.monotonic()
        if not did_pause and now - stage_start >= pause_at * 60:
            d.key("p"); p0 = time.monotonic(); time.sleep(0.5)
            frozen = d.state()["ui"]["timer"]
            while time.monotonic() - p0 < pause_min * 60:
                time.sleep(min(30, pause_min * 60 - (time.monotonic() - p0)))
                s = d.state()
                if s["ui"]["timer"] != frozen or s["ui"]["status"] != "PAUSED":
                    paused_ok = False
            d.key("p"); paused_total = time.monotonic() - p0
            did_pause = True
            d.check(f"{name}: timer frozen for the whole {pause_min * 60:.0f}s pause", paused_ok)
            d.seen(f"{name}: end of the {pause_min * 60:.0f}s pause, clock still {frozen}")
            time.sleep(GAP)
            continue
        time.sleep(min(30, max(0.05, end - time.monotonic())))
        s, shown, expected = sample_timer(stage_start, paused_total)
        worst = max(worst, abs(shown - expected))
        d.seen(f"{name} stage, {s['ui']['timer']} on the clock", save=False)
    d.check(f"{name}: on-screen timer within {TOL}s of real time over {minutes * 60:.0f}s (worst {worst:.2f}s)",
            worst <= TOL, worst)
    return paused_total


def part_a():
    d.section(f"Long stages (scale {SCALE})")
    def setup():
        d.click_widget(cls="Text"); d.type_text("LONG-1")
        d.click_widget("Serialized List")
    d.open_main(setup)

    load_m, run_m, unload_m = 2 * SCALE, 10 * SCALE, 2 * SCALE
    pause_m = 3 * SCALE
    t = []
    d.key("space"); t.append(time.monotonic()); time.sleep(GAP)
    hold_stage("Load", load_m, t[0])
    d.key("space"); t.append(time.monotonic()); time.sleep(GAP)
    paused = hold_stage("Run", run_m, t[1], pause_at=run_m / 2, pause_min=pause_m)
    s = d.state()
    fits, info = timer_fits(s)
    d.check(f"timer text '{s['ui']['timer']}' fits inside the display", fits, info)
    d.check(f"big clock is M:SS.s ('{s['ui']['timer']}') with seconds line ('{s['ui']['timer_s']}')",
            s["ui"]["timer"].count(":") == 1 and s["ui"]["timer_s"].endswith(" s"), s["ui"])
    d.seen(f"Run stage after {run_m:.0f} min + {pause_m:.0f} min pause: clock {s['ui']['timer']}")
    d.key("space"); t.append(time.monotonic()); time.sleep(GAP)
    hold_stage("Unload", unload_m, t[2])
    d.key("space"); t.append(time.monotonic()); time.sleep(0.5)

    s = d.state()
    row = s["rows"][0]["values"] if s["rows"] else None
    d.check("long batch logged", row is not None and row[0] == "LONG-1", row)
    d.seen("Long batch LONG-1 logged in the table", table=True)
    if row:
        got = [d.num(v) for v in row[1:]]
        want = [t[1] - t[0], t[2] - t[1] - paused, t[3] - t[2]]
        err = max(abs(a - b) for a, b in zip(got[:3], want))
        d.check(f"logged Load/Run/Unload match real time, pause excluded (worst {err:.2f}s)", err <= TOL,
                (got, [round(x, 1) for x in want]))
        d.check("total = sum of stages", abs(got[3] - sum(got[:3])) <= 0.16, got)


def proc_stats(pid, last=[None]):
    with open(f"/proc/{pid}/status") as f:
        rss = next(int(l.split()[1]) for l in f if l.startswith("VmRSS"))
    with open(f"/proc/{pid}/stat") as f:
        parts = f.read().rsplit(")", 1)[1].split()
    cpu_s = (int(parts[11]) + int(parts[12])) / os.sysconf("SC_CLK_TCK")
    now = time.monotonic()
    pct = None
    if last[0]:
        pct = 100 * (cpu_s - last[0][1]) / (now - last[0][0])
    last[0] = (now, cpu_s)
    return rss / 1024, pct


def part_b(n):
    d.section(f"Long shift: {n} batches")
    serials = [f"LOT7-{i:05d}" for i in range(1, n + 1)]
    def setup():
        clip = d.put_on_clipboard("\r\n".join(serials) + "\r\n", seconds=30)
        d.click_widget(cls="Text"); d.key("v", ("Control_L",)); time.sleep(1.0)
        clip.terminate()
        d.click_widget("Serialized List")
    d.open_main(setup, timeout=15)
    s = d.state()
    d.check(f"{n} serials queued", s["engine"]["queue"] == serials, len(s["engine"]["queue"]))
    pid = s["pid"]
    d.click_widget("Auto-Start"); time.sleep(0.4)

    expected, log = {}, []
    proc_stats(pid)
    t0 = time.monotonic()
    d.key("space"); last = time.monotonic(); time.sleep(GAP)        # first LOADING
    for i, sn in enumerate(serials):
        presses = [last]
        for _ in range(3):
            d.key("space"); presses.append(time.monotonic()); time.sleep(GAP)
        last = presses[-1]
        expected[sn] = [presses[k + 1] - presses[k] for k in range(3)]
        if (i + 1) % 100 == 0 or i + 1 == n:
            s = d.state()
            rss, cpu = proc_stats(pid)
            entry = (i + 1, len(s["rows"]), rss, cpu, s["lag_ms"]["max_2s"], s["dump_ms"])
            log.append(entry)
            d.seen(f"Long shift: {i + 1} of {n} batches done", table=True)
            print(f"   {i + 1:5d} batches  {time.monotonic() - t0:5.0f}s  rows={entry[1]:5d}  "
                  f"RSS={rss:6.1f}MB  CPU={cpu:5.1f}%  UI lag(2s max)={entry[4]:6.1f}ms  probe={entry[5]:5.1f}ms",
                  flush=True)
    time.sleep(1.0)
    s = d.state()
    rows = s["rows"]
    d.check(f"{n} rows logged", len(rows) == n, len(rows))
    d.check("every serial once, newest first", [r["values"][0] for r in rows] == serials[::-1])
    d.check("queue COMPLETE", s["ui"]["serial"] == "COMPLETE", s["ui"]["serial"])
    errs = []
    for r in rows:
        sn, *v = r["values"]; v = [d.num(x) for x in v]
        e = max(abs(a - b) for a, b in zip(v[:3], expected[sn]))
        if e > TOL: errs.append((sn, v[:3], [round(x, 2) for x in expected[sn]]))
    d.check(f"all {3 * n} stage times within {TOL}s of real key-press gaps", not errs, f"{len(errs)} off, e.g. {errs[:3]}")

    rss0, rss1 = log[0][2], log[-1][2]
    d.check(f"memory growth reasonable ({rss0:.0f}MB at {log[0][0]} -> {rss1:.0f}MB at {log[-1][0]})",
            rss1 - rss0 < 50, (rss0, rss1))
    lag_end = log[-1][4]
    d.check(f"UI still responsive at {n} rows (timer lag {lag_end:.0f}ms over last 2s)", lag_end < 150, lag_end)

    d.section("Long shift: select all / copy / export")
    d.click_row(0)
    tx, ty = s["tree_root"]; bx, by, bw, bh = rows[0]["bbox"]
    t_scroll = time.monotonic()
    for _ in range(400):
        d.wheel(tx + 200, ty + by + 60, down=True, clicks=5)
        if d.state()["rows"][-1]["bbox"]: break
    d.check(f"wheel reaches the oldest row ({time.monotonic() - t_scroll:.0f}s of scrolling)",
            d.state()["rows"][-1]["bbox"] is not None)
    d.click_row(n - 1, ("Shift_L",)); time.sleep(1.0)
    s = d.state()
    d.check(f"Shift-click selects all {n}", len(s["selection"]) == n, len(s["selection"]))
    d.seen(f"All {n} rows selected", table=True)
    t_copy = time.monotonic(); d.key("c", ("Control_L",))
    s = d.wait_for(lambda s: (s["clipboard"] or "").count("\n") == n - 1, timeout=20, what="clipboard filled")
    lines = s["clipboard"].split("\n")
    d.check(f"clipboard: {n} rows oldest first ({time.monotonic() - t_copy:.1f}s)",
            [l.split("\t")[0] for l in lines] == serials, lines[:2])
    d.click_widget("EXPORT CSV")
    d.wait_for(lambda s: d.dialog_open(s, "Done"), timeout=20, what="export Done dialog")
    d.key("Return"); time.sleep(0.4)
    with open(os.path.join(d.WORK, "production_log.csv"), newline="") as f:
        data = list(csv.reader(f))
    d.check(f"CSV: header + {n} rows oldest first", len(data) == n + 1 and [r[0] for r in data[1:]] == serials, len(data))
    d.check("CSV values match table", sorted(data[1:]) == sorted(r["values"] for r in rows))


if __name__ == "__main__":
    start = time.time()
    try:
        parts = []
        if os.environ.get("SJT_SKIP_A") != "1": parts.append(("part_a", part_a))
        if BATCHES: parts.append(("part_b", lambda: part_b(BATCHES)))
        for name, fn in parts:
            try: fn()
            except Exception as e:
                d.check(f"{name} crashed: {type(e).__name__}: {e}", False)
    finally:
        d.stop()
    passed = sum(ok for _, ok, _ in d.results)
    if d.relaunches:
        print(f"\nNOTE  the Pi desktop lost SJT's new window {len(d.relaunches)} time(s) at launch; relaunched each time")
    print(f"\n{passed}/{len(d.results)} passed in {(time.time() - start) / 60:.1f} min  (output: {d.OUT})")
    for n_, ok, det in d.results:
        if not ok: print(f"  FAIL {n_}  {det}")
    if d.gallery: print(f"Screenshots for review: {os.path.join(d.SHOTS, 'index.html')}")
    sys.exit(0 if passed == len(d.results) else 1)
