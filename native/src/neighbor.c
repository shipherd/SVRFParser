#include "measurement_fields.h"

enum { LAYER_SLOT=1, COUNT, SPACE, SQUARE, CENTERS, CONNECTED, INSIDE, NOT_CONNECTED };
static const char *const options[]={"SPACE","SQUARE","CENTERS","CONNECTED","INSIDE","NOT",NULL};
static const char *const names[]={NULL,NULL,"count","SPACE","SQUARE","CENTERS","CONNECTED","INSIDE OF LAYER","NOT CONNECTED"};
static const char *const outputs[]={"TIE","REGION",NULL},*const axes[]={"ORTHOGONAL","OCTAGONAL",NULL};
static const char *const qualifiers[]={"TIE","REGION","ORTHOGONAL","OCTAGONAL","ONLY",NULL};
static const char *const no_words[]={NULL},*const of[]={"OF",NULL},*const conn[]={"CONNECTED",NULL};
static const char *const layer_word[]={"LAYER",NULL},*const only[]={"ONLY",NULL};

static int option(const Parser *p,size_t i) {
    int key=measure_key(p,i,options);
    if (!key) return 0;
    if (key==5 && !measure_key(p,nonl(p,i+1),of)) return 0;
    if (key==6 && !measure_key(p,nonl(p,i+1),conn)) return 0;
    return key+2;
}
static int reserved(const Parser *p,size_t i) {
    static const char *const heads[]={"WITH","NOT",NULL};
    return option(p,i) || measure_key(p,i,qualifiers) || measure_key(p,i,heads);
}
static size_t layer_end(const Parser *p,size_t i) {
    if (reserved(p,i) || field_definition(p,i)) return SIZE_MAX;
    if (i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
        (has(p,i,F_INFIX_BP|PREFIX_FLAGS) || at(p,i,"NET"))) return SIZE_MAX;
    return measure_atom_end(p,i);
}
typedef struct { int k; size_t end,n; } Slot;
static Slot slot(const Parser *p,size_t i) {
    int k=option(p,i);
    size_t j=nonl(p,i+1),end=SIZE_MAX,n=0;
    if (k==SPACE || has(p,i,F_COMPARISON_SYMBOLS)) {
        if (!k) { k=COUNT; j=i; }
        while (has(p,j,F_COMPARISON_SYMBOLS)) {
            end=measure_scalar_end(p,nonl(p,j+1),reserved);
            if (end==SIZE_MAX) break;
            n++; j=nonl(p,end);
        }
    } else if (k==INSIDE) {
        j=nonl(p,j+1);
        if (measure_key(p,j,layer_word)) end=measure_atom_end(p,nonl(p,j+1));
    } else if (k==CENTERS) {
        end=i+1;
        if (measure_key(p,j,outputs)) { end=j+1; j=nonl(p,end); }
        if (measure_key(p,j,axes)) { j=nonl(p,j+1); end=measure_key(p,j,only) ? j+1 : SIZE_MAX; }
    } else if (k) end=k==NOT_CONNECTED ? j+1 : i+1;
    else { k=LAYER_SLOT; end=layer_end(p,i); }
    return (Slot){k,end,n};
}
size_t neighbor_primary(const Parser *p,size_t i,int left) {
    size_t primary=site_candidate(p,p->neighbors,p->nneighbors,i),end; unsigned seen=0;
    if (primary==SIZE_MAX) return primary;
    const ExprHead *h=expression_head(p,primary,&end);
    if (!h || h->kind!=H_NEIGHBOR || at(p,end,":") || at(p,end,"::") || field_definition(p,primary)) return SIZE_MAX;
    while (i<primary) {
        Slot s=slot(p,i);
        if (s.end==SIZE_MAX || (seen&(1u<<s.k))) return SIZE_MAX;
        if (s.k==LAYER_SLOT) { if (++left>2) return SIZE_MAX; }
        else seen|=1u<<s.k;
        i=nonl(p,s.end);
    }
    return i==primary ? primary : SIZE_MAX;
}
int neighbor_separate(const Parser *p,size_t i,size_t primary,int after_selection) {
    if (!i || i>=p->limit || (p->t[i-1].tag!=T_NL && !(after_selection && i==primary))) return 0;
    size_t s=i,layers=0,space=0; unsigned seen=0;
    for (;;) {
        size_t end;
        if (s==primary) (void)expression_head(p,s,&end);
        else {
            if (s>primary && p->t[s-1].tag==T_NL && infix_line(p,s)) return 0;
            Slot f=slot(p,s); end=f.end;
            if (end==SIZE_MAX || (seen&(1u<<f.k))) return 0;
            if (f.k==LAYER_SLOT) { if (++layers>2) return 0; }
            else seen|=1u<<f.k;
            if (f.k==SPACE) space=f.n;
        }
        int same=p->t[i].a.line==p->t[primary].a.line && (i==primary || p->t[i].a.line==p->t[s].a.line);
        if (s>=primary && (layers==2 || (layers && same)) && space && ((seen&(1u<<COUNT)) || space>1)) return 1;
        s=nonl(p,end);
        if (s>=p->limit) return 0;
    }
}
static Str cmp(const V *cs,size_t i) { return svrf_text(svrf_field(svrf_at(cs,i),"op")); }
static int interval(const V *cs,size_t a,size_t n) {
    if (n==1) return 1;
    if (n!=2) return 0;
    char x=cmp(cs,a).data[0],y=cmp(cs,a+1).data[0];
    return (x=='<' && y=='>') || (x=='>' && y=='<');
}
static size_t split(const V *cs) {
    size_t len=svrf_count(cs);
    for (size_t n=2;n;n--) if (n<len && interval(cs,0,n) && interval(cs,n,len-n) &&
        (n==2 || cmp(cs,0).data[0]=='<' || equals(cmp(cs,0),"=="))) return n;
    return 0;
}
V *neighbor_op(Parser *p,size_t start,size_t primary,V *left) {
    Doc *d=p->d; Parser view; operation_lookahead(p,&view);
    size_t head_end; const char *op=expression_head(&view,primary,&head_end)->name;
    V *layers=list(d),*count=list(d),*fields=list(d),*space=NULL; unsigned seen=0;
    if (left) add(d,layers,left);
    for (;;) {
        operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (i==primary) { claim_token(p,&view,head_end-1); p->i=head_end; continue; }
        size_t next=i>primary && i!=p->i ? neighbor_primary(&view,i,0) : SIZE_MAX;
        if (next!=SIZE_MAX && neighbor_separate(&view,i,next,0)) break;
        int k=option(&view,i);
        if (k || has(&view,i,F_COMPARISON_SYMBOLS)) {
            if (!k) k=COUNT;
            const char *key=names[k];
            if (seen&(1u<<k)) measure_issue(p,join(d,join(d,lit("Repeated "),lit(key)),join(d,lit(" in "),lit(op))),i);
            seen|=1u<<k;
            if (k==SPACE || k==COUNT) {
                size_t j=k==COUNT ? i : nonl(&view,i+1);
                if (!has(&view,j,F_COMPARISON_SYMBOLS)) {
                    claim_token(p,&view,i); p->i=i+1; measure_issue(p,lit("SPACE requires a distance constraint"),j);
                }
                V *bs=k==COUNT ? count : list(d);
                while (has(&view,j,F_COMPARISON_SYMBOLS)) {
                    if (svrf_count(bs) && j>primary && j!=p->i) {
                        next=neighbor_primary(&view,j,0);
                        if (next!=SIZE_MAX && neighbor_separate(&view,j,next,0)) break;
                    }
                    if (reserved(&view,nonl(&view,j+1))) {
                        claim_token(p,&view,j); p->i=j+1; measure_issue(p,join(d,lit(key),lit(" requires a constraint value")),nonl(&view,j+1));
                    }
                    add(d,bs,measure_bound(p,&view,j,no_words,key,MEASURE_NUMERIC));
                    operation_lookahead(p,&view); j=nonl(&view,p->i);
                }
                if (k==SPACE) { space=measure_option(p,key,bs,i); add(d,fields,space); }
                continue;
            }
            claim_token(p,&view,i); p->i=i+1;
            V *args=list(d);
            if (k==INSIDE) {
                measure_require(p,"OF",key); measure_require(p,"LAYER",key);
                operation_lookahead(p,&view);
                size_t j=nonl(&view,p->i),e=measure_atom_end(&view,j);
                if (e!=SIZE_MAX && (e>=view.limit || view.t[e].tag==T_NL || at(&view,e,"}") || at(&view,e,")") || option(&view,e))) {
                    claim_token(p,&view,j); p->i=j;
                }
                add(d,args,measure_arg(p,no_words,LAYER,50,0,key,"a restriction layer"));
            } else if (k==NOT_CONNECTED) measure_require(p,"CONNECTED",key);
            else if (k==CENTERS) {
                size_t j=nonl(&view,p->i);
                int out=measure_key(&view,j,outputs);
                if (out) {
                    if (op[0]=='N') measure_issue(p,lit("Only WITH NEIGHBOR accepts CENTERS TIE or REGION"),j);
                    claim_token(p,&view,j); p->i=j+1; add(d,args,measure_option(p,outputs[out-1],list(d),j));
                }
                j=nonl(&view,p->i);
                int ax=measure_key(&view,j,axes);
                if (ax) {
                    claim_token(p,&view,j); p->i=j+1; measure_require(p,"ONLY","CENTERS alignment");
                    add(d,args,measure_option(p,ax==1 ? "ORTHOGONAL ONLY" : "OCTAGONAL ONLY",list(d),j));
                }
            }
            add(d,fields,measure_option(p,key,args,i)); continue;
        }
        if (measure_key(&view,i,qualifiers)) measure_issue(p,join(d,lit("Unexpected center qualifier in "),lit(op)),i);
        size_t end=layer_end(&view,i);
        if (end==SIZE_MAX) break;
        if (i!=p->i && i>primary && infix_line(&view,i) && !option(&view,end)) break;
        if (svrf_count(layers)==2) {
            if (i==p->i && !field_starts_statement(&view,i)) measure_issue(p,join(d,lit(op),lit(" accepts at most two input layers")),i);
            break;
        }
        if (i!=p->i && i>primary && field_starts_statement(&view,i) && !option(&view,nonl(&view,end)) &&
            !has(&view,nonl(&view,end),F_COMPARISON_SYMBOLS)) break;
        claim_token(p,&view,i); p->i=i;
        add(d,layers,measure_arg(p,no_words,LAYER,50,0,op,"an input layer"));
    }
    if (space && !svrf_count(count)) {
        V *bs=get(space,"arguments"); size_t n=split(bs);
        if (n) {
            for (size_t i=n;i<svrf_count(bs);i++) add(d,count,(V *)svrf_at(bs,i));
            ((List *)bs)->n=n; ((Node *)space)->span.end=svrf_value_span(svrf_at(bs,n-1)).end;
        }
    }
    const char *missing=!svrf_count(layers) ? "an input layer" : !svrf_count(count) ? "a count constraint" : !space ? "SPACE and a distance constraint" : NULL;
    if (missing) measure_issue(p,join(d,join(d,lit(op),lit(" requires ")),lit(missing)),nonl(&view,p->i));
    V *n=node(d,N_DRCOp,range(p,start,p->i)); field(n,"op",strv(d,lit(op)));
    field(n,"operands",layers); field(n,"constraints",count); field(n,"modifiers",fields); measure_resume(p); return n;
}

static void layer_check(Doc *d,V *v,Str op,GridLookup lookup,void *ctx) {
    if (is_node(v,N_NumberLiteral) && original_layer_number(d,v)<0)
        diagnostic(d,"semantic.neighbor.layer_number",lit("Original layer number must be an integer from 0 to 1048575"),SVRF_ERROR,svrf_value_span(v));
    else {
        GridKind k=lookup(ctx,v);
        if (k==GRID_EDGE || k==GRID_ERROR) diagnostic(d,"semantic.neighbor.layer_kind",join(d,op,lit(" requires polygon layers")),SVRF_ERROR,svrf_value_span(v));
    }
}
void validate_neighbor(Doc *d,V *n,ScalarLookup number,GridLookup layer,void *ctx) {
    V *args=get(n,"operands"),*ms=get(n,"modifiers"),*sets[]={get(n,"constraints"),NULL};
    Str op=svrf_text(get(n,"op")); int mode=0;
    for (size_t i=0;i<svrf_count(args);i++) layer_check(d,(V *)svrf_at(args,i),op,layer,ctx);
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=(V *)svrf_at(ms,i); Str k=svrf_text(get(f,"kind"));
        if (equals(k,"SPACE")) sets[1]=get(f,"arguments");
        if (equals(k,"INSIDE OF LAYER")) layer_check(d,(V *)svrf_at(get(f,"arguments"),0),op,layer,ctx);
        if (equals(k,"CONNECTED") || equals(k,"NOT CONNECTED") || equals(k,"INSIDE OF LAYER")) {
            if (mode) diagnostic(d,"semantic.neighbor.mode",lit("Specify either a restriction layer or one connectivity mode"),SVRF_ERROR,svrf_value_span(f));
            mode=1;
        }
    }
    for (int g=0;g<2;g++)
        measure_nonnegative_bounds(d,sets[g],number,ctx,g ? "semantic.neighbor.distance" : "semantic.neighbor.count",
            g ? "Expected a nonnegative distance; < 0 is not permitted" : "Expected a nonnegative integer count; < 0 is not permitted",
            "semantic.neighbor.interval",g ? BOUNDS_REAL : BOUNDS_COUNT);
    if (svrf_count(sets[1])==1 && (cmp(sets[1],0).data[0]=='>' || equals(cmp(sets[1],0),"!=")))
        diagnostic(d,"semantic.neighbor.space",lit("A single SPACE bound must be <, <= or =="),SVRF_ERROR,svrf_value_span(svrf_at(sets[1],0)));
}
