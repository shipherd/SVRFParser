#include "measurement_fields.h"
#include "typed_directives.h"

int dfm_ys_autostart_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"YS") && equals(svrf_text(svrf_at(words,2)),"AUTOSTART");
}

static int absolute_name(const Parser *p,size_t i) {
    /* A separate ::proc starts a Tcl name, not a suffix of the previous field. */
    return i && at(p,i,"::") && (p->t[i-1].tag==T_NL || p->t[i-1].b.byte!=p->t[i].a.byte) &&
           part(p,i+1) && p->t[i].b.byte==p->t[i+1].a.byte;
}

static size_t field_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && !absolute_name(p,end)) {
        if (!part(p,end+1) || (p->t[end-1].b.byte==p->t[end].a.byte &&
                               p->t[end].b.byte!=p->t[end+1].a.byte)) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    /* General definition lookahead can join a broken qualifier to the next row. */
    size_t end=field_end(p,i);
    if (at(p,end,":") || at(p,end,"::") || at(p,nonl(p,end),"::")) return 0;
    Parser view=*p;
    view.i=i;
    return field_definition(p,i) || next_layer_infix(&view) ||
           (p->t[i].tag==T_ID && end==i+1 && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=field_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

void parse_dfm_ys_autostart(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    while (!boundary(p,i=nonl(p,p->i))) {
        size_t first=svrf_count(args) && absolute_name(p,i) ? i+1 : i;
        if (!part(p,first)) issue(p,i,join(p->d,lit("Expected a name in "),lit(command)));
        size_t end=field_end(p,first);
        if ((at(p,end,":") || at(p,end,"::")) && !absolute_name(p,end))
            issue(p,end,lit("Incomplete qualified name"));
        int quoted=0;
        for (size_t j=first;j<end;j+=2) {
            if (p->t[j].tag!=T_STR) continue;
            if (!closed_quoted_field(raw(p,j))) issue(p,j,lit("Unterminated quoted name"));
            quoted=1;
        }
        p->i=end;
        V *value=strv(p->d,pack(p,i,end,0,1,0));
        add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
    }
    p->window=outer;
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_TraceName) ? "name" : "value"));
}

void validate_dfm_ys_autostart(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    if (svrf_count(args)<2) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a TVF function and at least one Tcl procedure"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!name_text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct Function {
    struct Function *next;
    Str id;
    PPProviders paths;
    TvfLibrary library;
} Function;

typedef struct Use {
    struct Use *next;
    V *args;
    Function *function;
    PPRegion *region;
    int certain;
} Use;

typedef struct {
    PPIndex *guards;
    Function **buckets;
    size_t capacity;
    Use *uses;
} Functions;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    const V *args=get(n,"arguments"),*words=get(n,"keywords");
    size_t count=svrf_count(args);
    if (count<2) return;
    int declaration=svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"TVF") &&
                    equals(svrf_text(svrf_at(words,1)),"FUNCTION");
    if (!declaration && !dfm_ys_autostart_head(n)) return;
    /* The optional return kind precedes the name. */
    V *site=(V *)svrf_at(args,declaration ? count-2 : 0);
    Str id=upper(d,declaration ? svrf_text(site) : name_text(site));
    if (!id.size) return;
    Functions *functions=ctx;
    Function **slot=functions->buckets+str_hash(id)%functions->capacity;
    while (*slot && !equal((*slot)->id,id)) slot=&(*slot)->next;
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(Function){.id=id};
    }
    if (declaration) {
        PPProviders *paths=&(*slot)->paths;
        pp_remember(functions->guards,certain ? &paths->certain : &paths->possible,region);
        tvf_declare(d,functions->guards,&(*slot)->library,svrf_text(svrf_at(args,count-1)),region,certain);
    } else {
        Use *use=alloc_mem(d,sizeof(*use));
        *use=(Use){functions->uses,get(n,"arguments"),*slot,region,certain};
        functions->uses=use;
    }
}

void check_dfm_ys_autostart(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Functions functions={.guards=guards,.capacity=svrf_count(statements)+64};
    functions.buckets=alloc_array(d,functions.capacity,sizeof(*functions.buckets));
    memset(functions.buckets,0,functions.capacity*sizeof(*functions.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&functions);
    for (Use *use=functions.uses;use;use=use->next) {
        PPProviders *paths=&use->function->paths;
        int level=pp_coverage(guards,paths->certain,use->region);
        if (level<2)
            result_config_note(d,(V *)svrf_at(use->args,0),"semantic.dfm.ys_autostart_function",
                               "DFM YS AUTOSTART requires a matching TVF FUNCTION",
                               use->certain && !level && !pp_reachable(paths->possible,use->region));
        else for (size_t i=1;i<svrf_count(use->args);i++)
            tvf_check_proc(d,guards,&use->function->library,(V *)svrf_at(use->args,i),use->region,use->certain);
    }
}
