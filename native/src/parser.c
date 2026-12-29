#include "measurement_fields.h"
#include "typed_directives.h"

static void text_field(Parser *p,V *n,const char *key,Str s) { field(n,key,strv(p->d,s)); }
static V *make(Parser *p,Kind k,size_t a) { return node(p->d,k,range(p,a,p->i)); }
size_t line_end(const Parser *p,size_t i) {
    while (i<p->limit && p->t[i].tag!=T_NL) i++;
    return i;
}
static V *directive(Parser *p,size_t a,size_t b) {
    V *n=make(p,N_Directive,a),*keys=array_field(p->d,n,"keywords");
    size_t i;
    for (i=a;i<b;i++) if (p->t[i].tag!=T_NL) add(p->d,keys,strv(p->d,spelling(p,i)));
    array_field(p->d,n,"arguments"); return n;
}
static V *include(Parser *p,int pp,int embedded) {
    size_t a=p->i,first=a+1,end=pp ? unit_end(p,a,TOP,0) : p->limit;
    int quoted=first<end && p->t[first].tag==T_STR;
    size_t opening=SIZE_MAX;
    /* Advance through a failed embedded filename even if the owner's unit
       ended on the preceding line. Leave the enclosing delimiter untouched. */
    p->i=end;
    if (quoted && !closed_quoted_field(raw(p,first)))
        syntax_at(p,first,lit("Unterminated quoted INCLUDE filename"));
    for (size_t i=first+1;i<end;i++) {
        if (quoted || p->t[i].tag==T_STR || p->t[i-1].b.byte!=p->t[i].a.byte)
            syntax_at(p,i,lit("INCLUDE requires one filename"));
        if (at(p,i,"{")) opening=i;
        else if (at(p,i,"}")) {
            if (opening==i-1) syntax_at(p,opening,lit("Empty INCLUDE substitution"));
            opening=SIZE_MAX;
        }
    }
    if (opening!=SIZE_MAX) syntax_at(p,opening,lit("Unterminated INCLUDE substitution"));
    V *n=make(p,N_Include,a);
    text_field(p,n,"path",pack(p,first,end,0,1,0));
    field(n,"preprocessor",boolv(pp)); field(n,"embedded",boolv(embedded)); return n;
}
static void attach_include(Parser *p,V *dest,size_t at_index) {
    if (!dest || svrf_count(dest) || !at(p,at_index,"INCLUDE")) return;
    size_t old=p->limit;
    p->i=at_index; p->limit=unit_end(p,at_index,TOP,0);
    V *inc=include(p,0,1); ((Node *)inc)->span=range(p,at_index,p->i);
    p->limit=old; add(p->d,dest,inc);
}
static V *comment(Parser *p) {
    size_t a=p->i++,i=1,start,n=0,end;
    Str s=raw(p,a);
    V *out=list(p->d);
    char *buf;
    while (i<s.size && (s.data[i]==' '||s.data[i]=='\t')) i++;
    end=s.size;
    while (end>i && (s.data[end-1]==' '||s.data[end-1]=='\t'||s.data[end-1]=='\f'||s.data[end-1]=='\v')) end--;
    buf=alloc_mem(p->d,end-i+1); start=0;
    while (i<end) {
        if (s.data[i]=='\\' && i+1<end && s.data[i+1]=='^') { buf[n++]='^'; i+=2; }
        else if (s.data[i]=='^' && i+1<end && alpha_((unsigned char)s.data[i+1])) {
            V *ref=make(p,N_VarRef,a);
            size_t j=++i;
            while (i<end && (alpha_((unsigned char)s.data[i])||digit_((unsigned char)s.data[i]))) i++;
            if (n>start) add(p->d,out,strv(p->d,(Str){buf+start,n-start}));
            start=n; text_field(p,ref,"name",sub(s,j,i)); add(p->d,out,ref);
        } else buf[n++]=s.data[i++];
    }
    if (n>start || !svrf_count(out)) add(p->d,out,strv(p->d,(Str){buf+start,n-start}));
    return out;
}
static V *rule(Parser *p,size_t a,size_t brace) {
    V *n=make(p,N_RuleCheckBlock,a),*comments=NULL;
    Str id=pack(p,a,brace,0,1,1),spelling=pack(p,a,brace,0,0,0);
    field(n,"name",equal(id,spelling) ? strv(p->d,id) :
          spelled_str(p->d,id,spelling,range(p,a,brace),p->t[a].tag==T_STR));
    p->i=nonl(p,brace+1);
    while (p->i<p->limit && p->t[p->i].tag==T_AT) {
        if (!comments) comments=list(p->d);
        add(p->d,comments,comment(p)); p->i=nonl(p,p->i);
    }
    field(n,"comments",comments);
    field(n,"body",sequence(p,RULE,"}",1));
    if (!at(p,p->i,"#ELSE") && !at(p,p->i,"#ENDIF")) expect(p,"}");
    return n;
}
static void warn(Parser *p,const char *code,Str msg,Span span);
static size_t property_limit(const Parser *p) {
    /* Only an outer declaration starts a new statement. Never scan payload text. */
    size_t depth=0;
    for (size_t i=p->i;i<p->limit;i++) {
        if (p->t[i].tag==T_SYM) {
            if (at(p,i,"[") || at(p,i,"{") || at(p,i,"(")) depth++;
            else if (at(p,i,"]") || at(p,i,"}") || at(p,i,")")) {
                if (!depth) break;
                depth--;
            }
        } else if (p->t[i].tag==T_PP) {
            if (condition_open(p,i)) depth++;
            else if (at(p,i,"#ELSE") || at(p,i,"#ENDIF")) {
                if (!depth) break;
                if (at(p,i,"#ENDIF")) depth--;
            }
        } else if (!depth && at(p,i,"LAYER") && (i==p->i || p->t[i-1].tag==T_NL)) {
            size_t key=nonl(p,i+1),end=nonl(p,name_end(p,key));
            if (end>key && end<p->limit && p->t[end].tag==T_NUM) return i;
        }
    }
    return p->limit;
}
static V *property_body(Parser *p) {
    size_t limit=p->limit;
    p->limit=property_limit(p);
    V *body=sequence(p,PROPERTY,"]",1);
    p->limit=limit;
    if (!take(p,"]"))
        warn(p,"parser.property.unterminated",lit("Expected ']' to close property block"),range(p,p->i,p->i<p->limit ? p->i+1 : p->i));
    return body;
}
static int conditional_property_header(const Parser *p,size_t a) {
    if (!at(p,p->i,"#ELSE") && !at(p,p->i,"#ENDIF")) return 0;
    /* The bare header must be the entire arm, not a trailing program. */
    while (a && p->t[a-1].tag==T_NL) a--;
    while (a && p->t[a-1].tag!=T_NL) a--;
    return condition_open(p,a) || at(p,a,"#ELSE");
}
static void property_keys(Parser *p,size_t a,V *keys) {
    int want=1;
    p->i=nonl(p,a+1)+1;
    for (;;) {
        p->i=nonl(p,p->i);
        if (p->i>=p->limit || at(p,p->i,"#ELSE") || at(p,p->i,"#ENDIF") || at(p,nonl(p,name_end(p,p->i)),"=")) break;
        if (p->t[p->i].tag==T_PP) break;
        if (take(p,",")) { want=1; continue; }
        if (!want || !part(p,p->i)) break;
        if (keys) add(p->d,keys,strv(p->d,name(p,0)));
        else p->i=name_end(p,p->i);
        want=0;
    }
}
static int property_alternative(const Parser *p,size_t i) {
    Parser look=*p;
    while (condition_open(p,i) || at(p,i,"#ELSE")) i=nonl(p,line_end(p,i));
    if (!at(p,i,"[") || !at(p,nonl(p,i+1),"PROPERTY")) return 0;
    property_keys(&look,i,NULL);
    return at(p,look.i,"#ELSE") || at(p,look.i,"#ENDIF");
}
static V *property(Parser *p,size_t a) {
    V *n=make(p,N_PropertyBlock,a),*keys=array_field(p->d,n,"properties");
    array_field(p->d,n,"controls");
    property_keys(p,a,keys);
    /* An unset body denotes a header-only arm until its shared program is read. */
    if (!conditional_property_header(p,a)) field(n,"body",property_body(p));
    return n;
}
static int declaration(V *n) {
    if (is_node(n,N_LayerAssignment)) {
        V *e=get(n,"expression"); return is_node(e,N_DRCOp)||is_node(e,N_UnaryOp)||is_node(e,N_BinaryOp);
    }
    if (is_control(n)) {
        const char *keys[]={"then_body","else_body"};
        size_t i,j;
        for (i=0;i<2;i++) {
            List *l=(List *)get(n,keys[i]);
            for (j=0;j<l->n;j++) if (declaration(l->items[j])) return 1;
        }
    }
    return is_node(n,N_RuleCheckBlock)||is_node(n,N_LayerDef)||is_node(n,N_VariableDef)||is_node(n,N_DMacro);
}
static void warn(Parser *p,const char *code,Str msg,Span span) {
    int fatal=p->d->options.strict && !p->probe;
    diagnostic(p->d,code,msg,fatal ? SVRF_ERROR : SVRF_WARNING,span);
    if (fatal) longjmp(p->d->failure,SVRF_PARSE_ERROR);
}
static void payload(Parser *outer,V *n,size_t content,Mode mode) {
    Doc *d=outer->d;
    Parser p={0};
    const Token *body=outer->t+content;
    size_t i,bad,nd=d->nd,strong=0,hint=0;
    int scope_hint=0;
    Temp *mem,*pairs=NULL;
    Mark m=arena_mark(d);
    p.d=d; p.probe=1; p.depth=outer->depth; p.trace_pairs=&pairs; p.signatures=outer->signatures;
    mem=lex(d,body->a,body->b.byte,1,&p.t,&p.n,&bad); p.limit=p.n-1;
    index_operation_sites(&p);
    for (i=0;i<p.limit;i++) {
        if (p.t[i].tag==T_ID && p.t[i].word) scope_hint=1;
        if (at(&p,i,"{")||at(&p,i,"LAYER")||at(&p,i,"DMACRO")||at(&p,i,"VARIABLE")) hint=2;
        else if (!hint && (p.t[i].tag==T_PP || at(&p,i,"=") || at(&p,i,"DRAWN") ||
                           (at(&p,i,"TRACE") && at(&p,i+1,"PROPERTY")) ||
                           has(&p,i,F_DIRECTIVE_HEAD|F_TOP_LEVEL_EXPLICIT_HEADS))) hint=1;
        if (hint==2 && (scope_hint || (mode!=RULE && mode!=MACRO))) break;
    }
    if ((mode==RULE || mode==MACRO) && !bad && scope_hint) {
        Mark scope_mark=arena_mark(d);
        Parser scoped=p;
        V *items=sequence(&scoped,mode,NULL,0);
        unsigned flags=nd==d->nd && scoped.i==scoped.limit ? protected_evidence(items) : 0;
        if (flags && !(flags&PAY_UNKNOWN)) {
            field(n,"body",items); text_field(outer,n,"parse_status",lit("plaintext"));
            outer->signatures=scoped.signatures;
            release_tokens(&p,mem); return;
        }
        d->nd=nd; arena_reset(d,scope_mark);
    }
    if (hint && (!bad || hint==2)) {
        V *bodylist=sequence(&p,TOP,NULL,0);
        List *l=(List *)bodylist;
        for (i=0;(bad || d->nd!=nd) && !strong && i<l->n;i++) strong=(size_t)declaration(l->items[i]);
        if (strong || (!bad && nd==d->nd && (protected_evidence(bodylist)&(PAY_DECK|PAY_UNKNOWN))==PAY_DECK)) {
            size_t warned=0;
            for (i=0;bad && i<p.limit;i++) if (p.t[i].tag==T_BAD && p.t[i].a.line!=warned) {
                size_t j;
                for (j=nd;j<d->nd;j++) if (d->diag[j].span.begin.byte<=p.t[i].a.byte && d->diag[j].span.end.byte>p.t[i].a.byte) break;
                if (j==d->nd) {
                    diagnostic(d,"parser.encrypted.invalid_token",lit("Invalid token in plaintext payload"),SVRF_WARNING,range(&p,i,i+1));
                    warned=p.t[i].a.line;
                }
            }
            field(n,"body",bodylist);
            text_field(outer,n,"parse_status",lit(d->nd==nd ? "plaintext" : "partial"));
            if (!bad && d->nd==nd) outer->signatures=p.signatures;
            release_tokens(&p,mem);
            if (bad) for (i=nd+1;i<d->nd;i++) {
                size_t j=i; svrf_diagnostic cur=d->diag[i];
                while (j>nd && cur.span.begin.byte<d->diag[j-1].span.begin.byte) { d->diag[j]=d->diag[j-1]; j--; }
                d->diag[j]=cur;
            }
            if (!outer->probe && d->options.strict && nd<d->nd) {
                d->nd=nd+1; d->diag[nd].severity=SVRF_ERROR; longjmp(d->failure,SVRF_PARSE_ERROR);
            }
            return;
        }
    }
    release_tokens(&p,mem); d->nd=nd; arena_reset(d,m);
}
static int shared_header(Parser *p,V *body,Kind kind) {
    const V *last;
    size_t i;
    if (svrf_count(body)!=1 || !is_node(last=svrf_at(body,0),kind)) return 0;
    if (kind==N_PropertyBlock) return !svrf_field(last,"body");
    i=p->i;
    while (i && p->t[i-1].tag==T_NL) i--;
    return i && !at(p,i-1,"}");
}
static int perc_flag(const V *v,const char *keyword) {
    return is_node(v,N_Directive) && equals(svrf_text(svrf_at(svrf_field(v,"keywords"),0)),keyword);
}
static V *perc_select_header(V *branch) {
    V *body;
    size_t end;
    if (svrf_count(branch)!=1 || !is_node(svrf_at(branch,0),N_PercLoad)) return NULL;
    body=get((V *)svrf_at(branch,0),"body");
    end=svrf_count(body);
    if (end && perc_flag(svrf_at(body,end-1),"PARALLEL")) end--;
    return end && perc_flag(svrf_at(body,end-1),"SELECT") ? body : NULL;
}
static void shared_perc_selection(Parser *p,V *yes,V *no) {
    V *left=perc_select_header(yes),*right=perc_select_header(no),*tail;
    size_t i;
    if (!left || !right) return;
    /* Keep each load's header span; the conditional owns the shared tail. */
    tail=sequence(p,PERC,NULL,1);
    for (i=0;i<svrf_count(tail);i++) {
        V *item=(V *)svrf_at(tail,i);
        add(p->d,left,item);
        add(p->d,right,item);
    }
    while (p->i && p->t[p->i-1].tag==T_NL) p->i--;
}
V *pp_named_header(Parser *p,size_t a,size_t end,int def) {
    int env=take(p,"$");
    size_t name_start=p->i;
    Str id=part(p,p->i) ? name(p,env) : lit("");
    if (!def && env && !id.size) syntax_at(p,name_start,lit("Expected a name"));
    if (env) id=join(p->d,lit("$"),id);
    V *n=make(p,def ? N_Define : at(p,a,"#IFDEF_EXP") ? N_IfDefExp : N_IfDef,a);
    text_field(p,n,"name",id);
    if (p->i<end) {
        int spaces=1;
        if (!is_node(n,N_IfDefExp)) {
            for (size_t i=p->i;i<end;i++) {
                if (at(p,i,"$")) { spaces=PACK_GAPS; break; }
            }
        }
        text_field(p,n,"value",pack(p,p->i,end,spaces,0,0));
    }
    p->i=end;
    if (!def) field(n,"negated",boolv(at(p,a,"#IFNDEF")));
    return n;
}
typedef enum { PP_UNKNOWN, PP_DEFINE, PP_UNDEFINE, PP_OPTIONS, PP_INCLUDE,
               PP_CONDITIONAL, PP_ENCRYPTED_BLOCK, PP_TERMINATOR } PPKind;
typedef enum { PP_OUTSIDE, PP_THEN, PP_ELSE } Branch;

static PPKind pp_kind(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_PP) return PP_UNKNOWN;
#define PP_HEAD(kind, tag) if (at(p,i,tag)) return PP_##kind;
#include "pp_heads.inc"
#undef PP_HEAD
    return PP_UNKNOWN;
}

int condition_open(const Parser *p,size_t i) { return pp_kind(p,i)==PP_CONDITIONAL; }

static int branch_boundary(const Parser *p,size_t i,Branch branch) {
    return branch!=PP_OUTSIDE && (at(p,i,"#ENDIF") || (branch==PP_THEN && at(p,i,"#ELSE")));
}

static V *sequence_headers(Parser *p,Mode mode,const char *close,Branch branch,V **enclosing);
static void extend_headers(Doc *d,V **out,V *headers) {
    if (!*out) *out=headers;
    else for (size_t i=0;i<svrf_count(headers);i++) add(d,*out,(V *)svrf_at(headers,i));
}
static void complete_headers(Parser *p,V *headers) {
    V *body=property_body(p);
    for (size_t i=0;i<svrf_count(headers);i++) field((V *)svrf_at(headers,i),"body",body);
}
static V *preprocessor_headers(Parser *p,Mode mode,V **open);
V *preprocessor(Parser *p,Mode mode) {
    return preprocessor_headers(p,mode,NULL);
}
static V *preprocessor_headers(Parser *p,Mode mode,V **open) {
    Doc *d=p->d;
    size_t a=p->i++,end=line_end(p,p->i);
    V *n;
    PPKind kind=pp_kind(p,a);
    if (kind==PP_ENCRYPTED_BLOCK) {
        size_t ci=p->i;
        n=make(p,N_EncryptedBlock,a); text_field(p,n,"directive",spelling(p,a));
        text_field(p,n,"parse_status",lit("opaque")); array_field(d,n,"body");
        if (ci<p->limit && p->t[ci].tag==T_PAYLOAD) { text_field(p,n,"content",raw(p,ci)); p->i++; }
        else text_field(p,n,"content",lit(""));
        if (!take(p,"#ENDCRYPT"))
            warn(p,"parser.encrypted.unterminated",lit("Expected #ENDCRYPT to close block"),range(p,a,a+1));
        if (ci<p->limit && p->t[ci].tag==T_PAYLOAD) payload(p,n,ci,mode);
        if (d->sources && ci<p->limit && p->t[ci].tag==T_PAYLOAD) {
            Str src=protected_source(d,range(p,a,p->i));
            size_t first=raw(p,a).size,last;
            if (src.size>=first) {
                last=closing_crypt((const unsigned char *)src.data,first,src.size);
                if (first<last && (src.data[first]=='\r'||src.data[first]=='\n')) {
                    if (src.data[first++]=='\r' && first<last && src.data[first]=='\n') first++;
                }
                if (last<src.size && last>first && (src.data[last-1]=='\r'||src.data[last-1]=='\n')) {
                    if (src.data[--last]=='\n' && last>first && src.data[last-1]=='\r') last--;
                }
                text_field(p,n,"content",sub(src,first,last));
            }
        }
        return n;
    }
    if (kind==PP_DEFINE || kind==PP_CONDITIONAL) {
        int def=kind==PP_DEFINE;
        n=pp_named_header(p,a,end,def);
        if (!def) {
            V *yes,*no,*headers=NULL;
            Kind shell=mode==TOP ? N_RuleCheckBlock : N_PropertyBlock;
            int shared_yes,shared_no=0;
            yes=sequence_headers(p,mode,NULL,PP_THEN,&headers); shared_yes=shared_header(p,yes,shell);
            if (take(p,"#ELSE")) {
                p->i=line_end(p,p->i);
                no=sequence_headers(p,mode,NULL,PP_ELSE,&headers); shared_no=shared_header(p,no,shell);
            } else no=list(d);
            expect(p,"#ENDIF"); p->i=line_end(p,p->i);
            field(n,"then_body",yes); field(n,"else_body",no);
            if (shell==N_PropertyBlock) {
                if ((shared_yes || shared_no) && !headers) headers=list(d);
                if (shared_yes) add(d,headers,(V *)svrf_at(yes,0));
                if (shared_no) add(d,headers,(V *)svrf_at(no,0));
                if (headers) {
                    if (open) *open=headers;
                    else complete_headers(p,headers);
                }
            } else if (shared_yes||shared_no) {
                V *rest=sequence(p,RULE,"}",0);
                size_t i,j;
                for (i=0;i<2;i++) if (i ? shared_no : shared_yes) {
                    V *bodylist=get((V *)svrf_at(i ? no : yes,0),"body");
                    for (j=0;j<svrf_count(rest);j++) add(d,bodylist,(V *)svrf_at(rest,j));
                }
                expect(p,"}");
            }
            if (mode==TOP) shared_perc_selection(p,yes,no);
            if (mode==RULE || mode==MACRO || mode==TOP) n=shared_grid_rows(p,n,a);
        }
        return n;
    }
    if (kind==PP_INCLUDE) { p->i=a; return include(p,1,0); }
    if (kind==PP_UNDEFINE) {
        n=directive(p,a,p->i);
        V *args=get(n,"arguments"); int env=take(p,"$");
        if (env || (p->i<end && part(p,p->i))) {
            Str id=p->i<end && part(p,p->i) ? name(p,env) : lit("");
            add(d,args,strv(d,env ? join(d,lit("$"),id) : id));
        }
        while (p->i<end) add(d,args,scalar(p));
        return n;
    }
    if (kind==PP_TERMINATOR) {
        Str message=lit("Unexpected preprocessor terminator");
        warn(p,"parser.preprocessor.unexpected_terminator",message,range(p,a,a+1));
        p->i=end;
        n=make(p,N_ErrorNode,a);
        text_field(p,n,"message",message);
        text_field(p,n,"skipped_text",svrf_source(d,range(p,a,end)));
        return n;
    }
    if (kind==PP_UNKNOWN)
        warn(p,"parser.preprocessor.unknown",lit("Unknown preprocessor directive"),range(p,a,a+1));
    if (kind==PP_OPTIONS && p->i<end && p->t[p->i].tag==T_ID) p->i++;
    n=directive(p,a,p->i);
    if (kind==PP_OPTIONS) {
        while (p->i<end) {
            size_t start=p->i++;
            while (p->i<end && p->t[p->i-1].b.byte==p->t[p->i].a.byte) p->i++;
            add(d,get(n,"arguments"),strv(d,pack(p,start,p->i,0,1,at(p,a,"#USING"))));
        }
    } else while (p->i<end) {
        if (kind==PP_UNKNOWN && at(p,p->i,"(") && p->trace_pairs && closing_bracket(p,p->i)>=p->limit) {
            /* Bound the malformed group before scalar() can read the next statement. */
            size_t stop=unit_end(p,p->i,mode,1);
            if (stop<p->limit) {
                p->window.ceiling=p->limit;
                p->window.claimed=p->recovery_stop=stop;
                syntax_at(p,p->i,lit("Expected ) to close expression"));
            }
        }
        add(d,get(n,"arguments"),scalar(p));
    }
    return n;
}
static size_t ratio_group(const Parser *p,size_t start,size_t depth) {
    const char *close=at(p,start,"[") ? "]" : ")";
    size_t i=start+1;
    if (depth>p->d->options.max_nesting) return start;
    while (i<p->limit) {
        if (at(p,i,close)) return i+1;
        if (at(p,i,"[") || at(p,i,"(")) {
            size_t end=ratio_group(p,i,depth+1);
            if (end==i) return start;
            i=end;
        } else if (at(p,i,"]") || at(p,i,")") || at(p,i,"{") || at(p,i,"}") ||
                   p->t[i].tag==T_PP || p->t[i].tag==T_AT) return start;
        else i++;
    }
    return start;
}
static size_t ratio_piece_end(const Parser *p,size_t a,int names) {
    size_t i=a;
    if (i>=p->limit || !(at(p,a,"[") || at(p,a,"RDB") || at(p,a,"ACCUMULATE") || at(p,a,"BY") ||
        at(p,a,"INSIDE") || (names && (p->t[i].tag==T_ID || p->t[i].tag==T_STR)))) return a;
    while (i<p->limit && p->t[i].tag!=T_NL && p->t[i].tag!=T_PP && p->t[i].tag!=T_AT) {
        if (at(p,i,"[") || at(p,i,"(")) {
            size_t end=ratio_group(p,i,1);
            if (end==i) return a;
            i=end; continue;
        }
        if (at(p,i,"]") || at(p,i,")") || at(p,i,"{") || at(p,i,"}") || at(p,i,"=")) break;
        if (p->t[i].tag==T_ID) {
            int option=at(p,i,"RDB") || at(p,i,"ONLY") || at(p,i,"MAG") || at(p,i,"BY") || at(p,i,"DETAILED") ||
                at(p,i,"MAXIMUM") || at(p,i,"ACCUMULATE") ||
                (at(p,i,"INSIDE") && at(p,i+1,"OF") && at(p,i+2,"LAYER")) ||
                (i>a && ((at(p,i,"OF") && at(p,i-1,"INSIDE")) || (at(p,i,"NET") && at(p,i-1,"BY")))) ||
                (at(p,i,"LAYER") && i>a && (at(p,i-1,"BY") || at(p,i-1,"OF")));
            if (at(p,nonl(p,name_end(p,i)),"=") || rule_brace(p,i)!=SIZE_MAX) break;
            if (!option && (at(p,i,"DVPARAMS") || at(p,i,"NET") || at(p,i,"INSIDE") || starts_line(p,i) || op_start(p,i))) break;
            if (!option && (has(p,i,F_INFIX_BP) || at(p,i,"NOT") || at(p,i,"WITH"))) return a;
        }
        i++;
    }
    return i;
}
static size_t ratio_conditional_end(const Parser *p,size_t start,int names,int formula_only) {
    size_t i=start,depth=0;
    int seen=0,in_arm=0;
    while (i<p->limit) {
        if (condition_open(p,i) || at(p,i,"#ELSE") || at(p,i,"#ENDIF")) {
            if (condition_open(p,i)) {
                if (formula_only && in_arm) return 0;
                depth++;
            } else if (at(p,i,"#ELSE")) in_arm=0;
            else {
                depth--;
                in_arm=1;
            }
            i=line_end(p,i);
            if (!depth) return seen ? i : 0;
        } else if (formula_only) {
            if (in_arm || !at(p,i,"[") || at(p,nonl(p,i+1),"PROPERTY")) return 0;
            i++;
            while (i<p->limit && p->t[i].tag!=T_PP && p->t[i].tag!=T_AT) {
                if (at(p,i,"{") || at(p,i,"}") || at(p,i,"=") || at(p,i,"[")) return 0;
                i++;
                if (at(p,i-1,"]")) break;
            }
            seen=in_arm=1;
        } else {
            size_t end=ratio_piece_end(p,i,names);
            if (end==i) return 0;
            seen=1; i=end;
        }
        i=nonl(p,i);
    }
    return 0;
}
static void ratio_check_formulas(Parser *p,size_t begin,size_t end) {
    /* Validate the arithmetic before retaining the branch text as source clauses.
       On failure the enclosing statement recovers at the matching #ENDIF. */
    Parser view=*p;
    Mark mark=arena_mark(p->d);
    StatementWindow previous=p->window;
    p->i=end;
    p->window.ceiling=p->limit;
    p->window.claimed=end;
    view.limit=end;
    for (size_t i=begin;i<end;i=nonl(&view,view.i)) {
        if (view.t[i].tag==T_PP) view.i=line_end(&view,i);
        else measure_formula(&view,&view,i,0);
    }
    arena_reset(p->d,mark);
    p->window=previous;
}
static int ratio_accumulate_inputs(const Parser *p,size_t count) {
    static const char *const keys[]={"RDB","ACCUMULATE","MAG","BY","DETAILED","MAXIMUM","INSIDE","UNIQUE",NULL};
    size_t i=nonl(p,p->i);
    if (i==p->i) return 0;
    /* Only claim the missing names when a ratio field follows them. */
    for (;count<2;count++) {
        if (!part(p,i) || field_definition(p,i) || measure_key(p,i,keys) ||
            (!at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 0;
        i=nonl(p,name_end(p,i));
    }
    if (condition_open(p,i)) {
        size_t end=ratio_conditional_end(p,i,0,1);
        return end && has(p,nonl(p,end),F_COMPARISON_SYMBOLS);
    }
    return at(p,i,"[") || has(p,i,F_COMPARISON_SYMBOLS);
}
static void attach_ratio_accumulate_tail(Parser *p,V *op) {
    V *args=get(op,"operands"),*mods=get(op,"modifiers"),*bounds=get(op,"constraints");
    size_t count=svrf_count(args);
    if (count<2 && !svrf_count(mods) && !svrf_count(bounds) && ratio_accumulate_inputs(p,count)) {
        for (;count<2;count++) add(p->d,args,expr(p,35,LAYER));
        while (ratio_field(p,mods,bounds,2)) {}
        ((Node *)op)->span.end=p->t[p->i-1].b;
    }
    size_t i=nonl(p,p->i);
    if (count!=2 || svrf_count(mods) || !condition_open(p,i)) return;
    size_t end=ratio_conditional_end(p,i,0,1);
    if (!end) return;
    ratio_check_formulas(p,i,end);
    p->i=i;
    V *choice=preprocessor(p,RATIO_CLAUSE);
    ((Node *)choice)->span=range(p,i,p->i);
    add(p->d,mods,choice);
    if (!svrf_count(bounds) && has(p,nonl(p,p->i),F_COMPARISON_SYMBOLS)) ratio_field(p,mods,bounds,2);
    ((Node *)op)->span.end=p->t[p->i-1].b;
}
static void attach_ratio_tail(Parser *p,V *op) {
    if (equals(svrf_text(get(op,"op")),"NET AREA RATIO ACCUMULATE")) {
        attach_ratio_accumulate_tail(p,op);
        return;
    }
    size_t i,j;
    int names=0;
    V *mods=get(op,"modifiers");
    if (!condition_open(p,nonl(p,p->i))) return;
    for (j=0;j<svrf_count(mods);j++) {
        V *v=(V *)svrf_at(mods,j);
        Str m=is_node(v,N_GeometryOption) ? svrf_text(get(v,"kind")) : svrf_text(v);
        if (is_node(v,N_RatioReport) || equals(m,"RDB") || equals(m,"RDB ONLY") || equals(m,"ACCUMULATE")) names=1;
    }
    while ((i=nonl(p,p->i))<p->limit) {
        V *clause;
        if (condition_open(p,i)) {
            if (!ratio_conditional_end(p,i,names,0)) break;
            p->i=i; clause=preprocessor(p,RATIO_CLAUSE);
            ((Node *)clause)->span=range(p,i,p->i);
        } else {
            size_t end=ratio_piece_end(p,i,names);
            if (end==i) break;
            for (j=i;j<end;j++) if (at(p,j,"RDB") || at(p,j,"ACCUMULATE")) names=1;
            p->i=end; clause=operation_clause(p,i,end);
        }
        add(p->d,mods,clause); ((Node *)op)->span.end=((Node *)clause)->span.end;
    }
}
static V *signed_scalar(Parser *p) {
    if (at(p,p->i,"-")||at(p,p->i,"+")) {
        V *v=expr(p,50,SCALAR); return is_node(v,N_NumberLiteral) ? get(v,"value") : v;
    }
    return scalar(p);
}
static V *group_text(Parser *p) {
    size_t a=p->i++,depth=1;
    while (p->i<p->limit && depth) {
        if (at(p,p->i,"[")) depth++;
        else if (at(p,p->i,"]")) depth--;
        p->i++;
    }
    /* A generic directive does not own the grammar inside its brackets. */
    return strv(p->d,verbatim_source(p->d,range(p,a,p->i)));
}
static V *device_layer(Parser *p) {
    size_t start=p->i;
    Str id=name(p,0);
    return located_str(p->d,id,range(p,start,p->i));
}
static void device_layers(Parser *p,V *layers) {
    do { add(p->d,layers,device_layer(p)); }
    while (part(p,p->i) && !device_option(p,p->i) && !at(p,p->i,"CMACRO"));
}
static V *swap_pins(Parser *p,const char *close) {
    V *pins=list(p->d);
    add(p->d,pins,strv(p->d,name(p,0))); add(p->d,pins,strv(p->d,name(p,0)));
    while (!take(p,close)) add(p->d,pins,strv(p->d,name(p,0)));
    return pins;
}
static V *macro_name(Parser *p) {
    size_t a=p->i;
    Str id=name(p,0); Span span=range(p,a,p->i); Str raw=svrf_source(p->d,span);
    return equal(id,raw) ? located_str(p->d,id,span) : spelled_str(p->d,id,raw,span,p->t[a].tag==T_STR);
}
static const MacroSignature *lookup_macro_signature(Parser *p,Str id) {
    Str key=upper(p->d,id);
    for (MacroSignature *m=p->signatures;m;m=m->next) if (equal(m->name,key)) return m;
    return NULL;
}
static size_t macro_arity(Parser *p,V *name_value) {
    const MacroSignature *m=lookup_macro_signature(p,svrf_text(name_value));
    return m ? m->count : SIZE_MAX;
}
int macro_density_shape(Parser *p,size_t callee) {
    if (!p->signatures || !macro_call_starts(p,callee)) return -1;
    callee=nonl(p,callee);
    size_t end=name_end(p,callee);
    const MacroSignature *m=lookup_macro_signature(p,pack(p,callee,end,0,1,1));
    return m ? m->density : -1;
}
static int density_macro_body(Parser *p,V *body) {
    int options=0,unknown=0;
    V *more=NULL;
    for (;;) {
        for (size_t i=0;i<svrf_count(body);i++) {
            V *n=(V *)svrf_at(body,i);
            if (is_node(n,N_DensityOptions)) {
                options=1;
                V *opts=get(n,"modifiers");
                for (size_t j=0;j<svrf_count(opts);j++) if (is_node(svrf_at(opts,j),N_MacroCall)) {
                    const MacroSignature *m=lookup_macro_signature(p,svrf_text(svrf_field(svrf_at(opts,j),"name")));
                    if (m && !m->density) return 0;
                    unknown|=!m || m->density<0;
                }
            } else if (is_node(n,N_MacroCall)) {
                const MacroSignature *m=lookup_macro_signature(p,svrf_text(get(n,"name")));
                if (m && !m->density) return 0;
                options|=m && m->density>0;
                unknown|=!m || m->density<0;
            } else if (is_node(n,N_IfDef) || is_node(n,N_IfDefExp) ||
                       (is_node(n,N_EncryptedBlock) && equals(svrf_text(get(n,"parse_status")),"plaintext"))) {
                if (!more) more=list(p->d);
                if (is_node(n,N_EncryptedBlock)) add(p->d,more,get(n,"body"));
                else { add(p->d,more,get(n,"then_body")); add(p->d,more,get(n,"else_body")); }
            } else return 0;
        }
        if (!svrf_count(more)) break;
        body=((List *)more)->items[--((List *)more)->n];
    }
    return options && !unknown ? 1 : -1;
}
static int macro_newline_field(const Parser *p,size_t i,int name_only,int inline_call) {
    if (part(p,i))
        return !field_starts_statement(p,i) && (inline_call || !infix_line(p,i));
    return !name_only && (at(p,i,"(") || ((at(p,i,"+") || at(p,i,"-")) &&
           i+1<p->limit && p->t[i+1].tag==T_NUM));
}
int macro_call_starts(const Parser *p,size_t i) {
    if (p->t[i].tag!=T_NL) return part(p,i);
    Parser view;
    statement_lookahead(p,&view);
    return macro_newline_field(&view,nonl(&view,i),1,0);
}
static V *macro_callee(Parser *p) {
    if (p->t[p->i].tag==T_NL) {
        Parser view; size_t i=field_peek(p,&view);
        if (macro_newline_field(&view,i,1,0)) {
            claim_token(p,&view,name_end(&view,i)-1); p->i=i;
        }
    }
    return macro_name(p);
}
static int device_macro_swap_at(const Parser *p,size_t i) {
    return at(p,i,"(") && at(p,i+1,"[");
}
static void check_macro_group(Parser *p,const Parser *view,size_t start,const char *message) {
    size_t i,depth=1;
    for (i=start+1;i<view->limit;i++) {
        Tag tag=view->t[i].tag;
        if (tag==T_PP || tag==T_AT || at(view,i,"{") || at(view,i,"}") ||
            at(view,i,"[") || at(view,i,"]") || at(view,i,"=") || field_definition(view,i)) break;
        if (at(view,i,"(")) depth++;
        else if (at(view,i,")") && !--depth) return;
    }
    /* Include the confirmed prefix in recovery, without skipping the fence. */
    p->window.claimed=i;
    p->recovery_stop=i;
    syntax_at(p,i,lit(message));
}
static V *macro_argument(Parser *p,int group_checked) {
    size_t a=p->i;
    if (take(p,"(")) {
        if (!group_checked) check_macro_group(p,p,a,"Expected ')' after macro numeric expression");
        p->d->semantic_features|=HAS_MACRO_NUMBERS;
        p->i=nonl(p,p->i); V *value=expr(p,0,SCALAR);
        p->i=nonl(p,p->i); expect(p,")");
        V *arg=node(p->d,N_MacroNumericArgument,range(p,a,p->i)); field(arg,"expression",value); return arg;
    }
    if (p->t[a].tag==T_ID) {
        V *id=macro_name(p),*ref=node(p->d,N_LayerRef,range(p,a,p->i));
        field(ref,"name",id); return ref;
    }
    return expr(p,50,SCALAR);
}
static V *cmacro_argument(Parser *p) {
    size_t a=p->i;
    V *left=macro_argument(p,0);
    size_t op=p->i;
    /* Only a contiguous name +/- literal is one actual; leave spaced signs alone. */
    if (!is_node(left,N_LayerRef) || op+1>=p->limit || (!at(p,op,"+") && !at(p,op,"-")) ||
        p->t[op+1].tag!=T_NUM || p->t[op-1].b.byte!=p->t[op].a.byte ||
        p->t[op].b.byte!=p->t[op+1].a.byte) return left;
    p->i++;
    V *right=macro_argument(p,0);
    Span span=range(p,a,p->i);
    V *value=node(p->d,N_BinaryOp,span),*arg=node(p->d,N_MacroNumericArgument,span);
    field(value,"op",strv(p->d,raw(p,op)));
    field(value,"left",left); field(value,"right",right);
    field(arg,"expression",value);
    p->d->semantic_features|=HAS_MACRO_NUMBERS;
    return arg;
}
static Str device_layer_name(Parser *p) {
    Parser view;
    expect(p,"<");
    size_t i=field_peek(p,&view);
    if (!part(&view,i) || field_definition(&view,i)) field_fail(p,lit("Expected a device auxiliary layer"),i);
    claim_token(p,&view,i); p->i=i;
    Str id=name(p,0);
    if (!field_take(p,">")) field_fail(p,lit("Expected '>' after device auxiliary layer"),SIZE_MAX);
    return id;
}
static V *debug_instance(Parser *p) {
    size_t a=p->i;
    Str digits=a<p->limit && p->t[a].tag==T_NUM ? layer_digits(raw(p,a)) : lit("");
    if (!digits.size) field_fail(p,lit("Expected a nonnegative DEBUG instance number"),SIZE_MAX);
    p->i++;
    V *n=make(p,N_NumberLiteral,a);
    field(n,"value",numv(p->d,digits));
    return n;
}
V *device_debug(Parser *p,int annotation) {
    size_t a=p->i++;
    V *debug=make(p,N_DeviceDebug,a),*ranges=array_field(p->d,debug,"ranges");
    if (!annotation && take(p,"CELL")) {
        expect(p,"=");
        size_t i=p->i;
        Str id=name(p,1);
        V *cell=make(p,N_StringLiteral,i);
        text_field(p,cell,"value",id); field(debug,"cell",cell);
    }
    for (;;) {
        V *low=debug_instance(p),*high=NULL;
        if (take(p,"-")) {
            high=debug_instance(p);
            Str x=svrf_text(get(low,"value")),y=svrf_text(get(high,"value"));
            if (x.size>y.size || (x.size==y.size && memcmp(x.data,y.data,x.size)>=0))
                field_fail(p,lit("DEBUG instance ranges must increase"),p->i-1);
        }
        add(p->d,ranges,pair(p->d,low,high));
        if (!take(p,",")) break;
        p->i=nonl(p,p->i);
    }
    ((Node *)debug)->span=range(p,a,p->i);
    return debug;
}
static V *device_program(Parser *p,size_t a,int annotation) {
    V *n=make(p,N_PropertyBlock,a),*keys=array_field(p->d,n,"properties"),*controls=array_field(p->d,n,"controls");
    if (annotation && take(p,"]")) {
        array_field(p->d,n,"body");
        ((Node *)n)->span=range(p,a,p->i);
        return n;
    }
    while (at(p,p->i,"DEBUG")) {
        add(p->d,controls,device_debug(p,annotation));
        p->i=nonl(p,p->i);
    }
    while (annotation && take(p,"SELECT")) {
        size_t b=p->i-1;
        V *select=make(p,N_DeviceSelect,b),*layers=array_field(p->d,select,"layers");
        do {
            size_t i=nonl(p,p->i); p->i=i;
            if (field_definition(p,i) || at(p,i,"PROPERTY")) field_fail(p,lit("Expected a device selection layer"),i);
            Str id=name(p,0);
            V *ref=make(p,N_LayerRef,i);
            text_field(p,ref,"name",id); add(p->d,layers,ref);
        } while (take(p,","));
        ((Node *)select)->span=range(p,b,p->i);
        add(p->d,controls,select);
        p->i=nonl(p,p->i);
    }
    if (!take(p,"PROPERTY")) field_fail(p,lit("Expected PROPERTY at the start of a device program"),p->i);
    do {
        p->i=nonl(p,p->i);
        if (p->i>=p->limit || (p->t[p->i].tag!=T_ID && p->t[p->i].tag!=T_STR) || field_definition(p,p->i))
            field_fail(p,lit("Expected a property name"),p->i);
        add(p->d,keys,strv(p->d,name(p,0)));
    } while (take(p,","));
    field(n,"body",property_body(p));
    ((Node *)n)->span=range(p,a,p->i);
    return n;
}
V *device_specification(Parser *p,int annotation) {
    size_t a=p->i;
    p->i=nonl(p,a+1);
    if (annotation || at(p,p->i,"PROPERTY") || at(p,p->i,"DEBUG") || at(p,p->i,"SELECT"))
        return device_program(p,a,annotation);
    V *params=make(p,N_DeviceParameters,a),*values=array_field(p->d,params,"values");
    for (;;) {
        size_t i=nonl(p,p->i);
        p->i=i;
        if (svrf_count(values) && take(p,"]")) break;
        if (field_definition(p,i)) field_fail(p,lit("Expected ']' after device parameters"),i);
        V *value;
        if (i<p->limit && p->t[i].tag==T_ID && !field_starts_statement(p,i)) {
            Str id=name(p,0);
            value=make(p,N_LayerRef,i);
            text_field(p,value,"name",id);
        } else {
            int negative=take(p,"-");
            if (!negative) take(p,"+");
            if (p->i>=p->limit || p->t[p->i].tag!=T_NUM)
                field_fail(p,lit("Expected a numeric device parameter"),p->i);
            Str number=raw(p,p->i++);
            if (negative) number=join(p->d,lit("-"),number);
            value=make(p,N_NumberLiteral,i);
            field(value,"value",numv(p->d,number));
        }
        add(p->d,values,value);
    }
    ((Node *)params)->span=range(p,a,p->i);
    return params;
}
/* Parse programs outside the simple statement window, just like standalone
   property blocks. Only layers after the specification are annotation inputs. */
static void device_property_tail(Parser *p,V *n) {
    V *layers=array_field(p->d,n,"annotation_layers");
    size_t i=nonl(p,p->i);
    if (!at(p,i,"[")) return;
    p->i=i;
    field(n,"property_specification",device_specification(p,0));
    while (at(p,(i=nonl(p,p->i)),"<")) {
        p->i=i;
        Str id=device_layer_name(p);
        V *ref=make(p,N_LayerRef,i);
        text_field(p,ref,"name",id);
        add(p->d,layers,ref);
    }
    if (at(p,i,"[")) {
        if (!svrf_count(layers)) field_fail(p,lit("Expected annotation layers before device annotation program"),i);
        p->i=i;
        field(n,"annotation_program",device_specification(p,1));
    }
}
static V *device(Parser *p,size_t a) {
    Doc *d=p->d;
    V *n=make(p,N_Device,a),*pins=array_field(d,n,"pins"),*aux=array_field(d,n,"aux_layers");
    V *args=array_field(d,n,"cmacro_args"),*options=array_field(d,n,"netlist_options");
    V *text_layers=array_field(d,n,"text_property_layers");
    V *swaps=array_field(d,n,"swap_lists");
    int in_macro=0; size_t arity=SIZE_MAX;
    if (p->i<p->limit && (p->t[p->i].tag==T_ID || p->t[p->i].tag==T_STR)) {
        Str first=name(p,0);
        if (take(p,"(")) { text_field(p,n,"device_type",first); text_field(p,n,"device_name",name(p,0)); expect(p,")"); }
        else text_field(p,n,"device_name",first);
    }
    size_t seed_start=p->i;
    Str seed=part(p,p->i) ? name(p,0) : lit("");
    field(n,"seed_layer",located_str(d,seed,range(p,seed_start,p->i)));
    for (;;) {
        if (p->t[p->i].tag==T_NL) {
            Parser view; size_t i=field_peek(p,&view);
            if (!at(&view,i,"<") && !device_option(&view,i) && !(get(n,"cmacro") && device_macro_swap_at(&view,i)) &&
                !(in_macro && arity!=SIZE_MAX && svrf_count(args)<arity && macro_newline_field(&view,i,0,0))) break;
            claim_token(p,&view,i); p->i=i;
        }
        if (p->i>=p->limit || at(p,p->i,"[") || field_definition(p,p->i) || (at(p,p->i,"CMACRO") && get(n,"cmacro"))) break;
        if (device_option(p,p->i) && take(p,"BY")) { text_field(p,n,"connection_mode",spelling(p,p->i++)); in_macro=0; }
        else if (device_option(p,p->i) && take(p,"TEXT")) {
            int model=at(p,p->i,"MODEL"); p->i+=2; in_macro=0;
            if (model) field(n,"text_model_layer",device_layer(p));
            else device_layers(p,text_layers);
        }
        else if (take(p,"TEMPLATE")) { text_field(p,n,"template",name(p,1)); in_macro=0; }
        else if (take(p,"SIGNATURE")) {
            V *value=NULL,*layers=list(d);
            if (!take(p,"?")) {
                if (p->i>=p->limit || p->t[p->i].tag!=T_STR) syntax(p,"Expected a signature string or '?'");
                value=strv(d,spelling(p,p->i++));
            }
            device_layers(p,layers); field(n,"signature",pair(d,value,layers)); in_macro=0;
        }
        else if ((!in_macro || svrf_count(args)>=arity || at(p,p->i+1,"[")) && take(p,"(")) {
            in_macro=0;
            if (at(p,p->i,"[")) {
                V *group=list(d);
                while (take(p,"[")) add(d,group,swap_pins(p,"]"));
                expect(p,")"); add(d,swaps,group);
            } else add(d,swaps,swap_pins(p,")"));
        }
        else if (take(p,"CMACRO")) {
            V *id=macro_callee(p); field(n,"cmacro",id); arity=macro_arity(p,id); in_macro=1;
        }
        else if (at(p,p->i,"NETLIST") && (at(p,p->i+1,"ELEMENT")||at(p,p->i+1,"MODEL"))) {
            V *key,*value;
            p->i++; key=strv(d,spelling(p,p->i++)); value=strv(d,name(p,1)); add(d,options,pair(d,key,value)); in_macro=0;
        } else if (at(p,p->i,"<")) {
            size_t start=p->i;
            Str id=device_layer_name(p);
            add(d,aux,located_str(d,id,range(p,start,p->i))); in_macro=0;
        } else if (in_macro) {
            if (at(p,p->i,"(")) add(d,args,macro_argument(p,0));
            else if (p->t[p->i].tag==T_ID || p->t[p->i].tag==T_STR) add(d,args,macro_name(p));
            else {
                size_t first=p->i; V *v=(at(p,first,"!") || at(p,first,"~")) ? macro_argument(p,0) : signed_scalar(p);
                add(d,args,locate_scalar(d,v,range(p,first,p->i)));
            }
        }
        else {
            V *pin=device_layer(p),*role=NULL;
            if (at(p,p->i,"(") && part(p,p->i+1) && at(p,nonl(p,name_end(p,p->i+1)),")")) {
                p->i++; role=strv(d,name(p,0)); p->i=nonl(p,p->i); expect(p,")");
            }
            add(d,pins,pair(d,pin,role));
        }
    }
    return n;
}
V *macro_invocation(Parser *p,int inline_call) {
    return macro_invocation_until(p,inline_call,NULL);
}
V *macro_invocation_until(Parser *p,int inline_call,int (*stop)(const Parser *,size_t)) {
    Doc *d=p->d;
    size_t a=p->i++;
    int f=at(p,a,"FMACRO");
    size_t prev=a;
    while (prev && p->t[prev-1].tag==T_NL) prev--;
    int assignment_rhs=prev && at(p,prev-1,"=");
    V *n=make(p,N_MacroCall,a),*args=array_field(d,n,"arguments");
    text_field(p,n,"kind",spelling(p,a)); field(n,"name",macro_callee(p));
    size_t arity=!f && inline_call ? macro_arity(p,get(n,"name")) : SIZE_MAX;
    int searched=inline_call;
    if (f) {
        Parser view; size_t i=field_peek(p,&view);
        if (!at(&view,i,"(")) syntax(p,"FMACRO requires a parenthesized argument list");
        check_macro_group(p,&view,i,"Expected ')' after FMACRO arguments");
        claim_token(p,&view,i); p->i=i+1;
    }
    for (;;) {
        if (p->t[p->i].tag==T_NL && !f) {
            Parser view; size_t i=field_peek(p,&view);
            if (!macro_newline_field(&view,i,0,inline_call) || (stop && stop(&view,i)) ||
                (inline_call && (at(&view,i,"DVPARAMS") || at(&view,i,"RDB") ||
                                 at(&view,i,"SELECTED") || at(&view,i,"INVALID")))) break;
            if (!searched) { arity=macro_arity(p,get(n,"name")); searched=1; }
            if (arity==SIZE_MAX || svrf_count(args)>=arity) break;
            /* Claim only the next actual while a declared slot is still empty. */
            claim_token(p,&view,i); p->i=i;
        }
        if (p->i>=p->limit || (f ? at(p,p->i,")") : field_definition(p,p->i))) break;
        if (f && (take(p,",")||p->t[p->i].tag==T_NL)) { p->i=nonl(p,p->i); continue; }
        if (!f && stop && stop(p,p->i)) break;
        if (!f && inline_call && ((!assignment_rhs && svrf_count(args)==arity) || ((arity==SIZE_MAX ? svrf_count(args)>0 : svrf_count(args)>=arity) &&
            has(p,p->i,F_INFIX_BP|F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS)) || p->t[p->i].tag==T_NL || at(p,p->i,")") || at(p,p->i,"]") ||
            at(p,p->i,"DVPARAMS") || at(p,p->i,"RDB") || at(p,p->i,"SELECTED") || at(p,p->i,"INVALID"))) break;
        add(d,args,f ? macro_argument(p,1) : cmacro_argument(p));
    }
    if (f) expect(p,")");
    ((Node *)n)->span=range(p,a,p->i); return n;
}
static V *located_layer(Parser *p,Str id,size_t arg) {
    V *value=located_str(p->d,id,range(p,arg,p->i));
    if (p->i==arg+1 && p->t[arg].tag==T_STR && layer_digits(id).size) ((Atom *)value)->quoted=1;
    return value;
}
static V *layer_definition(Parser *p,size_t a) {
    Doc *d=p->d; Parser view;
    /* The required name may be an alias such as DEV on this line. */
    operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (!part(&view,i) || field_definition(&view,i) || (i!=p->i && field_starts_statement(&view,i)))
        field_fail(p,lit("Expected an original layer name"),i);
    size_t end=name_end(&view,i);
    claim_token(p,&view,end-1); p->i=i;
    V *n=make(p,N_LayerDef,a),*members=array_field(d,n,"numbers"); Str id=name(p,0);
    field(n,"name",p->t[i].tag==T_STR && p->i==i+1 ? quotedv(d,id) : strv(d,id));
    for (;;) {
        i=field_peek(p,&view);
        if (i>=view.limit || field_definition(&view,i) || (i!=p->i && infix_line(&view,i))) break;
        V *v;
        if (at(&view,i,"+") || at(&view,i,"-")) {
            size_t j=nonl(&view,i+1);
            if (j>=view.limit || view.t[j].tag!=T_NUM || field_definition(&view,j))
                field_fail(p,lit("Expected an integer after the layer number sign"),i);
            Str val=raw(&view,j),digits=layer_digits(val);
            if (at(&view,i,"-") && !equals(digits,"0")) val=join(d,lit("-"),val);
            claim_token(p,&view,j); p->i=j+1; v=numv(d,val);
        } else if (part(&view,i)) {
            end=name_end(&view,i);
            if (i!=p->i && end<view.limit && (at(&view,end,"?") || at(&view,end,"*") ||
                at(&view,end,"/") || has(&view,end,F_COMPARISON_SYMBOLS))) break;
            if (view.t[i].tag==T_ID && end==i+1 && field_starts_statement(&view,i)) break;
            claim_token(p,&view,end-1); p->i=i;
            v=end>i+1 ? strv(d,name(p,0)) : scalar(p);
        } else {
            if ((at(&view,i,"(") || at(&view,i,"[")) && (i==p->i || !svrf_count(members)))
                field_fail(p,lit("Expected an original layer number or name"),i);
            break;
        }
        Str digits=svrf_typeof(v)==SVRF_NUMBER ? layer_digits(svrf_text(v)) : lit("");
        if (!digits.size || !in_layer_range(digits)) v=locate_scalar(d,v,range(p,i,p->i));
        add(d,members,v);
    }
    return n;
}
static V *connect_statement(Parser *p,size_t a) {
    Doc *d=p->d; V *n=make(p,N_Connect,a),*layers=array_field(d,n,"layers");
    int soft=at(p,a,"SCONNECT");
    field(n,"soft",boolv(soft)); field(n,"abut_also",boolv(0));
    unsigned seen=0; size_t i;
    while ((i=nonl(p,p->i))<p->limit) {
        unsigned flag=connect_option(p,i);
        size_t arg=flag ? nonl(p,i+1) : i;
        if (flag&seen) syntax_at(p,i,join(d,lit("Duplicate connectivity option "),spelling(p,i)));
        if (!flag && seen && (soft || seen!=CN_BY)) syntax_at(p,i,lit("Unexpected layer after connectivity option"));
        seen|=flag;
        if (flag==CN_ABUT) {
            if (!at(p,arg,"ALSO")) syntax_at(p,i,lit("Expected ALSO after ABUT"));
            field(n,"abut_also",boolv(1)); p->i=arg+1; continue;
        }
        size_t sep=nonl(p,name_end(p,arg));
        if (!part(p,arg) || at(p,sep,":") || at(p,sep,"::") || (flag && connect_option(p,arg)))
            syntax_at(p,arg<p->limit ? arg : i,lit("Expected a name"));
        if (flag==CN_BY && svrf_count(layers)<2) syntax_at(p,i,lit("Expected at least two layers before BY"));
        p->i=arg; Str id=name(p,flag==CN_LINK);
        if (!id.size) syntax_at(p,arg,lit("Expected a nonempty connectivity name"));
        if (flag==CN_LINK) text_field(p,n,"link_name",id);
        else {
            V *value=located_layer(p,id,arg);
            if (flag==CN_BY) field(n,"via_layer",value);
            else add(d,layers,value);
        }
    }
    return n;
}
static int expression_slice(const Parser *p,size_t a) {
    if (part(p,a) && nonl(p,name_end(p,a))>=p->limit) return 1;
    for (size_t i=a;i<p->limit && p->t[i].tag!=T_AT && p->t[i].tag!=T_PP;i++) {
        if (at(p,i,"]")||at(p,i,"}")) break;
        if (has(p,i,F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS|PREFIX_FLAGS) || (i>a && has(p,i,F_INFIX_BP)) ||
            at(p,i,"?")||at(p,i,":")||at(p,i,"=")) return 1;
    }
    return 0;
}

static int device_declaration(const Parser *p,Mode mode,size_t a) {
    /* Only in a rule body may LAYER on the next line complete the operation. */
    return at(p,a,"DEVICE") && !at(p,mode==RULE ? nonl(p,a+1) : a+1,"LAYER");
}
static V *simple(Parser *p,Mode mode,size_t a) {
    Doc *d=p->d;
    V *n,*v;
    size_t j=nonl(p,name_end(p,a)),i;
    int assign=at(p,j,"="),fixed=at(p,a,"SNAP") && at(p,a+1,"OFFGRID");
    if (assign) {
        n=make(p,N_LayerAssignment,a); text_field(p,n,"name",name(p,0)); p->i=nonl(p,j+1);
        if (p->i<p->limit) {
            V *rhs=expr(p,0,mode==PROPERTY ? SCALAR : LAYER);
            field(n,"expression",rhs);
            if (is_node(rhs,N_LayerRef) || is_node(rhs,N_StringLiteral)) d->semantic_features|=NEED_SELECTION_LAYER_KIND;
        }
        else warn(p,"parser.assignment.empty",join(d,lit("Empty assignment for "),svrf_text(get(n,"name"))),range(p,a,a+1));
        return n;
    }
    if (p->t[a].tag==T_ID && name_end(p,a)>a+1) {
        if (mode==TOP && !expression_slice(p,a)) goto unrecognized;
        return expr(p,0,mode==PROPERTY ? SCALAR : LAYER);
    }
    if (mode==MACRO && (n=density_fragment(p))) return n;
    if ((mode==RULE || mode==MACRO) && at(p,a,"RDB") && infix_line(p,a)) return expr(p,0,LAYER);
    if (mode!=PROPERTY) {
        size_t end=a; const ManualCommand *m=manual_at(p,a,&end);
        if (m && m->route==M_OPERATION) return expr(p,0,LAYER);
    }
    if (at(p,a,"INCLUDE")) return include(p,0,0);
    p->i++;
    if (mode==TOP && at(p,a,"LAYER") && !fixed) {
        if ((n=try_layer_map(p,a))) return n;
        return layer_definition(p,a);
    }
    if (at(p,a,"VARIABLE")) {
        int env;
        n=make(p,N_VariableDef,a); text_field(p,n,"name",name(p,0)); v=array_field(d,n,"values");
        env=take(p,"ENVIRONMENT"); field(n,"environment",boolv(env));
        while (!env && p->i<p->limit) {
            if ((mode==RULE || mode==MACRO) && at(p,p->i,"VARIABLE") && part(p,p->i+1)) break;
            if (at(p,p->i,"INCLUDE")) add(d,v,include(p,0,1));
            else add(d,v,expr(p,0,SCALAR));
        }
        return n;
    }
    if (mode==TOP && (at(p,a,"SCONNECT")||at(p,a,"CONNECT"))) return connect_statement(p,a);
    if (at(p,a,"TRACE")) return trace_property(p,a);
    if ((mode==TOP||mode==MACRO) && at(p,a,"GROUP")) return rule_group(p,a);
    if (at(p,a,"ATTACH")) {
        n=make(p,N_Attach,a);
        for (i=0;i<2;i++) {
            const char *key=i ? "net" : "layer";
            size_t arg=nonl(p,p->i);
            if (arg>=p->limit) { text_field(p,n,key,lit("")); continue; }
            size_t end=name_end(p,arg),next=nonl(p,end);
            if (!part(p,arg) || at(p,next,":") || at(p,next,"::")) syntax_at(p,arg,lit("Expected two ATTACH layer operands"));
            if (end==arg+1 && p->t[arg].tag==T_NUM && !layer_digits(raw(p,arg)).size)
                syntax_at(p,arg,lit("Expected an integer ATTACH layer number"));
            p->i=arg; Str value=name(p,0); field(n,key,located_layer(p,value,arg));
        }
        i=nonl(p,p->i);
        if (i<p->limit) syntax_at(p,i,lit("Expected two ATTACH layer operands"));
        return n;
    }
    if (at(p,a,"CMACRO")||at(p,a,"FMACRO")) { p->i=a; return macro_invocation(p,0); }
    if (device_declaration(p,mode,a)) return device(p,a);
    if (at(p,a,"TITLE")) {
        n=directive(p,a,a+1);
        p->i=a+1;
        if (p->i<p->limit) {
            if (!part(p,p->i)) syntax(p,"Expected a title string");
            add(d,get(n,"arguments"),scalar(p));
            if (p->i<p->limit && !field_starts_statement(p,p->i))
                syntax(p,"Expected exactly one title string");
        }
        return n;
    }
    if (fixed || (has(p,a,F_DIRECTIVE_HEAD) && !has(p,a,PREFIX_FLAGS) && !(mode!=TOP && (at(p,a,"LAYER")||at(p,a,"CONNECT")||at(p,a,"SCONNECT")))) ||
        (at(p,a,"FLATTEN") && (at(p,a+1,"CELL")||at(p,a+1,"INSIDE"))) || has(p,a,F_SIMPLE_KEYWORD_DIRECTIVES) || at(p,a,"RDB") ||
        at(p,a,"POLYGON")||at(p,a,"TVF")||at(p,a,"DVPARAMS")||at(p,a,"ACTION")||at(p,a,"ANCHOR")) {
        if (fixed) p->i++;
        else if (!at(p,a,"POLYGON") && !at(p,a,"RDB") && !has(p,a,F_SIMPLE_KEYWORD_DIRECTIVES)) {
            while (has(p,p->i,F_DIRECTIVE_SECONDARY_WORDS) &&
                   !at(p,p->i+1,":") && !at(p,p->i+1,"::")) p->i++;
        }
        n=directive(p,a,p->i); v=get(n,"arguments");
        while (p->i<p->limit) {
            if (p->t[p->i].tag==T_NL) { p->i++; continue; }
            add(d,v,(fixed||at(p,a,"POLYGON")) ? signed_scalar(p) : at(p,p->i,"[") ? group_text(p) : scalar(p));
        }
        return n;
    }
    p->i=a;
    if ((mode==TOP || mode==RULE || mode==MACRO) && p->nselections && has(p,a,F_SELECTION_START|F_COMPARISON_SYMBOLS)) {
        Parser view; operation_lookahead(p,&view);
        if (selection_primary(&view,a,0)!=SIZE_MAX) return expr(p,0,LAYER);
    }
    if ((mode==TOP || mode==RULE || mode==MACRO) && p->nneighbors &&
        (has(p,a,F_NEIGHBOR_START|F_COMPARISON_SYMBOLS) || (mode==TOP && p->t[a].tag==T_ID))) {
        Parser view; operation_lookahead(p,&view);
        if (neighbor_primary(&view,a,0)!=SIZE_MAX &&
            (has(p,a,F_NEIGHBOR_START|F_COMPARISON_SYMBOLS) || !field_starts_statement(&view,a))) return expr(p,0,LAYER);
    }
    if (mode!=PROPERTY && has(p,a,F_COMPARISON_SYMBOLS) && later_and(p,a)!=SIZE_MAX) return expr(p,0,LAYER);
    if (has(p,a,F_COMPARISON_SYMBOLS)) {
        Parser view; operation_lookahead(p,&view);
        if (width_primary(&view,a,0)!=SIZE_MAX) return expr(p,0,LAYER);
    }
    if (mode==TOP && has(p,a,F_EXTENTS_WORD) && !at(p,a,"EXTENTS") && extents_primary(p,a,0)!=SIZE_MAX)
        return expr(p,0,LAYER);
    if (mode==TOP && has(p,a,F_DIRECTIONAL_SIZE_WORD) && !at(p,a,"GROW") && !at(p,a,"SHRINK") &&
        directional_size_primary(p,a,0)!=SIZE_MAX) return expr(p,0,LAYER);
    if (mode==TOP && has(p,a,F_PUSH_WORD) && push_primary(p,a,0)!=SIZE_MAX) return expr(p,0,LAYER);
    if (mode==TOP && can_expr(p,a) && expression_slice(p,a)) return expr(p,0,LAYER);
unrecognized:
    if (mode==TOP || !can_expr(p,a)) {
        Str skipped=pack(p,a,p->limit,1,0,0),shortened=sub(skipped,0,skipped.size<80 ? skipped.size : 80);
        Str msg=join(d,lit("Skipped unrecognized content: "),shortened);
        char prefix[100];
        int len=snprintf(prefix,sizeof(prefix),"L%zu:%zu: ",p->t[a].a.line,p->t[a].a.column);
        warn(p,"parser.unrecognized_statement",msg,range(p,a,a+1));
        p->i=p->limit; n=make(p,N_ErrorNode,a);
        text_field(p,n,"message",join(d,(Str){prefix,(size_t)len},msg)); text_field(p,n,"skipped_text",skipped); return n;
    }
    return expr(p,0,mode==PROPERTY ? SCALAR : LAYER);
}
static V *statement(Parser *p,Mode mode,size_t a,V **headers);
static V *if_condition(Parser *p,Mode mode) {
    Mode previous=p->window.mode;
    p->window.mode=mode;
    p->i=nonl(p,p->i);
    if (mode==PROPERTY && !at(p,p->i,"("))
        field_fail(p,lit("Expected '(' after property IF"),p->i);
    int grouped=take(p,"(");
    p->i=nonl(p,p->i);
    V *condition=expr(p,0,SCALAR);
    p->window.mode=previous;
    if (grouped) { p->i=nonl(p,p->i); expect(p,")"); }
    return condition;
}
static V *if_block(Parser *p,Mode mode) {
    V *body;
    p->i=nonl(p,p->i);
    if (mode==PROPERTY && !at(p,p->i,"{")) {
        size_t start=p->i;
        if (!at(p,start,"IF") && !(part(p,start) && at(p,nonl(p,name_end(p,start)),"=")))
            field_fail(p,lit("Expected an assignment, IF or compound statement"),start);
        enter(p);
        V *branch=statement(p,mode,start,NULL);
        leave(p);
        ((Node *)branch)->span=range(p,start,p->i);
        body=list(p->d); add(p->d,body,branch);
        return body;
    }
    expect(p,"{"); body=sequence(p,mode,"}",0); expect(p,"}"); return body;
}
static V *simple_unit(Parser *p,Mode mode,size_t a,int expression) {
    StatementWindow previous=p->window;
    size_t ceiling=p->limit,end=unit_end(p,a,mode,expression);
    V *n;
    p->limit=end>a ? end : a+1;
    p->window=(StatementWindow){p->limit,ceiling,0,mode,expression};
    n=simple(p,mode,a);
    p->window=previous; p->limit=ceiling;
    return n;
}
static void dictionary_group(Parser *p,int braced) {
    const char *close=at(p,p->i,"[") ? "]" : at(p,p->i,"{") ? "}" : ")";
    enter(p); p->i++;
    while (p->i<p->limit && !at(p,p->i,close)) {
        if (at(p,p->i,"(") || at(p,p->i,"[") || (braced && at(p,p->i,"{"))) dictionary_group(p,braced);
        else if (at(p,p->i,"]") || at(p,p->i,")") || at(p,p->i,"{") || at(p,p->i,"}") || p->t[p->i].tag==T_PP)
            syntax(p,"Mismatched directive argument delimiter");
        else p->i++;
    }
    expect(p,close); leave(p);
}
size_t compact_field_end(const Parser *p,size_t start,int path) {
    size_t i=start+1; int braced=0;
    while (i<p->limit && p->t[i].a.byte==p->t[i-1].b.byte) {
        if (at(p,i,"{") && at(p,i-1,"$")) braced=1;
        else if (braced && at(p,i,"}")) braced=0;
        else if (p->t[i].tag!=T_ID && p->t[i].tag!=T_NUM && !(p->t[i].tag==T_SYM &&
            (at(p,i,".")||at(p,i,"/")||at(p,i,"\\")||at(p,i,":")||at(p,i,"::")||at(p,i,"$")||
             at(p,i,"-")||at(p,i,"+")||at(p,i,"~")||at(p,i,"?")||at(p,i,"*")||(path && at(p,i,"%"))))) break;
        i++;
    }
    return i;
}
Tolerance geometry_tolerance(const V *n) {
    const V *k=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(k,0)),"DRC") || !equals(svrf_text(svrf_at(k,1)),"TOLERANCE")) return TOL_NONE;
    Str which=svrf_text(svrf_at(k,2));
    if (svrf_count(k)==3 && equals(which,"LENGTH")) return TOL_ANGLE;
    Str suffix=svrf_text(svrf_at(k,3));
    if (equals(which,"FACTOR")) {
        if (svrf_count(k)==3 || (svrf_count(k)==4 && equals(suffix,"NOT"))) return TOL_FACTOR;
        if (svrf_count(k)==4 && equals(suffix,"NAR")) return TOL_RATIO;
    }
    return svrf_count(k)==4 && equals(suffix,"EDGE") &&
           (equals(which,"COINCIDENT") || equals(which,"WITH")) ? TOL_DISTANCE : TOL_NONE;
}
static V *litho_file(Parser *p,size_t a,size_t end) {
    Doc *d=p->d;
    Parser view;
    p->i=end;
    V *n=directive(p,a,end),*args=get(n,"arguments");
    size_t i=field_peek(p,&view);
    V *value=field_literal(p,NULL,0);
    if (!value || !svrf_text(value).size) field_fail(p,lit("LITHO FILE requires a name"),i);
    V *name_node=node(d,N_StringLiteral,range(p,i,p->i));
    field(name_node,"value",value); add(d,args,name_node);
    i=field_peek(p,&view);
    if (i>=view.limit || view.t[i].tag!=T_LITHO)
        field_fail(p,at(&view,i,"[") ? lit("Unterminated LITHO FILE block") :
                   lit("LITHO FILE requires a bracketed parameter block"),i);
    claim_token(p,&view,i); p->i=i+1;
    Span span=range(p,i,p->i);
    V *body=node(d,N_OperationClause,span);
    field(body,"text",strv(d,verbatim_source(d,span))); add(d,args,body);
    return n;
}
static int filename_infix(const Parser *p,size_t i) {
    static const char *const prefix[]={"COPY","MERGE","AREA","LENGTH","PERIMETER","ANGLE",NULL};
    size_t op=i+1,end=op;
    if (op>=p->limit || p->t[op].tag!=T_ID || !infix_line(p,i)) return 0;
    const ManualCommand *m=manual_at(p,op,&end);
    if (m && (m->route==M_STATEMENT || m->route==M_CLOSED || m->route==M_FILENAME || m->route==M_QUOTED)) return 0;
    if (measure_key(p,op,prefix)) {
        size_t rhs=nonl(p,op+1);
        if (can_expr(p,rhs) && !field_definition(p,rhs)) return 0;
    }
    return 1;
}
static V *dictionary_directive(Parser *p,size_t a,const ManualCommand *m,size_t end) {
    if (!strcmp(m->name,"DFM SPEC RANDOM SPOT FAULT")) return dfm_random_spec(p,a,end);
    Doc *d=p->d; V *n=directive(p,a,end),*args=get(n,"arguments");
    /* UNIT abbreviations are local to the command, not lexical aliases. */
    if (at(p,a,"UNIT") && (at(p,end-1,"CAP") || at(p,end-1,"RES")) && !strncmp(m->name,"UNIT ",5))
        ((List *)get(n,"keywords"))->items[1]=strv(d,lit(m->name+5));
    int precision=precision_head(get(n,"keywords"));
    NamedFields named=named_fields(get(n,"keywords"));
    int compact=precision||named;
    int incomplete=m->route==M_INCOMPLETE;
    int guard_first=incomplete || !strcmp(m->name,"LVS BOX CUT EXTENT") || !strncmp(m->name,"LVS SPICE ",10);
    int layout_system=!strcmp(m->name,"LAYOUT SYSTEM") ? 1 : !strcmp(m->name,"LAYOUT SYSTEM2") ? 2 : 0;
    p->i=end;
    if (m->route==M_PREFIX) {
        if (p->t[end].tag==T_STR || at(p,end+1,":") || at(p,end+1,"::")) add(d,args,scalar(p));
        else {
            p->i=compact_field_end(p,end,1);
            add(d,args,quotedv(d,svrf_source(d,range(p,end,p->i))));
        }
    }
    int family_kind;
    const DirectiveFamily *family=typed_directive(n,&family_kind);
    if (family) {
        family->parse(p,n,family_kind,m->name);
        return n;
    }
    int device_kind=device_layer_head(n);
    if (device_kind) {
        parse_device_layer_directive(p,n,device_kind,m->name);
        return n;
    }
    device_kind=lvs_device_head(n);
    if (device_kind) {
        if (device_kind==LVS_FILTER) d->semantic_features|=HAS_LVS_FILTER;
        if (device_kind==LVS_DEVICE_TYPE) d->semantic_features|=HAS_LVS_DEVICE_TYPE;
        parse_lvs_devices(p,n,device_kind,m->name);
        return n;
    }
    if (is_lvs_reduce(n)) {
        d->semantic_features|=HAS_RESULT_CONTROLS;
        parse_lvs_reduce(p,n,m->name);
        return n;
    }
    int selection=selection_name(m->name);
    if (selection) { parse_selection(p,n,selection); return n; }
    int control=result_control(n);
    if (control && !typed_result_control(control)) d->semantic_features|=HAS_RESULT_CONTROLS;
    else if (control) {
        parse_result_control(p,n,control,m->name);
        if (control==RC_OUTPUT || control==RC_DRC_REPORT || control==RC_SOURCE_PATH || layout_path_kind(control) || top_cell_kind(control))
            attach_include(p,args,nonl(p,p->i));
        return n;
    }
    int preservation=preservation_head(n);
    if (preservation) { parse_preservation(p,n,preservation==1); return n; }
    int lists=cell_list_head(n);
    if (lists) { parse_cell_list(p,n,lists); return n; }
    int edit=layout_edit_head(n);
    if (edit) { parse_layout_edit(p,n,edit); return n; }
    int window=layout_window_head(n);
    if (window) { parse_layout_window(p,n,window); return n; }
    int text_kind=text_control_head(n);
    if (text_kind) { parse_text_control(p,n,text_kind,m->name); return n; }
    Tolerance domain=geometry_tolerance(n);
    if (domain) {
        static const char *const no_fields[]={NULL};
        static const char *const labels[]={NULL,"an angle","a distance","a factor","a ratio"};
        add(d,args,measure_arg(p,no_fields,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,m->name,labels[domain]));
        measure_no_extra_field(p,m->name);
        return n;
    }
    if (m->route==M_FILENAME) {
        for (;;) {
            Parser view; size_t i=field_peek(p,&view);
            if (i>=view.limit || (svrf_count(args) && i!=p->i)) break;
            if (svrf_count(args) && directive_infix(&view,i,1)) break;
            if (view.t[i].tag==T_ID && compact_field_end(&view,i,1)==i+1 &&
                (field_starts_statement(&view,i) || filename_infix(&view,i))) break;
            V *path=field_literal(p,NULL,1);
            if (!path) break;
            if (p->t[i].tag==T_STR && !closed_quoted_field(raw(p,i))) {
                p->window.ceiling=p->limit;
                p->window.claimed=p->recovery_stop=i+1;
                syntax_at(p,i,lit("Unterminated quoted filename"));
            }
            Span site=range(p,i,p->i);
            add(d,args,locate_scalar(d,quotedv(d,svrf_text(path)),site));
        }
        return n;
    }
    if (!strcmp(m->name,"LABEL ORDER")) {
        size_t old=p->limit,i;
        p->limit=layer_list_end(p,end,0);
        while ((i=nonl(p,p->i))<p->limit) {
            p->i=i;
            V *val=name_end(p,i)>i+1 ? strv(d,name(p,0)) : scalar(p);
            add(d,args,locate_scalar(d,val,range(p,i,p->i)));
        }
        p->limit=old; return n;
    }
    for (;;) {
        size_t i=nonl(p,p->i),ignored=i; int option=0,keyword=0;
        if (i>=p->limit || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
            at(p,i,"}") || at(p,i,"]") || at(p,i,")") || at(p,i,"{")) break;
        if (part(p,i) && (at(p,name_end(p,i),"=") || rule_brace(p,i)!=SIZE_MAX)) break;
        if (!strcmp(m->name,"DFM DEFAULTS") && svrf_count(args)>=3 && equals(svrf_text(svrf_at(args,0)),"RDB")) {
            Str fmt=svrf_text(svrf_at(args,1)),last=svrf_text(svrf_at(args,svrf_count(args)-1));
            if ((equals(fmt,"GDS") || equals(fmt,"OASIS")) &&
                (equals(last,"FILE") || equals(last,"PREFIX") || equals(last,"APPEND")) &&
                !defaults_match(args,(Str){0},0,0)) {
                V *value=field_literal(p,NULL,1);
                if (value) { add(d,args,value); continue; }
            }
        }
        size_t field_end=compact && p->t[i].tag!=T_STR ? compact_field_end(p,i,0) : i+1;
        if (!strcmp(m->name,"DFM DEFAULTS") && part(p,i))
            option=defaults_match(args,spelling(p,i),p->t[i].tag==T_STR,1);
        if (p->t[i].tag==T_ID) {
            if (named) {
                int required_name=named==NF_PROPERTY && svrf_count(args)<property_name_count(args);
                keyword=field_end==i+1 && named_option(named,svrf_count(args),spelling(p,i));
                if (keyword || ((i==p->i || required_name) && p->t[i].word &&
                    !equal(upper(d,raw(p,i)),lit(p->t[i].word->text)))) option=1;
            }
            option=option || (m->forms && manual_option(m,args,spelling(p,i)));
            if (layout_system && !svrf_count(args) && layout_format(spelling(p,i))!=LF_UNKNOWN) option=1;
            if (!option && field_end==i+1 && (manual_at(p,i,&ignored) || starts_line(p,i))) break;
        }
        if (m->route==M_CLOSED && !option && directive_infix(p,i,1)) break;
        if ((svrf_count(args) || guard_first) && (incomplete || precision || m->route==M_QUOTED)
            && !option && next_layer_infix(p)) break;
        if (precision && read_precision_number(p,args,i)) continue;
        int continuation=precision && svrf_count(args)==1 &&
            (p->t[i].tag==T_NUM||p->t[i].tag==T_ID||at(p,i,"$")||at(p,i,"+")||at(p,i,"-"));
        if (at(p,a,"RESISTANCE") && at(p,i,"[") && svrf_count(args) &&
            !is_node(svrf_at(args,svrf_count(args)-1),N_OperationClause)) continuation=1;
        if (layout_system && svrf_count(args)==1 && p->t[i].tag==T_STR) {
            const V *fmt=svrf_at(args,0);
            continuation=svrf_typeof(fmt)==SVRF_STRING && !((const Atom *)fmt)->quoted && layout_format(svrf_text(fmt))==LF_OPENACCESS;
        }
        if (i!=p->i && !option && !continuation && !named &&
            (incomplete || svrf_count(args)>=(compact ? 1u : m->min_args))) break;
        if (m->route==M_QUOTED && p->t[i].tag==T_STR && !closed_quoted_field(raw(p,i))) {
            p->window.ceiling=p->limit;
            p->window.claimed=p->recovery_stop=i+1;
            syntax_at(p,i,lit("Unterminated quoted argument"));
        }
        p->i=i;
        if (compact && p->t[i].tag!=T_STR) {
            Str text=svrf_source(d,range(p,i,field_end));
            int numeric=(precision || (named==NF_PROPERTY && svrf_count(args)>=property_name_count(args))) &&
                ((field_end==i+1 && p->t[i].tag==T_NUM) ||
                (field_end==i+2 && (at(p,i,"+")||at(p,i,"-")) && p->t[i+1].tag==T_NUM));
            if (numeric && at(p,i,"+")) text=raw(p,i+1);
            V *value=numeric ? numv(d,text) : strv(d,keyword ? spelling(p,i) : text);
            add(d,args,precision ? locate_scalar(d,value,range(p,i,field_end)) : value);
            p->i=field_end;
        } else if (at(p,i,"(") || at(p,i,"[")) {
            /* Only bracketed DFM FUNCTION bodies contain nested TABLE or MATRIX groups. */
            dictionary_group(p,at(p,i,"[") && !strcmp(m->name,"DFM FUNCTION"));
            add(d,args,operation_clause(p,i,p->i));
        }
        else {
            V *value=scalar(p);
            add(d,args,(layout_system || precision || m->route==M_QUOTED) ? locate_scalar(d,value,range(p,i,p->i)) : value);
        }
    }
    int legacy_quoted=m->route==M_QUOTED && strcmp(m->name,"LVS WRITE LAYOUT NETLIST") &&
                      strcmp(m->name,"LVS WRITE INJECTED LAYOUT NETLIST");
    if ((m->route==M_CLOSED || legacy_quoted || layout_system==1) && has(p,a,F_DIRECTIVE_HEAD)) {
        V *old_keys=get(n,"keywords"),*keys=list(d),*tail=list(d);
        size_t nk=svrf_count(old_keys),i; int in_head=1;
        for (i=0;i<nk+svrf_count(args);i++) {
            V *v=(V *)(i<nk ? svrf_at(old_keys,i) : svrf_at(args,i-nk));
            const Word *w=lookup(svrf_text(v));
            if (i && ((m->route==M_QUOTED && i>=nk) || !w || !(w->flags&F_DIRECTIVE_SECONDARY_WORDS) ||
                      (svrf_typeof(v)==SVRF_STRING && ((const Atom *)v)->quoted))) in_head=0;
            add(d,in_head ? keys : tail,v);
        }
        if (m->route==M_QUOTED || svrf_count(keys)>=nk) { field(n,"keywords",keys); field(n,"arguments",tail); }
    }
    return n;
}
static size_t closed_group(const Parser *p,size_t i,const char *open,const char *close) {
    if (!at(p,i,open)) return 0;
    size_t depth=1;
    while (++i<p->limit) if (p->t[i].tag==T_SYM) {
        if (at(p,i,open)) depth++;
        else if (at(p,i,close) && !--depth) return i+1;
    }
    return 0;
}
static size_t misplaced_if_end(const Parser *p,size_t i) {
    size_t end=0;
    while (at(p,i,"IF")) {
        size_t cond=closed_group(p,nonl(p,i+1),"(",")");
        size_t body=cond ? closed_group(p,nonl(p,cond),"{","}") : 0;
        if (!body) break;
        end=body; i=nonl(p,body);
        if (!at(p,i,"ELSE")) break;
        i=nonl(p,i+1);
        size_t extra=closed_group(p,i,"{","}");
        if (extra) return extra;
    }
    return end;
}
static void reject_incomplete_dfm_control(Parser *p,size_t end) {
    size_t i=dfm_control_suffix(p,end),stop=i;
    if (i==SIZE_MAX) return;
    if ((at(p,i+1,":") || at(p,i+1,"::")) &&
        (i+2>=p->limit || p->t[i+2].tag==T_NL || p->t[i+2].tag==T_END)) {
        stop=i+2;
        i++;
    } else if (!field_definition(p,i)) return;
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=stop;
    syntax_at(p,i,lit("Incomplete DFM control statement"));
}
static V *statement(Parser *p,Mode mode,size_t a,V **headers) {
    Doc *d=p->d;
    size_t brace;
    V *n;
    if (mode==TOP && at(p,a+1,":")) reject_drc_rdb_select_prefix(p);
    if (mode==TOP && at(p,a,"IF")) {
        size_t end=misplaced_if_end(p,a);
        if (end) {
            Str msg=lit("IF (...) { ... } requires a macro or property context");
            warn(p,"parser.misplaced_macro_if",msg,range(p,a,a+1));
            p->i=end; n=make(p,N_ErrorNode,a);
            char prefix[100]; snprintf(prefix,sizeof(prefix),"L%zu:%zu: ",p->t[a].a.line,p->t[a].a.column);
            text_field(p,n,"message",join(d,lit(prefix),msg));
            text_field(p,n,"skipped_text",sub((Str){d->src,d->size},p->t[a].a.byte,p->t[end-1].b.byte));
            return n;
        }
    }
    if (mode==RDB_HEADER) return rdb_header(p,a);
    if (mode==RDB_ROWS) return p->t[a].tag==T_PP ? preprocessor(p,mode) : rdb_row(p,a);
    if ((mode==TOP||mode==MACRO||mode==RULE) && condition_open(p,a) && rdb_choice_at(p,a)) return rdb_choice(p,a);
    int local_control=(mode==RULE || mode==PROPERTY) && (at(p,a,"DRC") || at(p,a,"LAYOUT"));
    if ((mode==RULE || mode==PROPERTY) && (at(p,a,"ERC") || at(p,a,"DFM") || at(p,a,"VIRTUAL") || at(p,a,"LVS"))) {
        size_t end=a; const ManualCommand *m=manual_at(p,a,&end);
        local_control=m && (selection_name(m->name) || virtual_typed_name(m->name));
    }
    if ((mode==TOP || mode==MACRO || (mode==RULE && at(p,a,"DFM")) || local_control) && p->t[a].tag==T_ID &&
        !at(p,name_end(p,a),"=") && rule_brace(p,a)==SIZE_MAX) {
        if (mode!=RULE && at(p,a,"PEX")) {
            n=pex_thickness(p,a);
            if (n) return n;
        }
        size_t end=a; const ManualCommand *cmd=manual_at(p,a,&end);
        if (!cmd && (mode==TOP || mode==MACRO)) {
            const ManualCommand *partial=incomplete_at(p,a,&end);
            if (partial && partial->route!=M_PREFIX) return dictionary_directive(p,a,partial,end);
            if (partial && ends_command_prefix(p,end)) {
                p->i=end;
                return directive(p,a,end);
            }
            if (partial && end<p->limit && (p->t[end].tag==T_STR ||
                (p->t[end].tag==T_ID && (at(p,end+1,":") || at(p,end+1,"::") || compact_field_end(p,end,1)>end+1))))
                return dictionary_directive(p,a,partial,end);
        }
        if (mode!=RULE && cmd && !strcmp(cmd->name,"DFM")) reject_incomplete_dfm_control(p,end);
        if (mode!=RULE && cmd && !strcmp(cmd->name,"LITHO FILE")) return litho_file(p,a,end);
        if (mode!=RULE && cmd && !strcmp(cmd->name,"PEX XACT CONTROL")) {
            n=directive(p,a,end); pex_xact_control(p,n,end); return n;
        }
        if (cmd && !strcmp(cmd->name,"DFM PATTERN MATCH REPORT")) {
            n=directive(p,a,end); pattern_report_args(p,n,end); return n;
        }
        if (mode!=RULE && cmd && !strcmp(cmd->name,"DFM DATABASE")) {
            n=directive(p,a,end); dfm_database(p,n,end); return n;
        }
        if (mode!=RULE && cmd && !strcmp(cmd->name,"DFM SPEC PATTERN MATCH LAYER_MAP")) return pattern_map(p,a,end);
        if (cmd && (mode==TOP || mode==MACRO || (mode==RULE && !strcmp(cmd->name,"DFM ASSERT")) ||
                    result_control_name(cmd->name) || selection_name(cmd->name)) &&
            (cmd->route==M_CLOSED || cmd->route==M_STATEMENT || cmd->route==M_FILENAME || cmd->route==M_QUOTED))
            return dictionary_directive(p,a,cmd,end);
    }
    if (mode==MACRO && pattern_macro_option(p,a)) return pattern_clause(p);
    if (at(p,a,"TVF") && at(p,nonl(p,a+1),"FUNCTION")) {
        V *args;
        p->i=nonl(p,a+1)+1; n=directive(p,a,p->i); args=get(n,"arguments"); p->i=nonl(p,p->i);
        if (at(p,p->i,"EDGE")||at(p,p->i,"ERROR")) add(d,args,strv(d,spelling(p,p->i++)));
        p->i=nonl(p,p->i); add(d,args,strv(d,name(p,1))); p->i=nonl(p,p->i);
        if (p->i>=p->limit || p->t[p->i].tag!=T_TVF) syntax(p,"Expected [/* TVF script */]");
        add(d,args,strv(d,raw(p,p->i++))); return n;
    }
    if (p->t[a].tag==T_PP) return preprocessor_headers(p,mode,headers);
    if (mode==RATIO_CLAUSE || ((mode==MACRO || mode==RULE) && at(p,a,"RDB") &&
                               !field_definition(p,a) && !infix_line(p,a))) {
        size_t end=ratio_piece_end(p,a,1);
        if (end>a) { p->i=end; return operation_clause(p,a,end); }
    }
    if (mode==MACRO && at(p,a,"<") && part(p,a+1) && at(p,name_end(p,a+1),">")) {
        V *layers;
        n=make(p,N_DeviceAuxLayers,a); layers=array_field(d,n,"layers");
        do {
            p->i++; add(d,layers,strv(d,name(p,0))); p->i++;
            size_t next=nonl(p,p->i);
            if (!at(p,next,"<") || !part(p,next+1) || !at(p,name_end(p,next+1),">")) break;
            p->i=next;
        } while (1);
        return n;
    }
    if (mode==PROPERTY && (at(p,a,",") || at(p,a,"PROPERTY") || (at(p,a,"HIDDEN") && at(p,a+1,"PROPERTY")))) {
        V *names;
        p->i+=at(p,a,"HIDDEN") ? 2 : 1; n=make(p,N_PropertyDeclaration,a);
        text_field(p,n,"keyword",pack(p,a,p->i,1,0,1)); names=array_field(d,n,"properties");
        do { p->i=nonl(p,p->i); add(d,names,strv(d,name(p,0))); } while (take(p,","));
        return n;
    }
    if (p->t[a].tag==T_AT) { p->i++; return NULL; }
    if (mode==DFM_FILL || mode==DFM_MAT || mode==PERC) return domain_statement(p,mode);
    if (p->t[a].tag==T_ID && name_end(p,a)>a+1) {
        brace=rule_brace(p,a); if (brace!=SIZE_MAX) return rule(p,a,brace);
        return simple_unit(p,mode,a,1);
    }
    if (at(p,a,"DFM") && at(p,nonl(p,a+1),"SPEC")) {
        size_t k=nonl(p,nonl(p,a+1)+1);
        if (at(p,k,"VIA") || at(p,k,"SVRF")) return named_dfm_spec(p);
    }
    if (at(p,a,"DFM") && at(p,a+1,"SPEC") && (at(p,a+2,"FILL")||at(p,a+2,"OPTIMIZE")||at(p,a+2,"SPACE")))
        return domain_header(p,0);
    if (mode==TOP && at(p,a,"PERC") && at(p,a+1,"LOAD")) return domain_header(p,1);
    if (at(p,a,"}")||at(p,a,"]")||at(p,a,")")) {
        if (d->options.strict && !p->probe) syntax(p,"Unexpected closing delimiter");
        p->i++; return NULL;
    }
    if (at(p,a,"[") && at(p,nonl(p,a+1),"PROPERTY")) return property(p,a);
    if (mode==MACRO && at(p,a,"[")) {
        size_t head=nonl(p,a+1);
        if (at(p,head,"CONSTRAINT")) {
            size_t name=nonl(p,head+1);
            if (name<p->limit && p->t[name].tag==T_ID) return perc_cd_program(p,a);
        }
    }
    if (at(p,a,"DMACRO")) {
        V *params;
        d->semantic_features|=HAS_MACRO_DEFS;
        p->i++; n=make(p,N_DMacro,a); field(n,"name",macro_name(p)); params=array_field(d,n,"params");
        while (part(p,p->i)) add(d,params,macro_name(p));
        field(n,"body",if_block(p,MACRO));
        Str id=upper(d,svrf_text(get(n,"name")));
        const MacroSignature *prior=lookup_macro_signature(p,id);
        MacroSignature *m=alloc_mem(d,sizeof(*m));
        *m=(MacroSignature){p->signatures,id,svrf_count(params),density_macro_body(p,get(n,"body"))};
        if (prior && m->count!=prior->count) m->count=SIZE_MAX;
        if (prior && m->density!=prior->density) m->density=-1;
        p->signatures=m;
        return n;
    }
    if ((mode==MACRO || mode==PROPERTY) && take(p,"IF")) {
        V *branches;
        n=make(p,N_IfExpr,a); field(n,"condition",if_condition(p,mode)); field(n,"then_body",if_block(p,mode));
        branches=array_field(d,n,"elseifs"); array_field(d,n,"else_body");
        while (at(p,nonl(p,p->i),"ELSE")) {
            p->i=nonl(p,nonl(p,p->i)+1);
            if (take(p,"IF")) {
                V *cond=if_condition(p,mode); add(d,branches,pair(d,cond,if_block(p,mode)));
            } else { field(n,"else_body",if_block(p,mode)); break; }
        }
        return n;
    }
    brace=rule_brace(p,a);
    if (brace!=SIZE_MAX) return rule(p,a,brace);
    n=simple_unit(p,mode,a,at(p,nonl(p,name_end(p,a)),"=")||
        (has(p,a,PREFIX_FLAGS) && !device_declaration(p,mode,a))||at(p,a,"VARIABLE"));
    if (n) {
        if (is_node(n,N_Device)) device_property_tail(p,n);
        size_t j=nonl(p,p->i);
        if (at(p,j,"INCLUDE")) {
            V *dest=NULL;
            if (is_node(n,N_VariableDef) && !svrf_boolean(get(n,"environment"))) dest=get(n,"values");
            if (is_node(n,N_Directive) && ((at(p,a,"DRC") &&
                ((at(p,a+1,"RESULTS")&&at(p,a+2,"DATABASE"))||(at(p,a+1,"SUMMARY")&&at(p,a+2,"REPORT")))) ||
                ((at(p,a,"LAYOUT")||at(p,a,"SOURCE")) && (at(p,a+1,"PRIMARY")||at(p,a+1,"PATH"))))) dest=get(n,"arguments");
            attach_include(p,dest,j);
        }
    }
    return n;
}
static V *recovering_statement(Parser *p,Mode mode,size_t a,Branch branch,V **headers) {
    Handler h,*parent=p->handler;
    StatementWindow window=p->window;
    size_t depth=p->depth,limit=p->limit,previous_stop=p->recovery_stop,previous_ascii=p->ascii_start;
    int previous_def=p->in_def;
    V *n;
    p->handler=&h; p->recovery_stop=0; p->ascii_start=0; p->in_def=0;
    if (setjmp(h.jump)==0) {
        V *op;
        n=statement(p,mode,a,headers); op=is_node(n,N_LayerAssignment) ? get(n,"expression") : n;
        if (is_node(op,N_DRCOp) && equals(svrf_text(get(op,"op")),"DFM MAT")) {
            size_t begin=p->i;
            V *clauses=sequence(p,DFM_MAT,NULL,1);
            if (!svrf_count(clauses)) syntax(p,"DFM MAT requires a modification clause");
            field(op,"modifiers",clauses);
            /* The clause sequence looks past newlines to find the next statement. */
            while (p->i>begin && p->t[p->i-1].tag==T_NL) p->i--;
            ((Node *)op)->span.end=p->t[p->i-1].b;
        }
        if (is_node(op,N_DRCOp)) {
            Str name=svrf_text(get(op,"op"));
            if (equals(name,"NET AREA RATIO") || equals(name,"NET AREA RATIO ACCUMULATE"))
                attach_ratio_tail(p,op);
        }
    }
    else {
        size_t end,next;
        Str tag,boundary,msg;
        svrf_diagnostic *diag=p->d->diag+p->d->nd-1;
        char pos[100];
        size_t claimed=p->window.ceiling==limit ? p->window.claimed : 0;
        if (claimed && p->i>claimed && p->i<=limit) claimed=p->i;
        p->limit=limit; p->depth=depth; p->window=window;
        end=unit_end(p,a,mode,0); if (end<=a) end=a+1;
        int control_fields=claimed && p->recovery_stop && (condition_open(p,a) ||
                           (p->t[a].tag==T_PP && pp_kind(p,a)==PP_UNKNOWN));
        if (control_fields) claimed=p->recovery_stop;
        if (claimed>end && claimed<=limit) end=claimed;
        if (p->recovery_stop && p->recovery_stop<end) end=p->recovery_stop;
        if (p->ascii_start) end=rdb_ascii_recovery_end(p,p->ascii_start);
        if (p->in_def) end=rdb_def_recovery_end(p,p->i);
        size_t head_end=a;
        const ManualCommand *cmd=manual_at(p,a,&head_end);
        int litho=(mode==TOP || mode==MACRO) && cmd && !strcmp(cmd->name,"LITHO FILE");
        int edit=(mode==TOP || mode==MACRO) && cmd && (!strcmp(cmd->name,"LAYOUT RENAME TEXT") ||
                 !strcmp(cmd->name,"LAYOUT IGNORE TEXT") || !strcmp(cmd->name,"LAYOUT IGNORE LAYER") ||
                 !strcmp(cmd->name,"LAYOUT RENAME CELL"));
        if (litho && p->recovery_stop) end=p->recovery_stop;
        if (edit && p->recovery_stop && p->i>end && p->i<=limit) end=p->i;
        next=nonl(p,end);
        if (control_fields) tag=join(p->d,lit("preprocessor:"),spelling(p,a));
        else if (at(p,nonl(p,name_end(p,a)),"=")) tag=lit("assignment");
        else if ((mode==TOP || mode==MACRO) && cmd && (litho || cmd->route==M_QUOTED || !strcmp(cmd->name,"TITLE") ||
                 !strcmp(cmd->name,"LAYOUT CELL LIST") ||
                 !strcmp(cmd->name,"LAYOUT WINDOW CELL") || !strcmp(cmd->name,"LAYOUT WINDEL CELL") ||
                 !strcmp(cmd->name,"LAYOUT WINDOW LAYER") || !strcmp(cmd->name,"LAYOUT WINDEL LAYER") ||
                 !strcmp(cmd->name,"LAYOUT PATH LAYER") || !strcmp(cmd->name,"LAYOUT MULTIGON LAYER") ||
                 (cmd->route==M_STATEMENT && (at(p,a,"PORT") || at(p,a,"TEXT") ||
                     !strncmp(cmd->name,"DRC MAP TEXT ",13) || !strcmp(cmd->name,"LVS BLACK BOX PORT DEPTH"))) ||
                 result_control_name(cmd->name) || edit ||
                 (cmd->route==M_STATEMENT && (at(p,a,"LVS") || at(p,a,"PEX") || at(p,a,"HCELL") ||
                    at(p,a,"LAYOUT") || at(p,a,"PERC") || at(p,a,"CAPACITANCE"))) ||
                 !strcmp(cmd->name,"LAYOUT PRESERVE CELL LIST") || !strcmp(cmd->name,"PEX PRESERVE CELL LIST")))
            tag=join(p->d,lit("directive:"),spelling(p,a));
        else if ((mode==TOP || mode==MACRO) && at(p,a,"PEX") &&
                 (at(p,nonl(p,a+1),"THICKNESS") || at(p,nonl(p,a+1),"XACT"))) tag=lit("directive:PEX");
        else if ((mode==TOP || mode==MACRO) && at(p,a,"DRC") && at(p,nonl(p,a+1),"TOLERANCE")) tag=lit("directive:DRC");
        else if (has(p,a,F_TOP_LEVEL_EXPLICIT_HEADS) || ((mode==TOP || mode==MACRO || mode==RULE || mode==PROPERTY) &&
                 at(p,a,"TRACE") && at(p,a+1,"PROPERTY")) ||
                 ((mode==RULE || mode==MACRO || mode==PROPERTY) && has(p,a,F_RULE_BODY_SAME_LINE_STARTERS)) ||
                 (at(p,a,"DFM") && at(p,nonl(p,a+1),"SPEC")) ||
                 (cmd && !strcmp(cmd->name,"DFM PATTERN MATCH REPORT")) ||
                 ((mode==RULE || mode==MACRO) && cmd && (!strcmp(cmd->name,"DFM RDB") || !strcmp(cmd->name,"DFM RDB ASCII") || !strcmp(cmd->name,"DFM RDB DEF"))) ||
                 (at(p,a,"PERC") && at(p,a+1,"LOAD"))) tag=join(p->d,lit("statement_head:"),spelling(p,a));
        else tag=lit(mode==DFM_FILL || mode==DFM_MAT ? "unknown" : "expression_statement");
        if (next>=limit) boundary=lit("eof");
        else if (p->t[next].tag==T_AT) boundary=lit("rule_comment");
        else if (branch_boundary(p,next,branch))
            boundary=join(p->d,lit("stop_preprocessor:"),spelling(p,next));
        else if (at(p,next,"}")||at(p,next,"]")||at(p,next,")"))
            boundary=join(p->d,lit(mode==TOP ? "closing_delimiter:" : "stop_symbol:"),spelling(p,next));
        else if (p->t[next].tag==T_PP || starts_line(p,next) || op_start(p,next) ||
                 ((mode==RULE || mode==MACRO || mode==PROPERTY) && has(p,next,F_RULE_BODY_SAME_LINE_STARTERS)))
            boundary=p->t[next].tag==T_ID || p->t[next].tag==T_PP ? join(p->d,lit("next_statement:"),spelling(p,next)) : lit("next_statement");
        else boundary=join(p->d,lit("unknown:"),spelling(p,next));
        msg=join(p->d,diag->message,lit(" [")); msg=join(p->d,msg,tag); msg=join(p->d,msg,lit(" -> "));
        diag->message=join(p->d,join(p->d,msg,boundary),lit("]"));
        snprintf(pos,sizeof(pos),"L%zu:%zu: ",diag->span.begin.line,diag->span.begin.column);
        if (p->i<end) p->i=end;
        n=make(p,N_ErrorNode,a); text_field(p,n,"message",join(p->d,lit(pos),diag->message));
        text_field(p,n,"skipped_text",pack(p,a,end,PACK_SKIPPED,0,0));
    }
    p->handler=parent; p->recovery_stop=previous_stop; p->ascii_start=previous_ascii; p->in_def=previous_def;
    if (n) {
        size_t end=p->i;
        if (is_node(n,N_ErrorNode) || is_node(n,N_DfmSpec) || is_node(n,N_PercLoad) || is_node(n,N_PropertyBlock))
            while (end>a && p->t[end-1].tag==T_NL) end--;
        ((Node *)n)->span=range(p,a,end);
    }
    return n;
}
V *sequence(Parser *p,Mode mode,const char *close,int branch) {
    return sequence_headers(p,mode,close,branch ? PP_THEN : PP_OUTSIDE,NULL);
}
static V *sequence_headers(Parser *p,Mode mode,const char *close,Branch branch,V **enclosing) {
    V *out=list(p->d);
    V *pending=NULL;
    int pending_fill=0;
    enter(p);
    while ((p->i=nonl(p,p->i))<p->limit) {
        size_t a=p->i;
        V *n,*headers=NULL;
        if ((close && at(p,a,close)) || branch_boundary(p,a,branch)) break;
        if (mode==PROPERTY && at(p,a,"}")) break;
        if ((mode==DFM_FILL || mode==DFM_MAT || mode==PERC) && !domain_item(p,a,mode)) break;
        n=recovering_statement(p,pending_fill && domain_item(p,a,DFM_FILL) ? DFM_FILL : mode,a,branch,&headers);
        /* Only open header arms share a program, never an already closed empty block. */
        if (headers && is_control(n)) {
            size_t next=nonl(p,p->i);
            extend_headers(p->d,&pending,headers);
            if (enclosing && branch_boundary(p,next,branch)) {
                extend_headers(p->d,enclosing,pending);
                pending=NULL;
            } else if (!condition_open(p,next) || !property_alternative(p,next)) {
                complete_headers(p,pending);
                size_t end=p->i;
                while (end>a && p->t[end-1].tag==T_NL) end--;
                ((Node *)n)->span=range(p,a,end);
                pending=NULL;
            }
        }
        if (n && mode!=DFM_FILL && mode!=DFM_MAT && mode!=PERC) pending_fill=fill_continuation(n,pending_fill);
        if (n) add(p->d,out,n);
        if (p->i<=a) syntax(p,"Statement made no progress");
    }
    leave(p); return out;
}
/* Classify only the first rejected command head, without scanning the Tcl suffix. */
static const char *opaque_tcl_message(Str s,size_t i) {
    static const char head[]="tvf::VERBATIM";
    static const char generic[]="Remaining TVF commands require Tcl evaluation";
    if (i>=s.size) return generic;
    if (s.data[i]=='#') return "Remaining TVF commands require Tcl evaluation: Tcl comment ends with a backslash";
    if (s.size-i>=2 && s.data[i]==':' && s.data[i+1]==':') i+=2;
    if (s.size-i<sizeof(head) || memcmp(s.data+i,head,sizeof(head)-1)) return generic;
    i+=sizeof(head)-1;
    if (s.data[i]!=' ' && s.data[i]!='\t') return generic;
    while (i<s.size && (s.data[i]==' ' || s.data[i]=='\t')) i++;
    if (i<s.size && s.data[i]=='{')
        return "Remaining TVF commands require Tcl evaluation: braced tvf::VERBATIM has a continuation or trailing tokens";
    return "Remaining TVF commands require Tcl evaluation: tvf::VERBATIM requires a literal braced argument for static extraction";
}
V *program(Parser *p) {
    V *body,*n;
    Pos begin={0,0,1,1};
    Span whole={begin,p->t[p->limit].a};
    if (p->limit && p->t[0].tag==T_TVF_HEADER) {
        size_t end=p->limit;
        V *wrapper=node(p->d,N_TvfScript,whole);
        Tag last=p->t[end-1].tag;
        int partial=last==T_TVF_TCL || last==T_TVF_UNCLOSED;
        p->i=1;
        if (partial) p->t[--p->limit].tag=T_END;
        Str content={p->d->src,p->d->size};
        text_field(p,wrapper,"content",content);
        if (partial) {
            Span tail={p->t[p->limit].a,whole.end};
            field(wrapper,"parse_status",located_str(p->d,lit(p->limit>1 ? "partial" : "opaque"),tail));
        } else text_field(p,wrapper,"parse_status",lit("literal"));
        field(wrapper,"body",sequence(p,TOP,NULL,0));
        if (partial) {
            Span loc=range(p,p->limit,p->limit+1);
            if (last==T_TVF_UNCLOSED) warn(p,"parser.tvf.unterminated_verbatim",lit("Unterminated braced tvf::VERBATIM argument"),loc);
            else warn(p,"parser.tvf.opaque_tcl",lit(opaque_tcl_message(content,loc.begin.byte)),loc);
        }
        p->i=p->limit=end;
        body=list(p->d); add(p->d,body,wrapper); n=node(p->d,N_Program,whole);
    } else {
        size_t first=nonl(p,0);
        body=sequence(p,TOP,NULL,0);
        if (!p->d->validating) {
            size_t end=p->i;
            while (end>first && p->t[end-1].tag==T_NL) end--;
            whole=end>first ? range(p,first,end) : (Span){begin,begin};
        }
        n=node(p->d,N_Program,whole);
    }
    field(n,"statements",body); return n;
}
