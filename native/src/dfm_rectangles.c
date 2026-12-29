#include "measurement_fields.h"

static const char rectangles[]="DFM RECTANGLES", stamp[]="DFM STAMP", remove_edge[]="DFM REMOVE EDGE";
enum {
    MAX_MODE=1, RESGRID, NOWARN, OFFSET, MAINTAIN, MINSIZE, REPEAT, FILTERX, FILTERY,
    SPACING, REGION, NREPEATS, ALL, TAG
};
static const char *const keys[]={
    "MAX","RESGRID","NOWARN","OFFSET","MAINTAIN","MINSIZE","REPEAT","FILTERX","FILTERY",
    "SPACING","REGION","NREPEATS","ALL","TAG",NULL
};
static const char *const by[]={"BY",NULL};
static const char *const remove_keys[]={"NONOTCH","NOHOLE",NULL};

static size_t peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}
static void consume(Parser *p,const Parser *view,size_t i) {
    claim_token(p,view,i); p->i=i+1;
}
static int max_call(const Parser *p,size_t i) {
    return measure_key(p,i,keys)==MAX_MODE && at(p,i+1,"(");
}
static int scalar_stop(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || (measure_key(p,i,keys) && !max_call(p,i)) ||
           (i>p->i && p->t[i-1].tag==T_NL && i!=nonl(p,p->i) && (infix_line(p,i) || field_starts_statement(p,i)));
}
static int grid_directive(const Parser *p,size_t i) {
    /* A keyword alone can still be a variable, including a wrapped name suffix. */
    size_t end;
    return part(p,i+1) && p->t[i].tag==T_ID && starts_line(p,i) && manual_at(p,i,&end) &&
           !measure_key(p,i+1,keys) && !has(p,i+1,F_INFIX_BP);
}
static int grid_stop(const Parser *p,size_t i) {
    if (scalar_stop(p,i)) return 1;
    /* A dangling qualifier must not turn the next directive into a grid variable. */
    if (p->t[i].tag!=T_ID) return 0;
    size_t end=name_end(p,i);
    return end>i+1 && p->t[end-2].tag==T_NL && grid_directive(p,end-1);
}
static void bad_argument(Parser *p,const Parser *view,size_t i,Str message) {
    p->window.claimed=line_end(view,i);
    size_t next=nonl(view,p->window.claimed);
    if (infix_line(view,next) || (next<view->limit && field_starts_statement(view,next))) {
        p->recovery_stop=next;
        syntax_at(p,i,message);
    }
    measure_issue(p,message,i);
}
static void bad_bracket(Parser *p,const Parser *view,size_t i) {
    /* Skip assignments inside a closed field before recovering the rest of its row. */
    size_t close=closing_bracket(view,i);
    if (close<line_end(view,i)) {
        consume(p,view,close);
        measure_issue(p,lit("Unexpected bracket field in DFM RECTANGLES"),i);
    }
    claim_token(p,view,i); p->i=i;
    reject_bracket_field(p,lit(rectangles));
}
static int take_key(Parser *p,int key) {
    Parser view; size_t i=peek(p,&view);
    if (measure_key(&view,i,keys)!=key || (key==MAX_MODE && max_call(&view,i))) return 0;
    if (measure_next_infix(p,rectangles,NULL)) return 0;
    consume(p,&view,i); return 1;
}
static size_t argument_start(Parser *p,Parser *view,const char *const reserved[],int optional) {
    size_t i=peek(p,view);
    if (reserved==keys && !optional && at(view,i,"[")) bad_bracket(p,view,i);
    /* Bound recovery before an incomplete expression can consume a definition. */
    if (at(view,i,"(") && measure_atom_end(view,i)==SIZE_MAX) {
        if (reserved==keys) bad_argument(p,view,i,lit("Expected ) after DFM argument"));
        p->window.claimed=line_end(view,i);
        measure_issue(p,lit("Expected ) after DFM argument"),i);
    }
    if (!optional && i!=p->i && measure_key(view,i,reserved) && !infix_line(view,i)) {
        p->window.claimed=line_end(view,i);
        claim_token(p,view,i); p->i=i;
    }
    return i;
}
static void invalid_field(Parser *p,const Parser *view,size_t i,Str message) {
    if (part(view,i) && !field_definition(view,i) && !field_starts_statement(view,i) && !infix_line(view,i))
        p->window.claimed=line_end(view,i);
    measure_issue(p,message,i);
}
static V *input_layer(Parser *p,const char *owner,const char *const reserved[]) {
    Parser view; size_t i=argument_start(p,&view,reserved,0);
    if (reserved==keys && max_call(&view,i)) reserved=keys+1;
    if (i!=p->i && i<view.limit && !field_definition(&view,i)) {
        /* A wrapped STAMP input followed by BY resembles a separate infix line. */
        size_t end=i;
        if (reserved==by) {
            end=measure_atom_end(&view,i);
            if (end!=SIZE_MAX && measure_key(&view,nonl(&view,end),by)) {
                claim_token(p,&view,i); p->i=i;
            }
        } else if (view.t[i].tag==T_ID && field_starts_statement(&view,i) && !op_start(&view,i) &&
                   !manual_at(&view,i,&end) && !infix_line(&view,i)) {
            /* A directive prefix such as MASK alone can still be a layer name. */
            claim_token(p,&view,i); p->i=i;
        }
    }
    if (i==p->i && part(&view,i) && !measure_key(&view,i,reserved) && !field_definition(&view,i))
        claim_token(p,&view,i);
    return measure_arg(p,reserved,LAYER,50,MEASURE_KEEP_NEXT,owner,"an input layer");
}
static V *flag(Parser *p,const char *key) {
    return measure_option(p,key,list(p->d),p->i-1);
}
static V *property_label(Parser *p,const char *owner) {
    measure_next_infix(p,owner,"a quoted property name");
    Parser view; size_t i=peek(p,&view);
    if (!strcmp(owner,"TAG") && at(&view,i,"[")) bad_bracket(p,&view,i);
    Str label={0};
    if (i<view.limit && view.t[i].tag==T_STR && !field_definition(&view,i)) label=spelling(&view,i);
    if (!label.size) invalid_field(p,&view,i,join(p->d,lit(owner),lit(" requires a nonempty quoted property name")));
    consume(p,&view,i);
    return measure_item(p,N_DfmPropertyLabel,"name",strv(p->d,label),i);
}
static void dimensions(Parser *p,V *out,const char *owner,int minimum,int maximum,int properties) {
    const char *const *reserved=!strcmp(owner,remove_edge) ? remove_keys : keys;
    int grid=!strcmp(owner,"RESGRID");
    const char *label=properties ? "a dimension or quoted property" : "a numeric value";
    for (int n=0;n<maximum;n++) {
        Parser view; size_t i=argument_start(p,&view,reserved,n>=minimum);
        V *value;
        /* A missing second axis can otherwise consume a same-line directive. */
        if (grid && n<minimum && i==p->i && grid_directive(&view,i)) {
            p->window.claimed=p->recovery_stop=i;
            syntax_at(p,i,lit("RESGRID requires a numeric value"));
        }
        if (i<view.limit && view.t[i].tag==T_STR && !field_definition(&view,i)) {
            if (n>=minimum && measure_next_infix(p,owner,NULL)) break;
            if (!properties) invalid_field(p,&view,i,join(p->d,lit(owner),lit(" requires a numeric value")));
            value=property_label(p,owner);
        } else {
            /* MAX is the first reserved word, but MAX(...) is a numeric call. */
            const char *const *words=reserved==keys && max_call(&view,i) ? keys+1 : reserved;
            if (reserved==keys && can_expr(&view,i) && !at(&view,i,"[") &&
                !measure_key(&view,i,words) && !field_definition(&view,i) &&
                !measure_next_infix(p,owner,n<minimum ? label : NULL) &&
                measure_scalar_end(&view,i,grid ? grid_stop : scalar_stop)==SIZE_MAX) {
                Str message=join(p->d,join(p->d,lit(owner),lit(" requires ")),lit(label));
                bad_argument(p,&view,i,message);
            }
            value=measure_arg(p,words,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,owner,n<minimum ? label : NULL);
        }
        if (!value) break;
        add(p->d,out,value);
    }
}

static void repeat_options(Parser *p,V *args) {
    Doc *d=p->d;
    dimensions(p,args,"REPEAT",1,2,0);
    if (take_key(p,NREPEATS)) {
        size_t start=p->i-1;
        V *count=list(d);
        if (take_key(p,ALL)) add(d,count,flag(p,"ALL"));
        else dimensions(p,count,"NREPEATS",1,1,0);
        add(d,args,measure_option(p,"NREPEATS",count,start));
    }
    if (take_key(p,TAG)) {
        size_t start=p->i-1;
        V *values=list(d);
        add(d,values,property_label(p,"TAG"));
        add(d,args,measure_option(p,"TAG",values,start));
    }
}

static void parse_rectangles(Parser *p,V *operands,V *mods) {
    Doc *d=p->d;
    int max_mode=take_key(p,MAX_MODE);
    if (max_mode) add(d,mods,flag(p,"MAX"));
    else dimensions(p,operands,rectangles,3,4,1);

    unsigned seen=0;
    for (;;) {
        Parser view; size_t i=peek(p,&view);
        int k=measure_key(&view,i,keys);
        if (!k || measure_next_infix(p,rectangles,NULL)) break;
        consume(p,&view,i);
        const char *key=keys[k-1];
        int slot=k==FILTERY ? FILTERX : k;
        int allowed=k==RESGRID || k==NOWARN || (max_mode ? k>=MINSIZE && k<=FILTERY : k==OFFSET || k==MAINTAIN);
        if (!allowed || (seen&(1u<<slot)))
            measure_issue(p,join(d,lit("Unexpected or repeated DFM RECTANGLES option "),lit(key)),i);
        seen|=1u<<slot;
        V *args=list(d);
        if (k==RESGRID) {
            dimensions(p,args,key,0,1,0);
            if (svrf_count(args)) dimensions(p,args,key,1,1,0);
        } else if (k==OFFSET) dimensions(p,args,key,1,2,1);
        else if (k==MAINTAIN) {
            measure_require(p,"SPACING",key);
            key=take_key(p,REGION) ? "MAINTAIN SPACING REGION" : "MAINTAIN SPACING";
        } else if (k==MINSIZE) dimensions(p,args,key,2,2,0);
        else if (k==REPEAT) repeat_options(p,args);
        else if (slot==FILTERX) dimensions(p,args,key,1,1,0);
        add(d,mods,measure_option(p,key,args,i));
    }
}

static void parse_stamp(Parser *p,V *mods) {
    Doc *d=p->d; Parser view; size_t i=peek(p,&view);
    if (!measure_key(&view,i,by)) invalid_field(p,&view,i,lit("DFM STAMP requires BY"));
    consume(p,&view,i);
    V *args=list(d);
    add(d,args,property_label(p,"BY"));
    add(d,mods,measure_option(p,"BY",args,i));
    i=peek(p,&view);
    if (measure_key(&view,i,by) && !measure_next_infix(p,stamp,NULL))
        invalid_field(p,&view,i,lit("Repeated DFM STAMP BY"));
}

static void parse_remove(Parser *p,V *operands,V *mods) {
    dimensions(p,operands,remove_edge,1,2,0);
    unsigned seen=0;
    for (;;) {
        Parser view; size_t i=peek(p,&view);
        int k=measure_key(&view,i,remove_keys);
        if (!k || measure_next_infix(p,remove_edge,NULL)) break;
        consume(p,&view,i);
        const char *key=remove_keys[k-1];
        if (seen&(1u<<k)) measure_issue(p,join(p->d,lit("Repeated DFM REMOVE EDGE "),lit(key)),i);
        seen|=1u<<k;
        add(p->d,mods,flag(p,key));
    }
}

void dfm_rectangles(Parser *p,V *op) {
    Doc *d=p->d; Str name=svrf_text(get(op,"op"));
    V *operands=get(op,"operands"),*mods=get(op,"modifiers");
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    const char *owner;
    if (equals(name,stamp)) {
        owner=stamp;
        add(d,operands,input_layer(p,owner,by));
        parse_stamp(p,mods);
    } else if (equals(name,rectangles)) {
        owner=rectangles;
        add(d,operands,input_layer(p,owner,keys));
        parse_rectangles(p,operands,mods);
    } else {
        owner=remove_edge;
        d->semantic_features|=NEED_POLYGON_STATE;
        add(d,operands,input_layer(p,owner,remove_keys));
        parse_remove(p,operands,mods);
    }
    Parser view; operation_lookahead(p,&view);
    if (has(&view,p->i,F_COMPARISON_SYMBOLS))
        measure_issue(p,join(d,lit("Unexpected constraint after "),lit(owner)),p->i);
    if (owner==rectangles && has(&view,p->i,F_ARITHMETIC_BP))
        measure_issue(p,lit("Unexpected operator after DFM RECTANGLES"),p->i);
    if (owner==rectangles && at(&view,p->i,"[")) bad_bracket(p,&view,p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(owner));
    measure_no_extra_field(p,owner);
    measure_resume(p);
}

#define issue(v,key,msg) diagnostic(d,"semantic.dfm_rectangles." key,lit(msg),SVRF_ERROR,svrf_value_span(v))

void validate_dfm_rectangles(Doc *d,V *op,ScalarLookup lookup,GridLookup layer,void *ctx) {
    V *args=get(op,"operands"),*mods=get(op,"modifiers");
    V *input=(V *)svrf_at(args,0);
    GridKind kind=layer(ctx,input);
    double x;
    if (kind==GRID_EDGE || kind==GRID_ERROR)
        issue(input,"layer_kind","DFM RECTANGLES requires a polygon layer");
    else if (kind==GRID_ORIGINAL && (is_node(input,N_UnaryOp) || is_node(input,N_BinaryOp) || is_node(input,N_FuncCall)))
        checked_scalar(d,input,&x,lookup,ctx);
    for (size_t i=1;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(args,i);
        if (!is_node(value,N_DfmPropertyLabel) && checked_scalar(d,value,&x,lookup,ctx) && x<=0)
            issue(value,"dimension","Rectangle dimensions and spacing must be positive");
    }
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *option=(V *)svrf_at(mods,i),*values=get(option,"arguments");
        Str key=svrf_text(get(option,"kind"));
        int grid=equals(key,"RESGRID");
        for (size_t j=0;j<svrf_count(values);j++) {
            V *value=(V *)svrf_at(values,j);
            if (is_node(value,N_GeometryOption)) {
                if (!equals(svrf_text(get(value,"kind")),"NREPEATS")) continue;
                value=(V *)svrf_at(get(value,"arguments"),0);
                if (is_node(value,N_GeometryOption)) continue;
            }
            if (is_node(value,N_DfmPropertyLabel)) continue;
            if (!(grid ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) continue;
            if (grid && (x<=0 || !is_integer(x) || !integral_operand(d,value,lookup,ctx)))
                issue(value,"resgrid","RESGRID requires positive integers");
            else if (equals(key,"OFFSET") && x<0) issue(value,"offset","OFFSET must be nonnegative");
            else if (equals(key,"MINSIZE") && x<0) issue(value,"minsize","MINSIZE must be nonnegative");
        }
    }
}
