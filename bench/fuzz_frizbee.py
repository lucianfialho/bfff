#!/usr/bin/env python3
"""Differential fuzz: real neo_frizbee (via fffref) vs the Blood port, matcher only."""
import random, subprocess, sys
paths_file, count, seed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
import os
R = os.environ.get("FFFREF", "bench/fffref/target/release/fffref")
B = os.environ.get("BFFF", "./bfff-bin")
rng = random.Random(seed)
paths = open(paths_file, encoding="utf-8", errors="replace").read().split("\n")
paths = [p for p in paths if p and all(32 <= ord(c) < 127 for c in p)]
alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-./"
def needle():
    p = rng.choice(paths)
    n = rng.choice([1, 2, 2, 3, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 24, 30, 40])
    if rng.random() < 0.5:
        a = rng.randrange(0, max(1, len(p) - n + 1)); s = list(p[a:a + n])
    else:  # subsequence
        idx = sorted(rng.sample(range(len(p)), min(n, len(p)))); s = [p[i] for i in idx]
    for _ in range(rng.choice([0, 0, 0, 1, 1, 2, 3])):
        if not s: break
        op = rng.random(); i = rng.randrange(len(s))
        if op < 0.3: del s[i]
        elif op < 0.6: s[i] = rng.choice(alphabet)
        elif op < 0.8: s.insert(i, rng.choice(alphabet))
        else: s[i] = s[i].swapcase()
    if rng.random() < 0.3: s = [c.lower() for c in s]
    s = "".join(s).strip()
    return s if s and "\t" not in s else "ab"
bad = 0
for k in range(count):
    q = needle(); t = rng.choice([2, 2, 2, 3, 4, 5, 6])
    r = subprocess.run([R, "frizbee", paths_file, q, str(t)], capture_output=True)
    b = subprocess.run([B, "frizbee", paths_file, q, str(t)], capture_output=True)
    if r.stdout != b.stdout or b.returncode != 0:
        bad += 1
        rows = [x.stdout.count(b"\n") for x in (r, b)]  # not in the f-string: macOS has Python 3.9
        print(f"DIFF needle={q!r} typos={t} rust_lines={rows[0]} blood_lines={rows[1]} {b.stderr[:200]!r}")
        if bad > 10: break
print(f"checked={k + 1} mismatches={bad}")
