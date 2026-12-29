#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const tags[]={
    "D","DRAIN","S","SOURCE","T","TEXT PORT","C","COLLECTOR","E","EMITTER","NEG","POS",NULL
};
static const char *const collisions[]={"SOURCE","PORT","TEXT",NULL};
static const char *const port[]={"PORT",NULL};

int pex_driver_tags_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==5 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"GENERATE") && equals(svrf_text(svrf_at(words,2)),"DRIVER") &&
           equals(svrf_text(svrf_at(words,3)),"FILE") && equals(svrf_text(svrf_at(words,4)),"TAG");
}

static int infix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int stop(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}");
}

static int boundary(const Parser *p,size_t i) {
    if (stop(p,i)) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    int qualified=at(p,i+1,":") || at(p,i+1,"::");
    if (qualified) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
    }
    return field_definition(p,i) || infix(p,i) ||
           (!qualified && p->t[i].tag==T_ID && field_starts_statement(p,i));
}

/* SIZE_MAX leaves a following statement untouched; no progress means a malformed field. */
static size_t tag_end(const Parser *p,size_t i) {
    if (measure_key(p,i,collisions) && !infix(p,i)) {
        size_t j=nonl(p,i+1),ignored=i;
        if (at(p,i,"TEXT")) {
            if (measure_key(p,j,port) && !infix(p,j)) return j+1;
            if (stop(p,j) || field_definition(p,j)) return i+1;
            if (measure_key(p,j,tags)) {
                size_t k=nonl(p,j+1);
                if (measure_key(p,k,tags) || boundary(p,k) || manual_at(p,j,&ignored)) return i+1;
            }
        } else if (!manual_at(p,i,&ignored)) return i+1;
    }
    if (boundary(p,i)) return SIZE_MAX;
    return p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") ? i+1 : i;
}

static void bad_tag(Parser *p,size_t i) {
    size_t end=i,after;
    while ((after=tag_end(p,end))!=SIZE_MAX) {
        if (after>end) end=after;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (part(p,end)) end=local_name_end(p,end);
        else end++;
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit("Expected a driver tag"));
}

void parse_pex_driver_tags(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i),end=tag_end(p,i);
        if (end==SIZE_MAX) break;
        if (end==i) bad_tag(p,i);
        p->i=end;
        Str name=end==i+1 ? raw(p,i) : pack(p,i,end,1,0,0);
        add(p->d,args,measure_item(p,N_TraceName,"name",strv(p->d,name),i));
    }
}

void validate_pex_driver_tags(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected at least one driver tag"),SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *tag=svrf_at(args,i);
        Str name=upper(d,svrf_text(svrf_field(tag,"name")));
        size_t k=0;
        while (tags[k] && !equals(name,tags[k])) k++;
        if (!tags[k])
            diagnostic(d,"semantic.directive.invalid_value",lit("Unknown driver tag"),SVRF_ERROR,svrf_node_span(tag));
    }
}

typedef struct { PPIndex *guards; PPPath *peec,*possible; } Modes;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!is_node(n,N_Directive) || !pex_inductance_mode_head(n)) return;
    const V *mode=svrf_at(svrf_field(n,"arguments"),0);
    Modes *m=ctx;
    if (mode && equals(svrf_text(svrf_field(mode,"kind")),"PEEC"))
        pp_remember(m->guards,certain ? &m->peec : &m->possible,region);
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pex_driver_tags_head(n) || !svrf_count(get(n,"arguments"))) return;
    Modes *m=ctx;
    int level=pp_coverage(m->guards,m->peec,region);
    if (level || pp_coverage(m->guards,m->possible,region))
        result_config_note(d,n,"semantic.pex.driver_tags_peec","Driver tags are not supported in PEEC mode",
                           certain && level==2);
}

void check_pex_driver_tags(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Modes m={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&m);
    pp_visit_configuration(d,statements,guards,root,check,&m);
}
