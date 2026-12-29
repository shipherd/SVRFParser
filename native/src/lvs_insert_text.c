#include "directive_scalars.h"
#include "typed_directives.h"
#include <ctype.h>

enum { LAYOUT_SIDE=1, SOURCE_SIDE, TEXT_KEY, SUBCIRCUIT_KEY };
static const char *const keys[]={"LAYOUT","SOURCE","TEXT","SUBCIRCUIT",NULL};

int lvs_insert_text_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"SPICE") && equals(svrf_text(svrf_at(words,2)),"INSERT");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return part(p,i) && next_layer_infix(&view);
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int postfix(const Parser *p,size_t i) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (measure_key(p,i,size)) return measure_key(p,nonl(p,i+1),by);
    return (has(p,i,F_MEASUREMENT_OPS) || at(p,i,"AND")) && !separator(p,i+1) &&
           !field_definition(p,i) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && !separator(p,nonl(p,i+1)) && !infix_at(p,i) && !postfix(p,i+1) ? k : 0;
}

static int operand_statement(const Parser *p,size_t i,size_t end,int cell_slot) {
    if (end==SIZE_MAX) return 0;
    if (field_definition(p,i) || postfix(p,end)) return 1;
    if (!cell_slot || !infix_at(p,i))
        return end==i+1 || at(p,i,"(") ? scalar_boundary(p,i,0) : infix_at(p,i);
    if (end==i+1 && field_starts_statement(p,i)) return 1;
    /* Count operands after the full prefix head before treating a required
       target as the left operand of the following operation. */
    if (at(p,end,"NOT")) {
        size_t op=nonl(p,end+1);
        if (has(p,op,F_MEASUREMENT_OPS) && !separator(p,op+1) && !field_definition(p,op)) return postfix(p,op);
    }
    if (!field_starts_statement(p,end)) return 1;
    size_t after;
    if (!expression_head(p,end,&after)) after=end+1;
    size_t left=nonl(p,after),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 1;
    if (at(p,end,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 0;
    return measure_atom_end(p,right)==SIZE_MAX ||
           (has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) ||
           field_definition(p,right) || field_starts_statement(p,right);
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1,sep;
    while (separator(p,sep=nonl(p,end))) {
        size_t next=nonl(p,sep+1);
        if (!part(p,next)) return sep;
        /* Allow spaced qualifiers around keywords, but protect the next statement. */
        if (p->t[sep].b.byte!=p->t[next].a.byte) {
            int attached=p->t[end-1].b.byte==p->t[sep].a.byte;
            if (field_definition(p,next) || ((attached || next!=sep+1) &&
                operand_statement(p,next,name_end(p,next),1))) return sep;
        }
        end=next+1;
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) return operand_statement(p,i,measure_atom_end(p,i),0);
    if (!part(p,i)) return 0;
    size_t end=local_name_end(p,i);
    return !separator(p,end) && operand_statement(p,i,end,0);
}

static void bad(Parser *p,size_t i,Str message) {
    size_t end=i;
    for (;;) {
        /* Keep a misplaced TEXT block with this malformed insertion. */
        if (key(p,end)==TEXT_KEY && at(p,nonl(p,end+1),"[")) end=nonl(p,end+1);
        if (boundary(p,end)) break;
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (part(p,end)) {
            /* Do not resume on a keyword embedded in a rejected field. */
            end=local_name_end(p,end);
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        } else end++;
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static Str trimmed(Str text) {
    size_t i=0,j=text.size;
    while (i<j && isspace((unsigned char)text.data[i])) i++;
    while (j>i && isspace((unsigned char)text.data[j-1])) j--;
    return sub(text,i,j);
}

static V *block(Parser *p) {
    size_t i=nonl(p,p->i);
    if (!at(p,i,"[")) bad(p,i,lit("Expected a SPICE text block"));
    size_t close=closing_bracket(p,i);
    if (close>=p->limit) bad(p,i,lit("Unclosed SPICE text block"));
    /* The payload was skipped as a comment. Preserve it, including whitespace. */
    Span span=range(p,i,close+1);
    Str text=verbatim_source(p->d,span),inner=trimmed(sub(text,1,text.size-1));
    size_t j=2;
    while (j+1<inner.size && (inner.data[j]!='*' || inner.data[j+1]!='/')) j++;
    if (inner.size<4 || inner.data[0]!='/' || inner.data[1]!='*' || j+2!=inner.size)
        bad(p,i,lit("Expected a comment-wrapped SPICE text block"));
    p->i=close+1;
    V *value=node(p->d,N_OperationClause,span);
    field(value,"text",strv(p->d,text));
    return value;
}

static V *cell(Parser *p) {
    size_t i=nonl(p,p->i);
    if (!part(p,i) || p->t[i].tag==T_NUM) bad(p,i,lit("Expected a subcircuit name"));
    size_t end=local_name_end(p,i);
    if (separator(p,end)) bad(p,end,lit("Expected a qualified subcircuit name"));
    if (operand_statement(p,i,end,1) || key(p,i)==SUBCIRCUIT_KEY)
        bad(p,i,lit("Expected a subcircuit name"));
    for (size_t j=i;j<end;j++) {
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            bad(p,j,lit("Unterminated subcircuit name"));
        if (p->t[j].tag==T_ID && memchr(raw(p,j).data,'?',raw(p,j).size))
            bad(p,j,lit("Quote subcircuit names containing ?"));
    }
    p->i=end;
    int quoted=p->t[i].tag==T_STR && end==i+1;
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : pack(p,i,end,0,0,0)));
    return name;
}

static size_t text_statement(const Parser *p,size_t side,size_t text) {
    /* An incomplete insert can precede a TEXT command or a layout label. */
    size_t first=nonl(p,text+1),end=text;
    if (at(p,first,"[")) return SIZE_MAX;
    if (manual_at(p,text,&end) && end>text+1) return text;
    if (!part(p,first) || boundary(p,first)) return SIZE_MAX;
    size_t i=nonl(p,compact_field_end(p,first,0));
    int erase=p->t[first].tag==T_NUM && i<p->limit && p->t[i].tag==T_NUM;
    for (int k=0;k<2;k++) {
        if (at(p,i,"+") || at(p,i,"-")) i=nonl(p,i+1);
        if (!part(p,i) || p->t[i].tag==T_STR || boundary(p,i)) return erase ? text : SIZE_MAX;
        i=nonl(p,i+1);
    }
    if (part(p,i) && !boundary(p,i)) return at(p,side,"LAYOUT") ? side : text;
    return SIZE_MAX;
}

void parse_lvs_insert_text(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    size_t i=nonl(p,p->i),end=i;
    int side=key(p,i);
    const ManualCommand *hit=manual_at(p,i,&end);
    if ((side!=LAYOUT_SIDE && side!=SOURCE_SIDE) || (hit && strcmp(hit->name,"LAYOUT TEXT")))
        bad(p,i,lit("Expected LAYOUT or SOURCE in LVS SPICE INSERT"));
    size_t j=nonl(p,i+1);
    if (key(p,j)!=TEXT_KEY) bad(p,j,lit("Expected TEXT in LVS SPICE INSERT"));
    size_t following=text_statement(p,i,j);
    if (following!=SIZE_MAX) bad(p,following,lit("Expected SPICE text before the next statement"));
    p->i=j+1;
    V *args=get(n,"arguments"),*fields=list(p->d);
    add(p->d,fields,block(p));
    add(p->d,args,measure_option(p,side==LAYOUT_SIDE ? "LAYOUT TEXT" : "SOURCE TEXT",fields,i));
    i=nonl(p,p->i);
    if (key(p,i)==SUBCIRCUIT_KEY) {
        p->i=i+1;
        fields=list(p->d);
        add(p->d,fields,cell(p));
        add(p->d,args,measure_option(p,"SUBCIRCUIT",fields,i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) bad(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

static const V *argument(const V *args,size_t i) {
    return svrf_at(svrf_field(svrf_at(args,i),"arguments"),0);
}

static Str cell_name(const V *value) {
    return svrf_text(svrf_field(value,is_node(value,N_TraceName) ? "name" : "value"));
}

static Str comparison_name(Doc *d,const V *value) {
    Str s=cell_name(value);
    if (!is_node(value,N_TraceName) || (!memchr(s.data,'"',s.size) && !memchr(s.data,'\'',s.size))) return s;
    /* Decode quoted components for the key, leaving the printed spelling intact. */
    Span span=svrf_node_span(value);
    if (span.end.byte>d->size) return s;
    Parser view={.d=d};
    size_t invalid;
    Temp *tokens=lex(d,span.begin,span.end.byte,1,&view.t,&view.n,&invalid);
    view.limit=view.n-1;
    if (!invalid) s=pack(&view,0,view.limit,0,1,0);
    temp_drop(d,tokens);
    return s;
}

void validate_lvs_insert_text(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments"),*body=argument(args,0),*name=argument(args,1);
    Str text=svrf_text(svrf_field(body,"text")),inner=trimmed(sub(text,1,text.size-1));
    if (!trimmed(sub(inner,2,inner.size-2)).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected nonempty SPICE text"),
                   SVRF_ERROR,svrf_value_span(body));
    if (name && !cell_name(name).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty subcircuit name"),
                   SVRF_ERROR,svrf_value_span(name));
}

typedef struct Target {
    struct Target *next;
    Str name;
    PPPath *exact[2],*folded[2];
} Target;

typedef struct { PPIndex *guards; PPPath *cases[2]; Target **table; size_t count; } Inserts;

static Target *target(Doc *d,Inserts *state,Str name) {
    Target **bucket=state->table+str_hash(name)%state->count;
    for (Target *t=*bucket;t;t=t->next) if (equal(t->name,name)) return t;
    Target *t=alloc_mem(d,sizeof(*t));
    *t=(Target){.name=name,.next=*bucket};
    return *bucket=t;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Inserts *state=ctx;
    if (lvs_insert_text_head(n)) state->count++;
    unsigned flags=trace_case_flags(n);
    if (flags&(1u<<TRACE_LAYOUT_CASE)) pp_remember(state->guards,state->cases,region);
    if (flags&(1u<<TRACE_SOURCE_CASE)) pp_remember(state->guards,state->cases+1,region);
}

static void check_target(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_insert_text_head(n)) return;
    Inserts *state=ctx;
    const V *args=get(n,"arguments"),*value=argument(args,1);
    int side=equals(svrf_text(svrf_field(svrf_at(args,0),"kind")),"SOURCE TEXT");
    Str name=value ? comparison_name(d,value) : lit("");
    if (value && !name.size) return;
    PPPath **same=target(d,state,name)->exact+side;
    PPPath **insensitive=target(d,state,upper(d,name))->folded+side;
    int level=pp_coverage(state->guards,*same,region);
    int folded=pp_coverage_excluding(state->guards,*insensitive,state->cases[side],region);
    if (level || folded)
        result_config_note(d,n,"semantic.lvs_spice.duplicate_insert","Repeated SPICE insertion for this target",
                           level==2 || folded==2);
    pp_remember(state->guards,same,region);
    pp_remember(state->guards,insensitive,region);
}

void check_lvs_insert_text(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Inserts state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&state);
    if (state.count<2) return;
    state.table=alloc_array(d,state.count,sizeof(*state.table));
    memset(state.table,0,state.count*sizeof(*state.table));
    pp_visit_configuration(d,statements,guards,root,check_target,&state);
}
