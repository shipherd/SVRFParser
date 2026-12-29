#include "measurement_fields.h"

static const char op_name[]="DFM CREATE LAYER POLYGONS";
static const char *const keys[]={"NODAL","ORDERED","NET","CELL",NULL};

static V *positive_integer(Parser *p,size_t *count) {
    Parser view;
    size_t i=field_peek(p,&view);
    Str digits=i<view.limit && view.t[i].tag==T_NUM ? layer_digits(raw(&view,i)) : lit("");
    if (!digits.size || (digits.size==1 && digits.data[0]<(count ? '3' : '1')) || field_definition(&view,i))
        measure_issue(p,lit(count ? "Expected a vertex count of at least 3" : "NET requires a positive integer"),i);
    if (count) {
        *count=0;
        for (size_t j=0;j<digits.size;j++) {
            size_t digit=(size_t)(digits.data[j]-'0');
            if (*count>(SIZE_MAX-digit)/10) measure_issue(p,lit("Polygon vertex count is too large"),i);
            *count=*count*10+digit;
        }
    }
    claim_token(p,&view,i); p->i=i+1;
    return measure_item(p,N_NumberLiteral,"value",numv(p->d,digits),i);
}

static V *cell_name(Parser *p) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) || measure_key(&view,i,keys) ||
        field_definition(&view,i) || (i!=p->i && field_starts_statement(&view,i)))
        measure_issue(p,lit("CELL requires a cell name"),i);
    claim_token(p,&view,name_end(&view,i)-1); p->i=i;
    Str id=name(p,1);
    if (!id.size) measure_issue(p,lit("CELL requires a cell name"),i);
    return measure_item(p,N_StringLiteral,"value",strv(p->d,id),i);
}

static svrf_visit check_coordinate(void *ctx,const V *v) {
    if (is_node(v,N_ConstrainedExpr) || dimensional_implicit(v)) {
        *(int *)ctx=1;
        return SVRF_STOP;
    }
    return SVRF_VISIT_CHILDREN;
}

static V *coordinate(Parser *p) {
    Parser view; size_t i=field_peek(p,&view);
    if (at(&view,i,"-")) measure_issue(p,lit("Parenthesize negative polygon coordinates"),i);
    V *value=measure_arg(p,keys,SCALAR,50,MEASURE_NUMERIC,op_name,"a coordinate");
    if (!is_node(value,N_NumberLiteral)) {
        int invalid=0;
        svrf_status status=svrf_walk(value,check_coordinate,&invalid);
        if (status!=SVRF_OK) longjmp(p->d->failure,status);
        if (invalid) measure_issue(p,lit("Expected a numeric polygon coordinate"),i);
    }
    return value;
}

static V *polygon(Parser *p,int nodal) {
    Doc *d=p->d; Parser view;
    size_t start=field_peek(p,&view),count;
    V *args=list(d);
    add(d,args,positive_integer(p,&count));
    for (size_t j=0;j<count;j++) {
        add(d,args,coordinate(p));
        add(d,args,coordinate(p));
    }
    if (field_take(p,"NET")) {
        size_t i=p->i-1;
        if (!nodal) measure_issue(p,lit("NET requires NODAL"),i);
        V *values=list(d); add(d,values,positive_integer(p,NULL));
        add(d,args,measure_option(p,"NET",values,i));
    } else if (nodal) measure_issue(p,lit("NODAL requires NET on each polygon"),SIZE_MAX);
    if (field_take(p,"CELL")) {
        size_t i=p->i-1;
        V *values=list(d); add(d,values,cell_name(p));
        add(d,args,measure_option(p,"CELL",values,i));
    }
    V *row=measure_item(p,N_TransitionClause,"kind",NULL,start);
    field(row,"arguments",args);
    return row;
}

/* Keep malformed rows together, but fence an unterminated list at the next statement. */
static size_t list_end(Parser *p,size_t start) {
    size_t close=closing_bracket(p,start);
    for (size_t i=start+1;i<p->limit;i++) {
        if (i==close) return i+1;
        if (p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"{") || at(p,i,"}")) return i;
        if (close>=p->limit) {
            if (field_definition(p,i)) return i;
            if (p->t[i-1].tag==T_NL) {
                size_t j=p->t[i].tag==T_NUM ? i+1 : i;
                if (at(p,j,"NET") && (j=nonl(p,j+1))<p->limit && p->t[j].tag==T_NUM) continue;
                if (field_starts_statement(p,i) || infix_line(p,i)) return i;
            }
        }
    }
    return p->limit;
}

static V *polygon_list(Parser *p,int nodal) {
    size_t start=p->i-1;
    Handler h,*parent=p->handler;
    if (parent) {
        p->handler=&h;
        if (setjmp(h.jump)) {
            p->handler=parent;
            p->window.claimed=p->recovery_stop=list_end(p,start);
            /* Scalar parsing may have taken the next line's infix operands. */
            if (p->i>p->recovery_stop) p->i=p->recovery_stop;
            longjmp(parent->jump,1);
        }
    }
    V *rows=list(p->d);
    do { add(p->d,rows,polygon(p,nodal)); } while (!field_take(p,"]"));
    p->handler=parent;
    return measure_item(p,N_BracketExpr,"items",rows,start);
}

void dfm_polygons(Parser *p,V *op) {
    Doc *d=p->d; V *ms=get(op,"modifiers");
    int nodal=0;
    for (int k=0;k<2;k++) {
        measure_next_infix(p,op_name,"[");
        if (field_take(p,keys[k])) {
            if (!k) nodal=1;
            add(d,ms,measure_option(p,keys[k],list(d),p->i-1));
        }
    }
    measure_next_infix(p,op_name,"[");
    measure_require(p,"[",op_name);
    add(d,ms,polygon_list(p,nodal));
    if (has(p,p->i,F_COMPARISON_SYMBOLS|F_ARITHMETIC_BP))
        measure_issue(p,lit("Unexpected numeric operator after DFM CREATE LAYER POLYGONS"),p->i);
    if (at(p,p->i,"[")) reject_bracket_field(p,lit("A completed polygon list"));
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}
