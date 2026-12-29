#include "measurement_fields.h"

static const char owner[]="DFM PARTITION";
enum { JOG=1, GAP, GAPX, GAPY, MINSIZE, ORTHOGONAL, ANGLED, ONLY, CENTERED, GLOBALXY };
static const char *const keys[]={
    "JOG","GAP","GAPX","GAPY","MINSIZE","ORTHOGONAL","ANGLED","ONLY","CENTERED","GLOBALXY",NULL
};

static int scalar_stop(const Parser *p,size_t i) {
    return measure_key(p,i,keys) || (i>p->i && i<p->limit && p->t[i-1].tag==T_NL &&
        i!=nonl(p,p->i) && (infix_line(p,i) || field_starts_statement(p,i)));
}

static size_t invalid_argument(const Parser *p,size_t i,Context ctx) {
    if (ctx==LAYER) {
        if (measure_key(p,i,keys) || (at(p,i,"(") && measure_atom_end(p,i)==SIZE_MAX)) return i;
        return SIZE_MAX;
    }
    if (p->t[i].tag==T_STR) return i;
    /* The expression parser also continues when the operator starts the next row. */
    size_t end=measure_scalar_end(p,i,scalar_stop);
    while (end<p->limit && p->t[end].tag==T_NL) {
        i=nonl(p,end);
        if (!has(p,i,F_ARITHMETIC_BP) || at(p,i,"&&") || at(p,i,"||")) break;
        end=measure_scalar_end(p,nonl(p,i+1),scalar_stop);
    }
    return end==SIZE_MAX ? i : SIZE_MAX;
}

static V *argument(Parser *p,const char *name,Context ctx) {
    const char *label=ctx==LAYER ? "a polygon layer" : "a numeric value";
    measure_next_infix(p,name,label);
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(name));
    }
    /* An incomplete expression must not claim a following definition or infix line. */
    size_t bad=can_expr(&view,i) && !field_definition(&view,i) ? invalid_argument(&view,i,ctx) : SIZE_MAX;
    if (bad!=SIZE_MAX) {
        Str message=join(p->d,join(p->d,lit(name),lit(" requires ")),lit(label));
        p->window.claimed=line_end(&view,bad);
        size_t next=nonl(&view,p->window.claimed);
        if (infix_line(&view,next)) {
            p->recovery_stop=next;
            syntax_at(p,bad,message);
        }
        measure_issue(p,message,bad);
    }
    if (i==p->i && part(&view,i) && !field_definition(&view,i)) claim_token(p,&view,i);
    measure_resume_before_field(p,1,keys);
    V *value=measure_arg(p,keys,ctx,ctx==LAYER ? 50 : 35,ctx==LAYER ? 0 : MEASURE_NUMERIC,name,label);
    if (ctx==LAYER && is_node(value,N_LayerRef)) {
        for (size_t j=i;j<p->i;j++) if (p->t[j].tag==T_STR) {
            Str id=svrf_text(get(value,"name"));
            field(value,"name",spelled_str(p->d,id,pack(p,i,p->i,0,0,0),range(p,i,p->i),0));
            break;
        }
    }
    return value;
}

static int take_key(Parser *p,int first,int last,const char *required) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    int k=measure_key(&view,i,keys);
    if (k>=first && k<=last && !measure_next_infix(p,owner,required)) {
        claim_token(p,&view,i); p->i=i+1;
        return k;
    }
    if (required) {
        measure_next_infix(p,owner,required);
        if (at(&view,i,"[")) {
            claim_token(p,&view,i); p->i=i;
            reject_bracket_field(p,lit(owner));
        }
        if (k) p->window.claimed=line_end(&view,i);
        measure_issue(p,join(p->d,lit("DFM PARTITION requires "),lit(required)),i);
    }
    return 0;
}

static int dimension(Parser *p,V *mods,int first,int last,const char *required) {
    int k=take_key(p,first,last,required);
    if (!k) return 0;
    size_t start=p->i-1;
    V *args=list(p->d);
    add(p->d,args,argument(p,keys[k-1],SCALAR));
    add(p->d,mods,measure_option(p,keys[k-1],args,start));
    return k;
}

void dfm_partition(Parser *p,V *op) {
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    V *mods=get(op,"modifiers");
    add(d,get(op,"operands"),argument(p,owner,LAYER));
    dimension(p,mods,JOG,JOG,"JOG");
    if (dimension(p,mods,GAP,GAPY,"GAP, GAPX or GAPY")==GAPX)
        dimension(p,mods,GAPY,GAPY,NULL);
    dimension(p,mods,MINSIZE,MINSIZE,"MINSIZE");
    size_t dimensions=svrf_count(mods);

    int orientation=take_key(p,ORTHOGONAL,ANGLED,NULL);
    if (orientation) {
        size_t start=p->i-1;
        take_key(p,ONLY,ONLY,orientation==ANGLED ? "ONLY after ANGLED" : "ONLY after ORTHOGONAL");
        add(d,mods,measure_option(p,orientation==ANGLED ? "ANGLED ONLY" : "ORTHOGONAL ONLY",list(d),start));
    }
    for (int k=CENTERED;k<=GLOBALXY;k++)
        if (take_key(p,k,k,NULL)) add(d,mods,measure_option(p,keys[k-1],list(d),p->i-1));

    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (measure_key(&view,i,keys) && !measure_next_infix(p,owner,NULL)) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Repeated or misplaced DFM PARTITION option"),i);
    }
    if (has(&view,i,F_COMPARISON_SYMBOLS) || (svrf_count(mods)>dimensions && has(&view,i,F_ARITHMETIC_BP))) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Unexpected operator after DFM PARTITION"),i);
    }
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(owner));
    }
    measure_no_extra_field(p,owner);
    measure_resume(p);
}

#define issue(x,key,msg) diagnostic(d,"semantic.dfm_partition." key,lit(msg),SVRF_ERROR,svrf_value_span(x))

void validate_dfm_partition(Doc *d,V *op,ScalarLookup lookup,GridLookup layer,void *ctx) {
    V *input=(V *)svrf_at(get(op,"operands"),0);
    GridKind kind=layer(ctx,input);
    if (kind==GRID_EDGE || kind==GRID_ERROR) issue(input,"layer_kind","DFM PARTITION requires a polygon layer");
    V *mods=get(op,"modifiers");
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *option=(V *)svrf_at(mods,i),*args=get(option,"arguments");
        if (!svrf_count(args)) continue;
        V *arg=(V *)svrf_at(args,0);
        double value;
        if (!checked_scalar(d,arg,&value,lookup,ctx)) continue;
        Str key=svrf_text(get(option,"kind"));
        if (equals(key,"JOG")) {
            if (value<0) issue(arg,"jog","JOG must be nonnegative");
        } else if (equals(key,"MINSIZE")) {
            if (value<0) issue(arg,"minsize","MINSIZE must be nonnegative");
        } else if (value<=0) {
            diagnostic(d,"semantic.dfm_partition.gap",join(d,key,lit(" must be positive")),
                       SVRF_ERROR,svrf_value_span(arg));
        }
    }
}
