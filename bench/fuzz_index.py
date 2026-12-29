#!/usr/bin/env python3
"""Compare the port's file index with fff's on random folder trees.

The trees have nested ignore files, repositories (plain, nested, linked worktrees, submodules,
broken ones, Jujutsu workspaces), the user's own ignore file in every place git's configuration can name, hidden
files, links and binary names; the current directory and the thread count vary. Some trees have
folders under Library that fff leaves out on macOS, a chain of folders past macOS's path limit, or a
root typed there in another letter case. In every tree, a search that looks up sizes and times late
must also find what a search of the complete index finds.

    bench/fuzz_index.py FFFREF BFFF [SEED [COUNT]]
"""
import os, random, shutil, subprocess, sys, tempfile
fff, new = map(os.path.abspath, sys.argv[1:3])
seed, count = (list(map(int, sys.argv[3:])) + [1, 60][len(sys.argv) - 3:])[:2]
rng = random.Random(seed)
NAMES = ["a", "b", "src", "lib", "A", "a.b", "a-b", "build", "node_modules", "target", ".hid", "x y", "é", "zz", "out", "dist", "vendor", "__pycache__", "debug", "release", "go", "pkg", "mod"]
FILES = ["a", "b.ts", "c.rs", "d.log", "e.png", ".env", "F.md", "g.blp", "h", "i.tmp", "a.b", "é.txt", "Makefile", ".hidden.rs", "j.min.js", "k.lock"]
RULES = ["*.log", "/build", "build/", "!keep.log", "*.tmp", "src/*.rs", "**/out", "/a/b", "!d.log", "a/**", "lib", "node_modules/", "# note", "", "*.min.js", "!/src/", ".env", "é*", "x\\ y", "/src/lib/", "!a/b.ts", "dist/*", "!dist/F.md", "**/a/b", "/**/lib/A", "**/.hid/.env", "a.b/*/", "!**/src/c.rs", "!.git*", "!.git", "debug/", "target/release", "!target/debug/"]
def fill(d, depth):
    for f in rng.sample(FILES, rng.randrange(0, 7)):
        with open(os.path.join(d, f), "wb") as h: h.write(rng.choice([b"", b"x\n", b"text\0bin", b"line\n" * 50]))
        t = 1700000000 + rng.randrange(0, 5) * 1000; os.utime(os.path.join(d, f), (t, t))
    for ig in (".gitignore", ".ignore", ".rgignore"):
        if rng.random() < 0.18:
            with open(os.path.join(d, ig), "w") as h: h.write("\n".join(rng.sample(RULES, rng.randrange(1, 5))) + "\n")
    if rng.random() < 0.05: os.symlink(rng.choice(["..", "/etc", "a", "nowhere"]), os.path.join(d, "link"))
    if depth < 6:
        for n in rng.sample(NAMES, rng.randrange(0, 5) if depth else 6):
            p = os.path.join(d, n)
            if not os.path.lexists(p): os.mkdir(p); fill(p, depth + 1)
def repo(d):
    g = os.path.join(d, ".git"); how = rng.random()
    if how < 0.06: os.mkdir(g); return  # not a repository
    if how < 0.12: os.mkdir(os.path.join(d, ".jj")); return  # a Jujutsu workspace
    if how < 0.18: open(g, "w").write(rng.choice(["", "gitdir: ../nowhere\n", "junk"])); return
    if how < 0.24: os.symlink(rng.choice(["nowhere", "../home", "a"]), g); return  # leads to no repository
    aside = how > 0.92  # .git is a link to the repository
    link = how < 0.42; module = how < 0.33  # .git is a file: a submodule or a linked worktree
    if link:
        real = os.path.join(home, "gits", str(rng.random())); g = real
        if not module: g = real + "/main/.git"
    if aside:
        real = os.path.join(home, "gits", str(rng.random()))
        if more.random() < 0.5: real = more.choice([d + ".store", os.path.join(d, "store")])  # beside the folder or in it
        os.makedirs(real); os.symlink(real, g)
    for p in ("info", "objects/pack", "objects/info", "refs/heads", "refs/tags"): os.makedirs(os.path.join(g, p))
    open(os.path.join(g, "HEAD"), "w").write("ref: refs/heads/main\n")
    open(os.path.join(g, "config"), "w").write("[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n" + ("\tworktree = " + d + "\n" if link and module else ""))
    if link and not module:
        w = g + "/worktrees/w"; os.makedirs(w); open(w + "/HEAD", "w").write("ref: refs/heads/w\n"); open(w + "/commondir", "w").write("../..\n"); open(w + "/gitdir", "w").write(d + (".moved" if how < 0.35 else "") + "/.git\n")  # some were moved since
        open(os.path.join(d, ".git"), "w").write("gitdir: " + w + "\n")
    if link and module: open(os.path.join(d, ".git"), "w").write("gitdir: " + rng.choice([real, os.path.relpath(real, d)]) + "\n")
    elif rng.random() < 0.6: open(os.path.join(g, "info", "exclude"), "w").write("\n".join(rng.sample(RULES, 2)) + "\n")
def deep(d):
    """A chain of folders that ends just short of 1,023 bytes, where macOS's paths do, with files and
    ignore files on both sides of that. Made through descriptors: longer paths do not open there."""
    n, end = len(os.fsencode(os.path.realpath(d))), 1023 - more.randrange(0, 12)
    at = os.open(d, os.O_RDONLY)
    def down(name):
        nonlocal at
        os.mkdir(name, dir_fd=at); at, up = os.open(name, os.O_RDONLY, dir_fd=at), at; os.close(up)
    def put(name, text):
        h = os.open(name, os.O_WRONLY | os.O_CREAT, 0o644, dir_fd=at); os.write(h, text); os.close(h)
        os.utime(name, (1700000000, 1700000000), dir_fd=at)
    while n + 1 < end:
        name = "q" * min(end - n - 1, 100); down(name); n += 1 + len(name)
    def fill_end(room):
        for f in more.sample(FILES, more.randrange(1, 5)) + ["f" * k for k in (room - 1, room) if 0 < k < 256]:
            put(f, b"x\n")
        for ig in (".ignore", ".gitignore"):
            if more.random() < 0.4: put(ig, ("\n".join(more.sample(RULES + ["f*"], 2)) + "\n").encode())
    fill_end(1023 - n)
    name = "s" * more.randrange(1, 12); down(name); fill_end(1023 - n - 1 - len(name)); os.close(at)
def extras(dirs):
    """What a Mac has and the trees above do not."""
    if more.random() < 0.25:
        under = more.choice(["Application Support", "Caches", "Containers", "Logs", "Developer", "Developer/CoreSimulator", "Fonts"])
        d = os.path.join(more.choice(dirs), "Library", under); os.makedirs(d, exist_ok=True)
        open(os.path.join(d, more.choice(FILES)), "w").write("x\n")
    if more.random() < 0.15: deep(more.choice(dirs))
def index(tool, root, threads, cwd):
    p = subprocess.run([tool, "index", root], capture_output=True, cwd=cwd, env=dict({k: v for k, v in os.environ.items() if k != "XDG_CONFIG_HOME"}, HOME=home, **extra, BLOOD_THREADS=str(threads)))
    return p.stdout if p.returncode == 0 else b"exit %d: " % p.returncode + p.stderr[:300]
def search(root, cwd, threads, limit, *more):
    p = subprocess.run([new, "fuzzy", root, "--queries", base + "/queries", "--limit", str(limit), "--threads", str(threads), *more], capture_output=True, cwd=cwd, env=dict(os.environ, HOME=home, **extra, BLOOD_THREADS=str(threads)))
    return p.stdout if p.returncode == 0 else b"exit %d: " % p.returncode + p.stderr[:300]
bad = files = rows = 0; kinds = {}
for k in range(count):
    more = random.Random(f"{seed}/{k}")  # its own draws, so that the rest of a tree stays as it was
    base = tempfile.mkdtemp(prefix="tree"); outer = os.path.join(base, "outer"); os.mkdir(outer); fill(outer, 0)
    home = os.path.join(base, "home"); os.makedirs(home + "/.config/git")
    extra = {}; where = rng.choice(["none", "none", "default", "home", "xdg", "global", "xdgenv", "both"]); rules = "\n".join(rng.sample(RULES, rng.randrange(1, 4))) + "\n"
    conf = rng.choice(["[user]\n\tname = x\n[core]\n\texcludesFile = ~/mine\n", "[core]\nexcludesfile=\"" + home + "/mine\"\n"])
    open(home + "/mine", "w").write(rules)
    if where in ("default", "both"): open(home + "/.config/git/ignore", "w").write(rules if where == "default" else "*.rs\n")
    if where in ("home", "both"): open(home + "/.gitconfig", "w").write(conf)
    if where == "xdg": open(home + "/.config/git/config", "w").write(conf)
    if where == "global": open(home + "/other", "w").write(conf); extra["GIT_CONFIG_GLOBAL"] = home + "/other"
    if where == "xdgenv": os.makedirs(home + "/x/git"); open(home + "/x/git/ignore", "w").write(rules); extra["XDG_CONFIG_HOME"] = home + "/x"
    dirs = [d for d, _, _ in os.walk(outer)]
    kind = rng.choice(["plain", "repo", "nested", "inside"])
    root = outer
    if kind == "repo": repo(outer)
    if kind == "nested": repo(rng.choice(dirs[1:] or [outer]))
    if kind == "inside": repo(outer); root = rng.choice(dirs)
    cwd = rng.choice([root, root, root, base, "/", outer, rng.choice(dirs), os.path.join(home, ".config")])
    extras(dirs)
    other = base + root[len(base):].swapcase()
    if sys.platform == "darwin" and more.random() < 0.3 and os.path.isdir(other): root = other
    want = index(fff, root, 1, cwd)
    for t in (1, 2, 8, 16):
        got = index(new, os.path.relpath(root, cwd) if t == 2 else root, t, cwd)
        if got != want:
            bad += 1; kinds["DIFF " + kind] = kinds.get("DIFF " + kind, 0) + 1
            if bad < 4: print("DIFF", kind, "threads", t, "cwd", cwd, "global", where, repr(rules), root, len(want.splitlines()), len(got.splitlines()))
            a, b = set(want.splitlines()), set(got.splitlines())
            if bad < 4: print("  only fff:", list(a - b)[:4], " only new:", list(b - a)[:4], "order" if a == b else "")
            break
    with open(base + "/queries", "w") as h: h.write("\n".join(rng.sample(["ts", "rs", "ab", "src", "lib a", "png", "log", "bldrs", "a", "", "*.rs", "!src md", "build/ d", "zz env", "makefile"], 6)) + "\n")
    for limit in (1, 3, 20, 0):
        t = rng.choice([1, 2, 8]); a, b = (search(root, cwd, t, limit, *more) for more in ([], ["--listed"])); rows += a.count(b"\nR")
        if a != b or not a:
            bad += 1; kinds["DIFF search"] = kinds.get("DIFF search", 0) + 1; got = b
            if bad < 4: print("DIFF search", kind, "limit", limit, "threads", t, root, list(set(a.splitlines()) ^ set(b.splitlines()))[:4])
            break
    kinds[kind] = kinds.get(kind, 0) + 1; files += len(want.splitlines())
    if got == want or bad > 1: shutil.rmtree(base)
    else: print("  kept", base)
print(f"seed {seed}: {count} trees, {files} files, {rows} hits, {bad} differ, {kinds}")
sys.exit(bad > 0)
