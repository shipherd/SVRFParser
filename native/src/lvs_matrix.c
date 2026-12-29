#include "lvs_matrix.h"

/* The required settings precede the conflict paths in controls. */
static int visit(PPIndex *guards,PPPath *const controls[],size_t conflict,PPRegion *query,unsigned *budget) {
    int uncertain=pp_coverage(guards,controls[conflict],query);
    if (uncertain==2) return 2;
    PPPath *pivot=NULL;
    for (size_t k=0;k<conflict;k++) {
        int level=pp_coverage(guards,controls[k],query);
        if (!level) return 2;
        if (level==1) {
            uncertain++;
            if (!pivot) pivot=controls[k];
        }
    }

    /* Only multiple partial conditions can jointly rule out every branch. */
    if (uncertain<2) return uncertain;
    if (!*budget) return 1;
    --*budget;
    while (!pp_compatible(pivot->region,query)) pivot=pivot->next;
    PPRegion arms[2];
    pp_split_query(query,pivot->region,arms);
    return visit(guards,controls,conflict,arms,budget)==2 &&
           visit(guards,controls,conflict,arms+1,budget)==2 ? 2 : 1;
}

int lvs_matrix_severity(PPIndex *guards,PPPath *const controls[],size_t conflict,PPRegion *region) {
    unsigned budget=128;
    return visit(guards,controls,conflict,region,&budget);
}
