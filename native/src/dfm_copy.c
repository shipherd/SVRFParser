#include "measurement_fields.h"

enum { REGION=1, EDGE, CENTERLINE, TIE, CLUSTER, OUTER, SELECT_OBJECTS, UNMERGED,
       CELL, PREMERGE, UID, SNAP, STEP, TOLERANCE, CENTER, LAYERID, POLYGONS, PATHS, MULTIGONS };
static const char *const words[]={"REGION","EDGE","CENTERLINE","TIE","CLUSTER","OUTER","SELECT","UNMERGED",
    "CELL","PREMERGE","UID","SNAP","STEP","TOLERANCE","CENTER","LAYERID","POLYGONS","PATHS","MULTIGONS",NULL};
#define BIT(k) (1u<<(k))
static unsigned children(int k) {
    switch (k) {
    case REGION: return BIT(UNMERGED)|BIT(SNAP)|BIT(STEP)|BIT(TOLERANCE);
    case CENTERLINE: return BIT(CLUSTER);
    case TIE: return BIT(CENTER)|BIT(CLUSTER);
    case CLUSTER: return BIT(LAYERID);
    case SELECT_OBJECTS: return BIT(POLYGONS)|BIT(PATHS)|BIT(MULTIGONS);
    default: return 0;
    }
}

static int snap_follows(const Parser *v,size_t i) {
    size_t end=measure_atom_end(v,i);
    if (end==SIZE_MAX || measure_key(v,end,words)!=SNAP) return 0;
    size_t j=nonl(v,end+1);
    return at(v,j,"BY") && !field_definition(v,j) && !at(v,j+1,":") && !at(v,j+1,"::");
}

static int reserved(const Parser *v,size_t i) {
    if (i>=v->limit || measure_key(v,i,words)) return 1;
    if (!i || v->t[i-1].tag!=T_NL) return 0;
    return (infix_line(v,i) && !snap_follows(v,i)) ||
           (v->t[i].tag==T_ID && !at(v,i+1,":") && !at(v,i+1,"::") && field_starts_statement(v,i));
}

static V *copy_number(Parser *p,const char *label) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (i!=p->i && !snap_follows(&view,i)) measure_next_infix(p,label,"a numeric value");
    if (measure_scalar_end(&view,i,reserved)==SIZE_MAX) {
        Str message=join(p->d,lit(label),lit(" requires a numeric value"));
        size_t end=line_end(&view,p->i);
        if (infix_line(&view,nonl(&view,end))) {
            p->recovery_stop=end;
            syntax_at(p,i,message);
        }
        measure_issue(p,message,i);
    }
    return measure_arg(p,words,SCALAR,35,MEASURE_NUMERIC,label,"a numeric value");
}

/* SNAP by itself starts a different operation; only the full phrase is ours. */
static int peek(Parser *p,Parser *v,size_t *a,size_t *end) {
    operation_lookahead(p,v); *a=nonl(v,p->i);
    int k=measure_key(v,*a,words);
    if (!k) return 0;
    *end=*a+1;
    if (k==SNAP || k==CELL) {
        size_t j=nonl(v,*end);
        if (!at(v,j,k==SNAP ? "BY" : "LIST") || field_definition(v,j) ||
            at(v,j+1,":") || at(v,j+1,"::")) return 0;
        *end=j+1;
    } else if (*a!=p->i && infix_line(v,*a) && !snap_follows(v,*a)) return 0;
    return k;
}

void dfm_copy(Parser *p,V *op) {
    Doc *d=p->d; V *inputs=get(op,"operands"),*options=get(op,"modifiers");
    d->semantic_features|=NEED_SELECTION_LAYER_KIND|NEED_COPY_FACTS;
    Parser view; size_t i,end;
    for (;;) {
        int k=peek(p,&view,&i,&end);
        if (!k) {
            if (at(&view,p->i,"[")) reject_bracket_field(p,lit("DFM COPY"));
            if (svrf_count(options) || !can_expr(&view,i) || field_definition(&view,i)) break;
            if (i!=p->i && ((!part(&view,i) && !at(&view,i,"(")) ||
                            measure_next_infix(p,"DFM COPY",svrf_count(inputs) ? NULL : "an input layer"))) break;
            if (view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::")) {
                if (i!=p->i && (starts_line(&view,i) || op_start(&view,i))) break;
                if (svrf_count(inputs) && (field_starts_statement(&view,i) || has(&view,i,F_INFIX_BP))) break;
            }
            claim_token(p,&view,i); p->i=i;
            add(d,inputs,expr(p,35,LAYER)); continue;
        }
        const char *key=words[k-1];
        if (k>UID) measure_issue(p,join(d,lit(key),lit(" requires a matching DFM COPY mode")),i);
        claim_token(p,&view,end-1); p->i=end;
        V *args=list(d);
        if (k==CELL) {
            size_t j,last;
            measure_next_infix(p,"CELL LIST","a cell list name");
            V *value=peek(p,&view,&j,&last) ? NULL : field_literal(p,NULL,0);
            if (!value) measure_issue(p,lit("CELL LIST requires a cell list name"),j);
            V *v=node(d,N_StringLiteral,range(p,j,p->i));
            field(v,"value",strv(d,svrf_text(value))); add(d,args,v); key="CELL LIST";
        } else {
            unsigned allowed=children(k);
            while (allowed) {
                size_t j,last; int c=peek(p,&view,&j,&last);
                if (!(allowed & BIT(c))) break;
                const char *label=c==SNAP ? "SNAP BY" : words[c-1];
                claim_token(p,&view,last-1); p->i=last;
                V *values=list(d);
                if (c==STEP || c==TOLERANCE || c==SNAP) add(d,values,copy_number(p,label));
                add(d,args,measure_option(p,label,values,j));
            }
        }
        add(d,options,measure_option(p,key,args,i));
    }
    if (!svrf_count(inputs)) measure_issue(p,lit("DFM COPY requires an input layer"),i);
    if (svrf_count(options)) measure_no_extra_field(p,"DFM COPY");
    measure_resume(p);
}

static int kind(const V *v) {
    Str s=svrf_text(svrf_field(v,"kind"));
    if (equals(s,"CELL LIST")) return CELL;
    if (equals(s,"SNAP BY")) return SNAP;
    for (int i=0;words[i];i++) if (equals(s,words[i])) return i+1;
    return 0;
}
#define issue(site,code,msg) do { valid=0; if (report) diagnostic(d,"semantic.dfm_copy." code,lit(msg),SVRF_ERROR,svrf_value_span(site)); } while (0)
GridKind dfm_copy_result(Doc *d,V *op,GridLookup lookup,CopyFacets facets,void *ctx,int report) {
    V *ms=get(op,"modifiers");
    unsigned seen=0,nested=0; V *options=NULL;
    int restricted=0,mode=0,clustered=0,valid=1;
    for (size_t i=0;i<svrf_count(ms);i++) {
        int k=kind(svrf_at(ms,i));
        restricted|=k==OUTER || k==SELECT_OBJECTS;
    }
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i),*args=get(f,"arguments"); int k=kind(f);
        if (!k) continue;
        if (k<=UNMERGED) {
            if (mode) issue(f,"mode","Choose only one DFM COPY mode");
            mode=k;
            if ((k==OUTER || k==SELECT_OBJECTS) && svrf_count(get(op,"operands"))!=1)
                issue(f,"layers","This copy mode requires exactly one input layer");
            if (k==SELECT_OBJECTS && !svrf_count(args)) issue(f,"select","SELECT requires at least one object kind");
            nested=0; options=args;
            for (size_t j=0;j<svrf_count(args);j++) {
                V *child=(V *)svrf_at(args,j); int c=kind(child);
                if (nested&BIT(c)) issue(child,"duplicate","Repeated DFM COPY option");
                else if ((c==STEP || c==TOLERANCE) && (nested&(BIT(STEP)|BIT(TOLERANCE))))
                    issue(child,"approximation","Choose either STEP or TOLERANCE");
                else if ((c==PATHS || c==MULTIGONS) && (nested&(BIT(PATHS)|BIT(MULTIGONS))))
                    issue(child,"select","PATHS and MULTIGONS require different preserving inputs");
                if (c==STEP || c==TOLERANCE) {
                    V *value=(V *)svrf_at(get(child,"arguments"),0); double n;
                    if (known_scalar(d,value,&n) && n<=0)
                        issue(value,"value","The curve approximation value must be positive");
                }
                nested|=BIT(c);
            }
            clustered=(nested&BIT(CLUSTER))!=0;
        } else {
            if (seen&BIT(k)) issue(f,"duplicate","Repeated DFM COPY option");
            if (restricted) issue(f,"option","This option is not available with OUTER or SELECT");
            seen|=BIT(k);
        }
    }
    if (!valid) return GRID_UNKNOWN;
    GridKind first=GRID_UNKNOWN;
    V *inputs=get(op,"operands"); int unknown=0,preserved=0,regional=0,unknown_region=0;
    for (size_t i=0;i<svrf_count(inputs);i++) {
        V *layer=(V *)svrf_at(inputs,i);
        GridKind k=lookup(ctx,layer);
        if (k==GRID_UNKNOWN) { unknown=1; continue; }
        if (k==GRID_ORIGINAL) k=GRID_POLYGON;
        if (k==GRID_INVALID) issue(layer,"layer_kind","Invalid original layer number");
        else if ((mode==EDGE || mode==CENTERLINE || mode==TIE) && k!=GRID_ERROR)
            issue(layer,"layer_kind",mode==EDGE ? "EDGE requires a derived error layer" :
                  mode==CENTERLINE ? "CENTERLINE requires a derived error layer" : "TIE requires a derived error layer");
        else if (mode==CLUSTER && k!=GRID_EDGE) issue(layer,"layer_kind","CLUSTER requires a derived edge layer");
        else if ((mode==OUTER || mode==SELECT_OBJECTS || mode==UNMERGED) && k!=GRID_POLYGON)
            issue(layer,"layer_kind",mode==OUTER ? "OUTER requires polygon input" :
                  mode==SELECT_OBJECTS ? "SELECT requires polygon input" : "UNMERGED requires polygon input");
        else if (mode==REGION && k==GRID_EDGE) issue(layer,"layer_kind","REGION does not accept derived edge layers");
        else if ((seen&BIT(PREMERGE)) && k!=GRID_ERROR) issue(layer,"layer_kind","PREMERGE requires a derived error layer");
        else if (first!=GRID_UNKNOWN && k!=first) issue(layer,"layer_kind","DFM COPY input layers must have the same type");
        else {
            first=k;
            int multi=svrf_count(inputs)>1,f=k==GRID_POLYGON ? facets(ctx,layer,multi) : 0;
            int keep=f&(COPY_PATH|COPY_MULTIGON|COPY_DEFAULT),special=!!(keep&(COPY_PATH|COPY_MULTIGON));
            if (multi && (f&COPY_VIRTUAL)) issue(layer,"virtual_input","A net-indexed or singleton layer must be the only input");
            else if ((f&COPY_UNMERGED) && mode!=UNMERGED) issue(layer,"unmerged_input","Unmerged polygon input requires UNMERGED");
            else if (special && (mode==OUTER || mode==UNMERGED || (seen&BIT(UID))))
                issue(layer,"preserving_input","This option does not accept a preserving layer");
            else if (special && preserved && mode!=REGION)
                issue(layer,"preserving_input","Multiple preserving layers require REGION");
            else if (mode==SELECT_OBJECTS && keep && (((nested&BIT(PATHS)) && !(keep&COPY_PATH)) ||
                     ((nested&BIT(MULTIGONS)) && !(keep&COPY_MULTIGON))))
                issue(layer,"preserving_input","SELECT object kind does not match the input layer");
            else if (mode==REGION && keep==COPY_DEFAULT) issue(layer,"preserving_input","REGION requires clusters or preserving layers");
            preserved|=special;
            if (mode==REGION) { regional|=keep; unknown_region|=!keep && k!=GRID_ERROR; }
        }
    }
    if (valid && mode==REGION && !unknown && !unknown_region) for (size_t i=0;i<svrf_count(options);i++) {
        V *child=(V *)svrf_at(options,i); int key=kind(child);
        if ((key==SNAP && !(regional&COPY_PATH)) || ((key==STEP || key==TOLERANCE) && !(regional&COPY_MULTIGON)))
            issue(child,"region_option","REGION option does not apply to these input layers");
    }
    if (!valid || unknown || first==GRID_UNKNOWN) return GRID_UNKNOWN;
    if (mode==CLUSTER || clustered) return GRID_ERROR;
    if (mode==EDGE || mode==CENTERLINE || mode==TIE) return GRID_EDGE;
    return mode==REGION ? GRID_POLYGON : first;
}
