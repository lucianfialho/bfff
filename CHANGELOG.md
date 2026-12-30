# Changelog

## Unreleased

New: **Macs with Apple Silicon**, from macOS 15 on. A release also gets a ready-made program for them, `bfff-macos-arm64.tar.gz`, once the checks on an Apple Silicon Mac, the comparison with fff among them, have passed. [How it differs from Linux](./README.md#command-line).

- Outside a git repository, bfff skips the folders in `Library` that fff skips on a Mac.
- macOS opens paths of at most 1,023 bytes: as in fff, a folder past that is not read, and a file past it is listed but not searched.
- For Blood programs that use bfff as a package: `Lanes` has a new variant, `Neon`, and `ContentIndex.build` and `build_and_save` now need `std.sys.Env`.
- A root typed in another letter case or Unicode form than on disk is taken as the disk spells it, as in fff.
- Threads are sized much as fff sizes them there: half of the cores walk folders and build the content index, and `grep` gets one thread for each core of the fastest kind (on a chip with two kinds of fast cores, fewer than fff takes). With all cores these were slower on an M3 Pro. File search still ranks names on all cores.

Fixed, compared with fff:

- **On aarch64, Apple Silicon included, fuzzy search gave other scores and results.** bfff used the AVX2 lane layout where fff uses a NEON one.
- **A linked worktree counted as a repository when its record did not hold its real path**, such as after it was moved with `mv`, or when the record led there through a symbolic link.
- Near the longest path that the system opens, bfff read ignore files, and counted repositories, that fff cannot open.

New in the checks: they run on macOS too, without GNU tools (`bench/bench.py` and `bench/rivals.py` cannot pin cores there), and `bench/fuzz_index.py` writes the records of some linked worktrees as if these had been moved.

## 0.7.0 - 2026-12-29

New:

- **`grep` of `bfff mcp` can look for several words at once**: `or` takes up to 20 texts next to `pattern`, and the answer has the lines with any of them. Each text has its own case, so the lines are those of one search for each. Words that are nowhere are named.
- When `grep` finds nothing and the pattern has a `|`, the answer says that it is taken literally.
- For Blood programs that use bfff as a package: `multi_grep`, a port of fff's search for several texts. CI compares it with fff's. `GrepLines.span_end` replaces `GrepResult.pattern_len`.

Corrected: the README said that the process of `bfff mcp` holds about 20 MB between calls. That is only so without matches in very large files; it now says how much more it can be.

## 0.6.0 - 2026-12-29

New in `bfff mcp`:

- **`grep` can show the lines around a match**: `context` for lines before and after it, `after` for lines after it only, as for a function found by its declaration. Matches close to each other share their lines. If a file changes during the search, its matches come without them, and the answer says so.
- An answer of `grep` ends after about 30 KB, at a match, and says where the next one starts.
- When `grep` finds nothing, it says if the capital letters in the pattern are the reason, or that no path fits the whole filter. Both happened to Claude when we tried the server in Claude Code.

## 0.5.1 - 2026-12-29

Fixed:

- **`bfff mcp` and `bfff grep` could crash when another program shortened a file of 256 KiB or more while they searched it.** They mapped such files into memory, which ends in a bus error. Now they read them, in pieces of 256 KiB. That is as fast as before and needs less memory: 14 MB instead of 25 for a search of all Linux sources with 4 threads. Only listing every match (`--limit 0`) takes 3–20% longer.
- **`grep` showed lines of binary files that it did not know by their extension**, such as compiled programs. A file with a NUL byte is now left out, as in fff.

Corrected: **the README overstated how much faster bfff builds its index.** It compared with fff built from source with default options, but fff's releases use another folder walker, which is faster. Against the released library, bfff builds the index at 1.8–2.4x its speed on the same 4 cores, not 2.6–3.7x, and at 1.2–1.6x with the same number of threads. [`bench/released.py`](./bench/released.py) measures it. File search and grep do not depend on the walker.

New in the checks: `bench/fuzz_grep.py` compares grep with fff on random binary files, and `bench/mcp.py` rewrites a file while the server searches it.

## 0.5.0 - 2026-12-28

New: **`bfff mcp`, an MCP server** that gives AI agents two tools, `find_files` and `grep`. They only read, and only below one folder. Every call lists the folder again, so results are never out of date and nothing has to watch the files. It needs no new dependency and no new capability, and makes the program 0.2 MB bigger. [How to set it up](./README.md#ai-agents).

## 0.4.0 - 2026-12-28

New: **a ready-made program for Linux**, `bfff-linux-x86_64.tar.gz`, so that you need neither Blood nor Clang. It runs on x86-64 with AVX2 and glibc 2.34 or newer (Ubuntu 22.04, Debian 12, RHEL 9 and later), and it is the same file that CI compared with fff. `bfff --version` prints the version.

Faster listing of files. Measured on one laptop, with the sources of VS Code and Linux:

- The index builds 1.4x as fast as in 0.3.1 with 1 thread, and 1.6–2.2x with 4. Folders are listed with direct system calls into buffers that are used again, and files are looked up relative to their open folder.
- `bfff find` is 2.0–3.6x as fast. It no longer asks the system for the size and time of every file, only for those of the files that tie for a place on the page. When thousands tie, it is 1.2–1.4x as fast.
- `rg --files | fzf` now takes 3.1–4.9x as long as `bfff find` on the laptop. On a server, measured after the release, it takes 1.9–2.9x as long; 0.3.1 lost there by up to 1.9x.
- Searching an index that is already in memory is as fast as before, and memory use is the same or slightly lower.

Fixed, all compared with fff:

- **A rule such as `!.git*` in an ignore file made bfff index the inside of `.git`**, whose `config` can hold credentials. It never does that now, like fff.
- Outside a git repository and with two or more threads, 0.2.0 to 0.3.1 listed files in `target/debug`, `go/pkg/mod` and other skipped folders whose rule spans two folders. With one thread they were right.
- Files whose details cannot be read are listed with size 0 and time 0 instead of left out.
- With a relative path as the root, bfff went slightly deeper than fff near the longest path that the system opens.
- An unreadable root folder is now an error instead of an empty result with a warning.

For programs that use bfff as a package:

- `Index.build` and `Index.build_stamped` also need `std.os.Libc` and `walk.DarwinBulkSys`, and the dependency on bfff needs `allow_ffi: true`.
- New: `Index.list` and `search_listing`, which work without sizes and times, and `Query.ranks`.
- The compiler can no longer rule out that code in bfff opens a network connection. [SECURITY.md](./SECURITY.md#limits-you-should-know) explains why.

## 0.3.1 - 2026-12-28

Fixed: **0.2.0 and 0.3.0 could give wrong fuzzy search results when built with Clang 18**, which is the default on Ubuntu 24.04. Some files were missing, others appeared more than once, and with two or more threads the order changed on every run. If you built one of these versions with Clang 18, build again with 0.3.1.

- The cause is a bug in Clang 18: it turns the sum that finds the next slot of a queue into an invalid instruction. Clang 16, 17, 19, 20 and 21 build the old versions correctly. bfff now stores the slot itself, so the sum is gone. Search is as fast as before.
- Building the file list was not affected, and grep found the same lines as ripgrep in the searches that were compared.
- CI missed it because the unit tests only ran on the unoptimized build, and because GitHub's own build happened to come out right. The tests now also run on the optimized build, where they fail for 0.3.0 built with an affected Clang.

Checked with Clang 18: the complete output equals fff's on VS Code and Linux, and 9,000 random folders gave no difference.

New: `bench/rivals.py` compares bfff with ripgrep and fzf, and the README has the results, including where bfff loses.

## 0.3.0 - 2026-12-28

New: a content index, so that a grep reads only the files that can match. The output stays the same.

- `grep --indexed` saves the index in the user's cache folder, and later commands use it. Files that changed since are read as before.
- `grep --queries FILE --content-index` builds the index in memory for a batch of queries.
- `index DIR --content-index` prints the size of the index.

Without these options, grep is as fast as in 0.2.0, and memory is the same. The program grew from 1.03 to 1.11 MB.

Faster, measured on one laptop with VS Code's sources:

- Fuzzy search, about 1.1x: a file whose bound is too low is dropped before anything about it is read, and the scan of eight paths writes through one slice.
- Building the content index, about 1.25x to 1.3x: the groups of 32 runs are hashed at once.

Checks: the tests give the hot loops a budget of no allocations and no buffer copies, and `blood bench bfff_bench_tests.blood` times them. `bench/verify.sh` also compares grep with both kinds of content index to fff, `bench/fuzz_saved.py` changes files and damages indexes behind bfff's back, and `bench/bench.py` measures both programs with a content index.

## 0.2.0 - 2026-12-28

Faster:

- File search ranks only the files that can still reach the page. A bit-parallel scan of eight paths at a time gives each path an upper bound on its score, and most paths never reach Smith-Waterman.
- The index is built in parallel by workers that share folders.
- Grep tests three rare bytes of the pattern at once, reuses its buffers, and searches files in parallel without waiting between batches. A page that fills up after a few files no longer wakes the other threads.
- Folder and text filters (`src/`, `!test`) compare 32 positions at a time.

Fixed, all found by comparing with fff:

- Scores follow the SIMD layout that fff picks on the same CPU. 0.1.0 always used the AVX-512 layout, so on other CPUs some scores differed from fff's.
- The user's own ignore file (git's `core.excludesFile`) is obeyed inside repositories.
- `.rgignore` files are no longer obeyed; fff ignores them.
- A stray or broken `.git` no longer makes a folder count as a repository, and a `.git` that is a symbolic link counts as what it leads to.
- An uppercase letter of any alphabet makes a grep case-sensitive, not only A to Z.
- Git's ignore rules also apply in Jujutsu workspaces that have only a `.jj`.

More robust:

- `find` and `grep` print control characters in names and lines as `\xNN`.
- A huge sparse `.blp` file no longer exhausts memory.
- Files and folders that cannot be read are counted and reported, also when a file only turns out to be unreadable during a grep.
- `grep --limit 0` shows every matching line. It used to stop at 200 per file.
- Extreme `--limit` values work.
- Long repetitive grep patterns that almost match everywhere no longer take seconds.
- The package declares its capabilities, so the compiler refuses network and process access in its code.

Size: the program grew from 0.86 to 1.03 MB. It needs less memory: with 16 threads, a grep of all of VS Code peaks at 18 MB instead of 25, and a file search in Linux at 16 MB instead of 20.

Other: CI runs the complete comparison with fff and `bench/hostile.sh`, a set of folder trees, files and queries made to crash, hang or mislead bfff; `bench/fuzz_index.py` compares the index on random folder trees; and `bench/bench.py` alternates the programs and reports the spread.

## 0.1.0 - 2026-12-28

First release: fff's file index, fuzzy search and plain-text grep, ported from fff `a43001f` and neo_frizbee 0.13.3.
