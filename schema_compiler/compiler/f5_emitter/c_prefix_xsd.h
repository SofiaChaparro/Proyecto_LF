/*
 * Tipos de tabla del backend C99 para XSD (Fase 5, modo XSD).
 * Los constantes numéricas (XT_*, XO_*, XP_*, XB_*, XF_*) las emite c_emitter_xsd.py
 * a partir de dpda_lowering_xsd.py, que es la única fuente de verdad.
 */
#ifndef DPDA_C_PREFIX_XSD_H
#define DPDA_C_PREFIX_XSD_H

typedef struct {
    int32_t src;
    int32_t dst;
    int32_t key_str_id;
    int32_t name_str_id;
    int32_t ret_state;
    uint32_t pred_offset;
    uint16_t pred_len;
    uint8_t token;
    uint8_t key_kind;
    uint8_t stack_op;
    uint8_t _pad[3];
    uint64_t bit;
    uint64_t all_bit;
} xsd_trans_t;

typedef struct {
    uint32_t kind;
    uint32_t a;
    uint32_t b;
} xsd_pred_t;

typedef struct {
    int32_t base_str_id;
    uint8_t kind;
    uint8_t ws_mode;
    uint16_t _pad;
    int32_t lo_str_id;
    int32_t hi_str_id;
    uint32_t flags;
    int64_t length;
    int64_t min_length;
    int64_t max_length;
    int32_t min_inc;
    int32_t max_inc;
    int32_t min_exc;
    int32_t max_exc;
    int64_t total_digits;
    int64_t fraction_digits;
    int32_t fixed_str_id;
    uint32_t enum_offset;
    uint32_t enum_len;
    uint32_t groups_offset;
    uint32_t groups_len;
} xsd_spec_t;

typedef struct {
    uint32_t offset;
    uint32_t len;
} xsd_range_t;

typedef struct {
    int32_t name_str_id;
    int32_t _pad;
    uint64_t bit;
} xsd_req_entry_t;

#endif
