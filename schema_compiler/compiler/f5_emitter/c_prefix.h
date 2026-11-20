/*
 * Prefix común del backend C99 generado por Fase 5.
 * Los tipos de tabla son compartidos por el emisor y el runtime.
 */
#ifndef DPDA_C_PREFIX_H
#define DPDA_C_PREFIX_H

#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <time.h>

#define DPDA_ABI_VERSION 1u
#define DPDA_TOKEN_MAX 65536u
#define DPDA_KEY_MAX 96u
#define DPDA_MAX_PRESENT 64u
#define DPDA_HASH_DEPTH 64u
#define DPDA_UNIQUE_SLOTS 256u
#define DPDA_MAX_SCOPES 512u
#define DPDA_SCOPE_KEYS 64u
#define DPDA_MSG_MAX 512u
#define DPDA_PTR_MAX 256u

enum {
    DPDA_T_EOF = 0,
    DPDA_T_LBRACE = 1,
    DPDA_T_RBRACE = 2,
    DPDA_T_LBRACKET = 3,
    DPDA_T_RBRACKET = 4,
    DPDA_T_COLON = 5,
    DPDA_T_COMMA = 6,
    DPDA_T_STRING = 7,
    DPDA_T_NUMBER = 8,
    DPDA_T_TRUE = 9,
    DPDA_T_FALSE = 10,
    DPDA_T_NULL = 11
};

enum {
    DPDA_OP_TYPE_INTEGER = 1,
    DPDA_OP_CONST = 2,
    DPDA_OP_ENUM = 3,
    DPDA_OP_MIN = 4,
    DPDA_OP_MAX = 5,
    DPDA_OP_EX_MIN = 6,
    DPDA_OP_EX_MAX = 7,
    DPDA_OP_MULT_OF = 8,
    DPDA_OP_MIN_LEN = 9,
    DPDA_OP_MAX_LEN = 10,
    DPDA_OP_PATTERN = 11,
    DPDA_OP_REQ_MASK = 12,
    DPDA_OP_MIN_PROPS = 13,
    DPDA_OP_MAX_PROPS = 14,
    DPDA_OP_DEPENDENT_REQ = 15,
    DPDA_OP_MIN_ITEMS = 16,
    DPDA_OP_MAX_ITEMS = 17,
    DPDA_OP_UNIQUE_ITEMS = 18,
    DPDA_OP_COMB_ALL_OF = 19,
    DPDA_OP_COMB_ANY_OF = 20,
    DPDA_OP_COMB_ONE_OF = 21,
    DPDA_OP_COMB_NOT = 22
};

enum {
    DPDA_STACK_NONE = 0,
    DPDA_STACK_PUSH = 1,
    DPDA_STACK_POP = 2,
    DPDA_STACK_UPDATE_MASK = 3,
    DPDA_STACK_INC_AND_PUSH = 4,
    DPDA_STACK_RECORD_KEY = 5
};

enum {
    DPDA_SCALAR_NULL = 0,
    DPDA_SCALAR_BOOL = 1,
    DPDA_SCALAR_INT = 2,
    DPDA_SCALAR_FLOAT = 3,
    DPDA_SCALAR_STRING = 4
};

enum {
    DPDA_OK = 0,
    DPDA_ERR_LEXICAL = 1,
    DPDA_ERR_UTF8 = 2,
    DPDA_ERR_SYNTAX = 3,
    DPDA_ERR_STRUCTURAL = 4,
    DPDA_ERR_SCHEMA = 5,
    DPDA_ERR_STACK_OVERFLOW = 6,
    DPDA_ERR_SIZE = 7,
    DPDA_ERR_TIMEOUT = 8,
    DPDA_ERR_TOKEN_LIMIT = 9,
    DPDA_ERR_UNIQUE_LIMIT = 10,
    DPDA_ERR_INTERNAL = 11,
    DPDA_ERR_DUPLICATE_KEY = 12,
    DPDA_ERR_RESOURCE = 13
};

enum {
    DPDA_STAGE_LEXICAL = 0,
    DPDA_STAGE_SYNTAX = 1,
    DPDA_STAGE_DPDA = 2,
    DPDA_STAGE_RESOURCE = 3
};

typedef struct {
    uint32_t opcode;
    uint32_t operand_a;
    uint32_t operand_b;
    uint32_t cost;
    int16_t comb_id;
    int16_t branch_idx;
    int16_t parent_comb_id;
    int16_t parent_branch_idx;
    uint32_t violation_weight;
} dpda_pred_t;

typedef struct {
    uint32_t src;
    int32_t dst;
    int32_t key_str_id;
    uint32_t stack_arg;
    uint32_t base_weight;
    uint16_t kill_offset;
    uint16_t kill_len;
    uint16_t pred_offset;
    uint16_t pred_len;
    uint16_t mask_offset;
    uint16_t mask_len;
    uint64_t mask_val;
    uint8_t token;
    uint8_t consume;
    uint8_t stack_op;
    uint8_t track_unique;
    uint8_t mask_mode;
    uint8_t _pad[3];
} dpda_trans_t;

typedef struct {
    int16_t comb_id;
    uint16_t _pad;
    uint64_t kill_mask;
} dpda_kill_t;

typedef struct {
    int16_t comb_id;
    int16_t branch_idx;
    uint32_t _pad;
    uint64_t bit_mask;
} dpda_branch_update_t;

typedef struct {
    uint8_t kind;
    uint8_t _pad[7];
    int64_t int_val;
    double float_val;
    int32_t str_id;
    uint32_t _pad2;
} dpda_scalar_t;

typedef struct {
    int64_t mantissa;
    int32_t scale;
    uint32_t _pad;
} dpda_mult_of_t;

typedef struct {
    uint64_t target_mask;
    uint32_t pointer_str_id;
    uint16_t entries_offset;
    uint16_t entries_len;
} dpda_req_mask_t;

typedef struct {
    uint32_t key_str_id;
    uint32_t _pad;
    uint64_t bit_mask;
} dpda_req_entry_t;

typedef struct {
    uint32_t trigger_key_id;
    uint16_t req_keys_offset;
    uint16_t req_keys_len;
} dpda_dep_rule_t;

typedef struct {
    uint16_t num_states;
    uint16_t initial_state;
    uint16_t num_classes;
    uint16_t unicode_class;
    uint16_t extra_len;
    uint16_t _pad;
    const uint64_t *accept_mask;
    const uint16_t *ascii_to_class;
    const uint32_t *extra_codes;
    const uint16_t *extra_classes;
    const uint16_t *transitions;
} dpda_dfa_t;

typedef struct {
    int32_t accepted;
    int32_t code;
    int32_t stage;
    int32_t weight;
    uint64_t bytes_consumed;
    uint64_t token_count;
    uint64_t transition_count;
    uint64_t max_stack;
    uint64_t states_visited;
    uint64_t error_offset;
    uint32_t error_line;
    uint32_t error_col;
    char message[DPDA_MSG_MAX];
    char pointer[DPDA_PTR_MAX];
    char token[64];
} dpda_result_t;

#endif
