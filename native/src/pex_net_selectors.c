#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { XACT_LEFDEF=1, EXTRACT_EXCLUDE, EXTRACT_INCLUDE };
static const char *const modes[]={"IGNORE","DISTRIBUTE",NULL};
static const char *const options[]={"LAYOUTNAMES","SOURCENAMES","TOPLEVEL","RECURSIVE",NULL};

int pex_net_selectors_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str kind=svrf_text(svrf_at(words,1)),action=svrf_text(svrf_at(words,2));
    if (equals(kind,"XACT") && equals(action,"LEFDEF")) return XACT_LEFDEF;
    if (equals(kind,"EXTRACT") && equals(action,"EXCLUDE")) return EXTRACT_EXCLUDE;
    if (equals(kind,"EXTRACT") && equals(action,"INCLUDE")) return EXTRACT_INCLUDE;
    return 0;
}

static size_t qualifier(const Parser *p,size_t i,int wrap) {
    /* EXTRACT can wrap before a qualifier, never between it and its component. */
    size_t sep=wrap ? nonl(p,i+1) : i+1;
    return at(p,sep,":") || at(p,sep,"::") ? sep : SIZE_MAX;
}

static size_t local_name_end(const Parser *p,size_t i,int wrap) {
    size_t sep;
    while ((sep=qualifier(p,i,wrap))!=SIZE_MAX) {
        if (!part(p,sep+1)) return sep;
        if (p->t[i].b.byte==p->t[sep].a.byte && p->t[sep].b.byte!=p->t[sep+1].a.byte) return sep;
        i=sep+1;
    }
    return i+1;
}

static int statement_at(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID || qualifier(p,i,1)!=SIZE_MAX) return 0;
    size_t end;
    if (at(p,i,"MASK")) return manual_at(p,i,&end)!=NULL;
    return field_starts_statement(p,i);
}

static int selection_postfix(const Parser *p,size_t op,size_t end) {
    /* A complete prefix can put bounds and flags before its own layer. */
    static const char *const flags[]={"INNER","EMPTY","SINGULAR","ALSO","PRECISE",NULL};
    static const char *const space[]={"SPACE",NULL};
    size_t stop=end,arg;
    for (;;) {
        arg=nonl(p,stop);
        if (has(p,arg,F_COMPARISON_SYMBOLS)) {
            stop=measure_scalar_end(p,nonl(p,arg+1),statement_at);
            if (stop==SIZE_MAX) return 1;
        } else if (at(p,end-1,"HOLES") && measure_key(p,arg,flags)) stop=arg+1;
        else if (at(p,end-1,"NEIGHBOR") && measure_key(p,arg,space)) stop=arg+1;
        else break;
    }
    if (stop==end && !at(p,end-1,"HOLES") && !at(p,end-1,"DONUT")) return 0;
    if (statement_at(p,arg) || measure_atom_end(p,arg)==SIZE_MAX || (arg!=stop && infix_line(p,arg))) return 1;
    /* A remaining NEIGHBOR field may be another option instead of a layer. */
    return at(p,end-1,"NEIGHBOR") && !neighbor_separate(p,op,op,1);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL};
    if (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    return 0;
}

/* A complete prefix operation needs no input from the open net list. */
static int prefix_operation(const Parser *p,size_t op,size_t left) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    size_t end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i,int wrap) {
    if (i>=p->limit) return 1;
    size_t op;
    if (part(p,i)) {
        op=local_name_end(p,i,wrap);
        if (at(p,op,":") || at(p,op,"::")) return 0;
        if (statement_at(p,i)) return 1;
    } else if (at(p,i,"(")) op=measure_atom_end(p,i);
    else return p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}");
    if (op>=p->limit || p->t[op].tag!=T_ID || qualifier(p,op,wrap)!=SIZE_MAX || field_definition(p,op)) return 0;
    if (op==i+1 && at(p,i,"WITH") && at(p,op,"LENGTH")) return 1;
    /* Multiword postfix heads need not start with a generic infix word. */
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    size_t left=nonl(p,h ? end : op+1);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"WITH LENGTH") || !strcmp(h->name,"WITH AREA")))
        return qualifier(p,end-1,wrap)==SIZE_MAX && selection_postfix(p,op,end);
    if (h && !strcmp(h->name,"NOT ANGLE")) return has(p,left,F_COMPARISON_SYMBOLS);
    if (h && (!strcmp(h->name,"NET") || !strcmp(h->name,"WITH TEXT") || !strcmp(h->name,"WITH EDGE"))) {
        size_t after=measure_atom_end(p,left);
        if (after!=SIZE_MAX && !statement_at(p,left)) {
            size_t next=nonl(p,after);
            if (next>=p->limit || p->t[next].tag==T_END || p->t[next].tag==T_PP || p->t[next].tag==T_AT ||
                at(p,next,"}") || statement_at(p,next)) return 1;
        }
    }
    if (postfix(p,op)) return 1;
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if (at(p,i,"(")) return has(p,op,F_INFIX_BP) && !at(p,op,"BY");
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return rectangle_postfix(p,end);
    return !prefix_operation(p,op,left);
}

static void issue(Parser *p,size_t i,const char *message,int wrap) {
    size_t end=i;
    while (!boundary(p,end,wrap)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=local_name_end(p,end,wrap)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static int selector_key(const Parser *p,size_t i,const char *const words[],int wrap) {
    int key=measure_key(p,i,words);
    return key && qualifier(p,i,wrap)==SIZE_MAX ? key : 0;
}

void parse_pex_net_selectors(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int extract=kind==EXTRACT_EXCLUDE || kind==EXTRACT_INCLUDE;
    const char *const *reserved=extract ? options : modes;
    if (kind==XACT_LEFDEF) {
        int mode=measure_key(p,i,modes);
        if (!mode || boundary(p,i,extract)) issue(p,i,"Expected IGNORE or DISTRIBUTE",extract);
        p->i=i+1;
        add(p->d,args,measure_option(p,modes[mode-1],list(p->d),i));
    } else {
        for (int group=0;group<2;group++) {
            int key=selector_key(p,i,options,extract);
            if (key && (key-1)/2==group && !boundary(p,i,extract)) {
                p->i=i+1;
                add(p->d,args,measure_option(p,options[key-1],list(p->d),i));
                i=nonl(p,p->i);
            }
        }
    }
    size_t selectors=svrf_count(args);
    while (!boundary(p,i=nonl(p,p->i),extract)) {
        if (!part(p,i) || selector_key(p,i,reserved,extract)) issue(p,i,"Expected a net name",extract);
        size_t end=local_name_end(p,i,extract);
        if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified net name",extract);
        for (size_t j=i;j<end;j++) {
            Str word=raw(p,j);
            if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated net name",extract);
            if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size))
                issue(p,j,"Quote wildcard net names",extract);
        }
        p->i=end;
        int quoted=p->t[i].tag==T_STR && end==i+1;
        Str text=quoted ? spelling(p,i) : pack(p,i,end,0,0,0);
        add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,
                                    quoted ? "value" : "name",strv(p->d,text),i));
    }
    if (svrf_count(args)==selectors) issue(p,i,"Expected a net name",extract);
    p->window=outer;
}

static Str net_text(const V *net) {
    return svrf_text(svrf_field(net,is_node(net,N_TraceName) ? "name" : "value"));
}

static Str mode_key(Doc *d,const V *net) {
    Str name=net_text(net);
    /* Only a TraceName retains quotes and escapes around individual components. */
    if (is_node(net,N_TraceName) && (memchr(name.data,'"',name.size) || memchr(name.data,'\'',name.size))) {
        Span span=svrf_node_span(net);
        Parser view={.d=d};
        size_t bad;
        Temp *tokens=lex(d,span.begin,span.end.byte,1,&view.t,&view.n,&bad);
        view.limit=view.n-1;
        if (!bad) name=pack(&view,0,view.limit,0,1,0);
        temp_drop(d,tokens);
    }
    return upper(d,name);
}

void validate_pex_net_selectors(Doc *d,V *n,int kind) {
    const V *args=get(n,"arguments");
    int recursive=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *net=svrf_at(args,i);
        if (is_node(net,N_GeometryOption)) {
            recursive=equals(svrf_text(svrf_field(net,"kind")),"RECURSIVE");
            continue;
        }
        Str name=net_text(net);
        const char *message=NULL;
        if (!name.size) message="Expected a nonempty net name";
        else if (recursive && memchr(name.data,'/',name.size))
            message="RECURSIVE cannot select a net by path";
        else if (kind!=XACT_LEFDEF) {
            const char *wild=memchr(name.data,'?',name.size);
            if (wild && memchr(wild,'/',name.size-(size_t)(wild-name.data)))
                message="Wildcards are only allowed in the final net name";
        }
        if (message) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(net));
    }
}

typedef struct Net {
    struct Net *next;
    Str name;
    PPPath *owners[2];
} Net;

typedef struct {
    PPIndex *guards;
    Net **buckets;
    size_t capacity;
    unsigned modes_seen;
} Settings;

static void visit(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || pex_net_selectors_head(n)!=XACT_LEFDEF) return;
    Settings *s=ctx;
    const V *args=get(n,"arguments");
    int ignore=equals(svrf_text(svrf_field(svrf_at(args,0),"kind")),"IGNORE");
    if (!s->buckets) {
        s->capacity+=svrf_count(args)-1;
        s->modes_seen|=1u<<ignore;
        return;
    }
    for (size_t i=1;i<svrf_count(args);i++) {
        V *net=(V *)svrf_at(args,i);
        Str name=mode_key(d,net);
        if (!name.size) continue;
        Net **slot=s->buckets+str_hash(name)%s->capacity;
        Net *entry=*slot;
        while (entry && !equal(entry->name,name)) entry=entry->next;
        if (!entry) {
            entry=alloc_mem(d,sizeof(*entry));
            *entry=(Net){.name=name,.next=*slot};
            *slot=entry;
        }
        int level=pp_coverage(s->guards,entry->owners[!ignore],region);
        if (level) result_config_note(d,net,"semantic.pex.xact_lefdef_conflict",
                                      "Conflicting LEFDEF modes for the same net",level==2);
        pp_remember(s->guards,&entry->owners[ignore],region);
    }
}

void check_pex_net_selectors(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    /* Count nets, not statements, and skip indexing single-mode decks. */
    pp_visit_configuration(d,statements,guards,root,visit,&settings);
    if (settings.modes_seen!=3) return;
    settings.buckets=alloc_array(d,settings.capacity,sizeof(*settings.buckets));
    memset(settings.buckets,0,settings.capacity*sizeof(*settings.buckets));
    pp_visit_configuration(d,statements,guards,root,visit,&settings);
}
