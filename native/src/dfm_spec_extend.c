#include "measurement_fields.h"
#include "typed_directives.h"

enum {
    HORIZONTAL=1, VERTICAL, GAP, ONLY, EXTENDABLE, EXTEND_REGION, BLOCKER, REFERENCE,
    COLOR_A, COLOR_B, SPACE_C2C, SPACE, SC_SPACE_C2C, SC_SPACE, DC_SPACE_C2C, DC_SPACE, MAXLENGTH,
    EXTEND, BY
};
static const char *const keys[]={
    "HORIZONTAL","VERTICAL","GAP","ONLY","EXTENDABLE","EXTEND_REGION","BLOCKER","REFERENCE",
    "COLOR_A","COLOR_B","SPACE_C2C","SPACE","SC_SPACE_C2C","SC_SPACE","DC_SPACE_C2C","DC_SPACE",
    "MAXLENGTH","EXTEND","BY",NULL
};
static const char *const directions[]={"HORIZONTAL","VERTICAL",NULL};

int dfm_spec_extend_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"SPEC") && equals(svrf_text(svrf_at(words,2)),"EXTEND");
}

static int independent_infix(const Parser *view,size_t i) {
    /* BY is also an infix operator, but EXTEND BY belongs to a spacing clause. */
    return infix_line(view,i) && !(at(view,i,"EXTEND") && measure_key(view,i+1,keys)==BY);
}

static int peek(Parser *p) {
    Parser view;
    size_t i=field_peek(p,&view);
    int k=measure_key(&view,i,keys);
    return k && (i==p->i || !independent_infix(&view,i)) ? k : 0;
}

static size_t take_key(Parser *p,int k) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (measure_key(&view,i,keys)!=k || (i!=p->i && independent_infix(&view,i)))
        measure_issue(p,join(p->d,lit("DFM SPEC EXTEND requires "),lit(keys[k-1])),i);
    claim_token(p,&view,i);
    p->i=i+1;
    return i;
}

static void resume_name(Parser *p,const char *const fields[]) {
    /* Do not take the first word of a wrapped DFM EXTEND or LAYER command. */
    Parser view;
    size_t i=field_peek(p,&view),end=i;
    if (i!=p->i && i<view.limit && !manual_at(&view,i,&end) && !op_start(&view,i))
        measure_resume_before_field(p,1,fields);
}

static V *spec_name(Parser *p) {
    Parser view;
    resume_name(p,directions);
    size_t i=field_peek(p,&view);
    if (i>=view.limit || view.t[i].tag==T_PP || view.t[i].tag==T_AT || at(&view,i,"}") ||
        field_definition(&view,i) || (i!=p->i && (infix_line(&view,i) ||
        (view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::") && field_starts_statement(&view,i)))))
        return NULL;
    if ((view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) || !spelling(&view,i).size || measure_key(&view,i,directions))
        measure_issue(p,lit("DFM SPEC EXTEND requires a specification name"),i);
    if (view.t[i].tag==T_STR) {
        claim_token(p,&view,i);
        p->i=i+1;
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(&view,i)),i);
    }
    claim_token(p,&view,name_end(&view,i)-1);
    p->i=i;
    Str id=name(p,1);
    return measure_item(p,N_TraceName,"name",strv(p->d,id),i);
}

static void layer_field(Parser *p,V *args,int k) {
    size_t i=take_key(p,k);
    V *values=list(p->d);
    resume_name(p,keys);
    Parser view;
    size_t j=field_peek(p,&view);
    if (j<view.limit && view.t[j].tag==T_STR && !spelling(&view,j).size)
        measure_issue(p,join(p->d,lit(keys[k-1]),lit(" requires a layer")),j);
    add(p->d,values,measure_arg(p,keys,LAYER,50,MEASURE_KEEP_NEXT,keys[k-1],"a layer"));
    add(p->d,args,measure_option(p,keys[k-1],values,i));
}

static V *distance_value(Parser *p,const char *owner) {
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,owner,"a distance");
}

static void distance_field(Parser *p,V *args,int k,int extend) {
    Doc *d=p->d;
    size_t i=take_key(p,k);
    V *values=list(d);
    add(d,values,distance_value(p,keys[k-1]));
    if (extend) {
        size_t j=take_key(p,EXTEND);
        take_key(p,BY);
        V *by=list(d);
        add(d,by,distance_value(p,"EXTEND BY"));
        add(d,values,measure_option(p,"EXTEND BY",by,j));
    }
    add(d,args,measure_option(p,keys[k-1],values,i));
}

static void spacing(Parser *p,V *args,int colored) {
    layer_field(p,args,EXTENDABLE);
    layer_field(p,args,REFERENCE);
    if (colored) {
        distance_field(p,args,SC_SPACE_C2C,0);
        distance_field(p,args,SC_SPACE,1);
        distance_field(p,args,DC_SPACE_C2C,0);
        distance_field(p,args,DC_SPACE,1);
    } else {
        distance_field(p,args,SPACE_C2C,0);
        distance_field(p,args,SPACE,1);
    }
}

static void regular_spec(Parser *p,V *args) {
    /* BLOCKER can precede the region or follow the last spacing clause. */
    int early_blocker=peek(p)==BLOCKER;
    if (early_blocker) layer_field(p,args,BLOCKER);
    layer_field(p,args,EXTEND_REGION);
    if (peek(p)==COLOR_A) {
        for (int k=COLOR_A;k<=COLOR_B;k++) {
            size_t i=take_key(p,k);
            V *children=list(p->d);
            spacing(p,children,1);
            add(p->d,args,measure_option(p,keys[k-1],children,i));
        }
    } else spacing(p,args,0);
    if (!early_blocker && peek(p)==BLOCKER) layer_field(p,args,BLOCKER);
    if (peek(p)==MAXLENGTH) distance_field(p,args,MAXLENGTH,0);
}

static void gap_spec(Parser *p,V *args) {
    size_t i=take_key(p,GAP);
    int only=peek(p)==ONLY;
    if (only) take_key(p,ONLY);
    add(p->d,args,measure_option(p,only ? "GAP ONLY" : "GAP",list(p->d),i));
    int seen[BLOCKER+1]={0},k;
    while ((k=peek(p))>=EXTENDABLE && k<=BLOCKER && !seen[k]) {
        seen[k]=1;
        layer_field(p,args,k);
    }
    if (!seen[EXTENDABLE]) measure_issue(p,lit("GAP requires EXTENDABLE"),SIZE_MAX);
    if (!only && !seen[EXTEND_REGION])
        measure_issue(p,lit("GAP requires EXTEND_REGION unless ONLY is specified"),SIZE_MAX);
}

/* Keep remaining field rows in the same error node without claiming the next statement. */
static void recovery_rows(Parser *p) {
    size_t end=p->i,i;
    p->window.ceiling=p->limit;
    p->window.claimed=end;
    while ((i=nonl(p,end))<p->limit && !independent_infix(p,i)) {
        if (!measure_key(p,i,keys)) {
            size_t tail=measure_atom_end(p,i);
            if (tail==SIZE_MAX || field_starts_statement(p,i) ||
                (!measure_key(p,end-1,keys) && !measure_key(p,nonl(p,tail),keys))) break;
        }
        while (i<p->limit && p->t[i].tag!=T_NL) {
            if (p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"{") || at(p,i,"}") ||
                field_definition(p,i)) return;
            i++;
        }
        p->window.claimed=end=i;
    }
}

void parse_dfm_spec_extend(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    V *args=get(n,"arguments"),*id=spec_name(p);
    if (!id) return;
    add(p->d,args,id);
    StatementWindow saved=p->window;
    recovery_rows(p);
    int direction=peek(p);
    /* Leave name-only declarations available for forward references. */
    if (direction==HORIZONTAL || direction==VERTICAL) {
        size_t i=take_key(p,direction);
        add(p->d,args,measure_option(p,keys[direction-1],list(p->d),i));
        if (peek(p)==GAP) gap_spec(p,args);
        else regular_spec(p,args);
    }
    if (peek(p)) measure_issue(p,join(p->d,lit("Unexpected option in "),lit(command)),SIZE_MAX);
    measure_no_extra_field(p,command);
    p->window=saved;
}

void validate_dfm_spec_extend(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",lit("DFM SPEC EXTEND requires a specification name"),
                   SVRF_ERROR,svrf_value_span(n));
        return;
    }
    LayerOperandKey reference={0};
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *option=svrf_at(args,i),*values=svrf_field(option,"arguments");
        Str key=svrf_text(svrf_field(option,"kind"));
        if (equals(key,"MAXLENGTH")) {
            V *value=(V *)svrf_at(values,0);
            double length;
            if (known_scalar(d,value,&length) && length<=0)
                diagnostic(d,"semantic.dfm_extend.maxlength",lit("MAXLENGTH must be positive"),
                           SVRF_ERROR,svrf_value_span(value));
        } else if (equals(key,"COLOR_A") || equals(key,"COLOR_B")) {
            for (size_t j=0;j<svrf_count(values);j++) {
                const V *field_node=svrf_at(values,j);
                if (!equals(svrf_text(svrf_field(field_node,"kind")),"REFERENCE")) continue;
                const V *layer=svrf_at(svrf_field(field_node,"arguments"),0);
                LayerOperandKey current=layer_operand_key(d,layer);
                if (current.name.size && current.number==reference.number && equal(current.name,reference.name))
                    diagnostic(d,"semantic.dfm_extend.reference",lit("Colors require different reference layers"),
                               SVRF_ERROR,svrf_value_span(layer));
                reference=current;
                break;
            }
        }
    }
}
