#include "internal.h"

typedef struct { Mode mode; size_t minimum; const char *words[6]; } Clause;
static const Clause clauses[]={
#include "clauses.inc"
};
static const Clause *head(const Parser *p,size_t i,Mode mode) {
    size_t j,k;
    if (!has(p,i,mode==DFM_MAT ? F_MAT_CLAUSE : F_FILL_CLAUSE) || at(p,nonl(p,name_end(p,i)),"=")) return NULL;
    if (mode==DFM_MAT && rule_brace(p,i)!=SIZE_MAX) return NULL;
    for (j=0;j<sizeof(clauses)/sizeof(*clauses);j++) if (clauses[j].mode==mode) {
        for (k=0;clauses[j].words[k] && at(p,i+k,clauses[j].words[k]);k++) {}
        if (!clauses[j].words[k]) return clauses+j;
    }
    return NULL;
}
static int boundary(const Parser *p,size_t i,Mode mode,int needs) {
    if (i>=p->limit || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")||at(p,i,")")||at(p,i,"]")) return 1;
    if (at(p,i,"WIDTH")||at(p,i,"LENGTH")) {
        size_t next=i+1;
        if (needs || next==p->limit || p->t[next].tag==T_NL || p->t[next].tag==T_PP ||
            at(p,next,"WIDTH")||at(p,next,"LENGTH")||head(p,next,mode))
            return at(p,nonl(p,name_end(p,i)),"=")||rule_brace(p,i)!=SIZE_MAX;
    }
    return head(p,i,mode)!=NULL || starts_line(p,i) || op_start(p,i);
}
static int perc_qualified(const Parser *p,size_t i) {
    size_t next=nonl(p,i+1);
    return at(p,next,":") || at(p,next,"::");
}
static int perc_name(const Parser *p,size_t i) {
    return at(p,i,"(") || (part(p,i) && !field_definition(p,i) &&
        (has(p,i,F_PERC_CLAUSE) || perc_qualified(p,i) || (!starts_line(p,i) && !op_start(p,i))));
}
static int pp_if(const Parser *p,size_t i) { return at(p,i,"#IFDEF")||at(p,i,"#IFNDEF")||at(p,i,"#IFDEF_EXP"); }
int domain_item(const Parser *p,size_t i,Mode mode) {
    if (pp_if(p,i)) {
        size_t depth=0; int saw=0;
        while ((i=nonl(p,i))<p->limit) {
            if (p->t[i].tag==T_PP) {
                if (pp_if(p,i)) depth++;
                else if (at(p,i,"#ENDIF")) { if (!--depth) return mode==PERC || saw; }
                else if (!at(p,i,"#ELSE") && (mode==PERC || (!at(p,i,"#DEFINE")&&!at(p,i,"#UNDEFINE")&&!at(p,i,"#INCLUDE")))) return 0;
                while (i<p->limit && p->t[i].tag!=T_NL) i++;
            } else if (mode==PERC) {
                if (at(p,i,"(")||at(p,i,")")) i++;
                else { if (!perc_name(p,i)) return 0; i=name_end(p,i); }
            } else {
                size_t depth_arg=0;
                const Clause *c;
                if (p->t[i].tag==T_AT) { i++; continue; }
                c=head(p,i,mode);
                if (!c && (mode==DFM_MAT || boundary(p,i,mode,0))) return 0;
                saw=1;
                if (c) { size_t k=0; while (c->words[k++]) i++; } else i++;
                while (i<p->limit) {
                    if (!depth_arg && p->t[i].tag!=T_NL && boundary(p,i,mode,0)) break;
                    if (at(p,i,"[")||at(p,i,"(")) depth_arg++;
                    else if (depth_arg && (at(p,i,"]")||at(p,i,")"))) depth_arg--;
                    i++;
                }
            }
        }
        return 0;
    }
    if (mode==PERC) return perc_name(p,i);
    return i<p->limit && (p->t[i].tag==T_AT || at(p,i,"#DEFINE") || at(p,i,"#UNDEFINE")||at(p,i,"#INCLUDE") ||
           head(p,i,mode) || (mode==DFM_FILL && can_expr(p,i) && !boundary(p,i,mode,0)));
}
static V *arguments(Parser *p,Mode mode,size_t minimum) {
    Doc *d=p->d;
    V *args=list(d);
    for (;;) {
        size_t i=nonl(p,p->i);
        V *v;
        if (boundary(p,i,mode,svrf_count(args)<minimum)) break;
        p->i=i;
        if (take(p,"[")) {
            V *items;
            v=node(d,N_BracketExpr,range(p,i,p->i)); items=array_field(d,v,"items");
            p->i=nonl(p,p->i);
            if (mode==DFM_MAT && at(p,p->i,"]")) syntax_at(p,i,lit("Expected a nonempty DFM MAT interval"));
            while (!take(p,"]")) { add(d,items,expr(p,0,MODIFIER)); p->i=nonl(p,p->i); }
        } else if (has(p,i,F_COMPARISON_SYMBOLS)) {
            p->i++; v=node(d,N_Constraint,range(p,i,p->i)); field(v,"op",strv(d,spelling(p,i))); field(v,"value",expr(p,35,SCALAR));
        } else v=expr(p,35,MODIFIER);
        ((Node *)v)->span=range(p,i,p->i); add(d,args,v);
    }
    return args;
}
static V *proc(Parser *p) {
    size_t a=p->i; Str s=name(p,1);
    V *n=node(p->d,N_StringLiteral,range(p,a,p->i)); field(n,"value",strv(p->d,s)); return n;
}
V *domain_statement(Parser *p,Mode mode) {
    size_t a=p->i,k;
    Doc *d=p->d;
    V *n,*items;
    const Clause *c;
    if (mode==PERC) {
        if (take(p,"(")) {
            n=node(d,N_PercGroup,range(p,a,p->i)); items=array_field(d,n,"items");
            for (;;) {
                p->i=nonl(p,p->i);
                if (take(p,")")) break;
                add(d,items,proc(p));
            }
        } else if (has(p,a,F_PERC_CLAUSE) && !perc_qualified(p,a)) {
            V *args;
            n=node(d,N_Directive,range(p,a,a+1)); items=array_field(d,n,"keywords"); args=array_field(d,n,"arguments");
            add(d,items,strv(d,spelling(p,p->i++)));
            if (at(p,a,"INIT")||at(p,a,"PATTERN")||at(p,a,"XFORM")) {
                size_t next=nonl(p,p->i);
                if (!at(p,a,"PATTERN") || perc_name(p,next)) {
                    p->i=next;
                    add(d,args,proc(p));
                }
            }
            else if (at(p,a,"SELECTTYPE")) {
                p->i=nonl(p,p->i);
                if (!part(p,p->i)) syntax(p,"Expected SELECTTYPE keyword");
                add(d,items,strv(d,spelling(p,p->i++)));
            }
        } else return proc(p);
        return n;
    }
    c=head(p,a,mode);
    n=node(d,N_DfmClause,range(p,a,a)); items=array_field(d,n,"keywords");
    for (k=0;c && c->words[k];k++) { add(d,items,strv(d,spelling(p,p->i++))); }
    V *values=arguments(p,mode,c ? c->minimum : 0);
    if (c && at(p,a,"OPTIMIZER") && !svrf_count(values))
        syntax_at(p,nonl(p,p->i),lit("Expected an optimizer name"));
    if (mode==DFM_MAT && !svrf_count(values)) syntax_at(p,a,lit("Expected a DFM MAT clause value"));
    field(n,"arguments",values); return n;
}
V *domain_header(Parser *p,int perc) {
    Doc *d=p->d; size_t a=p->i;
    V *n=node(d,perc ? N_PercLoad : N_DfmSpec,range(p,a,a+2));
    p->i+=2;
    if (perc) field(n,"function",strv(d,name(p,0)));
    else {
        field(n,"kind",strv(d,spelling(p,p->i++)));
        int optimize=at(p,a+2,"OPTIMIZE");
        if (optimize) p->i=nonl(p,p->i);
        int variant=has(p,p->i,F_FILL_VARIANT) && !at(p,p->i+1,":") && !at(p,p->i+1,"::");
        if (optimize && !at(p,p->i,"DATA")) variant=0;
        if (at(p,a+2,"FILL") && p->i+1<p->limit && p->t[p->i].tag==T_ID &&
            at(p,p->i,"GUIDE") && p->t[p->i+1].tag==T_STR) variant=1;
        field(n,"variant",strv(d,variant ? spelling(p,p->i++) : lit("")));
        if (optimize && !variant && (p->i>=p->limit || p->t[p->i].tag!=T_STR ||
            !closed_quoted_field(raw(p,p->i)) || field_definition(p,p->i)))
            syntax(p,"DFM SPEC OPTIMIZE requires a quoted name");
        field(n,"name",strv(d,name(p,0)));
        field(n,"arguments",arguments(p,DFM_FILL,0));
    }
    field(n,"body",sequence(p,perc ? PERC : DFM_FILL,NULL,1)); return n;
}
static V *via_clause(Parser *p,V *body,const char *a,const char *b,const char *c) {
    const char *words[]={a,b,c};
    Doc *d=p->d; size_t begin=nonl(p,p->i),k;
    V *v=node(d,N_DfmClause,range(p,begin,begin)),*keys=array_field(d,v,"keywords");
    for (k=0;k<3 && words[k];k++) {
        p->i=nonl(p,p->i); expect(p,words[k]); add(d,keys,strv(d,lit(words[k])));
    }
    ((Node *)v)->span=range(p,begin,p->i);
    array_field(d,v,"arguments"); add(d,body,v); return v;
}
typedef struct { size_t n,middle,mpos,by,bpos; unsigned ends; } ViaLayers;
static ViaLayers via_layers(Parser *p) {
    ViaLayers l={0};
    p->i=nonl(p,p->i);
    while (!at(p,p->i,"END") && !at(p,p->i,";") && !at(p,p->i,"]")) {
        size_t a=p->i;
        if (!part(p,a) || at(p,name_end(p,a),"=") || rule_brace(p,a)!=SIZE_MAX) syntax(p,"Expected a connectivity layer");
        Str id=name(p,0);
        if (p->t[a].tag==T_ID) {
            if (equals(id,"_TARGET_")) { l.middle++; l.mpos=l.n; }
            else if (equals(id,"_TARGET1_")) l.ends|=1;
            else if (equals(id,"_TARGET2_")) l.ends|=2;
            else if (equals(id,"BY")) { l.by++; l.bpos=l.n; }
        }
        l.n++; p->i=nonl(p,p->i);
    }
    return l;
}
static V *redundancy_spec(Parser *p,size_t a) {
    Doc *d=p->d;
    V *n=node(d,N_DfmSpec,range(p,a,p->i)),*body=array_field(d,n,"body"),*cl,*args;
    int count; size_t b,k;
    p->i=nonl(p,p->i+1); count=take(p,"COUNT"); p->i=nonl(p,p->i);
    field(n,"kind",strv(d,lit("VIA"))); field(n,"variant",strv(d,lit(count ? "REDUNDANCY COUNT" : "REDUNDANCY")));
    if (count && (p->i>=p->limit || p->t[p->i].tag!=T_STR)) syntax(p,"Expected a quoted specification name");
    field(n,"name",strv(d,name(p,0))); array_field(d,n,"arguments");
    if (count) {
        k=nonl(p,p->i); cl=via_clause(p,body,"TARGET",NULL,NULL);
        b=p->i=nonl(p,p->i); name(p,0); add(d,get(cl,"arguments"),operation_clause(p,b,p->i));
        ((Node *)cl)->span=range(p,k,p->i);
    }
    k=nonl(p,p->i); cl=via_clause(p,body,"CONNECTIVITY",NULL,NULL); args=get(cl,"arguments"); p->i=nonl(p,p->i);
    if (count) {
        b=p->i;
        if (at(p,b,"[")) {
            unsigned ends=0;
            while (take(p,"[")) {
                ViaLayers l=via_layers(p);
                if (l.n<2 || l.middle || (l.by && (l.by!=1 || l.bpos!=l.n-2 || l.bpos<2)))
                    syntax(p,"Invalid bracketed connectivity definition");
                ends|=l.ends; expect(p,"]"); p->i=nonl(p,p->i);
            }
            if (ends!=3) syntax(p,"Expected both connectivity target markers");
        } else {
            ViaLayers l=via_layers(p);
            if (l.n<3 || !(l.n%2) || l.middle!=1 || !(l.mpos%2) || l.ends || l.by) syntax(p,"Invalid target connectivity stack");
        }
        take(p,";");
        size_t end=p->i;
        while (end>b && p->t[end-1].tag==T_NL) end--;
        add(d,args,operation_clause(p,b,end));
    } else {
        while (!at(p,p->i,"END")) {
            b=p->i;
            if (via_layers(p).n<2) syntax(p,"A connectivity definition requires at least two layers");
            if (at(p,p->i,";") && p->t[p->i-1].tag!=T_NL && p->t[p->i-1].b.byte==p->t[p->i].a.byte)
                syntax(p,"Separate the connectivity semicolon from the last layer");
            expect(p,";"); add(d,args,operation_clause(p,b,p->i)); p->i=nonl(p,p->i);
        }
        if (!svrf_count(args)) syntax(p,"Expected a connectivity definition");
    }
    /* The lookahead for END can cross blank lines outside the final definition. */
    ((Node *)cl)->span.end=svrf_node_span(svrf_at(args,svrf_count(args)-1)).end;
    via_clause(p,body,"END","CONNECTIVITY",NULL);
    k=nonl(p,p->i);
    if (!count && at(p,k,"TREAT") && !at(p,name_end(p,k),"=") && rule_brace(p,k)==SIZE_MAX) {
        cl=via_clause(p,body,"TREAT","AS","REDUNDANT"); args=get(cl,"arguments"); p->i=nonl(p,p->i);
        while (!at(p,p->i,"END")) {
            b=p->i; name(p,0); p->i=nonl(p,p->i); expect(p,"WITH"); p->i=nonl(p,p->i);
            if (!take(p,"AREA") && !take(p,"ASPECT")) syntax(p,"Expected AREA or ASPECT");
            p->i=nonl(p,p->i); expect(p,">"); expr(p,35,SCALAR); p->i=nonl(p,p->i); expect(p,";");
            add(d,args,operation_clause(p,b,p->i)); p->i=nonl(p,p->i);
        }
        size_t end=p->i;
        while (end>k && p->t[end-1].tag==T_NL) end--;
        ((Node *)cl)->span=range(p,k,end); via_clause(p,body,"END",NULL,NULL);
    }
    return n;
}
static V *via_spec(Parser *p,size_t a) {
    static const char *const keys[]={"VIASHAPE","ENC1","ENC2"};
    Doc *d=p->d; size_t i,j;
    V *n=node(d,N_DfmSpec,range(p,a,p->i)),*body=array_field(d,n,"body");
    field(n,"kind",strv(d,lit("VIA"))); field(n,"variant",strv(d,lit("")));
    field(n,"name",strv(d,name(p,0))); array_field(d,n,"arguments");
    for (i=0;i<3;i++) {
        size_t b=nonl(p,p->i);
        V *cl,*args;
        if (!at(p,b,keys[i]) || field_definition(p,b)) {
            p->recovery_stop=b; syntax_at(p,b,join(d,lit("Expected "),lit(keys[i])));
        }
        p->i=b;
        expect(p,keys[i]); cl=node(d,N_DfmClause,range(p,b,p->i));
        add(d,array_field(d,cl,"keywords"),strv(d,lit(keys[i]))); args=array_field(d,cl,"arguments");
        for (j=0;j<2;j++) {
            size_t k=nonl(p,p->i);
            int qualified=k<p->limit && p->t[k].tag==T_ID && (at(p,k+1,":") || at(p,k+1,"::"));
            if (!can_expr(p,k) || field_definition(p,k) ||
                (!qualified && (at(p,k,"ENC1") || at(p,k,"ENC2") || (p->t[k].tag==T_ID && field_starts_statement(p,k)))) ||
                (k!=p->i && infix_line(p,k))) break;
            p->i=k; add(d,args,expr(p,50,MODIFIER));
        }
        if (!svrf_count(args)) {
            p->recovery_stop=nonl(p,p->i); syntax_at(p,b,join(d,lit(keys[i]),lit(" requires one or two dimensions")));
        }
        ((Node *)cl)->span=range(p,b,p->i); add(d,body,cl);
    }
    return n;
}
static V *local_name(Parser *p) {
    if (p->i>=p->limit || (p->t[p->i].tag!=T_ID && p->t[p->i].tag!=T_STR)) syntax(p,"Expected a local SVRF name");
    return strv(p->d,spelling(p,p->i++));
}
static void local_body(Parser *p,V *n) {
    const unsigned char *s=(const unsigned char *)p->d->src;
    size_t open=p->i,j,depth=1,start,end,first;
    Temp *mem=NULL;
    Parser sub=*p;
    expect(p,"["); j=p->i;
    while (j<p->limit) {
        if (at(p,j,"[")) depth++;
        if (at(p,j,"]") && !--depth) break;
        j++;
    }
    if (j>=p->limit) syntax(p,"Expected ']' after local SVRF body");
    start=p->t[open].b.byte; end=p->t[j].a.byte;
    while (start<end && strchr(" \t\f\v\r\n",s[start])) start++;
    while (end>start && strchr(" \t\f\v\r\n",s[end-1])) end--;
    first=start;
    if (end-start>=4 && s[start]=='/' && s[start+1]=='*')
        for (first=start+2;first+1<end && !(s[first]=='*' && s[first+1]=='/');first++) {}
    sub.signatures=NULL;
    if (first>start && first+2==end) {
        Pos origin=p->t[open].b; size_t bad;
        advance_position(s,&origin,start+2); sub.i=0;
        mem=lex(p->d,origin,end-2,p->probe,&sub.t,&sub.n,&bad);
        sub.limit=sub.n-1; index_operation_sites(&sub); field(n,"wrapped",boolv(1));
    } else { sub.i=open+1; sub.limit=j; field(n,"wrapped",boolv(0)); }
    field(n,"body",sequence(&sub,TOP,NULL,0)); if (mem) temp_drop(p->d,mem);
    p->i=j+1;
}
V *dfm_random_spec(Parser *p,size_t start,size_t end) {
    V *n=node(p->d,N_DfmSpec,range(p,start,end));
    p->i=end;
    parse_dfm_random(p,n,1,"DFM SPEC RANDOM SPOT FAULT");
    return n;
}
V *named_dfm_spec(Parser *p) {
    size_t a=p->i,j;
    Doc *d=p->d; V *n,*inputs,*outputs,*vars;
    j=nonl(p,nonl(p,a+1)+1); p->i=nonl(p,j+1);
    if (at(p,j,"VIA")) return at(p,p->i,"REDUNDANCY") ? redundancy_spec(p,a) : via_spec(p,a);
    n=node(d,N_LocalSvrf,range(p,a,p->i)); field(n,"name",strv(d,name(p,0)));
    inputs=array_field(d,n,"inputs"); outputs=array_field(d,n,"outputs"); vars=array_field(d,n,"variables");
    p->i=nonl(p,p->i); expect(p,"("); p->i=nonl(p,p->i);
    do {
        V *id=local_name(p); int nodal=take(p,"(");
        if (nodal) { expect(p,"NODAL"); expect(p,")"); }
        add(d,inputs,pair(d,id,boolv(nodal))); p->i=nonl(p,p->i);
    } while (!at(p,p->i,":"));
    j=p->i; expect(p,":");
    if (p->t[j-1].b.byte==p->t[j].a.byte || p->t[j].b.byte==p->t[p->i].a.byte) syntax(p,"Local SVRF requires whitespace around ':'");
    p->i=nonl(p,p->i);
    do { add(d,outputs,local_name(p)); p->i=nonl(p,p->i); } while (!take(p,")"));
    p->i=nonl(p,p->i);
    if (take(p,"VARIABLES")) {
        expect(p,"["); p->i=nonl(p,p->i);
        do {
            V *id=local_name(p),*def=NULL;
            if (take(p,"=")) {
                size_t b=p->i; int neg=take(p,"-"); Str val;
                if (!neg) take(p,"+");
                if (p->i>=p->limit || p->t[p->i].tag!=T_NUM) syntax(p,"Expected numeric local variable default");
                val=raw(p,p->i++); def=node(d,N_NumberLiteral,range(p,b,p->i));
                field(def,"value",numv(d,neg ? join(d,lit("-"),val) : val));
            }
            add(d,vars,pair(d,id,def)); p->i=nonl(p,p->i);
        } while (!take(p,"]"));
        p->i=nonl(p,p->i);
    }
    local_body(p,n);
    j=nonl(p,p->i);
    if (at(p,j,"CENTER") && !starts_line(p,j)) { p->i=j+1; field(n,"center",boolv(1)); }
    else field(n,"center",boolv(0));
    return n;
}
int fill_continuation(V *n,int prev) {
    size_t i,k;
    if (is_node(n,N_DfmSpec)) return !equals(svrf_text(get(n,"kind")),"VIA") &&
        !equals(svrf_text(get(n,"kind")),"PATTERN MATCH") && !dfm_random_head(n);
    if (is_node(n,N_DfmClause)||is_node(n,N_Define)||is_node(n,N_Include)) return prev;
    if (is_node(n,N_IfDef)||is_node(n,N_IfDefExp)) {
        for (i=0;i<2;i++) {
            List *body=(List *)get(n,i ? "else_body" : "then_body");
            int active=prev;
            for (k=0;k<body->n;k++) active=fill_continuation(body->items[k],active);
            if (active) return 1;
        }
    }
    return 0;
}
