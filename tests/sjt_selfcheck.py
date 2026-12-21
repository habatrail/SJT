"""Proves the safety nets work. Run: python3 tests/sjt_selfcheck.py (about 30s)
1. The on-screen checks FAIL when SJT is hidden behind another window.
2. The launch retry notices a main window that never showed up, relaunches, and recovers."""
import os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sjt_drive as d

COVER = r"""
import sys, tkinter as tk
r = tk.Tk(); r.configure(bg="#7a1fa2"); r.overrideredirect(True)   # unmanaged: goes exactly where asked
r.geometry(sys.argv[1]); r.lift(); r.after(15000, r.destroy); r.mainloop()
"""

d.open_main(lambda: d.click_widget("Simple Batch"))
visible = d.seen("Self-check: SJT on screen (should PASS)", table=True)
x, y, w, h = d.wgeom(".!frame")             # cover from the display down to the bottom buttons
cover = subprocess.Popen([sys.executable, "-c", COVER, f"{w + 40}x{d.state()['screen'][1] - y}+{x - 20}+{y - 10}"])
time.sleep(2.0)
before = len(d.results)
d.EXPECT_FAIL = True
covered = d.seen("Self-check: SJT covered by a purple window placed over it (checks should FAIL)", table=True)
d.EXPECT_FAIL = False
cover.terminate(); cover.wait(); d.stop()
d.results[before:] = []          # the expected failures are not failures of this self-check
d.check("screen checks pass while SJT is visible", visible)
d.check("screen checks FAIL while SJT is hidden behind another window", not covered)

# Part 2: the launch retry. Fake a "lost" main window on the first launch by covering the
# display area (above the setup dialog), then check open_main() notices, relaunches, and
# ends with SJT really on screen.
strip = f"{w + 40}x{h + 2}+{x - 20}+{y - 1}"        # just the timer display area
attempts = []
def setup():
    attempts.append(time.monotonic())
    if len(attempts) == 1:
        global cover2
        cover2 = subprocess.Popen([sys.executable, "-c", COVER, strip]); time.sleep(1.5)
    else:
        cover2.terminate(); cover2.wait(); time.sleep(0.5)
    d.click_widget("Simple Batch")
lost_before = len(d.relaunches)
d.open_main(setup)
shown = d.seen("Self-check: after the forced relaunch SJT is on screen", table=True)
d.stop()
d.check("retry: a lost main window is noticed and SJT relaunched once",
        len(attempts) == 2 and len(d.relaunches) - lost_before == 1, (len(attempts), d.relaunches))
d.check("retry: SJT is really on screen after the relaunch", shown)
print(f"Screenshots for review: {os.path.join(d.SHOTS, 'index.html')}")
sys.exit(0 if all(ok for _, ok, _ in d.results) else 1)
