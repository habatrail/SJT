"""Runs the unmodified SJT app and dumps its live state to a JSON file every 50ms.
Observation only: it never calls app methods or changes behaviour."""
import json, os, sys, time, runpy, tkinter as tk

app_path, state_path = sys.argv[1], sys.argv[2]
mod = runpy.run_path(app_path, run_name="sjt_app")  # defines classes, skips __main__ block

root = tk.Tk()
holder = {}
row_cache = {}     # item id -> values (rows never change once logged)
perf = {"lag_max": 0.0, "lag_window": [], "dump_ms": 0.0}

def heartbeat(last=[None]):
    """Event-loop responsiveness: how late a 20ms timer fires (max over the last ~2s)."""
    now = time.monotonic()
    if last[0] is not None:
        lag = (now - last[0] - 0.020) * 1000
        perf["lag_window"] = (perf["lag_window"] + [lag])[-100:]
        perf["lag_max"] = max(perf["lag_max"], lag)
    last[0] = now
    root.after(20, heartbeat)

def geom(w):
    try:
        if not w.winfo_ismapped():
            return None
        return [w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()]
    except tk.TclError:
        return None

def walk(w, out):
    for c in w.winfo_children():
        try:
            txt = c.cget("text")
        except tk.TclError:
            txt = None
        out.append({"path": str(c), "cls": c.winfo_class(), "text": txt, "geom": geom(c)})
        walk(c, out)

def dump():
    t_start = time.monotonic()
    s = {"t": t_start, "pid": os.getpid(),
         "lag_ms": {"max_ever": perf["lag_max"], "max_2s": max(perf["lag_window"] or [0])},
         "dump_ms": perf["dump_ms"], "widgets": [], "toplevels": [], "screen": [root.winfo_screenwidth(), root.winfo_screenheight()]}
    walk(root, s["widgets"])
    # every toplevel incl. tk_messageBox dialogs
    for p in root.tk.splitlist(root.tk.eval("winfo children .")):
        if root.tk.eval(f"winfo class {p}") in ("Toplevel", "Dialog") or p.startswith(".__tk"):
            try:
                s["toplevels"].append({"path": p, "title": root.tk.eval(f"wm title {p}"),
                    "mapped": root.tk.eval(f"winfo ismapped {p}") == "1"})
            except tk.TclError:
                pass
    app = holder.get("app")
    if app is not None and hasattr(app, "engine"):
        e = app.engine
        s["engine"] = {"state": e.state.name, "paused": e.is_paused, "serial": e.current_serial,
                       "queue": list(e.serial_queue), "elapsed": e.get_elapsed()}
        s["ui"] = {"status": app.lbl_status.cget("text"), "timer": app.lbl_timer.cget("text"),
                   "timer_s": app.lbl_seconds.cget("text") if hasattr(app, "lbl_seconds") else None,
                   "serial": app.lbl_serial_val.cget("text"), "queue": app.lbl_queue_count.cget("text"),
                   "bg": app.display.cget("bg"), "auto": app.auto_start.get(),
                   "timer_fg": app.lbl_timer.cget("fg"),
                   "sel_bg": root.tk.eval("ttk::style lookup Treeview -background selected")}
        kids = app.tree.get_children()
        for i in kids:
            if i not in row_cache:   # raw text, no int conversion
                row_cache[i] = list(root.tk.splitlist(root.tk.eval(f"{app.tree} item {i} -values")))
        edge = set(kids[:40]) | set(kids[-40:])   # bbox only near the ends, to keep the probe cheap
        s["rows"] = [{"id": i, "values": row_cache[i],
                      "bbox": (list(app.tree.bbox(i)) or None) if i in edge else None} for i in kids]
        s["tree_root"] = [app.tree.winfo_rootx(), app.tree.winfo_rooty()]
        s["selection"] = list(app.tree.selection())
        s["focus"] = root.tk.eval("focus")
    try:
        s["clipboard"] = root.clipboard_get()
    except tk.TclError:
        s["clipboard"] = None
    tmp = state_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f)
    os.replace(tmp, state_path)
    perf["dump_ms"] = (time.monotonic() - t_start) * 1000
    n = len(s.get("rows", []))
    root.after(50 if n < 100 else 250, dump)   # back off when the table is big

root.after(50, dump)
root.after(20, heartbeat)
holder["app"] = mod["BatchApp"](root)   # blocks in setup dialog; dump keeps running
root.mainloop()
