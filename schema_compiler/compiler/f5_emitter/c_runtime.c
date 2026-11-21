/*
 * Runtime C99 del validador DPDA. Se concatena después de las tablas
 * generadas por compiler/f5_emitter/c_emitter.py.
 *
 * Diseño:
 *  - El contexto vive en BSS estático: no hay malloc/calloc/realloc/free.
 *  - La validación es incremental: el lexer acepta bloques arbitrarios y
 *    conserva únicamente el token en curso.
 *  - La pila, los registros de combinadores y el hashing de uniqueItems
 *    están acotados por constantes de compilación.
 */

typedef struct {
    int32_t return_state;
    uint64_t reg_mask;
    uint32_t reg_count;
    uint8_t is_array_item;
    uint8_t share_comb;
    uint8_t is_tracked_item;
    uint8_t _pad;
    uint32_t array_index;
    uint32_t seg_key_len;
    char seg_key[DPDA_KEY_MAX + 1];
    uint32_t pending_key_len;
    char pending_key[DPDA_KEY_MAX + 1];
    uint16_t present_count;
    uint64_t present[DPDA_MAX_PRESENT];
    uint8_t comb_init[DPDA_COMB_SLOTS];
    uint64_t comb_alive[DPDA_COMB_SLOTS];
    uint64_t branch_masks[DPDA_COMB_SLOTS][8];
    uint16_t seen_count;
    uint8_t has_duplicate;
    uint8_t unique_overflow;
    uint64_t seen[DPDA_UNIQUE_SLOTS];
    struct {
        uint8_t kind;
        uint64_t acc;
        uint64_t count;
        uint64_t pending;
        uint8_t expect_key;
    } hframes[DPDA_HASH_DEPTH];
    uint8_t hsp;
    uint8_t hoverflow;
    uint8_t has_completed;
    uint64_t completed;
} dpda_frame_t;

typedef struct {
    int type;
    uint64_t byte_offset;
    uint32_t line;
    uint32_t col;
    uint32_t raw_len;
    uint32_t dec_len;
    uint8_t raw[DPDA_TOKEN_MAX + 1];
    uint8_t dec[DPDA_TOKEN_MAX + 1];
} dpda_token_t;

typedef struct {
    uint8_t kind; /* 1=objeto, 2=arreglo */
    uint16_t count;
    uint64_t hashes[DPDA_SCOPE_KEYS];
} dpda_scope_t;

typedef struct {
    int state;
    int sp;
    uint64_t weight;
    uint64_t total_bytes;
    uint64_t token_count;
    uint64_t transition_count;
    uint64_t states_visited;
    uint64_t max_stack;
    uint64_t max_bytes;
    uint64_t max_tokens;
    uint64_t max_micros;
    uint64_t start_ns;
    uint64_t last_timeout_check;
    int failed;
    int finished;
    dpda_frame_t stack[DPDA_MAX_STACK];
    dpda_token_t tok;
    dpda_scope_t scopes[DPDA_MAX_SCOPES];
    int scope_sp;
    int prev_type;
    uint64_t prev_string_hash;
    int lstate;
    uint32_t line;
    uint32_t col;
    uint64_t token_start_offset;
    uint32_t token_start_line;
    uint32_t token_start_col;
    uint32_t u_count;
    uint32_t u_value;
    uint32_t high_surrogate;
    uint8_t u_is_low;
    uint8_t expect_low;
    char violations[1024];
    size_t violations_len;
    char tmp_msg[192];
    dpda_result_t res;
} dpda_ctx_t;

static dpda_ctx_t dpda_g_ctx;

static const uint64_t DPDA_FNV_OFFSET = 0xCBF29CE484222325ULL;
static const uint64_t DPDA_FNV_PRIME = 0x100000001B3ULL;
static const uint64_t DPDA_MASK64 = 0xFFFFFFFFFFFFFFFFULL;

static uint64_t dpda_fnv1a(const uint8_t *data, size_t len, uint64_t h) {
    size_t i;
    for (i = 0; i < len; i++) {
        h ^= (uint64_t)data[i];
        h *= DPDA_FNV_PRIME;
    }
    return h;
}

static uint64_t dpda_mix64(uint64_t x) {
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

static uint64_t dpda_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static int dpda_is_ws(uint8_t b) {
    return b == ' ' || b == '\t' || b == '\n' || b == '\r';
}

static int dpda_is_delim(uint8_t b) {
    return dpda_is_ws(b) || b == '{' || b == '}' || b == '[' || b == ']' ||
           b == ':' || b == ',' || b == 0;
}

static int dpda_is_digit(uint8_t b) { return b >= '0' && b <= '9'; }
static int dpda_is_hex(uint8_t b) {
    return dpda_is_digit(b) || (b >= 'a' && b <= 'f') || (b >= 'A' && b <= 'F');
}
static int dpda_hex_val(uint8_t b) {
    if (b >= '0' && b <= '9') return (int)(b - '0');
    if (b >= 'a' && b <= 'f') return (int)(b - 'a' + 10);
    return (int)(b - 'A' + 10);
}

static void dpda_set_error(dpda_ctx_t *ctx, int code, int stage, uint64_t offset,
                           uint32_t line, uint32_t col, const char *msg) {
    if (ctx->failed) return;
    ctx->failed = 1;
    ctx->res.accepted = 0;
    ctx->res.code = code;
    ctx->res.stage = stage;
    ctx->res.error_offset = offset;
    ctx->res.error_line = line;
    ctx->res.error_col = col;
    snprintf(ctx->res.message, sizeof(ctx->res.message), "%s", msg ? msg : "Error");
}

static void dpda_build_pointer(const dpda_ctx_t *ctx, char *out, size_t cap) {
    size_t pos = 0;
    int i;
    if (cap == 0) return;
    out[pos++] = '#';
    out[pos] = '\0';
    for (i = 1; i < ctx->sp && pos + 2 < cap; i++) {
        const dpda_frame_t *f = &ctx->stack[i];
        out[pos++] = '/';
        out[pos] = '\0';
        if (f->is_array_item) {
            int n = snprintf(out + pos, cap - pos, "%u", f->array_index);
            if (n > 0) pos += (size_t)n;
        } else {
            uint32_t j;
            for (j = 0; j < f->seg_key_len && pos + 2 < cap; j++) {
                unsigned char c = (unsigned char)f->seg_key[j];
                if (c == '~') {
                    if (pos + 3 >= cap) break;
                    out[pos++] = '~';
                    out[pos++] = '0';
                } else if (c == '/') {
                    if (pos + 3 >= cap) break;
                    out[pos++] = '~';
                    out[pos++] = '1';
                } else {
                    out[pos++] = (char)c;
                }
            }
        }
    }
    out[pos] = '\0';
}

static void dpda_record_violation(dpda_ctx_t *ctx, const dpda_token_t *tok,
                                  const char *msg) {
    char ptr[DPDA_PTR_MAX];
    int n;
    if (ctx->violations_len >= sizeof(ctx->violations) - 1) return;
    if (ctx->violations_len == 0) {
        ctx->res.error_offset = tok->byte_offset;
        ctx->res.error_line = tok->line;
        ctx->res.error_col = tok->col;
        dpda_build_pointer(ctx, ctx->res.pointer, sizeof(ctx->res.pointer));
        snprintf(ctx->res.token, sizeof(ctx->res.token), "%.*s",
                 (int)(tok->raw_len > 63 ? 63 : tok->raw_len), tok->raw);
    }
    dpda_build_pointer(ctx, ptr, sizeof(ptr));
    n = snprintf(ctx->violations + ctx->violations_len,
                 sizeof(ctx->violations) - ctx->violations_len,
                 "%s[%u:%u en '%s'] %s", ctx->violations_len ? " | " : "",
                 tok->line, tok->col, ptr, msg ? msg : "violación");
    if (n > 0) ctx->violations_len += (size_t)n;
    if (ctx->violations_len >= sizeof(ctx->violations)) {
        ctx->violations_len = sizeof(ctx->violations) - 1;
    }
}

static uint64_t dpda_frame_alive(dpda_frame_t *f, int cid) {
    if (cid < 0 || cid >= DPDA_COMB_SLOTS) return 0;
    if (!f->comb_init[cid]) {
        f->comb_alive[cid] = 0xFFULL;
        f->comb_init[cid] = 1;
    }
    return f->comb_alive[cid];
}

static void dpda_frame_kill(dpda_frame_t *f, int cid, int branch) {
    if (cid < 0 || cid >= DPDA_COMB_SLOTS || branch < 0 || branch >= 64) return;
    f->comb_alive[cid] = dpda_frame_alive(f, cid) & ~(1ULL << branch);
}

static int dpda_popcount64(uint64_t v) {
    int n = 0;
    while (v) { n += (int)(v & 1ULL); v >>= 1; }
    return n;
}

static int dpda_utf8_valid(const uint8_t *s, uint32_t len, uint32_t *codepoints) {
    uint32_t i = 0;
    uint32_t count = 0;
    while (i < len) {
        uint8_t b = s[i];
        uint32_t need, cp;
        if (b < 0x80) {
            i++;
            count++;
            continue;
        }
        if (b >= 0xC2 && b <= 0xDF) { need = 1; cp = b & 0x1F; }
        else if (b >= 0xE0 && b <= 0xEF) { need = 2; cp = b & 0x0F; }
        else if (b >= 0xF0 && b <= 0xF4) { need = 3; cp = b & 0x07; }
        else return 0;
        if (i + need >= len) return 0;
        {
            uint32_t k;
            for (k = 1; k <= need; k++) {
                uint8_t c = s[i + k];
                if ((c & 0xC0) != 0x80) return 0;
                cp = (cp << 6) | (c & 0x3F);
            }
        }
        if (need == 2 && (cp < 0x800 || (cp >= 0xD800 && cp <= 0xDFFF))) return 0;
        if (need == 3 && (cp < 0x10000 || cp > 0x10FFFF)) return 0;
        i += need + 1;
        count++;
    }
    if (codepoints) *codepoints = count;
    return 1;
}

static uint32_t dpda_utf8_count(const uint8_t *s, uint32_t len) {
    uint32_t cp = 0;
    if (!dpda_utf8_valid(s, len, &cp)) return 0;
    return cp;
}

static uint32_t dpda_utf8_encode(uint32_t cp, uint8_t *out) {
    if (cp <= 0x7F) { out[0] = (uint8_t)cp; return 1; }
    if (cp <= 0x7FF) {
        out[0] = (uint8_t)(0xC0 | (cp >> 6));
        out[1] = (uint8_t)(0x80 | (cp & 0x3F));
        return 2;
    }
    if (cp <= 0xFFFF) {
        out[0] = (uint8_t)(0xE0 | (cp >> 12));
        out[1] = (uint8_t)(0x80 | ((cp >> 6) & 0x3F));
        out[2] = (uint8_t)(0x80 | (cp & 0x3F));
        return 3;
    }
    out[0] = (uint8_t)(0xF0 | (cp >> 18));
    out[1] = (uint8_t)(0x80 | ((cp >> 12) & 0x3F));
    out[2] = (uint8_t)(0x80 | ((cp >> 6) & 0x3F));
    out[3] = (uint8_t)(0x80 | (cp & 0x3F));
    return 4;
}

/* Normaliza un número JSON a la representación usada por Python Decimal. */
static uint32_t dpda_canonical_number(const uint8_t *raw, uint32_t len,
                                      char *out, uint32_t cap) {
    uint32_t i = 0;
    int neg = 0;
    char digits[DPDA_TOKEN_MAX + 1];
    uint32_t nd = 0;
    long exp10 = 0;
    long frac_len = 0;
    int seen_dot = 0;
    uint32_t start;
    if (cap == 0) return 0;
    if (i < len && raw[i] == '-') { neg = 1; i++; }
    start = i;
    while (i < len && dpda_is_digit(raw[i])) i++;
    if (i == start) { if (len < cap) { memcpy(out, raw, len); out[len] = 0; return len; } return 0; }
    for (; start < i; start++) {
        if (nd == 0 && raw[start] == '0') continue;
        if (nd < sizeof(digits) - 1) digits[nd++] = (char)raw[start];
    }
    if (i < len && raw[i] == '.') {
        i++;
        seen_dot = 1;
        while (i < len && dpda_is_digit(raw[i])) {
            if (nd < sizeof(digits) - 1) digits[nd++] = (char)raw[i];
            frac_len++;
            i++;
        }
    }
    (void)seen_dot;
    if (i < len && (raw[i] == 'e' || raw[i] == 'E')) {
        int esign = 1;
        long ev = 0;
        i++;
        if (i < len && (raw[i] == '+' || raw[i] == '-')) {
            if (raw[i] == '-') esign = -1;
            i++;
        }
        while (i < len && dpda_is_digit(raw[i])) {
            if (ev < 1000000) ev = ev * 10 + (raw[i] - '0');
            i++;
        }
        exp10 = esign * ev;
    }
    exp10 -= frac_len;
    if (nd == 0) { out[0] = '0'; out[1] = 0; return 1; }
    while (nd > 1 && digits[nd - 1] == '0') { nd--; exp10++; }
    {
        uint32_t pos = 0;
        uint32_t j;
        if (neg) {
            if (pos + 1 >= cap) return 0;
            out[pos++] = '-';
        }
        if (exp10 >= 0) {
            if ((long)nd + exp10 >= (long)cap - (long)pos - 1) return 0;
            for (j = 0; j < nd; j++) out[pos++] = digits[j];
            for (j = 0; j < (uint32_t)exp10; j++) out[pos++] = '0';
        } else {
            long point = (long)nd + exp10;
            if (point > 0) {
                if ((uint32_t)point + 2 >= cap) return 0;
                for (j = 0; j < (uint32_t)point; j++) out[pos++] = digits[j];
                out[pos++] = '.';
                for (j = (uint32_t)point; j < nd; j++) out[pos++] = digits[j];
            } else {
                long zeros = -point;
                if ((uint32_t)zeros + nd + 3 >= cap) return 0;
                out[pos++] = '0';
                out[pos++] = '.';
                for (j = 0; j < (uint32_t)zeros; j++) out[pos++] = '0';
                for (j = 0; j < nd; j++) out[pos++] = digits[j];
            }
        }
        out[pos] = 0;
        return pos;
    }
}

static uint64_t dpda_hash_scalar(int type, const dpda_token_t *tok) {
    uint64_t seed;
    if (type == DPDA_T_NULL) return dpda_mix64(dpda_fnv1a((const uint8_t *)"N", 1, DPDA_FNV_OFFSET));
    if (type == DPDA_T_FALSE) return dpda_mix64(dpda_fnv1a((const uint8_t *)"F", 1, DPDA_FNV_OFFSET));
    if (type == DPDA_T_TRUE) return dpda_mix64(dpda_fnv1a((const uint8_t *)"T", 1, DPDA_FNV_OFFSET));
    if (type == DPDA_T_NUMBER) {
        char canon[DPDA_TOKEN_MAX + 1];
        uint32_t n = dpda_canonical_number(tok->raw, tok->raw_len, canon, sizeof(canon));
        seed = dpda_fnv1a((const uint8_t *)"#", 1, DPDA_FNV_OFFSET);
        return dpda_mix64(dpda_fnv1a((const uint8_t *)canon, n, seed));
    }
    if (type == DPDA_T_STRING) {
        seed = dpda_fnv1a((const uint8_t *)"S", 1, DPDA_FNV_OFFSET);
        return dpda_mix64(dpda_fnv1a(tok->dec, tok->dec_len, seed));
    }
    return 0;
}

static void dpda_hash_emit(dpda_frame_t *f, uint64_t vh) {
    if (f->hsp == 0) {
        f->completed = vh;
        f->has_completed = 1;
        return;
    }
    {
        uint8_t idx = (uint8_t)(f->hsp - 1);
        if (f->hframes[idx].kind == 1) {
            uint64_t pair_h = dpda_mix64(f->hframes[idx].pending ^ dpda_mix64(vh));
            f->hframes[idx].acc += pair_h;
            f->hframes[idx].count++;
            f->hframes[idx].expect_key = 1;
        } else {
            uint64_t b[8];
            uint64_t h = f->hframes[idx].acc;
            int k;
            for (k = 0; k < 8; k++) { b[k] = (uint8_t)(h >> (k * 8)); }
            h = dpda_fnv1a((const uint8_t *)b, 8, DPDA_FNV_OFFSET);
            f->hframes[idx].acc = dpda_mix64(h ^ vh);
            f->hframes[idx].count++;
        }
    }
}

static void dpda_hash_feed(dpda_frame_t *f, int type, const dpda_token_t *tok) {
    if (!f->is_tracked_item) return;
    if (f->hoverflow) return;
    if (type == DPDA_T_LBRACE) {
        if (f->hsp >= DPDA_HASH_DEPTH) { f->hoverflow = 1; return; }
        f->hframes[f->hsp].kind = 1;
        f->hframes[f->hsp].acc = 0;
        f->hframes[f->hsp].count = 0;
        f->hframes[f->hsp].pending = 0;
        f->hframes[f->hsp].expect_key = 1;
        f->hsp++;
        return;
    }
    if (type == DPDA_T_LBRACKET) {
        if (f->hsp >= DPDA_HASH_DEPTH) { f->hoverflow = 1; return; }
        f->hframes[f->hsp].kind = 2;
        f->hframes[f->hsp].acc = dpda_fnv1a((const uint8_t *)"[", 1, DPDA_FNV_OFFSET);
        f->hframes[f->hsp].count = 0;
        f->hframes[f->hsp].pending = 0;
        f->hframes[f->hsp].expect_key = 0;
        f->hsp++;
        return;
    }
    if (type == DPDA_T_RBRACE) {
        uint64_t acc, cnt;
        if (f->hsp == 0) return;
        f->hsp--;
        acc = f->hframes[f->hsp].acc;
        cnt = f->hframes[f->hsp].count;
        dpda_hash_emit(f, dpda_mix64(dpda_fnv1a((const uint8_t *)"{", 1, DPDA_FNV_OFFSET) ^ acc ^ (cnt * 0x9E3779B97F4A7C15ULL)));
        return;
    }
    if (type == DPDA_T_RBRACKET) {
        uint64_t acc, cnt;
        if (f->hsp == 0) return;
        f->hsp--;
        acc = f->hframes[f->hsp].acc;
        cnt = f->hframes[f->hsp].count;
        dpda_hash_emit(f, dpda_mix64(acc ^ (cnt * 0x517CC1B727220A95ULL)));
        return;
    }
    if (type == DPDA_T_COLON || type == DPDA_T_COMMA) return;
    if (f->hsp > 0 && f->hframes[f->hsp - 1].kind == 1 && f->hframes[f->hsp - 1].expect_key) {
        f->hframes[f->hsp - 1].pending = dpda_hash_scalar(DPDA_T_STRING, tok);
        f->hframes[f->hsp - 1].expect_key = 0;
        return;
    }
    dpda_hash_emit(f, dpda_hash_scalar(type, tok));
}

static int dpda_scalar_eq(int scalar_id, const dpda_token_t *tok) {
    const dpda_scalar_t *sc;
    if (scalar_id < 0 || scalar_id >= DPDA_NUM_SCALARS) return 0;
    sc = &dpda_scalars[scalar_id];
    if (sc->kind == DPDA_SCALAR_NULL) return tok->type == DPDA_T_NULL;
    if (sc->kind == DPDA_SCALAR_BOOL) {
        return sc->int_val ? (tok->type == DPDA_T_TRUE) : (tok->type == DPDA_T_FALSE);
    }
    if (sc->kind == DPDA_SCALAR_INT) {
        char *end = NULL;
        long long v;
        if (tok->type != DPDA_T_NUMBER) return 0;
        if (memchr(tok->raw, '.', tok->raw_len) || memchr(tok->raw, 'e', tok->raw_len) || memchr(tok->raw, 'E', tok->raw_len)) return 0;
        v = strtoll((const char *)tok->raw, &end, 10);
        if (end == (char *)tok->raw + tok->raw_len) return v == sc->int_val;
        return 0;
    }
    if (sc->kind == DPDA_SCALAR_FLOAT) {
        char *end = NULL;
        double v;
        if (tok->type != DPDA_T_NUMBER) return 0;
        v = strtod((const char *)tok->raw, &end);
        if (end != (char *)tok->raw + tok->raw_len) return 0;
        return v == sc->float_val;
    }
    if (sc->kind == DPDA_SCALAR_STRING) {
        const char *s;
        uint32_t slen;
        if (tok->type != DPDA_T_STRING || sc->str_id < 0 || sc->str_id >= DPDA_NUM_STRINGS) return 0;
        s = dpda_strings[sc->str_id];
        slen = dpda_string_lens[sc->str_id];
        return slen == tok->dec_len && memcmp(s, tok->dec, slen) == 0;
    }
    return 0;
}

static int dpda_mult_of(const dpda_token_t *tok, const dpda_mult_of_t *m) {
    uint8_t digits[DPDA_TOKEN_MAX + 1];
    uint32_t nd = 0;
    uint32_t i = 0;
    int neg = 0;
    long exp10 = 0;
    long frac = 0;
    uint64_t rem = 0;
    uint64_t mod;
    uint64_t base;
    if (tok->type != DPDA_T_NUMBER) return 0;
    if (i < tok->raw_len && tok->raw[i] == '-') { neg = 1; i++; }
    while (i < tok->raw_len && dpda_is_digit(tok->raw[i])) {
        if (!(nd == 0 && tok->raw[i] == '0')) digits[nd++] = (uint8_t)(tok->raw[i] - '0');
        i++;
    }
    if (i < tok->raw_len && tok->raw[i] == '.') {
        i++;
        while (i < tok->raw_len && dpda_is_digit(tok->raw[i])) {
            digits[nd++] = (uint8_t)(tok->raw[i] - '0');
            frac++;
            i++;
        }
    }
    if (i < tok->raw_len && (tok->raw[i] == 'e' || tok->raw[i] == 'E')) {
        int esign = 1;
        long ev = 0;
        i++;
        if (i < tok->raw_len && (tok->raw[i] == '+' || tok->raw[i] == '-')) {
            if (tok->raw[i] == '-') esign = -1;
            i++;
        }
        while (i < tok->raw_len && dpda_is_digit(tok->raw[i])) {
            if (ev < 100000) ev = ev * 10 + (tok->raw[i] - '0');
            i++;
        }
        exp10 = esign * ev;
    }
    (void)neg;
    exp10 -= frac;
    mod = (uint64_t)(m->mantissa < 0 ? -m->mantissa : m->mantissa);
    if (mod == 0) return 0;
    {
        long shift = exp10 + m->scale;
        uint32_t k;
        for (k = 0; k < nd; k++) rem = (rem * 10ULL + digits[k]) % mod;
        base = 10ULL % mod;
        if (shift >= 0) {
            long s;
            for (s = 0; s < shift; s++) rem = (rem * base) % mod;
            return rem == 0;
        } else {
            uint64_t denom = mod;
            long s;
            for (s = 0; s < -shift && denom <= (uint64_t)1 << 62; s++) denom *= 10ULL;
            if (s < -shift) {
                double dv = strtod((const char *)tok->raw, NULL);
                double mv = (double)m->mantissa * pow(10.0, -(double)m->scale);
                double q = dv / mv;
                return fabs(q - floor(q + 0.5)) < 1e-9;
            }
            rem = 0;
            for (k = 0; k < nd; k++) {
                uint64_t r;
                if (rem > (DPDA_MASK64 - digits[k]) / 10ULL) return 0;
                r = (rem * 10ULL + digits[k]) % denom;
                rem = r;
            }
            return rem == 0;
        }
    }
}

static int dpda_dfa_match(const dpda_dfa_t *dfa, const uint8_t *s, uint32_t len) {
    uint32_t state = dfa->initial_state;
    uint32_t i = 0;
    while (i < len) {
        uint32_t cp;
        uint8_t b = s[i];
        uint32_t cls;
        if (b < 0x80) { cp = b; i++; }
        else {
            uint32_t need, k;
            if (b >= 0xC2 && b <= 0xDF) { need = 1; cp = b & 0x1F; }
            else if (b >= 0xE0 && b <= 0xEF) { need = 2; cp = b & 0x0F; }
            else if (b >= 0xF0 && b <= 0xF4) { need = 3; cp = b & 0x07; }
            else return 0;
            if (i + need >= len) return 0;
            for (k = 1; k <= need; k++) {
                uint8_t c = s[i + k];
                if ((c & 0xC0) != 0x80) return 0;
                cp = (cp << 6) | (c & 0x3F);
            }
            i += need + 1;
        }
        if (cp < 128) cls = dfa->ascii_to_class[cp];
        else {
            uint16_t lo = 0, hi = dfa->extra_len;
            cls = dfa->unicode_class;
            while (lo < hi) {
                uint16_t mid = (uint16_t)(lo + (hi - lo) / 2);
                if (dfa->extra_codes[mid] == cp) { cls = dfa->extra_classes[mid]; break; }
                if (dfa->extra_codes[mid] < cp) lo = (uint16_t)(mid + 1); else hi = mid;
            }
        }
        if (cls >= dfa->num_classes) return 0;
        state = dfa->transitions[state * dfa->num_classes + cls];
        if (state == 0xFFFF) return 0;
    }
    return (dfa->accept_mask[state >> 6] >> (state & 63)) & 1ULL;
}

static int dpda_present_has(dpda_frame_t *f, uint64_t h) {
    uint16_t i;
    for (i = 0; i < f->present_count; i++) if (f->present[i] == h) return 1;
    return 0;
}

static int dpda_present_add(dpda_frame_t *f, uint64_t h) {
    if (dpda_present_has(f, h)) return 1;
    if (f->present_count >= DPDA_MAX_PRESENT) return 0;
    f->present[f->present_count++] = h;
    return 1;
}

static int dpda_eval_pred(dpda_ctx_t *ctx, const dpda_pred_t *p, const dpda_token_t *tok,
                          dpda_frame_t *top) {
    ctx->tmp_msg[0] = '\0';
    switch (p->opcode) {
        case DPDA_OP_TYPE_INTEGER:
            if (p->operand_a == 1) {
                if (tok->type != DPDA_T_NUMBER ||
                    memchr(tok->raw, '.', tok->raw_len) ||
                    memchr(tok->raw, 'e', tok->raw_len) ||
                    memchr(tok->raw, 'E', tok->raw_len)) {
                    snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "se esperaba 'integer', recibido '%.*s'", (int)tok->raw_len, tok->raw);
                    return 1;
                }
            }
            return 0;
        case DPDA_OP_CONST:
            if (!dpda_scalar_eq((int)p->operand_a, tok)) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "valor distinto a const");
                return 1;
            }
            return 0;
        case DPDA_OP_ENUM: {
            uint32_t i;
            for (i = 0; i < p->operand_b; i++) {
                if (dpda_scalar_eq((int)(p->operand_a + i), tok)) return 0;
            }
            snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "valor no pertenece a enum");
            return 1;
        }
        case DPDA_OP_MIN:
        case DPDA_OP_MAX:
        case DPDA_OP_EX_MIN:
        case DPDA_OP_EX_MAX: {
            double v = strtod((const char *)tok->raw, NULL);
            double lim = dpda_floats[p->operand_a];
            int ok = 1;
            if (p->opcode == DPDA_OP_MIN) ok = v >= lim;
            else if (p->opcode == DPDA_OP_MAX) ok = v <= lim;
            else if (p->opcode == DPDA_OP_EX_MIN) ok = v > lim;
            else ok = v < lim;
            if (!ok) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "número fuera de rango (%.*s)", (int)tok->raw_len, tok->raw);
                return 1;
            }
            return 0;
        }
        case DPDA_OP_MULT_OF:
            if (!dpda_mult_of(tok, &dpda_mult_of_pool[p->operand_a])) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "número no es múltiplo exacto");
                return 1;
            }
            return 0;
        case DPDA_OP_MIN_LEN:
        case DPDA_OP_MAX_LEN: {
            uint32_t n = dpda_utf8_count(tok->dec, tok->dec_len);
            int ok = (p->opcode == DPDA_OP_MIN_LEN) ? (n >= p->operand_a) : (n <= p->operand_a);
            if (!ok) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "longitud de cadena %u fuera de límite", n);
                return 1;
            }
            return 0;
        }
        case DPDA_OP_PATTERN:
            if (p->operand_a >= DPDA_NUM_DFAS || !dpda_dfa_match(&dpda_dfas[p->operand_a], tok->dec, tok->dec_len)) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "no cumple patrón");
                return 1;
            }
            return 0;
        case DPDA_OP_REQ_MASK: {
            const dpda_req_mask_t *rm;
            uint64_t mask;
            if (top == NULL) { snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "marco de pila ausente"); return 1; }
            if (p->operand_a >= DPDA_NUM_REQ_MASKS) return 1;
            rm = &dpda_req_masks[p->operand_a];
            if (p->comb_id >= 0 && p->comb_id < DPDA_COMB_SLOTS && p->branch_idx >= 0 && p->branch_idx < 8) {
                mask = top->branch_masks[p->comb_id][p->branch_idx];
            } else {
                mask = top->reg_mask;
            }
            if ((mask & rm->target_mask) != rm->target_mask) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "faltan propiedades obligatorias");
                return 1;
            }
            return 0;
        }
        case DPDA_OP_MIN_PROPS:
        case DPDA_OP_MAX_PROPS:
            if (top == NULL) return 1;
            if ((p->opcode == DPDA_OP_MIN_PROPS && top->present_count < p->operand_a) ||
                (p->opcode == DPDA_OP_MAX_PROPS && top->present_count > p->operand_a)) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "número de propiedades fuera de límite");
                return 1;
            }
            return 0;
        case DPDA_OP_DEPENDENT_REQ: {
            uint32_t r;
            if (top == NULL) return 1;
            for (r = 0; r < p->operand_b; r++) {
                const dpda_dep_rule_t *rule = &dpda_dep_rules[p->operand_a + r];
                uint64_t th = dpda_string_hashes[rule->trigger_key_id];
                if (dpda_present_has(top, th)) {
                    uint16_t j;
                    for (j = 0; j < rule->req_keys_len; j++) {
                        uint32_t sid = dpda_dep_targets[rule->req_keys_offset + j];
                        if (!dpda_present_has(top, dpda_string_hashes[sid])) {
                            snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "falta propiedad dependiente");
                            return 1;
                        }
                    }
                }
            }
            return 0;
        }
        case DPDA_OP_MIN_ITEMS:
        case DPDA_OP_MAX_ITEMS:
            if (top == NULL) return 1;
            if ((p->opcode == DPDA_OP_MIN_ITEMS && top->reg_count < p->operand_a) ||
                (p->opcode == DPDA_OP_MAX_ITEMS && top->reg_count > p->operand_a)) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "número de elementos fuera de límite");
                return 1;
            }
            return 0;
        case DPDA_OP_UNIQUE_ITEMS:
            if (top == NULL) return 1;
            if (top->unique_overflow) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "uniqueItems excede el límite de %u elementos", DPDA_UNIQUE_SLOTS);
                return 1;
            }
            if (top->has_duplicate) {
                snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "elemento duplicado en uniqueItems");
                return 1;
            }
            return 0;
        case DPDA_OP_COMB_ALL_OF:
        case DPDA_OP_COMB_ANY_OF:
        case DPDA_OP_COMB_ONE_OF:
        case DPDA_OP_COMB_NOT: {
            uint64_t full, alive;
            int k = (int)p->operand_a;
            int alive_count;
            int ok = 0;
            if (top == NULL) return 1;
            full = (k >= 64) ? DPDA_MASK64 : ((1ULL << k) - 1ULL);
            alive = (dpda_frame_alive(top, p->comb_id) & ~(uint64_t)p->operand_b) & full;
            alive_count = dpda_popcount64(alive);
            if (p->opcode == DPDA_OP_COMB_ALL_OF) ok = (alive == full);
            else if (p->opcode == DPDA_OP_COMB_ANY_OF) ok = (alive != 0);
            else if (p->opcode == DPDA_OP_COMB_ONE_OF) ok = (alive != 0 && (alive & (alive - 1)) == 0);
            else ok = (alive == 0);
            if (ok) return 0;
            if (p->parent_comb_id >= 0) {
                dpda_frame_kill(top, p->parent_comb_id, p->parent_branch_idx);
                return 0;
            }
            if (p->comb_id >= 0 && p->branch_idx >= 0) {
                dpda_frame_kill(top, p->comb_id, p->branch_idx);
                return 0;
            }
            if (p->opcode == DPDA_OP_COMB_ALL_OF) snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "violación de allOf: %d/%d ramas", alive_count, k);
            else if (p->opcode == DPDA_OP_COMB_ANY_OF) snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "violación de anyOf: 0/%d ramas", k);
            else if (p->opcode == DPDA_OP_COMB_ONE_OF) snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "violación de oneOf: %d/%d ramas", alive_count, k);
            else snprintf(ctx->tmp_msg, sizeof(ctx->tmp_msg), "violación de 'not'");
            return 1;
        }
        default:
            return 0;
    }
}

static void dpda_step(dpda_ctx_t *ctx, dpda_token_t *tok) {
    int guard = 0;
    if (ctx->failed) return;
    while (guard++ < 128) {
        uint32_t off, len, i;
        const dpda_trans_t *chosen = NULL;
        dpda_frame_t *top;
        int j;
        if (ctx->state < 0 || ctx->state >= DPDA_NUM_STATES) {
            dpda_set_error(ctx, DPDA_ERR_INTERNAL, DPDA_STAGE_DPDA, tok->byte_offset, tok->line, tok->col, "Estado DPDA fuera de rango");
            return;
        }
        off = dpda_state_trans_offset[ctx->state];
        len = dpda_state_trans_len[ctx->state];
        for (i = 0; i < len; i++) {
            const dpda_trans_t *t = &dpda_transitions[off + i];
            if (t->token != (uint8_t)tok->type) continue;
            if (t->key_str_id >= 0) {
                if (tok->type != DPDA_T_STRING) continue;
                if ((uint32_t)t->key_str_id < DPDA_NUM_STRINGS) {
                    uint32_t sl = dpda_string_lens[t->key_str_id];
                    if (sl == tok->dec_len && memcmp(dpda_strings[t->key_str_id], tok->dec, sl) == 0) {
                        chosen = t;
                        break;
                    }
                }
                continue;
            }
            chosen = t;
            break;
        }
        if (chosen == NULL) {
            ctx->weight += 1;
            ctx->res.accepted = 0;
            ctx->res.code = DPDA_ERR_STRUCTURAL;
            ctx->res.stage = DPDA_STAGE_DPDA;
            ctx->res.error_offset = tok->byte_offset;
            ctx->res.error_line = tok->line;
            ctx->res.error_col = tok->col;
            dpda_build_pointer(ctx, ctx->res.pointer, sizeof(ctx->res.pointer));
            snprintf(ctx->res.message, sizeof(ctx->res.message),
                     "Error estructural en %u:%u: token inesperado %d ('%.*s')",
                     tok->line, tok->col, tok->type, (int)(tok->raw_len > 40 ? 40 : tok->raw_len), tok->raw);
            ctx->failed = 1;
            return;
        }
        top = (ctx->sp > 0) ? &ctx->stack[ctx->sp - 1] : NULL;
        if (chosen->base_weight > 0) {
            ctx->weight += chosen->base_weight;
            dpda_record_violation(ctx, tok, "propiedad adicional no permitida o esquema false");
        }
        if (top != NULL && chosen->kill_len > 0) {
            for (j = 0; j < (int)chosen->kill_len; j++) {
                const dpda_kill_t *k = &dpda_kill_entries[chosen->kill_offset + j];
                if (k->comb_id >= 0 && k->comb_id < DPDA_COMB_SLOTS) {
                    dpda_frame_alive(top, k->comb_id);
                    top->comb_alive[k->comb_id] &= ~k->kill_mask;
                }
            }
        }
        for (j = 0; j < (int)chosen->pred_len; j++) {
            const dpda_pred_t *p = &dpda_predicates[chosen->pred_offset + j];
            if (dpda_eval_pred(ctx, p, tok, top)) {
                if (top != NULL && p->comb_id >= 0 && p->branch_idx >= 0) {
                    dpda_frame_kill(top, p->comb_id, p->branch_idx);
                } else {
                    ctx->weight += p->violation_weight ? p->violation_weight : 1;
                    dpda_record_violation(ctx, tok, ctx->tmp_msg);
                }
            }
        }
        if (chosen->consume) {
            int s;
            for (s = 0; s < ctx->sp; s++) dpda_hash_feed(&ctx->stack[s], tok->type, tok);
        }
        if (top != NULL && tok->type == DPDA_T_STRING &&
            chosen->stack_op != DPDA_STACK_POP &&
            chosen->stack_op != DPDA_STACK_PUSH &&
            chosen->stack_op != DPDA_STACK_INC_AND_PUSH &&
            (chosen->stack_op == DPDA_STACK_UPDATE_MASK ||
             chosen->stack_op == DPDA_STACK_RECORD_KEY ||
             (chosen->dst >= 0 && (dpda_state_flags[chosen->dst] & 1)))) {
            uint32_t n = tok->dec_len;
            if (n > DPDA_KEY_MAX) n = DPDA_KEY_MAX;
            memcpy(top->pending_key, tok->dec, n);
            top->pending_key_len = n;
        }
        ctx->transition_count++;
        if (chosen->stack_op == DPDA_STACK_UPDATE_MASK || chosen->stack_op == DPDA_STACK_RECORD_KEY) {
            if (top == NULL) {
                dpda_set_error(ctx, DPDA_ERR_INTERNAL, DPDA_STAGE_DPDA, tok->byte_offset, tok->line, tok->col, "Pila vacía en UPDATE_MASK");
                return;
            }
            if (tok->type == DPDA_T_STRING) {
                uint64_t h = dpda_fnv1a(tok->dec, tok->dec_len, DPDA_FNV_OFFSET);
                if (!dpda_present_add(top, h)) {
                    dpda_set_error(ctx, DPDA_ERR_RESOURCE, DPDA_STAGE_RESOURCE, tok->byte_offset, tok->line, tok->col, "Demasiadas claves en un objeto (límite 64)");
                    return;
                }
            }
            if (chosen->stack_op == DPDA_STACK_UPDATE_MASK) {
                if (chosen->mask_mode == 2) {
                    for (j = 0; j < (int)chosen->mask_len; j++) {
                        const dpda_branch_update_t *u = &dpda_branch_updates[chosen->mask_offset + j];
                        if (u->comb_id >= 0 && u->comb_id < DPDA_COMB_SLOTS && u->branch_idx >= 0 && u->branch_idx < 8) {
                            top->branch_masks[u->comb_id][u->branch_idx] |= u->bit_mask;
                        }
                    }
                } else {
                    top->reg_mask |= chosen->mask_val;
                }
            }
            ctx->state = chosen->dst;
        } else if (chosen->stack_op == DPDA_STACK_PUSH) {
            dpda_frame_t *child;
            int intra;
            if (ctx->sp >= DPDA_MAX_STACK) {
                dpda_set_error(ctx, DPDA_ERR_STACK_OVERFLOW, DPDA_STAGE_RESOURCE, tok->byte_offset, tok->line, tok->col, "Desbordamiento de pila DPDA");
                return;
            }
            intra = (dpda_state_flags[chosen->src] & 2) && (chosen->dst >= 0 && (dpda_state_flags[chosen->dst] & 2));
            child = &ctx->stack[ctx->sp++];
            memset(child, 0, sizeof(*child));
            child->return_state = (int32_t)chosen->stack_arg;
            child->share_comb = (uint8_t)(intra ? 1 : 0);
            if (intra && top != NULL) {
                memcpy(child->comb_init, top->comb_init, sizeof(child->comb_init));
                memcpy(child->comb_alive, top->comb_alive, sizeof(child->comb_alive));
            }
            if (top != NULL && top->pending_key_len > 0) {
                memcpy(child->seg_key, top->pending_key, top->pending_key_len);
                child->seg_key_len = top->pending_key_len;
                top->pending_key_len = 0;
            }
            ctx->state = chosen->dst;
        } else if (chosen->stack_op == DPDA_STACK_INC_AND_PUSH) {
            dpda_frame_t *child;
            int intra;
            uint32_t item_idx;
            if (top == NULL) {
                dpda_set_error(ctx, DPDA_ERR_INTERNAL, DPDA_STAGE_DPDA, tok->byte_offset, tok->line, tok->col, "Pila vacía en INC_AND_PUSH");
                return;
            }
            if (ctx->sp >= DPDA_MAX_STACK) {
                dpda_set_error(ctx, DPDA_ERR_STACK_OVERFLOW, DPDA_STAGE_RESOURCE, tok->byte_offset, tok->line, tok->col, "Desbordamiento de pila DPDA");
                return;
            }
            item_idx = top->reg_count++;
            intra = (dpda_state_flags[chosen->src] & 2) && (chosen->dst >= 0 && (dpda_state_flags[chosen->dst] & 2));
            child = &ctx->stack[ctx->sp++];
            memset(child, 0, sizeof(*child));
            child->return_state = (int32_t)chosen->stack_arg;
            child->is_array_item = 1;
            child->array_index = item_idx;
            child->share_comb = (uint8_t)(intra ? 1 : 0);
            child->is_tracked_item = chosen->track_unique;
            if (intra) {
                memcpy(child->comb_init, top->comb_init, sizeof(child->comb_init));
                memcpy(child->comb_alive, top->comb_alive, sizeof(child->comb_alive));
            }
            ctx->state = chosen->dst;
        } else if (chosen->stack_op == DPDA_STACK_POP) {
            dpda_frame_t *popped;
            if (ctx->sp <= 0) {
                dpda_set_error(ctx, DPDA_ERR_INTERNAL, DPDA_STAGE_DPDA, tok->byte_offset, tok->line, tok->col, "POP con pila vacía");
                return;
            }
            popped = &ctx->stack[ctx->sp - 1];
            if (ctx->sp > 1) {
                dpda_frame_t *parent = &ctx->stack[ctx->sp - 2];
                if (popped->share_comb) {
                    int cid;
                    for (cid = 0; cid < DPDA_COMB_SLOTS; cid++) {
                        if (popped->comb_init[cid] && parent->comb_init[cid]) {
                            parent->comb_alive[cid] &= popped->comb_alive[cid];
                        }
                    }
                }
                if (popped->is_tracked_item && popped->has_completed) {
                    uint64_t h = popped->completed;
                    uint16_t k;
                    int dup = 0;
                    for (k = 0; k < parent->seen_count; k++) {
                        if (parent->seen[k] == h) { dup = 1; break; }
                    }
                    if (dup) parent->has_duplicate = 1;
                    else if (parent->seen_count >= DPDA_UNIQUE_SLOTS) parent->unique_overflow = 1;
                    else parent->seen[parent->seen_count++] = h;
                }
            }
            ctx->state = popped->return_state;
            ctx->sp--;
        } else {
            ctx->state = chosen->dst;
        }
        if (ctx->state >= 0) ctx->states_visited++;
        if (chosen->consume) break;
    }
}

static void dpda_reset(dpda_ctx_t *ctx, uint64_t max_bytes, uint64_t max_tokens,
                       uint64_t max_micros) {
    memset(ctx, 0, sizeof(*ctx));
    ctx->state = DPDA_INITIAL_STATE;
    ctx->sp = 1;
    ctx->stack[0].return_state = DPDA_ACCEPT_STATE;
    ctx->max_bytes = max_bytes;
    ctx->max_tokens = max_tokens;
    ctx->max_micros = max_micros;
    ctx->start_ns = dpda_now_ns();
    ctx->last_timeout_check = ctx->start_ns;
    ctx->line = 1;
    ctx->col = 1;
    ctx->lstate = 0;
    ctx->prev_type = -1;
    ctx->scope_sp = 0;
    ctx->res.accepted = 0;
    ctx->res.code = DPDA_OK;
    ctx->res.stage = DPDA_STAGE_DPDA;
    ctx->res.weight = 0;
    ctx->res.bytes_consumed = 0;
    ctx->res.token_count = 0;
    ctx->res.transition_count = 0;
    ctx->res.max_stack = 1;
    ctx->res.states_visited = 0;
    ctx->res.error_offset = 0;
    ctx->res.error_line = 1;
    ctx->res.error_col = 1;
    ctx->res.message[0] = '\0';
    ctx->res.pointer[0] = '\0';
    ctx->res.token[0] = '\0';
}

static void dpda_sync_result(dpda_ctx_t *ctx) {
    ctx->res.weight = (int32_t)ctx->weight;
    ctx->res.bytes_consumed = ctx->total_bytes;
    ctx->res.token_count = ctx->token_count;
    ctx->res.transition_count = ctx->transition_count;
    ctx->res.max_stack = ctx->max_stack;
    ctx->res.states_visited = ctx->states_visited;
}

static int dpda_token_append(uint8_t *buf, uint32_t *len, uint8_t b) {
    if (*len >= DPDA_TOKEN_MAX) return 0;
    buf[(*len)++] = b;
    buf[*len] = 0;
    return 1;
}

static void dpda_emit_token(dpda_ctx_t *ctx, int type, uint64_t start_off,
                            uint32_t start_line, uint32_t start_col) {
    ctx->tok.type = type;
    ctx->tok.byte_offset = start_off;
    ctx->tok.line = start_line;
    ctx->tok.col = start_col;
    ctx->token_count++;
    if (ctx->max_tokens > 0 && ctx->token_count > ctx->max_tokens) {
        dpda_set_error(ctx, DPDA_ERR_TOKEN_LIMIT, DPDA_STAGE_RESOURCE, start_off, start_line, start_col, "Límite de tokens excedido");
        return;
    }
    if (type == DPDA_T_STRING) ctx->prev_string_hash = dpda_fnv1a(ctx->tok.dec, ctx->tok.dec_len, DPDA_FNV_OFFSET);
    if (ctx->scope_sp > 0 && type == DPDA_T_COLON && ctx->prev_type == DPDA_T_STRING) {
        dpda_scope_t *sc = &ctx->scopes[ctx->scope_sp - 1];
        if (sc->kind == 1) {
            uint16_t i;
            int dup = 0;
            for (i = 0; i < sc->count; i++) if (sc->hashes[i] == ctx->prev_string_hash) { dup = 1; break; }
            if (dup) {
                dpda_set_error(ctx, DPDA_ERR_DUPLICATE_KEY, DPDA_STAGE_LEXICAL, start_off, start_line, start_col, "Clave duplicada en objeto JSON");
                return;
            }
            if (sc->count >= DPDA_SCOPE_KEYS) {
                dpda_set_error(ctx, DPDA_ERR_RESOURCE, DPDA_STAGE_RESOURCE, start_off, start_line, start_col, "Demasiadas claves en un objeto (scope)");
                return;
            }
            sc->hashes[sc->count++] = ctx->prev_string_hash;
        }
    }
    ctx->prev_type = type;
    if (type == DPDA_T_LBRACE) {
        if (ctx->scope_sp >= DPDA_MAX_SCOPES) {
            dpda_set_error(ctx, DPDA_ERR_STACK_OVERFLOW, DPDA_STAGE_RESOURCE, start_off, start_line, start_col, "Profundidad de scopes excedida");
            return;
        }
        ctx->scopes[ctx->scope_sp].kind = 1;
        ctx->scopes[ctx->scope_sp].count = 0;
        ctx->scope_sp++;
    } else if (type == DPDA_T_LBRACKET) {
        if (ctx->scope_sp >= DPDA_MAX_SCOPES) {
            dpda_set_error(ctx, DPDA_ERR_STACK_OVERFLOW, DPDA_STAGE_RESOURCE, start_off, start_line, start_col, "Profundidad de scopes excedida");
            return;
        }
        ctx->scopes[ctx->scope_sp].kind = 2;
        ctx->scopes[ctx->scope_sp].count = 0;
        ctx->scope_sp++;
    } else if (type == DPDA_T_RBRACE || type == DPDA_T_RBRACKET) {
        if (ctx->scope_sp > 0) ctx->scope_sp--;
    }
    if (ctx->sp > ctx->max_stack) ctx->max_stack = (uint64_t)ctx->sp;
    dpda_step(ctx, &ctx->tok);
    ctx->tok.raw_len = 0;
    ctx->tok.dec_len = 0;
    ctx->tok.raw[0] = 0;
    ctx->tok.dec[0] = 0;
}

/* Procesa un byte. Retorna 1 si fue consumido, 0 si debe reprocesarse. */
static int dpda_lex_byte(dpda_ctx_t *ctx, uint8_t b) {
    if (ctx->failed) return 1;
    if (ctx->lstate == 0) {
        if (dpda_is_ws(b)) {
            if (b == '\n') { ctx->line++; ctx->col = 1; }
            else ctx->col++;
            return 1;
        }
        ctx->token_start_offset = ctx->total_bytes - 1;
        ctx->token_start_line = ctx->line;
        ctx->token_start_col = ctx->col;
        ctx->tok.raw_len = 0;
        ctx->tok.dec_len = 0;
        switch (b) {
            case '{': dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b); dpda_emit_token(ctx, DPDA_T_LBRACE, ctx->token_start_offset, ctx->line, ctx->col); ctx->col++; return 1;
            case '}': dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b); dpda_emit_token(ctx, DPDA_T_RBRACE, ctx->token_start_offset, ctx->line, ctx->col); ctx->col++; return 1;
            case '[': dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b); dpda_emit_token(ctx, DPDA_T_LBRACKET, ctx->token_start_offset, ctx->line, ctx->col); ctx->col++; return 1;
            case ']': dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b); dpda_emit_token(ctx, DPDA_T_RBRACKET, ctx->token_start_offset, ctx->line, ctx->col); ctx->col++; return 1;
            case ':': dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b); dpda_emit_token(ctx, DPDA_T_COLON, ctx->token_start_offset, ctx->line, ctx->col); ctx->col++; return 1;
            case ',': dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b); dpda_emit_token(ctx, DPDA_T_COMMA, ctx->token_start_offset, ctx->line, ctx->col); ctx->col++; return 1;
            case '"':
                dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
                ctx->lstate = 1;
                ctx->expect_low = 0;
                ctx->col++;
                return 1;
            case 't': case 'f': case 'n':
                dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
                ctx->lstate = 3;
                ctx->col++;
                return 1;
            default:
                if (b == '-' || dpda_is_digit(b)) {
                    dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
                    ctx->lstate = 2;
                    ctx->col++;
                    return 1;
                }
                dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Byte inesperado fuera de token JSON");
                return 1;
        }
    }
    if (ctx->lstate == 1) { /* string */
        if (b == '"') {
            dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
            if (ctx->expect_low) {
                dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Surrogate alto sin surrogate bajo");
                return 1;
            }
            if (!dpda_utf8_valid(ctx->tok.dec, ctx->tok.dec_len, NULL)) {
                dpda_set_error(ctx, DPDA_ERR_UTF8, DPDA_STAGE_LEXICAL, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Cadena con UTF-8 inválido");
                return 1;
            }
            ctx->col++;
            ctx->lstate = 0;
            dpda_emit_token(ctx, DPDA_T_STRING, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col);
            return 1;
        }
        if (b == '\\') {
            dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
            ctx->lstate = 4;
            ctx->col++;
            return 1;
        }
        if (b < 0x20) {
            dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Carácter de control sin escapar en cadena");
            return 1;
        }
        if (!dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b) ||
            !dpda_token_append(ctx->tok.dec, &ctx->tok.dec_len, b)) {
            dpda_set_error(ctx, DPDA_ERR_TOKEN_LIMIT, DPDA_STAGE_RESOURCE, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Token de cadena excede el límite");
            return 1;
        }
        if (b == '\n') { ctx->line++; ctx->col = 1; } else ctx->col++;
        return 1;
    }
    if (ctx->lstate == 4) { /* escape */
        dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
        ctx->col++;
        if (b == 'u') { ctx->lstate = 6; ctx->u_count = 0; ctx->u_value = 0; ctx->u_is_low = 0; return 1; }
        {
            uint8_t out;
            switch (b) {
                case '"': out = '"'; break;
                case '\\': out = '\\'; break;
                case '/': out = '/'; break;
                case 'b': out = 0x08; break;
                case 'f': out = 0x0C; break;
                case 'n': out = '\n'; break;
                case 'r': out = '\r'; break;
                case 't': out = '\t'; break;
                default:
                    dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Secuencia de escape JSON inválida");
                    return 1;
            }
            dpda_token_append(ctx->tok.dec, &ctx->tok.dec_len, out);
            ctx->lstate = 1;
            return 1;
        }
    }
    if (ctx->lstate == 5) { /* se espera '\\' tras surrogate alto */
        if (b != '\\') {
            dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Surrogate alto sin secuencia \\u baja");
            return 1;
        }
        dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
        ctx->col++;
        ctx->lstate = 7;
        return 1;
    }
    if (ctx->lstate == 7) { /* se espera 'u' */
        if (b != 'u') {
            dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Surrogate alto sin 'u'");
            return 1;
        }
        dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
        ctx->col++;
        ctx->lstate = 6;
        ctx->u_count = 0;
        ctx->u_value = 0;
        ctx->u_is_low = 1;
        return 1;
    }
    if (ctx->lstate == 6) { /* 4 hex */
        uint8_t out[4];
        uint32_t n;
        if (!dpda_is_hex(b)) {
            dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Dígito hexadecimal inválido en \\u");
            return 1;
        }
        dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b);
        ctx->col++;
        ctx->u_value = (ctx->u_value << 4) | (uint32_t)dpda_hex_val(b);
        ctx->u_count++;
        if (ctx->u_count < 4) return 1;
        if (ctx->u_is_low) {
            uint32_t lo = ctx->u_value;
            uint32_t cp;
            if (lo < 0xDC00 || lo > 0xDFFF) {
                dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Surrogate bajo inválido");
                return 1;
            }
            cp = 0x10000 + ((ctx->high_surrogate - 0xD800) << 10) + (lo - 0xDC00);
            n = dpda_utf8_encode(cp, out);
            {
                uint32_t k;
                for (k = 0; k < n; k++) dpda_token_append(ctx->tok.dec, &ctx->tok.dec_len, out[k]);
            }
            ctx->expect_low = 0;
            ctx->u_is_low = 0;
            ctx->lstate = 1;
            return 1;
        }
        if (ctx->u_value >= 0xD800 && ctx->u_value <= 0xDBFF) {
            ctx->high_surrogate = ctx->u_value;
            ctx->expect_low = 1;
            ctx->lstate = 5;
            return 1;
        }
        if (ctx->u_value >= 0xDC00 && ctx->u_value <= 0xDFFF) {
            dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Surrogate bajo sin surrogate alto");
            return 1;
        }
        n = dpda_utf8_encode(ctx->u_value, out);
        {
            uint32_t k;
            for (k = 0; k < n; k++) dpda_token_append(ctx->tok.dec, &ctx->tok.dec_len, out[k]);
        }
        ctx->lstate = 1;
        return 1;
    }
    if (ctx->lstate == 2) { /* number */
        if (dpda_is_delim(b)) {
            uint32_t i = 0;
            int ok = 1;
            const uint8_t *s = ctx->tok.raw;
            uint32_t n = ctx->tok.raw_len;
            if (i < n && s[i] == '-') i++;
            if (i >= n) ok = 0;
            else if (s[i] == '0') {
                i++;
                if (i < n && dpda_is_digit(s[i])) ok = 0;
            } else if (s[i] >= '1' && s[i] <= '9') {
                while (i < n && dpda_is_digit(s[i])) i++;
            } else ok = 0;
            if (ok && i < n && s[i] == '.') {
                i++;
                if (i >= n || !dpda_is_digit(s[i])) ok = 0;
                while (ok && i < n && dpda_is_digit(s[i])) i++;
            }
            if (ok && i < n && (s[i] == 'e' || s[i] == 'E')) {
                i++;
                if (i < n && (s[i] == '+' || s[i] == '-')) i++;
                if (i >= n || !dpda_is_digit(s[i])) ok = 0;
                while (ok && i < n && dpda_is_digit(s[i])) i++;
            }
            if (!ok || i != n) {
                dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Número JSON inválido");
                return 1;
            }
            ctx->lstate = 0;
            dpda_emit_token(ctx, DPDA_T_NUMBER, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col);
            return 0;
        }
        if (b == '-' || b == '+' || b == '.' || b == 'e' || b == 'E' || dpda_is_digit(b)) {
            if (!dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b)) {
                dpda_set_error(ctx, DPDA_ERR_TOKEN_LIMIT, DPDA_STAGE_RESOURCE, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Número excede el límite");
                return 1;
            }
            ctx->col++;
            return 1;
        }
        dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Carácter inválido dentro de número");
        return 1;
    }
    if (ctx->lstate == 3) { /* literal */
        if (dpda_is_delim(b)) {
            int type = -1;
            if (ctx->tok.raw_len == 4 && memcmp(ctx->tok.raw, "true", 4) == 0) type = DPDA_T_TRUE;
            else if (ctx->tok.raw_len == 5 && memcmp(ctx->tok.raw, "false", 5) == 0) type = DPDA_T_FALSE;
            else if (ctx->tok.raw_len == 4 && memcmp(ctx->tok.raw, "null", 4) == 0) type = DPDA_T_NULL;
            if (type < 0) {
                dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Literal JSON inválido");
                return 1;
            }
            ctx->lstate = 0;
            dpda_emit_token(ctx, type, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col);
            return 0;
        }
        if ((b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z')) {
            if (!dpda_token_append(ctx->tok.raw, &ctx->tok.raw_len, b)) {
                dpda_set_error(ctx, DPDA_ERR_TOKEN_LIMIT, DPDA_STAGE_RESOURCE, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Literal excede el límite");
                return 1;
            }
            ctx->col++;
            return 1;
        }
        dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Carácter inválido dentro de literal");
        return 1;
    }
    dpda_set_error(ctx, DPDA_ERR_INTERNAL, DPDA_STAGE_LEXICAL, ctx->total_bytes - 1, ctx->line, ctx->col, "Estado léxico inválido");
    return 1;
}

uint32_t dpda_abi_version(void) { return DPDA_ABI_VERSION; }

dpda_ctx_t *dpda_create(uint32_t max_stack, uint64_t max_bytes, uint64_t max_tokens,
                        uint64_t max_micros) {
    (void)max_stack; /* la cota física es DPDA_MAX_STACK; el runner valida el parámetro */
    dpda_reset(&dpda_g_ctx, max_bytes, max_tokens, max_micros);
    return &dpda_g_ctx;
}

void dpda_destroy(dpda_ctx_t *ctx) { (void)ctx; }

int dpda_feed(dpda_ctx_t *ctx, const uint8_t *data, uint32_t len) {
    uint32_t i;
    if (ctx == NULL) return DPDA_ERR_INTERNAL;
    if (ctx->failed || ctx->finished) return ctx->res.code;
    for (i = 0; i < len; i++) {
        ctx->total_bytes++;
        if (ctx->max_bytes > 0 && ctx->total_bytes > ctx->max_bytes) {
            dpda_set_error(ctx, DPDA_ERR_SIZE, DPDA_STAGE_RESOURCE, ctx->total_bytes - 1, ctx->line, ctx->col, "Tamaño de payload excedido");
            break;
        }
        if ((ctx->total_bytes & 4095ULL) == 0 && ctx->max_micros > 0) {
            uint64_t now = dpda_now_ns();
            if (now - ctx->start_ns > ctx->max_micros * 1000ULL) {
                dpda_set_error(ctx, DPDA_ERR_TIMEOUT, DPDA_STAGE_RESOURCE, ctx->total_bytes - 1, ctx->line, ctx->col, "Tiempo de validación excedido");
                break;
            }
        }
        while (!dpda_lex_byte(ctx, data[i])) {
            if (ctx->failed) break;
        }
        if (ctx->failed) break;
    }
    dpda_sync_result(ctx);
    return ctx->failed ? ctx->res.code : DPDA_OK;
}

int dpda_finish(dpda_ctx_t *ctx) {
    if (ctx == NULL) return DPDA_ERR_INTERNAL;
    if (ctx->finished) return ctx->res.code;
    ctx->finished = 1;
    if (!ctx->failed) {
        if (ctx->lstate == 1 || ctx->lstate == 4 || ctx->lstate == 5 || ctx->lstate == 6 || ctx->lstate == 7) {
            dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Token incompleto al final del flujo");
        } else if (ctx->lstate == 2 || ctx->lstate == 3) {
            dpda_lex_byte(ctx, 0);
            if (!ctx->failed && ctx->lstate != 0) {
                dpda_set_error(ctx, DPDA_ERR_LEXICAL, DPDA_STAGE_LEXICAL, ctx->token_start_offset, ctx->token_start_line, ctx->token_start_col, "Token incompleto al final del flujo");
            }
        }
    }
    if (!ctx->failed) {
        ctx->tok.type = DPDA_T_EOF;
        ctx->tok.byte_offset = ctx->total_bytes;
        ctx->tok.line = ctx->line;
        ctx->tok.col = ctx->col;
        ctx->tok.raw_len = 0;
        ctx->tok.dec_len = 0;
        ctx->tok.raw[0] = 0;
        ctx->tok.dec[0] = 0;
        dpda_step(ctx, &ctx->tok);
    }
    if (!ctx->failed) {
        if (ctx->weight > 0) {
            ctx->res.accepted = 0;
            ctx->res.code = DPDA_ERR_SCHEMA;
            ctx->res.stage = DPDA_STAGE_DPDA;
            snprintf(ctx->res.message, sizeof(ctx->res.message),
                     "Payload rechazado por el DPDA (violaciones acumuladas = %llu). %s",
                     (unsigned long long)ctx->weight,
                     ctx->violations_len ? ctx->violations : "");
        } else if (ctx->state != DPDA_ACCEPT_STATE) {
            ctx->res.accepted = 0;
            ctx->res.code = DPDA_ERR_SCHEMA;
            ctx->res.stage = DPDA_STAGE_DPDA;
            snprintf(ctx->res.message, sizeof(ctx->res.message), "El DPDA no alcanzó el estado de aceptación");
        } else {
            ctx->res.accepted = 1;
            ctx->res.code = DPDA_OK;
            ctx->res.stage = DPDA_STAGE_DPDA;
            snprintf(ctx->res.message, sizeof(ctx->res.message), "Payload conforme con el esquema (peso tropical = 0).");
        }
    }
    dpda_sync_result(ctx);
    return ctx->res.code;
}

void dpda_get_result(const dpda_ctx_t *ctx, dpda_result_t *out) {
    if (out == NULL) return;
    if (ctx == NULL) {
        memset(out, 0, sizeof(*out));
        out->code = DPDA_ERR_INTERNAL;
        snprintf(out->message, sizeof(out->message), "Contexto nulo");
        return;
    }
    *out = ctx->res;
}
