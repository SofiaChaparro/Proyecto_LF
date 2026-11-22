// Runtime Rust del validador DPDA para XSD (payloads XML).
//
// Port de compiler/f5_emitter/c_runtime_xsd.c: mismo lexer XML dirigido por las tablas AFD,
// mismo simulador del DPDA, mismos pesos y mensajes que dpda_simulator_xsd.py.
//
// Mismo ABI que el backend Rust de JSON: dpda_abi_version / dpda_validate y la estructura
// DpdaResult. El documento se valida completo (un slice), no por bloques.
//
// Las tablas y los tipos de tabla (Trans, Pred, Spec, Range, ReqEntry, Dfa) los emite
// rust_emitter_xsd.py antes de este fuente.

use std::panic::{catch_unwind, AssertUnwindSafe};

pub const ABI_VERSION: u32 = 1;
const STACK_MAX: usize = 512;

const ERR_LEXICAL: i32 = 1;
const ERR_STRUCTURAL: i32 = 4;
const ERR_SCHEMA: i32 = 5;
const ERR_SIZE: i32 = 7;
const ERR_TIMEOUT: i32 = 8;
const ERR_TOKEN_LIMIT: i32 = 9;
const ERR_INTERNAL: i32 = 11;
const ERR_RESOURCE: i32 = 13;

const STAGE_LEXICAL: i32 = 0;
const STAGE_DPDA: i32 = 2;
const STAGE_RESOURCE: i32 = 3;

const XE_OK: u8 = 0;
const XE_BARE: u8 = 1;
const XE_UNDEFINED: u8 = 2;
const XE_BADCHAR: u8 = 3;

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

// ---------------------------------------------------------------------------------------------
// Utilidades de texto
// ---------------------------------------------------------------------------------------------

fn lossy(s: &[u8]) -> String {
    String::from_utf8_lossy(s).into_owned()
}

fn sstr(id: i32) -> &'static [u8] {
    STRINGS[id as usize]
}

/// repr() de Python para una cadena.
fn py_repr(s: &[u8]) -> String {
    let has_sq = s.contains(&b'\'');
    let has_dq = s.contains(&b'"');
    let q = if has_sq && !has_dq { b'"' } else { b'\'' };
    let mut out: Vec<u8> = Vec::with_capacity(s.len() + 2);
    out.push(q);
    for &c in s {
        if c == q || c == b'\\' {
            out.push(b'\\');
            out.push(c);
        } else if c == b'\n' {
            out.extend_from_slice(b"\\n");
        } else if c == b'\r' {
            out.extend_from_slice(b"\\r");
        } else if c == b'\t' {
            out.extend_from_slice(b"\\t");
        } else if c < 0x20 || c == 0x7f {
            out.extend_from_slice(format!("\\x{:02x}", c).as_bytes());
        } else {
            out.push(c);
        }
    }
    out.push(q);
    lossy(&out)
}

// ---------------------------------------------------------------------------------------------
// UTF-8 y clases Unicode
// ---------------------------------------------------------------------------------------------

/// Decodifica el punto de código en `pos`. En pos >= n devuelve el EOF virtual (U+0004).
fn decode(s: &[u8], pos: usize) -> Option<(u32, usize)> {
    let n = s.len();
    if pos >= n {
        return Some((4, 1));
    }
    let b = s[pos];
    if b < 0x80 {
        return Some((b as u32, 1));
    }
    let (need, mut c0, mut lo2, mut hi2): (usize, u32, u8, u8);
    lo2 = 0x80;
    hi2 = 0xBF;
    if (0xC2..=0xDF).contains(&b) {
        need = 1;
        c0 = (b & 0x1F) as u32;
    } else if (0xE0..=0xEF).contains(&b) {
        need = 2;
        c0 = (b & 0x0F) as u32;
        if b == 0xE0 {
            lo2 = 0xA0;
        }
        if b == 0xED {
            hi2 = 0x9F;
        }
    } else if (0xF0..=0xF4).contains(&b) {
        need = 3;
        c0 = (b & 0x07) as u32;
        if b == 0xF0 {
            lo2 = 0x90;
        }
        if b == 0xF4 {
            hi2 = 0x8F;
        }
    } else {
        return None;
    }
    if pos + need >= n {
        return None;
    }
    for k in 1..=need {
        let c = s[pos + k];
        if k == 1 {
            if c < lo2 || c > hi2 {
                return None;
            }
        } else if !(0x80..=0xBF).contains(&c) {
            return None;
        }
        c0 = (c0 << 6) | (c & 0x3F) as u32;
    }
    Some((c0, need + 1))
}

fn encode(cp: u32, out: &mut Vec<u8>) {
    if cp < 0x80 {
        out.push(cp as u8);
    } else if cp < 0x800 {
        out.push((0xC0 | (cp >> 6)) as u8);
        out.push((0x80 | (cp & 0x3F)) as u8);
    } else if cp < 0x10000 {
        out.push((0xE0 | (cp >> 12)) as u8);
        out.push((0x80 | ((cp >> 6) & 0x3F)) as u8);
        out.push((0x80 | (cp & 0x3F)) as u8);
    } else {
        out.push((0xF0 | (cp >> 18)) as u8);
        out.push((0x80 | ((cp >> 12) & 0x3F)) as u8);
        out.push((0x80 | ((cp >> 6) & 0x3F)) as u8);
        out.push((0x80 | (cp & 0x3F)) as u8);
    }
}

fn in_ranges(r: &[u32], cp: u32) -> bool {
    let n = r.len() / 2;
    let (mut lo, mut hi) = (0usize, n);
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        if cp < r[2 * mid] {
            hi = mid;
        } else if cp > r[2 * mid + 1] {
            lo = mid + 1;
        } else {
            return true;
        }
    }
    false
}

/// 1 = letra (str.isalpha), 2 = alfanumérico que no es letra, 0 = otro
fn cp_class(cp: u32) -> u8 {
    if cp < 128 {
        let c = cp as u8;
        if c.is_ascii_alphabetic() {
            return 1;
        }
        if c.is_ascii_digit() {
            return 2;
        }
        return 0;
    }
    if in_ranges(ALPHA_RANGES, cp) {
        return 1;
    }
    if in_ranges(ALNUM_RANGES, cp) {
        return 2;
    }
    0
}

fn sym_of(cp: u32) -> usize {
    if cp < 128 {
        return SYM_ASCII[cp as usize] as usize;
    }
    match cp_class(cp) {
        1 => SYM_U_LETRA,
        2 => SYM_U_DIGITO,
        _ => SYM_U_OTRO,
    }
}

/// Longitud en bytes del carácter blanco (str.isspace) en s[i], o 0.
fn ws_at(s: &[u8], i: usize) -> usize {
    let b = s[i];
    let n = s.len();
    if b == b' ' || (0x09..=0x0D).contains(&b) || (0x1C..=0x1F).contains(&b) {
        return 1;
    }
    if b == 0xC2 && i + 1 < n && (s[i + 1] == 0x85 || s[i + 1] == 0xA0) {
        return 2;
    }
    if b == 0xE1 && i + 2 < n && s[i + 1] == 0x9A && s[i + 2] == 0x80 {
        return 3;
    }
    if b == 0xE2 && i + 2 < n {
        if s[i + 1] == 0x80
            && ((0x80..=0x8A).contains(&s[i + 2]) || s[i + 2] == 0xA8 || s[i + 2] == 0xA9 || s[i + 2] == 0xAF)
        {
            return 3;
        }
        if s[i + 1] == 0x81 && s[i + 2] == 0x9F {
            return 3;
        }
    }
    if b == 0xE3 && i + 2 < n && s[i + 1] == 0x80 && s[i + 2] == 0x80 {
        return 3;
    }
    0
}

/// " ".join(v.split())
fn collapse(v: &[u8]) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::with_capacity(v.len());
    let mut i = 0usize;
    let mut pending = false;
    while i < v.len() {
        let w = ws_at(v, i);
        if w > 0 {
            if !out.is_empty() {
                pending = true;
            }
            i += w;
            continue;
        }
        if pending {
            out.push(b' ');
            pending = false;
        }
        out.push(v[i]);
        i += 1;
    }
    out
}

/// v.strip()
fn strip(v: &[u8]) -> &[u8] {
    let mut i = 0usize;
    loop {
        if i >= v.len() {
            break;
        }
        let w = ws_at(v, i);
        if w == 0 {
            break;
        }
        i += w;
    }
    let start = i;
    let mut end = start;
    while i < v.len() {
        let w = ws_at(v, i);
        if w > 0 {
            i += w;
        } else {
            i += 1;
            end = i;
        }
    }
    &v[start..end]
}

fn len_cp(s: &[u8]) -> i64 {
    s.iter().filter(|&&b| (b & 0xC0) != 0x80).count() as i64
}

// ---------------------------------------------------------------------------------------------
// Decimal exacto (equivalente a decimal.Decimal para las comparaciones de facetas)
// ---------------------------------------------------------------------------------------------

struct Dec<'a> {
    neg: bool,
    zero: bool,
    p1: &'a [u8],
    p2: &'a [u8],
    lead: usize,
    ndig: usize,
    exp: i64,
}

fn dec_parse(s: &[u8]) -> Option<Dec<'_>> {
    let n = s.len();
    let mut i = 0usize;
    let mut neg = false;
    if i < n && (s[i] == b'+' || s[i] == b'-') {
        neg = s[i] == b'-';
        i += 1;
    }
    let a = i;
    while i < n && s[i].is_ascii_digit() {
        i += 1;
    }
    let p1 = &s[a..i];
    let mut p2: &[u8] = &s[i..i];
    if i < n && s[i] == b'.' {
        i += 1;
        let b = i;
        while i < n && s[i].is_ascii_digit() {
            i += 1;
        }
        p2 = &s[b..i];
    }
    if p1.len() + p2.len() == 0 {
        return None;
    }
    let mut ex: i64 = 0;
    if i < n && (s[i] == b'e' || s[i] == b'E') {
        i += 1;
        let mut eneg = false;
        if i < n && (s[i] == b'+' || s[i] == b'-') {
            eneg = s[i] == b'-';
            i += 1;
        }
        let mut digits = 0;
        while i < n && s[i].is_ascii_digit() {
            if ex < 1_000_000_000_000 {
                ex = ex * 10 + (s[i] - b'0') as i64;
            }
            digits += 1;
            i += 1;
        }
        if digits == 0 {
            return None;
        }
        if eneg {
            ex = -ex;
        }
    }
    if i != n {
        return None;
    }
    let total = p1.len() + p2.len();
    let mut z = 0usize;
    while z < total {
        let ch = if z < p1.len() { p1[z] } else { p2[z - p1.len()] };
        if ch != b'0' {
            break;
        }
        z += 1;
    }
    let zero = z == total;
    Some(Dec {
        neg,
        zero,
        p1,
        p2,
        lead: z,
        ndig: if zero { 1 } else { total - z },
        exp: ex - p2.len() as i64,
    })
}

impl<'a> Dec<'a> {
    fn digit(&self, i: usize) -> i32 {
        if self.zero || i >= self.ndig {
            return 0;
        }
        let k = i + self.lead;
        let ch = if k < self.p1.len() { self.p1[k] } else { self.p2[k - self.p1.len()] };
        (ch - b'0') as i32
    }
}

fn dec_cmp(a: &Dec, b: &Dec) -> i32 {
    if a.zero && b.zero {
        return 0;
    }
    let sa: i32 = if a.zero { 0 } else if a.neg { -1 } else { 1 };
    let sb: i32 = if b.zero { 0 } else if b.neg { -1 } else { 1 };
    if sa != sb {
        return if sa < sb { -1 } else { 1 };
    }
    let adj_a = a.exp + a.ndig as i64;
    let adj_b = b.exp + b.ndig as i64;
    if adj_a != adj_b {
        return (if adj_a < adj_b { -1 } else { 1 }) * sa;
    }
    let m = a.ndig.max(b.ndig);
    for i in 0..m {
        let da = a.digit(i);
        let db = b.digit(i);
        if da != db {
            return (if da < db { -1 } else { 1 }) * sa;
        }
    }
    0
}

fn dec_str_cmp(d: &Dec, sid: i32) -> i32 {
    match dec_parse(sstr(sid)) {
        Some(o) => dec_cmp(d, &o),
        None => 0,
    }
}

// ---------------------------------------------------------------------------------------------
// Validación de tipos simples (equivalente a check_simple_value)
// ---------------------------------------------------------------------------------------------

fn is_leap(y: i64) -> bool {
    (y % 4 == 0 && y % 100 != 0) || y % 400 == 0
}

fn valid_date(y: i64, m: i64, d: i64) -> bool {
    const DM: [i64; 12] = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if y < 1 || y > 9999 || m < 1 || m > 12 || d < 1 {
        return false;
    }
    let maxd = DM[(m - 1) as usize] + if m == 2 && is_leap(y) { 1 } else { 0 };
    d <= maxd
}

fn two_digits(v: &[u8], i: usize) -> Option<i64> {
    if i + 1 >= v.len() || !v[i].is_ascii_digit() || !v[i + 1].is_ascii_digit() {
        return None;
    }
    Some(((v[i] - b'0') * 10 + (v[i + 1] - b'0')) as i64)
}

/// (Z|[+-]\d{2}:\d{2})?
fn tz(v: &[u8], i: usize) -> usize {
    if i < v.len() && v[i] == b'Z' {
        return i + 1;
    }
    if i < v.len()
        && (v[i] == b'+' || v[i] == b'-')
        && two_digits(v, i + 1).is_some()
        && i + 3 < v.len()
        && v[i + 3] == b':'
        && two_digits(v, i + 4).is_some()
    {
        return i + 6;
    }
    i
}

/// -?\d{4,}-\d{2}-\d{2}
fn date_part(v: &[u8]) -> Option<(usize, i64, i64, i64)> {
    let n = v.len();
    let mut i = 0usize;
    let mut neg = false;
    let mut yy: i64 = 0;
    if i < n && v[i] == b'-' {
        neg = true;
        i += 1;
    }
    let a = i;
    while i < n && v[i].is_ascii_digit() {
        if yy < 100_000_000 {
            yy = yy * 10 + (v[i] - b'0') as i64;
        }
        i += 1;
    }
    if i - a < 4 || i >= n || v[i] != b'-' {
        return None;
    }
    let m = two_digits(v, i + 1)?;
    if i + 3 >= n || v[i + 3] != b'-' {
        return None;
    }
    let d = two_digits(v, i + 4)?;
    Some((i + 6, if neg { -yy } else { yy }, m, d))
}

/// \d{2}:\d{2}:\d{2}(\.\d+)?
fn time_part(v: &[u8], i: usize) -> Option<(usize, i64, i64, i64)> {
    let h = two_digits(v, i)?;
    if i + 2 >= v.len() || v[i + 2] != b':' {
        return None;
    }
    let mi = two_digits(v, i + 3)?;
    if i + 5 >= v.len() || v[i + 5] != b':' {
        return None;
    }
    let s = two_digits(v, i + 6)?;
    let mut j = i + 8;
    if j < v.len() && v[j] == b'.' {
        let mut k = j + 1;
        while k < v.len() && v[k].is_ascii_digit() {
            k += 1;
        }
        if k > j + 1 {
            j = k;
        } else {
            return None;
        }
    }
    Some((j, h, mi, s))
}

fn word_cp(cp: u32) -> bool {
    cp == b'_' as u32 || cp_class(cp) != 0
}

/// Valida la forma léxica del tipo predefinido. Devuelve el mensaje si falla.
fn check_base(sp: &Spec, v: &[u8]) -> Option<String> {
    let base = lossy(sstr(sp.base_str_id));
    let rv = py_repr(v);
    let n = v.len();
    match sp.kind {
        XB_BOOLEAN => {
            if v == b"true" || v == b"false" || v == b"1" || v == b"0" {
                None
            } else {
                Some(format!("{} no es un xs:boolean válido", rv))
            }
        }
        XB_INT => {
            let mut i = 0usize;
            if i < n && (v[i] == b'+' || v[i] == b'-') {
                i += 1;
            }
            let a = i;
            while i < n && v[i].is_ascii_digit() {
                i += 1;
            }
            if i == a || i != n {
                return Some(format!("{} no es un xs:{} válido", rv, base));
            }
            let dv = dec_parse(v)?;
            let below = sp.lo_str_id >= 0 && dec_str_cmp(&dv, sp.lo_str_id) < 0;
            let above = sp.hi_str_id >= 0 && dec_str_cmp(&dv, sp.hi_str_id) > 0;
            if below || above {
                return Some(format!("{} fuera del rango de xs:{}", lossy(v), base));
            }
            None
        }
        XB_DECIMAL | XB_FLOAT => {
            if sp.kind == XB_FLOAT && (v == b"INF" || v == b"NaN" || v == b"-INF") {
                return None;
            }
            if dec_parse(v).is_some() {
                if sp.kind == XB_FLOAT {
                    return None;
                }
                if !v.iter().any(|&c| c == b'e' || c == b'E') {
                    return None;
                }
            }
            Some(format!("{} no es un xs:{} válido", rv, base))
        }
        XB_DATE => match date_part(v) {
            Some((i, y, m, d)) if tz(v, i) == n => {
                if valid_date(y, m, d) {
                    None
                } else {
                    Some(format!("{} no es una fecha de calendario válida", rv))
                }
            }
            _ => Some(format!("{} no es un xs:date válido (YYYY-MM-DD)", rv)),
        },
        XB_TIME => match time_part(v, 0) {
            Some((i, h, mi, s)) if tz(v, i) == n && h <= 24 && mi <= 59 && s <= 59 => None,
            _ => Some(format!("{} no es un xs:time válido (hh:mm:ss)", rv)),
        },
        XB_DATETIME => {
            let parsed = match date_part(v) {
                Some((i, y, m, d)) if i < n && v[i] == b'T' => time_part(v, i + 1).map(|t| (y, m, d, t)),
                _ => None,
            };
            match parsed {
                Some((y, m, d, (i, h, mi, s))) if tz(v, i) == n => {
                    if !valid_date(y, m, d) {
                        Some(format!("{} contiene una fecha de calendario inválida", rv))
                    } else if h > 24 || mi > 59 || s > 59 {
                        Some(format!("{} contiene una hora inválida", rv))
                    } else {
                        None
                    }
                }
                _ => Some(format!("{} no es un xs:dateTime válido (YYYY-MM-DDThh:mm:ss)", rv)),
            }
        }
        XB_NCNAME | XB_NAME | XB_NMTOKEN => {
            let mut ok = n > 0;
            let mut first = true;
            let mut pos = 0usize;
            while ok && pos < n {
                let (cp, len) = match decode(v, pos) {
                    Some(x) => x,
                    None => {
                        ok = false;
                        break;
                    }
                };
                if first && sp.kind != XB_NMTOKEN {
                    ok = cp == b'_' as u32 || cp_class(cp) == 1;
                } else {
                    ok = word_cp(cp) || cp == b'.' as u32 || cp == b'-' as u32 || (sp.kind != XB_NCNAME && cp == b':' as u32);
                }
                first = false;
                pos += len;
            }
            if ok {
                None
            } else {
                Some(format!("{} no es un xs:{} válido", rv, base))
            }
        }
        XB_LANGUAGE => {
            let mut pos = 0usize;
            let mut ok = true;
            let mut cnt = 0;
            while pos < n && v[pos].is_ascii_alphabetic() {
                pos += 1;
                cnt += 1;
            }
            if cnt < 1 || cnt > 8 {
                ok = false;
            }
            while ok && pos < n {
                if v[pos] != b'-' {
                    ok = false;
                    break;
                }
                pos += 1;
                cnt = 0;
                while pos < n && v[pos].is_ascii_alphanumeric() {
                    pos += 1;
                    cnt += 1;
                }
                if cnt < 1 || cnt > 8 {
                    ok = false;
                }
            }
            if ok {
                None
            } else {
                Some(format!("{} no es un xs:language válido", rv))
            }
        }
        _ => None,
    }
}

/// Coincidencia de un valor (UTF-8) con el AFD estático de un pattern.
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
            if (0xC2..=0xDF).contains(&b) {
                need = 1;
                v = (b & 0x1F) as u32;
            } else if (0xE0..=0xEF).contains(&b) {
                need = 2;
                v = (b & 0x0F) as u32;
            } else if (0xF0..=0xF4).contains(&b) {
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
            let (mut lo, mut hi) = (0usize, dfa.extra_len as usize);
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
    (dfa.accept_mask[state >> 6] >> (state & 63)) & 1 == 1
}

/// Valida un valor contra el tipo predefinido y sus facetas. Devuelve el mensaje si falla.
fn check_simple(spec_id: usize, raw: &[u8]) -> Option<String> {
    let sp = &SPECS[spec_id];
    let collapsed: Vec<u8>;
    let v: &[u8] = match sp.ws_mode {
        m if m == XSD_WS_COLLAPSE => {
            collapsed = collapse(raw);
            &collapsed
        }
        m if m == XSD_WS_STRIP => strip(raw),
        _ => raw,
    };
    if let Some(msg) = check_base(sp, v) {
        return Some(msg);
    }
    let numeric = sp.kind == XB_INT || sp.kind == XB_DECIMAL || sp.kind == XB_FLOAT;
    let special = v == b"INF" || v == b"NaN" || v == b"-INF";
    let dv = if numeric && !special { dec_parse(v) } else { None };

    if sp.flags & XF_FIXED != 0 {
        let same = match (&dv, numeric) {
            (Some(d), true) => dec_parse(sstr(sp.fixed_str_id)).map_or(false, |f| dec_cmp(d, &f) == 0),
            _ => v == sstr(sp.fixed_str_id),
        };
        if !same {
            return Some(format!(
                "el valor {} difiere del valor fijo (fixed) {}",
                py_repr(v),
                py_repr(sstr(sp.fixed_str_id))
            ));
        }
    }

    if sp.flags & XF_ENUM != 0 {
        let mut ok = false;
        for i in 0..sp.enum_len as usize {
            let sid = ENUM_IDS[sp.enum_offset as usize + i] as i32;
            ok = match (&dv, numeric) {
                (Some(d), true) => dec_parse(sstr(sid)).map_or(false, |e| dec_cmp(d, &e) == 0),
                _ => v == sstr(sid),
            };
            if ok {
                break;
            }
        }
        if !ok {
            let list: Vec<String> = (0..sp.enum_len as usize)
                .map(|i| py_repr(sstr(ENUM_IDS[sp.enum_offset as usize + i] as i32)))
                .collect();
            return Some(format!("{} no pertenece a la enumeración [{}]", py_repr(v), list.join(", ")));
        }
    }

    for g in 0..sp.groups_len as usize {
        let grp = &PATTERN_GROUPS[sp.groups_offset as usize + g];
        let mut ok = false;
        for i in 0..grp.len as usize {
            if dfa_match(&DFAS[PATTERN_DFA_IDS[grp.offset as usize + i] as usize], v) {
                ok = true;
                break;
            }
        }
        if !ok {
            let pats: Vec<String> = (0..grp.len as usize)
                .map(|i| lossy(sstr(DFA_PATTERN[PATTERN_DFA_IDS[grp.offset as usize + i] as usize])))
                .collect();
            return Some(format!("{} no cumple el patrón '{}'", py_repr(v), pats.join(" | ")));
        }
    }

    let ncp = len_cp(v);
    if sp.flags & XF_LENGTH != 0 && ncp != sp.length {
        return Some(format!("longitud {} distinta de length({})", ncp, sp.length));
    }
    if sp.flags & XF_MIN_LENGTH != 0 && ncp < sp.min_length {
        return Some(format!("longitud {} < minLength({})", ncp, sp.min_length));
    }
    if sp.flags & XF_MAX_LENGTH != 0 && ncp > sp.max_length {
        return Some(format!("longitud {} > maxLength({})", ncp, sp.max_length));
    }

    if let Some(d) = &dv {
        let sv = lossy(v);
        if sp.flags & XF_MIN_INC != 0 && dec_str_cmp(d, sp.min_inc) < 0 {
            return Some(format!("{} incumple minInclusive({})", sv, lossy(sstr(sp.min_inc))));
        }
        if sp.flags & XF_MAX_INC != 0 && dec_str_cmp(d, sp.max_inc) > 0 {
            return Some(format!("{} incumple maxInclusive({})", sv, lossy(sstr(sp.max_inc))));
        }
        if sp.flags & XF_MIN_EXC != 0 && dec_str_cmp(d, sp.min_exc) <= 0 {
            return Some(format!("{} incumple minExclusive({})", sv, lossy(sstr(sp.min_exc))));
        }
        if sp.flags & XF_MAX_EXC != 0 && dec_str_cmp(d, sp.max_exc) >= 0 {
            return Some(format!("{} incumple maxExclusive({})", sv, lossy(sstr(sp.max_exc))));
        }
        if sp.flags & (XF_TOTAL | XF_FRACTION) != 0 {
            let frac = if d.exp < 0 { -d.exp } else { 0 };
            if sp.flags & XF_TOTAL != 0 && (d.ndig as i64) > sp.total_digits {
                return Some(format!("{} excede totalDigits({})", sv, sp.total_digits));
            }
            if sp.flags & XF_FRACTION != 0 && frac > sp.fraction_digits {
                return Some(format!("{} excede fractionDigits({})", sv, sp.fraction_digits));
            }
        }
    }
    None
}

// ---------------------------------------------------------------------------------------------
// Entidades XML
// ---------------------------------------------------------------------------------------------

/// Analiza la referencia que empieza en s[i] == '&' (regex del lexer Python).
/// Devuelve (tipo, longitud de la referencia, valor).
fn entity_scan(s: &[u8], i: usize) -> (u8, usize, u32) {
    let n = s.len();
    let j = i + 1;
    if j < n && s[j] == b'#' {
        let hex = j + 1 < n && s[j + 1] == b'x';
        let mut k = if hex { j + 2 } else { j + 1 };
        let a = k;
        let mut cp: u64 = 0;
        if hex {
            while k < n && s[k].is_ascii_hexdigit() {
                let d = (s[k] as char).to_digit(16).unwrap() as u64;
                if cp < 0x10_0000_0000 {
                    cp = cp * 16 + d;
                }
                k += 1;
            }
        } else {
            while k < n && s[k].is_ascii_digit() {
                if cp < 0x10_0000_0000 {
                    cp = cp * 10 + (s[k] - b'0') as u64;
                }
                k += 1;
            }
        }
        if k == a || k >= n || s[k] != b';' {
            return (XE_BARE, 1, 0);
        }
        let reflen = k + 1 - i;
        let ok = cp == 0x9
            || cp == 0xA
            || cp == 0xD
            || (0x20..=0xD7FF).contains(&cp)
            || (0xE000..=0xFFFD).contains(&cp)
            || (0x10000..=0x10FFFF).contains(&cp);
        if ok {
            return (XE_OK, reflen, cp as u32);
        }
        return (XE_BADCHAR, reflen, cp.min(0xFFFF_FFFF) as u32);
    }
    if j < n && (s[j].is_ascii_alphabetic() || s[j] == b'_' || s[j] == b':') {
        let mut k = j + 1;
        while k < n && (s[k].is_ascii_alphanumeric() || s[k] == b'_' || s[k] == b':' || s[k] == b'.' || s[k] == b'-') {
            k += 1;
        }
        if k >= n || s[k] != b';' {
            return (XE_BARE, 1, 0);
        }
        let reflen = k + 1 - i;
        let nm = &s[j..k];
        let value = match nm {
            b"lt" => Some(b'<' as u32),
            b"gt" => Some(b'>' as u32),
            b"amp" => Some(b'&' as u32),
            b"quot" => Some(b'"' as u32),
            b"apos" => Some(b'\'' as u32),
            _ => None,
        };
        return match value {
            Some(v) => (XE_OK, reflen, v),
            None => (XE_UNDEFINED, reflen, 0),
        };
    }
    (XE_BARE, 1, 0)
}

fn decode_entities(s: &[u8]) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::with_capacity(s.len());
    let mut i = 0usize;
    while i < s.len() {
        if s[i] == b'&' {
            let (kind, reflen, value) = entity_scan(s, i);
            if kind == XE_OK {
                encode(value, &mut out);
                i += reflen;
                continue;
            }
        }
        out.push(s[i]);
        i += 1;
    }
    out
}

/// Valor lógico de un token TEXT (valor_texto_xml) o STRING (valor_atributo_xml).
fn token_value(doc: &[u8], is_string: bool, start: usize, len: usize) -> Vec<u8> {
    let s = &doc[start..start + len];
    if is_string {
        return decode_entities(if len >= 2 { &s[1..len - 1] } else { &s[0..0] });
    }
    if len >= 12 && s.starts_with(b"<![CDATA[") && s.ends_with(b"]]>") {
        return s[9..len - 3].to_vec();
    }
    decode_entities(s)
}

// ---------------------------------------------------------------------------------------------
// Validador
// ---------------------------------------------------------------------------------------------

struct Frame {
    name_off: usize,
    name_len: usize,
    ret: i32,
    mask: u64,
    all_mask: u64,
}

struct Validator<'a> {
    doc: &'a [u8],
    max_tokens: u64,
    max_micros: u64,
    start: Instant,
    failed: bool,
    // resultado de errores de recurso
    err_code: i32,
    err_stage: i32,
    err_message: String,
    err_offset: u64,
    err_line: u32,
    err_col: u32,
    // léxico
    lex_failed: bool,
    lex_line: u32,
    lex_col: u32,
    lex_off: u64,
    lex_msg: String,
    // DPDA
    state: i32,
    stack: Vec<Frame>,
    dpda_failed: bool,
    weight: u64,
    token_count: u64,
    transition_count: u64,
    max_stack: u64,
    last_line: u32,
    last_col: u32,
    viol: String,
    smsg: String,
    have_err: bool,
    first_line: u32,
    first_col: u32,
    first_off: u64,
    first_ptr: String,
    first_tok: String,
}

impl<'a> Validator<'a> {
    fn new(doc: &'a [u8], max_tokens: u64, max_micros: u64) -> Validator<'a> {
        Validator {
            doc,
            max_tokens,
            max_micros,
            start: Instant::now(),
            failed: false,
            err_code: 0,
            err_stage: STAGE_DPDA,
            err_message: String::new(),
            err_offset: 0,
            err_line: 1,
            err_col: 1,
            lex_failed: false,
            lex_line: 1,
            lex_col: 1,
            lex_off: 0,
            lex_msg: String::new(),
            state: XSD_INITIAL,
            stack: Vec::with_capacity(STACK_MAX),
            dpda_failed: false,
            weight: 0,
            token_count: 0,
            transition_count: 0,
            max_stack: 0,
            last_line: 1,
            last_col: 1,
            viol: String::new(),
            smsg: String::new(),
            have_err: false,
            first_line: 1,
            first_col: 1,
            first_off: 0,
            first_ptr: String::new(),
            first_tok: String::new(),
        }
    }

    fn fail(&mut self, code: i32, stage: i32, off: u64, line: u32, col: u32, msg: &str) {
        if self.failed {
            return;
        }
        self.failed = true;
        self.err_code = code;
        self.err_stage = stage;
        self.err_offset = off;
        self.err_line = line;
        self.err_col = col;
        self.err_message = msg.to_string();
    }

    fn path(&self) -> String {
        if self.stack.is_empty() {
            return "/".to_string();
        }
        let mut out = String::new();
        for f in &self.stack {
            out.push('/');
            out.push_str(&lossy(&self.doc[f.name_off..f.name_off + f.name_len]));
        }
        out
    }

    fn note_error(&mut self, off: u64, line: u32, col: u32, tok: &[u8]) {
        if self.have_err {
            return;
        }
        self.have_err = true;
        self.first_off = off;
        self.first_line = line;
        self.first_col = col;
        self.first_ptr = self.path();
        let t = lossy(tok);
        self.first_tok = t.chars().take(63).collect();
    }

    fn violate(&mut self, off: u64, line: u32, col: u32, lex: &[u8], text: &str) {
        self.weight += 1;
        let path = self.path();
        if !self.viol.is_empty() {
            self.viol.push_str("; ");
        }
        self.viol.push_str(&format!("[{}:{} en '{}'] {}", line, col, path, text));
        self.note_error(off, line, col, lex);
    }

    fn select(&self, state: i32, ttype: u8, lex: &[u8]) -> Option<&'static Trans> {
        let off = STATE_OFF[state as usize] as usize;
        let cnt = STATE_LEN[state as usize] as usize;
        if ttype != XT_NAME {
            for i in 0..cnt {
                if TRANS[off + i].token == ttype {
                    return Some(&TRANS[off + i]);
                }
            }
            return None;
        }
        let local: &[u8] = match lex.iter().position(|&b| b == b':') {
            Some(p) => &lex[p + 1..],
            None => lex,
        };
        for i in 0..cnt {
            let t = &TRANS[off + i];
            if t.token == XT_NAME && t.key_kind == XK_EXACT && sstr(t.key_str_id) == lex {
                return Some(t);
            }
        }
        for i in 0..cnt {
            let t = &TRANS[off + i];
            if t.token == XT_NAME && t.key_kind == XK_EXACT && sstr(t.key_str_id) == local {
                return Some(t);
            }
        }
        for i in 0..cnt {
            let t = &TRANS[off + i];
            if t.token == XT_NAME && t.key_kind == XK_PREFIX && t.key_str_id >= 0 && lex.starts_with(sstr(t.key_str_id)) {
                return Some(t);
            }
        }
        for i in 0..cnt {
            let t = &TRANS[off + i];
            if t.token == XT_NAME && t.key_kind == XK_NONE {
                return Some(t);
            }
        }
        None
    }

    fn expected(&self, state: i32) -> String {
        let off = STATE_OFF[state as usize] as usize;
        let cnt = STATE_LEN[state as usize] as usize;
        let mut items: Vec<String> = Vec::new();
        for i in 0..cnt {
            let t = &TRANS[off + i];
            let name = TOKEN_NAMES[t.token as usize];
            if t.key_kind != XK_NONE && t.key_str_id >= 0 {
                items.push(format!(
                    "{}[{}{}]",
                    name,
                    lossy(sstr(t.key_str_id)),
                    if t.key_kind == XK_PREFIX { "*" } else { "" }
                ));
            } else {
                items.push(name.to_string());
            }
        }
        items.sort();
        items.dedup();
        items.join(", ")
    }

    /// Procesa un token del flujo de entrada del DPDA.
    fn step(&mut self, ttype: u8, start: usize, len: usize, line: u32, col: u32) {
        if self.dpda_failed {
            return;
        }
        let doc = self.doc;
        let lex = &doc[start..start + len];
        let ch = match self.select(self.state, ttype, lex) {
            Some(c) => c,
            None => {
                self.weight += 1;
                self.dpda_failed = true;
                let path = self.path();
                let expected = self.expected(self.state);
                let mut msg = format!(
                    "Error estructural en {}:{} ({}): token inesperado {}",
                    line, col, path, TOKEN_NAMES[ttype as usize]
                );
                if len > 0 {
                    msg.push_str(&format!(" ('{}')", lossy(lex)));
                }
                if !expected.is_empty() {
                    msg.push_str(&format!("; se esperaba alguno de: {}", expected));
                }
                self.smsg = msg;
                self.note_error(start as u64, line, col, lex);
                return;
            }
        };
        self.transition_count += 1;
        let has_ctx = ch.name_str_id >= 0;
        let ctxname = if has_ctx { format!("atributo @{}: ", lossy(sstr(ch.name_str_id))) } else { String::new() };
        let top_idx = if self.stack.is_empty() { None } else { Some(self.stack.len() - 1) };

        for p in 0..ch.pred_len as usize {
            let pr = &PREDS[ch.pred_offset as usize + p];
            match pr.kind {
                XP_SIMPLE_TYPE => {
                    let value = token_value(doc, ttype == XT_STRING, start, len);
                    if let Some(err) = check_simple(pr.a as usize, &value) {
                        let text = format!("{}{}", if has_ctx { ctxname.as_str() } else { "valor: " }, err);
                        self.violate(start as u64, line, col, lex, &text);
                    }
                }
                XP_SIMPLE_EMPTY => {
                    if let Some(err) = check_simple(pr.a as usize, b"") {
                        let text = format!("contenido vacío no válido: {}", err);
                        self.violate(start as u64, line, col, lex, &text);
                    }
                }
                XP_CLOSE_NAME => {
                    let bad = match top_idx {
                        None => true,
                        Some(t) => {
                            let f = &self.stack[t];
                            &doc[f.name_off..f.name_off + f.name_len] != lex
                        }
                    };
                    if bad {
                        let text = match top_idx {
                            Some(t) => {
                                let f = &self.stack[t];
                                format!(
                                    "la etiqueta de cierre </{}> no coincide con <{}>",
                                    lossy(lex),
                                    lossy(&doc[f.name_off..f.name_off + f.name_len])
                                )
                            }
                            None => format!("la etiqueta de cierre </{}> no coincide con <?>", lossy(lex)),
                        };
                        self.violate(start as u64, line, col, lex, &text);
                    }
                }
                XP_REQ_ATTRS => {
                    let rm = &REQMAPS[pr.a as usize];
                    let mask = top_idx.map_or(0, |t| self.stack[t].mask);
                    let missing: Vec<String> = (0..rm.len as usize)
                        .map(|k| &REQ_ENTRIES[rm.offset as usize + k])
                        .filter(|e| mask & e.bit == 0)
                        .map(|e| format!("@{}", lossy(sstr(e.name_str_id))))
                        .collect();
                    if !missing.is_empty() {
                        let text = format!("faltan atributos obligatorios: {}", missing.join(", "));
                        self.violate(start as u64, line, col, lex, &text);
                    }
                }
                XP_ALL_REQUIRED => {
                    let rm = &REQMAPS[pr.a as usize];
                    let mask = top_idx.map_or(0, |t| self.stack[t].all_mask);
                    if !(pr.b != 0 && mask == 0) {
                        let missing: Vec<String> = (0..rm.len as usize)
                            .map(|k| &REQ_ENTRIES[rm.offset as usize + k])
                            .filter(|e| mask & e.bit == 0)
                            .map(|e| format!("<{}>", lossy(sstr(e.name_str_id))))
                            .collect();
                        if !missing.is_empty() {
                            let text = format!("faltan elementos obligatorios en <all>: {}", missing.join(", "));
                            self.violate(start as u64, line, col, lex, &text);
                        }
                    }
                }
                XP_FAIL => {
                    let text = lossy(sstr(pr.a as i32));
                    self.violate(start as u64, line, col, lex, &text);
                }
                _ => {}
            }
        }

        if ch.stack_op == XO_PUSH {
            if self.stack.len() >= STACK_MAX {
                self.weight += 1;
                self.dpda_failed = true;
                self.smsg = format!(
                    "Error estructural en {}:{}: profundidad máxima de pila ({}) excedida",
                    line, col, STACK_MAX
                );
                self.note_error(start as u64, line, col, lex);
                return;
            }
            if ch.all_bit != 0 {
                if let Some(t) = top_idx {
                    if self.stack[t].all_mask & ch.all_bit != 0 {
                        let text = format!(
                            "el elemento <{}> aparece más de una vez dentro de <all>",
                            lossy(sstr(ch.name_str_id))
                        );
                        self.violate(start as u64, line, col, lex, &text);
                    }
                    self.stack[t].all_mask |= ch.all_bit;
                }
            }
            self.stack.push(Frame { name_off: start, name_len: len, ret: ch.ret_state, mask: 0, all_mask: 0 });
            if self.stack.len() as u64 > self.max_stack {
                self.max_stack = self.stack.len() as u64;
            }
            self.state = ch.dst;
        } else if ch.stack_op == XO_POP {
            match self.stack.pop() {
                Some(f) => self.state = f.ret,
                None => {
                    self.weight += 1;
                    self.dpda_failed = true;
                    self.smsg = format!("Error estructural en {}:{}: pila vacía", line, col);
                    self.note_error(start as u64, line, col, lex);
                }
            }
        } else if ch.stack_op == XO_UPDATE_MASK {
            if let Some(t) = top_idx {
                if self.stack[t].mask & ch.bit != 0 {
                    let text = format!("atributo duplicado @{}", lossy(sstr(ch.name_str_id)));
                    self.violate(start as u64, line, col, lex, &text);
                }
                self.stack[t].mask |= ch.bit;
            }
            self.state = ch.dst;
        } else {
            self.state = ch.dst;
        }
    }

    // ------------------------------------------------------------------------ lexer

    fn munch(&self, tag_mode: bool, pos: usize) -> Option<(usize, u8)> {
        let next: &[i8] = if tag_mode { LEX_T_NEXT } else { LEX_C_NEXT };
        let fin: &[i8] = if tag_mode { LEX_T_TOK } else { LEX_C_TOK };
        let n = self.doc.len();
        let mut i = pos;
        let mut state = 0usize;
        let mut last: Option<(usize, u8)> = None;
        while i <= n {
            let (cp, len) = match decode(self.doc, i) {
                Some(x) => x,
                None => break,
            };
            let nx = next[state * XSD_NSYM + sym_of(cp)];
            if nx < 0 {
                break;
            }
            state = nx as usize;
            i += len;
            if fin[state] >= 0 {
                last = Some((i, fin[state] as u8));
            }
        }
        last
    }

    fn advance(&self, from: usize, to: usize, line: &mut u32, col: &mut u32) {
        let mut i = from;
        while i < to {
            match decode(self.doc, i) {
                Some((cp, len)) => {
                    if cp == b'\n' as u32 {
                        *line += 1;
                        *col = 1;
                    } else {
                        *col += 1;
                    }
                    i += len;
                }
                None => i += 1,
            }
        }
    }

    fn lex_error(&mut self, off: u64, line: u32, col: u32, msg: String) {
        if self.lex_failed {
            return;
        }
        self.lex_failed = true;
        self.lex_off = off;
        self.lex_line = line;
        self.lex_col = col;
        self.lex_msg = msg;
    }

    fn check_entities(&mut self, ttype: u8, start: usize, len: usize, line: u32, col: u32) {
        if self.lex_failed {
            return;
        }
        let s = &self.doc[start..start + len];
        if ttype == XT_TEXT && len >= 9 && s.starts_with(b"<![CDATA[") {
            return;
        }
        let mut i = 0usize;
        while i < len {
            if s[i] != b'&' {
                i += 1;
                continue;
            }
            let (kind, reflen, value) = entity_scan(s, i);
            if kind == XE_OK {
                i += reflen;
                continue;
            }
            let (mut l, mut c) = (line, col);
            self.advance(start, start + i, &mut l, &mut c);
            let msg = match kind {
                XE_BARE => "El carácter '&' debe escribirse como '&amp;' (referencia de entidad incompleta)".to_string(),
                XE_BADCHAR => format!(
                    "Referencia de carácter inválida '{}': U+{:X} no es un carácter XML",
                    lossy(&s[i..i + reflen]),
                    value
                ),
                _ => format!(
                    "Entidad no definida '{}': solo existen &lt; &gt; &amp; &quot; &apos; y las referencias numéricas (&#65; o &#x41;)",
                    lossy(&s[i..i + reflen])
                ),
            };
            self.lex_error((start + i) as u64, l, c, msg);
            return;
        }
    }

    fn check_limits(&mut self, off: u64, line: u32, col: u32) {
        if self.max_tokens > 0 && self.token_count > self.max_tokens {
            self.fail(ERR_TOKEN_LIMIT, STAGE_RESOURCE, off, line, col, "Límite de tokens excedido");
        }
        if self.max_micros > 0 && (self.token_count & 1023) == 0 {
            if self.start.elapsed().as_micros() as u64 > self.max_micros {
                self.fail(ERR_TIMEOUT, STAGE_RESOURCE, off, line, col, "Tiempo de validación excedido");
            }
        }
    }

    fn run(&mut self) {
        let n = self.doc.len();
        // UTF-8 válido de punta a punta
        let mut i = 0usize;
        while i < n {
            match decode(self.doc, i) {
                Some((_, len)) => i += len,
                None => {
                    let (mut l, mut c) = (1u32, 1u32);
                    let mut k = 0usize;
                    while k < i {
                        match decode(self.doc, k) {
                            Some((cp, len)) => {
                                if cp == b'\n' as u32 {
                                    l += 1;
                                    c = 1;
                                } else {
                                    c += 1;
                                }
                                k += len;
                            }
                            None => k += 1,
                        }
                    }
                    self.lex_error(i as u64, l, c, "Secuencia UTF-8 inválida".to_string());
                    return;
                }
            }
        }

        let mut pos = 0usize;
        let (mut line, mut col) = (1u32, 1u32);
        let mut tag_mode = false;
        while pos <= n && !self.failed {
            let (end, tok) = match self.munch(tag_mode, pos) {
                Some(x) => x,
                None => {
                    // modo pánico
                    let (mut cp, mut len) = decode(self.doc, pos).unwrap_or((0, 1));
                    let mut fin = pos + len;
                    if tag_mode {
                        if cp == b'"' as u32 || cp == b'\'' as u32 {
                            while fin <= n {
                                let (c2, l2) = decode(self.doc, fin).unwrap_or((0, 1));
                                if c2 == b'\n' as u32 || c2 == b'\r' as u32 || c2 == 4 {
                                    break;
                                }
                                fin += l2;
                            }
                        } else {
                            while fin <= n {
                                let (c2, l2) = decode(self.doc, fin).unwrap_or((0, 1));
                                let delim = c2 == b' ' as u32
                                    || c2 == b'\t' as u32
                                    || c2 == b'\r' as u32
                                    || c2 == b'\n' as u32
                                    || c2 == b'>' as u32
                                    || c2 == b'<' as u32
                                    || c2 == b'=' as u32
                                    || c2 == b'/' as u32
                                    || c2 == 4;
                                if delim {
                                    break;
                                }
                                fin += l2;
                            }
                        }
                    } else {
                        while fin <= n {
                            let (c2, l2) = decode(self.doc, fin).unwrap_or((0, 1));
                            if c2 == b'<' as u32 || c2 == 4 {
                                break;
                            }
                            fin += l2;
                        }
                    }
                    cp = 0;
                    len = 0;
                    let _ = (cp, len);
                    if fin > n {
                        fin = n;
                    }
                    let msg = format!("Fragmento léxico inválido {}", py_repr(&self.doc[pos..fin]));
                    self.lex_error(pos as u64, line, col, msg);
                    self.advance(pos, fin, &mut line, &mut col);
                    if fin == pos {
                        break;
                    }
                    pos = fin;
                    continue;
                }
            };
            let lex_end = end.min(n);
            let len = lex_end - pos;
            let (tl, tc) = (line, col);
            if tok == XT_TEXT || tok == XT_STRING {
                self.check_entities(tok, pos, len, line, col);
            }
            self.advance(pos, end, &mut line, &mut col);
            if tok == XT_LT || tok == XT_LT_SLASH {
                tag_mode = true;
            } else if tok == XT_GT || tok == XT_SLASH_GT {
                tag_mode = false;
            }
            if tok != XT_PI && tok != XT_EOF && tok != XT_WS && tok != XT_COMMENT {
                self.token_count += 1;
                self.check_limits(pos as u64, tl, tc);
                self.last_line = tl;
                self.last_col = tc;
                self.step(tok, pos, len, tl, tc);
            }
            pos = end;
        }
    }

    fn finalize(&mut self, out: &mut DpdaResult) -> bool {
        self.run();
        out.bytes_consumed = self.doc.len() as u64;
        out.token_count = self.token_count;
        out.transition_count = self.transition_count;
        out.max_stack = self.max_stack;
        out.states_visited = self.transition_count;
        out.error_line = 1;
        out.error_col = 1;
        write_cstr(&mut out.pointer, "/");
        write_cstr(&mut out.token, "");
        if self.failed {
            out.accepted = 0;
            out.code = self.err_code;
            out.stage = self.err_stage;
            out.weight = self.weight as i32;
            out.error_offset = self.err_offset;
            out.error_line = self.err_line;
            out.error_col = self.err_col;
            write_cstr(&mut out.message, &self.err_message);
            return false;
        }
        if self.lex_failed {
            out.accepted = 0;
            out.code = ERR_LEXICAL;
            out.stage = STAGE_LEXICAL;
            out.weight = 1;
            out.error_offset = self.lex_off;
            out.error_line = self.lex_line;
            out.error_col = self.lex_col;
            write_cstr(
                &mut out.message,
                &format!("Error léxico en payload ({}:{}): {}", self.lex_line, self.lex_col, self.lex_msg),
            );
            return false;
        }
        if !self.dpda_failed {
            let (l, c) = (self.last_line, self.last_col);
            self.step(XT_EOF, self.doc.len(), 0, l, c);
        }
        let accepted_state = self.state == XSD_ACCEPT;
        let ok;
        if self.dpda_failed {
            ok = false;
            out.code = ERR_STRUCTURAL;
            out.stage = STAGE_DPDA;
            write_cstr(
                &mut out.message,
                &format!(
                    "Payload rechazado por el DPDA (violaciones acumuladas = {}). | {}",
                    self.weight, self.smsg
                ),
            );
        } else {
            if !accepted_state {
                self.weight += 1;
                if !self.viol.is_empty() {
                    self.viol.push_str("; ");
                }
                self.viol.push_str("el documento terminó antes de alcanzar el estado de aceptación");
            }
            ok = accepted_state && self.weight == 0;
            out.stage = STAGE_DPDA;
            if ok {
                out.code = 0;
                write_cstr(&mut out.message, "Payload conforme con el esquema (peso tropical = 0).");
            } else {
                out.code = ERR_SCHEMA;
                write_cstr(
                    &mut out.message,
                    &format!(
                        "Payload rechazado por el DPDA (violaciones acumuladas = {}). | {}",
                        self.weight, self.viol
                    ),
                );
            }
        }
        out.accepted = if ok { 1 } else { 0 };
        out.weight = self.weight as i32;
        if self.have_err {
            out.error_offset = self.first_off;
            out.error_line = self.first_line;
            out.error_col = self.first_col;
            write_cstr(&mut out.pointer, &self.first_ptr);
            write_cstr(&mut out.token, &self.first_tok);
        }
        ok
    }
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
    write_cstr(&mut out_ref.pointer, "/");
    write_cstr(&mut out_ref.token, "");
    if data.is_null() && len > 0 {
        write_cstr(&mut out_ref.message, "Puntero de datos nulo");
        out_ref.code = ERR_INTERNAL;
        return ERR_INTERNAL;
    }
    if max_bytes > 0 && len as u64 > max_bytes {
        out_ref.accepted = 0;
        out_ref.code = ERR_SIZE;
        out_ref.stage = STAGE_RESOURCE;
        out_ref.weight = 1;
        write_cstr(&mut out_ref.message, "Tamaño de payload excedido");
        return ERR_SIZE;
    }
    let slice = if len == 0 { &[][..] } else { std::slice::from_raw_parts(data, len) };
    let result = catch_unwind(AssertUnwindSafe(|| {
        let mut v = Validator::new(slice, max_tokens, max_micros);
        let ok = v.finalize(out_ref);
        (ok, out_ref.code)
    }));
    match result {
        Ok((ok, code)) => {
            if ok {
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
            let _ = ERR_RESOURCE;
            ERR_INTERNAL
        }
    }
}
