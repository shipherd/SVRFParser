#include "measurement_fields.h"

/* DENSITY and NET AREA RATIO share arithmetic, not their function contracts. */
V *measure_item(Parser *p,Kind kind,const char *key,V *value,size_t start) {
    V *v=node(p->d,kind,range(p,start,p->i)); field(v,key,value); return v;
}
static int precedence(const Parser *v,size_t i) {
    if (at(v,i,"+") || at(v,i,"-") || at(v,i,"||") || at(v,i,"&&")) return 1;
    if (at(v,i,"*") || at(v,i,"/") || at(v,i,"^")) return 2;
    return -1;
}
static V *formula_value(Parser *p,int minimum,unsigned depth) {
    Doc *d=p->d; Parser view; size_t i=field_peek(p,&view); V *left;
    if (depth>128) measure_issue(p,lit("Measurement formula nesting limit exceeded"),i);
    if (i>=view.limit || field_definition(&view,i)) measure_issue(p,lit("Expected a measurement formula value"),i);
    claim_token(p,&view,i); p->i=i;
    if (view.t[i].tag==T_NUM) { p->i++; left=measure_item(p,N_NumberLiteral,"value",numv(d,raw(&view,i)),i); }
    else if (at(&view,i,"$")) {
        p->i++; Str id=name(p,0);
        left=measure_item(p,N_LayerRef,"name",strv(d,join(d,lit("$"),id)),i);
    } else if (view.t[i].tag==T_ID || view.t[i].tag==T_STR) {
        size_t end=name_end(&view,i); claim_token(p,&view,end-1);
        Str id=name(p,0); int quoted=view.t[i].tag==T_STR && end==i+1;
        if (!quoted && field_take(p,"(")) {
            V *args=list(d);
            if (!field_take(p,")")) {
                do { add(d,args,formula_value(p,0,depth+1)); } while (field_take(p,","));
                if (!field_take(p,")")) measure_issue(p,lit("Expected ) in measurement formula"),SIZE_MAX);
            }
            left=measure_item(p,N_FuncCall,"name",strv(d,id),i); field(left,"args",args);
        } else left=measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",strv(d,id),i);
    } else if (at(&view,i,"+") || at(&view,i,"-") || at(&view,i,"!") || at(&view,i,"~")) {
        p->i++; V *operand=formula_value(p,3,depth+1);
        left=measure_item(p,N_UnaryOp,"op",strv(d,raw(&view,i)),i); field(left,"operand",operand);
    } else if (at(&view,i,"(")) {
        p->i++; left=formula_value(p,0,depth+1);
        if (!field_take(p,")")) measure_issue(p,lit("Expected ) in measurement formula"),SIZE_MAX);
        ((Node *)left)->span=range(p,i,p->i);
    } else { measure_issue(p,lit("Expected a measurement formula value"),i); return NULL; }
    for (;;) {
        size_t j=field_peek(p,&view); int bp=precedence(&view,j);
        if (bp<minimum) return left;
        claim_token(p,&view,j); p->i=j+1;
        V *right=formula_value(p,bp+1,depth+1),*v=measure_item(p,N_BinaryOp,"op",strv(d,raw(&view,j)),i);
        field(v,"left",left); field(v,"right",right); left=v;
    }
}

V *measure_value(Parser *p) {
    return formula_value(p,0,0);
}

V *measure_formula(Parser *p,const Parser *view,size_t i,int allow_empty) {
    claim_token(p,view,i); p->i=i+1;
    V *items=list(p->d);
    if (!allow_empty || !field_take(p,"]")) {
        add(p->d,items,measure_value(p));
        if (!field_take(p,"]")) measure_issue(p,lit("Expected ] after measurement formula"),SIZE_MAX);
    }
    return measure_item(p,N_BracketExpr,"items",items,i);
}

int measure_math_arity(Str name) {
    if (equals(name,"MIN") || equals(name,"MAX")) return 2;
    return equals(name,"SQRT") || equals(name,"EXP") || equals(name,"LOG") ||
           equals(name,"SIN") || equals(name,"COS") || equals(name,"TAN");
}
