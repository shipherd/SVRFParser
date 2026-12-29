#include "measurement_fields.h"
#include "typed_directives.h"

enum { K_ON=1, K_REFERENCE, K_TEMPERATURE, K_VARIATION, K_TYPE, K_NAME, K_MASK, K_PERCENT, K_DELTA };
static const char *const keys[]={
    "ON","REFERENCE","TEMPERATURE","VARIATION","TYPE","NAME","MASK","PERCENT","DELTA",NULL
};
static const char *const parameters[]={
    "DIELECTRIC_CONSTANT","ILD","THICKNESS","WIDTH","MASK_OFFSET_X","MASK_OFFSET_Y",NULL
};

int pex_sensitivity_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"SENSITIVITY");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    if (part(p,i))
        while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t right=measure_atom_end(p,nonl(p,end));
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    static const char *const selections[]={"COPY","NET","WITH",NULL};
    static const char *const width[]={"WIDTH",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (part(p,i)) {
        /* A dangling qualifier cannot extend into the next row's definition. */
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
        if (field_definition(p,i)) return 1;
        if (p->t[i].tag==T_ID && end==i+1 && compact_field_end(p,i,0)==i+1) {
            if (at(p,i,"MASK") ? manual_at(p,i,&end)!=NULL : field_starts_statement(p,i)) return 1;
        }
    } else if (!at(p,i,"(")) return 0;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit) return 0;
    if (measure_key(p,op,measures) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    if (measure_key(p,op,selections)) {
        size_t j=nonl(p,op+1);
        if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
        if (at(p,op,"NET")) return j<p->limit && p->t[j].tag==T_STR && !prefix_operation(p,op);
        return measure_key(p,j,width) && has(p,nonl(p,j+1),F_COMPARISON_SYMBOLS);
    }
    /* A complete prefix operation owns both its inputs, not the preceding field. */
    Parser view=*p;
    view.i=i;
    int infix=at(p,i,"(") ? p->t[op].tag==T_ID && has(p,op,F_INFIX_BP) && !at(p,op,"BY") &&
              !at(p,op+1,":") && !at(p,op+1,"::") && !field_definition(p,op) : next_layer_infix(&view);
    return infix && !prefix_operation(p,op);
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && compact_field_end(p,i,0)==i+1 && !boundary(p,i) ? k : 0;
}

static int next_key(const Parser *p,size_t *i) {
    *i=nonl(p,p->i);
    return key(p,*i);
}

static void issue_from(Parser *p,size_t end,size_t i,Str message) {
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t next=measure_atom_end(p,end);
            end=next==SIZE_MAX ? end+1 : next;
        } else end=local_name_end(p,end);
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static void issue(Parser *p,size_t i,Str message) {
    issue_from(p,i,i,message);
}

static V *selector(Parser *p,size_t i,int k) {
    if (!part(p,i) || key(p,i))
        issue(p,i,join(p->d,lit(keys[k-1]),lit(" requires a name")));
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified name"));
    if (boundary(p,i)) issue(p,i,join(p->d,lit(keys[k-1]),lit(" requires a name")));
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            issue(p,j,lit("Unterminated sensitivity name"));
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    size_t compact=compact_field_end(p,i,0);
    if (compact>end) p->i=compact;
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,p->i,0,0,0)),i);
}

static V *number_field(Parser *p,int k) {
    size_t start=nonl(p,p->i);
    int grouped=!boundary(p,start) && field_take(p,"(");
    size_t i=nonl(p,p->i);
    int negative=at(p,i,"-");
    size_t j=negative || at(p,i,"+") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || boundary(p,j))
        issue_from(p,start,i,join(p->d,lit(keys[k-1]),lit(" requires a number")));
    if (at(p,j+1,":") || at(p,j+1,"::"))
        issue_from(p,start,j+1,join(p->d,lit(keys[k-1]),lit(" requires a number")));
    p->i=j+1;
    Str digits=raw(p,j);
    V *value=numv(p->d,negative ? join(p->d,lit("-"),digits) : digits);
    V *number=measure_item(p,N_NumberLiteral,"value",value,i);
    if (grouped && !field_take(p,")"))
        issue_from(p,start,nonl(p,p->i),join(p->d,lit("Expected ')' after "),lit(keys[k-1])));
    return number;
}

static void option(Parser *p,V *fields,size_t start,int k) {
    p->i=start+1;
    V *values=list(p->d);
    size_t i=nonl(p,p->i);
    if (k==K_TYPE) {
        int parameter=measure_key(p,i,parameters);
        if (!parameter || compact_field_end(p,i,0)!=i+1 || boundary(p,i))
            issue(p,i,lit("Expected a sensitivity parameter"));
        p->i=i+1;
        add(p->d,values,measure_option(p,parameters[parameter-1],list(p->d),i));
    } else if (k==K_REFERENCE || k==K_NAME) {
        add(p->d,values,selector(p,i,k));
    } else if (k!=K_ON && k!=K_TEMPERATURE) {
        add(p->d,values,number_field(p,k));
    }
    add(p->d,fields,measure_option(p,keys[k-1],values,start));
}

static V *variation(Parser *p,size_t start) {
    V *fields=list(p->d);
    add(p->d,fields,selector(p,nonl(p,start+1),K_VARIATION));
    size_t i;
    int k=next_key(p,&i);
    /* NAME may precede the first TYPE; later TYPE clauses have their own options. */
    int named=k==K_NAME;
    if (named) {
        option(p,fields,i,k);
        k=next_key(p,&i);
    }
    do {
        for (int expected=K_TYPE;expected<=K_MASK;expected++) {
            if (k==expected && !(named && k==K_NAME)) {
                option(p,fields,i,k);
                k=next_key(p,&i);
            }
        }
        if (k==K_PERCENT || k==K_DELTA) {
            option(p,fields,i,k);
            k=next_key(p,&i);
        }
        named=0;
    } while (k==K_TYPE);
    return measure_option(p,"VARIATION",fields,start);
}

void parse_pex_sensitivity(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    int k=next_key(p,&i);
    if (k==K_ON) {
        option(p,args,i,k);
        i=nonl(p,p->i);
    } else {
        if (k==K_REFERENCE) {
            option(p,args,i,k);
            k=next_key(p,&i);
        }
        if (k==K_TEMPERATURE) {
            option(p,args,i,k);
            k=next_key(p,&i);
        }
        if (k!=K_VARIATION) issue(p,i,lit("Expected VARIATION in PEX SENSITIVITY"));
        do {
            add(p->d,args,variation(p,i));
            k=next_key(p,&i);
        } while (k==K_VARIATION);
    }
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
    p->window=outer;
}

static void shape(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.argument_shape",lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_pex_sensitivity(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *fields=svrf_field(svrf_at(args,i),"arguments");
        Str parameter=lit("");
        for (size_t j=0;j<svrf_count(fields);j++) {
            const V *item=svrf_at(fields,j),*value=item;
            if (is_node(item,N_GeometryOption)) {
                Str field_kind=svrf_text(svrf_field(item,"kind"));
                value=svrf_at(svrf_field(item,"arguments"),0);
                if (equals(field_kind,"TYPE")) {
                    parameter=svrf_text(svrf_field(value,"kind"));
                } else if (equals(field_kind,"MASK")) {
                    if (!equals(parameter,"MASK_OFFSET_X") && !equals(parameter,"MASK_OFFSET_Y"))
                        shape(d,item,"MASK requires a mask offset parameter");
                    double mask;
                    if (!known_scalar(d,(V *)value,&mask) || mask<1 ||
                        !integral_literal(d,(V *)value))
                        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer mask ID"),
                                   SVRF_ERROR,svrf_value_span(value));
                } else if (equals(field_kind,"DELTA") && equals(parameter,"ILD")) {
                    shape(d,item,"ILD does not accept DELTA");
                }
            }
            if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty sensitivity name"),
                           SVRF_ERROR,svrf_value_span(value));
        }
    }
}
