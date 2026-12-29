#include "typed_directives.h"

#define FAMILY(name) \
    static const DirectiveFamily family_##name={TF_##name,name##_head,parse_##name,validate_##name};
#include "typed_families.inc"
#undef FAMILY

static const DirectiveFamily *family_at(size_t index) {
    switch (index) {
#include "typed_heads.inc"
    default: return NULL;
    }
}

const DirectiveFamily *typed_directive(const V *n,int *kind) {
    const DirectiveFamily *family=family_at(manual_head_index(svrf_field(n,"keywords")));
    if (!family) return NULL;
    /* A legacy NETLIST subcommand can retain a short head with raw fields. */
    int match=family->head(n);
    if (!match) return NULL;
    if (kind) *kind=match;
    return family;
}

void finish_typed_directives(Doc *d,V *statements,PPIndex *guards,PPRegion *root,const unsigned char *used) {
#define CONFIG_CHECK(family, fn) if (used[TF_##family]) fn(d,statements,guards,root);
#include "typed_checks.inc"
#undef CONFIG_CHECK
}
