// Runtime Rust del validador DPDA (backend secundario).
//
// Limitaciones declaradas:
//  - valida un slice completo; no expone streaming incremental como C;
//  - la pila y los buffers están acotados por constantes;
//  - multipleOf usa aritmética f64 con tolerancia, no decimal exacta;
//  - el hash de uniqueItems usa FNV-1a y canonicalización de números simple.
//
// El fuente se concatena después de las tablas generadas por rust_emitter.py.

use std::panic::{catch_unwind, AssertUnwindSafe};

pub const ABI_VERSION: u32 = 1;
const TOKEN_MAX: usize = 65536;
const KEY_MAX: usize = 96;
const MAX_PRESENT: usize = 64;
const UNIQUE_SLOTS: usize = 256;
const HASH_DEPTH: usize = 64;
const MAX_SCOPES: usize = 512;
const SCOPE_KEYS: usize = 64;

const T_EOF: i32 = 0;
const T_LBRACE: i32 = 1;
const T_RBRACE: i32 = 2;
const T_LBRACKET: i32 = 3;
const T_RBRACKET: i32 = 4;
const T_COLON: i32 = 5;
const T_COMMA: i32 = 6;
const T_STRING: i32 = 7;
const T_NUMBER: i32 = 8;
const T_TRUE: i32 = 9;
const T_FALSE: i32 = 10;
const T_NULL: i32 = 11;

const OP_TYPE_INTEGER: u32 = 1;
const OP_CONST: u32 = 2;
const OP_ENUM: u32 = 3;
const OP_MIN: u32 = 4;
const OP_MAX: u32 = 5;
const OP_EX_MIN: u32 = 6;
const OP_EX_MAX: u32 = 7;
const OP_MULT_OF: u32 = 8;
const OP_MIN_LEN: u32 = 9;
const OP_MAX_LEN: u32 = 10;
const OP_PATTERN: u32 = 11;
const OP_REQ_MASK: u32 = 12;
const OP_MIN_PROPS: u32 = 13;
const OP_MAX_PROPS: u32 = 14;
const OP_DEPENDENT_REQ: u32 = 15;
const OP_MIN_ITEMS: u32 = 16;
const OP_MAX_ITEMS: u32 = 17;
const OP_UNIQUE_ITEMS: u32 = 18;
const OP_COMB_ALL_OF: u32 = 19;
const OP_COMB_ANY_OF: u32 = 20;
const OP_COMB_ONE_OF: u32 = 21;
const OP_COMB_NOT: u32 = 22;

const STACK_NONE: u8 = 0;
const STACK_PUSH: u8 = 1;
const STACK_POP: u8 = 2;
const STACK_UPDATE_MASK: u8 = 3;
const STACK_INC_AND_PUSH: u8 = 4;
const STACK_RECORD_KEY: u8 = 5;

const ERR_LEXICAL: i32 = 1;
const ERR_UTF8: i32 = 2;
const ERR_SYNTAX: i32 = 3;
const ERR_STRUCTURAL: i32 = 4;
const ERR_SCHEMA: i32 = 5;
const ERR_STACK_OVERFLOW: i32 = 6;
const ERR_SIZE: i32 = 7;
const ERR_TIMEOUT: i32 = 8;
const ERR_TOKEN_LIMIT: i32 = 9;
const ERR_UNIQUE_LIMIT: i32 = 10;
const ERR_INTERNAL: i32 = 11;
const ERR_DUPLICATE_KEY: i32 = 12;
const ERR_RESOURCE: i32 = 13;

const STAGE_LEXICAL: i32 = 0;
const STAGE_SYNTAX: i32 = 1;
const STAGE_DPDA: i32 = 2;
const STAGE_RESOURCE: i32 = 3;

const FNV_OFFSET: u64 = 0xCBF29CE484222325;
const FNV_PRIME: u64 = 0x100000001B3;

#[derive(Clone, Copy)]
struct HashFrame {
    kind: u8,
    acc: u64,
    count: u64,
    pending: u64,
    expect_key: bool,
}

impl HashFrame {
    const EMPTY: HashFrame = HashFrame {
        kind: 0,
        acc: 0,
        count: 0,
        pending: 0,
        expect_key: false,
    };
}

struct Frame {
    return_state: i32,
    reg_mask: u64,
    reg_count: u32,
    is_array_item: bool,
    share_comb: bool,
    is_tracked_item: bool,
    array_index: u32,
    seg_key_len: usize,
    seg_key: [u8; KEY_MAX],
    pending_key_len: usize,
    pending_key: [u8; KEY_MAX],
    present_count: usize,
    present: [u64; MAX_PRESENT],
    comb_init: [bool; COMB_SLOTS],
    comb_alive: [u64; COMB_SLOTS],
    branch_masks: [[u64; 8]; COMB_SLOTS],
    seen_count: usize,
    has_duplicate: bool,
    unique_overflow: bool,
    seen: [u64; UNIQUE_SLOTS],
    hframes: [HashFrame; HASH_DEPTH],
    hsp: usize,
    hoverflow: bool,
    has_completed: bool,
    completed: u64,
}

impl Frame {
    fn new() -> Frame {
        Frame {
            return_state: ACCEPT_STATE,
            reg_mask: 0,
            reg_count: 0,
            is_array_item: false,
            share_comb: false,
            is_tracked_item: false,
            array_index: 0,
            seg_key_len: 0,
            seg_key: [0; KEY_MAX],
            pending_key_len: 0,
            pending_key: [0; KEY_MAX],
            present_count: 0,
            present: [0; MAX_PRESENT],
            comb_init: [false; COMB_SLOTS],
            comb_alive: [0; COMB_SLOTS],
            branch_masks: [[0; 8]; COMB_SLOTS],
            seen_count: 0,
            has_duplicate: false,
            unique_overflow: false,
            seen: [0; UNIQUE_SLOTS],
            hframes: [HashFrame::EMPTY; HASH_DEPTH],
            hsp: 0,
            hoverflow: false,
            has_completed: false,
            completed: 0,
        }
    }
}

struct Scope {
    kind: u8,
    count: usize,
    hashes: [u64; SCOPE_KEYS],
}

impl Scope {
    fn new(kind: u8) -> Scope {
        Scope {
            kind,
            count: 0,
            hashes: [0; SCOPE_KEYS],
        }
    }
}

struct Token {
    typ: i32,
    byte_offset: u64,
    line: u32,
    col: u32,
    raw_len: usize,
    dec_len: usize,
    raw: [u8; TOKEN_MAX],
    dec: [u8; TOKEN_MAX],
}

impl Token {
    fn new() -> Token {
        Token {
            typ: -1,
            byte_offset: 0,
            line: 1,
            col: 1,
            raw_len: 0,
            dec_len: 0,
            raw: [0; TOKEN_MAX],
            dec: [0; TOKEN_MAX],
        }
    }
    fn reset(&mut self) {
        self.raw_len = 0;
        self.dec_len = 0;
        self.raw[0] = 0;
        self.dec[0] = 0;
    }
}

struct Validator {
    state: i32,
    sp: usize,
    weight: u64,
    total_bytes: u64,
    token_count: u64,
    transition_count: u64,
    states_visited: u64,
    max_stack_seen: u64,
    max_bytes: u64,
    max_tokens: u64,
    max_micros: u64,
    start: Instant,
    last_check: Instant,
    failed: bool,
    finished: bool,
    stack: Vec<Frame>,
    scopes: Vec<Scope>,
    prev_type: i32,
    prev_string_hash: u64,
    lstate: u8,
    line: u32,
    col: u32,
    token_start_offset: u64,
    token_start_line: u32,
    token_start_col: u32,
    u_count: u32,
    u_value: u32,
    high_surrogate: u32,
    u_is_low: bool,
    expect_low: bool,
    violations: String,
    err_code: i32,
    err_stage: i32,
    err_offset: u64,
    err_line: u32,
    err_col: u32,
    err_message: String,
    err_pointer: String,
    err_token: String,
}

impl Validator {
    fn new(max_bytes: u64, max_tokens: u64, max_micros: u64) -> Validator {
        let mut stack = Vec::with_capacity(DPDA_MAX_STACK);
        stack.push(Frame::new());
        Validator {
            state: INITIAL_STATE,
            sp: 1,
            weight: 0,
            total_bytes: 0,
            token_count: 0,
            transition_count: 0,
            states_visited: 1,
            max_stack_seen: 1,
            max_bytes,
            max_tokens,
            max_micros,
            start: Instant::now(),
            last_check: Instant::now(),
            failed: false,
            finished: false,
            stack,
            scopes: Vec::with_capacity(MAX_SCOPES),
            prev_type: -1,
            prev_string_hash: 0,
            lstate: 0,
            line: 1,
            col: 1,
            token_start_offset: 0,
            token_start_line: 1,
            token_start_col: 1,
            u_count: 0,
            u_value: 0,
            high_surrogate: 0,
            u_is_low: false,
            expect_low: false,
            violations: String::new(),
            err_code: 0,
            err_stage: STAGE_DPDA,
            err_offset: 0,
            err_line: 1,
            err_col: 1,
            err_message: String::new(),
            err_pointer: String::new(),
            err_token: String::new(),
        }
    }

    fn set_error(&mut self, code: i32, stage: i32, offset: u64, line: u32, col: u32, msg: &str) {
        if self.failed {
            return;
        }
        self.failed = true;
        self.err_code = code;
        self.err_stage = stage;
        self.err_offset = offset;
        self.err_line = line;
        self.err_col = col;
        self.err_message = msg.to_string();
        self.err_pointer = self.build_pointer();
    }

    fn build_pointer(&self) -> String {
        let mut out = String::from("#");
        for i in 1..self.sp {
            let f = &self.stack[i];
            out.push('/');
            if f.is_array_item {
                out.push_str(&f.array_index.to_string());
            } else {
                for &c in f.seg_key.iter().take(f.seg_key_len) {
                    match c {
                        b'~' => out.push_str("~0"),
                        b'/' => out.push_str("~1"),
                        _ => out.push(c as char),
                    }
                }
            }
        }
        out
    }

    fn record_violation(&mut self, tok: &Token, msg: &str) {
        if self.violations.len() > 4000 {
            return;
        }
        let ptr = self.build_pointer();
        if self.violations.is_empty() {
            self.err_offset = tok.byte_offset;
            self.err_line = tok.line;
            self.err_col = tok.col;
            self.err_pointer = ptr.clone();
            self.err_token = String::from_utf8_lossy(&tok.raw[..tok.raw_len.min(63)]).to_string();
        }
        if !self.violations.is_empty() {
            self.violations.push_str(" | ");
        }
        self.violations.push_str(&format!(
            "[{}:{} en '{}'] {}",
            tok.line, tok.col, ptr, msg
        ));
    }

    fn frame_alive(&mut self, idx: usize, cid: i32) -> u64 {
        if cid < 0 || cid as usize >= COMB_SLOTS {
            return 0;
        }
        let c = cid as usize;
        if !self.stack[idx].comb_init[c] {
            self.stack[idx].comb_alive[c] = u64::MAX;
            self.stack[idx].comb_init[c] = true;
        }
        self.stack[idx].comb_alive[c]
    }

    fn frame_kill(&mut self, idx: usize, cid: i32, branch: i32) {
        if cid < 0 || cid as usize >= COMB_SLOTS || branch < 0 || branch >= 64 {
            return;
        }
        let alive = self.frame_alive(idx, cid);
        self.stack[idx].comb_alive[cid as usize] = alive & !(1u64 << branch);
    }

    fn present_has(f: &Frame, h: u64) -> bool {
        f.present.iter().take(f.present_count).any(|&x| x == h)
    }

    fn present_add(f: &mut Frame, h: u64) -> bool {
        if Self::present_has(f, h) {
            return true;
        }
        if f.present_count >= MAX_PRESENT {
            return false;
        }
        f.present[f.present_count] = h;
        f.present_count += 1;
        true
    }

    fn scalar_eq(&self, scalar_id: i32, tok: &Token) -> bool {
        if scalar_id < 0 || scalar_id as usize >= NUM_SCALARS {
            return false;
        }
        let sc = &SCALARS[scalar_id as usize];
        match sc.kind {
            0 => tok.typ == T_NULL,
            1 => {
                if sc.int_val != 0 {
                    tok.typ == T_TRUE
                } else {
                    tok.typ == T_FALSE
                }
            }
            2 => {
                if tok.typ != T_NUMBER {
                    return false;
                }
                let raw = &tok.raw[..tok.raw_len];
                if raw.contains(&b'.') || raw.contains(&b'e') || raw.contains(&b'E') {
                    return false;
                }
                match std::str::from_utf8(raw).ok().and_then(|s| s.parse::<i64>().ok()) {
                    Some(v) => v == sc.int_val,
                    None => false,
                }
            }
            3 => {
                if tok.typ != T_NUMBER {
                    return false;
                }
                match std::str::from_utf8(&tok.raw[..tok.raw_len])
                    .ok()
                    .and_then(|s| s.parse::<f64>().ok())
                {
                    Some(v) => v == sc.float_val,
                    None => false,
                }
            }
            4 => {
                if tok.typ != T_STRING || sc.str_id < 0 || sc.str_id as usize >= NUM_STRINGS {
                    return false;
                }
                let s = STRINGS[sc.str_id as usize];
                s.len() == tok.dec_len && s == &tok.dec[..tok.dec_len]
            }
            _ => false,
        }
    }

    fn dfa_match(dfa: &Dfa, data: &[u8]) -> bool {
        let mut state = dfa.initial_state as usize;
        let mut i = 0usize;
        while i < data.len() {
            let b = data[i];
            let cp: u32;
            if b < 0x80 {
                cp = b as u32;
                i += 1;
            } else {
                let need: usize;
                let mut v: u32;
                if b >= 0xC2 && b <= 0xDF {
                    need = 1;
                    v = (b & 0x1F) as u32;
                } else if b >= 0xE0 && b <= 0xEF {
                    need = 2;
                    v = (b & 0x0F) as u32;
                } else if b >= 0xF0 && b <= 0xF4 {
                    need = 3;
                    v = (b & 0x07) as u32;
                } else {
                    return false;
                }
                if i + need >= data.len() {
                    return false;
                }
                for k in 1..=need {
                    let c = data[i + k];
                    if c & 0xC0 != 0x80 {
                        return false;
                    }
                    v = (v << 6) | (c & 0x3F) as u32;
                }
                cp = v;
                i += need + 1;
            }
            let cls: u16 = if cp < 128 {
                dfa.ascii_to_class[cp as usize]
            } else {
                let mut lo = 0usize;
                let mut hi = dfa.extra_len as usize;
                let mut found = dfa.unicode_class;
                while lo < hi {
                    let mid = lo + (hi - lo) / 2;
                    if dfa.extra_codes[mid] == cp {
                        found = dfa.extra_classes[mid];
                        break;
                    }
                    if dfa.extra_codes[mid] < cp {
                        lo = mid + 1;
                    } else {
                        hi = mid;
                    }
                }
                found
            };
            if cls as usize >= dfa.num_classes as usize {
                return false;
            }
            let next = dfa.transitions[state * dfa.num_classes as usize + cls as usize];
            if next == 0xFFFF {
                return false;
            }
            state = next as usize;
        }
        let word = dfa.accept_mask[state >> 6];
        (word >> (state & 63)) & 1 == 1
    }

    fn eval_pred(&mut self, p: &Pred, tok: &Token, top_idx: Option<usize>) -> Result<(), String> {
        match p.opcode {
            OP_TYPE_INTEGER => {
                if p.operand_a == 1 {
                    let raw = &tok.raw[..tok.raw_len];
                    if tok.typ != T_NUMBER
                        || raw.contains(&b'.')
                        || raw.contains(&b'e')
                        || raw.contains(&b'E')
                    {
                        return Err("se esperaba 'integer', recibido otro tipo".to_string());
                    }
                }
                Ok(())
            }
            OP_CONST => {
                if !self.scalar_eq(p.operand_a as i32, tok) {
                    Err("valor distinto a const".to_string())
                } else {
                    Ok(())
                }
            }
            OP_ENUM => {
                for i in 0..p.operand_b {
                    if self.scalar_eq((p.operand_a + i) as i32, tok) {
                        return Ok(());
                    }
                }
                Err("valor no pertenece a enum".to_string())
            }
            OP_MIN | OP_MAX | OP_EX_MIN | OP_EX_MAX => {
                if tok.typ != T_NUMBER {
                    return Err("se esperaba número".to_string());
                }
                let v = std::str::from_utf8(&tok.raw[..tok.raw_len])
                    .ok()
                    .and_then(|s| s.parse::<f64>().ok())
                    .unwrap_or(f64::NAN);
                let lim = FLOATS[p.operand_a as usize];
                let ok = match p.opcode {
                    OP_MIN => v >= lim,
                    OP_MAX => v <= lim,
                    OP_EX_MIN => v > lim,
                    _ => v < lim,
                };
                if ok {
                    Ok(())
                } else {
                    Err("número fuera de rango".to_string())
                }
            }
            OP_MULT_OF => {
                if tok.typ != T_NUMBER {
                    return Err("se esperaba número".to_string());
                }
                let v = std::str::from_utf8(&tok.raw[..tok.raw_len])
                    .ok()
                    .and_then(|s| s.parse::<f64>().ok())
                    .unwrap_or(f64::NAN);
                let m = &MULT_OF_POOL[p.operand_a as usize];
                let div = m.mantissa as f64 * 10f64.powi(-m.scale);
                if div == 0.0 {
                    return Err("multipleOf inválido".to_string());
                }
                let q = v / div;
                if (q - q.round()).abs() < 1e-9 {
                    Ok(())
                } else {
                    Err("número no es múltiplo exacto".to_string())
                }
            }
            OP_MIN_LEN | OP_MAX_LEN => {
                let n = utf8_count(&tok.dec[..tok.dec_len]) as u32;
                let ok = if p.opcode == OP_MIN_LEN {
                    n >= p.operand_a
                } else {
                    n <= p.operand_a
                };
                if ok {
                    Ok(())
                } else {
                    Err(format!("longitud de cadena {} fuera de límite", n))
                }
            }
            OP_PATTERN => {
                if p.operand_a as usize >= NUM_DFAS
                    || !Self::dfa_match(&DFAS[p.operand_a as usize], &tok.dec[..tok.dec_len])
                {
                    Err("no cumple patrón".to_string())
                } else {
                    Ok(())
                }
            }
            OP_REQ_MASK => {
                let idx = match top_idx {
                    Some(i) => i,
                    None => return Err("marco de pila ausente".to_string()),
                };
                if p.operand_a as usize >= NUM_REQ_MASKS {
                    return Err("máscara requerida inválida".to_string());
                }
                let rm = &REQ_MASKS[p.operand_a as usize];
                let mask = if p.comb_id >= 0
                    && (p.comb_id as usize) < COMB_SLOTS
                    && p.branch_idx >= 0
                    && p.branch_idx < 8
                {
                    self.stack[idx].branch_masks[p.comb_id as usize][p.branch_idx as usize]
                } else {
                    self.stack[idx].reg_mask
                };
                if mask & rm.target_mask != rm.target_mask {
                    Err("faltan propiedades obligatorias".to_string())
                } else {
                    Ok(())
                }
            }
            OP_MIN_PROPS | OP_MAX_PROPS => {
                let idx = match top_idx {
                    Some(i) => i,
                    None => return Err("marco de pila ausente".to_string()),
                };
                let n = self.stack[idx].present_count;
                let ok = if p.opcode == OP_MIN_PROPS {
                    n >= p.operand_a as usize
                } else {
                    n <= p.operand_a as usize
                };
                if ok {
                    Ok(())
                } else {
                    Err("número de propiedades fuera de límite".to_string())
                }
            }
            OP_DEPENDENT_REQ => {
                let idx = match top_idx {
                    Some(i) => i,
                    None => return Err("marco de pila ausente".to_string()),
                };
                for r in 0..p.operand_b as usize {
                    let rule = &DEP_RULES[p.operand_a as usize + r];
                    let trigger = STRING_HASHES[rule.trigger_key_id as usize];
                    if Self::present_has(&self.stack[idx], trigger) {
                        for j in 0..rule.req_keys_len as usize {
                            let sid = DEP_TARGETS[rule.req_keys_offset as usize + j] as usize;
                            if !Self::present_has(&self.stack[idx], STRING_HASHES[sid]) {
                                return Err("falta propiedad dependiente".to_string());
                            }
                        }
                    }
                }
                Ok(())
            }
            OP_MIN_ITEMS | OP_MAX_ITEMS => {
                let idx = match top_idx {
                    Some(i) => i,
                    None => return Err("marco de pila ausente".to_string()),
                };
                let n = self.stack[idx].reg_count as usize;
                let ok = if p.opcode == OP_MIN_ITEMS {
                    n >= p.operand_a as usize
                } else {
                    n <= p.operand_a as usize
                };
                if ok {
                    Ok(())
                } else {
                    Err("número de elementos fuera de límite".to_string())
                }
            }
            OP_UNIQUE_ITEMS => {
                let idx = match top_idx {
                    Some(i) => i,
                    None => return Err("marco de pila ausente".to_string()),
                };
                if self.stack[idx].unique_overflow {
                    return Err(format!(
                        "uniqueItems excede el límite de {} elementos",
                        UNIQUE_SLOTS
                    ));
                }
                if self.stack[idx].has_duplicate {
                    return Err("elemento duplicado en uniqueItems".to_string());
                }
                Ok(())
            }
            OP_COMB_ALL_OF | OP_COMB_ANY_OF | OP_COMB_ONE_OF | OP_COMB_NOT => {
                let idx = match top_idx {
                    Some(i) => i,
                    None => return Err("marco de pila ausente".to_string()),
                };
                let k = p.operand_a as u32;
                let full: u64 = if k >= 64 { u64::MAX } else { (1u64 << k) - 1 };
                let alive = (self.frame_alive(idx, p.comb_id as i32)
                    & !(p.operand_b as u64))
                    & full;
                let ok = match p.opcode {
                    OP_COMB_ALL_OF => alive == full,
                    OP_COMB_ANY_OF => alive != 0,
                    OP_COMB_ONE_OF => alive != 0 && (alive & (alive - 1)) == 0,
                    _ => alive == 0,
                };
                if ok {
                    return Ok(());
                }
                if p.parent_comb_id >= 0 {
                    self.frame_kill(
                        idx,
                        p.parent_comb_id as i32,
                        p.parent_branch_idx as i32,
                    );
                    return Ok(());
                }
                if p.comb_id >= 0 && p.branch_idx >= 0 {
                    self.frame_kill(idx, p.comb_id as i32, p.branch_idx as i32);
                    return Ok(());
                }
                Err(match p.opcode {
                    OP_COMB_ALL_OF => "violación de allOf".to_string(),
                    OP_COMB_ANY_OF => "violación de anyOf".to_string(),
                    OP_COMB_ONE_OF => "violación de oneOf".to_string(),
                    _ => "violación de 'not'".to_string(),
                })
            }
            _ => Ok(()),
        }
    }

    fn hash_feed(f: &mut Frame, typ: i32, tok: &Token) {
        if !f.is_tracked_item || f.hoverflow {
            return;
        }
        match typ {
            T_LBRACE => {
                if f.hsp >= HASH_DEPTH {
                    f.hoverflow = true;
                    return;
                }
                f.hframes[f.hsp] = HashFrame {
                    kind: 1,
                    acc: 0,
                    count: 0,
                    pending: 0,
                    expect_key: true,
                };
                f.hsp += 1;
            }
            T_LBRACKET => {
                if f.hsp >= HASH_DEPTH {
                    f.hoverflow = true;
                    return;
                }
                f.hframes[f.hsp] = HashFrame {
                    kind: 2,
                    acc: fnv1a(b"[", FNV_OFFSET),
                    count: 0,
                    pending: 0,
                    expect_key: false,
                };
                f.hsp += 1;
            }
            T_RBRACE => {
                if f.hsp == 0 {
                    return;
                }
                f.hsp -= 1;
                let hf = f.hframes[f.hsp];
                let v = mix64(fnv1a(b"{", FNV_OFFSET) ^ hf.acc ^ hf.count.wrapping_mul(0x9E3779B97F4A7C15));
                Self::hash_emit(f, v);
            }
            T_RBRACKET => {
                if f.hsp == 0 {
                    return;
                }
                f.hsp -= 1;
                let hf = f.hframes[f.hsp];
                let v = mix64(hf.acc ^ hf.count.wrapping_mul(0x517CC1B727220A95));
                Self::hash_emit(f, v);
            }
            T_COLON | T_COMMA => {}
            _ => {
                if f.hsp > 0
                    && f.hframes[f.hsp - 1].kind == 1
                    && f.hframes[f.hsp - 1].expect_key
                {
                    f.hframes[f.hsp - 1].pending = hash_scalar(T_STRING, tok);
                    f.hframes[f.hsp - 1].expect_key = false;
                    return;
                }
                Self::hash_emit(f, hash_scalar(typ, tok));
            }
        }
    }

    fn hash_emit(f: &mut Frame, vh: u64) {
        if f.hsp == 0 {
            f.completed = vh;
            f.has_completed = true;
            return;
        }
        let idx = f.hsp - 1;
        if f.hframes[idx].kind == 1 {
            let pair = mix64(f.hframes[idx].pending ^ mix64(vh));
            f.hframes[idx].acc = f.hframes[idx].acc.wrapping_add(pair);
            f.hframes[idx].count += 1;
            f.hframes[idx].expect_key = true;
        } else {
            let mut h = f.hframes[idx].acc;
            for k in 0..8 {
                h = fnv1a(&[(h >> (k * 8)) as u8], FNV_OFFSET);
            }
            f.hframes[idx].acc = mix64(h ^ vh);
            f.hframes[idx].count += 1;
        }
    }

    fn step(&mut self, tok: &Token) {
        if self.failed {
            return;
        }
        let mut guard = 0;
        while guard < 128 {
            guard += 1;
            if self.state < 0 || self.state as usize >= NUM_STATES {
                self.set_error(
                    ERR_INTERNAL,
                    STAGE_DPDA,
                    tok.byte_offset,
                    tok.line,
                    tok.col,
                    "Estado DPDA fuera de rango",
                );
                return;
            }
            let off = STATE_TRANS_OFFSET[self.state as usize] as usize;
            let len = STATE_TRANS_LEN[self.state as usize] as usize;
            let mut chosen: Option<usize> = None;
            for i in 0..len {
                let t = &TRANSITIONS[off + i];
                if t.token as i32 != tok.typ {
                    continue;
                }
                if t.key_str_id >= 0 {
                    if tok.typ != T_STRING {
                        continue;
                    }
                    let sid = t.key_str_id as usize;
                    if sid < NUM_STRINGS
                        && STRING_LENS[sid] as usize == tok.dec_len
                        && STRINGS[sid] == &tok.dec[..tok.dec_len]
                    {
                        chosen = Some(off + i);
                        break;
                    }
                    continue;
                }
                chosen = Some(off + i);
                break;
            }
            let ci = match chosen {
                Some(v) => v,
                None => {
                    self.weight += 1;
                    let ptr = self.build_pointer();
                    self.set_error(
                        ERR_STRUCTURAL,
                        STAGE_DPDA,
                        tok.byte_offset,
                        tok.line,
                        tok.col,
                        &format!(
                            "Error estructural en {}:{} ({}): token inesperado {} ('{}')",
                            tok.line,
                            tok.col,
                            ptr,
                            tok.typ,
                            String::from_utf8_lossy(&tok.raw[..tok.raw_len.min(40)])
                        ),
                    );
                    return;
                }
            };
            let t = &TRANSITIONS[ci];
            let top_idx = if self.sp > 0 { Some(self.sp - 1) } else { None };
            if t.base_weight > 0 {
                self.weight += t.base_weight as u64;
                self.record_violation(tok, "propiedad adicional no permitida o esquema false");
            }
            if let Some(ti) = top_idx {
                for j in 0..t.kill_len as usize {
                    let k = &KILL_ENTRIES[t.kill_offset as usize + j];
                    if k.comb_id >= 0 && (k.comb_id as usize) < COMB_SLOTS {
                        let alive = self.frame_alive(ti, k.comb_id as i32);
                        self.stack[ti].comb_alive[k.comb_id as usize] = alive & !k.kill_mask;
                    }
                }
            }
            for j in 0..t.pred_len as usize {
                let p = &PREDICATES[t.pred_offset as usize + j];
                if let Err(msg) = self.eval_pred(p, tok, top_idx) {
                    if p.comb_id >= 0
                        && (p.comb_id as usize) < COMB_SLOTS
                        && p.branch_idx >= 0
                        && p.branch_idx < 8
                    {
                        if let Some(idx) = top_idx {
                            self.frame_kill(idx, p.comb_id as i32, p.branch_idx as i32);
                        }
                    } else {
                        self.weight += if p.violation_weight > 0 {
                            p.violation_weight as u64
                        } else {
                            1
                        };
                        self.record_violation(tok, &msg);
                    }
                }
            }
            if t.consume {
                for s in 0..self.sp {
                    Self::hash_feed(&mut self.stack[s], tok.typ, tok);
                }
            }
            if let Some(ti) = top_idx {
                if tok.typ == T_STRING
                    && t.stack_op != STACK_POP
                    && t.stack_op != STACK_PUSH
                    && t.stack_op != STACK_INC_AND_PUSH
                    && (t.stack_op == STACK_UPDATE_MASK
                        || t.stack_op == STACK_RECORD_KEY
                        || (t.dst >= 0
                            && (STATE_FLAGS[t.dst as usize] & 1) != 0))
                {
                    let n = tok.dec_len.min(KEY_MAX);
                    self.stack[ti].pending_key[..n].copy_from_slice(&tok.dec[..n]);
                    self.stack[ti].pending_key_len = n;
                }
            }
            self.transition_count += 1;
            match t.stack_op {
                STACK_UPDATE_MASK | STACK_RECORD_KEY => {
                    let ti = match top_idx {
                        Some(v) => v,
                        None => {
                            self.set_error(
                                ERR_INTERNAL,
                                STAGE_DPDA,
                                tok.byte_offset,
                                tok.line,
                                tok.col,
                                "Pila vacía en UPDATE_MASK",
                            );
                            return;
                        }
                    };
                    if tok.typ == T_STRING {
                        let h = fnv1a(&tok.dec[..tok.dec_len], FNV_OFFSET);
                        if !Self::present_add(&mut self.stack[ti], h) {
                            self.set_error(
                                ERR_RESOURCE,
                                STAGE_RESOURCE,
                                tok.byte_offset,
                                tok.line,
                                tok.col,
                                "Demasiadas claves en un objeto (límite 64)",
                            );
                            return;
                        }
                    }
                    if t.stack_op == STACK_UPDATE_MASK {
                        if t.mask_mode == 2 {
                            for j in 0..t.mask_len as usize {
                                let u = &BRANCH_UPDATES[t.mask_offset as usize + j];
                                if u.comb_id >= 0
                                    && (u.comb_id as usize) < COMB_SLOTS
                                    && u.branch_idx >= 0
                                    && u.branch_idx < 8
                                {
                                    self.stack[ti].branch_masks[u.comb_id as usize]
                                        [u.branch_idx as usize] |= u.bit_mask;
                                }
                            }
                        } else {
                            self.stack[ti].reg_mask |= t.mask_val;
                        }
                    }
                    self.state = t.dst;
                }
                STACK_PUSH => {
                    if self.sp >= DPDA_MAX_STACK {
                        self.set_error(
                            ERR_STACK_OVERFLOW,
                            STAGE_RESOURCE,
                            tok.byte_offset,
                            tok.line,
                            tok.col,
                            "Desbordamiento de pila DPDA",
                        );
                        return;
                    }
                    let intra = (t.src as usize) < NUM_STATES
                        && (STATE_FLAGS[t.src as usize] & 2) != 0
                        && t.dst >= 0
                        && (STATE_FLAGS[t.dst as usize] & 2) != 0;
                    let mut child = Frame::new();
                    child.return_state = t.stack_arg as i32;
                    child.share_comb = intra;
                    if intra {
                        if let Some(ti) = top_idx {
                            child.comb_init = self.stack[ti].comb_init;
                            child.comb_alive = self.stack[ti].comb_alive;
                        }
                    }
                    if let Some(ti) = top_idx {
                        let n = self.stack[ti].pending_key_len;
                        if n > 0 {
                            child.seg_key[..n].copy_from_slice(&self.stack[ti].pending_key[..n]);
                            child.seg_key_len = n;
                            self.stack[ti].pending_key_len = 0;
                        }
                    }
                    self.stack.push(child);
                    self.sp += 1;
                    self.state = t.dst;
                }
                STACK_INC_AND_PUSH => {
                    let ti = match top_idx {
                        Some(v) => v,
                        None => {
                            self.set_error(
                                ERR_INTERNAL,
                                STAGE_DPDA,
                                tok.byte_offset,
                                tok.line,
                                tok.col,
                                "Pila vacía en INC_AND_PUSH",
                            );
                            return;
                        }
                    };
                    if self.sp >= DPDA_MAX_STACK {
                        self.set_error(
                            ERR_STACK_OVERFLOW,
                            STAGE_RESOURCE,
                            tok.byte_offset,
                            tok.line,
                            tok.col,
                            "Desbordamiento de pila DPDA",
                        );
                        return;
                    }
                    let item_idx = self.stack[ti].reg_count;
                    self.stack[ti].reg_count += 1;
                    let intra = (STATE_FLAGS[t.src as usize] & 2) != 0
                        && t.dst >= 0
                        && (STATE_FLAGS[t.dst as usize] & 2) != 0;
                    let mut child = Frame::new();
                    child.return_state = t.stack_arg as i32;
                    child.is_array_item = true;
                    child.array_index = item_idx;
                    child.share_comb = intra;
                    child.is_tracked_item = t.track_unique;
                    if intra {
                        child.comb_init = self.stack[ti].comb_init;
                        child.comb_alive = self.stack[ti].comb_alive;
                    }
                    self.stack.push(child);
                    self.sp += 1;
                    self.state = t.dst;
                }
                STACK_POP => {
                    if self.sp == 0 {
                        self.set_error(
                            ERR_INTERNAL,
                            STAGE_DPDA,
                            tok.byte_offset,
                            tok.line,
                            tok.col,
                            "POP con pila vacía",
                        );
                        return;
                    }
                    let popped_idx = self.sp - 1;
                    let popped = &self.stack[popped_idx];
                    let ret = popped.return_state;
                    let share = popped.share_comb;
                    let tracked = popped.is_tracked_item;
                    let has_completed = popped.has_completed;
                    let completed = popped.completed;
                    if self.sp > 1 {
                        let parent_idx = self.sp - 2;
                        if share {
                            for cid in 0..COMB_SLOTS {
                                if self.stack[popped_idx].comb_init[cid]
                                    && self.stack[parent_idx].comb_init[cid]
                                {
                                    self.stack[parent_idx].comb_alive[cid] &=
                                        self.stack[popped_idx].comb_alive[cid];
                                }
                            }
                        }
                        if tracked && has_completed {
                            let parent = &mut self.stack[parent_idx];
                            let mut dup = false;
                            for k in 0..parent.seen_count {
                                if parent.seen[k] == completed {
                                    dup = true;
                                    break;
                                }
                            }
                            if dup {
                                parent.has_duplicate = true;
                            } else if parent.seen_count >= UNIQUE_SLOTS {
                                parent.unique_overflow = true;
                            } else {
                                parent.seen[parent.seen_count] = completed;
                                parent.seen_count += 1;
                            }
                        }
                    }
                    self.state = ret;
                    self.stack.pop();
                    self.sp -= 1;
                }
                _ => {
                    self.state = t.dst;
                }
            }
            self.states_visited += 1;
            if self.state as u64 > self.max_stack_seen {
                // no-op: max_stack_seen mide pila, no estados
            }
            if self.sp as u64 > self.max_stack_seen {
                self.max_stack_seen = self.sp as u64;
            }
            if t.consume {
                return;
            }
        }
        self.set_error(
            ERR_INTERNAL,
            STAGE_DPDA,
            tok.byte_offset,
            tok.line,
            tok.col,
            "Bucle de transición sin consumo",
        );
    }

    fn token_append(buf: &mut [u8], len: &mut usize, b: u8) -> bool {
        if *len >= TOKEN_MAX {
            return false;
        }
        buf[*len] = b;
        *len += 1;
        true
    }

    fn emit_token(
        &mut self,
        tok: &mut Token,
        typ: i32,
        start_off: u64,
        start_line: u32,
        start_col: u32,
    ) {
        tok.typ = typ;
        tok.byte_offset = start_off;
        tok.line = start_line;
        tok.col = start_col;
        self.token_count += 1;
        if self.max_tokens > 0 && self.token_count > self.max_tokens {
            self.set_error(
                ERR_TOKEN_LIMIT,
                STAGE_RESOURCE,
                start_off,
                start_line,
                start_col,
                "Límite de tokens excedido",
            );
            return;
        }
        if typ == T_STRING {
            self.prev_string_hash = fnv1a(&tok.dec[..tok.dec_len], FNV_OFFSET);
        }
        if !self.scopes.is_empty() && typ == T_COLON && self.prev_type == T_STRING {
            let sc = self.scopes.last_mut().unwrap();
            if sc.kind == 1 {
                let mut dup = false;
                for i in 0..sc.count {
                    if sc.hashes[i] == self.prev_string_hash {
                        dup = true;
                        break;
                    }
                }
                if dup {
                    self.set_error(
                        ERR_DUPLICATE_KEY,
                        STAGE_LEXICAL,
                        start_off,
                        start_line,
                        start_col,
                        "Clave duplicada en objeto JSON",
                    );
                    return;
                }
                if sc.count >= SCOPE_KEYS {
                    self.set_error(
                        ERR_RESOURCE,
                        STAGE_RESOURCE,
                        start_off,
                        start_line,
                        start_col,
                        "Demasiadas claves en un objeto (scope)",
                    );
                    return;
                }
                sc.hashes[sc.count] = self.prev_string_hash;
                sc.count += 1;
            }
        }
        self.prev_type = typ;
        match typ {
            T_LBRACE => {
                if self.scopes.len() >= MAX_SCOPES {
                    self.set_error(
                        ERR_STACK_OVERFLOW,
                        STAGE_RESOURCE,
                        start_off,
                        start_line,
                        start_col,
                        "Profundidad de scopes excedida",
                    );
                    return;
                }
                self.scopes.push(Scope::new(1));
            }
            T_LBRACKET => {
                if self.scopes.len() >= MAX_SCOPES {
                    self.set_error(
                        ERR_STACK_OVERFLOW,
                        STAGE_RESOURCE,
                        start_off,
                        start_line,
                        start_col,
                        "Profundidad de scopes excedida",
                    );
                    return;
                }
                self.scopes.push(Scope::new(2));
            }
            T_RBRACE | T_RBRACKET => {
                if !self.scopes.is_empty() {
                    self.scopes.pop();
                }
            }
            _ => {}
        }
        if self.sp as u64 > self.max_stack_seen {
            self.max_stack_seen = self.sp as u64;
        }
        self.step(tok);
        tok.reset();
    }

    fn lex_byte(&mut self, tok: &mut Token, b: u8) -> bool {
        if self.failed {
            return true;
        }
        if self.lstate == 0 {
            if is_ws(b) {
                if b == b'\n' {
                    self.line += 1;
                    self.col = 1;
                } else {
                    self.col += 1;
                }
                return true;
            }
            self.token_start_offset = self.total_bytes.saturating_sub(1);
            self.token_start_line = self.line;
            self.token_start_col = self.col;
            tok.raw_len = 0;
            tok.dec_len = 0;
            match b {
                b'{' | b'}' | b'[' | b']' | b':' | b',' => {
                    let typ = match b {
                        b'{' => T_LBRACE,
                        b'}' => T_RBRACE,
                        b'[' => T_LBRACKET,
                        b']' => T_RBRACKET,
                        b':' => T_COLON,
                        _ => T_COMMA,
                    };
                    Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
                    self.emit_token(tok, typ, self.token_start_offset, self.line, self.col);
                    self.col += 1;
                    true
                }
                b'"' => {
                    Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
                    self.lstate = 1;
                    self.expect_low = false;
                    self.col += 1;
                    true
                }
                b't' | b'f' | b'n' => {
                    Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
                    self.lstate = 3;
                    self.col += 1;
                    true
                }
                b'-' | b'0'..=b'9' => {
                    Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
                    self.lstate = 2;
                    self.col += 1;
                    true
                }
                _ => {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.total_bytes.saturating_sub(1),
                        self.line,
                        self.col,
                        "Byte inesperado fuera de token JSON",
                    );
                    true
                }
            }
        } else if self.lstate == 1 {
            if b == b'"' {
                Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
                if self.expect_low {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Surrogate alto sin surrogate bajo",
                    );
                    return true;
                }
                if utf8_count(&tok.dec[..tok.dec_len]) == u32::MAX {
                    self.set_error(
                        ERR_UTF8,
                        STAGE_LEXICAL,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Cadena con UTF-8 inválido",
                    );
                    return true;
                }
                self.col += 1;
                self.lstate = 0;
                self.emit_token(
                    tok,
                    T_STRING,
                    self.token_start_offset,
                    self.token_start_line,
                    self.token_start_col,
                );
                true
            } else if b == b'\\' {
                Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
                self.lstate = 4;
                self.col += 1;
                true
            } else if b < 0x20 {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Carácter de control sin escapar en cadena",
                );
                true
            } else {
                if !Self::token_append(&mut tok.raw, &mut tok.raw_len, b)
                    || !Self::token_append(&mut tok.dec, &mut tok.dec_len, b)
                {
                    self.set_error(
                        ERR_TOKEN_LIMIT,
                        STAGE_RESOURCE,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Token de cadena excede el límite",
                    );
                    return true;
                }
                self.col += 1;
                true
            }
        } else if self.lstate == 4 {
            Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
            self.col += 1;
            if b == b'u' {
                self.lstate = 6;
                self.u_count = 0;
                self.u_value = 0;
                self.u_is_low = false;
                return true;
            }
            let out: u8 = match b {
                b'"' => b'"',
                b'\\' => b'\\',
                b'/' => b'/',
                b'b' => 0x08,
                b'f' => 0x0C,
                b'n' => b'\n',
                b'r' => b'\r',
                b't' => b'\t',
                _ => {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.total_bytes.saturating_sub(1),
                        self.line,
                        self.col,
                        "Secuencia de escape JSON inválida",
                    );
                    return true;
                }
            };
            Self::token_append(&mut tok.dec, &mut tok.dec_len, out);
            self.lstate = 1;
            true
        } else if self.lstate == 5 {
            if b != b'\\' {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Surrogate alto sin secuencia \\u baja",
                );
                return true;
            }
            Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
            self.col += 1;
            self.lstate = 7;
            true
        } else if self.lstate == 7 {
            if b != b'u' {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Surrogate alto sin 'u'",
                );
                return true;
            }
            Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
            self.col += 1;
            self.lstate = 6;
            self.u_count = 0;
            self.u_value = 0;
            self.u_is_low = true;
            true
        } else if self.lstate == 6 {
            if !is_hex(b) {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Dígito hexadecimal inválido en \\u",
                );
                return true;
            }
            Self::token_append(&mut tok.raw, &mut tok.raw_len, b);
            self.col += 1;
            self.u_value = (self.u_value << 4) | hex_val(b) as u32;
            self.u_count += 1;
            if self.u_count < 4 {
                return true;
            }
            if self.u_is_low {
                let lo = self.u_value;
                if !(0xDC00..=0xDFFF).contains(&lo) {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.total_bytes.saturating_sub(1),
                        self.line,
                        self.col,
                        "Surrogate bajo inválido",
                    );
                    return true;
                }
                let cp = 0x10000
                    + ((self.high_surrogate - 0xD800) << 10)
                    + (lo - 0xDC00);
                let mut buf = [0u8; 4];
                let n = utf8_encode(cp, &mut buf);
                for &c in buf.iter().take(n) {
                    Self::token_append(&mut tok.dec, &mut tok.dec_len, c);
                }
                self.expect_low = false;
                self.u_is_low = false;
                self.lstate = 1;
                return true;
            }
            if (0xD800..=0xDBFF).contains(&self.u_value) {
                self.high_surrogate = self.u_value;
                self.expect_low = true;
                self.lstate = 5;
                return true;
            }
            if (0xDC00..=0xDFFF).contains(&self.u_value) {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Surrogate bajo sin surrogate alto",
                );
                return true;
            }
            let mut buf = [0u8; 4];
            let n = utf8_encode(self.u_value, &mut buf);
            for &c in buf.iter().take(n) {
                Self::token_append(&mut tok.dec, &mut tok.dec_len, c);
            }
            self.lstate = 1;
            true
        } else if self.lstate == 2 {
            if is_delim(b) {
                if !valid_number(&tok.raw[..tok.raw_len]) {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Número JSON inválido",
                    );
                    return true;
                }
                self.lstate = 0;
                self.emit_token(
                    tok,
                    T_NUMBER,
                    self.token_start_offset,
                    self.token_start_line,
                    self.token_start_col,
                );
                false
            } else if matches!(b, b'-' | b'+' | b'.' | b'e' | b'E' | b'0'..=b'9') {
                if !Self::token_append(&mut tok.raw, &mut tok.raw_len, b) {
                    self.set_error(
                        ERR_TOKEN_LIMIT,
                        STAGE_RESOURCE,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Número excede el límite",
                    );
                    return true;
                }
                self.col += 1;
                true
            } else {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Carácter inválido dentro de número",
                );
                true
            }
        } else if self.lstate == 3 {
            if is_delim(b) {
                let typ = if tok.raw_len == 4 && &tok.raw[..4] == b"true" {
                    T_TRUE
                } else if tok.raw_len == 5 && &tok.raw[..5] == b"false" {
                    T_FALSE
                } else if tok.raw_len == 4 && &tok.raw[..4] == b"null" {
                    T_NULL
                } else {
                    -1
                };
                if typ < 0 {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Literal JSON inválido",
                    );
                    return true;
                }
                self.lstate = 0;
                self.emit_token(
                    tok,
                    typ,
                    self.token_start_offset,
                    self.token_start_line,
                    self.token_start_col,
                );
                false
            } else if b.is_ascii_alphabetic() {
                if !Self::token_append(&mut tok.raw, &mut tok.raw_len, b) {
                    self.set_error(
                        ERR_TOKEN_LIMIT,
                        STAGE_RESOURCE,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Literal excede el límite",
                    );
                    return true;
                }
                self.col += 1;
                true
            } else {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.total_bytes.saturating_sub(1),
                    self.line,
                    self.col,
                    "Carácter inválido dentro de literal",
                );
                true
            }
        } else {
            self.set_error(
                ERR_INTERNAL,
                STAGE_LEXICAL,
                self.total_bytes.saturating_sub(1),
                self.line,
                self.col,
                "Estado léxico inválido",
            );
            true
        }
    }

    fn run(&mut self, data: &[u8]) -> bool {
        let mut tok = Token::new();
        let mut i = 0usize;
        while i < data.len() {
            let b = data[i];
            self.total_bytes += 1;
            if self.max_bytes > 0 && self.total_bytes > self.max_bytes {
                self.set_error(
                    ERR_SIZE,
                    STAGE_RESOURCE,
                    self.total_bytes - 1,
                    self.line,
                    self.col,
                    "Tamaño de payload excedido",
                );
                break;
            }
            if self.total_bytes % 4096 == 0 && self.max_micros > 0 {
                let now = Instant::now();
                if now.duration_since(self.start).as_micros() as u64 > self.max_micros {
                    self.set_error(
                        ERR_TIMEOUT,
                        STAGE_RESOURCE,
                        self.total_bytes - 1,
                        self.line,
                        self.col,
                        "Tiempo de validación excedido",
                    );
                    break;
                }
                self.last_check = now;
            }
            let mut consumed = self.lex_byte(&mut tok, b);
            while !consumed {
                if self.failed {
                    break;
                }
                consumed = self.lex_byte(&mut tok, b);
            }
            if self.failed {
                break;
            }
            i += 1;
        }
        if !self.failed {
            if self.lstate == 1 || self.lstate == 4 || self.lstate == 5 || self.lstate == 6 || self.lstate == 7 {
                self.set_error(
                    ERR_LEXICAL,
                    STAGE_LEXICAL,
                    self.token_start_offset,
                    self.token_start_line,
                    self.token_start_col,
                    "Token incompleto al final del flujo",
                );
            } else if self.lstate == 2 || self.lstate == 3 {
                self.lex_byte(&mut tok, 0);
                if !self.failed && self.lstate != 0 {
                    self.set_error(
                        ERR_LEXICAL,
                        STAGE_LEXICAL,
                        self.token_start_offset,
                        self.token_start_line,
                        self.token_start_col,
                        "Token incompleto al final del flujo",
                    );
                }
            }
        }
        if !self.failed {
            tok.typ = T_EOF;
            tok.byte_offset = self.total_bytes;
            tok.line = self.line;
            tok.col = self.col;
            tok.raw_len = 0;
            tok.dec_len = 0;
            self.step(&tok);
        }
        if self.failed {
            return false;
        }
        if self.weight > 0 {
            self.err_code = ERR_SCHEMA;
            self.err_stage = STAGE_DPDA;
            if self.violations.is_empty() {
                self.err_offset = self.total_bytes;
                self.err_line = self.line;
                self.err_col = self.col;
                self.err_pointer = self.build_pointer();
            }
            self.err_message = format!(
                "Payload rechazado por el DPDA (violaciones acumuladas = {}). {}",
                self.weight, self.violations
            );
            self.failed = true;
            return false;
        }
        if self.state != ACCEPT_STATE {
            self.err_code = ERR_SCHEMA;
            self.err_stage = STAGE_DPDA;
            self.err_offset = self.total_bytes;
            self.err_line = self.line;
            self.err_col = self.col;
            self.err_message = "El DPDA no alcanzó el estado de aceptación".to_string();
            self.err_pointer = self.build_pointer();
            self.failed = true;
            return false;
        }
        true
    }
}

fn is_ws(b: u8) -> bool {
    b == b' ' || b == b'\t' || b == b'\n' || b == b'\r'
}

fn is_delim(b: u8) -> bool {
    is_ws(b) || b == b'{' || b == b'}' || b == b'[' || b == b']' || b == b':' || b == b',' || b == 0
}

fn is_hex(b: u8) -> bool {
    b.is_ascii_hexdigit()
}

fn hex_val(b: u8) -> u8 {
    match b {
        b'0'..=b'9' => b - b'0',
        b'a'..=b'f' => b - b'a' + 10,
        _ => b - b'A' + 10,
    }
}

fn fnv1a(data: &[u8], seed: u64) -> u64 {
    let mut h = seed;
    for &b in data {
        h ^= b as u64;
        h = h.wrapping_mul(FNV_PRIME);
    }
    h
}

fn mix64(mut x: u64) -> u64 {
    x = (x ^ (x >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94D049BB133111EB);
    x ^ (x >> 31)
}

fn hash_scalar(typ: i32, tok: &Token) -> u64 {
    match typ {
        T_NULL => mix64(fnv1a(b"N", FNV_OFFSET)),
        T_FALSE => mix64(fnv1a(b"F", FNV_OFFSET)),
        T_TRUE => mix64(fnv1a(b"T", FNV_OFFSET)),
        T_NUMBER => {
            let canon = canonical_number(&tok.raw[..tok.raw_len]);
            let seed = fnv1a(b"#", FNV_OFFSET);
            mix64(fnv1a(&canon, seed))
        }
        T_STRING => {
            let seed = fnv1a(b"S", FNV_OFFSET);
            mix64(fnv1a(&tok.dec[..tok.dec_len], seed))
        }
        _ => 0,
    }
}

fn canonical_number(raw: &[u8]) -> Vec<u8> {
    let mut i = 0usize;
    let mut neg = false;
    if i < raw.len() && raw[i] == b'-' {
        neg = true;
        i += 1;
    }
    let mut digits: Vec<u8> = Vec::new();
    while i < raw.len() && raw[i].is_ascii_digit() {
        if !(digits.is_empty() && raw[i] == b'0') {
            digits.push(raw[i]);
        }
        i += 1;
    }
    if digits.is_empty() {
        return b"0".to_vec();
    }
    let mut frac_len: i64 = 0;
    if i < raw.len() && raw[i] == b'.' {
        i += 1;
        while i < raw.len() && raw[i].is_ascii_digit() {
            digits.push(raw[i]);
            frac_len += 1;
            i += 1;
        }
    }
    let mut exp10: i64 = 0;
    if i < raw.len() && (raw[i] == b'e' || raw[i] == b'E') {
        i += 1;
        let mut sign = 1i64;
        if i < raw.len() && (raw[i] == b'+' || raw[i] == b'-') {
            if raw[i] == b'-' {
                sign = -1;
            }
            i += 1;
        }
        let mut ev: i64 = 0;
        while i < raw.len() && raw[i].is_ascii_digit() {
            if ev < 1_000_000 {
                ev = ev * 10 + (raw[i] - b'0') as i64;
            }
            i += 1;
        }
        exp10 = sign * ev;
    }
    exp10 -= frac_len;
    while digits.len() > 1 && *digits.last().unwrap() == b'0' {
        digits.pop();
        exp10 += 1;
    }
    let mut out: Vec<u8> = Vec::with_capacity(digits.len() + 8);
    if neg {
        out.push(b'-');
    }
    if exp10 >= 0 {
        out.extend_from_slice(&digits);
        for _ in 0..exp10.min(512) {
            out.push(b'0');
        }
    } else {
        let point = digits.len() as i64 + exp10;
        if point > 0 {
            out.extend_from_slice(&digits[..point as usize]);
            out.push(b'.');
            out.extend_from_slice(&digits[point as usize..]);
        } else {
            out.push(b'0');
            out.push(b'.');
            for _ in 0..(-point).min(512) {
                out.push(b'0');
            }
            out.extend_from_slice(&digits);
        }
    }
    out
}

fn utf8_count(data: &[u8]) -> u32 {
    let mut i = 0usize;
    let mut count = 0u32;
    while i < data.len() {
        let b = data[i];
        let need: usize;
        let mut cp: u32;
        if b < 0x80 {
            i += 1;
            count += 1;
            continue;
        } else if b >= 0xC2 && b <= 0xDF {
            need = 1;
            cp = (b & 0x1F) as u32;
        } else if b >= 0xE0 && b <= 0xEF {
            need = 2;
            cp = (b & 0x0F) as u32;
        } else if b >= 0xF0 && b <= 0xF4 {
            need = 3;
            cp = (b & 0x07) as u32;
        } else {
            return u32::MAX;
        }
        if i + need >= data.len() {
            return u32::MAX;
        }
        for k in 1..=need {
            let c = data[i + k];
            if c & 0xC0 != 0x80 {
                return u32::MAX;
            }
            cp = (cp << 6) | (c & 0x3F) as u32;
        }
        if need == 2 && (cp < 0x800 || (0xD800..=0xDFFF).contains(&cp)) {
            return u32::MAX;
        }
        if need == 3 && (cp < 0x10000 || cp > 0x10FFFF) {
            return u32::MAX;
        }
        i += need + 1;
        count += 1;
    }
    count
}

fn utf8_encode(cp: u32, out: &mut [u8; 4]) -> usize {
    if cp <= 0x7F {
        out[0] = cp as u8;
        1
    } else if cp <= 0x7FF {
        out[0] = 0xC0 | ((cp >> 6) as u8);
        out[1] = 0x80 | ((cp & 0x3F) as u8);
        2
    } else if cp <= 0xFFFF {
        out[0] = 0xE0 | ((cp >> 12) as u8);
        out[1] = 0x80 | (((cp >> 6) & 0x3F) as u8);
        out[2] = 0x80 | ((cp & 0x3F) as u8);
        3
    } else {
        out[0] = 0xF0 | ((cp >> 18) as u8);
        out[1] = 0x80 | (((cp >> 12) & 0x3F) as u8);
        out[2] = 0x80 | (((cp >> 6) & 0x3F) as u8);
        out[3] = 0x80 | ((cp & 0x3F) as u8);
        4
    }
}

fn valid_number(raw: &[u8]) -> bool {
    let mut i = 0usize;
    let n = raw.len();
    if i < n && raw[i] == b'-' {
        i += 1;
    }
    if i >= n {
        return false;
    }
    if raw[i] == b'0' {
        i += 1;
        if i < n && raw[i].is_ascii_digit() {
            return false;
        }
    } else if (b'1'..=b'9').contains(&raw[i]) {
        while i < n && raw[i].is_ascii_digit() {
            i += 1;
        }
    } else {
        return false;
    }
    if i < n && raw[i] == b'.' {
        i += 1;
        if i >= n || !raw[i].is_ascii_digit() {
            return false;
        }
        while i < n && raw[i].is_ascii_digit() {
            i += 1;
        }
    }
    if i < n && (raw[i] == b'e' || raw[i] == b'E') {
        i += 1;
        if i < n && (raw[i] == b'+' || raw[i] == b'-') {
            i += 1;
        }
        if i >= n || !raw[i].is_ascii_digit() {
            return false;
        }
        while i < n && raw[i].is_ascii_digit() {
            i += 1;
        }
    }
    i == n
}

#[repr(C)]
pub struct DpdaResult {
    pub accepted: i32,
    pub code: i32,
    pub stage: i32,
    pub weight: i32,
    pub bytes_consumed: u64,
    pub token_count: u64,
    pub transition_count: u64,
    pub max_stack: u64,
    pub states_visited: u64,
    pub error_offset: u64,
    pub error_line: u32,
    pub error_col: u32,
    pub message: [u8; 512],
    pub pointer: [u8; 256],
    pub token: [u8; 64],
}

fn write_cstr(dst: &mut [u8], text: &str) {
    if dst.is_empty() {
        return;
    }
    let bytes = text.as_bytes();
    let n = bytes.len().min(dst.len() - 1);
    dst[..n].copy_from_slice(&bytes[..n]);
    dst[n] = 0;
}

fn fill_result(v: &Validator, out: &mut DpdaResult, accepted: bool) {
    out.accepted = if accepted { 1 } else { 0 };
    out.code = if accepted { 0 } else if v.err_code != 0 { v.err_code } else { ERR_SCHEMA };
    out.stage = v.err_stage;
    out.weight = v.weight as i32;
    out.bytes_consumed = v.total_bytes;
    out.token_count = v.token_count;
    out.transition_count = v.transition_count;
    out.max_stack = v.max_stack_seen;
    out.states_visited = v.states_visited;
    out.error_offset = v.err_offset;
    out.error_line = if v.err_line == 0 { 1 } else { v.err_line };
    out.error_col = if v.err_col == 0 { 1 } else { v.err_col };
    if accepted {
        write_cstr(&mut out.message, "Payload conforme con el esquema (peso tropical = 0).");
        write_cstr(&mut out.pointer, "#");
    } else {
        write_cstr(&mut out.message, &v.err_message);
        write_cstr(&mut out.pointer, &v.err_pointer);
    }
    write_cstr(&mut out.token, &v.err_token);
}

#[no_mangle]
pub extern "C" fn dpda_abi_version() -> u32 {
    ABI_VERSION
}

#[no_mangle]
pub unsafe extern "C" fn dpda_validate(
    data: *const u8,
    len: usize,
    _max_stack: u32,
    max_bytes: u64,
    max_tokens: u64,
    max_micros: u64,
    out: *mut DpdaResult,
) -> i32 {
    if out.is_null() {
        return ERR_INTERNAL;
    }
    let out_ref = &mut *out;
    write_cstr(&mut out_ref.message, "");
    write_cstr(&mut out_ref.pointer, "#");
    write_cstr(&mut out_ref.token, "");
    if data.is_null() && len > 0 {
        write_cstr(&mut out_ref.message, "Puntero de datos nulo");
        out_ref.code = ERR_INTERNAL;
        return ERR_INTERNAL;
    }
    let slice = if len == 0 {
        &[][..]
    } else {
        std::slice::from_raw_parts(data, len)
    };
    let result = catch_unwind(AssertUnwindSafe(|| {
        let mut validator = Validator::new(max_bytes, max_tokens, max_micros);
        let accepted = validator.run(slice);
        fill_result(&validator, out_ref, accepted);
        (accepted, validator.err_code)
    }));
    match result {
        Ok((accepted, code)) => {
            if accepted {
                0
            } else {
                code
            }
        }
        Err(_) => {
            out_ref.accepted = 0;
            out_ref.code = ERR_INTERNAL;
            out_ref.stage = STAGE_DPDA;
            write_cstr(&mut out_ref.message, "Pánico interno del runtime Rust");
            ERR_INTERNAL
        }
    }
}
