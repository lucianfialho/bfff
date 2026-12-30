#!/usr/bin/env python3
"""bfff against ripgrep and fzf: same files, same cores, same number of threads.

    BFFF=... RG=... FZF=... bench/rivals.py NAME=DIR ... > rivals.txt      (NAME: vscode or linux)

grep     whole commands that print every matching line; the lines found must be the same
list     whole commands that list the files (bfff also reads their sizes and times)
match    ranking a list of paths that is already in memory: fzf --bench against bfff
command  whole commands from a folder to the 50 best paths

The programs take turns; the numbers are medians in milliseconds. fzf ranks by other rules, so its
results are not compared. Environment: ROUNDS (10), THREADS ("1 4"), PARTS ("grep list match
command"), RIVALS_JSON (all timings).

macOS cannot hold a process to cores: only the thread counts are the same there, and the output says so.
"""
import json, os, re, shlex, statistics as st, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
BFFF = os.path.abspath(os.environ.get("BFFF", os.path.join(HERE, "../bfff-bin")))
RG, FZF = os.environ.get("RG", "rg"), os.environ.get("FZF", "fzf")
ROUNDS = int(os.environ.get("ROUNDS", "10"))
THREADS = [int(t) for t in os.environ.get("THREADS", "1 4").split()]
PARTS = os.environ.get("PARTS", "grep list match command").split()
MAC = sys.platform == "darwin"  # no way to pin a process to cores there: only the worker count is set
CPUS = list(range(os.cpu_count())) if MAC else sorted(os.sched_getaffinity(0))
WORDS = {"vscode": ["FFF_BENCH_absent", "registerSingleton", "TODO", "controller"],
         "linux": ["FFF_BENCH_absent", "netif_carrier_off", "TODO", "controller"]}
QUERIES = {"vscode": ["mo", "controller", "contrller", "editorservice", "src/vs/workbench"],
           "linux": ["mo", "controller", "contrller", "makefile", "drivers/net"]}
timings = {}


def run(command, threads, cache="/nonexistent", stdin=subprocess.DEVNULL):
    """Milliseconds and output of a command, a list or a shell line, on `threads` cores (macOS: not pinned)."""
    if isinstance(command, str): command = ["bash", "-c", command]
    env = dict(os.environ, BLOOD_THREADS=str(threads), GOMAXPROCS=str(threads), XDG_CACHE_HOME=cache)
    start = time.perf_counter()
    p = subprocess.run(([] if MAC else ["taskset", "-c", ",".join(map(str, CPUS[:threads]))]) + command, capture_output=True, env=env, stdin=stdin)
    ms = (time.perf_counter() - start) * 1e3
    if p.returncode not in (0, 1): sys.exit(f"exit {p.returncode}: {command}\n{p.stderr.decode(errors='replace')[-500:]}")
    return ms, p.stdout


def compare(name, programs):
    names = list(programs); got = {n: [] for n in names}
    for r in range(ROUNDS):
        for n in names[r % len(names):] + names[:r % len(names)]: got[n].append(programs[n]())
    timings[name] = got
    print(name, " | ".join(f"{n} {st.median(v):.2f}" for n, v in got.items()), flush=True)


def lines_found(out, folder):
    found = (re.match(rb"([^:]+:\d+):", l) for l in out.replace(folder.encode() + b"/", b"").split(b"\n"))
    return sorted(m[1] for m in found if m)


def fzf_ms(query, paths, threads):
    with open(paths, "rb") as f:
        out = run([FZF, "--scheme=path", f"--threads={threads}", "--filter", query, "--bench=1s"], threads, stdin=f)[1]
    return float(re.search(rb"avg: ([\d.]+)ms", out)[1])


def bfff_ms(folder, queries, threads, *more):
    out = run([BFFF, "fuzzy", folder, "--queries", queries, "--iters", "60", "--quiet", "--threads", str(threads), *more], threads)[1]
    return int(re.search(rb"(?m)^Q\t.*\t(\d+)\t\d+$", out)[1]) / 1e6


if len(sys.argv) < 2 or any(a.partition("=")[0] not in WORDS for a in sys.argv[1:]): sys.exit(__doc__)
if len(CPUS) < max(THREADS): sys.exit(f"only {len(CPUS)} cores for {max(THREADS)} threads")
if MAC:
    print("# Cores were not pinned: macOS cannot hold a process to cores, so the system places the threads on performance or efficiency cores. "
          "\"Nthr\" tells each program to use N threads (rg -j, fzf --threads and GOMAXPROCS, bfff --threads and BLOOD_THREADS); it does not limit cores.\n"
          "# In the command lines rg and fzf run at once with N threads each, so the pipe can use up to 2N cores where bfff find uses N.\n"
          "# bfff asks for user-initiated priority on the threads it starts; rg and fzf do not.", flush=True)
with tempfile.TemporaryDirectory() as tmp:
    for corpus, _, folder in (a.partition("=") for a in sys.argv[1:]):
        folder = os.path.abspath(folder); cache = os.path.join(tmp, corpus); os.mkdir(cache)
        if "grep" in PARTS: run([BFFF, "grep", folder, "warm up", "--indexed"], max(THREADS), cache)
        for t in THREADS:
            for word in WORDS[corpus] if "grep" in PARTS else []:
                rg = [RG, "-F", "-S", "-n", "--column", "--no-heading", "--max-filesize", "10M", "-j", str(t), word, folder]
                grep = [BFFF, "grep", folder, word, "--limit", "0", "--threads", str(t)]
                found = [lines_found(run(c, t, cache)[1], folder) for c in (rg, grep, grep + ["--indexed"])]
                if not found[0] == found[1] == found[2]: sys.exit(f"different lines: {corpus} {word} {[len(f) for f in found]}")
                compare(f"grep {corpus} {t}thr {word} ({len(found[0])} lines)", {
                    "rg": lambda: run(rg, t)[0], "bfff": lambda: run(grep, t)[0],
                    "bfff --indexed": lambda: run(grep + ["--indexed"], t, cache)[0]})
            if "list" in PARTS: compare(f"list {corpus} {t}thr", {"rg --files": lambda: run([RG, "--files", "-j", str(t), folder], t)[0], "bfff index": lambda: run([BFFF, "index", folder], t)[0]})
        paths = os.path.join(tmp, "paths"); queries = os.path.join(tmp, "query")
        with open(paths, "wb") as f: f.write(b"".join(l.split(b"\t")[0] + b"\n" for l in run([BFFF, "index", folder], 1)[1].split(b"\n") if l))
        for query in QUERIES[corpus]:
            with open(queries, "w") as f: f.write(query + "\n")
            for t in THREADS if "match" in PARTS else []:
                compare(f"match {corpus} {t}thr {query}", {"fzf": lambda: fzf_ms(query, paths, t), "bfff page of 50": lambda: bfff_ms(folder, queries, t), "bfff all": lambda: bfff_ms(folder, queries, t, "--limit", "0")})
            t = max(THREADS); q = shlex.quote
            pipe = f"cd {q(folder)} && {q(RG)} --files -j {t} | {q(FZF)} --scheme=path --filter {q(query)} | head -50"
            if "command" in PARTS: compare(f"command {corpus} {t}thr {query}", {"rg --files | fzf": lambda: run(pipe, t)[0], "bfff find": lambda: run([BFFF, "find", folder, query, "--threads", str(t)], t)[0]})
if "RIVALS_JSON" in os.environ:
    with open(os.environ["RIVALS_JSON"], "w") as f: json.dump(timings, f)
