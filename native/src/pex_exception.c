#include "directive_scalars.h"
#include "typed_directives.h"

static const struct { const char *name; int limit; } exceptions[]={
    {"ALIAS_DEPRECATION_MESSAGE",2}, {"BAMAPFILE_PINEXCEPT",2}, {"BAMAPFILE_SYNTAX_ERROR",2},
    {"CHECK_ALL_UNMAPPED_CALIBRATED",2}, {"CHECK_ALL_UNMAPPED_LAYER",2}, {"CHECK_INVALID_VALUES",2},
    {"COLOR_SHIFT_CONFLICT",2}, {"CONTACT_LAYER_CONNECTIVITY",2}, {"DATA_ON_LAYER_MAPPED_TO_NON_CALIBRATED",2},
    {"DRC_PEX_UNMAP_NON_EMPTY_LAYER",2}, {"EMPTY_AFTER_CLEANING",2}, {"IGNORE_EXPLICIT_UNMAPPED_LAYER",2},
    {"IGNORE_UNDEFINED_LAYER",2}, {"IGNORE_UNMAPPED_LAYER",2}, {"LVS_REQUIRED_MODEL_LAYER",2},
    {"MAP_NOT_CALIBRATED_LAYER",2}, {"MAP_UNDEFINED_LAYER",2}, {"MULTIPLEIDX_PORTS_WARNING",1},
    {"MULTI_LAYER_PIN_NETLIST_CONNECTION",1}, {"NO_GROUND_NETNAME",2}, {"PEX_DEF_MAP_CHECK",2},
    {"PEX_DETECT_SHORTS",2}, {"PROBE_OUTSIDE_NET",2}, {"RGATE_DELTA_NOT_ALLOWED",2},
    {"UNMAP_UNDEFINED_LAYER",2}, {"VIA_MAPPED_TO_CONDUCTOR",2}, {"XCELL_NOT_FOUND",2}, {"ZERO_THICKNESS_LAYER",2}
};
enum { EXCEPTION_COUNT=sizeof(exceptions)/sizeof(exceptions[0]) };

int pex_exception_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"EXCEPTION") &&
           equals(svrf_text(svrf_at(words,2)),"SEVERITY");
}

static size_t dangling(const Parser *p,size_t i) {
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) return j;
    }
    return SIZE_MAX;
}

static int reserved(const Parser *p,size_t i) {
    if (at(p,i,"$")) return !part(p,i+1) || scalar_boundary(p,i+1,1);
    return scalar_reserved(p,i);
}

static V *wrapped_level(Parser *p,size_t i,size_t end) {
    /* Keep source positions but remove line breaks inside signs and function calls. */
    Parser view=*p;
    view.t=alloc_array(p->d,end-i+1,sizeof(Token));
    size_t count=0;
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag!=T_NL) view.t[count++]=p->t[j];
    view.t[count]=p->t[p->n-1];
    view.i=0;
    view.limit=count;
    view.n=count+1;
    view.window=(StatementWindow){count,count,0,p->window.mode,0};
    V *value=expr(&view,35,SCALAR);
    if (view.i!=count) syntax_at(p,i,lit("Expected a numeric PEX severity"));
    p->i=end;
    return value;
}

static svrf_visit preserve_spelling(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name"));
        field((V *)n,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *severity(Parser *p,const char *command) {
    static const char *const none[]={NULL};
    size_t i=nonl(p,p->i),colon=dangling(p,i);
    if (colon!=SIZE_MAX) scalar_issue(p,colon,lit("Expected a qualified name"));
    size_t end=measure_scalar_end(p,i,reserved);
    /* The expression parser also takes infix operators from the next row. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (at(p,op,"(") && p->t[end-1].tag==T_ID && numeric_function(spelling(p,end-1)) &&
            !at(p,end-2,":") && !at(p,end-2,"::") && !at(p,end-2,"$"))
            end=measure_scalar_end(p,op,reserved);
        else if (has(p,op,F_ARITHMETIC_BP) && !at(p,op,"&&") && !at(p,op,"||"))
            end=measure_scalar_end(p,nonl(p,op+1),reserved);
        else break;
    }
    if (end==SIZE_MAX) scalar_issue(p,i,lit("Expected a numeric PEX severity"));
    int quoted=0,wrapped=0;
    size_t previous=i;
    for (size_t j=i+1;j<end;j++) {
        if (p->t[j].tag==T_NL) {
            if (at(p,previous,":") || at(p,previous,"::")) scalar_issue(p,j-1,lit("Expected a qualified name"));
            wrapped=1;
            continue;
        }
        quoted|=p->t[j].tag==T_STR;
        if (at(p,j,"[") || ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,previous,":") &&
            !at(p,previous,"::") && (part(p,previous) || at(p,previous,")") || reserved(p,j))))
            scalar_issue(p,i,lit("Expected a numeric PEX severity"));
        previous=j;
    }
    /* Bound both expression parsers to the field in the original token stream. */
    size_t saved=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=wrapped ? wrapped_level(p,i,end) : measure_arg(p,none,SCALAR,35,MEASURE_NUMERIC,command,"a numeric severity");
    p->recovery_stop=saved;
    if (quoted && svrf_walk(value,preserve_spelling,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_pex_exception(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    if (scalar_boundary(p,p->i-1,0)) {
        p->i--; /* The apparent last keyword belongs to the next statement. */
        scalar_issue(p,p->i,lit("Expected SEVERITY in PEX EXCEPTION"));
    }
    size_t i=nonl(p,p->i),colon=dangling(p,i);
    if (colon!=SIZE_MAX) scalar_issue(p,colon,lit("Expected a PEX exception name"));
    if (i>=p->limit || p->t[i].tag!=T_ID || scalar_boundary(p,i,0))
        scalar_issue(p,i,lit("Expected a PEX exception name"));
    p->i=i+1;
    add(p->d,args,measure_item(p,N_TraceName,"name",strv(p->d,raw(p,i)),i));
    add(p->d,args,severity(p,command));
    i=nonl(p,p->i);
    if (dangling(p,i)!=SIZE_MAX || !scalar_boundary(p,i,0))
        scalar_issue(p,i,lit("Unexpected field after PEX EXCEPTION SEVERITY"));
    p->window=outer;
}

static int exception_index(Doc *d,const V *name) {
    Str key=upper(d,svrf_text(svrf_field(name,"name")));
    for (int i=0;i<EXCEPTION_COUNT;i++)
        if (equals(key,exceptions[i].name)) return i;
    return -1;
}

static void check_level(Doc *d,int index,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (!checked_finite_scalar(d,value,&x,lookup,ctx) || index<0) return;
    if (!is_integer(x) || x<0 || x>exceptions[index].limit || !integral_operand(d,value,lookup,ctx))
        diagnostic(d,"semantic.directive.invalid_value",lit("Invalid severity for this PEX exception"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_exception(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    const V *name=svrf_at(args,0);
    if (svrf_count(args)!=2 || !is_node(name,N_TraceName)) {
        diagnostic(d,"semantic.directive.argument_shape",lit("Expected a PEX exception name and severity"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    int index=exception_index(d,name);
    if (index<0)
        diagnostic(d,"semantic.pex.unknown_exception",lit("Unknown PEX exception name"),
                   SVRF_ERROR,svrf_value_span(name));
    V *value=(V *)svrf_at(args,1);
    if (is_node(value,N_NumberLiteral)) check_level(d,index,value,NULL,NULL);
}

void validate_pex_exception_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    if (svrf_count(args)!=2 || !is_node(svrf_at(args,0),N_TraceName)) return;
    V *value=(V *)svrf_at(args,1);
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral))
        check_level(d,exception_index(d,svrf_at(args,0)),value,lookup,ctx);
}

typedef struct { PPIndex *guards; PPPath *owners[EXCEPTION_COUNT]; } Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_exception_head(n)) return;
    V *name=(V *)svrf_at(get(n,"arguments"),0);
    if (!is_node(name,N_TraceName)) return;
    int index=exception_index(d,name);
    if (index<0) return;
    Settings *settings=ctx;
    PPPath **owners=&settings->owners[index];
    int level=pp_coverage(settings->guards,*owners,region);
    if (level) result_config_note(d,name,"semantic.pex.duplicate_exception","Repeated PEX exception setting",level==2);
    pp_remember(settings->guards,owners,region);
}

void check_pex_exception(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
