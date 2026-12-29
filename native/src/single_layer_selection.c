#include "measurement_fields.h"

enum { INNER=1, EMPTY, SINGULAR, ALSO, PRECISE, LAYER_SLOT, BOUNDS, ANGULAR };
static const char *const flags[]={"INNER","EMPTY","SINGULAR","ALSO","PRECISE",NULL};
static const char *const angular[]={"ANGULAR",NULL},*const tolerance[]={"TOLERANCE",NULL};
static const char *const path_fields[]={"ANGULAR","TOLERANCE",NULL};
static const char *const also[]={"ALSO",NULL},*const precise[]={"PRECISE",NULL},*const no_fields[]={NULL};

typedef enum { PM_AREA, PM_PERIMETER, PM_HOLE_COUNT, PM_VERTEX_COUNT, PM_PATH_LENGTH, PM_EDGE_LENGTH } Measure;
typedef struct { const char *name; Measure measure; int required,scalar; } SelectionSpec;
static const SelectionSpec specs[]={
#include "selection_measures.inc"
};
static const SelectionSpec *spec_for(Str op) {
    for (size_t i=0;i<sizeof(specs)/sizeof(specs[0]);i++) if (equals(op,specs[i].name)) return specs+i;
    return NULL;
}
static int length_measure(Measure m) { return m==PM_EDGE_LENGTH || m==PM_PATH_LENGTH; }
int length_selection(Str op) {
    const SelectionSpec *s=spec_for(op); return s && length_measure(s->measure);
}
const char *polygon_op_name(Str op) {
    const SelectionSpec *s=spec_for(op); return s && !length_measure(s->measure) ? s->name : NULL;
}
const char *selection_op_name(Str op) {
    const SelectionSpec *s=spec_for(op); return s ? s->name : NULL;
}
int selection_scalar_measure(Str op) {
    const SelectionSpec *s=spec_for(op); return s && s->scalar;
}
static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,flags) || (has(p,i,F_SELECTION_WORD) && !at(p,i+1,":") && !at(p,i+1,"::") &&
           !field_definition(p,i) && (!at(p,i,"PATH") || at(p,nonl(p,i+1),"LENGTH")));
}
static size_t layer_end(const Parser *p,size_t i) {
    if (reserved(p,i) || field_definition(p,i)) return SIZE_MAX;
    if (i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && has(p,i,F_INFIX_BP|PREFIX_FLAGS)) return SIZE_MAX;
    return measure_atom_end(p,i);
}
static size_t bounds_end(const Parser *p,size_t i) {
    size_t end=SIZE_MAX;
    while (has(p,i,F_COMPARISON_SYMBOLS)) {
        end=measure_scalar_end(p,nonl(p,i+1),reserved);
        if (end==SIZE_MAX) break;
        i=nonl(p,end);
    }
    return end;
}
static int slot(const Parser *p,size_t i,int holes,int path,size_t *end) {
    if (has(p,i,F_COMPARISON_SYMBOLS)) { *end=bounds_end(p,i); return BOUNDS; }
    if (path && measure_key(p,i,angular)) {
        size_t j=nonl(p,i+1);
        if (measure_key(p,j,tolerance)) { *end=bounds_end(p,nonl(p,j+1)); return ANGULAR; }
    }
    int k=holes ? measure_key(p,i,flags) : 0;
    if (k && k<=SINGULAR) {
        *end=i+1;
        if (k==SINGULAR) {
            size_t j=nonl(p,i+1),q=nonl(p,j+1);
            *end=!measure_key(p,j,also) ? SIZE_MAX : measure_key(p,q,precise) ? q+1 : j+1;
        }
        return k;
    }
    *end=layer_end(p,i); return LAYER_SLOT;
}
size_t selection_primary(const Parser *p,size_t i,int left) {
    size_t start=i,primary=site_candidate(p,p->selections,p->nselections,i),end;
    if (primary==SIZE_MAX) return primary;
    unsigned seen=left ? 1u<<LAYER_SLOT : 0;
    /* Skip primaries embedded in a grouped field or qualified name. */
    while (i<primary || at(p,i+1,":") || at(p,i+1,"::")) {
        int k=slot(p,i,1,1,&end);
        if (end==SIZE_MAX || (seen&(1u<<k))) return SIZE_MAX;
        seen|=1u<<k; i=nonl(p,end);
        if (i>primary && (primary=site_candidate(p,p->selections,p->nselections,i))==SIZE_MAX) return SIZE_MAX;
    }
    const ExprHead *h=expression_head(p,primary,&end);
    if (!h || h->kind!=H_SELECTION || at(p,end,":") || at(p,end,"::") || field_definition(p,primary)) return SIZE_MAX;
    if (strcmp(h->name,"HOLES") && (seen & ((1u<<INNER)|(1u<<EMPTY)|(1u<<SINGULAR)))) return SIZE_MAX;
    if ((seen&(1u<<ANGULAR)) && spec_for(lit(h->name))->measure!=PM_PATH_LENGTH) return SIZE_MAX;
    /* Do not take a preceding row's comparison for a complete new primary. */
    if (left && start<primary && p->t[primary-1].tag==T_NL && selection_separate(p,primary,primary,0)) return SIZE_MAX;
    if (start==primary && !left && at(p,end,"(") && (selection_scalar_measure(lit(h->name)) || !strcmp(h->name,"NOT LENGTH"))) {
        if (at(p,nonl(p,end+1),")")) return SIZE_MAX;
        if (p->t[end-1].b.byte==p->t[end].a.byte) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX && !has(p,nonl(p,stop),F_COMPARISON_SYMBOLS)) return SIZE_MAX;
        }
    }
    return primary;
}
int selection_separate(const Parser *p,size_t i,size_t primary,int after_selection) {
    if (!i || (p->t[i-1].tag!=T_NL && !(i==primary && after_selection))) return 0;
    size_t primary_end,s=i; unsigned seen=0;
    const ExprHead *h=expression_head(p,primary,&primary_end);
    const SelectionSpec *spec=spec_for(lit(h->name));
    while (s<p->limit) {
        size_t end;
        if (s==primary) end=primary_end;
        else {
            if (s>primary && p->t[s-1].tag==T_NL && infix_line(p,s)) return 0;
            int k=slot(p,s,!strcmp(h->name,"HOLES"),spec->measure==PM_PATH_LENGTH,&end);
            if (end==SIZE_MAX || (seen&(1u<<k))) return 0;
            seen|=1u<<k;
        }
        if (s>=primary && (seen&(1u<<LAYER_SLOT)) && (!spec->required || (seen&(1u<<BOUNDS)))) return 1;
        s=nonl(p,end);
    }
    return 0;
}
V *single_layer_selection(Parser *p,size_t start,size_t primary,V *layer) {
    Doc *d=p->d; Parser v; operation_lookahead(p,&v);
    size_t end; const char *op=expression_head(&v,primary,&end)->name;
    const SelectionSpec *s=spec_for(lit(op));
    int path=s->measure==PM_PATH_LENGTH;
    const char *const *fields=path ? path_fields : flags;
    V *cs=list(d),*ms=list(d); unsigned seen=0;
    for (;;) {
        operation_lookahead(p,&v);
        size_t i=nonl(&v,p->i);
        if (i==primary) { claim_token(p,&v,end-1); p->i=end; continue; }
        if (i>primary && i<v.limit && v.t[i-1].tag==T_NL) {
            size_t next=selection_primary(&v,i,0);
            if (next!=SIZE_MAX && selection_separate(&v,i,next,0)) break;
        }
        if (has(&v,i,F_COMPARISON_SYMBOLS)) {
            if (svrf_count(cs) && i!=p->i && infix_line(&v,i)) break;
            add(d,cs,measure_bound(p,&v,i,fields,op,MEASURE_NUMERIC|(i>primary ? MEASURE_KEEP_NEXT : 0)));
            continue;
        }
        if (path && measure_key(&v,i,angular)) {
            if (seen&(1u<<ANGULAR)) measure_issue(p,join(d,lit("Repeated ANGULAR TOLERANCE in "),lit(op)),i);
            seen|=1u<<ANGULAR; claim_token(p,&v,i); p->i=i+1;
            measure_require(p,"TOLERANCE","ANGULAR");
            V *angles=list(d); operation_lookahead(p,&v);
            size_t j=nonl(&v,p->i);
            if (!has(&v,j,F_COMPARISON_SYMBOLS)) measure_issue(p,lit("ANGULAR TOLERANCE requires an angle constraint"),j);
            while (has(&v,j,F_COMPARISON_SYMBOLS)) {
                if (svrf_count(angles) && j!=p->i && infix_line(&v,j)) break;
                add(d,angles,measure_bound(p,&v,j,fields,"ANGULAR TOLERANCE",MEASURE_NUMERIC|MEASURE_KEEP_NEXT));
                operation_lookahead(p,&v); j=nonl(&v,p->i);
            }
            add(d,ms,measure_option(p,"ANGULAR TOLERANCE",angles,i)); continue;
        }
        int k=path ? 0 : measure_key(&v,i,flags);
        if (k) {
            if (i>primary && i!=p->i && (infix_line(&v,i) ||
                (k==EMPTY && layer && nonl(&v,i+1)==i+1 && layer_end(&v,i+1)!=SIZE_MAX))) break;
            if (strcmp(op,"HOLES") || k>SINGULAR || (seen&(1u<<k)))
                measure_issue(p,join(d,join(d,lit("Unexpected or repeated "),lit(flags[k-1])),join(d,lit(" in "),lit(op))),i);
            seen|=1u<<k; claim_token(p,&v,i); p->i=i+1;
            V *args=list(d); const char *name=flags[k-1];
            if (k==SINGULAR) {
                measure_require(p,"ALSO","SINGULAR"); name="SINGULAR ALSO";
                operation_lookahead(p,&v); size_t j=nonl(&v,p->i);
                if (measure_key(&v,j,precise)) { claim_token(p,&v,j); p->i=j+1; add(d,args,measure_option(p,"PRECISE",list(d),j)); }
            }
            add(d,ms,measure_option(p,name,args,i)); continue;
        }
        if (layer) break;
        if (at(&v,i,"(") && at(&v,nonl(&v,i+1),")"))
            measure_issue(p,join(d,lit(op),lit(" requires an input layer")),i);
        size_t stop=layer_end(&v,i);
        if (stop==SIZE_MAX) break;
        size_t j=nonl(&v,stop);
        if (i<primary || has(&v,j,F_COMPARISON_SYMBOLS) || measure_key(&v,j,path ? angular : flags) ||
            stop>=v.limit || v.t[stop].tag==T_NL || at(&v,stop,"}") || at(&v,stop,")")) {
            claim_token(p,&v,i); p->i=i;
        }
        layer=measure_arg(p,no_fields,LAYER,50,i>primary ? MEASURE_KEEP_NEXT : 0,op,"an input layer");
    }
    if (!layer) measure_issue(p,join(d,lit(op),lit(" requires an input layer")),nonl(&v,p->i));
    if (s->required && !svrf_count(cs)) {
        const char *missing=length_measure(s->measure) ? " requires a length constraint" : s->measure==PM_VERTEX_COUNT ? " requires a vertex-count constraint" :
                            s->measure==PM_PERIMETER ? " requires a perimeter constraint" : " requires an area constraint";
        measure_issue(p,join(d,lit(op),lit(missing)),nonl(&v,p->i));
    }
    V *n=node(d,N_DRCOp,range(p,start,p->i)),*args=list(d); add(d,args,layer);
    field(n,"op",strv(d,lit(op))); field(n,"operands",args); field(n,"constraints",cs); field(n,"modifiers",ms);
    if (length_measure(s->measure)) d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    measure_resume(p); return n;
}
void validate_polygon_selection(Doc *d,V *n,ScalarLookup number,GridLookup kind,void *ctx) {
    V *layer=(V *)svrf_at(get(n,"operands"),0),*cs=get(n,"constraints"),*ms=get(n,"modifiers");
    Str op=svrf_text(get(n,"op"));
    if (is_node(layer,N_NumberLiteral) && original_layer_number(d,layer)<0)
        diagnostic(d,"semantic.polygon_selection.layer_number",lit("Original layer number must be an integer from 0 to 1048575"),SVRF_ERROR,svrf_value_span(layer));
    else {
        GridKind k=kind(ctx,layer);
        if (k==GRID_EDGE || k==GRID_ERROR)
            diagnostic(d,"semantic.polygon_selection.layer_kind",join(d,op,lit(" requires a polygon layer")),SVRF_ERROR,svrf_value_span(layer));
    }
    Measure measure=spec_for(op)->measure;
    int count=measure==PM_HOLE_COUNT || measure==PM_VERTEX_COUNT;
    measure_nonnegative_bounds(d,cs,number,ctx,count ? "semantic.polygon_selection.count" :
        measure==PM_PERIMETER ? "semantic.polygon_selection.perimeter" : "semantic.polygon_selection.area",
        measure==PM_HOLE_COUNT ? "Expected a nonnegative integer hole count; < 0 is not permitted" :
        measure==PM_VERTEX_COUNT ? "Expected a nonnegative integer vertex count; < 0 is not permitted" :
        measure==PM_PERIMETER ? "Expected a nonnegative perimeter; < 0 is not permitted" : "Expected a nonnegative area; < 0 is not permitted",
        "semantic.polygon_selection.interval",count ? BOUNDS_COUNT : BOUNDS_REAL);
    for (size_t i=0;i<svrf_count(ms);i++) {
        const V *m=svrf_at(ms,i),*sub=svrf_at(svrf_field(m,"arguments"),0);
        if (equals(svrf_text(svrf_field(m,"kind")),"SINGULAR ALSO") && sub && (svrf_count(cs) || svrf_count(ms)>1))
            diagnostic(d,"semantic.polygon_selection.precise",lit("PRECISE excludes INNER, EMPTY and area constraints"),SVRF_ERROR,svrf_value_span(sub));
    }
}

static void length_bounds(Doc *d,V *cs,int path,int angle,ScalarLookup number,void *ctx) {
    measure_nonnegative_bounds(d,cs,number,ctx,angle ? "semantic.path_length.angle" : path ? "semantic.path_length.length" : "semantic.edge_length.length",
        angle ? "Expected a nonnegative angle; < 0 is not permitted" : "Expected a nonnegative length; < 0 is not permitted",
        angle ? "semantic.path_length.angle_interval" : path ? "semantic.path_length.length_interval" : "semantic.edge_length.length_interval",BOUNDS_REAL);
}
void validate_length_selection(Doc *d,V *n,ScalarLookup number,GridLookup kind,void *ctx) {
    V *layer=(V *)svrf_at(get(n,"operands"),0),*ms=get(n,"modifiers"); Str op=svrf_text(get(n,"op"));
    int path=spec_for(op)->measure==PM_PATH_LENGTH,polygon=!path || equals(op,"NOT PATH LENGTH") || svrf_count(ms);
    GridKind k=kind(ctx,layer);
    if (k==GRID_ERROR || (path && k==GRID_ORIGINAL) || (k==GRID_POLYGON && !polygon))
        diagnostic(d,path ? "semantic.path_length.layer_kind" : "semantic.edge_length.layer_kind",
                   join(d,op,lit(!path ? " requires an original layer or layer set, or a derived polygon or edge layer" :
                       polygon ? " requires a derived edge or polygon layer" : " requires a derived edge layer")),SVRF_ERROR,svrf_value_span(layer));
    length_bounds(d,get(n,"constraints"),path,0,number,ctx);
    for (size_t i=0;i<svrf_count(ms);i++) length_bounds(d,get((V *)svrf_at(ms,i),"arguments"),path,1,number,ctx);
}
