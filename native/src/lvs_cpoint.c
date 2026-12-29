#include "measurement_fields.h"
#include "typed_directives.h"

enum { CPOINT=1, RELAX };
enum { MODE_NONE=1, MODE_SELECT, SOFT_KEY, ONLY_KEY, STRICT_KEY };
static const char *const keys[]={"NONE","SELECT","SOFT","ONLY","STRICT",NULL};

int lvs_cpoint_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(words,1));
    if (svrf_count(words)==2 && equals(second,"CPOINT")) return CPOINT;
    if (svrf_count(words)==4 && equals(second,"RELAX") &&
        equals(svrf_text(svrf_at(words,2)),"INITIAL") && equals(svrf_text(svrf_at(words,3)),"CPOINTS"))
        return RELAX;
    return 0;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    return field_definition(p,i) || infix_at(p,i) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"/") || at(p,end,":") || at(p,end,"::")) {
            /* A keyword inside an unquoted path is not a new statement. */
            end=compact_field_end(p,end,0)-1;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *net(Parser *p,const char *message) {
    size_t i=nonl(p,p->i);
    if (part(p,i) && (at(p,i+1,":") || at(p,i+1,"::")) && i+2<p->limit && p->t[i+2].tag==T_NL)
        issue(p,i+1,lit("Quote net names containing special characters"));
    if (!part(p,i) || boundary(p,i)) issue(p,i,lit(message));
    p->i=i+1;
    if (p->t[i].tag==T_STR) return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,raw(p,i)),i);
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && !infix_at(p,i) ? k : 0;
}

static void relax(Parser *p,V *args) {
    size_t i=nonl(p,p->i);
    int mode=key(p,i);
    if (mode!=MODE_NONE && mode!=MODE_SELECT)
        issue(p,i,lit("Expected NONE or SELECT in LVS RELAX INITIAL CPOINTS"));
    p->i=i+1;
    add(p->d,args,measure_option(p,keys[mode-1],list(p->d),i));
    i=nonl(p,p->i);
    if (mode==MODE_SELECT && key(p,i)==SOFT_KEY) {
        size_t j=nonl(p,i+1);
        if (key(p,j)!=ONLY_KEY) issue(p,j,lit("Expected ONLY after SOFT"));
        p->i=j+1;
        add(p->d,args,measure_option(p,"SOFT ONLY",list(p->d),i));
        i=nonl(p,p->i);
    }
    if (key(p,i)==STRICT_KEY) {
        p->i=i+1;
        add(p->d,args,measure_option(p,"STRICT",list(p->d),i));
    }
}

void parse_lvs_cpoint(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    if (kind==CPOINT) {
        add(p->d,args,net(p,"Expected an LVS CPOINT layout net name"));
        add(p->d,args,net(p,"Expected an LVS CPOINT source net name"));
    } else relax(p,args);
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
}

static Str net_name(const V *field) {
    return svrf_text(svrf_field(field,is_node(field,N_StringLiteral) ? "value" : "name"));
}

void validate_lvs_cpoint(Doc *d,V *n,int kind) {
    if (kind!=CPOINT) return;
    const V *args=get(n,"arguments");
    for (size_t side=0;side<2;side++) {
        const V *site=svrf_at(args,side);
        if (!net_name(site).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty net name"),
                       SVRF_ERROR,svrf_value_span(site));
    }
}

typedef struct Mapping {
    struct Mapping *next;
    PPRegion *region;
    Str name,mate;
} Mapping;

typedef struct {
    PPIndex *guards;
    PPPath *cases;
    size_t count;
    Mapping **table[2][2];
} Mappings;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Mappings *m=ctx;
    if (lvs_cpoint_head(n)==CPOINT) {
        m->count++;
        return;
    }
    const V *words=get(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"LVS") || !equals(svrf_text(svrf_at(words,1)),"COMPARE") ||
        !equals(svrf_text(svrf_at(words,2)),"CASE") || equals(svrf_text(svrf_at(words,3)),"STRICT")) return;
    size_t start=svrf_count(words)>3 ? 3 : 0;
    const V *options=start ? words : get(n,"arguments");
    for (size_t i=start;i<svrf_count(options);i++) {
        Str value=svrf_text(svrf_at(options,i));
        if (equals(value,"NAMES") || equals(value,"YES")) pp_remember(m->guards,&m->cases,region);
    }
}

static int record(Doc *d,Mappings *m,int sensitive,int side,Str name,Str mate,PPRegion *region) {
    Mapping **slot=m->table[sensitive][side]+str_hash(name)%m->count;
    Mapping *current=NULL;
    int conflict=0;
    for (Mapping *a=*slot;a;a=a->next) {
        if (!equal(a->name,name)) continue;
        if (a->region==region) current=a;
        if (!conflict && !equal(a->mate,mate) && pp_compatible(a->region,region)) {
            int level=pp_coverage_within(m->guards,m->cases,region,a->region);
            conflict=sensitive ? level>0 : level<2;
        }
    }
    /* A branch with two distinct mates conflicts with any later pair. */
    if (!current) {
        current=alloc_mem(d,sizeof(*current));
        *current=(Mapping){.next=*slot,.region=region,.name=name,.mate=mate};
        *slot=current;
    } else if (!equal(current->mate,mate)) current->mate=lit("");
    return conflict;
}

static void check_pair(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || lvs_cpoint_head(n)!=CPOINT) return;
    Mappings *m=ctx;
    const V *args=get(n,"arguments");
    Str names[]={net_name(svrf_at(args,0)),net_name(svrf_at(args,1))};
    if (!names[0].size || !names[1].size) return;
    Str folded[]={upper(d,names[0]),upper(d,names[1])};
    for (int side=0;side<2;side++) {
        int conflict=record(d,m,0,side,folded[side],folded[1-side],region);
        if (m->cases) conflict|=record(d,m,1,side,names[side],names[1-side],region);
        if (conflict)
            result_config_note(d,(V *)svrf_at(args,side),"semantic.lvs_cpoint.conflict",
                               "Net has conflicting LVS CPOINT mappings",0);
    }
}

void check_lvs_cpoint(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Mappings m={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&m);
    if (m.count<2) return;
    int modes=m.cases ? 2 : 1;
    for (int sensitive=0;sensitive<modes;sensitive++) {
        for (int side=0;side<2;side++) {
            m.table[sensitive][side]=alloc_array(d,m.count,sizeof(Mapping *));
            memset(m.table[sensitive][side],0,m.count*sizeof(Mapping *));
        }
    }
    pp_visit_configuration(d,statements,guards,root,check_pair,&m);
}
