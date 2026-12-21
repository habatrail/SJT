"""Unit tests for the timer text. Run: python3 tests/test_format.py (no display needed)."""
import os, runpy, sys
m = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "SJT 1.1"), run_name="sjt_app")
clock, secs = m["format_clock"], m["format_seconds"]
cases = [  # seconds, big clock, small seconds line
    (0, "0:00.0", "0.0 s"), (7.34, "0:07.3", "7.3 s"), (59.94, "0:59.9", "59.9 s"),
    (59.96, "1:00.0", "60.0 s"),            # rounds up across the minute
    (599.94, "9:59.9", "599.9 s"), (2700, "45:00.0", "2700.0 s"),
    (3599.95, "1:00:00.0", "3600.0 s"),     # rounds up across the hour
    (3905, "1:05:05.0", "3905.0 s"), (36000.04, "10:00:00.0", "36000.0 s"),
]
bad = [(v, clock(v), secs(v), c, s) for v, c, s in cases if (clock(v), secs(v)) != (c, s)]
for b in bad: print("FAIL", b)

# Contrast of every text colour on every stage background (WCAG 2 formula; large text needs 3:1)
def lum(hexcol):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hexcol.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)
def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True); return (la + 0.05) / (lb + 0.05)
contrast = 0
for key, bg in m["COLORS"].items():
    for part, fg in zip(("status", "clock", "seconds"), m["TEXT_ON"][key]):
        r = ratio(fg, bg); contrast += 1
        name = key if isinstance(key, str) else key.name
        print(f"{'ok  ' if r >= 3 else 'FAIL'} {name:9s} {part:7s} {fg} on {bg}: {r:4.1f}:1")
        if r < 3: bad.append((name, part, round(r, 2)))
total = len(cases) + contrast
print(f"{total - len(bad)}/{total} passed"); sys.exit(1 if bad else 0)
