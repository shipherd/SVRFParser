#include "typed_directives.h"
#include "directive_scalars.h"

static const char *const modes[]={"APPEND","REPLACE",NULL};

int layout_property_audit_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LAYOUT") &&
           equals(svrf_text(svrf_at(words,1)),"PROPERTY") && equals(svrf_text(svrf_at(words,2)),"AUDIT");
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count inputs after the full head, not inside a nested right operand. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !qualifier(p,right+1)) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int audit_statement(const Parser *p,size_t i,size_t end) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (end==SIZE_MAX) return 0;
    if (field_definition(p,i) || (end==i+1 && p->t[i].tag==T_ID && field_starts_statement(p,i))) return 1;
    if (end<p->limit && p->t[end].tag==T_ID &&
        (compact_field_end(p,end,0)!=end+1 || qualifier(p,nonl(p,end+1)))) return 0;
    /* A negated measurement may supply its own input or follow one directly. */
    size_t op=at(p,end,"NOT") && !field_definition(p,end) ? nonl(p,end+1) : end;
    if (has(p,op,F_MEASUREMENT_OPS) && !qualifier(p,op+1) && !field_definition(p,op))
        return has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS);
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return !prefix_operation(p,end);
    if (measure_key(p,end,size) && measure_key(p,nonl(p,end+1),by)) return 1;
    if (at(p,end,"AND") && !qualifier(p,end+1) &&
        !field_definition(p,end) && has(p,nonl(p,end+1),F_COMPARISON_SYMBOLS)) return 1;
    /* Generic statement lookahead only sees qualifiers on the same line. */
    if (end>i+1 && p->t[i].tag==T_ID && p->t[i+1].tag==T_NL) return 0;
    return scalar_boundary(p,i,0);
}

static size_t audit_field_end(const Parser *p,size_t i) {
    /* A compact path can end at a qualifier before a quoted or wrapped part. */
    for (;;) {
        size_t end=p->t[i].tag==T_STR ? i+1 : compact_field_end(p,i,0);
        size_t sep=qualifier(p,end-1) ? end-1 : nonl(p,end);
        if (!qualifier(p,sep)) return end;
        size_t next=nonl(p,sep+1);
        if (!part(p,next)) return sep+1;
        /* A dangling separator must not borrow a following definition or operation. */
        if (sep<=end && p->t[sep].b.byte!=p->t[next].a.byte &&
            (p->t[sep-1].b.byte==p->t[sep].a.byte || next!=sep+1) &&
            audit_statement(p,next,name_end(p,next))) return sep+1;
        i=next;
    }
}

static int boundary(const Parser *p,size_t i) {
    if (part(p,i)) {
        size_t end=audit_field_end(p,i);
        if (qualifier(p,end-1) || (end>i+1 && name_end(p,i)!=end)) return 0;
        return audit_statement(p,i,end);
    }
    if (at(p,i,"(")) return audit_statement(p,i,measure_atom_end(p,i));
    return scalar_boundary(p,i,0);
}

static void bad_field(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close>=p->limit) {
                p->i=end;
                reject_bracket_field(p,lit("A layout audit string"));
            }
            end=close+1;
        } else if (part(p,end) || at(p,end,"$")) end=audit_field_end(p,end);
        else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        } else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

void parse_layout_property_audit(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    /* AUDIT may be the name of the next assignment or rule check. */
    if (field_definition(p,p->i-1)) {
        ((List *)get(n,"keywords"))->n--;
        p->i--;
        return;
    }
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int mode=0;
    while (!boundary(p,i)) {
        size_t end=audit_field_end(p,i);
        if (end==i+1 && (mode=measure_key(p,i,modes))) break;
        int path=end>i+1 && (at(p,i,"/") || at(p,i,"\\") || at(p,i,".") || at(p,i,"~"));
        if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR && !at(p,i,"$") && !path)
            bad_field(p,i,"Expected a layout audit string");
        for (size_t j=i;j<end;j++) {
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
                bad_field(p,j,"Unterminated audit string");
            if (at(p,j,"+") || at(p,j,"*")) bad_field(p,j,"Quote operators in a layout audit string");
            if (qualifier(p,j) && (j+1==end || qualifier(p,j+1))) bad_field(p,j,"Incomplete audit string");
        }
        p->i=end;
        int quoted=p->t[i].tag==T_STR && end==i+1;
        Str text=quoted ? spelling(p,i) : pack(p,i,end,0,0,0);
        add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,
                                   quoted ? "value" : "name",strv(p->d,text),i));
        i=nonl(p,p->i);
    }
    if (svrf_count(args)<2)
        bad_field(p,i,svrf_count(args) ? "Expected an audit property value" : "Expected an audit property name");
    if (mode) {
        p->i=i+1;
        add(p->d,args,measure_option(p,modes[mode-1],list(p->d),i));
        i=nonl(p,p->i);
        if (!boundary(p,i)) bad_field(p,i,"Unexpected field after LAYOUT PROPERTY AUDIT mode");
    }
    p->window=outer;
}

static Str resolved(Doc *d,const V *item) {
    Str text=svrf_text(svrf_field(item,is_node(item,N_TraceName) ? "name" : "value"));
    /* Only component quotes remain in TraceName. A literal is already decoded. */
    if (is_node(item,N_TraceName) && (memchr(text.data,'"',text.size) || memchr(text.data,'\'',text.size))) {
        Span span=svrf_node_span(item);
        if (span.end.byte<=d->size) {
            Parser view={.d=d};
            size_t invalid;
            Temp *tokens=lex(d,span.begin,span.end.byte,1,&view.t,&view.n,&invalid);
            view.limit=view.n-1;
            if (!invalid) text=pack(&view,0,view.limit,0,1,0);
            temp_drop(d,tokens);
        }
    }
    if (!text.size || text.data[0]!='$') return text;
    size_t start=text.size>1 && text.data[1]=='{' ? 2 : 1;
    if (start==text.size || !alpha_((unsigned char)text.data[start])) return (Str){0};
    size_t end=start+1;
    while (end<text.size && (alpha_((unsigned char)text.data[end]) || digit_((unsigned char)text.data[end])))
        end++;
    if (start==2 && (end==text.size || text.data[end]!='}')) return (Str){0};
    char *name=alloc_mem(d,end-start+1);
    memcpy(name,text.data+start,end-start);
    name[end-start]=0;
    const char *value=getenv(name);
#if defined(__MSYS__) || defined(__CYGWIN__)
    if (!value) {
        for (size_t i=0;i<end-start;i++)
            if (name[i]>='a' && name[i]<='z') name[i]=(char)(name[i]-'a'+'A');
        value=getenv(name);
    }
#endif
    if (!value || !*value) return (Str){0};
    /* A later getenv can invalidate the previous result. */
    size_t size=strlen(value);
    char *copy=alloc_mem(d,size+1);
    memcpy(copy,value,size+1);
    return join(d,(Str){copy,size},sub(text,end+(start==2),text.size));
}

void validate_layout_property_audit(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *item=svrf_at(args,i);
        if (is_node(item,N_GeometryOption)) continue;
        Str value=resolved(d,item);
        if (!value.size)
            diagnostic(d,"semantic.directive.invalid_value",
                       lit(value.data ? "Expected a nonempty audit string" : "Unresolved audit environment variable"),
                       SVRF_ERROR,svrf_value_span(item));
    }
}

typedef struct Property {
    struct Property *next;
    Str name;
    PPPath *owners;
} Property;

typedef struct { PPIndex *guards; Property **buckets; size_t capacity; } Audit;

static void check_property(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !layout_property_audit_head(n)) return;
    Audit *audit=ctx;
    V *site=(V *)svrf_at(get(n,"arguments"),0);
    Str name=resolved(d,site);
    if (!name.size) return;
    Property **slot=audit->buckets+str_hash(name)%audit->capacity;
    while (*slot && !equal((*slot)->name,name)) slot=&(*slot)->next;
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(Property){.name=name};
    }
    int level=pp_coverage(audit->guards,(*slot)->owners,region);
    if (level) result_config_note(d,site,"semantic.layout_property_audit.duplicate",
                                  "Repeated layout audit property",level==2);
    pp_remember(audit->guards,&(*slot)->owners,region);
}

void check_layout_property_audit(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Audit audit={.guards=guards,.capacity=svrf_count(statements)+64};
    audit.buckets=alloc_array(d,audit.capacity,sizeof(*audit.buckets));
    memset(audit.buckets,0,audit.capacity*sizeof(*audit.buckets));
    pp_visit_configuration(d,statements,guards,root,check_property,&audit);
}
