# Security policy

## Supported versions

Only the latest release gets fixes. bfff builds with Blood 0.0.25.

## Reporting a vulnerability

Please report privately: on this repository's **Security** tab, choose **Report a vulnerability**. If that button is not there, open an issue that only asks for a private contact, without any details. Do not open a public issue for a problem that is not fixed yet. Include the bfff version, the command line, and a way to build the folder tree that triggers the problem.

## What counts

bfff reads folder trees, files and queries it does not control. These are in scope when any of them can cause it:

- a crash (a Blood trap, exit code 101, or a signal), a hang, or memory use out of proportion to the input
- printing contents of files outside the folder given on the command line, or reading any there other than ignore files and git's own files
- output of `find`, `grep` or the tools of `bfff mcp` that forges result lines or controls the terminal
- a message to `bfff mcp` that makes a tool read outside its folder, or write anything
- wrong or missing results caused by hostile names or contents

Out of scope: slow searches on very large trees; the programs in `bench/`, and the `index`, `fuzzy`, `frizbee` and `grep --queries` commands that exist for them, whose output is raw; bugs in Blood or its `walk` package (report those to Blood).

## What bfff does about hostile trees

- `package.blood` limits the program to files, environment variables, its own output and threads. If its Blood code tried to use the network or start a process, it would not compile.
- Symbolic links are not followed, neither to folders nor to files: nothing behind a link is listed or searched. What bfff reads for itself can lie behind one: ignore files, and `.git` with the files in a repository that bfff reads. Such a link, or a `gitdir:` file, can name a place anywhere on the machine. What is read there is not printed.
- Files are opened without blocking and checked to be regular files, so a named pipe cannot hang a search.
- `find` and `grep` print control characters in names and lines as `\xNN`.
- Files over 10 MiB are not searched. To tell while listing whether a file is binary, bfff reads at most 4 KiB, and only of `.blp` files.
- Files and folders that cannot be read are counted and reported, not skipped silently.
- `grep --indexed` writes one file per searched folder to `~/.cache/bfff` (or `$XDG_CACHE_HOME/bfff`) and nothing anywhere else. The index tells which three-byte sequences a file may contain, so it is as private as the files: only the user can read it (folder 0700, file 0600). It is written to a temporary file, flushed and renamed.
- A saved index that is cut off, belongs to another folder or has the wrong form is built again. It is believed only for files whose path, size, inode, modification time and change time are the same as when it was built, and never for files that had changed less than two seconds before. `bench/fuzz_saved.py` tries to break this.
- `bfff mcp` only has tools that read, and no argument of theirs names a file to open: they search the folder the server was started for. What the server says about a result (how many lines, whether there are more) is a separate text, so that no file can fake it. Messages are limited to 4 MiB and to the nesting depth of Blood's JSON parser, and queries to 1,000 bytes. `bench/mcp.py` tests this in CI, with 9,000 damaged messages among other things.
- `bench/hostile.sh` runs bfff on trees, files and queries made to crash, hang or mislead it, and CI runs that script on every change.

## Limits you should know

- Blood is pre-alpha. Its own policy says that the ownership checker "is early pre-alpha and still accepts some unsafe programs". bfff has no `unsafe` code and no native code of its own, but that is not a proof of memory safety.
- To list folders fast, bfff calls the operating system directly, through `std.os.Libc` from Blood's standard library. The compiler still refuses code in bfff that starts a process or uses `std.sys.Net`, but it can no longer rule out a network connection made through `std.os.Libc`. Up to 0.3.1 it could. bfff makes none: only `index.blood`, `main.blood` and `mcp.blood` can reach `std.os.Libc`, and they use it to open, list and look up folders and files.
- `bfff mcp` hands an AI agent whatever the files contain, including text written to mislead it. The agent's client has to treat results as data. Files that git ignores are left out, but only inside a git repository, and a secret in any other file can turn up in a result.
- bfff is not a sandbox. Its one dependency, Blood's `walk`, has file-system and environment access and is allowed to call native code (for a macOS system call that Linux builds do not use). The program for macOS links that call, `getattrlistbulk`, but bfff lists folders another way and does not make it.
- An index out of range or an integer overflow stops the program with exit code 101 instead of corrupting memory. If input can trigger that, it is a bug: please report it.
- A saved index can miss a change that the file system does not record. That can happen when a program keeps writing to a file through a memory map, or on file systems without reliable change times. Git has the same limit. Without `--indexed` every file is read.
- A saved index has no checksum. If its bytes are altered on disk without changing its length, it can hide matches.
- `bfff grep` and `bfff mcp` read files instead of memory-mapping them, so another process cannot end them by shortening a file during a search. Up to 0.5.0 it could, with files of 256 KiB or more. A program that uses bfff as a package and keeps files in a `ContentCache.new` still maps them and can die with a bus error; `ContentCache.none` maps nothing.
- Names that are not valid UTF-8 are not indexed.
- Linux on x86-64 with AVX2, and macOS on Apple Silicon, are the only tested platforms.

## Dependencies

`walk`, from the Blood repository, is pinned in `package.lock` by tag, commit and BLAKE3 hash. `package.blood` pins the toolchain. CI checks the hash of every download and pins its actions by commit.
