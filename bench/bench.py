#!/usr/bin/env python3
"""Benchmark the Blood port (bfff) against the Rust reference harness (the real fff-search).

    FFFREF=... BFFF=... bench/bench.py NAME=DIR ... > results.md      (NAME: vscode or linux)

Both programs index the directory once and time the same call in-process: warm-up calls, then
ITERS timed ones, of which the median counts. That is one round. Rounds alternate the order of
the programs (fff bfff, bfff fff, ...), each round is a new pair of processes, and the reported
time is the median of all rounds. For N threads both programs get N cores (taskset) and N
workers (RAYON_NUM_THREADS, BLOOD_THREADS): fff's grep ignores its thread option.

macOS cannot hold a process to cores, and there fff sizes its thread pools from the machine whatever it
is told. So nothing is pinned, bfff is given as many threads as fff runs on, and THREADS only picks the
rows of the file searches. The output says so.

Before timing, every query's complete output is compared between the two programs. Runs with content
indexes are only timed: bench/verify.sh compares bfff's output with an index to fff's without one.

Environment: ROUNDS (10), ITERS (15), THREADS ("1 4"), CPUS (Linux: cores in the order to use them),
MATCHES (1: also time grep with all matches), BENCH_JSON (where the raw data goes).
"""
import hashlib, json, math, os, platform, re, shutil, statistics as st, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
FFF = os.environ.get("FFFREF", os.path.join(HERE, "fffref/target/release/fffref"))
BFFF = os.environ.get("BFFF", os.path.join(HERE, "../bfff-bin"))
ROUNDS = int(os.environ.get("ROUNDS", "10"))
ITERS = os.environ.get("ITERS", "15")
THREADS = [int(t) for t in os.environ.get("THREADS", "1 4").split()]
MAC = sys.platform == "darwin"  # no way to pin a process to cores there: only the worker count is set
CPUS = os.environ.get("CPUS", ",".join(map(str, range(os.cpu_count()) if MAC else sorted(os.sched_getaffinity(0))))).split(",")

def pinned(threads): return [] if MAC else ["taskset", "-c", ",".join(CPUS[:threads])]

def sysctl(name): return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True).stdout.strip()

def fff_search_pool():
    """As non_efficiency_core_count in fff-core/src/parallelism.rs, at the ported revision."""
    names = [sysctl(f"hw.perflevel{i}.name").lower() for i in range(int(sysctl("hw.nperflevels") or 0))]
    if set(names) <= {"super", "performance", "standard", "efficiency"}:
        count = sum(int(sysctl(f"hw.perflevel{i}.physicalcpu")) for i, name in enumerate(names) if name != "efficiency")
        if count: return count
    return int(sysctl("hw.perflevel0.physicalcpu") or 0) or os.cpu_count()

# The thread counts of the rows. Linux: N threads on N cores. macOS: only counts that fff runs on. Its search
# pool has one thread per core that is not an efficiency core, and grep always uses all of it. It indexes on
# half of all cores (background_thread_count in parallelism.rs), or on the search pool with --all-cores.
if MAC:
    SEARCH_POOL, INDEX_POOL = fff_search_pool(), max(os.cpu_count() // 2, 2)
    FUZZY_THREADS = [t for t in THREADS if t <= SEARCH_POOL] or [SEARCH_POOL]
    GREP_THREADS, INDEX_THREADS, ALL_CORES_THREADS = [SEARCH_POOL], [INDEX_POOL], [SEARCH_POOL]
else:
    SEARCH_POOL = INDEX_POOL = None
    FUZZY_THREADS = GREP_THREADS = INDEX_THREADS = THREADS
    ALL_CORES_THREADS = [t for t in THREADS if t > 1]
def threads_for(w): return GREP_THREADS if w[2] == "grep" else FUZZY_THREADS
ABSENT = "FFF_BENCH_absent_f891c75d"

# fff's own bench cases (fuzzy_search_bench.rs) plus a typo, a mixed-case and a long path query
FUZZY = {
    "vscode": ["mo", "controller", "src/vs/workbench", "workbench editor", "contrller", "EditorService", "src/vs/workbench/contrib/chat"],
    "linux": ["mo", "controller", "drivers/net", "drivers ethernet", "contrller", "Makefile", "drivers/net/ethernet/intel"],
}
FILTER = {"vscode": ["", "*.ts", "src/ !test"], "linux": ["", "*.c", "drivers/ !test"]}
PAGE = ["Controller", "controller", "struct", "import ", "TODO"]
WORKLOADS = [  # key, title, kind, queries by corpus, extra arguments
    ("fuzzy", "Fuzzy file search", "fuzzy", FUZZY, []),
    ("filter", "File search without fuzzy text", "fuzzy", FILTER, []),
    ("page", "Grep, first page of 50", "grep", PAGE, []),
    ("none", "Grep, no match (reads every file)", "grep", [ABSENT], []),
    ("all", "Grep, all matches", "grep", ["Controller", "controller"], ["--limit", "4000000"]),
]
if os.environ.get("MATCHES") == "0": WORKLOADS.pop()

def run(tool, args, threads, text=True, ok=(0,), index=None):
    """index: the size of bfff's pool where it is not the number of threads that search (macOS)."""
    env = dict(os.environ, RAYON_NUM_THREADS=str(threads), BLOOD_THREADS=str(index or threads))
    p = subprocess.run(pinned(threads) + [tool] + args, capture_output=True, text=text, env=env)
    if p.returncode not in ok: sys.exit(f"failed: {tool} {' '.join(args)}\n{p.stderr}")
    return p

def alternate(rounds, measure):
    """measure(tool) for both tools in every round, in alternating order."""
    out = {FFF: [], BFFF: []}
    for i in range(rounds):
        for tool in ((FFF, BFFF) if i % 2 == 0 else (BFFF, FFF)): out[tool].append(measure(tool))
    return out[FFF], out[BFFF]

def times(tool, kind, directory, qfile, threads, extra):
    out = run(tool, [kind, directory, "--queries", qfile, "--iters", ITERS, "--quiet", "--threads", str(threads)] + extra, threads).stdout
    return [int(l.split("\t")[-2]) / 1e6 for l in out.split("\n") if l.startswith("Q\t")]

def summary(a, b):
    """a, b: rounds x queries. Per query: the median over the rounds."""
    fa, fb = [st.median(c) for c in zip(*a)], [st.median(c) for c in zip(*b)]
    rounds = sorted(sum(x) / sum(y) for x, y in zip(a, b))
    q = st.quantiles(rounds, n=4) if len(rounds) > 1 else [rounds[0]] * 3
    ratios = [x / y for x, y in zip(fa, fb)]
    return {"fff": sum(fa), "bfff": sum(fb), "ratio": sum(fa) / sum(fb), "geomean": math.exp(st.mean(map(math.log, ratios))),
            "lo": q[0], "hi": q[2], "per_query": [list(t) for t in zip(fa, fb, ratios)]}

def workload(corpus, directory, threads, w, tools=None):
    key, _, kind, queries, extra = w
    queries = queries[corpus] if isinstance(queries, dict) else queries
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f: f.write("\n".join(queries) + "\n")
    outs = {t: re.sub(rb"(?m)^(Q\t.*)\t\d+\t\d+$", rb"\1", run(t, [kind, directory, "--queries", f.name, "--threads", str(threads)] + extra, threads, False).stdout) for t in (FFF, BFFF)}
    if outs[FFF] != outs[BFFF] or not outs[FFF]: sys.exit(f"different results: {corpus} {key} {threads} thread(s)")
    r = summary(*alternate(ROUNDS, lambda t: times(t, kind, directory, f.name, threads, extra)))
    os.unlink(f.name)
    r.update(queries=queries, threads=threads, output_sha256=hashlib.sha256(outs[FFF]).hexdigest())
    return r

def index_ms(tool, directory, threads, extra):
    """The time that the program itself measured, from its line "index_ns<TAB>N..." on stderr."""
    found = re.findall(r"(?m)^index_ns\t(\d+)", run(tool, ["index", directory] + extra, threads).stderr)
    if len(found) != 1: sys.exit(f"no time from {tool} index {' '.join(extra)}")
    return int(found[0]) / 1e6

def index_build(directory, threads, fff_args=[]):
    one = lambda t: [index_ms(t, directory, threads, fff_args if t == FFF else [])]
    return dict(summary(*alternate(max(ROUNDS, 11), one)), threads=threads)

def one_shot(directory, threads, args):
    """A whole process: start, index, search once, print."""
    def one(tool):
        t0 = time.perf_counter(); run(tool, args(tool), threads, ok=(0, 1), index=INDEX_POOL); return [(time.perf_counter() - t0) * 1e3]
    r = dict(summary(*alternate(max(ROUNDS, 11), one)), threads=threads)
    if MAC: r["index_threads"] = INDEX_POOL
    return r

def peak_mb(tool, args, threads, index=None):
    """VmHWM, read until the process ends. (ru_maxrss would include this script's own memory.)"""
    env = dict(os.environ, RAYON_NUM_THREADS=str(threads), BLOOD_THREADS=str(index or threads))
    p = subprocess.Popen([tool] + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    if MAC:  # there is no /proc. Here ru_maxrss is the child's own, in bytes: what time -l would print
        _, status, used = os.wait4(p.pid, 0)
        if status: sys.exit(f"failed: {tool} {' '.join(args)}")
        p.returncode = 0  # already waited for
        return used.ru_maxrss / 2**20
    peak = 0
    while p.poll() is None:
        with open(f"/proc/{p.pid}/status") as f: found = re.search(r"VmHWM:\s+(\d+)", f.read())
        if found: peak = max(peak, int(found[1]))
        time.sleep(0.0003)
    return peak / 1024

def stripped_mb(path):
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "x"); subprocess.run(["strip", "-o", out, path], check=True); return os.path.getsize(out) / 1e6

def first_line(*cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True).stdout.strip().split("\n")[0]
    except OSError: return "?"

def product_mode(corpus, directory, threads):
    """Both with their content index: fff as its plugin and MCP server run it."""
    word = "registerSingleton" if corpus == "vscode" else "netif_carrier_off"
    # a word that is nowhere, a rare one, the same with two letters swapped, and common ones
    words = [ABSENT, word, word[:3] + word[4] + word[3] + word[5:], "TODO", "Controller"]
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f: f.write("\n".join(words) + "\n")
    more = lambda t: ["--product"] if t == FFF else ["--content-index"]
    index = INDEX_POOL or threads  # fff builds its content index on its indexing pool
    r = summary(*alternate(ROUNDS, lambda t: times(t, "grep", directory, f.name, threads, more(t))))
    one = lambda t: [index_ms(t, directory, index, more(t))]
    r.update(queries=words, threads=threads, index=summary(*alternate(max(ROUNDS, 5), one)))
    if MAC: r["index_threads"] = index
    r["peak_mb"] = {n: st.median(peak_mb(t, ["grep", directory, "--queries", f.name, "--threads", str(threads)] + more(t), threads, index) for _ in range(5)) for n, t in (("fff", FFF), ("bfff", BFFF))}
    # and a whole command that finds the index an earlier one saved, against the same without an index
    def command(extra):
        if MAC: extra = ["--threads", str(threads)] + extra
        t0 = time.perf_counter(); run(BFFF, ["grep", directory, ABSENT] + extra, threads, ok=(0, 1), index=index); return (time.perf_counter() - t0) * 1e3
    with tempfile.TemporaryDirectory() as cache:
        os.environ["XDG_CACHE_HOME"] = cache
        r["first_command"] = command(["--indexed"])
        pairs = [(command([]), command(["--indexed"])) for _ in range(max(ROUNDS, 11))]
        r["commands"] = {"plain": st.median(p[0] for p in pairs), "indexed": st.median(p[1] for p in pairs)}
        r["saved_mb"] = sum(os.path.getsize(os.path.join(d, x)) for d, _, xs in os.walk(cache) for x in xs) / 1e6
        del os.environ["XDG_CACHE_HOME"]
    os.unlink(f.name)
    return r

def ms(x): return f"{x:.0f}" if x >= 100 else f"{x:.1f}" if x >= 10 else f"{x:.2f}" if x >= 0.1 else f"{x:.3f}"
def shown(r): return f"{r['index_threads']}+{r['threads']}" if "index_threads" in r else r["threads"]
def row(name, r): return f"| {name} | {shown(r)} | {ms(r['fff'])} | {ms(r['bfff'])} | **{r['ratio']:.2f}x** | {r['lo']:.2f} – {r['hi']:.2f} |"

if MAC: cpu = first_line("sysctl", "-n", "machdep.cpu.brand_string")
else: cpu = next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), platform.machine())
system = f"macOS {platform.mac_ver()[0]}" if MAC else f"Linux {platform.release()}"
data = {"cpu": cpu, "cpus": os.cpu_count(), "kernel": platform.release(), "lanes": first_line(BFFF, "lanes"),
        "blood": first_line("blood", "--version"), "rustc": first_line("rustc", "-V"), "rounds": ROUNDS, "iters": int(ITERS), "corpora": {},
        "allocator": "mimalloc" if b"mimalloc" in open(FFF, "rb").read() else "the system allocator"}
print(f"{cpu}, {os.cpu_count()} CPUs, {system}, SIMD layout {data['lanes']}. {data['blood']}, {data['rustc']}, fff with {data['allocator']}. "
      f"{ROUNDS} rounds of {ITERS} timed calls.\n\nTimes are milliseconds, summed over the queries of a workload. "
      "\"Speed\" is fff's time divided by bfff's; above 1x, bfff is faster. The last column holds the middle half of the rounds.\n")
if MAC:
    data.update(cores_pinned=False, fff_threads={"search": SEARCH_POOL, "index": INDEX_POOL})
    above = " ".join(str(t) for t in THREADS if t > SEARCH_POOL)
    print(f"Cores were not pinned: macOS cannot hold a process to cores, so the system puts each thread on a performance or an efficiency core, "
          f"and the threads column counts threads, not cores. fff sizes its two pools from the machine whatever it is told: here {SEARCH_POOL} threads "
          f"to search (one per core that is not an efficiency core) and {INDEX_POOL} to index (half of all {os.cpu_count()} cores). bfff is given the same "
          f"counts, not its default of all {os.cpu_count()}. \"{INDEX_POOL}+{SEARCH_POOL}\" is {INDEX_POOL} threads to index, then {SEARCH_POOL} to search. "
          f"fff's grep uses its whole search pool even with --threads 1, so no grep row has fewer. bfff asks for user-initiated priority on every thread "
          f"it starts; fff only on its pool threads, and its index walker starts threads of its own."
          + (f" No rows for THREADS {above}: above fff's search pool." if above else "") + "\n")
for spec in sys.argv[1:]:
    corpus, directory = spec.split("=", 1)
    d = data["corpora"][corpus] = {}
    head = "| | threads | fff | bfff | speed | middle half |\n|---|---:|---:|---:|---:|---|"
    print(f"## {corpus}\n\n{head}")
    d["index"] = [index_build(directory, t) for t in INDEX_THREADS]
    for r in d["index"]: print(row("Index build", r))
    d["index_all_cores"] = [index_build(directory, t, ["--all-cores"]) for t in ALL_CORES_THREADS]
    for r in d["index_all_cores"]: print(row("Index build, fff --all-cores: on its search pool" if MAC else "Index build, fff told to use every core", r))
    for w in WORKLOADS:
        d[w[0]] = [workload(corpus, directory, t, w) for t in threads_for(w)]
        for r in d[w[0]]: print(row(w[1], r), flush=True)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f: f.write("controller\n")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as g: g.write(ABSENT + "\n")
    d["find_process"] = [one_shot(directory, t, lambda tool: ["fuzzy", directory, "--queries", f.name, "--threads", str(t)]) for t in FUZZY_THREADS]
    for r in d["find_process"]: print(row("Whole process: index and one file search", r))
    d["grep_process"] = [one_shot(directory, t, lambda tool: ["grep", directory, ABSENT] + (["--threads", str(t)] if MAC else []) if tool == BFFF else ["grep", directory, "--queries", g.name]) for t in GREP_THREADS]
    for r in d["grep_process"]: print(row("Whole process: index and one grep of every file", r))
    most = SEARCH_POOL or THREADS[-1]
    mem = {n: st.median(peak_mb(t, ["fuzzy", directory, "--queries", f.name, "--threads", str(most)], most, INDEX_POOL) for _ in range(5)) for n, t in (("fff", FFF), ("bfff", BFFF))}
    d["peak_mb"] = mem
    print(f"\nPeak memory of a process that indexes and runs one file search ({f'{INDEX_POOL}+{most}' if MAC else most} threads): fff {mem['fff']:.1f} MB, bfff {mem['bfff']:.1f} MB.\n")
    os.unlink(f.name); os.unlink(g.name)
    print("### Every query\n\n| workload | query | threads | fff | bfff | speed |\n|---|---|---:|---:|---:|---:|")
    for w in WORKLOADS:
        for r in d[w[0]]:
            for q, (a, b, x) in zip(r["queries"], r["per_query"]): print(f"| {w[1]} | `{q or ' '}` | {r['threads']} | {ms(a)} | {ms(b)} | {x:.2f}x |")
    p = d["product"] = product_mode(corpus, directory, most)
    print(f"\n### Both with a content index\n\nfff's Neovim plugin and MCP server index all file contents at startup; bfff does so with `--content-index`. "
          f"Time until ready ({p.get('index_threads', p['threads'])} threads): fff {ms(p['index']['fff'])}, bfff {ms(p['index']['bfff'])} (**{p['index']['ratio']:.2f}x**). "
          f"Peak memory: fff {p['peak_mb']['fff']:.0f} MB, bfff {p['peak_mb']['bfff']:.0f} MB. First page of 50{f' ({most} search threads)' if MAC else ''}:\n\n| query | fff | bfff | speed |\n|---|---:|---:|---:|")
    for q, (a, b, x) in zip(p["queries"], p["per_query"]): print(f"| `{q}` | {ms(a)} | {ms(b)} | {x:.2f}x |")
    c = p["commands"]
    print(f"\nA whole `bfff grep` command for a word that is nowhere: {ms(c['plain'])} without an index, {ms(c['indexed'])} with one that an earlier command saved (`--indexed`, {p['saved_mb']:.1f} MB; the command that saved it took {ms(p['first_command'])}).")
    print(flush=True)
data["binary_mb"] = {"fff": stripped_mb(FFF), "bfff": stripped_mb(BFFF)}
print(f"Binary size, stripped: bfff {data['binary_mb']['bfff']:.2f} MB; the reference harness {data['binary_mb']['fff']:.1f} MB, "
      "which includes libraries for features bfff does not have (libgit2, LMDB, the file watcher).\n")
# the same program against itself, to show how much of a difference is noise
corpus, directory = sys.argv[1].split("=", 1)
FFF = os.path.join(tempfile.mkdtemp(), "bfff-copy")
shutil.copy(BFFF, FFF)
noise = [workload(corpus, directory, t, w) for w in WORKLOADS[:4] for t in threads_for(w)]
data["noise"] = [n["ratio"] for n in noise]
print("Noise: bfff against a copy of itself, same procedure: " + ", ".join(f"{n:.2f}x" for n in data["noise"]) + ".")
json.dump(data, open(os.environ.get("BENCH_JSON", os.path.join(HERE, "results", "bench.json")), "w"), indent=1)
