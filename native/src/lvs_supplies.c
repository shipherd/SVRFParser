#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { POWER=1, GROUND };
static const char *const expected="Expected a supply net name";
static const char *const variable_code="semantic.lvs_supplies.net_variable";

int lvs_supplies_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"LVS") ||
        !equals(svrf_text(svrf_at(words,2)),"NAME")) return 0;
    Str second=svrf_text(svrf_at(words,1));
    return equals(second,"POWER") ? POWER : equals(second,"GROUND") ? GROUND : 0;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !qualifier(p,i+1) && field_starts_statement(p,i);
}

static size_t supply_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while (end<p->limit) {
        const Token *prev=&p->t[end-1],*t=&p->t[end];
        if (qualifier(p,end)) {
            if (!part(p,end+1) && !at(p,end+1,"?")) break;
            /* A spaced qualifier can still belong to a complete definition. */
            if (t->b.byte!=p->t[end+1].a.byte &&
                (field_definition(p,end+1) ? prev->b.byte==t->a.byte : statement_head(p,end+1))) break;
            end+=2;
        } else {
            if (prev->b.byte!=t->a.byte || prev->tag==T_STR) break;
            /* Wildcards and numeric prefixes can split one compact spelling. */
            if (t->tag!=T_ID && t->tag!=T_NUM && !at(p,end,"?") && !at(p,end,".")) break;
            end++;
        }
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end,"BY") && !qualifier(p,end+1) && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    if (qualifier(p,i+1) && qualifier(p,supply_end(p,i))) return 0;
    if (field_definition(p,i) || statement_head(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    size_t op=name_end(p,i);
    if (op<supply_end(p,i)) return 0;
    /* Leave an infix operation intact, but not the name before a prefix operation. */
    size_t left=nonl(p,op+1);
    if (statement_head(p,left) || !field_starts_statement(p,op)) return 1;
    size_t right=measure_atom_end(p,left);
    return right>=p->limit || !can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) end=stop-1;
        } else if (part(p,end) || at(p,end,"?")) end=supply_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *supply_name(Parser *p,size_t i) {
    size_t end;
    if (at(p,i,"$")) {
        int braced=at(p,i+1,"{");
        size_t j=i+1+braced;
        if (j>=p->limit || p->t[j].tag!=T_ID || (braced && !at(p,j+1,"}"))) issue(p,i,expected);
        end=j+1+braced;
        for (size_t k=i+1;k<end;k++)
            if (p->t[k-1].b.byte!=p->t[k].a.byte) issue(p,i,expected);
    } else {
        if (!part(p,i) && !at(p,i,"?")) issue(p,i,expected);
        end=supply_end(p,i);
    }
    if (qualifier(p,end)) issue(p,end,"Incomplete qualified name");
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated name");
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_lvs_supplies(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (boundary(p,i)) issue(p,i,expected);
    do {
        add(p->d,args,supply_name(p,i));
        i=nonl(p,p->i);
    } while (!boundary(p,i));
    p->window=outer;
}

static Str text(const V *field) {
    return svrf_text(svrf_field(field,is_node(field,N_StringLiteral) ? "value" : "name"));
}

static int system_variable(Str key) {
    return equals(key,"$PRECISION") || equals(key,"$PRECISION_N") || equals(key,"$PRECISION_D");
}

void validate_lvs_supplies(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *field=svrf_at(args,i);
        Str name=text(field);
        if (!name.size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty net name"),
                       SVRF_ERROR,svrf_node_span(field));
        else if (name.data[0]=='$' && system_variable(upper(d,name)))
            diagnostic(d,variable_code,lit("Expected a string variable for the net name"),
                       SVRF_ERROR,svrf_node_span(field));
    }
}

typedef struct Binding {
    struct Binding *next;
    Str key;
    PPRegion *region;
    V *node;
} Binding;

typedef struct Supply {
    struct Supply *next,*all;
    Str name,key;
    PPRegion *region;
    int pattern;
} Supply;

typedef struct {
    PPIndex *guards;
    PPPath *cases;
    size_t capacity;
    Binding **variables;
    Supply **exact[2],*patterns[2],*all[2];
} Configuration;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Configuration *c=ctx;
    if (lvs_supplies_head(n)) {
        c->capacity+=svrf_count(get(n,"arguments"));
        return;
    }
    const V *words=get(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"LVS") || !equals(svrf_text(svrf_at(words,1)),"COMPARE") ||
        !equals(svrf_text(svrf_at(words,2)),"CASE") || equals(svrf_text(svrf_at(words,3)),"STRICT")) return;
    size_t first=svrf_count(words)>3 ? 3 : 0;
    const V *options=first ? words : get(n,"arguments");
    for (size_t i=first;i<svrf_count(options);i++) {
        Str value=svrf_text(svrf_at(options,i));
        if (equals(value,"YES") || equals(value,"NAMES")) pp_remember(c->guards,&c->cases,region);
    }
}

static int overlaps(Str a,int pattern_a,Str b,int pattern_b) {
    /* Distinct patterns do not prove the existence of a shared net. */
    if (pattern_a==pattern_b) return equal(a,b);
    return pattern_a ? matches_name(a,b,'?') : matches_name(b,a,'?');
}

/* Each wildcard already consumes zero or more characters. */
static Str collapse_wildcards(Doc *d,Str name) {
    for (size_t i=1;i<name.size;i++) {
        if (name.data[i]!='?' || name.data[i-1]!='?') continue;
        char *out=alloc_mem(d,name.size);
        memcpy(out,name.data,i);
        size_t used=i;
        for (;i<name.size;i++)
            if (name.data[i]!='?' || out[used-1]!='?') out[used++]=name.data[i];
        return (Str){out,used};
    }
    return name;
}

static int record(Doc *d,Configuration *c,int side,Str name,PPRegion *region) {
    name=collapse_wildcards(d,name);
    Str key=upper(d,name);
    int pattern=memchr(key.data,'?',key.size)!=NULL;
    size_t bucket=str_hash(key)%c->capacity;
    Supply *matches=pattern ? c->all[!side] : c->exact[!side][bucket];
    int conflict=0;
    for (int pass=0;pass<(pattern ? 1 : 2) && !conflict;pass++) {
        if (pass) matches=c->patterns[!side];
        for (Supply *prev=matches;prev;prev=pattern ? prev->all : prev->next) {
            if (!overlaps(key,pattern,prev->key,prev->pattern) || !pp_compatible(prev->region,region)) continue;
            if (overlaps(name,pattern,prev->name,prev->pattern) ||
                pp_coverage_within(c->guards,c->cases,region,prev->region)<2) {
                conflict=1;
                break;
            }
        }
    }
    Supply **slot=pattern ? &c->patterns[side] : &c->exact[side][bucket];
    Supply *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Supply){*slot,c->all[side],name,key,region,pattern};
    c->all[side]=*slot=entry;
    return conflict;
}

static int supply_field(Doc *d,Configuration *c,int side,V *field,PPRegion *region) {
    Str name=text(field),key=upper(d,name);
    if (!name.size || system_variable(key)) return 0;
    int bound=0,conflict=0;
    PPPath *invalid=NULL;
    for (Binding *b=c->variables[str_hash(key)%c->capacity];b;b=b->next) {
        if (!equal(b->key,key)) continue;
        PPRegion *use=pp_intersect(c->guards,region,b->region);
        if (!use) continue;
        bound=1;
        if (svrf_boolean(get(b->node,"environment"))) continue;
        const V *values=get(b->node,"values");
        int bad=0,unknown=0,include=0;
        for (size_t j=0;j<svrf_count(values);j++) {
            const V *v=svrf_at(values,j);
            if (is_node(v,N_Include)) include=1;
            else if (is_node(v,N_StringLiteral)) bad|=!text(v).size;
            else if (is_node(v,N_NumberLiteral) || is_node(v,N_UnaryOp) || is_node(v,N_BinaryOp) ||
                     is_node(v,N_FuncCall) || (is_node(v,N_LayerRef) && system_variable(upper(d,text(v))))) bad=1;
            else unknown=1;
        }
        if (include) continue;
        if (bad) pp_remember(c->guards,&invalid,b->region);
        else if (!unknown) for (size_t j=0;j<svrf_count(values);j++)
            conflict|=record(d,c,side,text(svrf_at(values,j)),use);
    }
    if (invalid)
        result_config_note(d,field,variable_code,"Expected nonempty string values for the net name",
                           pp_coverage(c->guards,invalid,region)==2);
    return bound ? conflict : record(d,c,side,name,region);
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain) return;
    Configuration *c=ctx;
    if (is_node(n,N_VariableDef)) {
        Str key=upper(d,svrf_text(get(n,"name")));
        Binding **slot=c->variables+str_hash(key)%c->capacity;
        Binding *b=alloc_mem(d,sizeof(*b));
        *b=(Binding){*slot,key,region,n};
        *slot=b;
        return;
    }
    if (!is_node(n,N_Directive)) return;
    int kind=lvs_supplies_head(n);
    if (!kind) return;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *field=(V *)svrf_at(args,i);
        if (supply_field(d,c,kind==POWER,field,region))
            result_config_note(d,field,"semantic.lvs_supplies.conflict","Net designated as both power and ground",0);
    }
}

void check_lvs_supplies(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (!c.capacity) return;
    c.variables=alloc_array(d,c.capacity,sizeof(*c.variables));
    memset(c.variables,0,c.capacity*sizeof(*c.variables));
    for (int side=0;side<2;side++) {
        c.exact[side]=alloc_array(d,c.capacity,sizeof(Supply *));
        memset(c.exact[side],0,c.capacity*sizeof(Supply *));
    }
    pp_visit_configuration(d,statements,guards,root,check,&c);
}
