#include "internal.h"

/* A sparse index prevents unordered-field probes in unrelated expressions. */
void index_operation_sites(Parser *p) {
    size_t neighbors=0,polygons=0;
    p->neighbors=p->selections=NULL; p->nneighbors=p->nselections=0;
    for (size_t i=0;i<p->limit;i++) {
        if (has(p,i,F_NEIGHBOR_SECONDARY)) neighbors++;
        else if (has(p,i,F_SELECTION_WORD)) polygons++;
    }
    if (!neighbors && !polygons) return;
    if (neighbors) p->neighbors=alloc_mem(p->d,neighbors*sizeof(*p->neighbors));
    if (polygons) p->selections=alloc_mem(p->d,polygons*sizeof(*p->selections));
    for (size_t i=0;i<p->limit;i++) if (has(p,i,F_NEIGHBOR_SECONDARY|F_SELECTION_WORD)) {
        if (at(p,i,"PATH") && !at(p,nonl(p,i+1),"LENGTH")) continue;
        size_t j=i,primary=i,*n=&p->nselections;
        OperationSite *sites=p->selections;
        while (j && p->t[j-1].tag==T_NL) j--;
        if (j && (at(p,j-1,":") || at(p,j-1,"::"))) continue;
        if (at(p,i,"LENGTH") && j && at(p,j-1,"PATH")) {
            size_t k=j-1;
            while (k && p->t[k-1].tag==T_NL) k--;
            if (!k || !(at(p,k-1,":") || at(p,k-1,"::"))) continue;
        }
        if (has(p,i,F_NEIGHBOR_SECONDARY)) {
            if (!j || !at(p,j-1,"WITH")) continue;
            primary=--j; n=&p->nneighbors; sites=p->neighbors;
            while (j && p->t[j-1].tag==T_NL) j--;
        }
        if (j && at(p,j-1,"NOT") && has(p,i,F_SELECTION_NEGATABLE|F_NEIGHBOR_SECONDARY)) primary=j-1;
        size_t floor=*n ? sites[*n-1].at+1 : 0;
        for (j=primary;j>floor;j--) {
            Tag t=p->t[j-1].tag;
            if (t==T_PP || t==T_AT || t==T_PAYLOAD || at(p,j-1,"=") || at(p,j-1,"{") || at(p,j-1,"}")) break;
        }
        sites[(*n)++]=(OperationSite){primary,j};
    }
}

size_t site_candidate(const Parser *p,const OperationSite *sites,size_t count,size_t i) {
    size_t lo=0,hi=count;
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2;
        if (sites[mid].at<i) lo=mid+1;
        else hi=mid;
    }
    return lo<count && sites[lo].floor<=i && sites[lo].at<p->limit ? sites[lo].at : SIZE_MAX;
}
