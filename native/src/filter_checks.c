#include "internal.h"

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define TEXT(v,k) svrf_text(svrf_field(v,k))
#define issue(d,n,k,msg) diagnostic(d,"semantic.lvs_filter." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static Str name_key(Doc *d,V *v,int sensitive) {
    Str s=TEXT(v,is_node(v,N_StringLiteral) ? "value" : "name");
    return sensitive ? s : upper(d,s);
}

static int is_short(V *arg) {
    return is_node(arg,N_GeometryOption) && equals(TEXT(arg,"kind"),"SHORT");
}

static int compare_text(const void *a,const void *b) {
    const Str *x=a,*y=b;
    size_t n=x->size<y->size ? x->size : y->size;
    int cmp=n ? memcmp(x->data,y->data,n) : 0;
    return cmp ? cmp : (x->size>y->size)-(x->size<y->size);
}

typedef struct { Str *pins; size_t count; } ShortGroup;

static int compare_groups(const void *a,const void *b) {
    const ShortGroup *x=a,*y=b;
    if (x->count!=y->count) return x->count<y->count ? -1 : 1;
    for (size_t i=0;i<x->count;i++) {
        int cmp=compare_text(&x->pins[i],&y->pins[i]);
        if (cmp) return cmp;
    }
    return 0;
}

static ShortGroup *short_signature(Doc *d,V *n,int names,size_t *count) {
    V *args=get(n,"arguments");
    ShortGroup *groups=alloc_array(d,svrf_count(args),sizeof(*groups));
    *count=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (!is_short(arg)) continue;
        V *pins=get(arg,"arguments");
        ShortGroup *group=&groups[(*count)++];
        group->count=svrf_count(pins);
        group->pins=alloc_array(d,group->count,sizeof(*group->pins));
        for (size_t j=0;j<group->count;j++) group->pins[j]=name_key(d,ITEM(pins,j),names);
        qsort(group->pins,group->count,sizeof(*group->pins),compare_text);
    }
    qsort(groups,*count,sizeof(*groups),compare_groups);
    return groups;
}

int same_short_groups(Doc *d,V *a,V *b,int names) {
    Mark mark=arena_mark(d);
    size_t nx,ny;
    ShortGroup *x=short_signature(d,a,names,&nx),*y=short_signature(d,b,names,&ny);
    int same=nx==ny;
    for (size_t i=0;same && i<nx;i++) same=!compare_groups(&x[i],&y[i]);
    arena_reset(d,mark);
    return same;
}

static void check_shorts(Doc *d,V *args,int names) {
    size_t slots=0,count=0;
    int bare=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (is_short(arg)) slots+=2*svrf_count(get(arg,"arguments"));
    }
    Str *seen=NULL;
    if (slots) {
        seen=alloc_array(d,slots,sizeof(*seen));
        memset(seen,0,slots*sizeof(*seen));
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *group=ITEM(args,i);
        if (!is_short(group)) continue;
        V *pins=get(group,"arguments");
        size_t npins=svrf_count(pins);
        if (!count) bare=!npins;
        if (count && (!npins || bare))
            issue(d,group,"short_count","A bare SHORT must be the only SHORT group");
        else if (count==4)
            issue(d,group,"short_count","LVS FILTER allows at most four SHORT groups");
        count++;
        if (npins==1)
            issue(d,group,"short_size","A named SHORT group requires at least two pins");
        for (size_t j=0;j<npins;j++) {
            V *pin=ITEM(pins,j);
            Str key=name_key(d,pin,names);
            size_t slot=str_hash(key)%slots;
            while (seen[slot].data && !equal(seen[slot],key)) slot=(slot+1)%slots;
            if (seen[slot].data) issue(d,pin,"duplicate_pin","Repeated SHORT pin");
            else seen[slot]=key;
        }
    }
}

static int upper_bound(V *bound) {
    Str op=TEXT(bound,"op");
    return equals(op,"<") || equals(op,"<=");
}

static void check_interval(Doc *d,V *first,V *second,ScalarLookup lookup,void *ctx) {
    V *low=upper_bound(first) ? second : first,*high=low==first ? second : first;
    Str op=TEXT(low,"op");
    if ((!equals(op,">") && !equals(op,">=")) || !upper_bound(high)) {
        issue(d,second,"interval","Expected one lower and one upper bound");
        return;
    }
    V *lo=get(low,"value"),*hi=get(high,"value");
    if (is_node(lo,N_StringLiteral)!=is_node(hi,N_StringLiteral)) {
        issue(d,second,"interval","Filter bounds must both be numbers or both be strings");
        return;
    }
    int invalid;
    if (is_node(lo,N_StringLiteral)) {
        Str a=name_key(d,lo,0),b=name_key(d,hi,0);
        invalid=compare_text(&a,&b)>=0;
    } else {
        double a,b;
        invalid=known_scalar_using(d,lo,&a,lookup,ctx) && known_scalar_using(d,hi,&b,lookup,ctx) && a>=b;
    }
    if (invalid) issue(d,second,"interval","The lower filter bound must be less than the upper bound");
}

static void check_property(Doc *d,V *prop,ScalarLookup lookup,void *ctx) {
    V *param=get(prop,"parameter"),*bounds=get(prop,"constraints");
    if (param) {
        Str key=name_key(d,param,0);
        if (key.size!=1 || !memchr("WCLARP",key.data[0],6))
            issue(d,param,"spice_parameter","Invalid filter SPICE parameter");
        for (size_t i=0;i<svrf_count(bounds);i++) {
            V *value=get(ITEM(bounds,i),"value");
            if (is_node(value,N_StringLiteral)) {
                issue(d,value,"spice_value","A SPICE parameter requires numeric bounds");
                break;
            }
        }
    }
    if (svrf_count(bounds)==2) check_interval(d,ITEM(bounds,0),ITEM(bounds,1),lookup,ctx);
}

void validate_lvs_filter(Doc *d,V *n,int kind,ScalarLookup lookup,void *ctx,int names) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=ITEM(args,i);
        if (is_node(arg,N_FilterProperty)) check_property(d,arg,lookup,ctx);
        else if (is_node(arg,N_GeometryOption) && equals(TEXT(arg,"kind"),"PROPERTY")) {
            V *props=get(arg,"arguments");
            for (size_t j=0;j<svrf_count(props);j++) check_property(d,ITEM(props,j),lookup,ctx);
        }
    }
    if (kind==LVS_FILTER) check_shorts(d,args,names);
}
