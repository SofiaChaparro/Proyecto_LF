/*
 * Runtime C99 del validador DPDA para XSD (payloads XML). Se concatena después de las tablas
 * generadas por compiler/f5_emitter/c_emitter_xsd.py.
 *
 * Diseño:
 *  - Es el equivalente nativo de compiler/f4_dpda/dpda_simulator_xsd.py y del lexer XML
 *    (compiler/f1_lexical/lexer_xsd.py): mismos AFD, mismos pesos y mismos mensajes.
 *  - El contexto vive en BSS estático: no hay malloc/calloc/realloc/free.
 *  - Streaming real por bloques, como el backend de JSON: dpda_feed() valida UTF-8, tokeniza y
 *    simula el DPDA con cada bloque. Solo se retiene una ventana deslizante (XSD_WIN_MAX) con el
 *    token en curso: Maximal Munch retrocede como mucho hasta el inicio del último token aceptado,
 *    y el lexer es reanudable (guarda el estado del AFD entre bloques), así que el costo es lineal.
 *    La memoria no depende del tamaño del documento. Un solo token (texto, valor de atributo,
 *    comentario, CDATA) no puede superar XSD_WIN_MAX.
 *  - Misma ABI que el backend de JSON: dpda_create / dpda_feed / dpda_finish /
 *    dpda_get_result / dpda_destroy y la misma estructura dpda_result_t.
 */
#include <stdarg.h>

#define XSD_STACK_MAX 512u
#define XSD_VAL_MAX (1u << 20)
#define XSD_VIOL_MAX 4096u
#define XSD_EXPECT_MAX 160u
#define XSD_NAMES_MAX (128u * 1024u)

/* fases del lexer reanudable */
#define LXP_NEW 0
#define LXP_MUNCH 1
#define LXP_PANIC 2
#define LXP_DONE 3

typedef struct {
    uint32_t name_off;
    uint32_t name_len;
    int32_t ret;
    uint32_t _pad;
    uint64_t mask;
    uint64_t all_mask;
} xsd_frame_t;

typedef struct {
    uint64_t doc_len;   /* bytes recibidos en total (offset absoluto del final de la ventana) */
    uint64_t base;      /* offset absoluto de doc[0] */
    uint64_t total_fed; /* bytes recibidos en total */
    uint64_t max_bytes;
    uint64_t max_tokens;
    uint64_t max_micros;
    uint64_t start_ns;
    /* lexer reanudable */
    int lx_phase;
    uint64_t lx_pos;      /* inicio (absoluto) del token en curso */
    uint32_t lx_line, lx_col;
    int lx_tag_mode;
    int m_state;
    uint64_t m_i;
    int m_last_tok;
    uint64_t m_last_end;
    uint64_t p_fin;
    int p_kind;           /* 0 = comilla, 1 = delimitador de etiqueta, 2 = contenido */
    /* validación incremental de UTF-8 */
    uint64_t u8_pos;
    uint32_t u8_line, u8_col;
    int u8_bad;
    uint64_t u8_bad_off;
    uint32_t u8_bad_line, u8_bad_col;
    uint32_t names_len;
    int failed;
    int finished;
    dpda_result_t res;

    int lex_failed;
    uint32_t lex_line;
    uint32_t lex_col;
    uint64_t lex_off;
    char lex_msg[400];

    int state;
    uint32_t sp;
    int dpda_failed;
    uint64_t weight;
    uint64_t token_count;
    uint64_t transition_count;
    uint64_t states_visited;
    uint64_t max_stack;
    uint32_t last_line;
    uint32_t last_col;
    int have_err;
    uint32_t err_line;
    uint32_t err_col;
    uint64_t err_off;
    char err_ptr[DPDA_PTR_MAX];
    char err_tok[64];
    size_t viol_len;
    char viol[XSD_VIOL_MAX];
    char smsg[XSD_VIOL_MAX];
    char tmp[1024];
    xsd_frame_t stack[XSD_STACK_MAX];
    /* buffers grandes al final: xsd_reset no los pone a cero (el pool de nombres va después de val) */
    char val[XSD_VAL_MAX];
    char names[XSD_NAMES_MAX];
    uint8_t doc[XSD_WIN_MAX];
} xsd_ctx_t;

typedef xsd_ctx_t dpda_ctx_t;

static xsd_ctx_t xsd_g;

static uint64_t xsd_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

/* ------------------------------------------------------------------------------------------ */
/* Utilidades de texto                                                                         */
/* ------------------------------------------------------------------------------------------ */

static void xsd_appendf(char *buf, size_t cap, size_t *len, const char *fmt, ...) {
    va_list ap;
    int n;
    if (*len >= cap) return;
    va_start(ap, fmt);
    n = vsnprintf(buf + *len, cap - *len, fmt, ap);
    va_end(ap);
    if (n < 0) return;
    if ((size_t)n >= cap - *len) *len = cap - 1; else *len += (size_t)n;
}

/* repr() de Python para una cadena (comillas simples salvo que haya ' y no "). */
static size_t xsd_repr(char *out, size_t cap, const char *s, size_t n) {
    size_t i, o = 0;
    int has_sq = 0, has_dq = 0;
    char q;
    if (cap < 8) { if (cap) out[0] = 0; return 0; }
    for (i = 0; i < n; i++) {
        if (s[i] == '\'') has_sq = 1;
        if (s[i] == '"') has_dq = 1;
    }
    q = (has_sq && !has_dq) ? '"' : '\'';
    out[o++] = q;
    for (i = 0; i < n && o + 6 < cap; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c == (unsigned char)q || c == '\\') { out[o++] = '\\'; out[o++] = (char)c; }
        else if (c == '\n') { out[o++] = '\\'; out[o++] = 'n'; }
        else if (c == '\r') { out[o++] = '\\'; out[o++] = 'r'; }
        else if (c == '\t') { out[o++] = '\\'; out[o++] = 't'; }
        else if (c < 0x20 || c == 0x7f) { o += (size_t)snprintf(out + o, cap - o, "\\x%02x", c); }
        else out[o++] = (char)c;
    }
    if (i < n) { out[o++] = '.'; out[o++] = '.'; out[o++] = '.'; }
    out[o++] = q;
    out[o] = 0;
    return o;
}

static int xsd_str_eq(const char *a, size_t na, int32_t sid) {
    uint32_t nb;
    if (sid < 0) return 0;
    nb = xsd_string_len[sid];
    return na == nb && memcmp(a, xsd_strings[sid], na) == 0;
}

/* ------------------------------------------------------------------------------------------ */
/* UTF-8 y clases Unicode                                                                      */
/* ------------------------------------------------------------------------------------------ */

/* Decodifica el punto de código en `pos`. En pos >= n devuelve el EOF virtual (U+0004). */
static int xsd_decode(const uint8_t *s, uint64_t n, uint64_t pos, uint32_t *cp, uint32_t *len) {
    uint8_t b;
    uint32_t need, c0, k;
    uint8_t lo2 = 0x80, hi2 = 0xBF;
    if (pos >= n) { *cp = 4u; *len = 1u; return 1; }
    b = s[pos];
    if (b < 0x80) { *cp = b; *len = 1u; return 1; }
    if (b >= 0xC2 && b <= 0xDF) { need = 1; c0 = b & 0x1Fu; }
    else if (b >= 0xE0 && b <= 0xEF) {
        need = 2; c0 = b & 0x0Fu;
        if (b == 0xE0) lo2 = 0xA0;
        if (b == 0xED) hi2 = 0x9F;
    } else if (b >= 0xF0 && b <= 0xF4) {
        need = 3; c0 = b & 0x07u;
        if (b == 0xF0) lo2 = 0x90;
        if (b == 0xF4) hi2 = 0x8F;
    } else return 0;
    if (pos + need >= n) return 0;
    for (k = 1; k <= need; k++) {
        uint8_t c = s[pos + k];
        if (k == 1) { if (c < lo2 || c > hi2) return 0; }
        else if (c < 0x80 || c > 0xBF) return 0;
        c0 = (c0 << 6) | (c & 0x3Fu);
    }
    *cp = c0;
    *len = need + 1u;
    return 1;
}

static uint32_t xsd_encode(uint32_t cp, char *out) {
    if (cp < 0x80) { out[0] = (char)cp; return 1; }
    if (cp < 0x800) { out[0] = (char)(0xC0 | (cp >> 6)); out[1] = (char)(0x80 | (cp & 0x3F)); return 2; }
    if (cp < 0x10000) {
        out[0] = (char)(0xE0 | (cp >> 12)); out[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        out[2] = (char)(0x80 | (cp & 0x3F)); return 3;
    }
    out[0] = (char)(0xF0 | (cp >> 18)); out[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
    out[2] = (char)(0x80 | ((cp >> 6) & 0x3F)); out[3] = (char)(0x80 | (cp & 0x3F));
    return 4;
}

static int xsd_in_ranges(const uint32_t *r, uint32_t n, uint32_t cp) {
    uint32_t lo = 0, hi = n;
    while (lo < hi) {
        uint32_t mid = lo + (hi - lo) / 2;
        if (cp < r[2 * mid]) hi = mid;
        else if (cp > r[2 * mid + 1]) lo = mid + 1;
        else return 1;
    }
    return 0;
}

/* 1 = letra (str.isalpha), 2 = alfanumérico que no es letra, 0 = otro */
static int xsd_cp_class(uint32_t cp) {
    if (cp < 128u) {
        if ((cp >= 'a' && cp <= 'z') || (cp >= 'A' && cp <= 'Z')) return 1;
        if (cp >= '0' && cp <= '9') return 2;
        return 0;
    }
    if (xsd_in_ranges(xsd_alpha_ranges, XSD_ALPHA_N, cp)) return 1;
    if (xsd_in_ranges(xsd_alnum_ranges, XSD_ALNUM_N, cp)) return 2;
    return 0;
}

static int xsd_sym(uint32_t cp) {
    int cls;
    if (cp < 128u) return xsd_sym_ascii[cp];
    cls = xsd_cp_class(cp);
    return cls == 1 ? XSD_SYM_U_LETRA : (cls == 2 ? XSD_SYM_U_DIGITO : XSD_SYM_U_OTRO);
}

/* Longitud en bytes del carácter blanco (str.isspace) en s[i], o 0. */
static uint32_t xsd_ws_at(const uint8_t *s, uint32_t n, uint32_t i) {
    uint8_t b = s[i];
    if (b == ' ' || (b >= 0x09 && b <= 0x0D) || (b >= 0x1C && b <= 0x1F)) return 1;
    if (b == 0xC2 && i + 1 < n && (s[i + 1] == 0x85 || s[i + 1] == 0xA0)) return 2;
    if (b == 0xE1 && i + 2 < n && s[i + 1] == 0x9A && s[i + 2] == 0x80) return 3;
    if (b == 0xE2 && i + 2 < n) {
        if (s[i + 1] == 0x80 && ((s[i + 2] >= 0x80 && s[i + 2] <= 0x8A) || s[i + 2] == 0xA8 ||
                                 s[i + 2] == 0xA9 || s[i + 2] == 0xAF)) return 3;
        if (s[i + 1] == 0x81 && s[i + 2] == 0x9F) return 3;
    }
    if (b == 0xE3 && i + 2 < n && s[i + 1] == 0x80 && s[i + 2] == 0x80) return 3;
    return 0;
}

/* " ".join(v.split()) */
static uint32_t xsd_collapse(char *v, uint32_t n) {
    uint32_t i = 0, o = 0, w;
    int pending = 0;
    while (i < n) {
        w = xsd_ws_at((const uint8_t *)v, n, i);
        if (w) { if (o) pending = 1; i += w; continue; }
        if (pending) { v[o++] = ' '; pending = 0; }
        v[o++] = v[i++];
    }
    v[o] = 0;
    return o;
}

/* v.strip(): devuelve el nuevo inicio y ajusta la longitud */
static char *xsd_strip(char *v, uint32_t *n) {
    uint32_t i = 0, w, end = 0, start;
    while (i < *n && (w = xsd_ws_at((const uint8_t *)v, *n, i)) != 0) i += w;
    start = i;
    end = start;
    while (i < *n) {
        w = xsd_ws_at((const uint8_t *)v, *n, i);
        if (w) i += w;
        else { i++; end = i; }
    }
    *n = end - start;
    return v + start;
}

static uint32_t xsd_len_cp(const char *s, uint32_t n) {
    uint32_t i, c = 0;
    for (i = 0; i < n; i++) if (((uint8_t)s[i] & 0xC0u) != 0x80u) c++;
    return c;
}

/* Coincidencia de un valor (UTF-8) con el AFD estático de un pattern (idéntica al backend de JSON). */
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

/* ------------------------------------------------------------------------------------------ */
/* Decimal exacto (equivalente a decimal.Decimal para las comparaciones de facetas)             */
/* ------------------------------------------------------------------------------------------ */

typedef struct {
    int neg;
    int zero;
    const char *p1;
    uint32_t n1;
    const char *p2;
    uint32_t n2;
    uint32_t lead;     /* ceros iniciales que se descartan de p1 ++ p2 */
    uint32_t ndig;     /* dígitos del coeficiente (1 si es cero) */
    int64_t exp;       /* exponente de Decimal.as_tuple() */
} xsd_dec_t;

static int xsd_isdig(char c) { return c >= '0' && c <= '9'; }

static int xsd_dec_parse(const char *s, uint32_t n, xsd_dec_t *d) {
    uint32_t i = 0, a, b, total, z;
    int64_t ex = 0;
    memset(d, 0, sizeof(*d));
    if (i < n && (s[i] == '+' || s[i] == '-')) { d->neg = (s[i] == '-'); i++; }
    a = i;
    while (i < n && xsd_isdig(s[i])) i++;
    d->p1 = s + a; d->n1 = i - a;
    d->p2 = s + i; d->n2 = 0;
    if (i < n && s[i] == '.') {
        i++;
        a = i;
        while (i < n && xsd_isdig(s[i])) i++;
        d->p2 = s + a; d->n2 = i - a;
    }
    if (d->n1 + d->n2 == 0) return 0;
    if (i < n && (s[i] == 'e' || s[i] == 'E')) {
        int eneg = 0;
        uint32_t digits = 0;
        i++;
        if (i < n && (s[i] == '+' || s[i] == '-')) { eneg = (s[i] == '-'); i++; }
        while (i < n && xsd_isdig(s[i])) {
            if (ex < 1000000000000LL) ex = ex * 10 + (s[i] - '0');
            digits++; i++;
        }
        if (digits == 0) return 0;
        if (eneg) ex = -ex;
    }
    if (i != n) return 0;
    total = d->n1 + d->n2;
    z = 0;
    while (z < total) {
        char ch = z < d->n1 ? d->p1[z] : d->p2[z - d->n1];
        if (ch != '0') break;
        z++;
    }
    d->lead = z;
    d->exp = ex - (int64_t)d->n2;
    if (z == total) { d->zero = 1; d->ndig = 1; }
    else d->ndig = total - z;
    return 1;
}

static int xsd_dec_digit(const xsd_dec_t *d, uint32_t i) {
    uint32_t k;
    if (d->zero || i >= d->ndig) return 0;
    k = i + d->lead;
    return (k < d->n1 ? d->p1[k] : d->p2[k - d->n1]) - '0';
}

static int xsd_dec_cmp(const xsd_dec_t *a, const xsd_dec_t *b) {
    int sa, sb;
    int64_t adj_a, adj_b;
    uint32_t i, m;
    if (a->zero && b->zero) return 0;
    sa = a->zero ? 0 : (a->neg ? -1 : 1);
    sb = b->zero ? 0 : (b->neg ? -1 : 1);
    if (sa != sb) return sa < sb ? -1 : 1;
    adj_a = a->exp + (int64_t)a->ndig;
    adj_b = b->exp + (int64_t)b->ndig;
    if (adj_a != adj_b) return ((adj_a < adj_b) ? -1 : 1) * sa;
    m = a->ndig > b->ndig ? a->ndig : b->ndig;
    for (i = 0; i < m; i++) {
        int da = xsd_dec_digit(a, i), db = xsd_dec_digit(b, i);
        if (da != db) return ((da < db) ? -1 : 1) * sa;
    }
    return 0;
}

static int xsd_dec_str_cmp(const xsd_dec_t *d, int32_t sid) {
    xsd_dec_t o;
    xsd_dec_parse(xsd_strings[sid], xsd_string_len[sid], &o);
    return xsd_dec_cmp(d, &o);
}

/* ------------------------------------------------------------------------------------------ */
/* Validación de tipos simples (equivalente a check_simple_value)                              */
/* ------------------------------------------------------------------------------------------ */

static int xsd_leap(long y) { return (y % 4 == 0 && y % 100 != 0) || y % 400 == 0; }

static int xsd_valid_date(long y, long m, long d) {
    static const int dm[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int maxd;
    if (y < 1 || y > 9999 || m < 1 || m > 12 || d < 1) return 0;
    maxd = dm[m - 1] + ((m == 2 && xsd_leap(y)) ? 1 : 0);
    return d <= maxd;
}

static int xsd_two_digits(const char *v, uint32_t n, uint32_t i, long *out) {
    if (i + 1 >= n || !xsd_isdig(v[i]) || !xsd_isdig(v[i + 1])) return 0;
    *out = (v[i] - '0') * 10 + (v[i + 1] - '0');
    return 1;
}

/* (Z|[+-]\d{2}:\d{2})? */
static uint32_t xsd_tz(const char *v, uint32_t n, uint32_t i) {
    long a, b;
    if (i < n && v[i] == 'Z') return i + 1;
    if (i < n && (v[i] == '+' || v[i] == '-') && xsd_two_digits(v, n, i + 1, &a) &&
        i + 3 < n && v[i + 3] == ':' && xsd_two_digits(v, n, i + 4, &b)) return i + 6;
    return i;
}

/* -?\d{4,}-\d{2}-\d{2} : devuelve el índice final o 0 si no coincide */
static uint32_t xsd_date_part(const char *v, uint32_t n, long *y, long *m, long *d) {
    uint32_t i = 0, a;
    int neg = 0;
    long yy = 0;
    if (i < n && v[i] == '-') { neg = 1; i++; }
    a = i;
    while (i < n && xsd_isdig(v[i])) { if (yy < 100000000L) yy = yy * 10 + (v[i] - '0'); i++; }
    if (i - a < 4) return 0;
    if (i >= n || v[i] != '-') return 0;
    if (!xsd_two_digits(v, n, i + 1, m)) return 0;
    if (i + 3 >= n || v[i + 3] != '-') return 0;
    if (!xsd_two_digits(v, n, i + 4, d)) return 0;
    *y = neg ? -yy : yy;
    return i + 6;
}

/* \d{2}:\d{2}:\d{2}(\.\d+)? : devuelve el índice final o 0 */
static uint32_t xsd_time_part(const char *v, uint32_t n, uint32_t i, long *h, long *mi, long *s) {
    if (!xsd_two_digits(v, n, i, h)) return 0;
    if (i + 2 >= n || v[i + 2] != ':' || !xsd_two_digits(v, n, i + 3, mi)) return 0;
    if (i + 5 >= n || v[i + 5] != ':' || !xsd_two_digits(v, n, i + 6, s)) return 0;
    i += 8;
    if (i < n && v[i] == '.') {
        uint32_t j = i + 1;
        while (j < n && xsd_isdig(v[j])) j++;
        if (j > i + 1) i = j;
        else return 0;
    }
    return i;
}

static int xsd_word_cp(uint32_t cp) {
    return cp == '_' || xsd_cp_class(cp) != 0;
}

/* Valida la forma léxica del tipo predefinido. Devuelve 1 y deja el mensaje en c->tmp si falla. */
static int xsd_check_base(xsd_ctx_t *c, const xsd_spec_t *sp, const char *v, uint32_t n) {
    char rv[300];
    const char *base = xsd_strings[sp->base_str_id];
    uint32_t i, a;
    long y, m, d, h, mi, s;
    xsd_repr(rv, sizeof(rv), v, n);
    switch (sp->kind) {
    case XB_STRING:
        return 0;
    case XB_BOOLEAN:
        if ((n == 4 && memcmp(v, "true", 4) == 0) || (n == 5 && memcmp(v, "false", 5) == 0) ||
            (n == 1 && (v[0] == '1' || v[0] == '0'))) return 0;
        snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:boolean válido", rv);
        return 1;
    case XB_INT: {
        xsd_dec_t dv, lim;
        i = 0;
        if (i < n && (v[i] == '+' || v[i] == '-')) i++;
        a = i;
        while (i < n && xsd_isdig(v[i])) i++;
        if (i == a || i != n) { snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:%s válido", rv, base); return 1; }
        xsd_dec_parse(v, n, &dv);
        if ((sp->lo_str_id >= 0 && (xsd_dec_parse(xsd_strings[sp->lo_str_id], xsd_string_len[sp->lo_str_id], &lim), xsd_dec_cmp(&dv, &lim) < 0)) ||
            (sp->hi_str_id >= 0 && (xsd_dec_parse(xsd_strings[sp->hi_str_id], xsd_string_len[sp->hi_str_id], &lim), xsd_dec_cmp(&dv, &lim) > 0))) {
            snprintf(c->tmp, sizeof(c->tmp), "%.*s fuera del rango de xs:%s", (int)n, v, base);
            return 1;
        }
        return 0;
    }
    case XB_DECIMAL:
    case XB_FLOAT: {
        xsd_dec_t dv;
        if (sp->kind == XB_FLOAT &&
            ((n == 3 && (memcmp(v, "INF", 3) == 0 || memcmp(v, "NaN", 3) == 0)) || (n == 4 && memcmp(v, "-INF", 4) == 0))) return 0;
        if (xsd_dec_parse(v, n, &dv)) {
            if (sp->kind == XB_FLOAT) return 0;
            /* decimal: sin exponente */
            for (i = 0; i < n; i++) if (v[i] == 'e' || v[i] == 'E') break;
            if (i == n) return 0;
        }
        snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:%s válido", rv, base);
        return 1;
    }
    case XB_DATE:
        i = xsd_date_part(v, n, &y, &m, &d);
        if (i == 0 || xsd_tz(v, n, i) != n) {
            snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:date válido (YYYY-MM-DD)", rv);
            return 1;
        }
        if (!xsd_valid_date(y, m, d)) {
            snprintf(c->tmp, sizeof(c->tmp), "%s no es una fecha de calendario válida", rv);
            return 1;
        }
        return 0;
    case XB_TIME:
        i = xsd_time_part(v, n, 0, &h, &mi, &s);
        if (i == 0 || xsd_tz(v, n, i) != n || h > 24 || mi > 59 || s > 59) {
            snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:time válido (hh:mm:ss)", rv);
            return 1;
        }
        return 0;
    case XB_DATETIME:
        i = xsd_date_part(v, n, &y, &m, &d);
        if (i == 0 || i >= n || v[i] != 'T') i = 0;
        else i = xsd_time_part(v, n, i + 1, &h, &mi, &s);
        if (i == 0 || xsd_tz(v, n, i) != n) {
            snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:dateTime válido (YYYY-MM-DDThh:mm:ss)", rv);
            return 1;
        }
        if (!xsd_valid_date(y, m, d)) {
            snprintf(c->tmp, sizeof(c->tmp), "%s contiene una fecha de calendario inválida", rv);
            return 1;
        }
        if (h > 24 || mi > 59 || s > 59) {
            snprintf(c->tmp, sizeof(c->tmp), "%s contiene una hora inválida", rv);
            return 1;
        }
        return 0;
    case XB_NCNAME:
    case XB_NAME:
    case XB_NMTOKEN: {
        uint32_t cp, len, pos = 0;
        int first = 1, ok = (n > 0);
        while (ok && pos < n) {
            if (!xsd_decode((const uint8_t *)v, n, pos, &cp, &len)) { ok = 0; break; }
            if (first && sp->kind != XB_NMTOKEN) ok = (cp == '_' || xsd_cp_class(cp) == 1);
            else ok = xsd_word_cp(cp) || cp == '.' || cp == '-' || (sp->kind != XB_NCNAME && cp == ':');
            first = 0;
            pos += len;
        }
        if (ok) return 0;
        snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:%s válido", rv, base);
        return 1;
    }
    case XB_LANGUAGE: {
        uint32_t pos = 0, cnt;
        int ok = 1;
        cnt = 0;
        while (pos < n && ((v[pos] >= 'a' && v[pos] <= 'z') || (v[pos] >= 'A' && v[pos] <= 'Z'))) { pos++; cnt++; }
        if (cnt < 1 || cnt > 8) ok = 0;
        while (ok && pos < n) {
            if (v[pos] != '-') { ok = 0; break; }
            pos++; cnt = 0;
            while (pos < n && ((v[pos] >= 'a' && v[pos] <= 'z') || (v[pos] >= 'A' && v[pos] <= 'Z') || xsd_isdig(v[pos]))) { pos++; cnt++; }
            if (cnt < 1 || cnt > 8) ok = 0;
        }
        if (ok) return 0;
        snprintf(c->tmp, sizeof(c->tmp), "%s no es un xs:language válido", rv);
        return 1;
    }
    default:
        return 0;
    }
}

/* Valida un valor contra el tipo predefinido y sus facetas. 1 = violación (mensaje en c->tmp). */
static int xsd_check_simple(xsd_ctx_t *c, uint32_t spec_id, char *raw, uint32_t n) {
    const xsd_spec_t *sp = &xsd_specs[spec_id];
    char *v = raw;
    char rv[300], rv2[300];
    int numeric = (sp->kind == XB_INT || sp->kind == XB_DECIMAL || sp->kind == XB_FLOAT);
    int has_dec = 0;
    xsd_dec_t dv;
    uint32_t i, g, ncp;

    if (sp->ws_mode == XSD_WS_COLLAPSE) n = xsd_collapse(v, n);
    else if (sp->ws_mode == XSD_WS_STRIP) v = xsd_strip(v, &n);

    if (xsd_check_base(c, sp, v, n)) return 1;

    if (numeric && !((n == 3 && (memcmp(v, "INF", 3) == 0 || memcmp(v, "NaN", 3) == 0)) || (n == 4 && memcmp(v, "-INF", 4) == 0)))
        has_dec = xsd_dec_parse(v, n, &dv);

    if (sp->flags & XF_FIXED) {
        int same;
        if (numeric && has_dec) {
            xsd_dec_t fx;
            same = xsd_dec_parse(xsd_strings[sp->fixed_str_id], xsd_string_len[sp->fixed_str_id], &fx) && xsd_dec_cmp(&dv, &fx) == 0;
        } else same = xsd_str_eq(v, n, sp->fixed_str_id);
        if (!same) {
            xsd_repr(rv, sizeof(rv), v, n);
            xsd_repr(rv2, sizeof(rv2), xsd_strings[sp->fixed_str_id], xsd_string_len[sp->fixed_str_id]);
            snprintf(c->tmp, sizeof(c->tmp), "el valor %s difiere del valor fijo (fixed) %s", rv, rv2);
            return 1;
        }
    }

    if (sp->flags & XF_ENUM) {
        int ok = 0;
        for (i = 0; i < sp->enum_len && !ok; i++) {
            int32_t sid = (int32_t)xsd_enum_ids[sp->enum_offset + i];
            if (numeric && has_dec) {
                xsd_dec_t e;
                ok = xsd_dec_parse(xsd_strings[sid], xsd_string_len[sid], &e) && xsd_dec_cmp(&dv, &e) == 0;
            } else ok = xsd_str_eq(v, n, sid);
        }
        if (!ok) {
            size_t len = 0;
            char list[420];
            xsd_repr(rv, sizeof(rv), v, n);
            list[0] = 0;
            xsd_appendf(list, sizeof(list), &len, "[");
            for (i = 0; i < sp->enum_len; i++) {
                int32_t sid = (int32_t)xsd_enum_ids[sp->enum_offset + i];
                xsd_repr(rv2, sizeof(rv2), xsd_strings[sid], xsd_string_len[sid]);
                xsd_appendf(list, sizeof(list), &len, "%s%s", i ? ", " : "", rv2);
            }
            xsd_appendf(list, sizeof(list), &len, "]");
            snprintf(c->tmp, sizeof(c->tmp), "%s no pertenece a la enumeración %s", rv, list);
            return 1;
        }
    }

    for (g = 0; g < sp->groups_len; g++) {
        const xsd_range_t *grp = &xsd_pattern_groups[sp->groups_offset + g];
        int ok = 0;
        for (i = 0; i < grp->len && !ok; i++)
            ok = dpda_dfa_match(&dpda_dfas[xsd_pattern_dfa_ids[grp->offset + i]], (const uint8_t *)v, n);
        if (!ok) {
            size_t len = 0;
            char pats[320];
            pats[0] = 0;
            for (i = 0; i < grp->len; i++) {
                int32_t sid = xsd_dfa_pattern[xsd_pattern_dfa_ids[grp->offset + i]];
                xsd_appendf(pats, sizeof(pats), &len, "%s%.*s", i ? " | " : "", (int)xsd_string_len[sid], xsd_strings[sid]);
            }
            xsd_repr(rv, sizeof(rv), v, n);
            snprintf(c->tmp, sizeof(c->tmp), "%s no cumple el patrón '%s'", rv, pats);
            return 1;
        }
    }

    ncp = xsd_len_cp(v, n);
    if ((sp->flags & XF_LENGTH) && (int64_t)ncp != sp->length) {
        snprintf(c->tmp, sizeof(c->tmp), "longitud %u distinta de length(%lld)", ncp, (long long)sp->length);
        return 1;
    }
    if ((sp->flags & XF_MIN_LENGTH) && (int64_t)ncp < sp->min_length) {
        snprintf(c->tmp, sizeof(c->tmp), "longitud %u < minLength(%lld)", ncp, (long long)sp->min_length);
        return 1;
    }
    if ((sp->flags & XF_MAX_LENGTH) && (int64_t)ncp > sp->max_length) {
        snprintf(c->tmp, sizeof(c->tmp), "longitud %u > maxLength(%lld)", ncp, (long long)sp->max_length);
        return 1;
    }

    if (has_dec) {
        if ((sp->flags & XF_MIN_INC) && xsd_dec_str_cmp(&dv, sp->min_inc) < 0) {
            snprintf(c->tmp, sizeof(c->tmp), "%.*s incumple minInclusive(%s)", (int)n, v, xsd_strings[sp->min_inc]);
            return 1;
        }
        if ((sp->flags & XF_MAX_INC) && xsd_dec_str_cmp(&dv, sp->max_inc) > 0) {
            snprintf(c->tmp, sizeof(c->tmp), "%.*s incumple maxInclusive(%s)", (int)n, v, xsd_strings[sp->max_inc]);
            return 1;
        }
        if ((sp->flags & XF_MIN_EXC) && xsd_dec_str_cmp(&dv, sp->min_exc) <= 0) {
            snprintf(c->tmp, sizeof(c->tmp), "%.*s incumple minExclusive(%s)", (int)n, v, xsd_strings[sp->min_exc]);
            return 1;
        }
        if ((sp->flags & XF_MAX_EXC) && xsd_dec_str_cmp(&dv, sp->max_exc) >= 0) {
            snprintf(c->tmp, sizeof(c->tmp), "%.*s incumple maxExclusive(%s)", (int)n, v, xsd_strings[sp->max_exc]);
            return 1;
        }
        if (sp->flags & (XF_TOTAL | XF_FRACTION)) {
            int64_t frac = dv.exp < 0 ? -dv.exp : 0;
            if ((sp->flags & XF_TOTAL) && (int64_t)dv.ndig > sp->total_digits) {
                snprintf(c->tmp, sizeof(c->tmp), "%.*s excede totalDigits(%lld)", (int)n, v, (long long)sp->total_digits);
                return 1;
            }
            if ((sp->flags & XF_FRACTION) && frac > sp->fraction_digits) {
                snprintf(c->tmp, sizeof(c->tmp), "%.*s excede fractionDigits(%lld)", (int)n, v, (long long)sp->fraction_digits);
                return 1;
            }
        }
    }
    return 0;
}

/* ------------------------------------------------------------------------------------------ */
/* Entidades XML                                                                               */
/* ------------------------------------------------------------------------------------------ */

enum { XE_OK = 0, XE_BARE = 1, XE_UNDEFINED = 2, XE_BADCHAR = 3 };

/* Analiza la referencia que empieza en s[i] == '&'.
 * Equivale a la regex &(#x[0-9A-Fa-f]+|#[0-9]+|[A-Za-z_:][A-Za-z0-9_:.-]*); del lexer Python. */
static int xsd_entity_scan(const uint8_t *s, uint32_t n, uint32_t i, uint32_t *reflen, uint32_t *value) {
    uint32_t j = i + 1, a;
    uint64_t cp = 0;
    *reflen = 1; *value = 0;
    if (j < n && s[j] == '#') {
        int hex = (j + 1 < n && s[j + 1] == 'x');
        uint32_t k = hex ? j + 2 : j + 1;
        a = k;
        if (hex) {
            while (k < n && ((s[k] >= '0' && s[k] <= '9') || (s[k] >= 'a' && s[k] <= 'f') || (s[k] >= 'A' && s[k] <= 'F'))) {
                uint32_t dgt = (s[k] <= '9') ? (uint32_t)(s[k] - '0') : (uint32_t)((s[k] | 0x20) - 'a' + 10);
                if (cp < 0x10000000000ULL) cp = cp * 16 + dgt;
                k++;
            }
        } else {
            while (k < n && s[k] >= '0' && s[k] <= '9') {
                if (cp < 0x10000000000ULL) cp = cp * 10 + (uint32_t)(s[k] - '0');
                k++;
            }
        }
        if (k == a || k >= n || s[k] != ';') return XE_BARE;
        *reflen = k + 1 - i;
        if (cp == 0x9 || cp == 0xA || cp == 0xD || (cp >= 0x20 && cp <= 0xD7FF) ||
            (cp >= 0xE000 && cp <= 0xFFFD) || (cp >= 0x10000 && cp <= 0x10FFFF)) { *value = (uint32_t)cp; return XE_OK; }
        *value = (uint32_t)(cp > 0xFFFFFFFFULL ? 0xFFFFFFFFULL : cp);
        return XE_BADCHAR;
    }
    if (j < n && ((s[j] >= 'A' && s[j] <= 'Z') || (s[j] >= 'a' && s[j] <= 'z') || s[j] == '_' || s[j] == ':')) {
        uint32_t k = j + 1;
        while (k < n && ((s[k] >= 'A' && s[k] <= 'Z') || (s[k] >= 'a' && s[k] <= 'z') || (s[k] >= '0' && s[k] <= '9') ||
                         s[k] == '_' || s[k] == ':' || s[k] == '.' || s[k] == '-')) k++;
        if (k >= n || s[k] != ';') return XE_BARE;
        *reflen = k + 1 - i;
        {
            uint32_t len = k - j;
            const uint8_t *nm = s + j;
            if (len == 2 && nm[0] == 'l' && nm[1] == 't') { *value = '<'; return XE_OK; }
            if (len == 2 && nm[0] == 'g' && nm[1] == 't') { *value = '>'; return XE_OK; }
            if (len == 3 && memcmp(nm, "amp", 3) == 0) { *value = '&'; return XE_OK; }
            if (len == 4 && memcmp(nm, "quot", 4) == 0) { *value = '"'; return XE_OK; }
            if (len == 4 && memcmp(nm, "apos", 4) == 0) { *value = '\''; return XE_OK; }
        }
        return XE_UNDEFINED;
    }
    return XE_BARE;
}

/* Decodifica las entidades de un texto XML a UTF-8 en c->val. Devuelve la longitud o -1. */
static int64_t xsd_decode_entities(xsd_ctx_t *c, const uint8_t *s, uint32_t n) {
    uint32_t i = 0, o = 0;
    while (i < n) {
        if (o + 5 >= XSD_VAL_MAX) return -1;
        if (s[i] == '&') {
            uint32_t reflen, value;
            if (xsd_entity_scan(s, n, i, &reflen, &value) == XE_OK) {
                o += xsd_encode(value, c->val + o);
                i += reflen;
                continue;
            }
        }
        c->val[o++] = (char)s[i++];
    }
    c->val[o] = 0;
    return (int64_t)o;
}

/* Valor lógico de un token TEXT (valor_texto_xml) o STRING (valor_atributo_xml). */
static int64_t xsd_token_value(xsd_ctx_t *c, int is_string, uint64_t start, uint32_t len) {
    const uint8_t *s = c->doc + (start - c->base);
    if (is_string) return xsd_decode_entities(c, s + 1, len >= 2 ? len - 2 : 0);
    if (len >= 12 && memcmp(s, "<![CDATA[", 9) == 0 && memcmp(s + len - 3, "]]>", 3) == 0) {
        uint32_t inner = len - 12;
        if (inner + 1 >= XSD_VAL_MAX) return -1;
        memcpy(c->val, s + 9, inner);
        c->val[inner] = 0;
        return (int64_t)inner;
    }
    return xsd_decode_entities(c, s, len);
}

/* ------------------------------------------------------------------------------------------ */
/* Errores y mensajes                                                                          */
/* ------------------------------------------------------------------------------------------ */

static void xsd_fail(xsd_ctx_t *c, int code, int stage, uint64_t offset, uint32_t line, uint32_t col, const char *msg) {
    if (c->failed) return;
    c->failed = 1;
    c->res.accepted = 0;
    c->res.code = code;
    c->res.stage = stage;
    c->res.error_offset = offset;
    c->res.error_line = line;
    c->res.error_col = col;
    snprintf(c->res.message, sizeof(c->res.message), "%s", msg ? msg : "Error");
}

static void xsd_path(const xsd_ctx_t *c, char *out, size_t cap) {
    size_t len = 0;
    uint32_t i;
    if (cap == 0) return;
    out[0] = 0;
    if (c->sp == 0) { xsd_appendf(out, cap, &len, "/"); return; }
    for (i = 0; i < c->sp; i++)
        xsd_appendf(out, cap, &len, "/%.*s", (int)c->stack[i].name_len, c->names + c->stack[i].name_off);
}

static void xsd_note_error(xsd_ctx_t *c, uint64_t off, uint32_t line, uint32_t col, const char *tok, size_t toklen) {
    if (c->have_err) return;
    c->have_err = 1;
    c->err_off = off;
    c->err_line = line;
    c->err_col = col;
    xsd_path(c, c->err_ptr, sizeof(c->err_ptr));
    snprintf(c->err_tok, sizeof(c->err_tok), "%.*s", (int)(toklen < 63 ? toklen : 63), tok);
}

static void xsd_violate(xsd_ctx_t *c, uint64_t off, uint32_t line, uint32_t col, const char *lex, size_t lexlen, const char *text) {
    char path[300];
    c->weight++;
    xsd_path(c, path, sizeof(path));
    if (c->viol_len) xsd_appendf(c->viol, sizeof(c->viol), &c->viol_len, "; ");
    xsd_appendf(c->viol, sizeof(c->viol), &c->viol_len, "[%u:%u en '%s'] %s", line, col, path, text);
    xsd_note_error(c, off, line, col, lex, lexlen);
}

/* ------------------------------------------------------------------------------------------ */
/* Simulación del DPDA                                                                         */
/* ------------------------------------------------------------------------------------------ */

static const xsd_trans_t *xsd_select(const xsd_ctx_t *c, int state, int ttype, const char *lex, uint32_t lexlen) {
    uint32_t off = xsd_state_off[state], cnt = xsd_state_len[state], i;
    const char *colon;
    const char *local;
    uint32_t locallen;
    if (ttype != XT_NAME) {
        for (i = 0; i < cnt; i++) if (xsd_trans[off + i].token == ttype) return &xsd_trans[off + i];
        return NULL;
    }
    (void)c;
    colon = memchr(lex, ':', lexlen);
    local = colon ? colon + 1 : lex;
    locallen = (uint32_t)(lexlen - (uint32_t)(local - lex));
    for (i = 0; i < cnt; i++) {
        const xsd_trans_t *t = &xsd_trans[off + i];
        if (t->token == XT_NAME && t->key_kind == XK_EXACT && xsd_str_eq(lex, lexlen, t->key_str_id)) return t;
    }
    for (i = 0; i < cnt; i++) {
        const xsd_trans_t *t = &xsd_trans[off + i];
        if (t->token == XT_NAME && t->key_kind == XK_EXACT && xsd_str_eq(local, locallen, t->key_str_id)) return t;
    }
    for (i = 0; i < cnt; i++) {
        const xsd_trans_t *t = &xsd_trans[off + i];
        if (t->token == XT_NAME && t->key_kind == XK_PREFIX && t->key_str_id >= 0 &&
            lexlen >= xsd_string_len[t->key_str_id] && memcmp(lex, xsd_strings[t->key_str_id], xsd_string_len[t->key_str_id]) == 0) return t;
    }
    for (i = 0; i < cnt; i++) {
        const xsd_trans_t *t = &xsd_trans[off + i];
        if (t->token == XT_NAME && t->key_kind == XK_NONE) return t;
    }
    return NULL;
}

static int xsd_cmp_str(const void *a, const void *b) {
    return strcmp((const char *)a, (const char *)b);
}

static void xsd_expected(const xsd_ctx_t *c, int state, char *out, size_t cap) {
    static char items[XSD_EXPECT_MAX][80];
    uint32_t off = xsd_state_off[state], cnt = xsd_state_len[state], i, n = 0, k;
    size_t len = 0;
    (void)c;
    for (i = 0; i < cnt && n < XSD_EXPECT_MAX; i++) {
        const xsd_trans_t *t = &xsd_trans[off + i];
        if (t->key_kind != XK_NONE && t->key_str_id >= 0)
            snprintf(items[n], sizeof(items[n]), "%s[%.*s%s]", xsd_token_names[t->token], (int)xsd_string_len[t->key_str_id],
                     xsd_strings[t->key_str_id], t->key_kind == XK_PREFIX ? "*" : "");
        else
            snprintf(items[n], sizeof(items[n]), "%s", xsd_token_names[t->token]);
        n++;
    }
    qsort(items, n, sizeof(items[0]), xsd_cmp_str);
    out[0] = 0;
    for (k = 0; k < n; k++) {
        if (k && strcmp(items[k], items[k - 1]) == 0) continue;
        xsd_appendf(out, cap, &len, "%s%s", len ? ", " : "", items[k]);
    }
}

/* Procesa un token del flujo de entrada del DPDA. */
static void xsd_step(xsd_ctx_t *c, int ttype, uint64_t start, uint32_t len, uint32_t line, uint32_t col) {
    const char *lex = (const char *)c->doc + (start - c->base);
    const xsd_trans_t *ch;
    uint32_t p;
    xsd_frame_t *top;
    char ctxname[200];
    int has_ctx;

    if (c->dpda_failed) return;
    ch = xsd_select(c, c->state, ttype, lex, len);
    if (ch == NULL) {
        char expected[700], path[300];
        size_t sl = 0;
        c->weight++;
        c->dpda_failed = 1;
        xsd_path(c, path, sizeof(path));
        xsd_expected(c, c->state, expected, sizeof(expected));
        c->smsg[0] = 0;
        xsd_appendf(c->smsg, sizeof(c->smsg), &sl, "Error estructural en %u:%u (%s): token inesperado %s", line, col, path, xsd_token_names[ttype]);
        if (len) xsd_appendf(c->smsg, sizeof(c->smsg), &sl, " ('%.*s')", (int)len, lex);
        if (expected[0]) xsd_appendf(c->smsg, sizeof(c->smsg), &sl, "; se esperaba alguno de: %s", expected);
        xsd_note_error(c, start, line, col, lex, len);
        return;
    }
    c->transition_count++;
    top = c->sp ? &c->stack[c->sp - 1] : NULL;
    has_ctx = ch->name_str_id >= 0;
    ctxname[0] = 0;
    if (has_ctx) snprintf(ctxname, sizeof(ctxname), "atributo @%.*s: ", (int)xsd_string_len[ch->name_str_id], xsd_strings[ch->name_str_id]);

    for (p = 0; p < ch->pred_len; p++) {
        const xsd_pred_t *pr = &xsd_preds[ch->pred_offset + p];
        switch (pr->kind) {
        case XP_SIMPLE_TYPE: {
            int64_t vn = xsd_token_value(c, ttype == XT_STRING, start, len);
            if (vn < 0) { xsd_fail(c, DPDA_ERR_RESOURCE, DPDA_STAGE_RESOURCE, start, line, col, "Valor demasiado grande"); c->dpda_failed = 1; return; }
            if (xsd_check_simple(c, pr->a, c->val, (uint32_t)vn)) {
                char text[1100];
                snprintf(text, sizeof(text), "%s%s", has_ctx ? ctxname : "valor: ", c->tmp);
                xsd_violate(c, start, line, col, lex, len, text);
            }
            break;
        }
        case XP_SIMPLE_EMPTY:
            c->val[0] = 0;
            if (xsd_check_simple(c, pr->a, c->val, 0)) {
                char text[1100];
                snprintf(text, sizeof(text), "contenido vacío no válido: %s", c->tmp);
                xsd_violate(c, start, line, col, lex, len, text);
            }
            break;
        case XP_CLOSE_NAME:
            if (top == NULL || top->name_len != len || memcmp(c->names + top->name_off, lex, len) != 0) {
                char text[500];
                if (top) snprintf(text, sizeof(text), "la etiqueta de cierre </%.*s> no coincide con <%.*s>", (int)len, lex, (int)top->name_len, c->names + top->name_off);
                else snprintf(text, sizeof(text), "la etiqueta de cierre </%.*s> no coincide con <?>", (int)len, lex);
                xsd_violate(c, start, line, col, lex, len, text);
            }
            break;
        case XP_REQ_ATTRS: {
            const xsd_range_t *rm = &xsd_reqmaps[pr->a];
            uint64_t mask = top ? top->mask : 0;
            char text[600];
            size_t tl = 0;
            uint32_t k, missing = 0;
            xsd_appendf(text, sizeof(text), &tl, "faltan atributos obligatorios: ");
            for (k = 0; k < rm->len; k++) {
                const xsd_req_entry_t *e = &xsd_req_entries[rm->offset + k];
                if (!(mask & e->bit)) {
                    xsd_appendf(text, sizeof(text), &tl, "%s@%.*s", missing ? ", " : "", (int)xsd_string_len[e->name_str_id], xsd_strings[e->name_str_id]);
                    missing++;
                }
            }
            if (missing) xsd_violate(c, start, line, col, lex, len, text);
            break;
        }
        case XP_ALL_REQUIRED: {
            const xsd_range_t *rm = &xsd_reqmaps[pr->a];
            uint64_t mask = top ? top->all_mask : 0;
            if (!(pr->b && mask == 0)) {
                char text[600];
                size_t tl = 0;
                uint32_t k, missing = 0;
                xsd_appendf(text, sizeof(text), &tl, "faltan elementos obligatorios en <all>: ");
                for (k = 0; k < rm->len; k++) {
                    const xsd_req_entry_t *e = &xsd_req_entries[rm->offset + k];
                    if (!(mask & e->bit)) {
                        xsd_appendf(text, sizeof(text), &tl, "%s<%.*s>", missing ? ", " : "", (int)xsd_string_len[e->name_str_id], xsd_strings[e->name_str_id]);
                        missing++;
                    }
                }
                if (missing) xsd_violate(c, start, line, col, lex, len, text);
            }
            break;
        }
        case XP_FAIL:
            xsd_violate(c, start, line, col, lex, len, xsd_strings[pr->a]);
            break;
        default:
            break;
        }
    }

    if (ch->stack_op == XO_PUSH) {
        if (c->sp >= XSD_STACK_MAX) {
            c->weight++;
            c->dpda_failed = 1;
            snprintf(c->smsg, sizeof(c->smsg), "Error estructural en %u:%u: profundidad máxima de pila (%u) excedida", line, col, XSD_STACK_MAX);
            xsd_note_error(c, start, line, col, lex, len);
            return;
        }
        if (ch->all_bit && top != NULL) {
            if (top->all_mask & ch->all_bit) {
                char text[500];
                snprintf(text, sizeof(text), "el elemento <%.*s> aparece más de una vez dentro de <all>", (int)xsd_string_len[ch->name_str_id], xsd_strings[ch->name_str_id]);
                xsd_violate(c, start, line, col, lex, len, text);
            }
            top->all_mask |= ch->all_bit;
        }
        if (c->names_len + len > XSD_NAMES_MAX) {
            c->weight++;
            c->dpda_failed = 1;
            snprintf(c->smsg, sizeof(c->smsg), "Error estructural en %u:%u: nombres de elementos abiertos demasiado largos", line, col);
            xsd_note_error(c, start, line, col, lex, len);
            return;
        }
        memcpy(c->names + c->names_len, lex, len);
        c->stack[c->sp].name_off = c->names_len;
        c->stack[c->sp].name_len = len;
        c->names_len += len;
        c->stack[c->sp].ret = ch->ret_state;
        c->stack[c->sp].mask = 0;
        c->stack[c->sp].all_mask = 0;
        c->sp++;
        if (c->sp > c->max_stack) c->max_stack = c->sp;
        c->state = ch->dst;
    } else if (ch->stack_op == XO_POP) {
        if (c->sp == 0) {
            c->weight++;
            c->dpda_failed = 1;
            snprintf(c->smsg, sizeof(c->smsg), "Error estructural en %u:%u: pila vacía", line, col);
            xsd_note_error(c, start, line, col, lex, len);
            return;
        }
        c->sp--;
        c->names_len = c->stack[c->sp].name_off;
        c->state = c->stack[c->sp].ret;
    } else if (ch->stack_op == XO_UPDATE_MASK) {
        if (top != NULL) {
            if (top->mask & ch->bit) {
                char text[300];
                snprintf(text, sizeof(text), "atributo duplicado @%.*s", (int)xsd_string_len[ch->name_str_id], xsd_strings[ch->name_str_id]);
                xsd_violate(c, start, line, col, lex, len, text);
            }
            top->mask |= ch->bit;
        }
        c->state = ch->dst;
    } else {
        c->state = ch->dst;
    }
    c->states_visited++;
}

/* ------------------------------------------------------------------------------------------ */
/* Lexer XML dirigido por las tablas AFD (Maximal Munch + modo pánico)                          */
/* ------------------------------------------------------------------------------------------ */

static int xsd_is_tag_delim(uint32_t cp) {
    return cp == ' ' || cp == '\t' || cp == '\r' || cp == '\n' || cp == '>' || cp == '<' || cp == '=' || cp == '/' || cp == 4u;
}

/* Decodificación para streaming sobre la ventana (n = bytes de la ventana, pos relativo a ella).
 * Devuelve 1 = carácter completo, 0 = UTF-8 inválido, 2 = secuencia incompleta (faltan bytes). */
static int xsd_decode_s(const uint8_t *s, uint64_t n, uint64_t pos, int final, uint32_t *cp, uint32_t *len) {
    uint8_t b, lo2 = 0x80, hi2 = 0xBF;
    uint32_t need, k;
    if (pos >= n) {
        if (!final) return 2;
        *cp = 4u; *len = 1u;
        return 1;
    }
    if (xsd_decode(s, n, pos, cp, len)) return 1;
    if (final) return 0;
    b = s[pos];
    if (b >= 0xC2 && b <= 0xDF) need = 1;
    else if (b >= 0xE0 && b <= 0xEF) { need = 2; if (b == 0xE0) lo2 = 0xA0; if (b == 0xED) hi2 = 0x9F; }
    else if (b >= 0xF0 && b <= 0xF4) { need = 3; if (b == 0xF0) lo2 = 0x90; if (b == 0xF4) hi2 = 0x8F; }
    else return 0;
    if (pos + need < n) return 0; /* completa pero inválida */
    for (k = 1; pos + k < n; k++) {
        uint8_t c = s[pos + k];
        if (k == 1) { if (c < lo2 || c > hi2) return 0; }
        else if (c < 0x80 || c > 0xBF) return 0;
    }
    return 2;
}

static int xsd_dec_abs(const xsd_ctx_t *c, uint64_t abs, int final, uint32_t *cp, uint32_t *len) {
    return xsd_decode_s(c->doc, c->doc_len - c->base, abs - c->base, final, cp, len);
}

static void xsd_advance(const xsd_ctx_t *c, uint64_t from, uint64_t to, uint32_t *line, uint32_t *col) {
    uint64_t i = from, n = c->doc_len - c->base;
    while (i < to) {
        uint32_t cp, len;
        if (!xsd_decode(c->doc, n, i - c->base, &cp, &len)) { i++; continue; }
        if (cp == '\n') { (*line)++; *col = 1; } else (*col)++;
        i += len;
    }
}

static void xsd_lex_error(xsd_ctx_t *c, uint64_t off, uint32_t line, uint32_t col, const char *msg) {
    if (c->lex_failed) return;
    c->lex_failed = 1;
    c->lex_off = off;
    c->lex_line = line;
    c->lex_col = col;
    snprintf(c->lex_msg, sizeof(c->lex_msg), "%s", msg);
}

/* Validación de entidades de un token TEXT (no CDATA) o STRING. */
static void xsd_check_entities(xsd_ctx_t *c, int ttype, uint64_t start, uint32_t len, uint32_t line, uint32_t col) {
    const uint8_t *s = c->doc + (start - c->base);
    uint32_t i;
    if (c->lex_failed) return;
    if (ttype == XT_TEXT && len >= 9 && memcmp(s, "<![CDATA[", 9) == 0) return;
    for (i = 0; i < len; i++) {
        uint32_t reflen, value;
        int kind;
        if (s[i] != '&') continue;
        kind = xsd_entity_scan(s, len, i, &reflen, &value);
        if (kind == XE_OK) { i += reflen - 1; continue; }
        {
            uint32_t l = line, cc = col;
            char msg[400];
            xsd_advance(c, start, start + i, &l, &cc);
            if (kind == XE_BARE) {
                snprintf(msg, sizeof(msg), "El carácter '&' debe escribirse como '&amp;' (referencia de entidad incompleta)");
            } else if (kind == XE_BADCHAR) {
                snprintf(msg, sizeof(msg), "Referencia de carácter inválida '%.*s': U+%X no es un carácter XML", (int)reflen, (const char *)s + i, value);
            } else {
                snprintf(msg, sizeof(msg), "Entidad no definida '%.*s': solo existen &lt; &gt; &amp; &quot; &apos; y las referencias numéricas (&#65; o &#x41;)", (int)reflen, (const char *)s + i);
            }
            xsd_lex_error(c, start + i, l, cc, msg);
            return;
        }
    }
}

/* Validación incremental de UTF-8 de los bytes nuevos de la ventana. */
static void xsd_u8_scan(xsd_ctx_t *c, int final) {
    uint64_t n = c->doc_len - c->base;
    while (!c->u8_bad && c->u8_pos < c->doc_len) {
        uint32_t cp, len;
        int rc = xsd_decode_s(c->doc, n, c->u8_pos - c->base, final, &cp, &len);
        if (rc == 2) return;
        if (rc == 0) {
            c->u8_bad = 1;
            c->u8_bad_off = c->u8_pos;
            c->u8_bad_line = c->u8_line;
            c->u8_bad_col = c->u8_col;
            return;
        }
        if (cp == '\n') { c->u8_line++; c->u8_col = 1; } else c->u8_col++;
        c->u8_pos += len;
    }
}

static void xsd_check_limits(xsd_ctx_t *c, uint64_t off, uint32_t line, uint32_t col) {
    if (c->max_tokens > 0 && c->token_count > c->max_tokens)
        xsd_fail(c, DPDA_ERR_TOKEN_LIMIT, DPDA_STAGE_RESOURCE, off, line, col, "Límite de tokens excedido");
    if (c->max_micros > 0 && (c->token_count & 1023ULL) == 0) {
        uint64_t now = xsd_now_ns();
        if (now - c->start_ns > c->max_micros * 1000ULL)
            xsd_fail(c, DPDA_ERR_TIMEOUT, DPDA_STAGE_RESOURCE, off, line, col, "Tiempo de validación excedido");
    }
}

/* Descarta de la ventana lo ya consumido (todo lo anterior al token en curso). */
static void xsd_compact(xsd_ctx_t *c) {
    uint64_t keep = c->lx_pos;
    uint64_t drop;
    if (c->u8_pos < keep) keep = c->u8_pos;
    if (keep > c->doc_len) keep = c->doc_len;
    drop = keep - c->base;
    if (drop) {
        memmove(c->doc, c->doc + drop, (size_t)(c->doc_len - keep));
        c->base = keep;
    }
}

/* Lexer reanudable: consume todo lo decidible de la ventana. Con final=0 se detiene cuando
 * necesita más bytes para decidir (el estado del AFD queda guardado); con final=1 cierra el flujo. */
static void xsd_pump(xsd_ctx_t *c, int final) {
    for (;;) {
        if (c->failed || c->lx_phase == LXP_DONE) return;
        if (c->lx_phase == LXP_NEW) {
            if (c->lx_pos > c->doc_len) { c->lx_phase = LXP_DONE; return; }
            c->m_state = 0;
            c->m_i = c->lx_pos;
            c->m_last_tok = -1;
            c->m_last_end = 0;
            c->lx_phase = LXP_MUNCH;
        }
        if (c->lx_phase == LXP_MUNCH) {
            const int8_t *next = c->lx_tag_mode ? xsd_lex_t_next : xsd_lex_c_next;
            const int8_t *fin = c->lx_tag_mode ? xsd_lex_t_tok : xsd_lex_c_tok;
            while (c->m_i <= c->doc_len) {
                uint32_t cp, len;
                int rc, nx;
                rc = xsd_dec_abs(c, c->m_i, final, &cp, &len);
                if (rc == 2) return; /* faltan bytes: se reanuda en el próximo bloque */
                if (rc == 0) break;
                nx = next[c->m_state * XSD_NSYM + xsd_sym(cp)];
                if (nx < 0) break;
                c->m_state = nx;
                c->m_i += len;
                if (fin[nx] >= 0) { c->m_last_tok = fin[nx]; c->m_last_end = c->m_i; }
            }
            if (c->m_last_tok < 0) {
                uint32_t cp = 0, len = 1;
                xsd_dec_abs(c, c->lx_pos, 1, &cp, &len);
                c->p_fin = c->lx_pos + len;
                if (c->lx_tag_mode) c->p_kind = (cp == '"' || cp == '\'') ? 0 : 1;
                else c->p_kind = 2;
                c->lx_phase = LXP_PANIC;
            } else {
                uint64_t pos = c->lx_pos, end = c->m_last_end;
                int tok = c->m_last_tok;
                uint64_t lex_end = end > c->doc_len ? c->doc_len : end;
                uint32_t len = (uint32_t)(lex_end - pos);
                uint32_t tl = c->lx_line, tc = c->lx_col;
                if (tok == XT_TEXT || tok == XT_STRING) xsd_check_entities(c, tok, pos, len, tl, tc);
                xsd_advance(c, pos, end, &c->lx_line, &c->lx_col);
                if (tok == XT_LT || tok == XT_LT_SLASH) c->lx_tag_mode = 1;
                else if (tok == XT_GT || tok == XT_SLASH_GT) c->lx_tag_mode = 0;
                if (tok != XT_PI && tok != XT_EOF && tok != XT_WS && tok != XT_COMMENT) {
                    c->token_count++;
                    xsd_check_limits(c, pos, tl, tc);
                    c->last_line = tl;
                    c->last_col = tc;
                    xsd_step(c, tok, pos, len, tl, tc);
                }
                c->lx_pos = end;
                c->lx_phase = LXP_NEW;
                continue;
            }
        }
        if (c->lx_phase == LXP_PANIC) {
            uint64_t pos = c->lx_pos, fin;
            char msg[400], rv[300];
            while (c->p_fin <= c->doc_len) {
                uint32_t cp, len;
                int rc, stop;
                rc = xsd_dec_abs(c, c->p_fin, final, &cp, &len);
                if (rc == 2) return;
                if (rc == 0) break;
                if (c->p_kind == 0) stop = (cp == '\n' || cp == '\r' || cp == 4u);
                else if (c->p_kind == 1) stop = xsd_is_tag_delim(cp);
                else stop = (cp == '<' || cp == 4u);
                if (stop) break;
                c->p_fin += len;
            }
            fin = c->p_fin > c->doc_len ? c->doc_len : c->p_fin;
            xsd_repr(rv, sizeof(rv), (const char *)c->doc + (pos - c->base), (size_t)(fin - pos));
            snprintf(msg, sizeof(msg), "Fragmento léxico inválido %s", rv);
            xsd_lex_error(c, pos, c->lx_line, c->lx_col, msg);
            xsd_advance(c, pos, fin, &c->lx_line, &c->lx_col);
            if (fin == pos) { c->lx_phase = LXP_DONE; return; }
            c->lx_pos = fin;
            c->lx_phase = LXP_NEW;
        }
    }
}

static void xsd_fill_result(xsd_ctx_t *c) {
    c->res.weight = (int32_t)c->weight;
    c->res.bytes_consumed = c->total_fed;
    c->res.token_count = c->token_count;
    c->res.transition_count = c->transition_count;
    c->res.max_stack = c->max_stack;
    c->res.states_visited = c->states_visited;
}

static void xsd_finalize(xsd_ctx_t *c) {
    int accepted;
    xsd_u8_scan(c, 1);
    if (c->u8_bad) {
        c->res.accepted = 0;
        c->res.code = DPDA_ERR_LEXICAL;
        c->res.stage = DPDA_STAGE_LEXICAL;
        c->failed = 0;
        c->weight = 1;
        c->token_count = c->transition_count = c->states_visited = c->max_stack = 0;
        c->res.error_offset = c->u8_bad_off;
        c->res.error_line = c->u8_bad_line;
        c->res.error_col = c->u8_bad_col;
        snprintf(c->res.message, sizeof(c->res.message), "Error léxico en payload (%u:%u): Secuencia UTF-8 inválida", c->u8_bad_line, c->u8_bad_col);
        snprintf(c->res.token, sizeof(c->res.token), "%s", "");
        xsd_fill_result(c);
        return;
    }
    xsd_pump(c, 1);
    if (c->failed) { xsd_fill_result(c); return; }
    if (c->lex_failed) {
        c->res.accepted = 0;
        c->res.code = DPDA_ERR_LEXICAL;
        c->res.stage = DPDA_STAGE_LEXICAL;
        c->weight = 1;
        c->res.error_offset = c->lex_off;
        c->res.error_line = c->lex_line;
        c->res.error_col = c->lex_col;
        snprintf(c->res.message, sizeof(c->res.message), "Error léxico en payload (%u:%u): %s", c->lex_line, c->lex_col, c->lex_msg);
        snprintf(c->res.token, sizeof(c->res.token), "%s", "");
        xsd_fill_result(c);
        return;
    }
    if (!c->dpda_failed) {
        /* EOF sintético con la posición del último token significativo */
        xsd_step(c, XT_EOF, c->doc_len, 0, c->last_line, c->last_col);
    }
    if (c->dpda_failed) {
        c->res.accepted = 0;
        c->res.code = c->failed ? c->res.code : DPDA_ERR_STRUCTURAL;
        c->res.stage = DPDA_STAGE_DPDA;
        snprintf(c->res.message, sizeof(c->res.message),
                 "Payload rechazado por el DPDA (violaciones acumuladas = %llu). | %s", (unsigned long long)c->weight, c->smsg);
    } else {
        accepted = (c->state == XSD_ACCEPT);
        if (!accepted) {
            c->weight++;
            if (c->viol_len) xsd_appendf(c->viol, sizeof(c->viol), &c->viol_len, "; ");
            xsd_appendf(c->viol, sizeof(c->viol), &c->viol_len, "el documento terminó antes de alcanzar el estado de aceptación");
        }
        if (accepted && c->weight == 0) {
            c->res.accepted = 1;
            c->res.code = DPDA_OK;
            c->res.stage = DPDA_STAGE_DPDA;
            snprintf(c->res.message, sizeof(c->res.message), "Payload conforme con el esquema (peso tropical = 0).");
        } else {
            c->res.accepted = 0;
            c->res.code = DPDA_ERR_SCHEMA;
            c->res.stage = DPDA_STAGE_DPDA;
            snprintf(c->res.message, sizeof(c->res.message),
                     "Payload rechazado por el DPDA (violaciones acumuladas = %llu). | %s", (unsigned long long)c->weight, c->viol);
        }
    }
    if (c->have_err) {
        c->res.error_offset = c->err_off;
        c->res.error_line = c->err_line;
        c->res.error_col = c->err_col;
        snprintf(c->res.pointer, sizeof(c->res.pointer), "%s", c->err_ptr);
        snprintf(c->res.token, sizeof(c->res.token), "%s", c->err_tok);
    } else {
        snprintf(c->res.pointer, sizeof(c->res.pointer), "/");
    }
    xsd_fill_result(c);
}

/* ------------------------------------------------------------------------------------------ */
/* ABI (la misma que el backend de JSON)                                                        */
/* ------------------------------------------------------------------------------------------ */

static void xsd_reset(xsd_ctx_t *c, uint64_t max_bytes, uint64_t max_tokens, uint64_t max_micros) {
    memset(c, 0, offsetof(xsd_ctx_t, val));
    c->max_bytes = max_bytes;
    c->max_tokens = max_tokens;
    c->max_micros = max_micros;
    c->start_ns = xsd_now_ns();
    c->state = XSD_INITIAL;
    c->lx_phase = LXP_NEW;
    c->lx_line = c->lx_col = 1;
    c->u8_line = c->u8_col = 1;
    c->last_line = c->last_col = 1;
    c->res.stage = DPDA_STAGE_DPDA;
    c->res.code = DPDA_OK;
    c->res.error_line = 1;
    c->res.error_col = 1;
    c->res.max_stack = 0;
}

uint32_t dpda_abi_version(void) { return DPDA_ABI_VERSION; }

dpda_ctx_t *dpda_create(uint32_t max_stack, uint64_t max_bytes, uint64_t max_tokens, uint64_t max_micros) {
    (void)max_stack;
    xsd_reset(&xsd_g, max_bytes, max_tokens, max_micros);
    return &xsd_g;
}

void dpda_destroy(dpda_ctx_t *ctx) { (void)ctx; }

int dpda_feed(dpda_ctx_t *ctx, const uint8_t *data, uint32_t len) {
    if (ctx == NULL) return DPDA_ERR_INTERNAL;
    if (ctx->failed || ctx->finished) return ctx->res.code;
    if (ctx->max_bytes > 0 && ctx->total_fed + len > ctx->max_bytes) {
        xsd_fail(ctx, DPDA_ERR_SIZE, DPDA_STAGE_RESOURCE, ctx->total_fed, 1, 1, "Tamaño de payload excedido");
        xsd_fill_result(ctx);
        return ctx->res.code;
    }
    ctx->total_fed += len;
    if (ctx->u8_bad) return DPDA_OK; /* el veredicto ya es léxico: se ignora el resto */
    while (len > 0) {
        uint64_t wl = ctx->doc_len - ctx->base, room;
        uint32_t n;
        if (wl >= XSD_WIN_MAX) {
            xsd_compact(ctx);
            wl = ctx->doc_len - ctx->base;
            if (wl >= XSD_WIN_MAX) {
                xsd_fail(ctx, DPDA_ERR_SIZE, DPDA_STAGE_RESOURCE, ctx->lx_pos, ctx->lx_line, ctx->lx_col,
                         "Token demasiado largo para la ventana de streaming");
                xsd_fill_result(ctx);
                return ctx->res.code;
            }
        }
        room = XSD_WIN_MAX - wl;
        n = len < room ? len : (uint32_t)room;
        memcpy(ctx->doc + wl, data, n);
        ctx->doc_len += n;
        data += n;
        len -= n;
        xsd_u8_scan(ctx, 0);
        if (ctx->u8_bad) return DPDA_OK;
        xsd_pump(ctx, 0);
        if (ctx->failed) {
            xsd_fill_result(ctx);
            return ctx->res.code;
        }
    }
    return DPDA_OK;
}

int dpda_finish(dpda_ctx_t *ctx) {
    if (ctx == NULL) return DPDA_ERR_INTERNAL;
    if (ctx->finished) return ctx->res.code;
    ctx->finished = 1;
    if (!ctx->failed) xsd_finalize(ctx);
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
