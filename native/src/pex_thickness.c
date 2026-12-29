#include "internal.h"

typedef struct { Parser *p; size_t end; } Equation;
static size_t boundary(Parser *p,size_t opening) {
    size_t brackets=0,braces=0;
    for (size_t i=opening;i<p->limit;i++) {
        if (p->t[i].tag==T_PP && !at(p,i,"#INCLUDE")) return i;
        if (at(p,i,"[")) brackets++;
        else if (at(p,i,"]") && --brackets==0) return i+1;
        else if (at(p,i,"{")) braces++;
        else if (at(p,i,"}")) { if (!braces) return i; braces--; }
        if (i>opening && p->t[i].tag==T_ID && p->t[i-1].tag==T_NL) {
            size_t j=nonl(p,i+1);
            if ((at(p,j,"{") && !at(p,i,"ELSE") && !at(p,i,"IF") && !at(p,i,"DO") && !at(p,i,"WHILE") && !at(p,i,"FOR") && !at(p,i,"SWITCH")) ||
                ((at(p,i,"LAYER")||at(p,i,"PEX")||at(p,i,"DMACRO")) && j<p->limit && p->t[j].tag==T_ID)) return i;
            if (at(p,j,"=")) {
                size_t rhs=nonl(p,j+1);
                if (rhs<p->limit && p->t[rhs].tag==T_ID && op_start(p,rhs)) {
                    size_t next=nonl(p,rhs+1);
                    if (next<p->limit && (p->t[next].tag==T_ID || p->t[next].tag==T_STR)) return i;
                }
            }
        }
    }
    return p->limit;
}
static void fail(Equation *q,const char *message,size_t i) {
    Parser *p=q->p;
    p->window.ceiling=p->limit; p->window.claimed=q->end; p->recovery_stop=q->end;
    syntax_at(p,i,lit(message));
}
static size_t peek(Equation *q) { return nonl(q->p,q->p->i); }
static int word(Equation *q,size_t i,const char *s) {
    return i<q->end && (q->p->t[i].tag==T_ID || q->p->t[i].tag==T_SYM) && raw_word_is(raw(q->p,i),s);
}
static int consume(Equation *q,const char *s) {
    size_t i=peek(q);
    if (!word(q,i,s)) return 0;
    q->p->i=i+1; return 1;
}
static void need(Equation *q,const char *s) {
    if (!consume(q,s)) {
        q->p->window.ceiling=q->p->limit; q->p->window.claimed=q->end; q->p->recovery_stop=q->end;
        syntax_at(q->p,peek(q),join(q->p->d,lit("Expected "),lit(s)));
    }
}
static V *local(Equation *q) {
    Parser *p=q->p; size_t a=peek(q);
    if (a>=q->end || p->t[a].tag!=T_ID) fail(q,"Expected an equation name",a);
    p->i=a+1;
    V *n=node(p->d,N_EquationName,range(p,a,p->i));
    field(n,"name",strv(p->d,raw(p,a))); return n;
}
static int forbidden(Equation *q,size_t i) {
    return word(q,i,"WHILE")||word(q,i,"DO")||word(q,i,"FOR")||word(q,i,"SWITCH");
}
static int precedence(const Parser *p,size_t i) {
    static const struct { const char *op; int bp; } ops[]={
#include "equation_ops.inc"
    };
    if (p->t[i].tag==T_SYM)
        for (size_t k=0;k<sizeof ops/sizeof *ops;k++) if (at(p,i,ops[k].op)) return ops[k].bp;
    return -1;
}
static V *binary_node(Parser *p,Str op,V *left,V *right,size_t start) {
    V *n=node(p->d,N_BinaryOp,range(p,start,p->i)); field(n,"op",strv(p->d,op));
    field(n,"left",left); field(n,"right",right); return n;
}
static V *expression(Equation *q,int minimum,unsigned depth) {
    Parser *p=q->p; Doc *d=p->d;
    size_t a=peek(q); V *lhs=NULL;
    if (depth>128) fail(q,"Equation nesting limit exceeded",a);
    enter(p);
    if (a>=q->end) fail(q,"Expected an equation value",a);
    if (p->t[a].tag==T_NUM) {
        p->i=a+1; lhs=node(d,N_NumberLiteral,range(p,a,p->i)); field(lhs,"value",numv(d,raw(p,a)));
    } else if (p->t[a].tag==T_ID && !forbidden(q,a) && !word(q,a,"IF") && !word(q,a,"ELSE") && !word(q,a,"PROPERTY")) {
        lhs=local(q);
        Str id=svrf_text(get(lhs,"name"));
        if (consume(q,"::")) {
            do { local(q); } while (consume(q,"::"));
            id=pack(p,a,p->i,0,0,0);
            field(lhs,"name",strv(d,id)); ((Node *)lhs)->span=range(p,a,p->i);
        }
        if (consume(q,"(")) {
            V *call=node(d,N_FuncCall,range(p,a,p->i)),*args=array_field(d,call,"args"); field(call,"name",strv(d,id));
            if (!consume(q,")")) {
                do { add(d,args,expression(q,0,depth+1)); } while (consume(q,","));
                need(q,")");
            }
            ((Node *)call)->span=range(p,a,p->i); lhs=call;
        }
    } else if (consume(q,"(")) { lhs=expression(q,0,depth+1); need(q,")"); }
    else if (word(q,a,"+")||word(q,a,"-")||word(q,a,"!")||word(q,a,"~")||word(q,a,"&")) {
        p->i=a+1; V *arg=expression(q,12,depth+1);
        lhs=node(d,N_UnaryOp,range(p,a,p->i)); field(lhs,"op",strv(d,raw(p,a))); field(lhs,"operand",arg);
    } else fail(q,"Expected an equation value",a);
    for (;;) {
        size_t i=peek(q);
        if (i>=q->end) break;
        if (minimum<=1 && consume(q,"?")) {
            V *yes=expression(q,0,depth+1); need(q,":"); V *no=expression(q,1,depth+1);
            lhs=binary_node(p,lit("?:"),lhs,binary_node(p,lit(":"),yes,no,nonl(p,i+1)),a);
            continue;
        }
        int bp=precedence(p,i);
        if (bp<minimum) break;
        p->i=i+1; V *rhs=expression(q,bp+1,depth+1);
        lhs=binary_node(p,raw(p,i),lhs,rhs,a);
    }
    leave(p); return lhs;
}
static V *statement(Equation *q,unsigned depth);
static V *sequence_eq(Equation *q,const char *close,unsigned depth) {
    V *rows=list(q->p->d);
    while (!consume(q,close)) {
        if (peek(q)>=q->end) need(q,close);
        if (!consume(q,";")) {
            add(q->p->d,rows,statement(q,depth));
            Parser *p=q->p; size_t i=p->i;
            if (i<q->end && p->t[i].tag!=T_NL && !word(q,i,";") && !word(q,i,close) &&
                !(p->t[i].tag==T_ID && (word(q,i,"IF")||word(q,i,"PROPERTY")||word(q,nonl(p,i+1),"="))))
                fail(q,"Expected a separator after thickness equation statement",i);
        }
    }
    return rows;
}
static V *arm(Equation *q,unsigned depth) {
    if (consume(q,"{")) return sequence_eq(q,"}",depth);
    V *rows=list(q->p->d); add(q->p->d,rows,statement(q,depth)); consume(q,";"); return rows;
}
static V *statement(Equation *q,unsigned depth) {
    Parser *p=q->p; Doc *d=p->d;
    size_t a=peek(q); V *v;
    if (depth>128) fail(q,"Equation nesting limit exceeded",a);
    enter(p);
    if (forbidden(q,a)) fail(q,"Unsupported control statement in thickness equation",a);
    if ((at(p,a,"INCLUDE")||at(p,a,"#INCLUDE")) && (!a || p->t[a-1].tag==T_NL) && !at(p,a+1,"=") && !at(p,a+1,"(")) {
        size_t j=a+1;
        while (j<q->end && p->t[j].tag!=T_NL && !at(p,j,"}") && !at(p,j,"]")) {
            if (j>a+1 && p->t[j].a.byte!=p->t[j-1].b.byte) fail(q,"INCLUDE requires one filename",a);
            j++;
        }
        if (j==a+1) fail(q,"INCLUDE requires one filename",a);
        p->i=j; v=node(d,N_Include,range(p,a,j)); field(v,"path",strv(d,pack(p,a+1,j,0,1,0)));
        field(v,"preprocessor",boolv(at(p,a,"#INCLUDE"))); field(v,"embedded",boolv(0));
    } else if (consume(q,"PROPERTY")) {
        v=node(d,N_EquationProperty,range(p,a,p->i)); V *names=array_field(d,v,"names");
        do { add(d,names,local(q)); } while (consume(q,","));
    } else if (consume(q,"IF")) {
        v=node(d,N_IfExpr,range(p,a,p->i)); need(q,"("); field(v,"condition",expression(q,0,0)); need(q,")");
        field(v,"then_body",arm(q,depth+1)); V *elifs=array_field(d,v,"elseifs"); array_field(d,v,"else_body");
        while (consume(q,"ELSE")) {
            if (!consume(q,"IF")) { field(v,"else_body",arm(q,depth+1)); break; }
            need(q,"("); V *cond=expression(q,0,0); need(q,")");
            add(d,elifs,pair(d,cond,arm(q,depth+1)));
        }
    } else if (a<q->end && p->t[a].tag==T_ID && word(q,nonl(p,a+1),"=")) {
        V *target=local(q); need(q,"="); V *val=expression(q,0,0);
        v=node(d,N_EquationAssignment,range(p,a,p->i)); field(v,"target",target); field(v,"value",val);
    } else { v=expression(q,0,0); leave(p); return v; }
    ((Node *)v)->span=range(p,a,p->i); leave(p); return v;
}
static void header_fail(Parser *p,const char *why,size_t i) {
    /* The confirmed header can span more than the first physical line. */
    p->window.ceiling=p->limit; p->window.claimed=p->i;
    field_fail(p,lit(why),i);
}
V *pex_thickness(Parser *p,size_t start) {
    Doc *d=p->d; size_t i=nonl(p,start+1);
    if (!at(p,i,"THICKNESS") || field_definition(p,i) || at(p,i+1,":") || at(p,i+1,"::")) return NULL;
    size_t after_head=i+1; p->i=after_head; i=nonl(p,p->i);
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || field_definition(p,i))
        header_fail(p,"PEX THICKNESS requires an original layer",i);
    p->i=i; Str id=name(p,1); size_t j=nonl(p,p->i);
    if (i!=after_head && p->t[i].tag==T_ID && field_starts_statement(p,i) && !at(p,j,"EQN") && !at(p,j,"NOMINAL")) {
        p->i=after_head; header_fail(p,"PEX THICKNESS requires an original layer",i);
    }
    if ((at(p,i,"EQN")||at(p,i,"NOMINAL")) && !(at(p,j,"EQN")||at(p,j,"NOMINAL")))
        header_fail(p,"PEX THICKNESS requires an original layer",i);
    int quoted=p->t[i].tag==T_STR;
    V *layer=node(d,quoted ? N_StringLiteral : N_LayerRef,range(p,i,p->i));
    field(layer,quoted ? "value" : "name",strv(d,quoted ? id : upper(d,id)));
    V *n=node(d,N_PexThickness,range(p,start,p->i)); field(n,"layer",layer);
    if (field_take(p,"NOMINAL")) {
        i=nonl(p,p->i);
        if (i>=p->limit || (p->t[i].tag!=T_NUM && p->t[i].tag!=T_ID && !at(p,i,"+") && !at(p,i,"-") && !at(p,i,"(") && !at(p,i,"$"))
            || field_definition(p,i) || (p->t[i].tag==T_ID && field_starts_statement(p,i)))
        header_fail(p,"PEX THICKNESS NOMINAL requires a value",i);
        p->i=i; field(n,"kind",strv(d,lit("NOMINAL"))); field(n,"value",expr(p,35,SCALAR)); array_field(d,n,"body");
    } else {
        if (!field_take(p,"EQN")) header_fail(p,"Expected EQN or NOMINAL after the thickness layer",j);
        field(n,"kind",strv(d,lit("EQN"))); i=nonl(p,p->i);
        if (field_take(p,"RONLY")) {
            V *mode=node(d,N_OperationClause,range(p,i,p->i)); field(mode,"text",strv(d,lit("RONLY"))); field(n,"ronly",mode);
        }
        i=nonl(p,p->i);
        if (!field_take(p,"[")) header_fail(p,"PEX THICKNESS EQN requires [",i);
        Equation q={p,boundary(p,i)}; field(n,"body",sequence_eq(&q,"]",0));
    }
    ((Node *)n)->span=range(p,start,p->i); return n;
}
