#!/bin/bash
# Differential verification: the Blood port must print byte-identical output to the Rust
# reference harness (real fff-search) for the index, the matcher, fuzzy search and grep.
#
#   FFFREF=path/to/fffref BFFF=path/to/bfff bench/verify.sh CORPUS_DIR [CORPUS_DIR...]
#
# Each corpus must be a plain directory (no .git): git status/recency boosts are not ported.
# Give its files different modification times (bench/set_mtimes.py): both tools order by them.
# The parts run at the same time; JOBS=1 runs them one after the other on a small machine.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
FFFREF=${FFFREF:-$HERE/fffref/target/release/fffref}
BFFF=${BFFF:-$HERE/../bfff-bin}
export FFFREF BFFF
WORK=${WORK:-$(mktemp -d)}
FUZZY_N=${FUZZY_N:-3000}; GREP_N=${GREP_N:-500}; NEEDLES=${NEEDLES:-300}; TREES=${TREES:-100}; JOBS=${JOBS:-5}

check() { # name fileA fileB what
  local result=FAIL
  if [ -s "$2" ] && cmp -s "$2" "$3"; then result=PASS; fi
  printf '%s  %-62s %s\n' $result "$1" "$4"
}
count() { grep -c "^$1" "$2"; }

matcher() {
  python3 "$HERE/fuzz_frizbee.py" "$w/paths" "$NEEDLES" 7 > "$w/frizbee.log" 2>&1
  if grep -q "mismatches=0" "$w/frizbee.log"; then printf 'PASS  %-62s %s\n' "$name: matcher vs neo_frizbee (score, end col, exact)" "$NEEDLES needles x $files paths"
  else printf 'FAIL  %-62s\n' "$name: matcher vs neo_frizbee"; tail -3 "$w/frizbee.log"; fi
}
fuzzy() {
  "$FFFREF" fuzzy "$dir" --queries "$w/q.txt" --threads 4 > "$w/r.fz"
  for t in 1 2 4; do
    "$BFFF" fuzzy "$dir" --queries "$w/q.txt" --threads $t > "$w/b.fz$t"
    check "$name: fuzzy search, page of 50, $t thread(s)" "$w/r.fz" "$w/b.fz$t" "$(count Q "$w/r.fz") queries, $(count R "$w/r.fz") rows"
  done
  # as `bfff find` does it: without the files' sizes and times, which it looks up for the page only
  for t in 1 4; do
    "$BFFF" fuzzy "$dir" --queries "$w/q.txt" --threads $t --listed > "$w/b.fzl"
    check "$name: fuzzy search, page of 50, $t thread(s), --listed" "$w/r.fz" "$w/b.fzl" "$(count Q "$w/r.fz") queries, $(count R "$w/r.fz") rows"
  done
}
pages() {
  head -n $((FUZZY_N / 10)) "$w/q.txt" > "$w/qp.txt"
  for lim in 1 1000 1000000; do
    "$FFFREF" fuzzy "$dir" --queries "$w/qp.txt" --threads 4 --limit $lim > "$w/r.fl"
    "$BFFF" fuzzy "$dir" --queries "$w/qp.txt" --threads 4 --limit $lim > "$w/b.fl"
    check "$name: fuzzy search, page of $lim" "$w/r.fl" "$w/b.fl" "$(count Q "$w/r.fl") queries, $(count R "$w/r.fl") rows"
    "$BFFF" fuzzy "$dir" --queries "$w/qp.txt" --threads 4 --limit $lim --listed > "$w/b.fl"
    check "$name: fuzzy search, page of $lim, --listed" "$w/r.fl" "$w/b.fl" "$(count Q "$w/r.fl") queries, $(count R "$w/r.fl") rows"
  done
}
current() {
  local cur; cur=$(sed -n "$((files / 3))p" "$w/paths")
  { head -n $((FUZZY_N / 4)) "$w/q.txt"; printf '%s\n' "$(basename "$cur")" "$cur"; } > "$w/qc.txt"
  "$FFFREF" fuzzy "$dir" --queries "$w/qc.txt" --threads 2 --current "$cur" --limit 20 > "$w/r.fc"
  "$BFFF" fuzzy "$dir" --queries "$w/qc.txt" --threads 2 --current "$cur" --limit 20 > "$w/b.fc"
  check "$name: fuzzy search with a current file, page of 20" "$w/r.fc" "$w/b.fc" "$(count Q "$w/r.fc") queries, $(count R "$w/r.fc") rows"
}
grep_pages() {
  python3 "$HERE/gen_grep.py" "$dir" "$w/paths" "$GREP_N" 21 > "$w/g50"
  head -n $((GREP_N / 4)) "$w/g50" > "$w/g1"; cp "$w/g1" "$w/g1000"; head -n 5 "$w/g50" > "$w/g1000000"
  for lim in 50 1 1000 1000000; do
    "$FFFREF" grep "$dir" --queries "$w/g$lim" --limit $lim > "$w/r.g$lim"
    for t in 1 2 4; do
      "$BFFF" grep "$dir" --queries "$w/g$lim" --limit $lim --threads $t > "$w/b.g$lim"
      check "$name: plain grep, page of $lim, $t thread(s)" "$w/r.g$lim" "$w/b.g$lim" "$(count Q "$w/r.g$lim") queries, $(count M "$w/r.g$lim") match rows"
    done
    # the content index, built for the occasion or saved by an earlier process, changes nothing
    for how in content-index indexed; do
      XDG_CACHE_HOME=$w/cache "$BFFF" grep "$dir" --queries "$w/g$lim" --limit $lim --threads 4 --$how > "$w/b.g$lim" 2>> "$w/indexed.log"
      check "$name: plain grep, page of $lim, --$how" "$w/r.g$lim" "$w/b.g$lim" "$(count Q "$w/r.g$lim") queries, $(count M "$w/r.g$lim") match rows"
    done
  done
}
grep_any() {
  # fff runs as its plugins do: only then it leaves out every file with a NUL byte. It counts the
  # files searched after its index has ruled some out, so those counts are cut off.
  local cut=$'s/^(Q.*)(\t[0-9]+){4}$/\\1/' # a real tab: not every sed reads \t
  python3 "$HERE/gen_grep.py" "$dir" "$w/paths" $((GREP_N / 2)) 22 any > "$w/a50"
  head -n $((GREP_N / 5)) "$w/a50" > "$w/a1"; head -n 5 "$w/a50" > "$w/a1000000"
  for lim in 50 1 1000000; do
    "$FFFREF" grep "$dir" --queries "$w/a$lim" --any --limit $lim --product | sed -E "$cut" > "$w/r.a$lim"
    for how in "threads 1" "threads 4" content-index; do
      "$BFFF" grep "$dir" --queries "$w/a$lim" --any --limit $lim --$how | sed -E "$cut" > "$w/b.a$lim"
      check "$name: grep for several texts, page of $lim, --$how" "$w/r.a$lim" "$w/b.a$lim" "$(count Q "$w/r.a$lim") queries, $(count M "$w/r.a$lim") match rows"
    done
  done
}

all=$WORK/result.txt; : > "$all"
for seed in 1 2 3 4; do python3 "$HERE/fuzz_index.py" "$FFFREF" "$BFFF" $seed "$TREES" > "$WORK/trees$seed.log" 2>&1 & done; wait
if [ "$(cat "$WORK"/trees?.log | grep -c ' 0 differ')" = 4 ]; then printf 'PASS  %-62s %s\n' "random trees: index at 1, 2, 8 and 16 threads" "$((TREES * 4)) trees" | tee -a "$all"
else echo "FAIL  random trees: index" | tee -a "$all"; cat "$WORK"/trees?.log | cut -c1-600; fi
for seed in 1 2 3 4; do python3 "$HERE/fuzz_grep.py" "$FFFREF" "$BFFF" $seed $((TREES / 4)) > "$WORK/greps$seed.log" 2>&1 & done; wait
if [ "$(cat "$WORK"/greps?.log | grep -c ' 0 differ')" = 4 ]; then printf 'PASS  %-62s %s\n' "random files, many binary: grep, 1 and 4 threads and an index" "$((TREES / 4 * 4)) folders" | tee -a "$all"
else echo "FAIL  random files: grep" | tee -a "$all"; cat "$WORK"/greps?.log | cut -c1-600; fi
for dir in "$@"; do
  name=$(basename "$dir"); w=$WORK/$name; mkdir -p "$w"
  if [ -e "$dir/.git" ]; then echo "SKIP  $name: has .git (git boosts are not ported)"; continue; fi
  "$FFFREF" index "$dir" > "$w/r.idx" 2>/dev/null; "$BFFF" index "$dir" > "$w/b.idx" 2>/dev/null
  files=$(wc -l < "$w/r.idx")
  check "$name: index (paths, sizes, mtimes, binary flags, order)" "$w/r.idx" "$w/b.idx" "$files files, $(cut -f3 "$w/r.idx" | sort -u | wc -l) mtimes" | tee -a "$all"
  cut -f1 "$w/r.idx" > "$w/paths"
  python3 "$HERE/gen_queries.py" "$w/paths" "$FUZZY_N" 11 > "$w/q.txt"
  for part in matcher fuzzy pages current grep_pages grep_any; do
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n 2>/dev/null || sleep 1; done # macOS's bash 3.2 has no wait -n
    { $part > "$w/$part.log" 2>&1; echo "$name: $part done at ${SECONDS}s"; } &
  done
  wait
  cat "$w"/{matcher,fuzzy,pages,current,grep_pages,grep_any}.log | tee -a "$all"
  [ "$(grep -c 'indexed the contents' "$w/indexed.log")" = 1 ] || echo "FAIL  $name: the content index was not saved once and then used" | tee -a "$all"
  u=$(cat "$w"/b.fz1 "$w"/b.g50 "$w"/b.a50 | count U -); [ "$u" -gt 0 ] && echo "FAIL  $name: $u queries reported unsupported by the port" | tee -a "$all"
done
if [ -s "$all" ] && ! grep -qv '^PASS' "$all"; then echo "ALL IDENTICAL"; else echo "DIFFERENCES FOUND"; exit 1; fi
