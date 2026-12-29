#ifndef SVRF_AST_FIELDS_H
#define SVRF_AST_FIELDS_H
#include "internal.h"

/* Only IfDef has shared slots. check_tables.py verifies the inherited prefix. */
static inline const Node *ast_field_owner(const V *value,Kind kind) {
    const Node *node=as_node(value);
    if (kind==N_IfDef) return is_control(value) ? node : NULL;
    return node && node->kind==kind ? node : NULL;
}

#define AST_FIELD(type, key, slot) \
    static inline V *type##_##key(const V *value) { \
        const Node *node=ast_field_owner(value,N_##type); \
        return node ? node->fields[slot] : NULL; \
    }
#include "numeric_fields.inc"
#include "pp_fields.inc"
#undef AST_FIELD

#endif
