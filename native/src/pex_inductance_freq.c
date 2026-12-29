#include "measurement_fields.h"
#include "typed_directives.h"

enum { INDUCTANCE=1, GLOBAL_SWITCH_TIME };
enum { K_LAYOUT=1, K_SOURCE, K_MAXIMUM, K_FREQUENCY, K_SWITCH, K_TIME };
static const char *const keys[]={"LAYOUTNAMES","SOURCENAMES","MAXIMUM","FREQUENCY","SWITCH","TIME",NULL};

int pex_inductance_freq_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"INDUCTANCE")) return 0;
    if (svrf_count(words)==2) return INDUCTANCE;
    if (svrf_count(words)==4 && equals(svrf_text(svrf_at(words,2)),"SWITCH") &&
        equals(svrf_text(svrf_at(words,3)),"TIME")) return GLOBAL_SWITCH_TIME;
    return 0;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
           (part(p,i) && infix_at(p,i)) ||
           (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    /* Keep wrapped clauses and bracket contents, but stop before the next definition. */
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    /* A dangling qualifier must not absorb a definition on the next row. */
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) bad_field(p,j,lit("Expected a qualified name in PEX INDUCTANCE"));
    }
    return i;
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && compact_field_end(p,i,0)==i+1 && !infix_at(p,i) ? k : 0;
}

static V *net_name(Parser *p,size_t i) {
    if (!part(p,i) || key(p,i) || boundary(p,i))
        bad_field(p,i,lit("Expected a net name in PEX INDUCTANCE"));
    size_t end=name_end(p,i),tail=nonl(p,end);
    if (at(p,tail,":") || at(p,tail,"::")) bad_field(p,i,lit("Expected a qualified net name"));
    if (p->t[i].tag==T_STR && end==i+1) {
        p->i=end;
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    }
    size_t compact=compact_field_end(p,i,0);
    p->i=end>compact ? end : compact;
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,p->i,0,0,0)),i);
}

static V *flag(Parser *p,size_t i,int k) {
    p->i=i+1;
    const char *label=keys[k-1];
    if (k==K_SWITCH) {
        size_t j=peek_field(p);
        if (key(p,j)!=K_TIME) bad_field(p,j,lit("Expected TIME after SWITCH"));
        p->i=j+1;
        label="SWITCH TIME";
    }
    return measure_option(p,label,list(p->d),i);
}

static void prefix(Parser *p,V *args,size_t i) {
    int k=key(p,i);
    if (k!=K_MAXIMUM && k!=K_FREQUENCY) {
        if (k==K_LAYOUT || k==K_SOURCE) {
            add(p->d,args,flag(p,i,k));
            i=peek_field(p);
        }
        add(p->d,args,net_name(p,i));
        i=peek_field(p);
        k=key(p,i);
    }
    if (k==K_MAXIMUM) {
        add(p->d,args,flag(p,i,k));
        i=peek_field(p);
        k=key(p,i);
        if (k!=K_FREQUENCY) bad_field(p,i,lit("Expected FREQUENCY after MAXIMUM"));
    } else if (k!=K_FREQUENCY && k!=K_SWITCH)
        bad_field(p,i,lit("Expected FREQUENCY or SWITCH TIME in PEX INDUCTANCE"));
    add(p->d,args,flag(p,i,k));
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

void parse_pex_inductance_freq(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    /* Recovery only advances the cursor. Give a following definition its TIME back. */
    if (kind==GLOBAL_SWITCH_TIME && field_definition(p,p->i-1)) {
        p->i--;
        bad_field(p,p->i,lit("Expected TIME after SWITCH"));
    }
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    if (kind==INDUCTANCE) {
        prefix(p,args,i);
        i=peek_field(p);
    } else if (boundary(p,i)) {
        /* The exact SWITCH TIME head has a dictionary minimum. */
        p->window=outer;
        return;
    }

    size_t end=measure_scalar_end(p,i,reserved);
    if (end==SIZE_MAX) bad_field(p,i,join(p->d,lit(command),lit(" requires a numeric value")));
    /* Grouping cannot turn a reserved word or a string into a scalar. */
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            bad_field(p,i,join(p->d,lit(command),lit(" requires a numeric value")));
    add(p->d,args,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,command,"a numeric value"));
    i=peek_field(p);
    if (!boundary(p,i)) bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_value(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && x<=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive frequency or switch time"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_inductance_freq(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (kind==GLOBAL_SWITCH_TIME && !svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",lit("PEX INDUCTANCE SWITCH TIME requires a value"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(get(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty net name"),
                       SVRF_ERROR,svrf_value_span(arg));
        if (is_node(arg,N_NumberLiteral)) check_value(d,arg,NULL,NULL);
    }
}

void validate_pex_inductance_freq_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) return;
    V *value=(V *)svrf_at(args,svrf_count(args)-1);
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_value(d,value,lookup,ctx);
}

typedef struct { PPIndex *guards; PPPath *paths,*primaries; } SourceInputs;

static void collect_source(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive) || !svrf_count(get(n,"arguments"))) return;
    SourceInputs *inputs=ctx;
    int kind=result_control(n);
    if (kind==RC_SOURCE_PATH) pp_remember(inputs->guards,&inputs->paths,region);
    if (kind==RC_SOURCE_PRIMARY) pp_remember(inputs->guards,&inputs->primaries,region);
}

static void check_source(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_inductance_freq_head(n)!=INDUCTANCE) return;
    V *site=(V *)svrf_at(get(n,"arguments"),0);
    if (!is_node(site,N_GeometryOption) || !equals(svrf_text(get(site,"kind")),"SOURCENAMES")) return;
    SourceInputs *inputs=ctx;
    int path=pp_coverage(inputs->guards,inputs->paths,region);
    int primary=pp_coverage(inputs->guards,inputs->primaries,region);
    if (path<2 || primary<2)
        result_config_note(d,site,"semantic.pex.inductance_source","SOURCENAMES requires SOURCE PATH and SOURCE PRIMARY",
                           certain && (!path || !primary));
}

void check_pex_inductance_freq(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    SourceInputs inputs={guards,NULL,NULL};
    pp_visit_configuration(d,statements,guards,root,collect_source,&inputs);
    pp_visit_configuration(d,statements,guards,root,check_source,&inputs);
}
