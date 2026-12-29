#include "measurement_fields.h"
#include "pp_guards.h"

enum { BOX_CELLS=1, HCELL_PAIR, PEEK_LAYER };
enum { BLACK=1, LAYOUT, ONLY, TRANSFORM, SOURCE };
static const char *const options[]={"BLACK","LAYOUT","ONLY","TRANSFORM","SOURCE",NULL};
static const char *const no_keys[]={NULL};

int lvs_box_head(const V *n) {
    const V *k=svrf_field(n,"keywords");
    Str first=svrf_text(svrf_at(k,0));
    if (svrf_count(k)==1 && equals(first,"HCELL")) return HCELL_PAIR;
    if (!equals(first,"LVS") || !equals(svrf_text(svrf_at(k,1)),"BOX")) return 0;
    if (svrf_count(k)==2) return BOX_CELLS;
    if (svrf_count(k)==4 && equals(svrf_text(svrf_at(k,2)),"PEEK") &&
        equals(svrf_text(svrf_at(k,3)),"LAYER")) return PEEK_LAYER;
    return 0;
}

static int qualified(const Parser *p,size_t i) {
    size_t next=nonl(p,i+1);
    return at(p,next,":") || at(p,next,"::");
}

static int option_key(const Parser *p,size_t i) {
    int key=measure_key(p,i,options);
    if (!key || qualified(p,i)) return 0;
    size_t end=i;
    if ((key==LAYOUT || key==SOURCE) && manual_at(p,i,&end) && end>i+1 &&
        !qualified(p,nonl(p,i+1)) && !field_definition(p,nonl(p,i+1))) return 0;
    return key;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int postfix(const Parser *p,size_t op,int name) {
    static const char *const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || qualified(p,op) || field_definition(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t arg=nonl(p,head ? end : op+1);
    if (at(p,op,"HOLES") && measure_key(p,arg,holes)) return 1;
    if (at(p,op,"COPY") || at(p,op,"DONUT") || at(p,op,"HOLES"))
        return !can_expr(p,arg) || field_definition(p,arg) || (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH)) || at(p,op,"ANGLE") || at(p,op,"AND"))
        return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return at(p,arg,"BY") && !qualified(p,arg) && !field_definition(p,arg);
    if (head && head->kind==H_NET_NAMES && part(p,arg) && p->t[arg].tag!=T_NUM) {
        if (!name) return 1;
        end=nonl(p,name_end(p,arg));
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || field_definition(p,end) || field_starts_statement(p,end);
    }
    return 0;
}

/* A complete prefix operation takes no input from the preceding list. */
static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    if (at(p,op,"NOT") && has(p,left,F_PREFIX_BOOLEAN_OPS) && !qualified(p,left) &&
        !field_definition(p,left)) left=nonl(p,left+1);
    if (left<p->limit && p->t[left].tag==T_ID && !qualified(p,left) && field_starts_statement(p,left))
        return 0;
    size_t right=measure_atom_end(p,left);
    if (head && head->kind==H_SELECTION && at(p,op,"NOT") && at(p,end-1,"DONUT"))
        return right!=SIZE_MAX;
    if (right>=p->limit) return 0;
    if (head && (head->kind==H_SELECTION || head->kind==H_WIDTH ||
                 (head->kind==H_NEGATIVE && at(p,end-1,"ANGLE"))))
        return has(p,nonl(p,right),F_COMPARISON_SYMBOLS);
    if (at(p,op,"AND") && has(p,nonl(p,right),F_COMPARISON_SYMBOLS)) return 1;
    if (head && (head->kind==H_NEGATIVE || head->kind==H_EDGE || head->kind==H_WITH) && p->t[right].tag==T_NL) {
        right=nonl(p,right);
        if (infix_line(p,right)) return 0;
    }
    return measure_atom_end(p,right)!=SIZE_MAX && !(has(p,right,F_MODIFIER_STARTERS) && !qualified(p,right)) &&
           !field_definition(p,right) && (qualified(p,right) || !field_starts_statement(p,right));
}

static int next_operation(const Parser *p,size_t i) {
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit) return 0;
    if (postfix(p,op,part(p,i) && p->t[i].tag!=T_NUM)) return 1;
    if (at(p,i,"(")) {
        if (p->t[op].tag!=T_ID || at(p,op,"BY") || !(has(p,op,F_INFIX_BP) || at(p,op,"NOT")) ||
            qualified(p,op) || field_definition(p,op)) return 0;
        size_t rhs=nonl(p,op+1);
        if (!can_expr(p,rhs) || field_definition(p,rhs)) return 0;
    } else if (!infix_at(p,i)) return 0;
    return !prefix_operation(p,op);
}

/* Check before definition lookahead joins a trailing separator to the next row. */
static size_t bad_name(const Parser *p,size_t i) {
    if (!part(p,i) || p->t[i].tag==T_NUM) return SIZE_MAX;
    for (;;) {
        Str word=raw(p,i);
        if ((p->t[i].tag==T_ID && memchr(word.data,'?',word.size)) ||
            (p->t[i].tag==T_STR && (!spelling(p,i).size || !closed_quoted_field(word)))) return i;
        size_t sep=nonl(p,i+1);
        if (!at(p,sep,":") && !at(p,sep,"::")) return SIZE_MAX;
        size_t next=nonl(p,sep+1);
        if (!part(p,next) || (p->t[sep].b.byte!=p->t[next].a.byte &&
            (p->t[i].b.byte==p->t[sep].a.byte || next!=sep+1) &&
            (field_definition(p,next) || next_operation(p,next) ||
             (!qualified(p,next) && field_starts_statement(p,next) && !option_key(p,next))))) return sep;
        i=next;
    }
}

static int peek_stop(const Parser *p) {
    Parser view;
    operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    return bad_name(&view,i)!=SIZE_MAX || next_operation(&view,i);
}

static void box_error(Parser *p,size_t i,Str message) {
    Parser view;
    statement_lookahead(p,&view);
    size_t end=i;
    while (end<view.limit && view.t[end].tag!=T_END &&
           view.t[end].tag!=T_PP && view.t[end].tag!=T_AT && !at(&view,end,"}") && !at(&view,end,"{")) {
        if (field_definition(&view,end) || next_operation(&view,end)) break;
        int key=option_key(&view,end);
        if (key==SOURCE || key==LAYOUT) end++;
        else if (part(&view,end)) {
            if (view.t[end].tag==T_ID && !qualified(&view,end) && field_starts_statement(&view,end)) break;
            end=name_end(&view,end);
        } else if (at(&view,end,"[")) {
            size_t close=closing_bracket(&view,end);
            end=close<view.limit ? close+1 : end+1;
        } else {
            size_t stop=measure_atom_end(&view,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        }
        end=nonl(&view,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static void fail_field(Parser *p,Str message,size_t i) {
    Parser view;
    field_peek(p,&view);
    if (field_definition(&view,i) || field_starts_statement(&view,i) || next_field_infix(&view,no_keys)) {
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=i;
        syntax_at(p,i,message);
    } else measure_issue(p,message,i);
}

static int qualifier(Parser *p,V *args,int first,int second,const char *phrase) {
    Parser view;
    size_t start=field_peek(p,&view);
    if (option_key(&view,start)!=first) return 0;
    claim_token(p,&view,start);
    p->i=start+1;
    const char *kind=options[first-1];
    if (second) {
        size_t i=field_peek(p,&view);
        if (option_key(&view,i)==second) {
            claim_token(p,&view,i);
            p->i=i+1;
            kind=phrase;
        } else if (first==TRANSFORM) box_error(p,i,lit("Expected SOURCE after TRANSFORM"));
    }
    add(p->d,args,measure_option(p,kind,list(p->d),start));
    return 1;
}

enum { CELL, PAIR, PIN };
static V *name_field(Parser *p,int role,const char *expected) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (role!=PAIR) {
        size_t bad=bad_name(&view,i);
        if (bad!=SIZE_MAX) box_error(p,bad,lit("Invalid name in LVS BOX"));
    }
    int quoted=i<view.limit && view.t[i].tag==T_STR;
    int valid=i<view.limit && (quoted ? spelling(&view,i).size!=0 : view.t[i].tag==T_ID) && !field_definition(&view,i);
    if (valid && role!=PIN) {
        int compound=qualified(&view,i);
        const Word *word=view.t[i].word;
        int literal=!quoted && expected && i==p->i && ((word && !raw_word_is(raw(&view,i),word->text)) ||
            i+1>=view.limit || view.t[i+1].tag==T_NL);
        if ((!literal && (role==CELL ? next_operation(&view,i) : next_layer_infix(&view))) ||
            (!quoted && !compound && ((role==CELL && measure_key(&view,i,options)) ||
                                     (!literal && field_starts_statement(&view,i)))))
            valid=0;
    }
    if (!valid) {
        if (expected) {
            Str message=join(p->d,lit("Expected "),lit(expected));
            if (role==PAIR) fail_field(p,message,i);
            else box_error(p,i,message);
        }
        return NULL;
    }
    size_t end=name_end(&view,i);
    quoted=quoted && end==i+1;
    claim_token(p,&view,end-1);
    p->i=end;
    V *item=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,p->i));
    field(item,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : pack(p,i,end,0,0,0)));
    return item;
}

static V *swaps(Parser *p,size_t start) {
    V *pins=list(p->d);
    Parser view;
    statement_lookahead(p,&view);
    int closed=measure_atom_end(&view,start)!=SIZE_MAX;
    size_t i;
    for (;;) {
        i=field_peek(p,&view);
        if (at(&view,i,")")) break;
        if ((!closed || i!=p->i) && i<view.limit && view.t[i].tag==T_ID && !qualified(&view,i) &&
            field_starts_statement(&view,i) && !at(&view,nonl(&view,i+1),")"))
            box_error(p,i,lit("Expected an LVS BOX pin or ')'"));
        if (svrf_count(pins) && part(&view,i) && view.t[p->i-1].b.byte==view.t[i].a.byte)
            box_error(p,i,lit("Expected a separator between LVS BOX pins"));
        add(p->d,pins,name_field(p,PIN,"an LVS BOX pin or ')'"));
    }
    claim_token(p,&view,i);
    p->i=i+1;
    if (svrf_count(pins)<2) box_error(p,i,lit("Expected at least two pins in an LVS BOX swap list"));
    V *group=node(p->d,N_PercGroup,range(p,start,p->i));
    field(group,"items",pins);
    return group;
}

void parse_lvs_box(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    Parser view;
    size_t i;
    if (kind==PEEK_LAYER) {
        original_layer_list(p,args,no_keys,peek_stop);
        i=field_peek(p,&view);
        size_t bad=bad_name(&view,i);
        if (bad!=SIZE_MAX) box_error(p,bad,lit("Invalid name in LVS BOX PEEK LAYER"));
        if (!svrf_count(args)) box_error(p,i,lit("LVS BOX PEEK LAYER requires a layer"));
    } else if (kind==HCELL_PAIR) {
        add(p->d,args,name_field(p,PAIR,"an HCELL layout name"));
        add(p->d,args,name_field(p,PAIR,"an HCELL source name"));
    } else {
        qualifier(p,args,BLACK,0,NULL);
        int layout=qualifier(p,args,LAYOUT,ONLY,"LAYOUT ONLY");
        int source=qualifier(p,args,TRANSFORM,SOURCE,"TRANSFORM SOURCE") || qualifier(p,args,SOURCE,0,NULL);
        V *cell=name_field(p,CELL,"an LVS BOX cell");
        do {
            add(p->d,args,cell);
            for (;;) {
                i=field_peek(p,&view);
                if (!at(&view,i,"(") || next_operation(&view,i)) break;
                claim_token(p,&view,i);
                p->i=i+1;
                add(p->d,args,swaps(p,i));
            }
            cell=name_field(p,CELL,NULL);
        } while (cell);
        /* The final worked example puts the side after the cell names. */
        if (!layout && !source && !qualifier(p,args,LAYOUT,0,NULL))
            qualifier(p,args,SOURCE,TRANSFORM,"SOURCE TRANSFORM");
        i=field_peek(p,&view);
        if (option_key(&view,i)) box_error(p,i,lit("Unexpected qualifier after an LVS BOX cell"));
    }
    i=field_peek(p,&view);
    if (kind==HCELL_PAIR ? next_layer_infix(&view) || (at(&view,i,"(") && infix_line(&view,i))
                         : next_operation(&view,i)) return;
    if ((part(&view,i) && !field_definition(&view,i) &&
         !(view.t[i].tag==T_ID && !qualified(&view,i) && field_starts_statement(&view,i))) ||
        at(&view,i,"(") || at(&view,i,")") || at(&view,i,"[") || at(&view,i,"]") ||
        at(&view,i,",") || at(&view,i,"*") || at(&view,i,":") || at(&view,i,"::")) {
        Str message=join(p->d,lit("Unexpected field in "),lit(command));
        if (kind==HCELL_PAIR) fail_field(p,message,i);
        else box_error(p,i,message);
    }
    measure_no_extra_field(p,command);
}

static Str text(Doc *d,const V *name) {
    if (!is_node(name,N_TraceName)) return svrf_text(svrf_field(name,"value"));
    Str value=svrf_text(svrf_field(name,"name"));
    if (!value.size || (!memchr(value.data,'"',value.size) && !memchr(value.data,'\'',value.size))) return value;
    /* Decode qualified components for comparison, not for TraceName printing. */
    Span span=svrf_node_span(name);
    Parser view={.d=d};
    size_t bad;
    Temp *tokens=lex(d,span.begin,span.end.byte,1,&view.t,&view.n,&bad);
    view.limit=view.n-1;
    if (!bad) value=pack(&view,0,view.limit,0,1,0);
    temp_drop(d,tokens);
    return value;
}

static size_t stars(Str s) {
    size_t count=0;
    for (size_t i=0;i<s.size;i++) count+=s.data[i]=='*';
    return count;
}

enum { HAS_LAYOUT=1, HAS_SOURCE=2, HAS_TRANSFORM=4 };
static int box_options(const V *args) {
    int flags=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *a=svrf_at(args,i);
        if (!is_node(a,N_GeometryOption)) continue;
        Str kind=svrf_text(svrf_field(a,"kind"));
        if (equals(kind,"LAYOUT") || equals(kind,"LAYOUT ONLY")) flags|=HAS_LAYOUT;
        if (equals(kind,"SOURCE")) flags|=HAS_SOURCE;
        if (equals(kind,"TRANSFORM SOURCE") || equals(kind,"SOURCE TRANSFORM")) flags|=HAS_TRANSFORM;
    }
    return flags;
}

static void layout_required(Doc *d,const V *site) {
    diagnostic(d,"semantic.lvs_box.transform_layout",lit("TRANSFORM SOURCE requires a separate LVS BOX LAYOUT"),
               SVRF_ERROR,svrf_value_span(site));
}

static Str *pin_table(Doc *d,size_t slots) {
    Str *seen=alloc_array(d,slots,sizeof(*seen));
    memset(seen,0,slots*sizeof(*seen));
    return seen;
}

static int repeated_pin(Str *seen,size_t slots,Str name) {
    size_t slot=str_hash(name)%slots;
    while (seen[slot].size && !equal(name,seen[slot])) slot=(slot+1)%slots;
    if (seen[slot].size) return 1;
    seen[slot]=name;
    return 0;
}

enum { EXACT_PINS, FOLDED_PINS, CONDITIONAL_PINS };
static void check_pins(Doc *d,const V *args,int mode) {
    for (size_t i=0;i<svrf_count(args);) {
        if (!is_node(svrf_at(args,i),N_PercGroup)) { i++; continue; }
        size_t start=i,count=0;
        while (is_node(svrf_at(args,i),N_PercGroup)) count+=svrf_count(svrf_field(svrf_at(args,i++),"items"));
        size_t slots=count*2+1;
        Str *seen=pin_table(d,slots);
        Str *spellings=mode==EXACT_PINS ? NULL : pin_table(d,slots);
        for (size_t j=start;j<i;j++) {
            const V *pins=svrf_field(svrf_at(args,j),"items");
            for (size_t k=0;k<svrf_count(pins);k++) {
                V *pin=(V *)svrf_at(pins,k);
                Str name=text(d,pin);
                if (spellings) {
                    /* Exact repeats were already diagnosed during local validation. */
                    if (repeated_pin(spellings,slots,name)) continue;
                    name=upper(d,name);
                }
                if (repeated_pin(seen,slots,name))
                    result_config_note(d,pin,"semantic.lvs_box.duplicate_pin",
                                       "Pin occurs twice in this cell's swap lists",mode!=CONDITIONAL_PINS);
            }
        }
    }
}

void validate_lvs_box(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (kind==PEEK_LAYER) return;
    if (kind==BOX_CELLS && svrf_count(args)==2 && equals(svrf_text(svrf_at(args,0)),"PEEK") &&
        equals(svrf_text(svrf_at(args,1)),"LAYER")) {
        diagnostic(d,"semantic.directive.missing_argument",lit("LVS BOX PEEK LAYER requires at least 1 argument(s)"),
                   SVRF_ERROR,svrf_value_span(n));
        return;
    }
    if (kind==HCELL_PAIR) {
        const V *right=svrf_at(args,1);
        size_t a=stars(text(d,svrf_at(args,0))),b=stars(text(d,right));
        if (a && b && a!=b)
            diagnostic(d,"semantic.hcell.wildcard_count",lit("HCELL patterns need equal wildcard counts"),
                       SVRF_ERROR,svrf_value_span(right));
        return;
    }
    int flags=box_options(args);
    if ((flags&HAS_LAYOUT) && (flags&HAS_TRANSFORM)) layout_required(d,n);
    check_pins(d,args,EXACT_PINS);
}

typedef struct Pair {
    struct Pair *next;
    V *site;
    PPRegion *region;
    size_t order;
    Str names[2],key[2];
    PPPath *conflicts[2],*blocked;
} Pair;
typedef struct Cell {
    struct Cell *next;
    const V *site;
    PPRegion *region;
    Str name,folded;
} Cell;
typedef struct BoxSwaps {
    struct BoxSwaps *next;
    const V *args;
    PPRegion *region;
    int flags;
} BoxSwaps;
typedef struct {
    Pair *first,*last;
    size_t count;
    PPIndex *guards;
    PPPath *cases,*layout_cases,*source_cases;
    BoxSwaps *swaps,*last_swap;
    Cell *layouts,*transforms,*exclusions;
} Mappings;

static void remember_cell(Doc *d,Cell **list,const V *site,PPRegion *region,Str name) {
    Cell *c=alloc_mem(d,sizeof(*c));
    *c=(Cell){*list,site,region,name,upper(d,name)};
    *list=c;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Mappings *m=ctx;
    if (is_node(n,N_Include) || is_node(n,N_MacroCall) || is_node(n,N_EncryptedBlock) || is_node(n,N_TvfScript))
        remember_cell(d,&m->layouts,n,region,lit("*"));
    if (!is_node(n,N_Directive)) return;
    const V *keys=svrf_field(n,"keywords"),*args=svrf_field(n,"arguments");
    int kind=lvs_box_head(n);
    if (kind==BOX_CELLS) {
        int flags=box_options(args),has_swaps=0;
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *a=svrf_at(args,i);
            if (is_node(a,N_PercGroup)) has_swaps=1;
            if (!is_node(a,N_TraceName) && !is_node(a,N_StringLiteral)) continue;
            Str name=text(d,a);
            if ((flags&HAS_LAYOUT) || !(flags&(HAS_SOURCE|HAS_TRANSFORM)))
                remember_cell(d,&m->layouts,a,region,name);
            else if (certain && (flags&HAS_TRANSFORM) && !stars(name) && !memchr(name.data,'$',name.size))
                remember_cell(d,&m->transforms,a,region,name);
        }
        if (certain && has_swaps) {
            BoxSwaps *box=alloc_mem(d,sizeof(*box));
            *box=(BoxSwaps){NULL,args,region,flags};
            if (m->last_swap) m->last_swap->next=box;
            else m->swaps=box;
            m->last_swap=box;
        }
        return;
    }
    if (!certain) return;
    unsigned cases=trace_case_flags(n);
    if (kind==HCELL_PAIR) {
        Str a=text(d,svrf_at(args,0)),b=text(d,svrf_at(args,1));
        if (stars(a) || stars(b)) return; /* Needs the external hierarchy. */
        Pair *p=alloc_mem(d,sizeof(*p));
        *p=(Pair){.site=n,.region=region,.order=m->count++,.names={a,b}};
        if (m->last) m->last->next=p;
        else m->first=p;
        m->last=p;
    } else if (cases&(1u<<TRACE_LAYOUT_CASE)) {
        pp_remember(m->guards,&m->layout_cases,region);
    } else if (cases&(1u<<TRACE_SOURCE_CASE)) {
        pp_remember(m->guards,&m->source_cases,region);
    } else if (cases&(1u<<TRACE_TYPES_CASE)) {
        pp_remember(m->guards,&m->cases,region);
    } else if (svrf_count(keys)==3 && equals(svrf_text(svrf_at(keys,0)),"LVS") &&
               equals(svrf_text(svrf_at(keys,1)),"EXCLUDE") && equals(svrf_text(svrf_at(keys,2)),"HCELL")) {
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *a=svrf_at(args,i);
            Str name=text(d,a);
            if (name.size) remember_cell(d,&m->exclusions,a,region,name);
        }
    }
}

static int pin_case(const Mappings *m,const BoxSwaps *box) {
    int layout=(box->flags&HAS_LAYOUT)!=0,source=(box->flags&(HAS_SOURCE|HAS_TRANSFORM))!=0;
    PPRegion *r=box->region;
    if (layout!=source) return pp_coverage(m->guards,layout ? m->layout_cases : m->source_cases,r);
    /* Both sides (also the default) must be sensitive in the same configuration. */
    int a=pp_coverage(m->guards,m->layout_cases,r),b=pp_coverage(m->guards,m->source_cases,r);
    if (!a || !b) return 0;
    if (a==2 && b==2) return 2;
    for (PPPath *p=m->layout_cases;p;p=p->next)
        if (pp_compatible(p->region,r) && pp_coverage_within(m->guards,m->source_cases,r,p->region)) return 1;
    return 0;
}

/* For each endpoint and branch, retain the first two distinct neighbours.
   At least one differs from a given central pair if a fork exists. */
typedef struct Neighbours {
    struct Neighbours *next;
    Pair *first,*second;
} Neighbours;

static Pair *other(Neighbours *choices,Pair *p,int side) {
    Pair *a=choices->first;
    if (!equal(a->key[side],p->key[side])) return NULL;
    return equal(a->key[1-side],p->key[1-side]) ? choices->second : a;
}

static void remaining(Mappings *m,PPPath **out,PPRegion *common,Pair *p,Pair *a,Pair *b) {
    PPPath *blocked[]={p->blocked,a->blocked,b->blocked};
    PPPath first={NULL,common},*pending=&first;
    /* Bound independent nested exclusions; only report proven survivors. */
    for (int budget=256;pending && budget;budget--) {
        PPRegion *r=pending->region,*owner=NULL;
        pending=pending->next;
        for (int i=0;i<3 && !owner;i++) {
            for (PPPath *q=blocked[i];q;q=q->next) {
                if (pp_compatible(q->region,r)) { owner=q->region; break; }
            }
        }
        if (!owner) pp_remember(m->guards,out,r);
        else if (!pp_guaranteed(owner,r)) {
            PPRegion *arms[2];
            pp_partition(m->guards,r,owner,arms);
            for (int i=0;i<2;i++) pp_remember(m->guards,&pending,arms[i]);
        }
    }
}

static void conflicts(Doc *d,Mappings *m,int sensitive) {
    Neighbours **table[2];
    for (int side=0;side<2;side++) {
        table[side]=alloc_array(d,m->count,sizeof(*table[side]));
        memset(table[side],0,m->count*sizeof(*table[side]));
    }
    for (Pair *p=m->first;p;p=p->next) {
        for (int side=0;side<2;side++) p->key[side]=sensitive ? p->names[side] : upper(d,p->names[side]);
        PPPath *blocked=NULL;
        for (Cell *c=m->exclusions;c;c=c->next) {
            Str pattern=sensitive ? c->name : c->folded;
            if (matches_name(pattern,p->key[0],'*') || matches_name(pattern,p->key[1],'*'))
                pp_remember(m->guards,&blocked,c->region);
        }
        p->blocked=blocked;
        if (blocked && pp_coverage(m->guards,blocked,p->region)==2) continue;
        for (int side=0;side<2;side++) {
            Neighbours **slot=&table[side][str_hash(p->key[side])%m->count];
            Neighbours *q=*slot;
            while (q && (q->first->region!=p->region || !equal(q->first->key[side],p->key[side]))) q=q->next;
            if (!q) {
                q=alloc_mem(d,sizeof(*q));
                *q=(Neighbours){.next=*slot,.first=p};
                *slot=q;
            } else if (!q->second && !equal(q->first->key[1-side],p->key[1-side])) q->second=p;
        }
    }
    for (Pair *p=m->first;p;p=p->next) {
        if (p->blocked && pp_coverage(m->guards,p->blocked,p->region)==2) continue;
        Neighbours *left=table[0][str_hash(p->key[0])%m->count];
        Neighbours *right=table[1][str_hash(p->key[1])%m->count];
        for (Neighbours *x=left;x;x=x->next) {
            Pair *a=other(x,p,0);
            if (!a) continue;
            PPRegion *both=pp_intersect(m->guards,p->region,a->region);
            if (!both) continue;
            for (Neighbours *y=right;y;y=y->next) {
                Pair *b=other(y,p,1);
                if (!b) continue;
                PPRegion *common=pp_intersect(m->guards,both,b->region);
                if (!common) continue;
                Pair *last=a->order>p->order ? a : p;
                if (b->order>last->order) last=b;
                remaining(m,&last->conflicts[sensitive],common,p,a,b);
            }
        }
    }
}

void check_hcells(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Mappings m={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&m);
    for (BoxSwaps *box=m.swaps;box;box=box->next) {
        int sensitive=pin_case(&m,box);
        if (sensitive!=2) check_pins(d,box->args,sensitive ? CONDITIONAL_PINS : FOLDED_PINS);
    }
    for (Cell *t=m.transforms;t;t=t->next) {
        Cell *c=m.layouts;
        while (c && (!pp_compatible(c->region,t->region) ||
               (!memchr(c->name.data,'$',c->name.size) && !matches_name(c->folded,t->folded,'*')))) c=c->next;
        if (!c) layout_required(d,t->site);
    }
    if (m.count<3) return;
    conflicts(d,&m,0);
    if (m.cases) conflicts(d,&m,1);
    for (Pair *p=m.first;p;p=p->next) {
        if (!p->conflicts[0] && !p->conflicts[1]) continue;
        int level=pp_coverage_excluding(guards,p->conflicts[0],m.cases,p->region);
        PPPath *active=NULL;
        for (PPPath *a=p->conflicts[1];a;a=a->next) {
            for (PPPath *c=m.cases;c;c=c->next) {
                PPRegion *r=pp_intersect(guards,a->region,c->region);
                if (r) pp_remember(guards,&active,r);
            }
        }
        int exact=pp_coverage(guards,active,p->region);
        if (p->conflicts[1] && pp_coverage(guards,p->conflicts[1],p->region)==2 &&
            pp_coverage(guards,p->conflicts[0],p->region)==2) level=2;
        if (exact>level) level=exact;
        if (level) result_config_note(d,p->site,"semantic.hcell.many_to_many",
                                     "HCELL mappings cannot be many-to-many",level==2);
    }
}
