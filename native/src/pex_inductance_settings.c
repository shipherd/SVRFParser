#include "measurement_fields.h"
#include "typed_directives.h"

enum { IND_FILTER=1, DRIVER_FILE, EXTRACT_LAYERS };
enum { K_APPROX=1, K_OFF, K_FILE, K_EXCLUSIVE, K_TAG };
static const char *const keys[]={"APPROX","OFF","FILE","EXCLUSIVE","TAG",NULL};
static const char *const port[]={"PORT",NULL};

int pex_inductance_settings_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"INDUCTANCE")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(third,"FILTER")) return IND_FILTER;
    if (svrf_count(words)!=4) return 0;
    Str fourth=svrf_text(svrf_at(words,3));
    if (equals(third,"DRIVER") && equals(fourth,"FILE")) return DRIVER_FILE;
    if (equals(third,"EXTRACT") && equals(fourth,"LAYERS")) return EXTRACT_LAYERS;
    return 0;
}

static int infix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i,int path) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return has(p,end,F_INFIX_BP) && !at(p,end,"BY") && !at(p,end+1,":") && !at(p,end+1,"::") &&
               !field_definition(p,end);
    }
    return field_definition(p,i) || infix(p,i) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
            (!path || compact_field_end(p,i,1)==i+1) && field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) {
            /* A suffix that happens to be a command is still part of this name. */
            while ((at(p,end+1,":") || at(p,end+1,"::")) && part(p,end+2)) end+=2;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *name_field(Parser *p,size_t i,int tags) {
    Doc *d=p->d;
    size_t end=i+1;
    /* Check qualifiers before definition lookahead can join the next row. */
    while (at(p,end,":") || at(p,end,"::")) {
        if (!part(p,end+1)) bad_field(p,end,lit("Expected a qualified name"));
        end+=2;
    }
    if (field_definition(p,i) || infix(p,i)) return NULL;
    if (end==i+1 && p->t[i].tag==T_ID) {
        /* Full tag names can also start SOURCE or TEXT statements. */
        size_t j=nonl(p,end),ignored=i;
        if (tags && at(p,i,"TEXT") && measure_key(p,j,port) && !infix(p,j)) {
            p->i=j+1;
            return measure_item(p,N_TraceName,"name",strv(d,pack(p,i,p->i,1,0,0)),i);
        }
        if (field_starts_statement(p,i) && !(tags && at(p,i,"SOURCE") && !manual_at(p,i,&ignored)))
            return NULL;
        if (tags && measure_key(p,i,keys)) bad_field(p,i,lit("Unexpected option in TAG list"));
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str original=pack(p,i,end,0,0,0);
    if (tags) return measure_item(p,N_TraceName,"name",strv(d,original),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,original) ? strv(d,name) : spelled_str(d,name,original,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static void names(Parser *p,V *args,int tags) {
    size_t i;
    while ((i=nonl(p,p->i))<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR)) {
        V *field=name_field(p,i,tags);
        if (!field) break;
        add(p->d,args,field);
    }
}

static void filter_options(Parser *p,V *args,size_t i) {
    int mode=measure_key(p,i,keys);
    if (!mode || mode==K_TAG) bad_field(p,i,lit("Expected an inductance filter mode"));
    p->i=i+1;
    add(p->d,args,measure_option(p,keys[mode-1],list(p->d),i));
    size_t j=nonl(p,p->i);
    if (mode==K_FILE && measure_key(p,j,keys)==K_TAG && !infix(p,j)) {
        p->i=j+1;
        V *tags=list(p->d);
        names(p,tags,1);
        if (!svrf_count(tags)) bad_field(p,nonl(p,p->i),lit("Expected a name after TAG"));
        add(p->d,args,measure_option(p,"TAG",tags,j));
    }
}

void parse_pex_inductance_settings(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (kind==EXTRACT_LAYERS) names(p,args,0);
    else if (!boundary(p,i,kind==DRIVER_FILE)) {
        if (kind==IND_FILTER) filter_options(p,args,i);
        else {
            V *value=field_literal(p,NULL,1);
            if (!value) bad_field(p,i,lit("Expected a driver filename"));
            int quoted=p->t[i].tag==T_STR;
            add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
        }
    }
    i=nonl(p,p->i);
    if (!boundary(p,i,0)) bad_field(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
}

void validate_pex_inductance_settings(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) {
        const char *command=kind==IND_FILTER ? "PEX INDUCTANCE FILTER" :
                            kind==DRIVER_FILE ? "PEX INDUCTANCE DRIVER FILE" : "PEX INDUCTANCE EXTRACT LAYERS";
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Expected an argument for "),lit(command)),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (kind==IND_FILTER) args=svrf_field(svrf_at(args,svrf_count(args)-1),"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *field=svrf_at(args,i);
        if (!svrf_text(svrf_field(field,is_node(field,N_StringLiteral) ? "value" : "name")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),SVRF_ERROR,svrf_node_span(field));
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } LayerSettings;

static void check_layers(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || pex_inductance_settings_head(n)!=EXTRACT_LAYERS ||
        !svrf_count(get(n,"arguments"))) return;
    LayerSettings *settings=ctx;
    int level=pp_coverage(settings->guards,settings->seen,region);
    if (level) result_config_note(d,n,"semantic.pex.duplicate_inductance_layers",
                                 "Repeated PEX INDUCTANCE EXTRACT LAYERS",level==2);
    pp_remember(settings->guards,&settings->seen,region);
}

void check_pex_inductance_settings(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    LayerSettings settings={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_layers,&settings);
}
