#include "measurement_fields.h"

static V *leaf(Parser *p,Kind k,const char *key,V *v,size_t start) {
    V *n=node(p->d,k,range(p,start,p->i)); field(n,key,v); return n;
}
static V *binary(Parser *p,Str op,V *left,V *right,size_t start) {
    V *n=leaf(p,N_BinaryOp,"op",strv(p->d,op),start);
    field(n,"left",left); field(n,"right",right); return n;
}
static V *unary(Parser *p,Str op,V *operand,size_t start) {
    if (equals(op,"COPY")) p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    V *n=leaf(p,N_UnaryOp,"op",strv(p->d,op),start); field(n,"operand",operand); return n;
}
static V *stamp(Parser *p,size_t a) {
    static const char *const words[]={"BY","ABUT","ALSO",NULL},*const by[]={"BY",NULL};
    Doc *d=p->d; Parser view; d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    p->i=a+1; measure_resume_before_field(p,1,by);
    V *l=measure_arg(p,words,LAYER,40,MEASURE_KEEP_NEXT,"STAMP","a first layer");
    size_t i=field_peek(p,&view);
    if (measure_key(&view,i,words)!=1) measure_issue(p,lit("STAMP requires BY and a second layer"),i);
    claim_token(p,&view,i); p->i=i+1;
    V *r=measure_arg(p,words,LAYER,40,MEASURE_KEEP_NEXT,"STAMP BY","a second layer");
    V *op=binary(p,lit("STAMP"),l,r,a);
    operation_lookahead(p,&view); i=nonl(&view,p->i);
    int k=measure_key(&view,i,words);
    if (k!=2) {
        if (k) measure_issue(p,lit("Expected ABUT ALSO after STAMP"),i);
        measure_resume(p); return op;
    }
    size_t j=nonl(&view,i+1);
    if (measure_key(&view,j,words)!=3) measure_issue(p,lit("STAMP ABUT requires ALSO"),j);
    claim_token(p,&view,j); p->i=j+1;
    V *wrapped=leaf(p,N_ConstrainedExpr,"expr",op,a);
    array_field(d,wrapped,"constraints");
    add(d,array_field(d,wrapped,"modifiers"),measure_option(p,"ABUT ALSO",list(d),i));
    operation_lookahead(p,&view); j=nonl(&view,p->i);
    if (measure_key(&view,j,words)) measure_issue(p,lit("Unexpected option after STAMP ABUT ALSO"),j);
    measure_resume(p); return wrapped;
}
static void dfm_optimize(Parser *p,V *args,V *mods) {
    static const char *const options[]={"BALANCE","NOWARN","NOPUSH",NULL};
    Parser view;
    size_t i=field_peek(p,&view);
    if (i>=view.limit || view.t[i].tag!=T_STR || field_definition(&view,i))
        measure_issue(p,lit("DFM OPTIMIZE requires a quoted specification name"),i);
    claim_token(p,&view,i); p->i=i+1;
    add(p->d,args,leaf(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i));
    i=field_peek(p,&view);
    if (part(&view,i) && !field_definition(&view,i) && !measure_key(&view,i,options) &&
        !measure_next_infix(p,"DFM OPTIMIZE",NULL) &&
        (view.t[i].tag!=T_ID || at(&view,i+1,":") || at(&view,i+1,"::") ||
         (!field_starts_statement(&view,i) && !has(&view,i,F_INFIX_BP)))) {
        claim_token(p,&view,i); p->i=i;
        add(p->d,args,expr(p,50,LAYER));
    }
    /* BALANCE requires an output layer. */
    int previous=svrf_count(args)==1 ? 1 : 0;
    for (;;) {
        i=field_peek(p,&view);
        int option=measure_key(&view,i,options);
        if (!option) break;
        if (option<=previous) measure_issue(p,lit("Repeated or misplaced DFM OPTIMIZE option"),i);
        previous=option;
        claim_token(p,&view,i); p->i=i+1;
        add(p->d,mods,measure_option(p,options[option-1],list(p->d),i));
    }
    measure_resume(p);
    measure_no_extra_field(p,"DFM OPTIMIZE");
}
static int comparison(Parser *p) { return has(p,p->i,F_COMPARISON_SYMBOLS); }
static V *constraint(Parser *p) {
    size_t a=p->i;
    Str op=spelling(p,p->i++);
    V *n=leaf(p,N_Constraint,"op",strv(p->d,op),a);
    field(n,"value",expr(p,35,SCALAR)); return n;
}
static Str append_word(Parser *p,Str prefix) {
    Str w=spelling(p,p->i++);
    return join(p->d,join(p->d,prefix,lit(" ")),w);
}
static Str dynamic_suffix(Parser *p,Str prefix) {
    Parser look; statement_lookahead(p,&look);
    size_t i=nonl(&look,p->i);
    if (i>=look.limit || look.t[i].tag!=T_ID || field_definition(&look,i) ||
        at(&look,i+1,":") || at(&look,i+1,"::")) return prefix;
    /* An open-ended suffix must not consume a separate check or directive. */
    if (i!=p->i && !(equals(prefix,"DFM") && (at(&look,i,"DP") || at(&look,i,"RET") ||
        at(&look,i,"PROPERTY") || at(&look,i,"RDB"))) && field_starts_statement(&look,i)) return prefix;
    claim_token(p,&look,i);
    p->i=i;
    return append_word(p,prefix);
}
static int endargs(Parser *p) {
    return p->i>=p->limit || at(p,p->i,")") || at(p,p->i,"]") || at(p,p->i,",") ||
           at(p,p->i,"}") || p->t[p->i].tag==T_PP;
}
static void expect_compound_layer(Parser *p,const ExprHead *head) {
    size_t i=nonl(p,p->i);
    /* A required operand can wrap onto a new line. Do not claim a new
       declaration or cross a narrowed expression's enclosing delimiter. */
    if (i==p->limit) {
        Parser view; operation_lookahead(p,&view);
        size_t j=nonl(&view,i);
        int wrapped=j>i && can_expr(&view,j) && (!starts_line(&view,j) || op_start(&view,j));
        int unary=edge_pair_mode(lit(head->name)) && (at(&view,j,"FLATTEN") || at(&view,j,"COPY"));
        if ((wrapped || unary) && !field_definition(&view,j)) {
            claim_token(p,&view,j); i=j;
        }
    }
    if (!can_expr(p,i) || (part(p,i) && (at(p,nonl(p,name_end(p,i)),"=") || rule_brace(p,i)!=SIZE_MAX)))
        syntax_at(p,i,join(p->d,lit("Expected a layer operand in "),lit(head->name)));
    p->i=i;
}
static int take_not_connected(Parser *p,V *out) {
    if (p->i<p->limit && p->t[p->i].tag!=T_NL && !at(p,p->i,"NOT")) return 0;
    Parser look; statement_lookahead(p,&look);
    size_t i=nonl(&look,p->i);
    if (!at(&look,i,"NOT")) return 0;
    size_t j=nonl(&look,i+1),k=nonl(&look,j+1);
    if (!at(&look,j,"CONNECTED") || at(&look,k,":") || at(&look,k,"::") || at(&look,k,"=") || at(&look,k,"{")) return 0;
    claim_token(p,&look,j); p->i=j+1;
    add(p->d,out,strv(p->d,lit("NOT"))); add(p->d,out,strv(p->d,lit("CONNECTED"))); return 1;
}
static int take_measure_all(Parser *p,V *out) {
    static const char *const words[]={"MEASURE","ALL",NULL};
    Parser look;
    size_t i=field_peek(p,&look);
    if (measure_key(&look,i,words)!=1) return 0;
    size_t j=nonl(&look,i+1);
    if (measure_key(&look,j,words)!=2) return 0;
    claim_token(p,&look,j); p->i=j+1;
    add(p->d,out,measure_option(p,"MEASURE ALL",list(p->d),i));
    return 1;
}
enum { MOD_NODAL=1, MOD_DENSITY=2, MOD_MEASURE_ALL=4 };
static void operation_modifiers(Parser *p,V *out,int dfm,int parens,int flags,int ratio,V *cs) {
    Doc *d=p->d;
    for (;;) {
        size_t a;
        if (ratio && ratio_field(p,out,cs,ratio)) continue;
        if (flags & MOD_DENSITY) {
            V *opt=density_take(p,1);
            if (opt) { add(d,out,opt); continue; }
            Parser look; size_t i=field_peek(p,&look);
            if (field_definition(&look,i) || at(&look,i,"CMACRO") || at(&look,i,"FMACRO")) break;
        }
        if ((flags & MOD_NODAL) && take_not_connected(p,out)) continue;
        if ((flags & MOD_MEASURE_ALL) && take_measure_all(p,out)) continue;
        p->i=nonl(p,p->i);
        if (endargs(p)) break;
        a=p->i;
        if (take(p,"BY")) {
            V *w=strv(d,lit("BY"));
            if (can_expr(p,p->i)) w=pair(d,w,expr(p,35,MODIFIER));
            add(d,out,w);
        } else if (compound_modifier_at(p,a)) {
            p->i+=2; add(d,out,strv(d,pack(p,a,p->i,1,0,1)));
        } else if (at(p,a,"ABUT") && (at(p,a+1,"<")||at(p,a+1,">"))) {
            p->i++;
            while (p->i<p->limit && (p->t[p->i].tag==T_NUM || at(p,p->i,"<") || at(p,p->i,">"))) p->i++;
            add(d,out,strv(d,pack(p,a,p->i,0,0,1)));
        } else if (comparison(p)) add(d,out,constraint(p));
        else if (dfm && at(p,a,"[")) add(d,out,expr(p,0,DFM_EXPR));
        else if (parens && take(p,"(")) {
            size_t depth=1;
            while (p->i<p->limit && depth) {
                if (take(p,"(")) depth++; else if (take(p,")")) depth--; else p->i++;
            }
            if (depth) syntax(p,"Expected ')'");
            add(d,out,strv(d,svrf_source(d,range(p,a,p->i))));
        } else add(d,out,scalar(p));
    }
}
static void modifiers(Parser *p,V *out,int dfm,int parens) { operation_modifiers(p,out,dfm,parens,0,0,NULL); }
static V *constrained(Parser *p,V *operand,size_t a) {
    if (is_node(operand,N_UnaryOp) && equals(svrf_text(get(operand,"op")),"ANGLE"))
        return finish_angle(p,a,operand,list(p->d));
    V *n=leaf(p,N_ConstrainedExpr,"expr",operand,a);
    V *cs=array_field(p->d,n,"constraints"),*ms=array_field(p->d,n,"modifiers");
    while (comparison(p)) add(p->d,cs,constraint(p));
    if (has(p,p->i,F_MODIFIER_STARTERS|F_DRC_MODIFIER))
        operation_modifiers(p,ms,0,0,connectivity_dependency(svrf_text(get(operand,"op")))==CD_FILTER ? MOD_NODAL : 0,0,NULL);
    return n;
}
static V *operation(Parser *p,Str op,size_t a) {
    V *n=leaf(p,N_DRCOp,"op",strv(p->d,op),a);
    array_field(p->d,n,"operands"); array_field(p->d,n,"constraints"); array_field(p->d,n,"modifiers");
    return n;
}

int dimensional_implicit(const V *v) {
    while (is_node(v,N_ConstrainedExpr)) v=svrf_field(v,"expr");
    if (is_node(v,N_DRCOp)) return 1;
    if (!is_node(v,N_UnaryOp) && !is_node(v,N_BinaryOp)) return 0;
    Str op=svrf_text(svrf_field(v,"op"));
    return op.size && op.data[0]>='A' && op.data[0]<='Z' && !equals(op,"BY");
}
V *edge_directed_layer(Parser *p,int dimensional) {
    size_t start=p->i++;
    int positive=at(p,start,"[");
    const char *close=positive ? "]" : ")";
    size_t i=nonl(p,p->i);
    if (!can_expr(p,i) || field_definition(p,i)) field_fail(p,lit("Edge selector requires a layer"),i);
    V *layer=expr(p,0,LAYER);
    p->i=nonl(p,p->i);
    if (!take(p,close)) {
        /* An unclosed selector can let a nested BY expression take the next assignment. */
        for (size_t j=i+1;j<p->i;j++) {
            if (p->t[j-1].tag==T_NL && field_definition(p,j)) { p->i=j; break; }
        }
        field_fail(p,lit(positive ? "Expected ] after edge-directed layer" : "Expected ) after edge-directed layer"),p->i);
    }
    if (dimensional && !positive && dimensional_implicit(layer)) {
        ((Node *)layer)->span=range(p,start,p->i);
        return layer;
    }
    V *v=node(p->d,N_EdgeDirectedLayer,range(p,start,p->i));
    field(v,"mode",strv(p->d,lit(positive ? "positive" : "negative"))); field(v,"layer",layer);
    return v;
}
V *filter_name(Parser *p,int wildcard) {
    size_t a=p->i,k=a;
    int pattern=0;
    V *v;
    if (wildcard) {
        while (k<p->limit && (p->t[k].tag==T_ID || p->t[k].tag==T_NUM || at(p,k,"?")) &&
               (k==a || p->t[k-1].b.byte==p->t[k].a.byte)) {
            Str s=raw(p,k++);
            if (memchr(s.data,'?',s.size)) pattern=1;
        }
        if (pattern) {
            p->i=k;
            return leaf(p,N_StringLiteral,"value",strv(p->d,svrf_source(p->d,range(p,a,k))),a);
        }
    }
    if (p->t[a].tag!=T_ID) return expr(p,50,MODIFIER);
    v=strv(p->d,name(p,1));
    return leaf(p,N_LayerRef,"name",v,a);
}
static V *selection(Parser *p,size_t a,V *left,const ExprHead *head,size_t end) {
    Doc *d=p->d;
    V *n,*args;
    int text=head->kind==H_TEXT;
    int cell=!strcmp(head->name,"INSIDE CELL") || !strcmp(head->name,"NOT INSIDE CELL");
    p->i=end;
    n=operation(p,lit(head->name),a); args=get(n,"operands");
    if (cell) { parse_cell_filters(p,n,left,a); return n; }
    if (text) { parse_text_selection(p,n,left); return n; }
    if (left) add(d,args,left);
    else if (can_expr(p,p->i)) add(d,args,expr(p,50,LAYER));
    while (can_expr(p,p->i) && !has(p,p->i,F_CELL_MODIFIER) && !op_start(p,p->i)) add(d,args,filter_name(p,0));
    if (has(p,p->i,F_CELL_MODIFIER)) modifiers(p,get(n,"modifiers"),0,0);
    return n;
}
static void expand_edge_geometry(Parser *p,V *args,V *modifiers) {
    Doc *d=p->d;
    for (;;) {
        Parser view;
        const Parser *look=&view;
        statement_lookahead(p,&view);
        size_t i=nonl(look,look->i),j=nonl(look,i+1);
        int direction=at(look,j,"BY") &&
            (at(look,i,"IN")||at(look,i,"INSIDE")||at(look,i,"OUT")||at(look,i,"OUTSIDE")||at(look,i,"EXTEND"));
        int corner=at(look,i,"CORNER") && at(look,j,"FILL");
        int by=at(look,i,"BY");
        if ((i!=p->i || i>=p->limit) && starts_line(look,i)) break;
        if (!direction && !by && !corner &&
            (svrf_count(args) || !can_expr(look,i) || starts_line(look,i))) break;
        claim_token(p,look,(direction || corner) ? j : i);
        if (direction) {
            add(d,modifiers,strv(d,at(p,i,"IN") ? lit("INSIDE") : at(p,i,"OUT") ? lit("OUTSIDE") : spelling(p,i)));
            i=j;
        }
        if (direction || by) {
            int factor;
            statement_lookahead(p,&view); j=nonl(look,i+1);
            factor=at(look,j,"FACTOR");
            if (factor) {
                claim_token(p,look,j); i=j;
                statement_lookahead(p,&view); j=nonl(look,i+1);
            }
            if (!can_expr(look,j) || (j>i+1 && starts_line(look,j))) {
                p->i=i; syntax(p,"Expected a distance");
            }
            claim_token(p,look,j); p->i=j;
            add(d,modifiers,pair(d,strv(d,lit(factor ? "BY FACTOR" : "BY")),expr(p,35,SCALAR)));
        } else if (corner) { p->i=j+1; add(d,modifiers,strv(d,lit("CORNER FILL"))); }
        else { p->i=i; add(d,args,expr(p,35,LAYER)); }
    }
}
static int named_statement(const Parser *p,size_t i) {
    return field_definition(p,i);
}
static int postfix_copy(const Parser *p,size_t i) {
    size_t j=nonl(p,i+1);
    if (j>=p->limit || p->t[j].tag==T_PP || p->t[j].tag==T_AT) return 1;
    return at(p,j,")") || at(p,j,"]") || at(p,j,"}") || at(p,j,",") || at(p,j,"?") ||
           has(p,j,F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS|F_INFIX_BP) || named_statement(p,j) ||
           (j>i+1 && (starts_line(p,j)||op_start(p,j)));
}
static const char *and_mode(const Parser *p,size_t i,size_t *end) {
    size_t j=i+1;
    const char *name=NULL;
    if (at(p,i,"CONNECTED")) name="CONNECTED";
    else if (at(p,i,"LVSCAREFUL")) name="LVSCAREFUL";
    else if (at(p,i,"NOT") && at(p,j=nonl(p,j),"CONNECTED")) { name="NOT CONNECTED"; j++; }
    if (!name) return NULL;
    size_t k=nonl(p,j);
    if (at(p,k,":")||at(p,k,"::")||at(p,k,"=")||at(p,k,"{")) return NULL;
    *end=j; return name;
}
size_t later_and(const Parser *p,size_t i) {
    Parser look; operation_lookahead(p,&look); p=&look;
    size_t depth=0,end;
    for (;i<p->limit;i++) {
        Tag t=p->t[i].tag;
        if (t==T_PP || t==T_AT) break;
        if (depth) {
            if (at(p,i,"(")||at(p,i,"[")) depth++;
            else if (at(p,i,")")||at(p,i,"]")) depth--;
        } else if (t==T_NL) break;
        else if (t==T_ID) {
            if (named_statement(p,i)) break;
            if (at(p,i,"AND") && !at(p,i+1,":") && !at(p,i+1,"::")) return i;
            if (and_mode(p,i,&end)) { i=end-1; continue; }
            if (has(p,i,F_INFIX_BP)||op_start(p,i)||starts_line(p,i)) break;
        } else if (t==T_SYM) {
            if (at(p,i,"(")||at(p,i,"[")) depth=1;
            else if (!has(p,i,F_COMPARISON_SYMBOLS|F_ARITHMETIC_BP) && !at(p,i,":") && !at(p,i,"::") && !at(p,i,"$")) break;
        }
    }
    return SIZE_MAX;
}
/* A complete list of simple inputs distinguishes a new primary from an infix. */
static int standalone_inputs(const Parser *p,size_t i,int count,int touch) {
    while (count--) {
        if (i>=p->limit || (p->t[i].tag==T_ID && (has(p,i,F_INFIX_BP|PREFIX_FLAGS) ||
            at(p,i,"ENDPOINT") || named_statement(p,i)))) return 0;
        i=measure_atom_end(p,i);
        if (i==SIZE_MAX) return 0;
    }
    if (touch && at(p,i,"ENDPOINT") && (at(p,i+1,"ALSO") || at(p,i+1,"ONLY"))) i+=2;
    return i>=p->n || p->t[i].tag==T_END || p->t[i].tag==T_NL || p->t[i].tag==T_PP ||
           p->t[i].tag==T_AT || (p->t[i].tag==T_SYM && equals(raw(p,i),"}"));
}
static V *geometric_and(Parser *p,V *left,size_t head,size_t start) {
    Doc *d=p->d; Parser look;
    V *first=left,*second=NULL,*extra=NULL,*cs=NULL,*ms=NULL;
    size_t n=left ? 1u : 0u,end;
    size_t before=start,indent=p->t[start].a.column;
    while (before && p->t[before-1].tag==T_NL) before--;
    if (before>=2 && at(p,before-1,"=")) indent=p->t[before-2].a.column;
    for (;;) {
        operation_lookahead(p,&look); size_t i=nonl(&look,p->i);
        if (i==head) { claim_token(p,&look,i); p->i=i+1; continue; }
        const char *mode=and_mode(&look,i,&end);
        if (mode) {
            claim_token(p,&look,end-1); p->i=end;
            if (!ms) ms=list(d);
            add(d,ms,located_str(d,lit(mode),range(p,i,end))); continue;
        }
        if (has(&look,i,F_COMPARISON_SYMBOLS)) {
            size_t j=nonl(&look,i+1);
            if (!can_expr(&look,j)||named_statement(&look,j)||and_mode(&look,j,&end)||j==head)
                syntax_at(p,i,lit("Expected an AND count"));
            claim_token(p,&look,j); p->i=j;
            V *value=expr(p,35,SCALAR),*c=node(d,N_Constraint,range(p,i,p->i));
            field(c,"op",strv(d,spelling(p,i))); field(c,"value",value);
            if (!cs) cs=list(d);
            add(d,cs,c); continue;
        }
        if (!can_expr(&look,i)||named_statement(&look,i)) break;
        if (look.t[i].tag==T_ID && has(&look,i,F_INFIX_BP) && (n||i>head)) {
            if (i==p->i && i==p->limit) claim_token(p,&look,i);
            break;
        }
        if (n && i>head && at(&look,i,"COPY")) {
            int bare=start==head && !ms && is_node(first,N_LayerRef) &&
                     (!start || p->t[start-1].tag==T_NL || at(p,start-1,"{"));
            if ((n>=2 || cs || bare) && standalone_inputs(&look,i+1,1,0)) break;
        }
        if (i!=p->i) {
            int pending=left && n==1 && !cs;
            /* The statement window already distinguishes a grouped RHS
               from a new check. Do not claim past it after an infix AND. */
            if (pending && p->i==head+1) {
                if (i>=p->limit) break;
            } else if (starts_line(&look,i)||op_start(&look,i)) break;
            if (i>head && n && !pending) {
                if (n>=2) break;
                int grouped=at(&look,i,"(");
                size_t after=grouped ? measure_atom_end(&look,i) : nonl(&look,name_end(&look,i));
                int option=(grouped || part(&look,i)) && after!=SIZE_MAX && and_mode(&look,after,&end);
                if (!option && after!=SIZE_MAX && (grouped || part(&look,i)) &&
                    (has(&look,after,F_INFIX_BP|PREFIX_FLAGS) || at(&look,after,"NOT") || at(&look,after,"NET"))) break;
                if (!ms && !option && look.t[i].a.column<=indent) break;
            }
        }
        claim_token(p,&look,i); p->i=i;
        V *arg=expr(p,left && i>head ? 20 : 50,LAYER);
        if (!n) first=arg; else if (n==1) second=arg;
        else { if (!extra) extra=list(d); add(d,extra,arg); }
        n++;
    }
    if (ms||cs) {
        V *v=operation(p,lit("AND"),start),*args=get(v,"operands");
        if (first) add(d,args,first);
        if (second) add(d,args,second);
        for (size_t i=0;i<svrf_count(extra);i++) add(d,args,(V *)svrf_at(extra,i));
        if (ms) field(v,"modifiers",ms);
        if (cs) field(v,"constraints",cs);
        return v;
    }
    if (!first) return leaf(p,N_LayerRef,"name",strv(d,lit("AND")),start);
    if (!second) return unary(p,lit("AND"),first,start);
    V *v=binary(p,lit("AND"),first,second,start);
    for (size_t i=0;i<svrf_count(extra);i++) {
        /* Bound the intermediate pair before it becomes the next left child. */
        svrf_position arg_end=svrf_node_span(second).end;
        ((Node *)v)->span.end=arg_end.byte>p->t[head].b.byte ? arg_end : p->t[head].b;
        second=(V *)svrf_at(extra,i);
        v=binary(p,lit("AND"),v,second,start);
    }
    return v;
}
static size_t ternary_colon(const Parser *p,size_t i,int *compact_only,int property);
static V *net_selection(Parser *p,size_t start,V *left,const ExprHead *head,size_t end) {
    Doc *d=p->d;
    Parser view;
    p->i=end;
    V *n=operation(p,lit(head->name),start),*args=get(n,"operands");
    if (!left) {
        statement_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (!can_expr(&view,i) || named_statement(&view,i) || (i!=p->i && starts_line(&view,i))) return n;
        claim_token(p,&view,i); p->i=i;
        left=expr(p,50,LAYER);
    }
    add(d,args,left);
    for (;;) {
        Str value;
        statement_lookahead(p,&view);
        size_t i=nonl(&view,p->i),k=i+1;
        if ((!part(&view,i) && !at(&view,i,"?")) || starts_line(&view,i)) break;
        if (view.t[i].tag==T_ID && (has(&view,i,F_INFIX_BP) || at(&view,i,"NET") || at(&view,i,"NOT") || op_start(&view,i))) break;
        if (i!=p->i && part(&view,i)) {
            size_t tail=name_end(&view,i);
            if (has(&view,tail,F_INFIX_BP|PREFIX_FLAGS) || at(&view,tail,"NOT") || at(&view,tail,"NET")) break;
        }
        if (view.t[i].tag==T_STR) value=spelling(&view,i);
        else {
            while (k<view.limit && view.t[k-1].b.byte==view.t[k].a.byte &&
                   (view.t[k].tag==T_ID || view.t[k].tag==T_NUM || at(&view,k,"?"))) k++;
            if (at(&view,i,"?") && k==i+1 && svrf_count(args)>1) {
                int compact=0;
                Parser arm=view;
                if (i>=p->limit) arm.limit=unit_end(&view,i,p->window.mode,1);
                else arm.limit=p->limit;
                if (ternary_colon(&arm,k,&compact,0)!=SIZE_MAX) break;
            }
            value=svrf_source(d,range(&view,i,k));
        }
        claim_token(p,&view,k-1); p->i=k;
        add(d,args,leaf(p,N_StringLiteral,"value",strv(d,value),i));
    }
    ((Node *)n)->span=range(p,start,p->i);
    return n;
}
static void clause_error(Parser *p,size_t i,const ScalarGrammar *g,Str label) {
    Str message=join(p->d,lit("Expected "),label);
    syntax_at(p,i,join(p->d,join(p->d,message,lit(" in ")),lit(g->name)));
}
static V *clause_argument(Parser *p,const ScalarGrammar *g,const char *key) {
    Context ctx=key ? SCALAR : LAYER;
    Parser look;
    statement_lookahead(p,&look);
    size_t i=nonl(&look,p->i);
    if (!can_expr(&look,i) || (ctx==SCALAR && look.t[i].tag==T_STR) || named_statement(&look,i) ||
        (i!=p->i && starts_line(&look,i)))
        clause_error(p,i,g,key ? join(p->d,lit("a value for "),lit(key)) : lit("layer"));
    claim_token(p,&look,i); p->i=i;
    return expr(p,ctx==SCALAR ? 35 : 50,ctx);
}
static void ordered_scalars(Parser *p,const ScalarGrammar *g,V *args,V *ms) {
    for (size_t j=0;j<g->layers;j++) add(p->d,args,clause_argument(p,g,NULL));
    for (size_t j=0;j<g->count;) {
        const ScalarClause *clause=g->clauses+j;
        Parser look;
        statement_lookahead(p,&look);
        size_t i=nonl(&look,p->i);
        if (!at(&look,i,clause->key) || named_statement(&look,i)) {
            if (clause->skip) { j+=clause->skip; continue; }
            clause_error(p,i,g,lit(clause->key));
        }
        claim_token(p,&look,i); p->i=i+1;
        add(p->d,ms,pair(p->d,strv(p->d,lit(clause->key)),clause_argument(p,g,clause->key)));
        j++;
    }
}
static size_t lefdef_recovery_end(Parser *look,size_t i) {
    while (i<look->limit) {
        if (at(look,i,"+") || at(look,i,"-")) {
            i=nonl(look,i+1);
            continue;
        }
        if (!part(look,i) || field_definition(look,i)) break;
        look->i=i;
        if (next_layer_infix(look) || (look->t[i].tag==T_ID && field_starts_statement(look,i))) break;
        i=nonl(look,name_end(look,i));
    }
    return i;
}

/* Called only for the generic DFM LEFDEF fallback, after the second word. */
static void reject_lefdef_head(Parser *p,size_t index) {
    Parser look;
    operation_lookahead(p,&look);
    size_t i=nonl(&look,index);
    if (i>=look.limit || (look.t[i].tag!=T_ID && look.t[i].tag!=T_STR)) return;
    size_t j=nonl(&look,i+1),site=i;
    if (at(&look,i,"WARNING")) {
        if (at(&look,j,"LIMIT")) {
            if (!at(&look,j+1,":") && !at(&look,j+1,"::")) return;
            site=j+1;
        } else if (j<look.limit && look.t[j].tag!=T_END) site=j;
    } else {
        Str first=spelling(&look,i);
        int bad_limit=at(&look,j,"LIMIT") && (raw_word_is(first,"WARNINGS") ||
                      raw_word_is(first,"ERROR") || raw_word_is(first,"WARNING"));
        int reversed=at(&look,j,"WARNING") && raw_word_is(first,"LIMIT");
        if (!bad_limit && !reversed) return;
    }
    size_t end=lefdef_recovery_end(&look,i);
    if (end==i) return;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,site,lit("Expected DFM LEFDEF WARNING LIMIT"));
}
static V *generic(Parser *p,size_t a,V *left) {
    Doc *d=p->d;
    const OperationSpec *spec;
    Str op=spelling(p,a);
    const char *strategy="default";
    V *n,*args,*cs,*ms;
    uint64_t starters=F_MODIFIER_STARTERS;
    int dfm=0,parens=0;
    if (at(p,a,"DFM")) {
        Parser look; size_t last;
        statement_lookahead(p,&look);
        size_t second=nonl(&look,a+1);
        if (at(&look,second,"LEFDEF")) reject_lefdef_head(p,second+1);
        if (at(&look,second,"CAF") && !field_definition(&look,second) &&
            !at(&look,second+1,":") && !at(&look,second+1,"::")) {
            claim_token(p,&look,second);
            p->i=second+1;
            n=operation(p,lit("DFM CAF"),a);
            dfm_caf(p,n);
            return n;
        }
        if (look.limit>p->limit && second<look.limit && nonl(&look,second+1)<look.limit) {
            const OperationSpec *candidate=operation_at(&look,a,&last);
            if (candidate && candidate->words[2] && last>p->limit &&
                (candidate->parse || !strcmp(candidate->strategy,"dfm_select") || !strcmp(candidate->strategy,"dfm_property_variant") ||
                !strcmp(candidate->strategy,"via_redundancy") || !strcmp(candidate->strategy,"array_region") ||
                !strcmp(candidate->strategy,"dfm_edge_geometry")) &&
                !field_definition(&look,last-1) && !at(&look,last,":") && !at(&look,last,"::"))
                claim_token(p,&look,last-1);
        }
        int variant=take_voltage_head(p,a,&op);
        if (variant) {
            n=operation(p,op,a);
            if (left) add(d,get(n,"operands"),left);
            parse_voltage(p,n,variant); return n;
        }
        if (a+1>=p->limit || p->t[a+1].tag==T_NL) {
            Parser view;
            operation_lookahead(p,&view);
            size_t word=nonl(&view,a+1);
            if (word>=p->limit && word<view.limit && !field_definition(&view,word) &&
                !at(&view,word+1,":") && !at(&view,word+1,"::")) {
                const OperationSpec *next=operation_at(&view,a,&last);
                if (next && last==word+1) claim_token(p,&view,word);
            }
        }
    }
    spec=operation_at(p,a,&p->i);
    if (spec) { op=lit(spec->name); strategy=spec->strategy; }
    else if (equals(op,"INTERNAL")) op=lit("INT");
    else if (equals(op,"EXTERNAL")) op=lit("EXT");
    else if (equals(op,"ENCLOSURE")) op=lit("ENC");
    int shift=equals(op,"DFM SHIFT") || equals(op,"DFM SHIFT EDGE");
    if (shift || !strcmp(strategy,"dfm_or") || !strcmp(strategy,"dfm_or_edge")) {
        Parser view; operation_lookahead(p,&view);
        size_t i=nonl(&view,nonl(&view,a+1)+1);
        if (!at(&view,i,"EDGE") || field_definition(&view,i) || at(&view,i+1,":") || at(&view,i+1,"::")) {
            /* EDGE::name is a qualified input, not the longer command. */
            p->i=nonl(&view,a+1)+1;
            n=operation(p,lit(shift ? "DFM SHIFT" : "DFM OR"),a);
            if (shift) dfm_shift(p,n);
            else dfm_or(p,n);
            return n;
        }
        if (i>=p->limit) {
            claim_token(p,&view,i);
            spec=operation_at(p,a,&p->i);
            op=lit(spec->name); strategy=spec->strategy;
        }
    }
    if (!strcmp(strategy,"offgrid")) {
        Parser view; operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (at(&view,i,"DIRECTIONAL") && !at(&view,i+1,":") && !at(&view,i+1,"::") && !field_definition(&view,i)) {
            claim_token(p,&view,i); p->i=i+1;
            n=operation(p,lit("OFFGRID DIRECTIONAL"),a); directional_grid(p,n); return n;
        } else {
            n=operation(p,op,a); offgrid(p,n); return n;
        }
    }
    if (equals(op,"DFM")||equals(op,"RET")) {
        op=dynamic_suffix(p,op);
        if (equals(op,"DFM PROPERTY")) {
            dfm=1; starters|=F_DFM_PROPERTY_MODIFIERS;
        } else if (equals(op,"DFM DP")||equals(op,"DFM RET")) {
            parens=equals(op,"DFM DP"); if (!parens) starters|=F_RET_OPTION_STARTERS;
            op=dynamic_suffix(p,op);
        } else if (equals(op,"DFM RDB")) { strategy="dfm_rdb"; parens=1; }
        else if (at(p,a,"RET")) starters|=F_RET_OPTION_STARTERS;
    }
    {
        size_t end=a; const ManualCommand *m=manual_at(p,a,&end);
        if (m && m->route==M_OPERATION && end>=p->i && strcmp(strategy,"via_redundancy")) {
            op=lit(m->name); p->i=end;
            if (!strncmp(m->name,"DFM PROPERTY ",13)) { dfm=1; starters|=F_DFM_PROPERTY_MODIFIERS; }
            if (!strncmp(m->name,"DFM RDB ",8)) { strategy="dfm_rdb"; parens=1; }
        }
    }
    PropertyMode pm=property_mode(op);
    if (pm>PROP_BASE) {
        Parser look;
        statement_lookahead(p,&look);
        size_t tail=p->i-1;
        if (at(&look,p->i,":") || at(&look,p->i,"::") || field_definition(&look,tail)) {
            /* The variant word can start an input name or the next definition. */
            op=lit("DFM PROPERTY"); pm=PROP_BASE; p->i=nonl(&look,a+1)+1;
        }
    }
    if (!strcmp(strategy,"directional_size")) return directional_size(p,a,a,left);
    if (!strcmp(strategy,"stamp")) return stamp(p,a);
    if (!strcmp(strategy,"extents")) return extents_op(p,a,a,left);
    if (!strcmp(strategy,"neighbor") && neighbor_primary(p,a,0)==a) {
        p->i=a; return neighbor_op(p,a,a,left);
    }
    if (!strcmp(strategy,"width_selection") && width_primary(p,a,0)==a) {
        p->i=a; return width_selection(p,a,a,left);
    }
    if (!strcmp(strategy,"pattern_match")) return pattern_match(p,a);
    if (!strcmp(strategy,"pattern_import")) return pattern_import(p,a);
    if (equals(op,"DFM RDB")) return rdb_parse(p,a);
    if (equals(op,"DFM RDB ASCII")) return rdb_ascii(p,a);
    if (equals(op,"DFM RDB DEF")) return rdb_def(p,a);
    n=operation(p,op,a); args=get(n,"operands"); cs=get(n,"constraints"); ms=get(n,"modifiers");
    if (drawn_check(op)) return n;
    if (pm==PROP_SINGLETON || pm==PROP_NET)
        d->semantic_features|=NEED_VIRTUAL_PROPERTY_LAYER;
    if (left) add(d,args,left);
    if (equals(op,"DENSITY CONVOLVE")) { density_convolve(p,n); return n; }
    if (pm) { dfm_property(p,n,pm); return n; }
    if (equals(op,"DFM SPACE")) { dfm_space(p,n); return n; }
    if (spec && spec->parse) { spec->parse(p,n); return n; }
    if (equals(op,"DFM FILL")) { dfm_fill(p,n); return n; }
    if (!strcmp(strategy,"rectangle_fill")) { rectangle_fill(p,n); return n; }
    if (!strcmp(strategy,"rectangle_enclosure")) { rectangle_enclosure(p,n); return n; }
    if (!strcmp(strategy,"positive_scalar_clauses")) {
        const ScalarGrammar *g=scalar_grammar(op);
        if (!g) syntax(p,"Missing scalar clause grammar");
        ordered_scalars(p,g,args,ms);
        return n;
    }
    if (!strcmp(strategy,"directional_geometry")) {
        expand_edge_geometry(p,args,ms);
        return n;
    }
    if (!strcmp(strategy,"convex_edge")) { convex_edge(p,n); return n; }
    if (!strcmp(strategy,"dfm_align")) { dfm_align(p,n); return n; }
    if (!strcmp(strategy,"dfm_select")) { dfm_select(p,n); return n; }
    if (!strcmp(strategy,"dfm_histogram")) { dfm_histogram(p,n); return n; }
    if (!strcmp(strategy,"pattern_measure")) { pattern_measure(p,n); return n; }
    if (!strcmp(strategy,"dfm_copy")) { dfm_copy(p,n); return n; }
    if (!strcmp(strategy,"via_redundancy")) { via_redundancy(p,n); return n; }
    if (!strcmp(strategy,"array_region")) { array_region(p,n); return n; }
    if (!strcmp(strategy,"pathchk")) { path_check(p,n); return n; }
    if (!strcmp(strategy,"critical_area")) { critical_area(p,n); return n; }
    if (!strcmp(strategy,"dfm_analyze")) { dfm_analyze(p,n); return n; }
    if (!strcmp(strategy,"dfm_pitch")) { dfm_pitch(p,n); return n; }
    if (!strcmp(strategy,"dfm_wrap")) { dfm_wrap(p,n); return n; }
    if (!strcmp(strategy,"dfm_size")) { dfm_size(p,n); return n; }
    if (!strcmp(strategy,"dfm_edge_geometry")) { dfm_edge_geometry(p,n); return n; }
    if (!strcmp(strategy,"dfm_transition")) { dfm_transition(p,n); return n; }
    if (!strcmp(strategy,"dfm_read")) { dfm_read(p,n); return n; }
    if (!strcmp(strategy,"dfm_text")) { dfm_text(p,n); return n; }
    if (!strcmp(strategy,"cog")) { cog_geometry(p,n); return n; }
    if (!strcmp(strategy,"transform")) { transform_geometry(p,n); return n; }
    if (!strcmp(strategy,"layout_extent")) { layout_extent(p,n); return n; }
    if (!strcmp(strategy,"size")) { size_geometry(p,n); return n; }
    if (!strcmp(strategy,"rectangle")) { rectangle_geometry(p,n); return n; }
    if (!strcmp(strategy,"dfm_grow")) { dfm_grow(p,n); return n; }
    if (!strcmp(strategy,"measurement_table")) { measurement_table(p,n,equals(op,"TDDRC")); return n; }
    if (!strcmp(strategy,"ornet")) {
        add(d,args,expr(p,50,LAYER)); p->i=nonl(p,p->i);
        add(d,args,expr(p,50,LAYER));
        if (take(p,"BY")) {
            if (!at(p,p->i,"NET") && !at(p,p->i,"SHAPE")) syntax(p,"ORNET BY requires NET or SHAPE");
            add(d,ms,strv(d,append_word(p,lit("BY"))));
        }
        return n;
    }
    if (!strcmp(strategy,"dfm_mat")) {
        add(d,args,expr(p,50,LAYER)); return n;
    }
    if (equals(op,"DFM OPTIMIZE")) { dfm_optimize(p,args,ms); return n; }
    if (!strcmp(strategy,"device_layer")) {
        parse_device_layer(p,ms);
        return n;
    }
    if (!strcmp(strategy,"dfm_rdb")) {
        modifiers(p,ms,0,parens); return n;
    }
    int nodal=connectivity_dependency(op)==CD_FILTER;
    int density=equals(op,"DENSITY");
    int dimensional=dimensional_op(op),ratio=ratio_variant(op);
    int external=equals(op,"EXT");
    int topology=equals(op,"CUT") || equals(op,"TOUCH") || equals(op,"INSIDE") || equals(op,"OUTSIDE") ||
                 equals(op,"ENCLOSE") || equals(op,"INTERACT") || equals(op,"NOT INTERACT");
    while (1) {
        int allow_measure_all=external && svrf_count(args)==2 && svrf_count(cs);
        if (allow_measure_all && take_measure_all(p,ms)) continue;
        if (ratio && at(p,p->i,"DRC")) {
            size_t end;
            const ManualCommand *m=manual_at(p,p->i,&end);
            if (m && !strcmp(m->name,"DRC NAR RDB")) break;
        }
        if (ratio && ratio_field(p,ms,cs,ratio)) continue;
        if (ratio==1 && !svrf_count(ms) && !svrf_count(cs) && ratio_input(p,args)) continue;
        if (density) {
            V *opt=density_take(p,svrf_count(args) || svrf_count(cs));
            if (opt) {
                add(d,ms,opt);
                if (is_node(opt,N_BracketExpr)) continue;
                operation_modifiers(p,ms,0,0,MOD_DENSITY,0,NULL); break;
            }
            Parser look; size_t i=field_peek(p,&look);
            if (p->t[p->i].tag==T_NL && field_definition(&look,i)) break;
        }
        if (nodal && (svrf_count(cs) || svrf_count(ms)) && take_not_connected(p,ms)) continue;
        if (dimensional && !svrf_count(ms) && p->i<p->window.ceiling && p->t[p->i].tag==T_NL) {
            Parser look; size_t i=field_peek(p,&look);
            if (svrf_count(cs) && svrf_count(args)<2 && infix_line(&look,i)) break;
            if ((svrf_count(args) && has(&look,i,F_COMPARISON_SYMBOLS)) ||
                (svrf_count(args)<2 && can_expr(&look,i) && !field_starts_statement(&look,i))) {
                claim_token(p,&look,i); p->i=i;
            }
        }
        if (topology && svrf_count(args)<2) {
            Parser look; statement_lookahead(p,&look);
            size_t i=nonl(&look,p->i);
            if (can_expr(&look,i) && !starts_line(&look,i)) claim_token(p,&look,i);
        }
        p->i=nonl(p,p->i);
        if (equals(op,"NET AREA") && svrf_count(cs)) {
            measure_resume(p);
            if (has(p,p->i,F_INFIX_BP)) break;
        }
        if (endargs(p)) break;
        if (at(p,p->i,"OUTPUT") && equals(op,"DFM FILL WRAP") && svrf_count(args) &&
                 p->i+1<p->limit && p->t[p->i+1].tag==T_STR) {
            add(d,ms,strv(d,spelling(p,p->i++)));
            while (p->i<p->limit && p->t[p->i].tag==T_STR) add(d,ms,scalar(p));
            break;
        }
        else if (comparison(p)) {
            V *bound=constraint(p);
            if (dimensional) ((Node *)bound)->span.end=svrf_node_span(get(bound,"value")).end;
            add(d,cs,bound);
        }
        else if (dimensional && !svrf_count(ms) && svrf_count(args)<2 &&
                 (at(p,p->i,"[") || at(p,p->i,"("))) add(d,args,edge_directed_layer(p,1));
        else if (parens && at(p,p->i,"(")) {
            size_t begin=p->i++,depth=1;
            while (p->i<p->limit && depth) {
                if (take(p,"(")) depth++; else if (take(p,")")) depth--; else p->i++;
            }
            if (depth) syntax(p,"Expected ')'");
            add(d,args,operation_clause(p,begin,p->i));
        }
        else if (has(p,p->i,starters) ||
                 (equals(op,"NET AREA RATIO") && at(p,p->i,"ACCUMULATE")) ||
                 (starters&F_RET_OPTION_STARTERS && at(p,p->i,"EMULATION"))) {
            if (dimensional && at(p,p->i,"LAYER") && svrf_count(args)<(equals(op,"ENC") ? 2u : 1u)) {
                Parser look; statement_lookahead(p,&look);
                if (has(&look,nonl(&look,p->i+1),F_COMPARISON_SYMBOLS))
                    measure_issue(p,lit("Quote LAYER when using it as a layer name"),p->i);
            }
            /* Metrics, unlike angle or projection filters, do not own bounds. */
            if (dimensional && !svrf_count(cs) && (at(p,p->i,"OPPOSITE") || at(p,p->i,"SQUARE"))) {
                Parser look; statement_lookahead(p,&look);
                size_t i=nonl(&look,p->i+1);
                if (has(&look,i,F_COMPARISON_SYMBOLS)) {
                    add(d,ms,scalar(p));
                    claim_token(p,&look,i); p->i=i;
                    continue;
                }
            }
            int flags=(nodal ? MOD_NODAL : 0) | (density ? MOD_DENSITY : 0);
            if (allow_measure_all) flags|=MOD_MEASURE_ALL;
            operation_modifiers(p,ms,dfm,parens,flags,ratio,cs); break;
        }
        else if (dfm && at(p,p->i,"[")) add(d,ms,expr(p,0,DFM_EXPR));
        else if (can_expr(p,p->i)) add(d,args,expr(p,35,LAYER));
        else break;
    }
    return n;
}
static void incomplete_bracket(Parser *p,size_t start,size_t delimiter) {
    /* The statement window may include the next operation after a mismatched
       parenthesis. Keep a trailing constraint only on the damaged row. */
    size_t i=start;
    while (i<p->limit && p->t[i].tag!=T_PP && p->t[i].tag!=T_AT && !at(p,i,"{") && !at(p,i,"}")) {
        if (p->t[i].tag==T_NL) {
            if (delimiter!=SIZE_MAX) break;
            i=nonl(p,i);
            if (i>=p->limit || field_starts_statement(p,i)) break;
            continue;
        }
        if ((delimiter!=SIZE_MAX || i>start) && field_definition(p,i)) break;
        i++;
    }
    p->window.claimed=p->recovery_stop=i;
    if (delimiter==SIZE_MAX) syntax_at(p,i,lit("Expected ]"));
    else syntax_at(p,delimiter,lit("Incomplete bracket expression"));
}
static V *bracket_fallback(Parser *p,size_t a,size_t failed) {
    size_t close=closing_bracket(p,a);
    p->i=a+1;
    /* The generic statement window counts parentheses and brackets together.
       A premature ')' can therefore put the actual ']' just outside it. */
    if (close==p->limit && close==p->window.end && close<p->window.ceiling &&
        close>a+1 && at(p,close-1,")") && p->t[close-1].a.byte==failed)
        incomplete_bracket(p,close+1,close-1);
    if (close>=p->limit) {
        incomplete_bracket(p,a+1,SIZE_MAX);
        return NULL;
    }
    /* Preserve opaque fields unless the expression reached a premature delimiter. */
    size_t previous=a,parens=0;
    for (size_t i=a+1;i<=close;i++) {
        if (p->t[i].tag==T_PP || at(p,i,"{") || at(p,i,"}")) break;
        if (p->t[i].a.byte==failed) {
            int missing=has(p,previous,F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS) ||
                at(p,previous,"=") || at(p,previous,"?") || at(p,previous,":") ||
                at(p,previous,",") || at(p,previous,"!") || at(p,previous,"~");
            if ((at(p,i,"]") && (missing || parens)) || (at(p,i,")") && (missing || !parens)))
                incomplete_bracket(p,close+1,i);
            break;
        }
        if (p->t[i].tag!=T_NL) previous=i;
        if (at(p,i,"(")) parens++;
        else if (at(p,i,")") && parens) parens--;
    }
    p->i=close+1;
    return leaf(p,N_StringLiteral,"value",strv(p->d,pack(p,a,p->i,2,0,0)),a);
}
static V *bracket(Parser *p,size_t a,Context ctx) {
    size_t depth=p->depth,nd=p->d->nd,limit=p->limit;
    size_t stop=p->recovery_stop;
    StatementWindow window=p->window;
    int probe=p->probe;
    Handler h,*parent=p->handler;
    Mark m=arena_mark(p->d);
    V *v;
    p->handler=&h; p->probe=1;
    if (setjmp(h.jump)==0) {
        v=expr(p,0,ctx); p->i=nonl(p,p->i); expect(p,"]");
        p->probe=probe; p->handler=parent; return v;
    }
    size_t failed=p->d->nd>nd ? p->d->diag[p->d->nd-1].span.begin.byte : SIZE_MAX;
    p->depth=depth; p->limit=limit; p->window=window; p->handler=parent; p->probe=probe;
    p->recovery_stop=stop; p->d->nd=nd; arena_reset(p->d,m);
    return bracket_fallback(p,a,failed);
}
static int property_data_reader(Str name) {
    if (name.size<11 || !equals(sub(name,0,4),"DFM_")) return 0;
    size_t end=name.size-4;
    if (!equals(sub(name,end,name.size),"_VAL")) {
        end=name.size-6;
        if (!equals(sub(name,end,name.size),"_VALUE")) return 0;
    }
    Str kind=sub(name,4,end);
    return equals(kind,"NUM") || equals(kind,"NUMERIC") || equals(kind,"VEC") ||
           equals(kind,"VECTOR") || equals(kind,"STR") || equals(kind,"STRING");
}
static V *func(Parser *p,Str id,size_t a,Context ctx) {
    V *n=leaf(p,N_FuncCall,"name",strv(p->d,id),a),*args=array_field(p->d,n,"args");
    int numeric=ctx==SCALAR && numeric_function(id);
    int data_reader=p->window.mode==PROPERTY && property_data_reader(id);
    expect(p,"(");
    for (;;) {
        p->i=nonl(p,p->i);
        if (at(p,p->i,")")) {
            if (data_reader && (svrf_count(args)<2 || svrf_count(args)>3))
                field_fail(p,lit("Expected a layer or pin, property name and optional pin"),p->i);
            p->i++; break;
        }
        if (numeric || p->window.mode==PROPERTY) {
            if (svrf_count(args)) { expect(p,","); p->i=nonl(p,p->i); }
            if (at(p,p->i,",") || at(p,p->i,")"))
                syntax(p,p->window.mode==PROPERTY ? "Expected a property function argument" : "Expected a numeric function argument");
        } else if (take(p,",")) continue;
        if (data_reader && svrf_count(args)==1) {
            size_t i=p->i;
            if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
                field_fail(p,lit("Expected a DFM property name"),i);
            Str key=name(p,1);
            add(p->d,args,leaf(p,N_DfmPropertyLabel,"name",strv(p->d,key),i));
        } else add(p->d,args,expr(p,0,ctx));
    }
    ((Node *)n)->span=range(p,a,p->i);
    return n;
}
static int simple_layer(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !has(p,i,PREFIX_FLAGS) &&
           !at(p,i,"STAMP") && !at(p,i,"CMACRO") && !at(p,i,"FMACRO");
}
static V *nested_booleans(Parser *p,size_t a) {
    size_t i=a,groups=0,close,j;
    V *value;
    if (!at(p,a+3,"(") || !at(p,a+6,"(")) return NULL;
    while (at(p,i,"(") && simple_layer(p,i+1) && (at(p,i+2,"OR") || at(p,i+2,"AND") || at(p,i+2,"XOR"))) {
        groups++; i+=3;
    }
    if (!simple_layer(p,i) || groups>p->limit-i-1) return NULL;
    for (j=1;j<=groups;j++) if (!at(p,i+j,")")) return NULL;
    /* Explicit groups determine association. Respect the caller's nesting
       limit but do not allocate two recursive expression frames per group. */
    for (j=0;j<groups;j++) enter(p);
    p->i=i+1; value=leaf(p,N_LayerRef,"name",strv(p->d,spelling(p,i)),i);
    close=i+1;
    while (i>a) {
        V *left;
        i-=3; p->i=i+2;
        left=leaf(p,N_LayerRef,"name",strv(p->d,spelling(p,i+1)),i+1);
        p->i=++close; value=binary(p,spelling(p,i+2),left,value,i); leave(p);
    }
    return value;
}
static V *edge_endpoint(Parser *p,Str op,V *left,V *right,size_t start) {
    static const char *const modes[]={"ALSO","ONLY",NULL};
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    Parser view;
    size_t i=field_peek(p,&view);
    view.i=i;
    if (!at(&view,i,"ENDPOINT") || field_definition(&view,i) || at(&view,i+1,":") || at(&view,i+1,"::") || next_layer_infix(&view))
        return binary(p,op,left,right,start);
    if (edge_pair_mode(op)!=EDGE_PAIR_TOUCH) measure_issue(p,join(p->d,op,lit(" does not take ENDPOINT")),i);
    size_t j=nonl(&view,i+1);
    if (!measure_key(&view,j,modes)) measure_issue(p,lit("ENDPOINT requires ALSO or ONLY"),i);
    claim_token(p,&view,j); p->i=j+1;
    Doc *d=p->d;
    V *n=operation(p,op,start);
    add(d,get(n,"operands"),left); add(d,get(n,"operands"),right);
    add(d,get(n,"modifiers"),strv(d,lit("ENDPOINT")));
    add(d,get(n,"modifiers"),strv(d,spelling(p,j)));
    return n;
}

static V *prefix(Parser *p,Context ctx) {
    Doc *d=p->d;
    size_t a=p->i,b,head_end=a;
    const ExprHead *head;
    Str s;
    V *v;
    if (a>=p->limit) {
        /* An expression window can end at a physical newline, not just EOF. */
        if (a<p->n && p->t[a].tag==T_NL) {
            Str end=raw(p,a);
            if (equals(end,"\n")) syntax(p,"Unexpected token '\\n' in expression");
            if (equals(end,"\r\n")) syntax(p,"Unexpected token '\\r\\n' in expression");
            if (equals(end,"\r")) syntax(p,"Unexpected token '\\r' in expression");
        }
        syntax(p,"Unexpected token '' in expression");
    }
    if (ctx==LAYER && p->nselections && has(p,a,F_SELECTION_START|F_COMPARISON_SYMBOLS) && !at(p,a+1,":") && !at(p,a+1,"::")) {
        Parser view; operation_lookahead(p,&view);
        size_t primary=selection_primary(&view,a,0);
        if (primary!=SIZE_MAX) return single_layer_selection(p,a,primary,NULL);
    }
    if (ctx==LAYER && p->nneighbors && has(p,a,F_NEIGHBOR_START|F_COMPARISON_SYMBOLS)) {
        Parser view; operation_lookahead(p,&view);
        size_t primary=neighbor_primary(&view,a,0);
        if (primary!=SIZE_MAX) return neighbor_op(p,a,primary,NULL);
    }
    if (ctx==LAYER && has(p,a,F_WIDTH_START|F_COMPARISON_SYMBOLS)) {
        Parser view; operation_lookahead(p,&view);
        size_t primary=width_primary(&view,a,0);
        if (primary!=SIZE_MAX) return width_selection(p,a,primary,NULL);
    }
    if (ctx==LAYER && (has(p,a,F_COMPARISON_SYMBOLS)||and_mode(p,a,&b))) {
        b=later_and(p,a);
        if (b!=SIZE_MAX) return geometric_and(p,NULL,b,a);
    }
    s=spelling(p,a);
    if (ctx==PROPERTY_VALUE && (p->t[a].tag==T_ID || p->t[a].tag==T_STR)) return property_atom(p);
    if (ctx==PROPERTY_VALUE && property_control(p,a)) return property_choice(p);
    switch (p->t[a].tag) {
    case T_NUM: p->i++; return leaf(p,N_NumberLiteral,"value",numv(d,s),a);
    case T_STR: p->i++; return leaf(p,N_StringLiteral,"value",strv(d,s),a);
    case T_ID: break;
    default:
        if (at(p,a,"(")) {
            v=nested_booleans(p,a); if (v) return v;
            p->i++; v=expr(p,0,ctx); p->i=nonl(p,p->i);
            if (p->i>=p->limit && p->limit==p->window.end && p->limit<p->window.ceiling)
                syntax_at(p,a,lit("Expected ) to close expression"));
            expect(p,")"); return v;
        }
        if (take(p,"[")) return bracket(p,a,ctx);
        if (take(p,"$")) return leaf(p,N_LayerRef,"name",strv(d,join(d,lit("$"),name(p,0))),a);
        if (take(p,"-")||take(p,"+")||take(p,"!")||take(p,"~")) {
            size_t number=nonl(p,p->i);
            if (equals(s,"-") && number<p->limit && p->t[number].tag==T_NUM &&
                (number==p->i || !field_definition(p,number))) {
                p->i=number;
                s=join(d,s,raw(p,p->i++)); return leaf(p,N_NumberLiteral,"value",numv(d,s),a);
            }
            if (equals(s,"!") && ctx!=SCALAR && ctx!=PROPERTY_VALUE) s=lit("NOT");
            if (take(p,"=")) s=join(d,s,lit("="));
            v=expr(p,s.size==2 && s.data[1]=='=' ? 35 : 50,ctx); return unary(p,s,v,a);
        }
        if (at(p,a,"{")) syntax(p,"Unexpected token '{' in expression");
        syntax(p,"Unexpected token in expression"); return NULL;
    }
    if (p->window.mode==PROPERTY && at(p,a+1,"(")) {
        Str id=name(p,0);
        return func(p,id,a,ctx);
    }
    b=name_end(p,a);
    if (b==a+1 && ctx!=MODIFIER && ctx!=DFM_EXPR && !at(p,b,"=")) {
        size_t end=a; const ManualCommand *m=manual_at(p,a,&end);
        if (m && m->route==M_OPERATION) return generic(p,a,NULL);
    }
    if (b==a+1 && (at(p,a,"CMACRO")||at(p,a,"FMACRO")) && macro_call_starts(p,b)) return macro_invocation(p,1);
    if (b==a+1 && (at(p,a,"INTERNAL")||at(p,a,"EXTERNAL")||at(p,a,"ENCLOSURE")||at(p,a,"INTERACT")) && !can_expr(p,b)) {
        if (!at(p,a,"INTERACT") && ctx==LAYER && b<p->window.ceiling && p->t[b].tag==T_NL) {
            Parser look; statement_lookahead(p,&look);
            size_t i=nonl(&look,b);
            if (can_expr(&look,i) && !field_starts_statement(&look,i)) {
                claim_token(p,&look,i); return generic(p,a,NULL);
            }
        }
        return leaf(p,N_LayerRef,"name",strv(d,name(p,0)),a);
    }
    if (at(p,nonl(p,b),"=")) return leaf(p,N_LayerRef,"name",strv(d,name(p,0)),a);
    if (b>a+1) {
        const Word *function;
        s=name(p,0);
        function=lookup(s);
        if (at(p,p->i,"(") && (ctx==MODIFIER || p->t[b-1].b.byte==p->t[p->i].a.byte ||
            (function && (function->flags&F_FUNCTION_LIKE_NAMES)))) return func(p,s,a,ctx);
        return leaf(p,N_LayerRef,"name",strv(d,s),a);
    }
    if (ctx==LAYER && has(p,a,F_EXTENTS_WORD) && !at(p,a,"EXTENTS")) {
        size_t primary=extents_primary(p,a,0);
        if (primary!=SIZE_MAX) { p->i=a; return extents_op(p,a,primary,NULL); }
    }
    if (ctx==LAYER && has(p,a,F_DIRECTIONAL_SIZE_WORD) && !at(p,a,"GROW") && !at(p,a,"SHRINK")) {
        size_t primary=directional_size_primary(p,a,0);
        if (primary!=SIZE_MAX) { p->i=a; return directional_size(p,a,primary,NULL); }
    }
    if (ctx==LAYER && has(p,a,F_PUSH_WORD) && !at(p,a,"PUSH")) {
        size_t primary=push_primary(p,a,0);
        if (primary!=SIZE_MAX) return hierarchy_push(p,a,primary,NULL);
    }
    head=ctx!=MODIFIER ? expression_head(p,a,&head_end) : NULL;
    if ((ctx!=MODIFIER && ctx!=DFM_EXPR && (at(p,a,"CUT") || at(p,a,"TOUCH")) && (!head || head->kind!=H_EDGE)) ||
        (ctx==LAYER && !head && (at(p,a,"INSIDE") || at(p,a,"OUTSIDE")) && !at(p,b,"OF"))) {
        Parser look; statement_lookahead(p,&look);
        size_t i=nonl(&look,b);
        if (can_expr(&look,i) && !(look.t[i].word && look.t[i].word->bp) && !named_statement(&look,i) &&
            (i==b || !starts_line(&look,i))) {
            claim_token(p,&look,i); return generic(p,a,NULL);
        }
    }
    if (head && head->kind==H_NET_NAMES && ctx!=DFM_EXPR) return net_selection(p,a,NULL,head,head_end);
    if (head && head->kind==H_RECTANGLE && ctx!=DFM_EXPR) {
        p->i=head_end; V *n=operation(p,lit(head->name),a); rectangle_geometry(p,n); return n;
    }
    if (head && (head->kind==H_CELL || head->kind==H_TEXT)) return selection(p,a,NULL,head,head_end);
    if (ctx!=MODIFIER && b==a+1 && has(p,a,F_MEASUREMENT_OPS)) {
        p->i++;
        if (at(p,p->i,"(") && at(p,p->i+1,")")) v=func(p,s,a,ctx);
        else if (equals(s,"ANGLE")) return angle_geometry(p,a,NULL);
        else if (comparison(p)) {
            V *cs=list(d),*n;
            while (comparison(p)) add(d,cs,constraint(p));
            v=expr(p,50,ctx);
            n=leaf(p,N_ConstrainedExpr,"expr",unary(p,s,v,a),a); field(n,"constraints",cs); array_field(d,n,"modifiers"); return n;
        } else { v=expr(p,50,ctx); v=unary(p,s,v,a); }
        return comparison(p) ? constrained(p,v,a) : v;
    }
    if (head && (head->kind==H_EDGE || (ctx!=DFM_EXPR && at(p,a,"NOT") && (head->kind==H_NEGATIVE || head->kind==H_WITH)))) {
        V *l,*r;
        p->i=head_end; s=lit(head->name);
        if (equals(s,"NOT ANGLE")) return unary(p,lit("NOT"),angle_geometry(p,head_end-1,NULL),a);
        expect_compound_layer(p,head); l=expr(p,50,ctx);
        expect_compound_layer(p,head); r=expr(p,50,ctx);
        if (edge_pair_mode(s)) return edge_endpoint(p,s,l,r,a);
        return binary(p,s,l,r,a);
    }
    if (ctx!=MODIFIER && b==a+1 && has(p,a,F_PREFIX_BOOLEAN_OPS)) {
        size_t count=0;
        if (ctx==LAYER && at(p,a,"AND")) return geometric_and(p,NULL,a,a);
        p->i++; v=NULL;
        while (can_expr(p,nonl(p,p->i))) {
            if (count && has(p,nonl(p,p->i),F_INFIX_BP)) break;
            V *arg=expr(p,50,ctx); v=count ? binary(p,s,v,arg,a) : arg; count++;
        }
        return count==0 ? leaf(p,N_LayerRef,"name",strv(d,s),a) : count==1 ? unary(p,s,v,a) : v;
    }
    if (ctx!=MODIFIER && b==a+1 && has(p,a,F_UNARY_OPS)) {
        if (ctx==LAYER && at(p,a,"COPY")) {
            Parser look; statement_lookahead(p,&look);
            size_t i=nonl(&look,b);
            if (!can_expr(&look,i) || named_statement(&look,i) ||
                (i>b && starts_line(&look,i) && !op_start(&look,i))) syntax(p,"Expected a layer after COPY");
            claim_token(p,&look,i); p->i=i;
            v=expr(p,50,ctx); return unary(p,s,v,a);
        }
        if (at(p,a,"PUSH")) return hierarchy_push(p,a,a,NULL);
        p->i++;
        v=expr(p,50,ctx);
        if (ctx==LAYER && at(p,a,"NOT") && can_expr(p,p->i) && !has(p,p->i,F_INFIX_BP) && !starts_line(p,p->i)) {
            V *right=expr(p,50,ctx); return binary(p,s,v,right,a);
        }
        if ((at(p,a,"HOLES")||at(p,a,"DONUT")) && (has(p,p->i,F_MODIFIER_STARTERS|F_DRC_MODIFIER)||comparison(p))) {
            V *n=operation(p,s,a); add(d,get(n,"operands"),v); modifiers(p,get(n,"modifiers"),0,0); return n;
        }
        return unary(p,s,v,a);
    }
    if (ctx!=MODIFIER && b==a+1 && has(p,a,F_GENERIC_PREFIX_OPS)) return generic(p,a,NULL);
    s=name(p,0);
    if (at(p,p->i,"(") && (ctx==MODIFIER || p->t[b-1].b.byte==p->t[p->i].a.byte ||
        (b>a+1 ? (lookup(s) && (lookup(s)->flags&F_FUNCTION_LIKE_NAMES)) : has(p,a,F_FUNCTION_LIKE_NAMES))))
        return func(p,s,a,ctx);
    return leaf(p,N_LayerRef,"name",strv(d,s),a);
}
static V *reordered(Parser *p,V *left,Context ctx,size_t start,int rbp) {
    size_t i=p->i,depth=0,count=1,k;
    V *args;
    Str op;
    if (!can_expr(p,i)||has(p,i,F_INFIX_BP)) return NULL;
    for (;i<p->limit;i++) {
        if (p->t[i].tag==T_NL || p->t[i].tag==T_PP || p->t[i].tag==T_AT) return NULL;
        if (at(p,i,"(")) depth++;
        else if (depth && at(p,i,")")) depth--;
        else if (!depth && p->t[i].tag==T_SYM) return NULL;
        if (!depth && p->t[i].tag==T_ID) {
            if (has(p,i,F_PREFIX_BOOLEAN_OPS)) break;
            if (ctx==LAYER && and_mode(p,i,&k)) {
                k=later_and(p,i);
                return k!=SIZE_MAX && rbp<20 ? geometric_and(p,left,k,start) : NULL;
            }
            if (ctx==LAYER && at(p,i,"NOT") && !expression_head(p,i,&k)) break;
            if (op_start(p,i) || at(p,nonl(p,name_end(p,i)),"=")) return NULL;
        }
    }
    if (i>=p->limit || !p->t[i].word || p->t[i].word->bp<=rbp) return NULL;
    if (ctx==LAYER && at(p,i,"AND")) return geometric_and(p,left,i,start);
    args=list(p->d);
    while (p->i<i) { add(p->d,args,expr(p,50,ctx)); count++; }
    if (p->i!=i) syntax(p,"Invalid Boolean operands");
    op=spelling(p,p->i++); for (k=0;k<count-1;k++) left=binary(p,op,left,(V *)svrf_at(args,k),start);
    while (!equals(op,"NOT") && can_expr(p,p->i) && !has(p,p->i,F_INFIX_BP)) {
        V *arg=expr(p,35,ctx); left=binary(p,op,left,arg,start);
    }
    return left;
}
/* Bound the true arm before consuming names: its separator can otherwise be
   mistaken for the colon in a qualified layer name. Double-colon tokens are
   never separators; prefer a separated colon over a tight name component. */
static size_t ternary_colon(const Parser *p,size_t i,int *compact_only,int property) {
    size_t depth=0,separated=0,all=0,controls=0,fallback=SIZE_MAX;
    int saw_separated=0;
    for (;i<p->limit;i++) {
        if (property && p->t[i].tag==T_PP) {
            if (property_control(p,i)) controls++;
            else if (!controls) break;
            else if (at(p,i,"#ENDIF")) controls--;
            continue;
        }
        if (controls) continue;
        if (at(p,i,"(")||at(p,i,"[")) { depth++; continue; }
        if (at(p,i,")")||at(p,i,"]")) { if (!depth) break; depth--; continue; }
        if (depth) continue;
        if (at(p,i,",")||at(p,i,"}")) break;
        if (at(p,i,"?")) { separated++; all++; continue; }
        if (!at(p,i,":")) continue;
        if (fallback==SIZE_MAX) {
            if (all) all--;
            else { fallback=i; if (*compact_only) return i; }
        }
        if (i && i+1<p->limit && p->t[i-1].tag==T_ID && part(p,i+1) &&
            p->t[i-1].b.byte==p->t[i].a.byte && p->t[i].b.byte==p->t[i+1].a.byte) continue;
        saw_separated=1;
        if (!separated) return i;
        separated--;
    }
    if (!saw_separated) *compact_only=1;
    return fallback;
}
/* Keep the lookahead views in the infix loop off the stack while parsing
   nested prefix operands. A SIZE chain can reach the full depth budget. */
static V *expr_tail(Parser *p,int rbp,Context ctx,size_t start,V *left) {
    Doc *d=p->d;
    if (!rbp && ctx==LAYER && is_node(left,N_UnaryOp) && equals(svrf_text(get(left,"op")),"FLATTEN"))
        measure_no_extra_field(p,"FLATTEN");
    if (!rbp && is_node(left,N_DRCOp)) {
        Str op=svrf_text(get(left,"op"));
        if (transform_name(op) || layout_extent_kind(op)) check_transform_tail(p,op);
        if (equals(op,"DFM SHIFT EDGE")) measure_no_extra_field(p,"DFM SHIFT EDGE");
        if (equals(op,"DFM EXPAND EDGE")) measure_no_extra_field(p,"DFM EXPAND EDGE");
        if (equals(op,"DFM DIRECTION")) measure_no_extra_field(p,"DFM DIRECTION");
        if (equals(op,"RECTANGLES")) measure_no_extra_field(p,"RECTANGLES");
        if (equals(op,"DFM OR") && at(p,p->i,"[")) reject_bracket_field(p,lit("A DFM OR modifier"));
        const char *drawn=drawn_check(op);
        if (drawn) {
            measure_no_extra_field(p,drawn);
            if (at(p,p->i,"[")) reject_bracket_field(p,op);
        }
    }
    if (!rbp && (is_node(left,N_BinaryOp) || is_node(left,N_ConstrainedExpr))) {
        V *base=is_node(left,N_ConstrainedExpr) ? get(left,"expr") : left;
        if (is_node(base,N_BinaryOp) && equals(svrf_text(get(base,"op")),"STAMP")) measure_no_extra_field(p,"STAMP");
    }
    if (!rbp && is_node(left,N_DRCOp) && (equals(svrf_text(get(left,"op")),"OFFGRID") ||
        equals(svrf_text(get(left,"op")),"OFFGRID DIRECTIONAL"))) check_offgrid_tail(p);
    for (;;) {
        /* Finish the left child before consuming layout ahead of the operator. */
        size_t span_end=p->i;
        while (span_end>start && p->t[span_end-1].tag==T_NL) span_end--;
        ((Node *)left)->span=range(p,start,span_end);
        if (!rbp && ctx==LAYER) check_edge_tail(p,left);
        size_t i=nonl(p,p->i),head_end;
        const ExprHead *head;
        HeadKind kind;
        int bp;
        Str op;
        V *right;
        if (ctx==LAYER && rbp<50) {
            size_t j=i;
            while (j<p->window.ceiling && p->t[j].tag==T_NL) j++;
            if (rbp<35 && (p->nneighbors || p->nselections) && j<p->n) {
                Parser view; operation_lookahead(p,&view);
                int independent=0,claimed=0;
                for (int poly=0;poly<2;poly++) {
                    if (site_candidate(&view,poly ? p->selections : p->neighbors,poly ? p->nselections : p->nneighbors,j)==SIZE_MAX) continue;
                    size_t (*find)(const Parser *,size_t,int)=poly ? selection_primary : neighbor_primary;
                    int (*separate)(const Parser *,size_t,size_t,int)=poly ? selection_separate : neighbor_separate;
                    size_t primary=find(&view,j,1);
                    if (primary==SIZE_MAX) {
                        if (j && p->t[j-1].tag==T_NL && (primary=find(&view,j,0))!=SIZE_MAX && separate(&view,j,primary,0)) {
                            independent=1; break;
                        }
                        continue;
                    }
                    Str prev=svrf_text(svrf_field(left,"op"));
                    int completed=!at(p,start,"(") && (poly ? selection_op_name(prev)!=NULL :
                                  (equals(prev,"WITH NEIGHBOR") || equals(prev,"NOT WITH NEIGHBOR")));
                    if (separate(&view,j,primary,completed)) { independent=1; break; }
                    claim_token(p,&view,j); p->i=j;
                    left=poly ? single_layer_selection(p,start,primary,left) : neighbor_op(p,start,primary,left);
                    claimed=1; break;
                }
                if (independent) break;
                if (claimed) continue;
            }
            if (rbp<35 && j<p->n && p->t[j].word && (p->t[j].word->flags&(F_WIDTH_START|F_COMPARISON_SYMBOLS))) {
                Parser view; operation_lookahead(p,&view);
                if (width_separate_row(&view,j)) break;
                size_t primary=width_primary(&view,j,1);
                if (primary!=SIZE_MAX) {
                    claim_token(p,&view,j); p->i=j;
                    left=width_selection(p,start,primary,left); continue;
                }
            }
            if (j<p->n && p->t[j].word && (p->t[j].word->flags&F_EXTENTS_WORD)) {
                Parser view; operation_lookahead(p,&view);
                if (extents_separate_row(&view,j)) break;
                size_t primary=extents_primary(&view,j,1);
                if (primary!=SIZE_MAX) {
                    claim_token(p,&view,j); p->i=j;
                    left=extents_op(p,start,primary,left); continue;
                }
            }
            if (rbp<35 && j<p->n && p->t[j].word && (p->t[j].word->flags&F_DIRECTIONAL_SIZE_WORD)) {
                Parser view; operation_lookahead(p,&view);
                size_t primary=directional_size_primary(&view,j,1);
                if (primary!=SIZE_MAX) {
                    claim_token(p,&view,j); p->i=j;
                    left=directional_size(p,start,primary,left); continue;
                }
            }
            if (j<p->n && p->t[j].word && (p->t[j].word->flags&F_PUSH_WORD)) {
                Parser view; operation_lookahead(p,&view);
                size_t primary=push_primary(&view,j,1);
                if (primary!=SIZE_MAX) {
                    claim_token(p,&view,j); p->i=j;
                    left=hierarchy_push(p,start,primary,left); continue;
                }
            }
        }
        if (!rbp && is_node(left,N_DRCOp) && equals(svrf_text(get(left,"op")),"EXTENTS")) check_extents_tail(p);
        if (!rbp && is_node(left,N_DRCOp)) {
            Str name=svrf_text(get(left,"op"));
            if (equals(name,"WITH WIDTH")) measure_no_extra_field(p,"WITH WIDTH");
            else if (equals(name,"NOT WITH WIDTH")) measure_no_extra_field(p,"NOT WITH WIDTH");
            else if (equals(name,"DFM SIZE")) dfm_size_tail(p);
            else if (p->nselections) {
                const char *selection=selection_op_name(name);
                if (selection) measure_no_extra_field(p,selection);
            }
        }
        if (ctx==LAYER && rbp<35 && p->i<p->window.ceiling && p->t[p->i].tag==T_NL && postfix_size_line(p,left)) continue;
        if (ctx==LAYER && rbp<50 && i>start && i<p->n && p->t[i-1].tag!=T_NL &&
            p->t[i].word && !strcmp(p->t[i].word->text,"COPY")) {
            Parser look; operation_lookahead(p,&look);
            if (at(&look,i,"COPY") && postfix_copy(&look,i)) {
                claim_token(p,&look,i); p->i=i+1;
                left=unary(p,lit("COPY"),left,start); continue;
            }
        }
        if (i>=p->limit) {
            if (ctx==LAYER && rbp<20 && i==p->i) {
                Parser look; operation_lookahead(p,&look);
                if (and_mode(&look,i,&head_end)) {
                    size_t h=later_and(&look,i);
                    if (h!=SIZE_MAX) { left=geometric_and(p,left,h,start); continue; }
                }
            }
            break;
        }
        if (ctx==LAYER && rbp<20 && (has(p,i,F_COMPARISON_SYMBOLS)||and_mode(p,i,&head_end))) {
            size_t h=later_and(p,i);
            if (h!=SIZE_MAX) { left=geometric_and(p,left,h,start); continue; }
        }
        if (ctx==LAYER && at(p,i,"BY") && field_definition(p,i)) break;
        if (!rbp && at(p,i,"BY") && is_node(left,N_DRCOp) &&
            !at(p,i+1,":") && !at(p,i+1,"::") && !field_definition(p,i)) {
            Str name=svrf_text(get(left,"op"));
            if (equals(name,"SIZE")) reject_size_by(p,i);
            if (equals(name,"RECTANGLE") || equals(name,"NOT RECTANGLE")) reject_rectangle_by(p,i);
        }
        head=expression_head(p,i,&head_end);
        kind=head ? head->kind : H_NONE;
        if (ctx==LAYER && head && (kind==H_NEGATIVE || kind==H_EDGE)) {
            Str previous=svrf_text(get(left,"op"));
            int touch=!strcmp(head->name,"NOT TOUCH EDGE");
            if ((touch || !strcmp(head->name,"OR EDGE")) &&
                ((!rbp && (equals(previous,"AND") || equals(previous,"OR EDGE"))) ||
                 (rbp==20 && start && at(p,start-1,"AND"))) && standalone_inputs(p,head_end,2,touch)) break;
        }
        int rect=(kind==H_RECTANGLE && (strstr(head->name,"ENCLOSE") || rectangle_postfix(p,head_end))) ||
                 (at(p,i,"RECTANGLE") && rectangle_postfix(p,i+1));
        bp=p->t[i].word ? p->t[i].word->bp : 0;
        if (has(p,i,F_COMPARISON_SYMBOLS)) {
            Str drawn_op=svrf_text(get(left,"op"));
            EdgePair pair=edge_pair_mode(drawn_op);
            if (!rbp && pair && pair!=EDGE_PAIR_COUNT)
                measure_issue(p,join(d,drawn_op,lit(" has no constraint")),i);
            if (!rbp && is_node(left,N_DRCOp) && (drawn_check(drawn_op) || equals(drawn_op,"DFM OR")))
                measure_issue(p,join(d,drawn_op,lit(" has no constraint")),i);
            bp=5;
        }
        else if (ctx!=MODIFIER && ctx!=DFM_EXPR && (kind==H_NET || (kind==H_NET_NAMES && !named_statement(p,i)))) bp=30;
        else if (at(p,i,"=")) bp=4;
        else if (at(p,i,"?")) bp=1;
        else if (at(p,i,"^") && (ctx==DFM_EXPR || ctx==PROPERTY_VALUE)) bp=45;
        else if (has(p,i,F_MEASUREMENT_OPS)||at(p,i,"SIZE")||at(p,i,"WITH")||at(p,i,"DONUT")||at(p,i,"HOLES")||
                 rect ||
                 kind==H_GEOMETRY) bp=35;
        else if (kind==H_NEGATIVE) bp=30;
        if (kind==H_TEXT || kind==H_CELL) bp=kind==H_TEXT ? 35 : 30;
        if (ctx==PROPERTY_VALUE && p->t[i].tag!=T_SYM) bp=0;
        if (bp<=rbp) {
            V *reorder=rbp<30 && i==p->i && ctx!=MODIFIER && ctx!=DFM_EXPR && ctx!=PROPERTY_VALUE ? reordered(p,left,ctx,start,rbp) : NULL;
            if (reorder) { left=reorder; continue; }
            break;
        }
        p->i=i;
        if (ctx==LAYER && at(p,i,"AND") && kind==H_NONE) {
            left=geometric_and(p,left,i,start); continue;
        }
        if (kind==H_NET_NAMES && ctx!=MODIFIER && ctx!=DFM_EXPR) {
            left=net_selection(p,start,left,head,head_end); continue;
        }
        if (kind==H_NET && ctx!=MODIFIER && ctx!=DFM_EXPR) {
            V *n=operation(p,lit("NET INTERACT"),i);
            p->i=nonl(p,head_end);
            add(d,get(n,"operands"),left);
            if (can_expr(p,p->i)) add(d,get(n,"operands"),expr(p,bp,LAYER));
            while (comparison(p)) add(d,get(n,"constraints"),constraint(p));
            left=n; continue;
        }
        if (kind==H_TEXT || kind==H_CELL) { left=selection(p,start,left,head,head_end); continue; }
        if (comparison(p) && ctx!=PROPERTY_VALUE) { left=constrained(p,left,start); continue; }
        op=spelling(p,p->i++);
        /* A standalone expression may only be recognized after its unit was
           bounded at a newline. Claim the missing operand, not a new statement. */
        if (p->i==p->limit && has(p,i,F_ARITHMETIC_BP)) {
            Parser look;
            statement_lookahead(p,&look);
            size_t rhs=nonl(&look,p->i);
            if (can_expr(&look,rhs) && !starts_line(&look,rhs))
                claim_token(p,&look,rhs);
        }
        if (equals(op,"?")) {
            V *result=NULL,*tail=NULL,*condition=left;
            int compact_only=0;
            for (;;) {
                size_t old=p->limit,colon=ternary_colon(p,p->i,&compact_only,ctx==PROPERTY_VALUE);
                V *yes,*arms,*ternary;
                if (colon!=SIZE_MAX) p->limit=colon;
                yes=expr(p,0,ctx); p->i=nonl(p,p->i); p->limit=old;
                expect(p,":");
                right=expr(p,1,ctx);
                arms=binary(p,lit(":"),yes,right,i);
                ternary=binary(p,lit("?:"),condition,arms,i);
                if (tail) field(tail,"right",ternary); else result=ternary;
                tail=arms; condition=right; i=nonl(p,p->i);
                if (at(p,i,"?")) p->i=i;
                if (!take(p,"?")) break;
            }
            {
                Span end=svrf_node_span(tail);
                for (V *v=result;;) {
                    V *arms=get(v,"right");
                    ((Node *)v)->span.begin=svrf_node_span(get(v,"left")).begin;
                    ((Node *)v)->span.end=((Node *)arms)->span.end=end.end;
                    if (arms==tail) break;
                    v=get(arms,"right");
                }
            }
            left=result; continue;
        }
        if (has(p,i,F_MEASUREMENT_OPS)||at(p,i,"HOLES")||at(p,i,"DONUT")) {
            if (equals(op,"ANGLE")) { left=angle_geometry(p,start,left); continue; }
            if ((at(p,i,"HOLES")||at(p,i,"DONUT")) && has(p,p->i,F_MODIFIER_STARTERS|F_DRC_MODIFIER)) {
                V *n=operation(p,op,i); add(d,get(n,"operands"),left); modifiers(p,get(n,"modifiers"),0,0); left=n; continue;
            }
            left=unary(p,op,left,start); continue;
        }
        if (rect) {
            p->i=kind==H_RECTANGLE ? head_end : i+1;
            V *n=operation(p,lit(kind==H_RECTANGLE ? head->name : "RECTANGLE"),start);
            add(d,get(n,"operands"),left); rectangle_geometry(p,n); left=n; continue;
        }
        if (at(p,i,"SIZE")||at(p,i,"EXPAND")||at(p,i,"CONVEX")) {
            left=generic(p,i,left); continue;
        }
        if (kind==H_WITH && at(p,head_end-1,"EDGE")) {
            static const char *const fields[]={NULL};
            V *cs=list(d);
            d->semantic_features|=NEED_SELECTION_LAYER_KIND;
            p->i=head_end; op=lit(head->name);
            measure_bounds(p,cs,fields,head->name,MEASURE_NUMERIC);
            right=measure_arg(p,fields,LAYER,35,MEASURE_KEEP_NEXT,head->name,"an edge layer");
            left=binary(p,op,left,right,start);
            measure_bounds(p,cs,fields,head->name,MEASURE_NUMERIC);
            if (svrf_count(cs)) {
                left=leaf(p,N_ConstrainedExpr,"expr",left,start);
                field(left,"constraints",cs); array_field(d,left,"modifiers");
            }
            continue;
        }
        if (kind==H_EDGE || kind==H_NEGATIVE || kind==H_WITH) {
            p->i=head_end; op=lit(head->name);
            if (equals(op,"NOT ANGLE")) { left=unary(p,lit("NOT"),angle_geometry(p,start,left),start); continue; }
        }
        if (has(p,i,F_PREFIX_BOOLEAN_OPS) && kind!=H_EDGE && !can_expr(p,nonl(p,p->i))) { left=unary(p,op,left,start); continue; }
        if (kind==H_EDGE || kind==H_NEGATIVE) expect_compound_layer(p,head);
        /* OR EDGE binds its right input like other edge pairs, not Boolean OR. */
        right=at(p,i,"WITH") && !can_expr(p,p->i) ? NULL : expr(p,kind==H_EDGE ? 30 : bp,ctx);
        if ((kind==H_EDGE || kind==H_NEGATIVE) && edge_pair_mode(op)) {
            left=edge_endpoint(p,op,left,right,start);
            continue;
        }
        /* INSIDE and OUTSIDE can start another spatial operation, not a
           modifier list on the preceding NOT pair. */
        int spatial_chain=kind==H_NEGATIVE && (at(p,p->i,"INSIDE") || at(p,p->i,"OUTSIDE")) &&
                          can_expr(p,nonl(p,p->i+1));
        if (!spatial_chain && has(p,i,F_INFIX_BP) && p->t[i].tag==T_ID && has(p,p->i,F_MODIFIER_STARTERS)) {
            V *n=operation(p,op,start);
            add(d,get(n,"operands"),left); add(d,get(n,"operands"),right); modifiers(p,get(n,"modifiers"),0,0); left=n;
        } else left=binary(p,op,left,right,start);
        if (has(p,i,F_PREFIX_BOOLEAN_OPS) && kind!=H_EDGE) while (can_expr(p,p->i) && !has(p,p->i,F_INFIX_BP)) {
            right=expr(p,bp,ctx); left=binary(p,op,left,right,start);
        }
    }
    return left;
}

V *expr(Parser *p,int rbp,Context ctx) {
    enter(p);
    size_t start=p->i=nonl(p,p->i);
    V *left=prefix(p,ctx);
    V *result=expr_tail(p,rbp,ctx,start,left);
    leave(p);
    return result;
}
