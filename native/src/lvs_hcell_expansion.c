#include "typed_directives.h"
#include "measurement_fields.h"

static const char *const cells[]={"HCELL","HCELLS",NULL};
static const char *const modes[]={"ALL","NONE","PRESET",NULL};
static const char *const fill[]={"FILL",NULL};
static const char *const no_mc[]={"NO_MC",NULL};
static const char *const report[]={"REPORT",NULL};

int lvs_hcell_expansion_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"AUTO") && equals(svrf_text(svrf_at(words,2)),"EXPAND");
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    Parser view=*p;
    view.i=i;
    return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
           next_layer_infix(&view) || (at(p,i,"(") && infix_line(p,i)) ||
           (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static size_t dangling(const Parser *p,size_t i) {
    /* Name lookahead normally crosses a newline after a qualifier. */
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) return j;
    }
    return SIZE_MAX;
}

static void bad_field(Parser *p,size_t i,Str message) {
    /* Keep wrapped options and bracket contents out of the following statement. */
    size_t end=i;
    for (;;) {
        size_t sep=dangling(p,end);
        if (sep!=SIZE_MAX) end=sep+1;
        else if (boundary(p,end)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else end=part(p,end) ? name_end(p,end) : end+1;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i),sep=dangling(p,i);
    if (sep!=SIZE_MAX) bad_field(p,sep,lit("Incomplete qualified name in LVS AUTO EXPAND"));
    return i;
}

static int mapping(const Parser *p,size_t i) {
    /* HCELL can start a separate pair of cell names after an incomplete head. */
    for (int j=0;j<2;j++) {
        if (!part(p,i) || p->t[i].tag==T_NUM || measure_key(p,i,modes) || measure_key(p,i,fill) ||
            measure_key(p,i,report) || measure_key(p,i,no_mc) || boundary(p,i) || dangling(p,i)!=SIZE_MAX) return 0;
        i=nonl(p,name_end(p,i));
    }
    return boundary(p,i);
}

static V *option(Parser *p,const char *const words[]) {
    size_t i=peek_field(p);
    int key=measure_key(p,i,words);
    if (!key || next_layer_infix(p)) return NULL;
    p->i=i+1;
    return measure_option(p,words[key-1],list(p->d),i);
}

static V *choice(Parser *p,int reporting) {
    V *mode=option(p,modes);
    if (mode) return mode;
    size_t start=peek_field(p);
    /* The option formatter groups negative report thresholds. */
    int grouped=reporting && !boundary(p,start) && field_take(p,"(");
    size_t i=peek_field(p),j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || boundary(p,j))
        bad_field(p,i,lit("Expected ALL, NONE, PRESET or a threshold"));
    p->i=j+1;
    if (grouped && !field_take(p,")"))
        bad_field(p,peek_field(p),lit("Expected ')' after report threshold"));
    V *value=node(p->d,N_NumberLiteral,range(p,start,p->i));
    Str digits=raw(p,j);
    field(value,"value",numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),digits) : digits));
    return value;
}

void parse_lvs_hcell_expansion(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    int marker=measure_key(p,i,cells);
    if (!marker || next_layer_infix(p) || (marker==1 && mapping(p,nonl(p,i+1))))
        bad_field(p,i,lit("Expected HCELL or HCELLS after LVS AUTO EXPAND"));
    p->i=i+1;
    add(d,args,measure_option(p,cells[marker-1],list(d),i));
    add(d,args,choice(p,0));
    i=peek_field(p);
    if (measure_key(p,i,fill) && !next_layer_infix(p)) {
        p->i=i+1;
        V *fields=list(d),*flag=option(p,no_mc);
        if (flag) add(d,fields,flag);
        add(d,args,measure_option(p,"FILL",fields,i));
        i=peek_field(p);
    }
    if (measure_key(p,i,report) && !next_layer_infix(p)) {
        p->i=i+1;
        V *fields=list(d);
        add(d,fields,choice(p,1));
        V *flag=option(p,fill);
        if (flag) add(d,fields,flag);
        add(d,args,measure_option(p,"REPORT",fields,i));
        i=peek_field(p);
    }
    if (!boundary(p,i)) bad_field(p,i,join(d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

void validate_lvs_hcell_expansion(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption) && equals(svrf_text(svrf_field(arg,"kind")),"REPORT"))
            arg=svrf_at(svrf_field(arg,"arguments"),0);
        double x;
        if (is_node(arg,N_NumberLiteral) && (!numeric(d,arg,&x) || !(x>0 && x<100)))
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a threshold strictly between 0 and 100"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } Expansion;

static void check_once(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_hcell_expansion_head(n)) return;
    Expansion *state=ctx;
    int level=pp_coverage(state->guards,state->seen,region);
    if (level) result_config_note(d,n,"semantic.lvs_hcell_expansion.duplicate","Repeated LVS AUTO EXPAND",level==2);
    pp_remember(state->guards,&state->seen,region);
}

void check_lvs_hcell_expansion(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Expansion state={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_once,&state);
}
