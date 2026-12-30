#!/bin/bash
# Folder trees, files and queries made to crash, hang or mislead bfff. Needs no fff.
#
#   bench/hostile.sh [PATH_TO_BFFF]
#
# Every command gets 10 seconds and, except on macOS, which has no such limit, 3 GB of address space.
set -u
bfff=$(realpath "${1:-$(dirname "$0")/../bfff-bin}")
[ "$(uname)" = Darwin ] || ulimit -v 3000000 # macOS has no address space limit
depth=1500; [ "$(uname)" != Darwin ] || depth=400 # paths end at 1024 bytes on macOS, 4096 on Linux
# not every macOS has timeout: perl's alarm ends a hung run too (called as: timeout -s KILL SECONDS COMMAND...)
command -v timeout > /dev/null || timeout() { perl -e 'alarm shift; exec @ARGV' "$3" "${@:4}"; }
work=$(mktemp -d) || exit 1; trap 'cd /; chmod -R u+rwX "$work"; rm -rf "$work"' EXIT
cd "$work"
failed=0
expect() { # name, exit code, text that stdout and stderr must contain, command...
  local name=$1 code=$2 text=$3 out got; shift 3
  out=$(timeout -s KILL 10 "$bfff" "$@" 2>&1 | tr -d '\0'; exit "${PIPESTATUS[0]}"); got=$?
  if [ $got = "$code" ] && [[ $out == *"$text"* ]]; then echo "PASS  $name"
  else echo "FAIL  $name: exit $got, expected $code and '$text', got: ${out:0:300}"; failed=1; fi
}
tree() { cd "$work"; [ ! -e t ] || chmod -R u+rwX t; rm -rf t; mkdir -p t/sub; echo needle > t/a.txt; echo needle > t/sub/b.txt; }
repo() { mkdir -p t/.git/{objects,refs,info}; echo 'ref: refs/heads/main' > t/.git/HEAD; }
both='2 matching lines in 2 files (2 of 2'

# ignore files and repositories that never end, block or lead nowhere
tree; repo; ln -s /dev/zero t/.gitignore;         expect ".gitignore is an endless device" 0 "a.txt:1:1:needle" grep t needle
tree; repo; mkfifo t/.gitignore t/.ignore;        expect "ignore files are named pipes" 0 "$both" grep t needle
tree; repo; truncate -s 20G t/.gitignore;         expect ".gitignore has 20 GB" 0 "a.txt:1:1:needle" grep t needle
tree; repo; ln -s /dev/zero t/.git/info/exclude;  expect "info/exclude is an endless device" 0 "$both" grep t needle
tree; ln -s /dev/zero t/.git;                     expect ".git is an endless device" 0 "$both" grep t needle
tree; ln -s .git t/.git;                          expect ".git is a link to itself" 0 "$both" grep t needle
tree; mkfifo t/.git;                              expect ".git is a named pipe" 0 "$both" grep t needle
tree; truncate -s 20G t/.git;                     expect ".git is a file of 20 GB" 0 "$both" grep t needle
tree; echo 'gitdir: /dev' > t/.git;               expect ".git names /dev" 0 "$both" grep t needle

# the repository's configuration is read to tell whether there is a repository
tree; repo; { printf '[core]\n\tx = '; yes 'x\' | head -500000; } > t/.git/config
expect "a value in .git/config continued over 500,000 lines" 0 "$both" grep t needle
tree; repo; { printf '['; head -c 65536 /dev/zero | tr '\0' s; printf ']\n'; yes k | head -60000; } > t/.git/config
expect "60,000 names in a section of .git/config with a name of 64 KiB" 0 "$both" grep t needle
# only Linux has /proc, with files that are regular, of size 0 and without end
if [ -r /proc/self/pagemap ]; then
  tree; repo; ln -s /proc/self/pagemap t/.git/config; expect ".git/config is an endless file of /proc" 0 "$both" grep t needle
fi

tree; repo; echo '!.git*' > t/.gitignore; echo needle > t/.git/config
expect "a rule asks for the repository's own folder" 0 "2 matching lines in 2 files (3 of 3" grep t needle

# files
tree; mkfifo t/pipe.txt t/pipe.blp;               expect "named pipes" 0 "$both" grep t needle
tree; printf '\x7fELF\0\0 needle\n' > t/prog; (cat t/a.txt; head -c 300000 /dev/zero) > t/late
expect "binary files without an extension" 0 "2 matching lines in 2 files (4 of 4" grep t needle
tree; truncate -s 40G t/huge.blp t/huge.txt;      expect "files of 40 GB" 0 "2 matching lines in 2 files" grep t needle
tree; ln -s /etc/passwd t/l.txt; ln -s / t/root;  expect "links are not followed" 0 "2 files indexed" find t txt
tree; printf 'needle \033[2J\n' > t/c.txt;        expect "control characters in a line" 0 'needle \x1B[2J' grep t needle
tree; echo needle > "t/$(printf 'n\n\033[2J.txt')"; expect "control characters in a name" 0 'n\x0A\x1B[2J.txt' find t txt
if [ "$(id -u)" != 0 ]; then
  tree; chmod 000 t/a.txt;                        expect "unreadable file" 0 "1 files could not be read and were not searched" grep t needle
  tree; chmod 000 t/sub;                          expect "unreadable folder" 0 "1 files or folders could not be read" grep t needle
  tree; chmod 444 t/sub;                          expect "folder that cannot be entered" 0 "1 files or folders could not be read" grep t needle
                                                  expect "a file in it, by name" 0 "sub/b.txt" find t b.txt
fi

# sizes
tree; for _ in $(seq $depth); do mkdir d; cd d; done; echo needle > x; cd "$work"; mv d t/
expect "$depth nested folders" 0 "3 matching lines in 3 files" grep t needle
mkdir home; printf '[core]\n\texcludesFile = %s/rules\n' "$work" > home/.gitconfig; echo '/a/rule' > rules
HOME=$work/home expect "$depth nested folders and the user's own ignore rules" 0 "3 matching lines in 3 files" grep t needle
# a file in a folder within the limit whose own path is past it: a shorter, relative one still makes it
limit=4095; [ "$(uname)" != Darwin ] || limit=1023
tree; real=$(cd t && pwd -P); low=$(printf 'd/%.0s' $(seq $(((limit - ${#real} - 10) / 2))))
mkdir -p "t/$low"; echo needle > "t/${low}past_the_path_limit"
expect "a file past the system's path limit" 0 "1 files or folders could not be read and are missing" grep t needle
tree; for _ in $(seq 1000); do echo needle; done > t/many.txt
expect "--limit 0 shows every line" 0 "1002 matching lines in 3 files" grep t needle --limit 0
expect "the largest limit" 0 "3 files indexed" find t txt --limit 18446744073709551615
for i in $(seq 200); do echo x > t/ab_$i.txt; done
expect "8,000 words" 0 "203 files indexed" find t "$(yes ab | head -8000 | tr '\n' ' ')"
# (not "yes | tr | head": where SIGPIPE is ignored, as on CI runners, macOS's tr never ends)
tree; perl -e 'print q(ab) x 4000000' > t/ab.txt
expect "a long pattern that almost matches everywhere" 1 "0 matching lines" grep t "$(perl -e 'print q(ab) x 8000')bb"
expect "100 KB query" 1 "3 files indexed" find t "$(head -c 100000 /dev/zero | tr '\0' a)"

# a saved content index (bench/fuzz_saved.py damages them in more ways)
export XDG_CACHE_HOME=$work/cache
tree; printf '\x7fELF\0\0 needle\n' > t/prog; XDG_CACHE_HOME=$work/cache2 expect "a binary file without an extension, with an index" 0 "2 matching lines in 2 files" grep t needle --indexed
tree; expect "a new index" 0 "indexed the contents" grep t needle --indexed
expect "a saved index" 0 "$both" grep t needle --indexed
printf 'needle \033[2J\n' > t/a.txt; expect "a changed file" 0 'needle \x1B[2J' grep t needle --indexed
for f in cache/bfff/*.index; do truncate -s 20G "$f"; done; expect "a saved index of 20 GB" 0 "2 matching lines in 2 files" grep t needle --indexed
XDG_CACHE_HOME=/dev/null expect "no folder to save the index in" 0 "could not save the index" grep t needle --indexed
XDG_CACHE_HOME= HOME= expect "no home folder" 0 "no place for an index" grep t needle --indexed

[ $failed = 0 ] && echo "ALL PASSED"
exit $failed
