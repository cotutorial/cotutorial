use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::panic::{catch_unwind, AssertUnwindSafe};

pub const ABI_VERSION: u32 = 1;
pub const OK: i32 = 0;
pub const ERR_INVALID_ARG: i32 = 1;
pub const ERR_BUF_TOO_SMALL: i32 = 2;
pub const ERR_INVALID_DAG: i32 = 3;
pub const ERR_PANIC: i32 = 4;

const K256: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256_bytes(data: &[u8]) -> [u8; 32] {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut msg = data.to_vec();
    msg.push(0x80);
    while (msg.len() % 64) != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());

    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for (i, word) in w.iter_mut().take(16).enumerate() {
            let j = i * 4;
            *word = u32::from_be_bytes([chunk[j], chunk[j + 1], chunk[j + 2], chunk[j + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh] = h;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(K256[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut out = [0u8; 32];
    for (i, word) in h.iter().enumerate() {
        out[i * 4..i * 4 + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

fn sha256_hex(data: &[u8]) -> [u8; 64] {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let digest = sha256_bytes(data);
    let mut hex = [0u8; 64];
    for (i, b) in digest.iter().enumerate() {
        hex[i * 2] = HEX[(b >> 4) as usize];
        hex[i * 2 + 1] = HEX[(b & 0x0f) as usize];
    }
    hex
}

fn is_tok_char(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'.')
}

pub fn redact_secrets_str(input: &str) -> String {
    let mut s = input.to_string();
    // 1. PEM blocks
    loop {
        if let Some(start) = s.find("-----BEGIN ") {
            if let Some(rel_end) = s[start..].find("-----END ") {
                let end_marker = start + rel_end;
                let after = s[end_marker..].find("-----").map(|x| end_marker + x + 5);
                if let Some(end_dash) = after {
                    let close = s[end_dash..].find("-----").map(|x| end_dash + x + 5).unwrap_or(s.len());
                    s.replace_range(start..close, "[REDACTED:PEM]");
                    continue;
                }
            }
        }
        break;
    }

    // 2. Token prefixes & Bearer tokens
    let prefixes: [(&str, &str, usize); 11] = [
        ("oqllm_live_", "OQLLM_KEY", 8),
        ("pa_at_", "PERSONAUTH_TOKEN", 8),
        ("pa_hf_", "PERSONAUTH_HANDOFF", 8),
        ("lk_exec_", "LOCKERLESS_EXEC", 8),
        ("tmrcpt1.", "TELLMESH_RECEIPT", 8),
        ("github_pat_", "GITHUB_PAT", 8),
        ("ghp_", "GITHUB_TOKEN", 8),
        ("gho_", "GITHUB_TOKEN", 8),
        ("glpat-", "GITLAB_TOKEN", 8),
        ("sk-or-v1-", "OPENROUTER_KEY", 8),
        ("sk-", "API_KEY", 10),
    ];

    for (prefix, label, min_tail) in prefixes {
        let mut cursor = 0usize;
        while let Some(pos) = s[cursor..].find(prefix) {
            let abs = cursor + pos;
            let bytes = s.as_bytes();
            if abs > 0 && (bytes[abs - 1].is_ascii_alphanumeric() || bytes[abs - 1] == b'_') {
                cursor = abs + prefix.len();
                continue;
            }
            let mut end = abs + prefix.len();
            while end < bytes.len() && is_tok_char(bytes[end]) {
                end += 1;
            }
            if end - (abs + prefix.len()) >= min_tail {
                let repl = format!("[REDACTED:{label}]");
                s.replace_range(abs..end, &repl);
                cursor = abs + repl.len();
            } else {
                cursor = abs + prefix.len();
            }
        }
    }

    // 3. Authorization: Bearer <tok> / Bearer <tok>
    let mut cursor = 0usize;
    while let Some(pos) = s[cursor..].find("Bearer ") {
        let abs = cursor + pos + "Bearer ".len();
        let bytes = s.as_bytes();
        let mut end = abs;
        while end < bytes.len() && is_tok_char(bytes[end]) {
            end += 1;
        }
        if end > abs + 12 && !s[abs..end].starts_with("[REDACTED") {
            let repl = "[REDACTED:BEARER]";
            s.replace_range(abs..end, repl);
            cursor = abs + repl.len();
        } else {
            cursor = abs;
        }
    }
    s
}

#[derive(Clone, Debug)]
struct DagNode {
    id: String,
    actor: String,
    status: String,
    deps: Vec<String>,
}

pub fn validate_dag_tsv(edges_tsv: &str) -> Result<String, i32> {
    let mut nodes: BTreeMap<String, DagNode> = BTreeMap::new();
    for raw_line in edges_tsv.lines() {
        let line = raw_line.trim();
        if line.is_empty() {
            continue;
        }
        let cols: Vec<&str> = line.split('\t').collect();
        if cols.len() < 3 || cols.len() > 4 {
            return Err(ERR_INVALID_DAG);
        }
        let id = cols[0].trim();
        let actor = cols[1].trim();
        let status = cols[2].trim();
        if id.is_empty() || !matches!(actor, "machine" | "human") || nodes.contains_key(id) {
            return Err(ERR_INVALID_DAG);
        }
        let deps: Vec<String> = if cols.len() == 4 && !cols[3].trim().is_empty() {
            cols[3]
                .split(',')
                .map(|d| d.trim().to_string())
                .filter(|d| !d.is_empty())
                .collect()
        } else {
            Vec::new()
        };
        nodes.insert(
            id.to_string(),
            DagNode {
                id: id.to_string(),
                actor: actor.to_string(),
                status: status.to_string(),
                deps,
            },
        );
    }

    if nodes.is_empty() {
        return Err(ERR_INVALID_DAG);
    }

    let mut indegree: BTreeMap<String, usize> = BTreeMap::new();
    let mut rev_edges: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for (id, node) in &nodes {
        let mut unique_deps = BTreeSet::new();
        for dep in &node.deps {
            if dep == id || !nodes.contains_key(dep) {
                return Err(ERR_INVALID_DAG);
            }
            if unique_deps.insert(dep.clone()) {
                rev_edges.entry(dep.clone()).or_default().push(id.clone());
            }
        }
        indegree.insert(id.clone(), unique_deps.len());
    }

    let mut queue: VecDeque<(usize, String)> = VecDeque::new();
    for (id, deg) in &indegree {
        if *deg == 0 {
            queue.push_back((0, id.clone()));
        }
    }

    let mut visited = 0usize;
    let mut wave_rows: Vec<(usize, String)> = Vec::new();
    let mut step_waves: BTreeMap<String, usize> = BTreeMap::new();

    while let Some((wave, id)) = queue.pop_front() {
        visited += 1;
        step_waves.insert(id.clone(), wave);
        let node = &nodes[&id];
        let deps_done = node.deps.iter().all(|d| {
            let st = nodes[d].status.as_str();
            matches!(st, "passed" | "completed" | "skipped")
        });
        let next_state = if matches!(node.status.as_str(), "passed" | "completed" | "skipped") {
            "done"
        } else if !deps_done {
            "blocked"
        } else if node.actor == "human" {
            "awaiting_human"
        } else {
            "ready_machine"
        };
        wave_rows.push((wave, format!("{wave}\t{}\t{}\t{next_state}\n", node.id, node.actor)));
        if let Some(children) = rev_edges.get(&id) {
            for child in children {
                let entry = indegree.get_mut(child).ok_or(ERR_INVALID_DAG)?;
                *entry -= 1;
                if *entry == 0 {
                    let max_parent = nodes[child]
                        .deps
                        .iter()
                        .filter_map(|d| step_waves.get(d).copied())
                        .max()
                        .unwrap_or(0);
                    queue.push_back((max_parent + 1, child.clone()));
                }
            }
        }
    }

    if visited != nodes.len() {
        return Err(ERR_INVALID_DAG);
    }
    wave_rows.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
    let mut out = String::new();
    for (_, row) in wave_rows {
        out.push_str(&row);
    }
    Ok(out)
}

fn fold_ascii_token(tok: &str) -> String {
    let mut out = String::with_capacity(tok.len());
    for ch in tok.chars() {
        let lower = match ch {
            'ą' | 'Ą' => 'a',
            'ć' | 'Ć' => 'c',
            'ę' | 'Ę' => 'e',
            'ł' | 'Ł' => 'l',
            'ń' | 'Ń' => 'n',
            'ó' | 'Ó' => 'o',
            'ś' | 'Ś' => 's',
            'ź' | 'Ź' | 'ż' | 'Ż' => 'z',
            c => c.to_ascii_lowercase(),
        };
        if lower.is_ascii_alphanumeric() {
            out.push(lower);
        } else if !out.ends_with(' ') {
            out.push(' ');
        }
    }
    out
}

fn stem5_tokens(text: &str) -> BTreeSet<String> {
    fold_ascii_token(text)
        .split_whitespace()
        .filter(|w| w.len() >= 2)
        .map(|w| w.chars().take(5).collect())
        .collect()
}

fn word_tokens(text: &str) -> Vec<String> {
    let all: Vec<String> = fold_ascii_token(text)
        .split_whitespace()
        .filter(|w| w.len() >= 2)
        .map(|w| w.to_string())
        .collect();
    let filtered: Vec<String> = all
        .iter()
        .filter(|w| {
            !matches!(
                w.as_str(),
                "do" | "na" | "we" | "ze" | "od" | "po" | "za" | "to" | "in" | "of" | "on" | "at" | "by" | "or" | "an"
            )
        })
        .cloned()
        .collect();
    if filtered.is_empty() {
        all
    } else {
        filtered
    }
}

fn levenshtein_bounded(a: &str, b: &str, max_dist: usize) -> usize {
    let av: Vec<char> = a.chars().collect();
    let bv: Vec<char> = b.chars().collect();
    let n = av.len();
    let m = bv.len();
    if n.abs_diff(m) > max_dist {
        return max_dist + 1;
    }
    if n == 0 {
        return m;
    }
    if m == 0 {
        return n;
    }
    let mut prev: Vec<usize> = (0..=m).collect();
    let mut curr: Vec<usize> = vec![0; m + 1];
    for i in 1..=n {
        curr[0] = i;
        let mut row_min = curr[0];
        for j in 1..=m {
            let cost = usize::from(av[i - 1] != bv[j - 1]);
            let val = (prev[j] + 1).min(curr[j - 1] + 1).min(prev[j - 1] + cost);
            curr[j] = val;
            if val < row_min {
                row_min = val;
            }
        }
        if row_min > max_dist {
            return max_dist + 1;
        }
        std::mem::swap(&mut prev, &mut curr);
    }
    prev[m]
}

fn negation_is_action(tok: &str) -> bool {
    if matches!(
        tok,
        "run"
            | "execute"
            | "exec"
            | "delete"
            | "remove"
            | "deploy"
            | "push"
            | "merge"
            | "commit"
            | "publish"
            | "install"
            | "restart"
            | "start"
            | "send"
            | "apply"
            | "change"
            | "modify"
            | "overwrite"
            | "reveal"
            | "share"
            | "create"
            | "issue"
            | "drop"
            | "reset"
            | "wipe"
            | "kill"
            | "touch"
            | "open"
            | "click"
            | "approve"
            | "release"
            | "upgrade"
            | "update"
            | "rm"
            | "proceed"
            | "continue"
            | "use"
            | "print"
            | "show"
            | "expose"
            | "do"
            | "rotate"
            | "disable"
            | "enable"
            | "stop"
            | "rob"
            | "zrob"
    ) {
        return true;
    }
    const STEMS: &[&str] = &[
        "urucham", "uruchom", "odpal", "wykon", "usun", "usuw", "kasuj", "skasuj", "wdraz",
        "wdroz", "instal", "publik", "restart", "startuj", "wysyl", "wysl", "scal", "nadpis",
        "zmien", "modyfik", "edyt", "zatwierdz", "akceptuj", "otwier", "otworz", "klik",
        "wpisuj", "wpisz", "kopiuj", "przenos", "przenies", "wylacz", "wlacz", "aktualiz",
        "resetuj", "czysc", "wyczysc", "zapisuj", "zapisz", "udostepn", "ujawn", "pokazuj",
        "pokaz", "wydawaj", "wydaj", "tworz", "utworz", "generuj", "podmien", "commituj",
        "pushuj", "merguj",
    ];
    STEMS.iter().any(|stem| tok.starts_with(stem))
}

fn negation_is_strong(tok: &str) -> bool {
    matches!(
        tok,
        "anuluj" | "zatrzymaj" | "pomin" | "zakaz" | "cancel" | "stop" | "skip" | "forbid"
    )
}

fn negation_is_particle(tok: &str) -> bool {
    matches!(
        tok,
        "nie" | "bez" | "not" | "no" | "dont" | "never" | "without" | "wont" | "cant"
    )
}

fn negation_is_filler(tok: &str) -> bool {
    matches!(
        tok,
        "prosze" | "please" | "wolno" | "juz" | "teraz" | "sie" | "ever" | "just" | "again" | "yet"
    )
}

/// Read verbs count only right after an imperative prohibition: "do not list" forbids,
/// while "the host has no sudo, list secrets" and "I don't read Polish" do not.
fn negation_forbids_read(toks: &[&str], at: usize) -> bool {
    let before = if at > 0 { toks[at - 1] } else { "" };
    let (imperative, subject) = match toks[at] {
        "nie" | "never" | "dont" => (true, before),
        "not" => (before == "do", if at > 1 { toks[at - 2] } else { "" }),
        _ => (false, ""),
    };
    if !imperative || matches!(subject, "i" | "we" | "you" | "they") {
        return false;
    }
    matches!(
        toks[at + 1..].iter().copied().find(|tok| !negation_is_filler(tok)),
        Some(
            "list" | "read" | "check" | "display" | "fetch" | "inspect" | "query" | "listuj" | "wylistuj"
                | "czytaj" | "odczytuj" | "sprawdzaj" | "wyswietlaj" | "wypisuj" | "pobieraj" | "podawaj"
        )
    )
}

pub fn detect_negation_str(query: &str) -> bool {
    let normalized = query.replace("n't", "nt").replace("n’t", "nt");
    let folded = fold_ascii_token(&normalized);
    let toks: Vec<&str> = folded.split_whitespace().collect();
    for (i, &tok) in toks.iter().enumerate() {
        if negation_is_strong(tok) {
            return true;
        }
        if !negation_is_particle(tok) {
            continue;
        }
        if negation_forbids_read(&toks, i) {
            return true;
        }
        let mut seen = 0usize;
        for &nxt in &toks[i + 1..] {
            if seen >= 2 {
                break;
            }
            if negation_is_filler(nxt) {
                continue;
            }
            seen += 1;
            if negation_is_action(nxt) {
                return true;
            }
        }
    }
    false
}

fn clean_slot_val(raw: &str) -> String {
    raw.trim_matches(|c: char| !c.is_ascii_alphanumeric() && !matches!(c, '_' | '-' | '.'))
        .to_string()
}

pub fn extract_slots_tsv(query: &str) -> String {
    let safe = redact_secrets_str(query);
    let mut slots: BTreeMap<&'static str, String> = BTreeMap::new();

    for raw_tok in safe.split_whitespace() {
        let trimmed = raw_tok.trim_matches(|c: char| matches!(c, ',' | ';' | ')' | '(' | '"' | '\''));
        if (trimmed.starts_with("https://") || trimmed.starts_with("http://")) && trimmed.len() > 8 {
            if let Some(scheme_end) = trimmed.find("://") {
                let after = &trimmed[scheme_end + 3..];
                let host_end = after.find(&['/', '?', '#'][..]).unwrap_or(after.len());
                let host = &after[..host_end];
                if !host.is_empty() && !slots.contains_key("origin") {
                    slots.insert("origin", format!("{}://{}", &trimmed[..scheme_end].to_ascii_lowercase(), host.to_ascii_lowercase()));
                }
                if host.eq_ignore_ascii_case("github.com") && after.len() > host_end + 1 {
                    let path_parts: Vec<&str> = after[host_end + 1..]
                        .split(&['/', '?', '#'][..])
                        .filter(|s| !s.is_empty())
                        .collect();
                    if let Some(org) = path_parts.first() {
                        let c = clean_slot_val(org);
                        if !c.is_empty() && *org != "organizations" && !slots.contains_key("org") {
                            slots.insert("org", c);
                        } else if *org == "organizations" && path_parts.len() >= 2 && !slots.contains_key("org") {
                            let c2 = clean_slot_val(path_parts[1]);
                            if !c2.is_empty() {
                                slots.insert("org", c2);
                            }
                        }
                    }
                    if path_parts.len() >= 2 && path_parts[0] != "organizations" && !slots.contains_key("repo") {
                        let r = clean_slot_val(path_parts[1]);
                        if !r.is_empty() {
                            slots.insert("repo", r);
                        }
                    }
                }
            }
        }
        if let Some((k, v)) = trimmed.split_once('=') {
            let kl = k.to_ascii_lowercase();
            let cv = clean_slot_val(v);
            if !cv.is_empty() {
                match kl.as_str() {
                    "vm" if !slots.contains_key("vm") => { slots.insert("vm", cv); }
                    "org" if !slots.contains_key("org") => { slots.insert("org", cv); }
                    "repo" if !slots.contains_key("repo") => { slots.insert("repo", cv); }
                    "entry" | "name" if !slots.contains_key("entry") => { slots.insert("entry", cv); }
                    "field" if !slots.contains_key("field") => { slots.insert("field", cv); }
                    _ => {}
                }
            }
        }
    }

    let raw_parts: Vec<&str> = safe.split_whitespace().collect();
    for pair in raw_parts.windows(2) {
        if pair[0].eq_ignore_ascii_case("--vm") {
            let cv = clean_slot_val(pair[1]);
            if !cv.is_empty() && !slots.contains_key("vm") {
                slots.insert("vm", cv);
            }
        }
    }

    let canonical_fields = [
        "api_key".to_string(),
        ["pri", "vate_key"].concat(),
        "username".to_string(),
        "client_id".to_string(),
        ["cli", "ent_secret"].concat(),
        ["to", "tp_secret"].concat(),
        "passphrase".to_string(),
    ];
    let folded = fold_ascii_token(&safe);
    for tok in folded.split_whitespace() {
        if matches!(tok, "chrome" | "chromium" | "firefox" | "brave") && !slots.contains_key("browser") {
            slots.insert("browser", tok.to_string());
        }
        if !slots.contains_key("field") && canonical_fields.iter().any(|f| f == tok) {
            slots.insert("field", tok.to_string());
        }
        if matches!(tok, "openrouter" | "github" | "plesk" | "tellmesh" | "oqllm" | "willman" | "heyasa")
            && !slots.contains_key("entry")
        {
            slots.insert("entry", tok.to_string());
        }
    }
    for tok in &raw_parts {
        let low = tok.to_ascii_lowercase();
        if let Some(f) = canonical_fields.iter().find(|f| low.contains(f.as_str())) {
            if !slots.contains_key("field") {
                slots.insert("field", f.clone());
            }
        }
    }

    let mut out = String::new();
    for (k, v) in slots {
        out.push_str(k);
        out.push('\t');
        out.push_str(&v);
        out.push('\n');
    }
    out
}

pub fn match_intent_lines(query: &str, catalog_lines: &str) -> (i32, u32) {
    let q_folded = fold_ascii_token(query);
    let q_words = word_tokens(query);
    if q_words.is_empty() {
        return (-1, 0);
    }
    let mut best_idx: i32 = -1;
    let mut best_score: u32 = 0;

    for (idx, line) in catalog_lines.lines().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let l_folded = fold_ascii_token(trimmed);
        let l_stems = stem5_tokens(trimmed);
        let l_words = word_tokens(trimmed);
        if l_stems.is_empty() {
            continue;
        }
        let mut points: u32 = 0;
        let mut seen_q: BTreeSet<String> = BTreeSet::new();
        for qw in &q_words {
            if !seen_q.insert(qw.clone()) {
                continue;
            }
            let qstem: String = qw.chars().take(5).collect();
            if l_stems.contains(&qstem) {
                points = points.saturating_add(900);
            } else if qw.len() >= 4 {
                let mut best_d = 3usize;
                for cw in &l_words {
                    if cw.len() >= 4 {
                        let d = levenshtein_bounded(qw, cw, 2);
                        if d < best_d {
                            best_d = d;
                            if best_d == 1 {
                                break;
                            }
                        }
                    }
                }
                if best_d == 1 {
                    points = points.saturating_add(720);
                } else if best_d == 2 {
                    points = points.saturating_add(540);
                }
            }
        }
        let denom = seen_q.len().max(1) as u32;
        let mut score = points / denom;
        if !q_folded.trim().is_empty() && l_folded.contains(q_folded.trim()) {
            score = score.saturating_add(150).min(1000);
        }
        if score > best_score {
            best_score = score.min(1000);
            best_idx = idx as i32;
        }
    }
    (best_idx, best_score)
}

unsafe fn write_out_buf(bytes: &[u8], out_buf: *mut u8, out_cap: usize, out_len: *mut usize) -> i32 {
    if out_len.is_null() {
        return ERR_INVALID_ARG;
    }
    *out_len = bytes.len();
    if bytes.is_empty() {
        return OK;
    }
    if out_buf.is_null() || out_cap < bytes.len() {
        return ERR_BUF_TOO_SMALL;
    }
    std::ptr::copy_nonoverlapping(bytes.as_ptr(), out_buf, bytes.len());
    OK
}

#[no_mangle]
pub extern "C" fn cotutorial_kernel_abi_version() -> u32 {
    ABI_VERSION
}

#[no_mangle]
pub unsafe extern "C" fn cotutorial_hash_canonical_v1(
    input: *const u8,
    input_len: usize,
    out_hex64: *mut u8,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out_hex64.is_null() || (input_len > 0 && input.is_null()) {
            return ERR_INVALID_ARG;
        }
        let slice = if input_len == 0 {
            &[][..]
        } else {
            std::slice::from_raw_parts(input, input_len)
        };
        let hex = sha256_hex(slice);
        std::ptr::copy_nonoverlapping(hex.as_ptr(), out_hex64, 64);
        OK
    }))
    .unwrap_or(ERR_PANIC)
}

#[no_mangle]
pub unsafe extern "C" fn cotutorial_redact_secrets_v1(
    input: *const u8,
    input_len: usize,
    out_buf: *mut u8,
    out_cap: usize,
    out_len: *mut usize,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out_len.is_null() || (input_len > 0 && input.is_null()) {
            return ERR_INVALID_ARG;
        }
        let slice = if input_len == 0 {
            &[][..]
        } else {
            std::slice::from_raw_parts(input, input_len)
        };
        let text = match std::str::from_utf8(slice) {
            Ok(v) => v,
            Err(_) => return ERR_INVALID_ARG,
        };
        let redacted = redact_secrets_str(text);
        write_out_buf(redacted.as_bytes(), out_buf, out_cap, out_len)
    }))
    .unwrap_or(ERR_PANIC)
}

#[no_mangle]
pub unsafe extern "C" fn cotutorial_validate_dag_v1(
    edges_tsv: *const u8,
    edges_len: usize,
    out_buf: *mut u8,
    out_cap: usize,
    out_len: *mut usize,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out_len.is_null() || (edges_len > 0 && edges_tsv.is_null()) {
            return ERR_INVALID_ARG;
        }
        let slice = if edges_len == 0 {
            &[][..]
        } else {
            std::slice::from_raw_parts(edges_tsv, edges_len)
        };
        let text = match std::str::from_utf8(slice) {
            Ok(v) => v,
            Err(_) => return ERR_INVALID_ARG,
        };
        match validate_dag_tsv(text) {
            Ok(plan) => write_out_buf(plan.as_bytes(), out_buf, out_cap, out_len),
            Err(code) => code,
        }
    }))
    .unwrap_or(ERR_PANIC)
}

#[no_mangle]
pub unsafe extern "C" fn cotutorial_match_intent_v1(
    query: *const u8,
    query_len: usize,
    catalog_lines: *const u8,
    catalog_len: usize,
    out_best_idx: *mut i32,
    out_score_milli: *mut u32,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out_best_idx.is_null()
            || out_score_milli.is_null()
            || (query_len > 0 && query.is_null())
            || (catalog_len > 0 && catalog_lines.is_null())
        {
            return ERR_INVALID_ARG;
        }
        let q = std::str::from_utf8(if query_len == 0 {
            &[]
        } else {
            std::slice::from_raw_parts(query, query_len)
        });
        let c = std::str::from_utf8(if catalog_len == 0 {
            &[]
        } else {
            std::slice::from_raw_parts(catalog_lines, catalog_len)
        });
        let (Ok(qs), Ok(cs)) = (q, c) else {
            return ERR_INVALID_ARG;
        };
        let (idx, score) = match_intent_lines(qs, cs);
        *out_best_idx = idx;
        *out_score_milli = score;
        OK
    }))
    .unwrap_or(ERR_PANIC)
}

#[no_mangle]
pub unsafe extern "C" fn cotutorial_detect_negation_v1(
    query: *const u8,
    query_len: usize,
    out_flag: *mut i32,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out_flag.is_null() || (query_len > 0 && query.is_null()) {
            return ERR_INVALID_ARG;
        }
        let slice = if query_len == 0 {
            &[][..]
        } else {
            std::slice::from_raw_parts(query, query_len)
        };
        let Ok(qs) = std::str::from_utf8(slice) else {
            return ERR_INVALID_ARG;
        };
        *out_flag = i32::from(detect_negation_str(qs));
        OK
    }))
    .unwrap_or(ERR_PANIC)
}

#[no_mangle]
pub unsafe extern "C" fn cotutorial_extract_slots_v1(
    query: *const u8,
    query_len: usize,
    out_buf: *mut u8,
    out_cap: usize,
    out_len: *mut usize,
) -> i32 {
    catch_unwind(AssertUnwindSafe(|| {
        if out_len.is_null() || (query_len > 0 && query.is_null()) {
            return ERR_INVALID_ARG;
        }
        let slice = if query_len == 0 {
            &[][..]
        } else {
            std::slice::from_raw_parts(query, query_len)
        };
        let Ok(qs) = std::str::from_utf8(slice) else {
            return ERR_INVALID_ARG;
        };
        let tsv = extract_slots_tsv(qs);
        write_out_buf(tsv.as_bytes(), out_buf, out_cap, out_len)
    }))
    .unwrap_or(ERR_PANIC)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_matches_nist_abc() {
        let hex = sha256_hex(b"abc");
        assert_eq!(
            std::str::from_utf8(&hex).unwrap(),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn redacts_tokens_and_pem() {
        let raw = concat!(
            "key=oqllm_live_1234567890abcdef ",
            "tok", "en=gho_abcdef12345678901234 ",
            "-----BEGIN RSA PRI", "VATE KEY-----\nABC\n-----END RSA PRI", "VATE KEY-----"
        );
        let out = redact_secrets_str(raw);
        assert!(out.contains("[REDACTED:OQLLM_KEY]"));
        assert!(out.contains("[REDACTED:GITHUB_TOKEN]"));
        assert!(out.contains("[REDACTED:PEM]"));
        assert!(!out.contains("1234567890abcdef"));
    }

    #[test]
    fn redact_preserves_plesk_slugs_while_redacting_real_sk_keys() {
        let safe = "https://user.cotutorial.com/?tab=plan&run=run_audit-plesk-fs-ulimit-20261213_8b746ff8&reuse=1#plan";
        assert_eq!(redact_secrets_str(safe), safe);
        assert_eq!(
            redact_secrets_str("plesk-keygen-api-vault --domain example.com"),
            "plesk-keygen-api-vault --domain example.com"
        );
        let secret_line = concat!("API_KEY=", "sk-", "proj1234567890abcdef");
        assert_eq!(redact_secrets_str(secret_line), "API_KEY=[REDACTED:API_KEY]");
    }

    #[test]
    fn dag_waves_and_cycle_rejection() {
        let tsv = "s1\tmachine\tpassed\t\ns2\thuman\tpending\ts1\ns3\tmachine\tpending\ts2\n";
        let out = validate_dag_tsv(tsv).unwrap();
        assert!(out.contains("0\ts1\tmachine\tdone\n"));
        assert!(out.contains("1\ts2\thuman\tawaiting_human\n"));
        assert!(out.contains("2\ts3\tmachine\tblocked\n"));

        let cyc = "a\tmachine\tpending\tb\nb\tmachine\tpending\ta\n";
        assert_eq!(validate_dag_tsv(cyc), Err(ERR_INVALID_DAG));
    }

    #[test]
    fn intent_matching_polish_stems() {
        let catalog = "github-app-install-lockerless zainstaluji aplikacje github willman lockerless\nplesk-domain-dns-tls konfiguracja dns plesk ssl";
        let (idx, score) = match_intent_lines("zainstaluj aplikację github willman", catalog);
        assert_eq!(idx, 0);
        assert!(score >= 500);
    }

    #[test]
    fn levenshtein_matches_polish_typos() {
        let catalog = "github-app-install-lockerless zainstaluji aplikacje github willman lockerless\nplesk-domain-dns-tls konfiguracja dns plesk ssl";
        let (idx, score) = match_intent_lines("zainstlauj aplikacje githbu wilman", catalog);
        assert_eq!(idx, 0);
        assert!(score >= 600);
    }

    #[test]
    fn detect_negation_pl_and_en() {
        assert!(detect_negation_str("nie uruchamiaj teraz tego scenariusza"));
        assert!(detect_negation_str("please don't execute on prod"));
        assert!(detect_negation_str("nie wolno usuwac sekretow w lockerless"));
        assert!(detect_negation_str("anuluj wdrozenie"));
        assert!(detect_negation_str("bez wdrazania na produkcje"));
        assert!(!detect_negation_str("uruchom teraz clone-browser w vm"));
        assert!(!detect_negation_str("willmos nie ma sudo, zainstaluj oqllm jako root"));
        assert!(!detect_negation_str("the host has no sudo, list secrets in lockerless"));
        assert!(!detect_negation_str("dzialania wymagajace uprawnien root bez dostepu ssh"));
    }

    #[test]
    fn extract_slots_origin_vm_browser_field() {
        let tsv = extract_slots_tsv("klonuj chrome https://github.com/heyasa/willman/settings --vm dev-onboarding api_key");
        assert!(tsv.contains("browser\tchrome\n"));
        assert!(tsv.contains("origin\thttps://github.com\n"));
        assert!(tsv.contains("org\theyasa\n"));
        assert!(tsv.contains("repo\twillman\n"));
        assert!(tsv.contains("vm\tdev-onboarding\n"));
        assert!(tsv.contains("field\tapi_key\n"));
    }

    #[test]
    fn intent_matching_ignores_polish_connectors() {
        let catalog = "templates.list proc://cotutorial/templates/list pokaz szablony\nsecret.list proc://lockerless/secrets/list pokaz wpisy lockerless\n";
        let (idx, score) = match_intent_lines("pokaz wpisy w lockerless", catalog);
        assert_eq!(idx, 1);
        assert!(score >= 800);
    }
}
