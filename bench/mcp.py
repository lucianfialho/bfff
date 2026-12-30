"""Tests `bfff mcp` as an MCP client: both kinds of protocol versions, wrong and hostile messages,
and that the tools find the same as the command line.

usage: mcp.py BFFF [DIR]    DIR: a folder to compare on, besides the small one made here
"""
import errno, json, os, random, re, subprocess, sys, tempfile, threading, time

NEW = "2026-07-28"
OLD = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
META = {"io.modelcontextprotocol/protocolVersion": NEW, "io.modelcontextprotocol/clientCapabilities": {}}
CLI_ENV = {**os.environ, "LC_ALL": "C.UTF-8"}
checks = 0


def check(ok, what):
    global checks
    checks += 1
    if not ok:
        sys.exit(f"FAILED: {what}")


class Server:
    def __init__(self, program, *args, cwd=None, env=None):
        self.p = subprocess.Popen([program, "mcp", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env=env)
        self.count = 0

    def raw(self, line):
        self.p.stdin.write(line + b"\n")
        self.p.stdin.flush()

    def read(self):
        line = self.p.stdout.readline()
        check(line.endswith(b"\n"), f"the server ended: {self.p.poll()} {line!r}")
        return json.loads(line.decode())  # strict: every line is UTF-8 and JSON

    def ask(self, method, params=None, new=False, **more):
        self.count += 1
        m = {"jsonrpc": "2.0", "id": self.count, "method": method, **more}
        if params is not None or new:
            m["params"] = {**(params or {}), **({"_meta": META} if new else {})}
        self.raw(json.dumps(m).encode())
        a = self.read()
        check(a["jsonrpc"] == "2.0" and a["id"] == m["id"], f"answers the request: {a}")
        return a

    def greet(self, version=OLD[0]):
        r = self.ask("initialize", {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})["result"]
        self.raw(b'{"jsonrpc":"2.0","method":"notifications/initialized"}')
        return r

    def call(self, tool, new=False, **args):
        """The text, the note, and whether it failed."""
        r = self.ask("tools/call", {"name": tool, "arguments": args}, new)["result"]
        texts = [c["text"] for c in r["content"]]
        check(all(c["type"] == "text" for c in r["content"]) and 1 <= len(texts) <= 2, f"one or two texts: {r}")
        return "".join(texts[:-1]), texts[-1], r["isError"]

    def end(self):
        self.p.stdin.close()
        check(self.p.wait(10) == 0 and self.p.stdout.read() == b"", "ends quietly with its input")


def cli(program, *args):
    p = subprocess.run([program, *args], capture_output=True, env=CLI_ENV)
    check(p.returncode in (0, 1), f"{args}: {p.stderr}")
    return p.stdout.decode()


def same_lines(shown, wanted):
    """Whether the tool shows the `path:line:column:text` lines of the command line, file by file.
    It cuts long lines in another way, so of those only the place is compared."""
    last, shown = None, iter(shown.splitlines())
    for line in wanted:
        path, n, _, text = line.split(":", 3)
        if path != last:
            if last is not None and next(shown, None) != "":
                return False
            if next(shown, None) != path:
                return False
            last = path
        got = next(shown, "")
        if not got.startswith(f"{n}: ") or (len(text.encode()) <= 200 and got != f"{n}: {text}"):
            return False
    return next(shown, None) is None


def make_tree(d):
    os.mkdir(os.path.join(d, ".git"))  # .gitignore counts only in a repository
    for name, text in {
        "src/net/client.ts": "export class NetClient {}\nconst x = 1\n// netclient again\n",
        "src/net/client_test.ts": "import { NetClient } from './client'\n",
        "src/ui/button.tsx": "export const Button = 1 // net\n",
        "docs/guide.md": "Use NetClient.\n\ttabs\tand \x1b[31mcolours\n",
        "escape.c": 'puts("done\\n");\n',
        "café.txt": "über\n",
        "many.txt": "".join(f"needle {i}\n" for i in range(500)),
        "long.js": "a" * 5000 + "\n" + "é" * 150 + "findme" + "é" * 400 + "\n",
        ".gitignore": "ignored/\n",
        "ignored/secret.txt": "NetClient secret\n",
    }.items():
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    for name in [b"bad\nname\x1b.txt", b"bad\xff.txt"]:  # the second is not UTF-8 and is left out
        try:
            with open(os.path.join(os.fsencode(d), name), "wb") as f:
                f.write(b"oddfile \xff\xfe line\n")
        except OSError as e:
            if e.errno != errno.EILSEQ:  # APFS refuses names that are not UTF-8
                raise
    with open(os.path.join(d, "outside.txt"), "w") as f:
        f.write("placeholder\n")
    os.remove(os.path.join(d, "outside.txt"))
    os.symlink("/etc/passwd", os.path.join(d, "outside.txt"))
    # a different time for each file, so that the order is settled
    for i, (at, _, names) in enumerate(sorted(os.walk(os.fsencode(d)))):
        for j, n in enumerate(sorted(names)):
            os.utime(os.path.join(at, n), (1_700_000_000 + i * 100 + j,) * 2, follow_symlinks=False)


def protocol(program, d):
    # 2026-07-28: no greeting, every request names its version
    s = Server(program, d)
    r = s.ask("server/discover", new=True)["result"]
    check(r["resultType"] == "complete" and r["supportedVersions"] == [NEW] and r["capabilities"] == {"tools": {}}, r)
    check(r["ttlMs"] > 0 and r["cacheScope"] == "private" and r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "bfff", r)
    tools = s.ask("tools/list", new=True)["result"]
    check(tools["resultType"] == "complete" and [t["name"] for t in tools["tools"]] == ["find_files", "grep"], tools)
    for t in tools["tools"]:
        schema = t["inputSchema"]
        check(schema["type"] == "object" and set(schema["required"]) <= set(schema["properties"]), t)
        check(t["annotations"] == {"readOnlyHint": True, "openWorldHint": False}, t)
    check("client.ts" in s.call("find_files", new=True, query="client")[0], "find_files")
    check(s.ask("ping", new=True)["error"]["code"] == -32601, "ping is gone in the new version")
    # without a version and without a greeting
    check(s.ask("tools/list")["error"]["code"] == -32602, "no version")
    e = s.ask("tools/list", {"_meta": {"io.modelcontextprotocol/protocolVersion": "1900-01-01", "io.modelcontextprotocol/clientCapabilities": {}}})["error"]
    check(e["code"] == -32022 and e["data"] == {"supported": [NEW, *OLD], "requested": "1900-01-01"}, e)
    check(s.ask("tools/list", {"_meta": {"io.modelcontextprotocol/protocolVersion": NEW}})["error"]["code"] == -32602, "no capabilities")
    s.end()

    # the older versions
    for v in [*OLD, "2099-01-01"]:
        s = Server(program, d)
        check(s.ask("ping")["result"] == {}, "ping before the greeting")
        r = s.greet(v)
        check(r["protocolVersion"] == (v if v in OLD else OLD[0]) and r["capabilities"] == {"tools": {}} and r["serverInfo"]["name"] == "bfff", r)
        check("resultType" not in s.ask("tools/list")["result"], "no new fields for old clients")
        check("client.ts" in s.call("find_files", query="client")[0], "find_files")
        s.end()

    # what is wrong gets the right error, and the server goes on
    s = Server(program, d)
    s.greet()
    for line, code, id in [
        (b"{", -32700, None), (b"nonsense", -32700, None), (b"\xff\xfe", -32700, None), (b'{"a":1} x', -32700, None),
        (b"[" * 100_000, -32700, None), (b'{"a":' * 50_000, -32700, None),
        (b"[]", -32600, None), (b"1", -32600, None), (b"null", -32600, None), (b"{}", -32600, None),
        (b'{"jsonrpc":"2.0","id":7}', -32600, 7), (b'{"jsonrpc":"2.0","id":7,"method":1}', -32600, 7),
        (b'{"jsonrpc":"1.0","id":7,"method":"ping"}', -32600, 7), (b'{"id":7,"method":"ping"}', -32600, 7),
        (b'{"jsonrpc":"2.0","id":null,"method":"ping"}', -32600, None), (b'{"jsonrpc":"2.0","id":{},"method":"ping"}', -32600, None),
        (b'{"jsonrpc":"2.0","id":7,"method":"resources/list"}', -32601, 7),
        (b'{"jsonrpc":"2.0","id":7,"method":"tools/call"}', -32602, 7), (b'{"jsonrpc":"2.0","id":7,"method":"tools/call","params":[1]}', -32602, 7),
        (b'{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"rm"}}', -32602, 7),
    ]:
        s.raw(line)
        a = s.read()
        check(a["error"]["code"] == code and a["id"] == id, f"{line[:80]!r}: {a}")
    # no answers: notifications, answers, empty lines; ids come back as they were
    for line in [b"", b"  \t", b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1}}', b'{"jsonrpc":"2.0","method":"tools/call"}',
                 b'{"jsonrpc":"2.0","id":3,"result":{}}', b'[{"jsonrpc":"2.0","method":"x"}]']:
        s.raw(line)
    for id in ["a\"b\\c\n\u2028é", "", 0, -5, 2**53 + 1, 1.5]:
        s.raw(json.dumps({"jsonrpc": "2.0", "id": id, "method": "ping"}).encode())
        a = s.read()
        check(a == {"jsonrpc": "2.0", "id": id, "result": {}}, f"id {id!r}: {a}")
    s.raw(b'[{"jsonrpc":"2.0","id":1,"method":"ping"},{"jsonrpc":"2.0","method":"x"},5,{"jsonrpc":"2.0","id":2,"method":"ping"}]')
    a = s.read()
    check([x["id"] for x in a] == [1, None, 2] and a[1]["error"]["code"] == -32600, a)
    s.end()


def wrong_calls(program, d):
    s = Server(program, d)
    s.greet()
    for tool, args, words in [
        ("find_files", {}, "`query` is missing"), ("find_files", {"query": 5}, "`query` has to be a string"),
        ("find_files", {"query": "x", "path": "src"}, "no argument `path`, only query, limit, offset"),
        ("find_files", {"query": "x", "limit": "many"}, "`limit` has to be"), ("find_files", {"query": "x", "offset": -1}, "`offset` has to be"),
        ("find_files", {"query": "x", "limit": 1e300}, "`limit` has to be"), ("find_files", {"query": "**/*.ts x"}, "is a glob"),
        ("grep", {}, "`pattern` is missing"), ("grep", {"pattern": ""}, "is empty"), ("grep", {"pattern": "a\nb"}, "one line"),
        ("find_files", {"query": "a " * 501}, "longer than"), ("grep", {"pattern": "a" * 1001}, "longer than"), ("grep", {"pattern": "a", "filter": "a " * 501}, "longer than"),
        ("find_files", {"query": "café"}, "only have ASCII"), ("grep", {"pattern": "x", "filter": "*.{ts,tsx}"}, "is a glob"), ("grep", {"query": "x"}, "no argument `query`"),
        ("grep", {"or": ["x"]}, "`pattern` is missing"), ("grep", {"pattern": "x", "or": "y"}, "has to be a list"), ("grep", {"pattern": "x", "or": ["y", 1]}, "each text in `or` has to be a string"),
        ("grep", {"pattern": "x", "or": ["y", ""]}, "a text in `or` is empty"), ("grep", {"pattern": "x", "or": ["a\nb"]}, "one line"), ("grep", {"pattern": "x", "or": ["y"] * 21}, "more than 20"),
        ("grep", {"pattern": "x", "or": ["a" * 1001]}, "longer than"),
    ]:
        text, note, failed = s.call(tool, **args)
        check(failed and text == "" and words in note, f"{tool} {args}: {note}")
    for args in [[], 5, "x"]:
        r = s.ask("tools/call", {"name": "grep", "arguments": args})["result"]
        check(r["isError"], f"arguments {args}: {r}")
    # what models send for numbers
    for n in [3, 3.0, "3", None]:
        check(s.call("grep", pattern="needle", limit=n)[0].count("needle") == (n and 3 or 50), f"limit {n!r}")
    s.end()


def results(program, d):
    s = Server(program, d)
    s.greet()
    found = lambda **a: s.call("find_files", **a)[0].splitlines()
    grep = lambda **a: s.call("grep", **a)[0]
    check(found(query="buton") == ["src/ui/button.tsx"], "a typo")
    check(set(found(query="client *.ts !test")) == {"src/net/client.ts"}, "constraints")
    check(s.call("find_files", query="zzzqqq") == ("", "No file matches.", False), "nothing found")
    check("ignored/secret.txt" not in found(query="", limit=200), "ignored files stay out")
    # hostile names and contents cannot break a line or reach a terminal
    odd = [x for x in found(query="", limit=200) if x.startswith("bad")]
    check(len(odd) == 1 and odd[0] == "bad\\x0Aname\\x1B.txt", f"odd name: {odd}")
    check(grep(pattern="oddfile").splitlines()[1] == "1: oddfile \ufffd\ufffd line", "invalid UTF-8")
    check("2: \ttabs\tand \\x1B[31mcolours" in grep(pattern="colours"), "control characters")
    # the pattern is literal, also where the command line would see a constraint
    exact = grep(pattern="NetClient").splitlines()
    check(len(exact) == 8 and "ignored" not in "".join(exact) and "3: // netclient again" not in exact, f"case: {exact}")
    check(grep(pattern="netclient", filter="src/net/ !test").splitlines() == ["src/net/client.ts", "1: export class NetClient {}", "3: // netclient again"], "smart case")
    check(grep(pattern="// net", filter="*.tsx *.md").splitlines() == ["src/ui/button.tsx", "1: export const Button = 1 // net"], "extensions")
    check(grep(pattern="export", filter="button").splitlines()[0] == "src/ui/button.tsx", "a word in the path")
    check(grep(pattern="net/ *.ts") == "" and grep(pattern="!test") == "", "no constraints in the pattern")
    check(grep(pattern='done\\n"') == 'escape.c\n1: puts("done\\n");\n', "a backslash and an n")
    check(found(query="caf")[0] == "café.txt" and grep(pattern="über") == "café.txt\n1: über\n", f"other letters: {found(query='caf')} {grep(pattern='über')}")
    check(s.call("find_files", query="ab " * 333)[2] is False and s.call("grep", pattern="x" * 1000)[2] is False, "as long as allowed")
    check(s.call("grep", pattern="qqzz")[1].startswith("No line matches in"), "nothing found")
    # why nothing was found
    hint = lambda **a: s.call("grep", **a)[1].partition("files.")[2]
    check("without capital letters" in hint(pattern="netCLIENT") and hint(pattern="netQQZZ") == hint(pattern="qqzz") == hint(pattern="NetClient", filter="*.c") == hint(pattern="Über") == "", "a hint about case")
    check("in `or`" in hint(pattern="NetClient|Button") and hint(pattern="NetClient|Button", **{"or": ["qqzz"]}) == hint(pattern="done|x", **{"or": ["export"]}) == "", "a hint about regular expressions")
    check("whole filter" in hint(pattern="export", filter="src/net/ src/ui/") and hint(pattern="qqzz", filter="src/net/") == "", "a hint about the filter")
    # several texts, each with its own case
    either = lambda *texts, **a: s.call("grep", pattern=texts[0], **{"or": list(texts[1:])}, **a)
    check(either("class NetClient", "BUTTON =", "button =", filter="src/")[:2] == ("src/ui/button.tsx\n1: export const Button = 1 // net\n\nsrc/net/client.ts\n1: export class NetClient {}\n", "2 matching lines, these are all. None has `BUTTON =`. Some do when case is ignored: search without capital letters."), f"several texts: {either('class NetClient', 'BUTTON =', 'button =', filter='src/')}")
    check(either("qqzz", "ab|c")[:2] == ("", s.call("grep", pattern="qqzz")[1]), "none of several texts")
    check(either("needle", "qqzz", "NetClient")[1].endswith("there are more: offset 50."), "what is absent shows on the last page only")
    check(either("needle 499", "qqzz", "ab`c")[1].endswith("these are all. None has `qqzz` or `ab`c`."), "absent texts")
    check(either("needle 7")[0] == grep(pattern="needle 7") == s.call("grep", pattern="needle 7", **{"or": None})[0], "an empty list")
    # nothing outside the folder
    check(grep(pattern="root:") == "", "links are not followed")
    long = grep(pattern="findme").splitlines()[1]
    check(long.startswith("2: ...é") and long.endswith("é...") and "findme" in long and len(long.encode()) < 230, f"long line: {long}")
    check(grep(pattern="again", context=1) == "src/net/client.ts\n2- const x = 1\n3: // netclient again\n", "lines around a match")
    # pages
    lines, at = [], 0
    while True:
        text, note, _ = s.call("grep", pattern="needle", limit=200, offset=at)
        lines += text.splitlines()[1:]
        if "there are more" not in note:
            break
        at = int(note.split("offset ")[1].split(".")[0])
    check(lines == [f"{i + 1}: needle {i}" for i in range(500)], f"grep pages: {len(lines)}")
    check(s.call("grep", pattern="needle", offset=9999)[0] == "" and s.call("find_files", query="", offset=9999)[0] == "", "past the end")
    # every call sees the files as they are
    p = os.path.join(d, "src", "brandnew.ts")
    with open(p, "w") as f:
        f.write("freshly written\n")
    check(found(query="brandnew") == ["src/brandnew.ts"] and grep(pattern="freshly") == "src/brandnew.ts\n1: freshly written\n", "a new file")
    os.remove(p)
    check(found(query="brandnew") == [] and grep(pattern="freshly") == "", "a deleted file")
    s.end()


def same_as_cli(program, d, seed, indexed):
    """The tools and the command line on names and words from the folder itself."""
    rng = random.Random(seed)
    paths = [p for p in cli(program, "find", d, "", "--limit", "0").splitlines()]
    paths = [p.split("\t", 2)[2] for p in paths if "\\x" not in p]
    with tempfile.TemporaryDirectory() as cache:
        env = {**CLI_ENV, "XDG_CACHE_HOME": cache}
        s = Server(program, d, *(["--indexed"] if indexed else []), env=env)
        s.greet()
        for _ in range(25):
            name = os.path.basename(rng.choice(paths))
            q = rng.choice([name, name[:5], name[1:].replace("e", "", 1), name.lower()[:8] + " src/"])
            want = [x.split("\t", 2)[2] for x in cli(program, "find", d, q, "--limit", "60").splitlines()]
            got = s.call("find_files", query=q, limit=30)[0].splitlines() + s.call("find_files", query=q, limit=30, offset=30)[0].splitlines()
            check(got == want, f"find {q!r}: {got[:5]} {want[:5]}")
        compared = both = 0
        for _ in range(12):
            try:
                with open(os.path.join(d, rng.choice(paths)), encoding="utf-8") as f:
                    start = f.read(20000)
            except (OSError, UnicodeDecodeError):
                continue
            words = [w for w in start.split() if w.isalnum() and len(w) > 3]
            if not words:
                continue
            w = rng.choice(words)
            text, note, failed = s.call("grep", pattern=w, limit=40)
            want = [x for x in cli(program, "grep", d, w, "--limit", "40").splitlines()][:40]
            check(not failed and len(want) > 0 and same_lines(text, want), f"grep {w!r}: {note}")
            compared += 1
            # several words show the lines that one search for each shows
            names = sorted(set(re.findall(r"\w{10,}", start)))
            some, want, most = [], set(), rng.randint(2, 4)
            for w in rng.sample(names, min(len(names), 8)):
                if len(some) == most: break
                lines = cli(program, "grep", d, w, "--limit", "0").splitlines()
                if len(lines) <= 500:
                    some.append(w)
                    want |= {tuple(x.split(":", 2)[:2]) for x in lines}
            if len(some) > 1:
                got, at = [], 0
                while at is not None:
                    text, note, _ = s.call("grep", pattern=some[0], limit=200, offset=at, **{"or": some[1:]})
                    for block in filter(None, text.split("\n\n")):
                        path, *lines = block.splitlines()
                        got += [(path, x.split(":")[0]) for x in lines]
                    at = int(note.split("offset ")[1].split(".")[0]) if "there are more" in note else None
                check(len(set(got)) == len(got) and set(got) == want, f"grep {some}: {len(got)} lines instead of {len(want)}")
                both += 1
        check(compared > 5 and both > 5, f"only {compared} and {both} greps to compare")
        s.end()


def garbage(program, d, seed):
    """Changed messages: whatever comes in, the server stays up and answers in JSON."""
    rng = random.Random(seed)
    s = Server(program, d)
    s.greet()
    good = [json.dumps(m, ensure_ascii=False).encode() for m in [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "grep", "arguments": {"pattern": "NetClient é", "filter": "*.ts !test src/", "limit": 5, "offset": 1, "or": ["export", "Button"]}}},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "find_files", "arguments": {"query": "client.ts:12 \\*x", "limit": "5"}, "_meta": META}},
        {"jsonrpc": "2.0", "id": "x", "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}]]
    for i in range(3000):
        b = bytearray(rng.choice(good))
        for _ in range(rng.randint(1, 6)):
            at = rng.randrange(len(b))
            what = rng.randrange(4)
            if what == 0: b[at] = rng.randrange(256)
            elif what == 1: del b[at:at + rng.randint(1, 12)]
            elif what == 2: b[at:at] = rng.choice([b'"', b"{", b"}", b"[", b"\\u0000", b"\\ud800", b"-1", b"1e999", b"null", bytes(rng.randrange(256) for _ in range(4))])
            else: b[at:at] = b[rng.randrange(len(b)):][:20]
            if not b: b = bytearray(b"{")
        s.raw(bytes(b).replace(b"\n", b" "))
        s.raw(b'{"jsonrpc":"2.0","id":"after-%d","method":"ping"}' % i)
        while True:
            a = s.read()
            if isinstance(a, dict) and a.get("id") == f"after-{i}":
                break
    s.end()


def has(line, text):
    """Whether `text` is on the line; without capital letters in it, case is ignored."""
    return text in (line.lower() if text == text.lower() else line)


def with_context(files, texts, before, after, limit, offset):
    """What grep has to answer, made in a plain way: the text and where the next page starts.
    `files`: names and contents, newest first; lines with one of `texts` are short."""
    cut = lambda l: (l[:200] + b"..." if len(l) > 200 else l).decode()
    places = [(name, lines, i) for name, text in files for lines in [text.split(b"\n")] for i, l in enumerate(lines) if any(has(l, t) for t in texts)]
    out, last, shown = "", None, -1
    for k in range(offset, min(offset + limit, len(places))):
        if len(out.encode()) >= 30_000:
            return out, k
        name, lines, i = places[k]
        end = len(lines) - (lines[-1] == b"")
        if name != last:
            out += ("\n" if out else "") + name + "\n"
            shown = max([j for n, _, j in places[max(k - 1, 0):k] if n == name], default=-1)
        first = max(i - before, shown + 1)
        if name == last and before + after and first > shown + 1:
            out += "--\n"
        stop = min([j for n, _, j in places[k + 1:k + 2] if n == name] + [end, i + after + 1])
        for j in range(first, stop):
            out += f"{j + 1}{':' if j == i else '-'} {cut(lines[j].rstrip(bytes([13])))}\n"
        last, shown = name, stop - 1
    return out, offset + limit if len(places) > offset + limit else None


def context(program, seed):
    """Lines around matches, on random files and pages."""
    rng = random.Random(seed)
    pages = 0
    with tempfile.TemporaryDirectory() as d:
        files = []
        for i in range(12):
            rare = rng.choice([2, 5, 40])
            lines = [rng.choice([b"a needle", b"needle needle"]) if rng.randrange(rare) == 0 else rng.choice([b"", b"\tx = 1", b"other " * rng.randint(1, 60), "é ü".encode()])
                     for _ in range(rng.choice([1, 2, 7, 60, 400]))]
            text = b"".join(l + rng.choice([b"\n", b"\n", b"\r\n"]) for l in lines)
            if rng.randrange(3) == 0: text = text.rstrip(b"\r\n") or b"x"
            files.insert(0, (f"f{i}.txt", text))
            p = os.path.join(d, f"f{i}.txt")
            with open(p, "wb") as f: f.write(text)
            os.utime(p, (1_700_000_000 + i,) * 2)
        s = Server(program, d)
        s.greet()
        for before, after in [(0, 0), (1, 1), (2, 2), (30, 30), (0, 4), (3, 0), (1, 50)]:
            for limit in [1, 7, 200]:
                at = 0
                for page in range(25):
                    if at is None: break
                    text, note, failed = s.call("grep", pattern="needle", limit=limit, offset=at, **({"context": before} if before == after else {"after": after} if not before else {"context": before, "after": after}))
                    want, more = with_context(files, [b"needle"], before, after, limit, at)
                    check(not failed and text == want, f"seed {seed}, context {before} {after}, limit {limit}, offset {at}: {text!r} instead of {want!r}")
                    check((f"there are more: offset {more}." in note) if more else "these are all" in note, f"{note} instead of {more}")
                    check("without context" not in note, note)
                    pages, at = pages + 1, more
                    if page == 5 and more: at += rng.randrange(100)
        s.end()
    check(pages > 20, f"only {pages} pages")


def several_texts(program, seed):
    """Any of several texts, on random files, with and without an index of their contents."""
    rng = random.Random(seed)
    words = [b"alpha", b"Alpha", b"ALPHA", b"alphabet", b"betalpha", b"beta", b"Beta max", b"x", b"xx", b"a=b", b"{}"]
    used = rng.sample(words, 6)
    some = lambda: rng.choice([w for w in words if w not in (b"x", b"xx")] + [b"x", b"nowhere", b"No Where", b"AlphaBet", b"betA MAX"])
    pages = missing = other_case = 0
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cache:
        files = []
        for i in range(10):
            text = b"\n".join(b" ".join(rng.choices(used + [b"filler"] * 60, k=rng.randint(0, 9))) for _ in range(rng.choice([1, 9, 40, 300]))) + b"\n"
            if i == 5: text += (b"filler " * 200 + b"\n") * 400 + b"xx Beta max\n"  # searched in pieces
            files.insert(0, (f"f{i}.txt", text))
            p = os.path.join(d, f"f{i}.txt")
            with open(p, "wb") as f: f.write(text)
            os.utime(p, (1_700_000_000 + i,) * 2)
        every = [l for _, text in files for l in text.split(b"\n")]
        distinct = set(every)
        for args in [], ["--threads", "1"], ["--indexed"]:
            s = Server(program, d, *args, env={**CLI_ENV, "XDG_CACHE_HOME": cache})
            s.greet()
            for _ in range(30):
                texts = [some() for _ in range(rng.randint(1, 7))]
                before, after, limit, at = rng.choice([0, 0, 2]), rng.choice([0, 3]), rng.choice([5, 200]), rng.choice([0, 0, 9])
                text, note, failed = s.call("grep", pattern=texts[0].decode(), context=before, after=after, limit=limit, offset=at, **{"or": [t.decode() for t in texts[1:]]})
                want, more = with_context(files, texts, before, after, limit, at)
                check(not failed and text == want, f"seed {seed}, {args}, {texts}, context {before} {after}, limit {limit}, offset {at}: {text!r} instead of {want!r}")
                check((f"there are more: offset {more}." in note) if more else "these are all" in note or "No line matches" in note, f"{note} instead of {more}")
                # what is said about absent texts
                absent = [t for t in texts if not any(has(l, t) for l in distinct)]
                all_seen = sum(any(has(l, t) for t in texts) for l in every) <= at + limit
                named = all_seen and 0 < len(absent) < len(texts)
                check((f" None has `{'` or `'.join(t.decode() for t in absent)}`." in note) if named else "None has" not in note, f"{texts}: {note}")
                lower = all_seen and any(t != t.lower() and has(l, t.lower()) for t in absent for l in distinct)
                check(("case is ignored" in note) == lower, f"{texts}: {note}")
                pages, missing, other_case = pages + 1, missing + named, other_case + lower
            s.end()
    return pages, missing, other_case


def far_apart(program):
    """Texts that lie across the pieces in which large files are read, and in files that several threads search."""
    with tempfile.TemporaryDirectory() as d:
        for i in range(60):
            text = b"filler\n" * 37_440 + b"." * (64 - i) + b"a longer text" + b"\nfiller" * 10 if i < 16 else b"word%dx\n" % i
            p = os.path.join(d, f"f{i:02}.txt")
            with open(p, "wb") as f: f.write(text)
            os.utime(p, (1_800_000_000 - i,) * 2)
        s = Server(program, d, "--threads", "4")
        s.greet()
        found = lambda *texts: s.call("grep", pattern=texts[0], **{"or": list(texts[1:])})
        text, note, _ = found("zq", "a longer text")
        check([l for l in text.splitlines() if ".txt" in l] == [f"f{i:02}.txt" for i in range(16)] and note.endswith("None has `zq`."), f"across pieces: {text} {note}")
        for _ in range(20):
            check(found("word16x", "word40x", "word59x", "word58x") == ("f16.txt\n1: word16x\n\nf40.txt\n1: word40x\n\nf58.txt\n1: word58x\n\nf59.txt\n1: word59x\n", "4 matching lines, these are all.", False), "in many files")
        s.end()


def context_limits(program):
    """Lines that are endless or no text, and what counts as too many."""
    with tempfile.TemporaryDirectory() as d:
        for name, text in {"a": b"x" * 9_000_000 + b"\nneedle 1\n" + b"\x80" * 300_000 + b"end", "b": b"\r\r\n\x1b[31m\r\nneedle 2\n\n\n", "c": b"needle 3"}.items():
            with open(os.path.join(d, name), "wb") as f: f.write(text)
        s = Server(program, d)
        s.greet()
        text = s.call("grep", pattern="needle 1", context=2)[0]
        check(text.startswith("a\n1- " + "x" * 200 + "...\n2: needle 1\n3- \ufffd") and len(text) < 700, f"long lines: {len(text)} {text[:300]!r}")
        check(s.call("grep", pattern="needle 2", context=9)[0] == "b\n1- \n2- \\x1B[31m\n3: needle 2\n4- \n5- \n", "control characters and empty lines")
        check(s.call("grep", pattern="needle 3", context=9)[0] == "c\n1: needle 3\n", "a file of one line")
        check(s.call("grep", pattern="needle 3", context=10**6)[2] is False and s.call("grep", pattern="needle", context=-1)[2] and s.call("grep", pattern="needle", context="x")[2], "how many lines")
        s.end()


def replaced_file(program):
    """Another program keeps replacing a file. What the matches and the lines around them come
    from must be one version of it, or there are no lines around them."""
    versions = [b"abc\nneedle\nlast\n", b"\n\n\n\nneedle\nlast\n"[:17], b"one\nneedle\nmore\n", b"first\nneedle\nx\nx"[:17]]
    check(len({len(v) for v in versions}) == 1, "all of one size, so that only their contents tell")
    whole = {with_context([("f.txt", v)], [b"needle"], 30, 30, 50, 0)[0] for v in versions}
    bare = {with_context([("f.txt", v)], [b"needle"], 0, 0, 50, 0)[0] for v in versions}
    seen = [0, 0]
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory(dir=os.path.dirname(d)) as other:
        def write(i):
            with open(os.path.join(other, "f"), "wb") as f: f.write(versions[i % len(versions)])
            os.rename(os.path.join(other, "f"), os.path.join(d, "f.txt"))

        stop = threading.Event()

        def replace():
            i = 0
            while not stop.is_set():
                write(i)
                i += 1

        write(0)
        s = Server(program, d)
        s.greet()
        writer = threading.Thread(target=replace, daemon=True)
        writer.start()
        end = time.monotonic() + 3
        try:
            while time.monotonic() < end:
                text, note, failed = s.call("grep", pattern="needle", context=30)
                alone = "without context" in note
                check(not failed and (text in bare if alone else text in whole or text == ""), f"a mixture: {text!r} {note}")
                seen[alone] += 1
        finally:
            stop.set()
            writer.join()
        s.end()
    check(seen[0] > 100, f"{seen} answers with and without context")


def shrinking_file(program):
    """Another program keeps emptying and rewriting a large file. Reading it through a memory map
    would end the server with a bus error."""
    with tempfile.TemporaryDirectory() as d:
        text = b"a line of text\n" * 500_000 + b"needle\n"
        fd = os.open(os.path.join(d, "large.txt"), os.O_CREAT | os.O_WRONLY)
        os.pwrite(fd, text, 0)
        stop = threading.Event()

        def rewrite():
            while not stop.is_set():
                os.ftruncate(fd, 0)
                os.pwrite(fd, text, 0)

        s = Server(program, d)
        s.greet()
        writer = threading.Thread(target=rewrite, daemon=True)
        writer.start()
        end = time.monotonic() + 3
        while time.monotonic() < end:
            check(not s.call("grep", pattern="absent")[2], "a grep while a file shrinks")
            shown = s.call("grep", pattern="needle", context=1)[0]
            check(shown in ("", "large.txt\n500001: needle\n", "large.txt\n500000- a line of text\n500001: needle\n"), f"context while a file shrinks: {shown!r}")
        stop.set()
        writer.join()
        check(s.call("grep", pattern="needle")[0] == "large.txt\n500001: needle\n", "a grep afterwards")
        s.end()
        os.close(fd)


def main():
    program = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        make_tree(d)
        protocol(program, d)
        wrong_calls(program, d)
        results(program, d)
        for seed in range(3):
            garbage(program, d, seed)
        for seed in range(12):
            context(program, seed)
        pages, missing, other_case = map(sum, zip(*(several_texts(program, seed) for seed in range(6))))
        check(missing > 20 and other_case > 20, f"{pages} pages, {missing} with absent texts, {other_case} with texts in another case")
        far_apart(program)
        context_limits(program)
        replaced_file(program)
        shrinking_file(program)
        s = Server(program, cwd=d)
        s.greet()
        check("client.ts" in s.call("find_files", query="client")[0], "the current folder is the default")
        s.end()
        for args, cwd in [(["/no/such/folder"], None), ([os.path.join(d, "many.txt")], None), (["--nonsense"], d), ([], "/")]:
            p = subprocess.run([program, "mcp", *args], stdin=subprocess.DEVNULL, capture_output=True, cwd=cwd)
            check(p.returncode in (1, 2) and p.stdout == b"" and p.stderr, f"mcp {args}: {p}")
    if len(sys.argv) > 2:
        for indexed in [False, True]:
            same_as_cli(program, os.path.realpath(sys.argv[2]), 1, indexed)
    print(f"mcp: {checks} checks ok")


main()
