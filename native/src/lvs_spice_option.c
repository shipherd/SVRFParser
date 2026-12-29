#include "directive_scalars.h"
#include "typed_directives.h"

static const char *const flags[]={"F","S","X",NULL};

int lvs_spice_option_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"SPICE") && equals(svrf_text(svrf_at(words,2)),"OPTION");
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count after the full head, not inside a nested right-hand operation. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || at(p,i,"{")) return 1;
    /* An attached, dangling qualifier must not borrow the next statement's name. */
    if (part(p,i) && (at(p,i+1,":") || at(p,i+1,"::")) && p->t[i].b.byte==p->t[i+1].a.byte &&
        (!part(p,i+2) || p->t[i+1].b.byte!=p->t[i+2].a.byte)) return 0;
    if (scalar_boundary(p,i,0)) {
        /* Even an invalid field stays before a complete prefix operation. */
        if ((p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || field_starts_statement(p,i)) return 1;
        Parser view=*p;
        view.i=i;
        return !next_layer_infix(&view) || !prefix_operation(p,i+1);
    }
    if (!part(p,i) && !at(p,i,"(")) return 0;
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    static const char *const copy[]={"COPY",NULL};
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit) return 0;
    if (measure_key(p,op,size)) return measure_key(p,nonl(p,op+1),by);
    if ((has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && !at(p,op+1,":") &&
        !at(p,op+1,"::") && !field_definition(p,op))
        return has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS);
    return at(p,i,"(") && !measure_key(p,op,copy) && infix_line(p,i);
}

static void issue(Parser *p,size_t i) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            end=after!=SIZE_MAX ? after : end+1;
        } else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit("Expected an LVS SPICE option"));
}

void parse_lvs_spice_option(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        if (boundary(p,i)) break;
        Tag tag=p->t[i].tag;
        if ((tag!=T_ID && tag!=T_STR) || at(p,i+1,":") || at(p,i+1,"::") ||
            (tag==T_STR && !closed_quoted_field(raw(p,i)))) issue(p,i);
        int key=measure_key(p,i,flags);
        p->i=i+1;
        if (key) add(d,args,measure_option(p,flags[key-1],list(d),i));
        else if (tag==T_STR) add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i));
        else add(d,args,measure_item(p,N_TraceName,"name",strv(d,raw(p,i)),i));
    }
    p->window=outer;
}

static const V *invalid_option(const V *args) {
    int last=-1;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) return arg;
        Str key=svrf_text(svrf_field(arg,"kind"));
        int rank=0;
        while (flags[rank] && !equals(key,flags[rank])) rank++;
        if (!flags[rank] || rank<=last) return arg;
        last=rank;
    }
    return NULL;
}

void validate_lvs_spice_option(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an LVS SPICE option"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    const V *site=invalid_option(args);
    if (site)
        diagnostic(d,"semantic.directive.invalid_value",lit("Invalid LVS SPICE option or option order"),
                   SVRF_ERROR,svrf_value_span(site));
}

typedef struct {
    PPIndex *guards;
    PPPath *disabled;
} FloatingPins;

static void collect_disabled(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    if (svrf_count(words)!=5 || !equals(svrf_text(svrf_at(words,0)),"LVS") ||
        !equals(svrf_text(svrf_at(words,1)),"SPICE") || !equals(svrf_text(svrf_at(words,2)),"ALLOW") ||
        !equals(svrf_text(svrf_at(words,3)),"FLOATING") || !equals(svrf_text(svrf_at(words,4)),"PINS") ||
        svrf_count(args)!=1) return;
    const V *mode=svrf_at(args,0);
    if (svrf_typeof(mode)!=SVRF_STRING || ((const Atom *)mode)->quoted || !equals(svrf_text(mode),"NO")) return;
    FloatingPins *pins=ctx;
    pp_remember(pins->guards,&pins->disabled,region);
}

static void check_flags(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_spice_option_head(n)) return;
    const V *args=get(n,"arguments");
    V *first=(V *)svrf_at(args,0);
    FloatingPins *pins=ctx;
    if (first && !invalid_option(args) && equals(svrf_text(get(first,"kind")),"F") &&
        pp_coverage(pins->guards,pins->disabled,region))
        result_config_note(d,first,"semantic.lvs_spice.ignored_option","F is ignored when floating pins are disabled",0);
}

void check_lvs_spice_option(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    FloatingPins pins={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_disabled,&pins);
    if (pins.disabled) pp_visit_configuration(d,statements,guards,root,check_flags,&pins);
}
