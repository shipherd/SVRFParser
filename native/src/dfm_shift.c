#include "measurement_fields.h"

static const char op_name[]="DFM SHIFT";
static const char *const by[]={"BY",NULL};
enum { INPUT, X_OFFSET, Y_OFFSET };

static int reserved(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_STR) return 1;
    int simple=p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::");
    return (simple && has(p,i,F_INFIX_BP)) ||
           (i && p->t[i-1].tag==T_NL && (infix_line(p,i) || (simple && field_starts_statement(p,i))));
}

static void missing(Parser *p,const Parser *view,size_t i,const char *label) {
    Str message=join(p->d,lit("DFM SHIFT requires "),lit(label));
    size_t end=line_end(view,i);
    if (i!=p->i && part(view,i) && !field_definition(view,i) &&
        !field_starts_statement(view,i) && !infix_line(view,i))
        p->window.claimed=end;
    if ((i==p->i || p->window.claimed==end) && infix_line(view,nonl(view,end))) {
        p->recovery_stop=end;
        syntax_at(p,i,message);
    }
    measure_issue(p,message,i);
}

static void check_name(Parser *p,const Parser *view,size_t i,int tail) {
    if (!part(view,i)) return;
    size_t end=i+1;
    while (at(view,end,":") || at(view,end,"::")) {
        size_t next=nonl(view,end+1);
        if (!part(view,next) || (next!=end+1 && (tail || field_definition(view,next)))) {
            claim_token(p,view,end); p->i=end+1;
            measure_issue(p,lit("Expected a name after qualifier in DFM SHIFT"),end);
        }
        if (view->t[next].tag==T_STR && !spelling(view,next).size) {
            claim_token(p,view,next); p->i=next;
            measure_issue(p,lit("Expected a nonempty name in DFM SHIFT"),next);
        }
        end=next+1;
    }
    if (tail && end>i+1 && !field_definition(view,i) && !infix_line(view,i))
        measure_issue(p,lit("Unexpected extra value after DFM SHIFT"),i);
}

static V *split_x(Parser *p,const Parser *view,V *value,size_t end) {
    /* Only split when there is no independent y. Keep all x terms before the sign. */
    size_t j=nonl(view,end),k=p->i;
    int wrapped=at(view,j,"+") || at(view,j,"-");
    if (!wrapped && j<view->limit && !field_definition(view,j) && !field_starts_statement(view,j) &&
        !(has(view,j,F_INFIX_BP) && !at(view,j+1,":") && !at(view,j+1,"::")) &&
        !(j!=end && infix_line(view,j)) && measure_atom_end(view,j)!=SIZE_MAX) return value;
    V *term=value;
    while (is_node(term,N_BinaryOp)) {
        Str op=svrf_text(get(term,"op"));
        V *left=get(term,"left");
        Span span=svrf_node_span(left);
        if ((!equals(op,"+") && !equals(op,"-")) || span.begin.byte!=svrf_node_span(term).begin.byte) break;
        while (k && view->t[k-1].b.byte>span.end.byte) k--;
        size_t sign=nonl(view,k);
        if (wrapped ? sign==j : equals(op,"+") && sign+1<view->limit && span.end.byte<view->t[sign].a.byte &&
            view->t[sign].b.byte==view->t[sign+1].a.byte) {
            p->i=k;
            return left;
        }
        term=left;
    }
    return value;
}

static V *argument(Parser *p,int axis) {
    static const char *const labels[]={"an input layer","an x offset or quoted property","a y offset or quoted property"};
    const char *label=labels[axis];
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    check_name(p,&view,i,0);
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(op_name));
    }
    if (at(&view,i,"(") && measure_atom_end(&view,i)==SIZE_MAX) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Expected ) after DFM SHIFT argument"),i);
    }
    if (axis==INPUT && i!=p->i && !field_definition(&view,i)) {
        /* A wrapped layer followed by BY resembles an independent infix line. */
        size_t end=measure_atom_end(&view,i);
        if (end!=SIZE_MAX && measure_key(&view,nonl(&view,end),by)) {
            claim_token(p,&view,i); p->i=i;
        }
    }
    measure_next_infix(p,op_name,label);
    if (measure_key(&view,i,by)) {
        claim_token(p,&view,i); p->i=i;
        p->window.claimed=line_end(&view,i);
        missing(p,&view,i,label);
    }
    if (i==p->i && part(&view,i) && !field_definition(&view,i)) claim_token(p,&view,i);
    if (axis==INPUT) {
        V *layer=measure_arg(p,by,LAYER,50,0,op_name,label);
        if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size)
            measure_issue(p,lit("Expected a nonempty DFM SHIFT layer name"),i);
        return layer;
    }
    if (i<view.limit && view.t[i].tag==T_STR && !field_definition(&view,i)) {
        Str text=spelling(&view,i);
        claim_token(p,&view,i); p->i=i+1;
        if (!text.size) measure_issue(p,lit("Expected a nonempty DFM SHIFT property name"),i);
        if (at(&view,p->i,":") || at(&view,p->i,"::"))
            measure_issue(p,lit("Expected a single quoted DFM SHIFT property"),p->i);
        return measure_item(p,N_DfmPropertyLabel,"name",strv(p->d,text),i);
    }
    if (at(&view,i,"-")) {
        p->window.claimed=line_end(&view,i);
        measure_issue(p,lit("Negative DFM SHIFT offsets require parentheses"),i);
    }
    size_t end=measure_scalar_end(&view,i,reserved);
    if (end==SIZE_MAX) missing(p,&view,i,label);
    V *value=measure_arg(p,by,SCALAR,35,MEASURE_NUMERIC,op_name,label);
    return axis==X_OFFSET ? split_x(p,&view,value,end) : value;
}

void dfm_shift(Parser *p,V *op) {
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    add(d,get(op,"operands"),argument(p,INPUT));
    Parser view; operation_lookahead(p,&view);
    size_t start=nonl(&view,p->i);
    measure_next_infix(p,op_name,"BY");
    if (!measure_key(&view,start,by)) missing(p,&view,start,"BY");
    claim_token(p,&view,start); p->i=start+1;
    V *args=list(d);
    add(d,args,argument(p,X_OFFSET));
    add(d,args,argument(p,Y_OFFSET));
    add(d,get(op,"modifiers"),measure_option(p,"BY",args,start));
    operation_lookahead(p,&view);
    size_t j=nonl(&view,p->i);
    if (measure_key(&view,j,by) && !measure_next_infix(p,op_name,NULL)) {
        claim_token(p,&view,j); p->i=j;
        p->window.claimed=line_end(&view,j);
        measure_issue(p,lit("Repeated DFM SHIFT BY"),j);
    }
    if (has(&view,p->i,F_COMPARISON_SYMBOLS) || has(&view,p->i,F_ARITHMETIC_BP))
        measure_issue(p,lit("Unexpected operator after DFM SHIFT"),p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(op_name));
    check_name(p,&view,p->i,1);
    measure_no_extra_field(p,op_name);
    measure_resume(p);
}

void validate_dfm_shift(Doc *d,V *op,ScalarLookup lookup,GridLookup layer,void *ctx) {
    V *input=(V *)svrf_at(get(op,"operands"),0);
    GridKind kind=layer(ctx,input);
    double x;
    if (kind==GRID_INVALID)
        diagnostic(d,"semantic.dfm_shift.layer_kind",lit("Invalid original layer number"),SVRF_ERROR,svrf_value_span(input));
    else if (kind==GRID_ORIGINAL && (is_node(input,N_UnaryOp) || is_node(input,N_BinaryOp) || is_node(input,N_FuncCall)))
        checked_finite_scalar(d,input,&x,lookup,ctx);
    const V *args=svrf_field(svrf_at(get(op,"modifiers"),0),"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(args,i);
        if (!is_node(value,N_DfmPropertyLabel)) checked_finite_scalar(d,value,&x,lookup,ctx);
    }
}
