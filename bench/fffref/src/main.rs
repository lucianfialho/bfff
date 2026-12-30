// Reference harness: drives the real fff-search crate and prints results in the
// same line protocol as the Blood port, so the two can be diffed and timed.
use fff_search::{
    FilePicker, FilePickerOptions, FuzzySearchOptions, GrepMode, GrepSearchOptions,
    PaginationArgs, QueryParser, SharedFilePicker, SharedFrecency, parse_grep_query,
};
use std::hint::black_box;

#[cfg(feature = "mimalloc")]
#[global_allocator]
static GLOBAL: mimalloc::MiMalloc = mimalloc::MiMalloc;

use std::time::{Duration, Instant};

fn picker(dir: &str) -> FilePicker {
    let path = std::fs::canonicalize(dir).expect("dir");
    let mut p = FilePicker::new(FilePickerOptions {
        base_path: path.to_str().unwrap().into(),
        enable_mmap_cache: false,
        enable_content_indexing: false,
        watch: false,
        ..Default::default()
    })
    .unwrap();
    p.collect_files().unwrap();
    p
}

/// fff as its Neovim plugin and MCP server run it: the content (bigram) index is on, and the
/// first search waits until that index is complete. The watcher stays off.
fn product_picker(dir: &str) -> SharedFilePicker {
    let path = std::fs::canonicalize(dir).expect("dir");
    let shared = SharedFilePicker::default();
    let options = FilePickerOptions {
        base_path: path.to_str().unwrap().into(),
        enable_mmap_cache: true,
        enable_content_indexing: true,
        watch: false,
        ..Default::default()
    };
    FilePicker::new_with_shared_state(shared.clone(), SharedFrecency::default(), options).unwrap();
    shared.wait_for_scan(Duration::from_secs(300));
    while !shared.read().unwrap().as_ref().unwrap().get_scan_progress().is_warmup_complete {
        std::thread::sleep(Duration::from_millis(1));
    }
    shared
}

fn stats(mut v: Vec<u128>) -> (u128, u128) {
    v.sort_unstable();
    (v[v.len() / 2], v[0])
}

fn main() {
    let a: Vec<String> = std::env::args().collect();
    let cmd = a[1].as_str();
    if cmd == "frizbee" {
        // fffref frizbee PATHS_FILE NEEDLE MAX_TYPOS: the matcher alone, configured as fff does
        let data = std::fs::read_to_string(&a[2]).unwrap();
        let hay: Vec<&str> = data.lines().collect();
        let needle = a[3].as_str();
        let upper = needle.chars().any(|c| c.is_uppercase());
        let cfg = neo_frizbee::Config {
            max_typos: Some(a[4].parse().unwrap()),
            sort: neo_frizbee::SortStrategy::Unsorted,
            scoring: neo_frizbee::Scoring {
                capitalization_bonus: if upper { 8 } else { 0 },
                matching_case_bonus: if upper { 4 } else { 0 },
                ..Default::default()
            },
            ..Default::default()
        };
        let mut m = neo_frizbee::Matcher::new(needle, &cfg);
        let mut out = String::new();
        for x in m.match_list(&hay) {
            out.push_str(&format!("{}\t{}\t{}\t{}\n", x.index, x.score, x.end_col, x.exact as u8));
        }
        print!("{out}");
        return;
    }
    let dir = a[2].as_str();
    let mut threads = 1usize;
    let mut iters = 0usize;
    let mut limit = 50usize;
    let mut current: Option<String> = None;
    let mut queries = String::new();
    let mut show = true;
    let mut product = false;
    let mut any = false;
    let mut i = 3;
    while i < a.len() {
        match a[i].as_str() {
            "--threads" => { threads = a[i + 1].parse().unwrap(); i += 1 }
            "--iters" => { iters = a[i + 1].parse().unwrap(); i += 1 }
            "--limit" => { limit = a[i + 1].parse().unwrap(); i += 1 }
            "--current" => { current = Some(a[i + 1].clone()); i += 1 }
            "--queries" => { queries = std::fs::read_to_string(&a[i + 1]).unwrap(); i += 1 }
            "--quiet" => show = false,
            "--product" => product = true,
            // each line has constraints and the texts to look for, with tabs between them
            "--any" => any = true,
            // fff indexes on half of the cores unless told otherwise
            "--all-cores" => fff_search::set_full_parallel_indexing(true),
            other => panic!("unknown arg {other}"),
        }
        i += 1;
    }
    let t0 = Instant::now();
    let shared = product.then(|| product_picker(dir));
    let guard = shared.as_ref().map(|s| s.read().unwrap());
    let own = (!product).then(|| picker(dir));
    let p: &FilePicker = own.as_ref().unwrap_or_else(|| guard.as_ref().unwrap().as_ref().unwrap());
    let index_ns = t0.elapsed().as_nanos();
    match cmd {
        "index" => {
            for f in p.get_files() {
                println!("{}\t{}\t{}\t{}", f.relative_path(p), f.size, f.modified, f.is_binary() as u8);
            }
            eprintln!("index_ns\t{index_ns}\tfiles\t{}", p.get_files().len());
        }
        "fuzzy" => {
            let parser = QueryParser::default();
            for q in queries.lines() {
                let query = parser.parse(q);
                let options = FuzzySearchOptions {
                    max_threads: threads,
                    current_file: current.as_deref(),
                    pagination: PaginationArgs { offset: 0, limit },
                    ..Default::default()
                };
                let r = p.fuzzy_search(&query, None, options);
                let (mut med, mut min) = (0, 0);
                if iters > 0 {
                    for _ in 0..3 { black_box(p.fuzzy_search(black_box(&query), None, options)); }
                    let mut v = Vec::with_capacity(iters);
                    for _ in 0..iters {
                        let t = Instant::now();
                        black_box(p.fuzzy_search(black_box(&query), None, options));
                        v.push(t.elapsed().as_nanos());
                    }
                    (med, min) = stats(v);
                }
                println!("Q\t{q}\t{}\t{med}\t{min}", r.total_matched);
                if show {
                    for (rank, (f, s)) in r.items.iter().zip(r.scores.iter()).enumerate() {
                        println!(
                            "R\t{rank}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
                            s.total, s.base_score, s.filename_bonus, s.distance_penalty,
                            s.current_file_penalty, s.path_alignment_bonus, s.match_type,
                            f.relative_path(p)
                        );
                    }
                }
            }
        }
        "grep" => {
            for q in queries.lines() {
                let mut texts: Vec<&str> = if any { q.split('\t').collect() } else { vec![] };
                let line = if any { format!("{} x", texts.remove(0)) } else { q.to_string() };
                let query = parse_grep_query(&line);
                let options = GrepSearchOptions {
                    max_file_size: 10 * 1024 * 1024,
                    mode: GrepMode::PlainText,
                    page_limit: limit,
                    ..Default::default()
                };
                let search = || if any { p.multi_grep(&texts, &query.constraints, &options) } else { p.grep(&query, &options) };
                let r = search();
                let (mut med, mut min) = (0, 0);
                if iters > 0 {
                    for _ in 0..2 { black_box(search()); }
                    let mut v = Vec::with_capacity(iters);
                    for _ in 0..iters {
                        let t = Instant::now();
                        black_box(search());
                        v.push(t.elapsed().as_nanos());
                    }
                    (med, min) = stats(v);
                }
                println!(
                    "Q\t{q}\t{}\t{}\t{}\t{}\t{med}\t{min}",
                    r.matches.len(), r.files_with_matches, r.total_files_searched, r.filtered_file_count
                );
                if show {
                    for m in &r.matches {
                        // highlight ranges, then length and FNV-1a hash of the line text
                        let spans: String = m.match_byte_offsets.iter().map(|(s, e)| format!("{s}-{e};")).collect();
                        let mut h: u64 = 0xcbf29ce484222325;
                        for b in m.line_content.bytes() { h = (h ^ b as u64).wrapping_mul(0x100000001b3); }
                        println!(
                            "M\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
                            r.files[m.file_index].relative_path(p), m.line_number, m.col, m.byte_offset,
                            spans, m.line_content.len(), h
                        );
                    }
                }
            }
        }
        _ => panic!("cmd"),
    }
}
