#include "internal.h"
#include "measurement_fields.h"

int take(Parser *p,const char *s) { if (!at(p,p->i,s)) return 0; p->i++; return 1; }
void expect(Parser *p,const char *s) {
    if (!take(p,s)) {
        size_t len=strlen(s)+10;
        char *msg=alloc_mem(p->d,len);
        snprintf(msg,len,"Expected %s",s); syntax(p,msg);
    }
}
void enter(Parser *p) {
    if (++p->depth>p->d->options.max_nesting) {
        diagnostic(p->d,"parser.nesting_limit",lit("Maximum nesting exceeded"),SVRF_ERROR,range(p,p->i,p->i));
        longjmp(p->d->failure,SVRF_LIMIT);
    }
}
void leave(Parser *p) { p->depth--; }
void syntax(Parser *p,const char *msg) {
    syntax_at(p,p->i,lit(msg));
}
void syntax_at(Parser *p,size_t i,Str msg) {
    syntax_span(p,range(p,i,i+(i<p->n-1)),msg);
}
void syntax_span(Parser *p,Span span,Str msg) {
    int fatal=p->d->options.strict && !p->probe;
    diagnostic(p->d,"parser.parse_error",msg,fatal ? SVRF_ERROR : SVRF_WARNING,span);
    if (!fatal && p->handler) longjmp(p->handler->jump,1);
    longjmp(p->d->failure,SVRF_PARSE_ERROR);
}
int part(const Parser *p,size_t i) {
    return i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR || p->t[i].tag==T_NUM);
}
int can_expr(const Parser *p,size_t i) {
    return part(p,i) || at(p,i,"(")||at(p,i,"[")||at(p,i,"+")||at(p,i,"-")||
           at(p,i,"!")||at(p,i,"~")||at(p,i,"$");
}
size_t name_end(const Parser *p,size_t i) {
    size_t j;
    if (!part(p,i)) return i;
    while (at(p,j=nonl(p,i+1),":")||at(p,j,"::")) {
        j=nonl(p,j+1);
        if (!part(p,j)) break;
        i=j;
    }
    return i+1;
}
Str pack(Parser *p,size_t a,size_t b,int spaces,int decode,int caps) {
    size_t i,n=0,count=0,len,previous=0;
    char *buf;
    if (spaces==PACK_SKIPPED) while (b>a && p->t[b-1].tag==T_NL) b--;
    if (a==b) return lit("");
    if (b==a+1 && p->t[a].tag!=T_NL) {
        Str s=raw(p,a);
        if (decode && p->t[a].tag==T_STR) return decoded(p->d,s);
        return caps && p->t[a].tag==T_ID ? upper(p->d,s) : s;
    }
    len=p->t[b-1].b.byte-p->t[a].a.byte;
    if (len>SIZE_MAX-(b-a)) longjmp(p->d->failure,SVRF_NO_MEMORY);
    buf=alloc_mem(p->d,len+(b-a));
    for (i=a;i<b;i++) {
        Str s=raw(p,i);
        if (p->t[i].tag==T_NL && spaces!=PACK_SKIPPED) { if (spaces!=2) continue; s=lit("\n"); }
        if (p->t[i].tag==T_AT && spaces!=PACK_SKIPPED) {
            size_t lo=1,hi=s.size;
            while (lo<hi && (s.data[lo]==' '||s.data[lo]=='\t')) lo++;
            while (hi>lo && (s.data[hi-1]==' '||s.data[hi-1]=='\t')) hi--;
            s=sub(s,lo,hi);
        }
        if (count && (spaces==1 || spaces==PACK_SKIPPED || (spaces==PACK_GAPS && previous!=p->t[i].a.byte))) buf[n++]=' ';
        previous=p->t[i].b.byte;
        if (decode && p->t[i].tag==T_STR) s=decoded(p->d,s);
        else if (caps && p->t[i].tag==T_ID) s=upper(p->d,s);
        memcpy(buf+n,s.data,s.size); n+=s.size; count++;
    }
    return (Str){buf,n};
}
V *operation_clause(Parser *p,size_t a,size_t b) {
    /* The enclosing program owns the newlines around its clause. */
    while (a<b && p->t[a].tag==T_NL) a++;
    while (b>a && p->t[b-1].tag==T_NL) b--;
    V *n=node(p->d,N_OperationClause,range(p,a,b));
    field(n,"text",strv(p->d,pack(p,a,b,PACK_GAPS,0,0))); return n;
}
Str name(Parser *p,int preserve) {
    size_t a=p->i,b=name_end(p,a);
    if (b==a) syntax(p,"Expected a name");
    p->i=b;
    return pack(p,a,b,0,1,!preserve);
}
size_t rule_brace(const Parser *p,size_t i) {
    size_t j,k;
    if (!part(p,i)) return SIZE_MAX;
    j=nonl(p,name_end(p,i));
    if (at(p,j,"{")) return j;
    if (p->t[i].tag==T_STR) return SIZE_MAX;
    for (k=i+1;k<p->limit && p->t[k].a.byte==p->t[k-1].b.byte;k++) {
        if ((!part(p,k)||p->t[k].tag==T_STR) && !at(p,k,":") && !at(p,k,"::")) break;
    }
    j=nonl(p,k);
    return at(p,j,"{") ? j : SIZE_MAX;
}
int op_start(const Parser *p,size_t i) {
    size_t j;
    if (!has(p,i,PREFIX_FLAGS)) return 0;
    j=nonl(p,i+1);
    if ((at(p,i,"INSIDE") || at(p,i,"OUTSIDE")) && at(p,j,"EDGE")) {
        size_t left=nonl(p,j+1),end=measure_atom_end(p,left);
        if (end==SIZE_MAX || field_definition(p,left)) return 0;
        size_t right=nonl(p,end);
        if (measure_atom_end(p,right)==SIZE_MAX) return 0;
        if (starts_line(p,right))
            return right==end && (right+1>=p->limit || p->t[right+1].tag==T_NL ||
                                  p->t[right+1].tag==T_END || at(p,right+1,"}"));
        if (name_end(p,right)>right+1) return 1;
        return !(has(p,right,F_INFIX_BP|PREFIX_FLAGS) || at(p,right,"NOT") || at(p,right,"NET") ||
                 infix_line(p,right));
    }
    if (at(p,i,"NOT") && at(p,j,"CONNECTED") && name_end(p,j)>j+1) return 1;
    if (at(p,i,"DFM") && j<p->limit && p->t[j].tag==T_ID && !at(p,j,"SPEC")) return 1;
    if (at(p,i,"NOT") && has(p,j,PREFIX_FLAGS) && can_expr(p,nonl(p,j+1))) return 1;
    if (at(p,i,"RECTANGLE") && at(p,j,"ENCLOSURE")) return 1;
    if ((j<p->limit && p->t[j].tag==T_ID && (has(p,j,F_MODIFIER_STARTERS) || at(p,i,"WITH")))) {
        size_t end;
        if (operation_at(p,i,&end) && end>j) j=nonl(p,end);
    }
    return at(p,j,"(") || (j<p->limit && (p->t[j].tag==T_STR ||
           (p->t[j].tag==T_ID && (has(p,i,F_MEASUREMENT_OPS)||!has(p,j,F_MODIFIER_STARTERS)))));
}
int compound_modifier_at(const Parser *p,size_t i) {
    return (at(p,i,"ABUT") && at(p,i+1,"ALSO")) || (at(p,i,"REGION") && at(p,i+1,"EXTENTS"));
}
static int starts(const Parser *p,size_t i,Mode mode) {
    size_t j;
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    j=nonl(p,name_end(p,i));
    if (at(p,j,"=")) return 1;
    if (name_end(p,i)>i+1) return mode==TOP && rule_brace(p,i)!=SIZE_MAX;
    if (mode==TOP) {
        if (rule_brace(p,i)!=SIZE_MAX) return 1;
        if (at(p,i,"CAPACITANCE") && manual_at(p,i,&j)) return 1;
        return has(p,i,F_TOP_LEVEL_EXPLICIT_HEADS) || at(p,i,"POLYGON") || at(p,i,"RDB") ||
               at(p,i,"TVF") || (at(p,i,"TRACE") && at(p,i+1,"PROPERTY")) ||
               (has(p,i,F_DIRECTIVE_SAME_LINE_HEADS) && has(p,j,F_DIRECTIVE_SECONDARY_WORDS));
    }
    return at(p,i,"CMACRO") || at(p,i,"FMACRO") || (mode!=RULE && at(p,i,"IF"));
}
int starts_line(const Parser *p,size_t i) {
    return starts(p,i,TOP) || (has(p,i,F_DIRECTIVE_HEAD) && !has(p,i,PREFIX_FLAGS)) ||
           at(p,i,"IF") || (part(p,i) && (at(p,nonl(p,name_end(p,i)),"=") || rule_brace(p,i)!=SIZE_MAX));
}
int infix_line(const Parser *p,size_t i) {
    size_t end;
    if (part(p,i)) end=name_end(p,i);
    else if (at(p,i,"(")) {
        size_t depth=1; end=i+1;
        while (end<p->limit && depth) {
            if (p->t[end].tag==T_PP || p->t[end].tag==T_AT || at(p,end,"{") || at(p,end,"}")) return 0;
            if (at(p,end,"(")) depth++; else if (at(p,end,")")) depth--; end++;
        }
        if (depth) return 0;
    } else return 0;
    /* Only word operators start a new layer operation. Arithmetic may be
       the continuation of a scalar field on the preceding line. */
    return end<p->limit && p->t[end].tag==T_ID &&
           (has(p,end,F_INFIX_BP|PREFIX_FLAGS) || at(p,end,"WITH") || at(p,end,"NOT") || at(p,end,"NET"));
}
int pathchk_option(const Parser *p,size_t i) {
    return at(p,i,"PORTS") || at(p,i,"PRINT") || at(p,i,"NOFLOAT") || at(p,i,"BREAK") || at(p,i,"EXCLUDE") ||
           at(p,i,"POWERNAME") || at(p,i,"GROUNDNAME") || at(p,i,"LABELNAME") || at(p,i,"BREAKNAME");
}
/* Keep the unit bound independent of the expression cursor. Error recovery
   can then skip just the failed statement without consuming the next rule. */
int device_option(const Parser *p,size_t i) {
    if (at(p,i,"TEMPLATE")||at(p,i,"SIGNATURE")) return 1;
    if ((at(p,i,"BY") && (at(p,i+1,"SHAPE")||at(p,i+1,"NET"))) ||
        (at(p,i,"NETLIST") && (at(p,i+1,"MODEL")||at(p,i+1,"ELEMENT")))) return 2;
    return at(p,i,"TEXT") && (at(p,i+1,"MODEL")||at(p,i+1,"PROPERTY")) && at(p,i+2,"LAYER") ? 3 : 0;
}
static size_t continued_primary(const Parser *p,size_t rhs,size_t next) {
    size_t end;
    /* Only a complete registered head can claim a new line, not a shorter
       terminal (notably DFM) or an arbitrary operation after an operand. */
    if (!operation_at(p,rhs,&end) || end<=next || field_definition(p,end-1) ||
        at(p,end,":") || at(p,end,"::")) return 0;
    if (at(p,rhs,"DEVICE") && at(p,next,"LAYER")) {
        /* LAYER name member is a declaration, not a device selector. */
        size_t name=nonl(p,end),member=nonl(p,name_end(p,name));
        if ((member<p->limit && p->t[member].tag==T_NUM) || at(p,member,"+") || at(p,member,"-") ||
            (part(p,member) && !at(p,name,"TEMPLATE") && !at(p,member,"ANNOTATE") &&
             !at(p,member,"EXCLUDE") && !at(p,member,"PROPERTY") && !has(p,member,F_INFIX_BP) &&
             !field_starts_statement(p,member))) return 0;
    }
    return end;
}
static int continues_head(const Parser *p,size_t rhs,size_t newline,size_t next) {
    size_t a=newline;
    for (unsigned words=0;words<expression_head_words && a>rhs;words++) {
        size_t end;
        const ExprHead *head;
        do { a--; } while (a>rhs && p->t[a].tag==T_NL);
        if (p->t[a].tag!=T_ID) break;
        head=expression_head(p,a,&end);
        if (head && (end>next || (end==newline && (head->kind==H_EDGE || head->kind==H_NEGATIVE || head->kind==H_RECTANGLE) &&
                                    can_expr(p,next) && !starts_line(p,next)))) return 1;
    }
    return 0;
}
unsigned connect_option(const Parser *p,size_t i) {
    unsigned flag=at(p,i,"BY") ? CN_BY : at(p,i,"LINK") ? CN_LINK : at(p,i,"ABUT") ? CN_ABUT : 0u;
    if (flag) {
        size_t j=nonl(p,i+1);
        if (at(p,j,":") || at(p,j,"::")) return 0u;
    }
    return flag;
}
static size_t connect_name_tail(const Parser *p,size_t i) {
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!at(p,sep,":") && !at(p,sep,"::")) return i+1;
        i=nonl(p,sep+1);
        if (!part(p,i)) return sep+1;
        if (i!=sep+1 && (at(p,nonl(p,name_end(p,i)),"=") || rule_brace(p,i)!=SIZE_MAX ||
            (part(p,i+1) && starts_line(p,i) && !connect_option(p,i+1)))) return sep+1;
    }
}
static int connect_resistance_at(const Parser *p,size_t i) {
    /* A keyword pair alone could still be two layer names. */
    size_t end;
    const ManualCommand *m=manual_at(p,i,&end);
    if (!m || m->route!=M_STATEMENT) return 0;
    int connection=!strcmp(m->name,"RESISTANCE CONNECTION");
    size_t pos=nonl(p,end);
    /* CONNECTION takes two layers or VIANAME and a via, optionally both. */
    for (unsigned n=connection ? 2u : m->min_args;n;n--) {
        if (!part(p,pos)) return 0;
        pos=nonl(p,name_end(p,pos));
    }
    if (connection && at(p,pos,"VIANAME")) {
        pos=nonl(p,pos+1);
        if (!part(p,pos)) return 0;
        pos=nonl(p,name_end(p,pos));
    }
    return at(p,pos,"[");
}
static size_t layer_operands_end(const Parser *p,size_t i,int connect_options,size_t fixed_count) {
    size_t count=0;
    for (;;) {
        size_t j=nonl(p,i);
        if (fixed_count && count>=fixed_count && j!=i) return j;
        if (!part(p,j)) {
            if (j>=p->limit || j!=i || p->t[j].tag==T_PP || p->t[j].tag==T_AT ||
                at(p,j,"(")||at(p,j,"[")||at(p,j,"{")||at(p,j,")")||at(p,j,"]")||at(p,j,"}")) return j;
            i=j+1; continue;
        }
        size_t tail=connect_name_tail(p,j);
        if (p->t[tail-1].tag!=T_SYM && (at(p,nonl(p,tail),"=") || rule_brace(p,j)!=SIZE_MAX)) return j;
        if (!connect_options || !connect_option(p,j)) {
            if (connect_options && tail==j+1 && at(p,j,"RESISTANCE") && connect_resistance_at(p,j)) return j;
            if (tail==j+1 && (starts(p,j,TOP)||op_start(p,j)||(j!=i && starts_line(p,j)))) return j;
            if (j!=i && tail<p->limit && p->t[tail].tag==T_ID && !(connect_options && connect_option(p,tail)) &&
                (has(p,tail,F_INFIX_BP)||at(p,tail,"NOT")||at(p,tail,"NET"))) return j;
        }
        i=tail; count++;
    }
}
size_t layer_list_end(const Parser *p,size_t i,int connect_options) {
    return layer_operands_end(p,i,connect_options,0);
}
void release_tokens(Parser *p,Temp *tokens) {
    if (*p->trace_pairs) temp_drop(p->d,*p->trace_pairs);
    temp_drop(p->d,tokens);
}
size_t closing_bracket(const Parser *p,size_t opening) {
    /* Computation readers and parser probes share this index with the token stream.
       Keep the two stacks separate: opaque bracket text cannot close an outer group. */
    if (!*p->trace_pairs) {
        Parser all=*p; all.limit=p->n-1;
        Temp *t=*p->trace_pairs=temp_new(p->d); temp_resize(p->d,t,p->n*sizeof(size_t));
        size_t *ends=t->data,top=SIZE_MAX,group=SIZE_MAX;
        for (size_t i=0;i<all.limit;i++) if (p->t[i].tag==T_SYM) {
            if (at(&all,i,"[")) { ends[i]=top; top=i; }
            else if (top!=SIZE_MAX && at(&all,i,"]")) {
                while (group!=SIZE_MAX && group>top) {
                    size_t prev=ends[group]; ends[group]=SIZE_MAX; group=prev;
                }
                size_t match=top; top=ends[top]; ends[match]=i;
            } else if (at(&all,i,"(")) { ends[i]=group; group=i; }
            else if (group!=SIZE_MAX && (top==SIZE_MAX || group>top) && at(&all,i,")")) {
                size_t match=group; group=ends[group]; ends[match]=i;
            } else if (top==SIZE_MAX && at(&all,i,"}")) {
                while (group!=SIZE_MAX) { size_t prev=ends[group]; ends[group]=SIZE_MAX; group=prev; }
            }
        }
        while (top!=SIZE_MAX) { size_t prev=ends[top]; ends[top]=SIZE_MAX; top=prev; }
        while (group!=SIZE_MAX) { size_t prev=ends[group]; ends[group]=SIZE_MAX; group=prev; }
    }
    return ((size_t *)(*p->trace_pairs)->data)[opening];
}
static size_t trace_end(const Parser *p,size_t i) {
    size_t brackets=0,parens=0,opening=0; int first=1,completed=0;
    for (;;) {
        size_t j=nonl(p,i);
        if (j>=p->limit || (!brackets && (p->t[j].tag==T_PP || p->t[j].tag==T_AT))) return j;
        if (j!=i && at(p,j,"TRACE") && at(p,j+1,"PROPERTY")) {
            size_t close=brackets ? closing_bracket(p,opening) : SIZE_MAX;
            if (close>=p->limit) return j;
            i=close+1; brackets=0; first=0; completed=1; continue;
        }
        if (!brackets && (!parens || j!=i)) {
            if (completed && j!=i && !trace_option(p,j) && has(p,j,PREFIX_FLAGS) && !at(p,i-1,"LIST")) return j;
            if (!parens && (at(p,j,")")||at(p,j,"]")||at(p,j,"}")||at(p,j,"{"))) return j;
            if (!trace_option(p,j) && (!first || j!=i) && (starts(p,j,TOP) ||
                (j!=i && (starts_line(p,j) || op_start(p,j) || infix_line(p,j))))) return j;
        }
        if (at(p,j,"[")) { if (!brackets) opening=j; brackets++; }
        else if (brackets) { brackets-=at(p,j,"]"); if (!brackets) completed=1; }
        else if (at(p,j,"(")) parens++;
        else if (at(p,j,")")) parens--;
        i=j+1; first=0;
    }
}
static int group_part(const Parser *p,size_t i) {
    if (part(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_SYM) return 0;
    Str s=raw(p,i);
    return (s.size==1 && strchr("?*:.-+$/!%~^",s.data[0])) || at(p,i,"::");
}
size_t group_field_end(const Parser *p,size_t start) {
    size_t end=start;
    while (group_part(p,end) && (end==start || p->t[end-1].b.byte==p->t[end].a.byte)) end++;
    return end;
}
size_t selector_list_end(const Parser *p,size_t i,int kind) {
    for (;;) {
        size_t j=nonl(p,i),end=group_field_end(p,j);
        if (j==end) return j;
        if (at(p,j,".")) {
            size_t k=j+1;
            while (k<end && at(p,k,".")) k++;
            if (k==end) return j;
        }
        size_t after=nonl(p,end);
        if (at(p,after,"=") || at(p,after,"{")) return j;
        if (kind && selection_option(p,kind,j,&end)) { i=end; continue; }
        if ((end==j+1 && p->t[j].tag==T_ID &&
            (starts(p,j,TOP) || (j!=i && (starts_line(p,j) || op_start(p,j))))) ||
            (j!=i && (at(p,end,"NOT") || at(p,end,"NET") || has(p,end,F_INFIX_BP)))) return j;
        i=end;
    }
}
static size_t include_end(const Parser *p,size_t head) {
    size_t i=head+1;
    /* A compact filename can contain both statement keywords and ${...}.
       Keep extra fields in the recovery span, but not a following statement. */
    while (i<p->limit) {
        Tag tag=p->t[i].tag;
        if (tag==T_NL || tag==T_PP || tag==T_AT || at(p,i,"{") || at(p,i,"}") ||
            at(p,i,"]") || at(p,i,")")) break;
        if (i>head+1 && p->t[i-1].b.byte!=p->t[i].a.byte && starts(p,i,TOP)) break;
        i=compact_field_end(p,i,1);
    }
    return i;
}
static int standalone_command_at(const Parser *p,size_t i,int operations) {
    if (p->t[i-1].b.byte==p->t[i].a.byte) return 0;
    size_t end;
    const ManualCommand *m=manual_at(p,i,&end);
    if (!m || (!operations && m->route==M_OPERATION) || compact_field_end(p,end-1,1)!=end) return 0;
    size_t next=nonl(p,end);
    if (at(p,next,":") || at(p,next,"::")) return 0;
    /* M_NONE includes both operations and statements with dedicated parsers. */
    return operations || m->route!=M_NONE || starts_line(p,i) || !strcmp(m->name,"SNAP OFFGRID") ||
           !strncmp(m->name,"DFM SPEC ",9);
}
/* A bare input can continue into another infix; a prefix operation starts a new check. */
static int boolean_rhs_at(const Parser *p,size_t i) {
    if (at(p,i,"[")) return !at(p,nonl(p,i+1),"PROPERTY");
    if (at(p,i+1,":") || at(p,i+1,"::")) return !field_definition(p,i);
    if (starts_line(p,i) || op_start(p,i)) return 0;
    return !(has(p,i,PREFIX_FLAGS) && i+1<p->limit && p->t[i+1].tag==T_NUM);
}
static int group_recovery_boundary(const Parser *p,size_t i,Mode mode) {
    if (i>=p->limit) return 0;
    if (p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}") || (mode==PROPERTY && at(p,i,"]"))) return 1;
    return can_expr(p,i) && !boolean_rhs_at(p,i);
}
static size_t scan_unit(const Parser *p,size_t start,Mode mode,int expression,int statement_head) {
    size_t i=start,depth=0,group=SIZE_MAX,brackets=0;
    size_t name_tail=name_end(p,start);
    size_t eq=nonl(p,name_tail),rhs=at(p,eq,"=") ? nonl(p,eq+1) : start;
    if (statement_head && at(p,start,"#INCLUDE")) return include_end(p,start);
    if (statement_head && rhs==start && name_tail==start+1) {
        if (at(p,start,"INCLUDE")) return include_end(p,start);
        if (at(p,start,"TRACE") && at(p,start+1,"PROPERTY")) return trace_end(p,start+2);
        if ((mode==TOP||mode==MACRO) && at(p,start,"GROUP")) return selector_list_end(p,start+1,0);
        if ((mode==TOP||mode==MACRO) && at(p,start,"ATTACH")) return layer_operands_end(p,start+1,0,2);
        if (mode==TOP && (at(p,start,"CONNECT")||at(p,start,"SCONNECT"))) return layer_list_end(p,start+1,1);
    }
    int modifiers=0,dfm_bracket=0,dfm=at(p,rhs,"DFM") && at(p,nonl(p,rhs+1),"PROPERTY");
    size_t head_end=rhs; const ManualCommand *manual=manual_at(p,rhs,&head_end);
    if (statement_head && rhs==start && manual && (mode==TOP || mode==MACRO || mode==RULE || mode==PROPERTY)) {
        int selection=selection_name(manual->name);
        if (selection) return selector_list_end(p,head_end,selection);
    }
    int layered_tail=at(p,rhs,"STAMP") || (at(p,rhs,"DFM") && at(p,nonl(p,rhs+1),"DIRECTION"));
    if (statement_head && (mode==TOP||mode==MACRO) && rhs==start && manual && !strcmp(manual->name,"LABEL ORDER"))
        return layer_list_end(p,head_end,0);
    int copy_list=at(p,rhs,"DFM") && at(p,nonl(p,rhs+1),"COPY");
    int dv=at(p,rhs,"DFM") && at(p,nonl(p,rhs+1),"DV");
    size_t variant=dv ? nonl(p,nonl(p,rhs+1)+1) : rhs;
    size_t override_arg=dv && at(p,variant,"OVERRIDE") ? nonl(p,variant+1) : SIZE_MAX;
    size_t pattern_arg=SIZE_MAX;
    if (at(p,rhs,"DFM") && manual && !strcmp(manual->name,"DFM PATTERN MATCH")) {
        size_t unmerged=nonl(p,head_end);
        if (at(p,unmerged,"UNMERGED")) pattern_arg=nonl(p,unmerged+1);
    }
    int boolean_list=has(p,rhs,F_PREFIX_BOOLEAN_OPS) && at(p,eq,"=");
    int density=at(p,rhs,"DENSITY")||(at(p,rhs,"NET")&&at(p,nonl(p,rhs+1),"AREA"));
    int fixed=(at(p,start,"SNAP") && at(p,start+1,"OFFGRID")) || at(p,start,"POLYGON");
    int directive=name_tail<=start+1 && has(p,start,F_DIRECTIVE_HEAD) && !has(p,start,PREFIX_FLAGS|F_TOP_LEVEL_EXPLICIT_HEADS) &&
                  !at(p,nonl(p,name_tail),"=");
    int disconnect=statement_head && mode==TOP && rhs==start && name_tail==start+1 && at(p,start,"DISCONNECT");
    /* Do not extend recovery lookahead into an assignment or a known command. */
    int top_head=statement_head && mode==TOP && start<p->limit && rhs==start;
    int unknown=top_head && p->t[start].tag==T_SYM && !can_expr(p,start) && !has(p,start,F_COMPARISON_SYMBOLS);
    int bare_fields=top_head && p->t[start].tag==T_ID &&
                    !manual && !has(p,start,PREFIX_FLAGS|F_SIMPLE_KEYWORD_DIRECTIVES) && !starts_line(p,start);
    int primary=statement_head && expression && has(p,rhs,F_GENERIC_PREFIX_OPS);
    while (i<p->limit) {
        Tag t=p->t[i].tag;
        int recovering=unknown || (bare_fields && i>start+1);
        if (bare_fields && (!part(p,i) || has(p,i,F_INFIX_BP|PREFIX_FLAGS))) bare_fields=0;
        if (recovering && !depth && i>start && (t==T_STR || t==T_NUM) && field_definition(p,i)) break;
        if (i==rhs && manual && manual->route==M_OPERATION) { i=head_end; continue; }
        /* Keep a misplaced block together so its contents cannot escape as
           separate statements. A newline after '=' still ends the assignment. */
        if (at(p,i,"{") && ((i==start && mode==TOP) || (i==rhs && i==eq+1 && at(p,eq,"=")))) {
            size_t braces=1;
            for (i++;i<p->limit;i++) {
                if (at(p,i,"{")) braces++;
                else if (at(p,i,"}") && !--braces) return i+1;
            }
            return i;
        }
        if (!depth && (t==T_PP||at(p,i,"{")||at(p,i,"}"))) break;
        if (!depth && t==T_AT) { if (mode==TOP && !expression) i++; break; }
        if (group!=SIZE_MAX && !brackets && (t==T_NL || at(p,i,"}") || at(p,i,"]"))) {
            size_t next=nonl(p,i);
            if (p->trace_pairs && group_recovery_boundary(p,next,mode)) {
                if (closing_bracket(p,group)>=p->limit) return next;
                group=SIZE_MAX; /* A balanced group owns all its internal lines. */
            }
        }
        if (at(p,i,"]")||at(p,i,")")) {
            if (!depth) break;
            if (brackets && at(p,i,"]")) brackets--;
            if (!--depth) group=SIZE_MAX;
            i++; continue;
        }
        if (at(p,i,"[")||at(p,i,"(")) {
            if (dfm && !depth && at(p,i,"[")) dfm_bracket=1;
            if (at(p,i,"[")) brackets++;
            else if (!depth && !directive && (rhs!=start || can_expr(p,start))) group=i;
            depth++; i++; continue;
        }
        if (!depth && t==T_NL) {
            size_t j=nonl(p,i);
            /* A standalone layer name may be the left side of an arithmetic
               expression. Extra bare words before the newline rule this out. */
            if (top_head && part(p,start) && has(p,j,F_ARITHMETIC_BP) && !manual && !directive) {
                if (i==name_tail && !starts_line(p,start)) { i=j; continue; }
                if (name_tail>start+1 && i>name_tail && !has(p,start,PREFIX_FLAGS)) {
                    size_t k=name_tail;
                    while (k<i && part(p,k) && !has(p,k,F_INFIX_BP|PREFIX_FLAGS)) k++;
                    if (k==i) break;
                }
            }
            /* The leading name and expression operands may wrap around a qualifier. */
            if (i<name_tail || (i<eq && at(p,eq,"="))) { i=j; continue; }
            if (expression && i>rhs &&
                ((part(p,i-1) && at(p,j,"::") && part(p,nonl(p,j+1))) ||
                 (at(p,i-1,"::") && part(p,j)))) { i=j; continue; }
            int closed_modifier=i>=2 && (compound_modifier_at(p,i-2) || (at(p,i-2,"BY") && at(p,i-1,"NET")));
            /* A bare rule output may not be classified as an expression yet.
               Exclude prefix lists, qualified names and the DFM OR command. */
            int boolean_rhs=i>rhs+1 && has(p,i-1,F_PREFIX_BOOLEAN_OPS) &&
                (expression || (!directive && !manual && can_expr(p,rhs))) &&
                (part(p,i-2) || at(p,i-2,")") || at(p,i-2,"]")) && !at(p,i-2,"DFM");
            if ((expression || boolean_rhs) && part(p,j) &&
                (at(p,nonl(p,name_end(p,j)),"=") || rule_brace(p,j)!=SIZE_MAX)) break;
            if (at(p,start,"VARIABLE") && starts_line(p,j) && !at(p,j,"INCLUDE")) break;
            if (primary && i>rhs) {
                primary=0;
                size_t end=continued_primary(p,rhs,j);
                if (end) { i=end; continue; }
                /* A rejected dynamic suffix must not become an operand just
                   because the preceding DFM or RET is a prefix operator. */
                if (i==rhs+1 && (at(p,rhs,"DFM") || at(p,rhs,"RET")) && j<p->limit &&
                    (p->t[j].tag==T_STR || at(p,j+1,":") || at(p,j+1,"::") ||
                     (has(p,j,PREFIX_FLAGS) && j+1<p->limit && p->t[j+1].tag==T_NUM))) break;
            }
            if (expression && continues_head(p,rhs,i,j)) { i=j; continue; }
            if (boolean_rhs && can_expr(p,j)) {
                if (!boolean_rhs_at(p,j)) break;
                i=j; continue;
            }
            if (expression && has(p,j,F_MODIFIER_STARTERS) && infix_line(p,j) && !at(p,name_end(p,j),"BY")) break;
            if (manual && manual->name && !strcmp(manual->name,"EXPAND TEXT") && !starts_line(p,j) &&
                (i==head_end || at(p,j,"BY") || at(p,i-1,"BY") || at(p,j,"PRIMARY") || at(p,j,"CASE") ||
                 at(p,i-1,"PRIMARY") || at(p,i-1,"CASE") || (part(p,j) && at(p,nonl(p,name_end(p,j)),"BY")))) {
                i=j; continue;
            }
            if (expression && i>start && at(p,i-1,"NET") && at(p,j,"INTERACT")) { i=j; continue; }
            if (at(p,rhs,"PATHCHK") && pathchk_option(p,j)) { i=j; continue; }
            if (at(p,start,"DEVICE") && device_option(p,j)) { i=j; continue; }
            if (dfm_bracket && at(p,j,"(")) break;
            if ((j==override_arg || j==pattern_arg) && (at(p,j,"CMACRO")||at(p,j,"FMACRO"))) { i=j; continue; }
            if (boolean_list && at(p,j,"(") && p->t[j].a.column>p->t[start].a.column && !infix_line(p,j)) { i=j; continue; }
            if (boolean_list && part(p,j) && p->t[j].a.column>p->t[rhs].a.column && !starts_line(p,j) && !op_start(p,j)) {
                size_t after=name_end(p,j);
                if (after>=p->limit || p->t[after].tag==T_NL || at(p,after,"}")) { i=j; continue; }
            }
            if ((dv && at(p,j,"DVPARAMS")) || ((density || dv) && at(p,j,"RDB") &&
                (mode!=TOP || at(p,variant,"ANALYZE") || p->t[j].a.column>p->t[start].a.column))) { i=j; continue; }
            if (copy_list && j<p->limit &&
                !starts_line(p,j) && !op_start(p,j) && !infix_line(p,j) && (at(p,j,"(")||part(p,j))) { i=j; continue; }
            if (at(p,rhs,"EXTENT") && i==rhs+1 && part(p,j)) {
                size_t next=name_end(p,j);
                if (has(p,next,F_INFIX_BP) || at(p,next,"NOT") || at(p,next,"=")) break;
            }
            if (dfm && part(p,j) && infix_line(p,j)) break;
            if (fixed && can_expr(p,j) && !starts_line(p,j) && !op_start(p,j) &&
                !(at(p,start,"SNAP") && i>start+2)) { i=j; continue; }
            if (at(p,rhs,"SNAP") && j<p->limit && p->t[j].tag==T_NUM && !starts_line(p,j)) { i=j; continue; }
            if (dfm && can_expr(p,j) && !starts_line(p,j) && !op_start(p,j) &&
                (!part(p,j) || (name_end(p,j)<p->limit && p->t[name_end(p,j)].tag!=T_NL))) { i=j; continue; }
            if ((directive && at(p,j,"[") && !at(p,nonl(p,j+1),"PROPERTY")) ||
                (expression && i>start && (at(p,j,"?")||at(p,j,":")))) { i=j; continue; }
            if (expression && i>start && j<p->limit &&
                (has(p,i-1,F_ARITHMETIC_BP|F_INFIX_BP|F_COMPARISON_SYMBOLS) || at(p,i-1,"=") || at(p,i-1,"?") || at(p,i-1,":") ||
                 (!starts(p,j,TOP) && (has(p,j,F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS) ||
                  ((has(p,j,F_INFIX_BP|F_MODIFIER_STARTERS)||at(p,j,"[")) && !op_start(p,j)) ||
                  (has(p,i-1,PREFIX_FLAGS) && !closed_modifier && !op_start(p,j)))))) { i=j; continue; }
            break;
        }
        if (!depth && i>=name_tail && i>start && p->t[i].tag==T_ID && !at(p,i-1,"=") &&
            !at(p,i-1,":") && !at(p,i-1,"::")) {
            if ((disconnect || recovering) && standalone_command_at(p,i,unknown)) break;
            if (i>start+1 && at(p,i,"INCLUDE") && at(p,start,"VARIABLE")) return include_end(p,i);
            if (at(p,start,"DEVICE") && device_option(p,i)) { i+=(size_t)device_option(p,i); continue; }
            if (((at(p,i,"CMACRO")||at(p,i,"FMACRO")) && expression && (has(p,i-1,F_INFIX_BP|PREFIX_FLAGS)||at(p,i-1,"(")||i==pattern_arg)) ||
                (at(p,i,"CMACRO") && (at(p,start,"DEVICE")||i==override_arg))) { i++; continue; }
            int split=directive ? (at(p,nonl(p,name_end(p,i)),"=") || rule_brace(p,i)!=SIZE_MAX ||
                (has(p,i,F_DIRECTIVE_SAME_LINE_HEADS) && has(p,nonl(p,i+1),F_DIRECTIVE_SECONDARY_WORDS))) : starts(p,i,mode);
            if (at(p,start,"VARIABLE") && i>start+2 && at(p,i,"PRECISION") &&
                !has(p,i-1,F_ARITHMETIC_BP)) split=1;
            if (split && at(p,i,"OUTPUT") && i+1<p->limit && p->t[i+1].tag==T_STR && at(p,rhs,"DFM")) {
                size_t family=nonl(p,rhs+1),wrap=nonl(p,family+1);
                if (at(p,family,"FILL") && at(p,wrap,"WRAP") && i>wrap+1) split=0;
            }
            /* A bare infix operation also needs its right operand, even when
               that name resembles the start of a same-line directive. */
            int infix_rhs=top_head && !directive && !manual && !unknown && i>name_tail &&
                          has(p,i-1,F_INFIX_BP) && has(p,i-1,PREFIX_FLAGS);
            if (split && !infix_rhs && !(expression && (has(p,i,F_MODIFIER_STARTERS)||has(p,i-1,PREFIX_FLAGS))) &&
                !(at(p,start,"VARIABLE") && at(p,i,"INCLUDE"))) break;
            /* BY is a field of these operations, not the end of a reordered Boolean expression. */
            if (expression && modifiers && !(layered_tail && has(p,i,F_INFIX_BP)) &&
                i+1<p->limit && p->t[i+1].tag!=T_NL && op_start(p,i) &&
                !has(p,i,F_MODIFIER_STARTERS) && !at(p,i-1,"BY") && !compound_modifier_at(p,i-1)) break;
        }
        if (!depth && i>rhs && has(p,i,F_COMPARISON_SYMBOLS|F_MODIFIER_STARTERS)) modifiers=1;
        i++;
    }
    return i;
}
size_t unit_end(const Parser *p,size_t start,Mode mode,int expression) {
    return scan_unit(p,start,mode,expression,1);
}
/* The grammar may claim a new line at a statement boundary, never across
   an enclosing delimiter, preprocessor boundary, or narrowed expression. */
void statement_lookahead(const Parser *p,Parser *look) {
    *look=*p;
    if (p->limit==p->window.end && p->limit<p->window.ceiling && p->t[p->limit].tag==T_NL)
        look->limit=p->window.ceiling;
}
void operation_lookahead(const Parser *p,Parser *look) {
    statement_lookahead(p,look);
    /* Generic modifier windows can end before a same-line infix word.
       The operation must verify it belongs to the expression before claiming it. */
    if (p->limit==p->window.end && p->limit<p->window.ceiling && p->t[p->limit].tag==T_ID)
        look->limit=p->window.ceiling;
}
void claim_token(Parser *p,const Parser *look,size_t token) {
    if (token>=look->limit) return;
    if (token>=p->limit) {
        /* A claimed operand can end in a statement keyword, as in scope::group. */
        size_t end=scan_unit(look,token,p->window.mode,p->window.expression,0);
        p->limit=p->window.end=end>token ? end : token+1;
    } else if (!p->window.claimed) return;
    /* Recovery skips confirmed syntax, not the rest of a speculative unit. */
    if (p->window.claimed<=token) p->window.claimed=token+1;
}
V *scalar(Parser *p) {
    size_t a=p->i;
    if (a>=p->limit) syntax(p,"Expected an argument");
    if (take(p,"[")) {
        size_t depth=1;
        while (p->i<p->limit && depth) {
            if (take(p,"[")) depth++; else if (take(p,"]")) depth--; else p->i++;
        }
        return strv(p->d,pack(p,a,p->i,2,0,0));
    }
    if (at(p,a,"(")) return expr(p,0,SCALAR);
    p->i++;
    if (p->t[a].tag==T_STR) return quotedv(p->d,spelling(p,a));
    return p->t[a].tag==T_NUM ? numv(p->d,raw(p,a)) : strv(p->d,spelling(p,a));
}
V *pair(Doc *d,V *a,V *b) { V *v=list(d); add(d,v,a); add(d,v,b); return v; }
