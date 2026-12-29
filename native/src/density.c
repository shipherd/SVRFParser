#include "measurement_fields.h"

enum {
    WINDOW=1, STEP, PRINT, RDB, TRUNCATE, BACKUP, IGNORE, WRAP, INTERSECTING, RELATIVE, ABSOLUTE, EXTENDED,
    GRADIENT, MAGNITUDE, COMBINE, CENTERED, CENTERS, MAG, MAXIMUM, INSIDE, BY, CORNER, CMACRO, FMACRO
};
static const char *const convolve_words[]={
    "FILE",
    "WINDOW","STEP","PRINT","RDB","TRUNCATE","BACKUP","IGNORE","WRAP","INTERSECTING","RELATIVE","ABSOLUTE","EXTENDED",
    "GRADIENT","MAGNITUDE","COMBINE","CENTERED","CENTERS","MAG","MAXIMUM","INSIDE","BY","CORNER","CMACRO","FMACRO",NULL
};
static const char *const *const words=convolve_words+1;

static int option_at(const Parser *p,size_t i,int k) {
    size_t j=nonl(p,i+1);
    if (k==INSIDE) return at(p,j,"OF") && !field_definition(p,j);
    if (k==BY) return (at(p,j,"EXTENT") || at(p,j,"RECTANGLE") || at(p,j,"POLYGON")) && !field_definition(p,j);
    return k>0 && k<CMACRO;
}
static int dimension_at(const Parser *p,size_t i) {
    return i<p->limit && (part(p,i) || at(p,i,"(") || at(p,i,"$") || at(p,i,"+") || at(p,i,"-")) &&
           !field_definition(p,i) && !(p->t[i].tag==T_ID && (measure_key(p,i,words) || field_starts_statement(p,i)));
}
static int stop_macro(const Parser *p,size_t i) { return measure_key(p,i,words); }

static int density_word(Parser *p,const char *word) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (!at(&view,i,word) || field_definition(&view,i)) return 0;
    claim_token(p,&view,i); p->i=i+1; return 1;
}
static V *density_field(Parser *p,int k,int convolve) {
    size_t a=p->i++;
    const char *kind=words[k-1];
    const char *const *heads=convolve ? convolve_words : words;
    V *n;
    /* Generic recovery sees RDB as another statement; this head is already owned. */
    if (p->window.claimed<=a) p->window.claimed=a+1;
    if (k==PRINT || k==RDB) {
        int only=field_take(p,"ONLY");
        V *f=field_literal(p,convolve ? "FILE" : NULL,1);
        if (!f) field_fail(p,join(p->d,join(p->d,lit("DENSITY "),lit(kind)),lit(" requires a filename")),SIZE_MAX);
        n=node(p->d,N_DensityReport,range(p,a,p->i));
        field(n,"only",boolv(only)); field(n,"destination",f);
    } else if (k==WINDOW || k==STEP) {
        V *values=list(p->d);
        for (size_t j=0;j<2;j++) {
            Parser view;
            size_t i=field_peek(p,&view);
            if (!dimension_at(&view,i) || (convolve && measure_key(&view,i,heads)==1)) break;
            claim_token(p,&view,i); p->i=i;
            add(p->d,values,expr(p,35,SCALAR));
        }
        if (!svrf_count(values)) field_fail(p,join(p->d,join(p->d,lit("DENSITY "),lit(kind)),lit(" requires a dimension")),SIZE_MAX);
        n=node(p->d,N_DensityDimensions,range(p,a,p->i)); field(n,"values",values);
    } else {
        V *args=list(p->d);
        if (k==INSIDE) {
            density_word(p,"OF"); kind="INSIDE OF";
            if (density_word(p,"LAYER")) {
                kind="INSIDE OF LAYER";
                add(p->d,args,measure_arg(p,heads,LAYER,50,MEASURE_KEEP_NEXT,kind,"a layer"));
            } else if (density_word(p,"EXTENT")) kind="INSIDE OF EXTENT";
            else measure_window_coords(p,args,heads);
        } else if (k==BY) {
            if (density_word(p,"EXTENT")) kind="BY EXTENT";
            else if (density_word(p,"POLYGON")) kind="BY POLYGON";
            else { density_word(p,"RECTANGLE"); kind="BY RECTANGLE"; }
        }
        if (k>=GRADIENT && k<=COMBINE) {
            measure_bounds(p,args,heads,"DENSITY",MEASURE_KEEP_NEXT);
            if (!svrf_count(args)) field_fail(p,join(p->d,join(p->d,lit("DENSITY "),lit(kind)),lit(" requires a constraint")),SIZE_MAX);
        } else {
            int scalar=k>=CENTERED && k<=MAXIMUM;
            if (scalar || k==CORNER || !strcmp(kind,"BY EXTENT")) {
                V *v=measure_arg(p,heads,SCALAR,35,MEASURE_KEEP_NEXT,"DENSITY",scalar ? "a value" : NULL);
                if (v) add(p->d,args,v);
            }
        }
        return measure_option(p,kind,args,a);
    }
    field(n,"kind",strv(p->d,lit(kind))); return n;
}

static V *option(Parser *p,int allow_macro,int fragment) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (!fragment && at(&view,i,"[")) return measure_formula(p,&view,i,1);
    int k=measure_key(&view,i,words);
    if (allow_macro && k>=CMACRO && macro_call_starts(&view,i+1)) {
        int shape=macro_density_shape(&view,i+1);
        size_t prev=p->i;
        while (prev && p->t[prev-1].tag==T_NL) prev--;
        if (shape>0 || (shape<0 && prev && p->t[prev-1].b.line==p->t[i].a.line)) {
            claim_token(p,&view,i); p->i=i;
            return macro_invocation_until(p,1,stop_macro);
        }
    } else if (option_at(&view,i,k)) {
        claim_token(p,&view,i); p->i=i;
        return density_field(p,k,0);
    }
    return NULL;
}

V *density_take(Parser *p,int allow_macro) { return option(p,allow_macro,0); }

V *density_fragment(Parser *p) {
    Parser view; operation_lookahead(p,&view);
    size_t a=p->i,i=nonl(&view,a+1);
    int k=measure_key(&view,a,words);
    if (!option_at(&view,a,k) || k==PRINT || k==RDB || k==WRAP || k==BY || k==MAG || k==MAXIMUM || k==EXTENDED)
        return NULL;
    if (((k==WINDOW || k==STEP || (k>=CENTERED && k<=MAXIMUM)) && !dimension_at(&view,i)) ||
        (k>=GRADIENT && k<=COMBINE && !has(&view,i,F_COMPARISON_SYMBOLS))) return NULL;
    V *opts=list(p->d),*item;
    add(p->d,opts,density_field(p,k,0));
    while ((item=option(p,1,1))) add(p->d,opts,item);
    V *n=node(p->d,N_DensityOptions,range(p,a,p->i));
    field(n,"modifiers",opts);
    return n;
}

static int kernel_keyword(Str word) {
    static const char *const keys[]={"SCALE","GAUSS","FRACTAL","RMAX","RMIN","PARTIAL","CONVOLUTION_GRID",
                                     "NORMALIZATION","SKIP","FILL_LAYER","DUMMY_FILL",NULL};
    for (size_t i=0;keys[i];i++) if (raw_word_is(word,keys[i])) return 1;
    return 0;
}
unsigned density_kernel_issues(Str text,int marker) {
    Str body=litho_parameters(text),word;
    size_t cursor=0;
    unsigned issues=0;
    int embedded=0,gauss=0,fractal=0,needs_rmax=0,fill=0;
    int grid_auto=0,partial_auto=0;
    for (;;) {
        word=litho_word(body,&cursor);
        if (raw_word_is(word,"<SVRFSTART>")) { embedded=1; continue; }
        if (raw_word_is(word,"<SVRFEND>")) { embedded=0; continue; }
        if (word.size && embedded) continue;
        if (word.size && word.data[0]=='#') return 0;
        if (!word.size || raw_word_is(word,"SCALE")) {
            if (needs_rmax) issues|=1u<<DC_RMAX;
            if (partial_auto && !grid_auto) issues|=1u<<DC_PARTIAL;
            if (!word.size) break;
            grid_auto=partial_auto=0;
            Str scale=litho_word(body,&cursor);
            Str family=litho_word(body,&cursor);
            Str value=litho_word(body,&cursor);
            if ((scale.size && scale.data[0]=='#') || (family.size && family.data[0]=='#') ||
                (value.size && value.data[0]=='#')) return 0;
            needs_rmax=raw_word_is(family,"FRACTAL");
            if (kernel_keyword(scale) || (!needs_rmax && !raw_word_is(family,"GAUSS")) ||
                !value.size || kernel_keyword(value)) return 1u<<DC_FIELDS;
            gauss|=!needs_rmax; fractal|=needs_rmax;
            if (needs_rmax && nonpositive_literal(value)) issues|=1u<<DC_FRACTAL;
        } else if (raw_word_is(word,"RMAX")) {
            Str value=litho_word(body,&cursor);
            if (!value.size || kernel_keyword(value)) return 1u<<DC_RMAX;
            needs_rmax=0;
        } else if (raw_word_is(word,"CONVOLUTION_GRID")) grid_auto=raw_word_is(litho_word(body,&cursor),"AUTO");
        else if (raw_word_is(word,"PARTIAL")) partial_auto=raw_word_is(litho_word(body,&cursor),"AUTO");
        else if (raw_word_is(word,"FILL_LAYER") || raw_word_is(word,"DUMMY_FILL")) fill=1;
    }
    if (!gauss && !fractal) issues|=1u<<DC_FIELDS;
    if (gauss && fractal) issues|=1u<<DC_KERNEL;
    if (fill!=marker && (fill || gauss || fractal)) issues|=1u<<DC_MARKER;
    return issues;
}

static V *convolve_file(Parser *p,size_t start) {
    Parser view; size_t i=field_peek(p,&view);
    V *name=NULL,*body=NULL;
    if (!at(&view,i,"[")) {
        if (!measure_key(&view,i,convolve_words)) name=field_literal(p,NULL,0);
        if (!name || !svrf_text(name).size)
            measure_issue(p,lit("DENSITY CONVOLVE FILE requires a parameter block"),i);
    } else {
        size_t j=i+1,depth=1;
        for (;j<view.limit;j++) {
            if (at(&view,j,"[")) depth++;
            else if (at(&view,j,"]") && !--depth) break;
        }
        if (depth) measure_issue(p,lit("Unterminated DENSITY CONVOLVE FILE block"),i);
        size_t first=nonl(&view,i+1),last=j;
        while (last>i+1 && view.t[last-1].tag==T_NL) last--;
        claim_token(p,&view,j); p->i=j+1;
        if (first==j || view.t[first].a.line==view.t[i].a.line || view.t[last-1].b.line==view.t[j].a.line)
            measure_issue(p,lit("Convolution parameters require lines between the brackets"),i);
        body=strv(p->d,svrf_source(p->d,range(p,i,p->i)));
    }
    V *n=node(p->d,N_DensityFile,range(p,start,p->i));
    field(n,"parameter_block",name); field(n,"inline_text",body);
    return n;
}

void density_convolve(Parser *p,V *op) {
    Doc *d=p->d;
    V *args=get(op,"operands"),*bounds=get(op,"constraints"),*mods=get(op,"modifiers");
    const char *label="DENSITY CONVOLVE";
    if (!svrf_count(args)) add(d,args,measure_arg(p,convolve_words,LAYER,50,MEASURE_KEEP_NEXT,label,"an input layer"));
    for (;;) {
        Parser view; size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,convolve_words);
        if (k==1) {
            claim_token(p,&view,i); p->i=i+1;
            add(d,mods,convolve_file(p,i));
        } else if (at(&view,i,"[")) {
            add(d,mods,measure_formula(p,&view,i,1));
        } else if (has(&view,i,F_COMPARISON_SYMBOLS)) {
            measure_bounds(p,bounds,convolve_words,label,MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
        } else if (k && option_at(&view,i,k-1)) {
            claim_token(p,&view,i); p->i=i;
            add(d,mods,density_field(p,k-1,1));
        } else if (!svrf_count(mods) && !svrf_count(bounds)) {
            V *marker=measure_arg(p,convolve_words,LAYER,50,MEASURE_KEEP_NEXT,label,NULL);
            if (!marker) break;
            add(d,args,marker);
        } else break;
    }
    if (!svrf_count(bounds)) measure_issue(p,lit("DENSITY CONVOLVE requires a constraint"),SIZE_MAX);
}

typedef struct {
    Doc *d;
    LayerOperandKey *inputs;
    size_t count;
    DensityArea *areas;
    int convolve;
} FormulaCheck;

static svrf_visit check_call(void *ctx,const V *call) {
    FormulaCheck *check=ctx;
    Doc *d=check->d;
    if (check->convolve && is_node(call,N_BinaryOp)) {
        Str op=svrf_text(svrf_field(call,"op"));
        if (!(equals(op,"+") || equals(op,"-") || equals(op,"*") || equals(op,"/")))
            diagnostic(d,"semantic.density.operator",lit("Operator is not defined for DENSITY CONVOLVE"),
                       SVRF_ERROR,svrf_value_span(call));
    }
    if (!is_node(call,N_FuncCall)) return SVRF_VISIT_CHILDREN;
    Str name=svrf_text(svrf_field(call,"name"));
    const V *args=svrf_field(call,"args");
    size_t count=svrf_count(args);
    int area=equals(name,"AREA"),math=measure_math_arity(name);
    if (!area && (check->convolve || !math)) {
        diagnostic(d,"semantic.density.function",lit("Unknown DENSITY function"),SVRF_ERROR,svrf_value_span(call));
    } else if (area ? count>1 : count!=(size_t)math) {
        diagnostic(d,"semantic.density.arity",lit("Incorrect number of arguments to DENSITY function"),
                   SVRF_ERROR,svrf_value_span(call));
    } else if (area && count) {
        V *arg=(V *)svrf_at(args,0);
        LayerOperandKey key=layer_operand_key(d,arg);
        int member=!check->count || !key.name.size;
        for (size_t i=0;!member && i<check->count;i++) {
            LayerOperandKey input=check->inputs[i];
            member=key.number==input.number && equal(key.name,input.name);
        }
        if (!member || !(is_node(arg,N_LayerRef) || is_node(arg,N_StringLiteral) || is_node(arg,N_NumberLiteral))) {
            diagnostic(d,"semantic.density.input",lit("AREA requires a DENSITY input layer"),SVRF_ERROR,svrf_value_span(arg));
        } else if (key.name.size) {
            DensityArea *ref=alloc_mem(d,sizeof(*ref));
            *ref=(DensityArea){check->areas,key,arg};
            check->areas=ref;
        }
    }
    return SVRF_VISIT_CHILDREN;
}

DensityArea *density_formula_areas(Doc *d,V *op,int in_macro) {
    V *mods=get(op,"modifiers"),*inputs=get(op,"operands");
    int found=0,unknown=in_macro;
    for (size_t i=0;i<svrf_count(mods);i++) {
        const V *m=svrf_at(mods,i);
        found|=is_node(m,N_BracketExpr);
        unknown|=is_node(m,N_OperationClause) || is_node(m,N_IfDef) || is_node(m,N_IfDefExp) || is_node(m,N_IfExpr);
    }
    if (!found) return NULL;
    FormulaCheck check={.d=d,.count=unknown ? 0 : svrf_count(inputs),
                        .convolve=equals(svrf_text(get(op,"op")),"DENSITY CONVOLVE")};
    if (check.convolve && check.count>1) check.count=1; /* The marker is not a density input. */
    if (check.count) check.inputs=alloc_array(d,check.count,sizeof(*check.inputs));
    for (size_t i=0;i<check.count;i++) {
        check.inputs[i]=layer_operand_key(d,svrf_at(inputs,i));
        if (!check.inputs[i].name.size) check.count=0;
    }
    int seen=0;
    for (size_t i=0;i<svrf_count(mods);i++) {
        const V *m=svrf_at(mods,i);
        if (!is_node(m,N_BracketExpr)) continue;
        if (seen || !svrf_count(svrf_field(m,"items")))
            diagnostic(d,"semantic.density.formula",lit("Expected at most one nonempty DENSITY formula"),
                       SVRF_ERROR,svrf_value_span(m));
        seen=1;
        svrf_status rc=svrf_walk(m,check_call,&check);
        if (rc!=SVRF_OK) longjmp(d->failure,rc);
    }
    return check.areas;
}
