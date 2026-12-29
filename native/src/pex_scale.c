#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { COUPLING_SCALE=1, RESISTANCE_SCALE, PEX_MAGNIFY };
enum { X_KEY=1, Y_KEY, PROPERTY_KEY, BASE_KEY };
static const char *const options[]={"SCALEX","SCALEY","PROPERTY","BASE",NULL};

int pex_scale_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str second=svrf_text(svrf_at(words,1));
    if (svrf_count(words)==2 && equals(second,"MAGNIFY")) return PEX_MAGNIFY;
    if (svrf_count(words)!=3 || !equals(second,"SCALE")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (equals(third,"COUPLING")) return COUPLING_SCALE;
    if (equals(third,"RESISTANCE")) return RESISTANCE_SCALE;
    return 0;
}

static int next_infix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    return i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
           at(p,i,"}") || field_definition(p,i) || next_infix(p,i) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    if (at(p,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit("PEX scaling"));
    }
    /* The next statement may share a row with the offending field. */
    size_t end=i;
    while (end<p->limit && p->t[end].tag!=T_NL && !boundary(p,end)) end++;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t scale_name_end(Parser *p,size_t i) {
    int name=i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR);
    /* A dangling qualifier must not steal the next row's definition. */
    size_t end=i+1;
    while (name && (at(p,end,":") || at(p,end,"::"))) {
        if (!part(p,end+1)) bad_field(p,end,lit("Expected a qualified name"));
        end+=2;
    }
    return end;
}

static V *scale_name(Parser *p,size_t i,size_t end) {
    p->i=end;
    int quoted=p->t[i].tag==T_STR && end==i+1;
    Str id=pack(p,i,end,0,1,1);
    V *value=quoted ? strv(p->d,id) : spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",value,i);
}

static V *scale_layer(Parser *p,size_t i,int first) {
    size_t end=scale_name_end(p,i);
    int stop=boundary(p,i);
    if (first && stop) return NULL;
    if (stop || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
        bad_field(p,i,lit("Expected an LVS layer name"));
    return scale_name(p,i,end);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,options) || boundary(p,i);
}

static V *factor(Parser *p,int optional) {
    size_t i=nonl(p,p->i),name=scale_name_end(p,i);
    if (optional && boundary(p,i)) return NULL;
    size_t end=measure_scalar_end(p,i,reserved);
    if (end==SIZE_MAX) bad_field(p,i,lit("Expected a numeric scale factor"));
    if (end==name && end>i+1) return scale_name(p,i,end);
    /* Check inside groups too: printing may remove redundant parentheses. */
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            bad_field(p,i,lit("Expected a numeric scale factor"));
    return measure_arg(p,options,SCALAR,35,MEASURE_NUMERIC,"PEX","a numeric scale factor");
}

static V *option(Parser *p,int key) {
    size_t i=nonl(p,p->i);
    const char *word=options[key-1];
    if (measure_key(p,i,options)!=key || next_infix(p,i))
        bad_field(p,i,join(p->d,lit("Expected "),lit(word)));
    p->i=i+1;
    V *values=list(p->d);
    if (key==X_KEY || key==Y_KEY) add(p->d,values,factor(p,0));
    return measure_option(p,word,values,i);
}

static void parse_fields(Parser *p,V *args,int kind,const char *command) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    if (kind==PEX_MAGNIFY) {
        if (measure_key(p,i,options)==X_KEY) {
            add(d,args,option(p,X_KEY));
            add(d,args,option(p,Y_KEY));
        } else add(d,args,factor(p,0));
        i=nonl(p,p->i);
        if (measure_key(p,i,options)==PROPERTY_KEY && !next_infix(p,i)) add(d,args,option(p,PROPERTY_KEY));
    } else {
        if (kind==COUPLING_SCALE && measure_key(p,i,options)==BASE_KEY)
            bad_field(p,i,lit("Expected an LVS layer name before BASE"));
        /* Preserve the existing semantic minimums for both SCALE commands. */
        V *layer=scale_layer(p,i,1);
        if (!layer) return;
        add(d,args,layer);
        if (kind==COUPLING_SCALE) {
            i=nonl(p,p->i);
            add(d,args,measure_key(p,i,options)==BASE_KEY ? option(p,BASE_KEY) : scale_layer(p,i,0));
        }
        V *value=factor(p,kind==RESISTANCE_SCALE);
        if (value) add(d,args,value);
    }
    i=nonl(p,p->i);
    if (!boundary(p,i)) bad_field(p,i,join(d,lit("Unexpected field after "),lit(command)));
}

void parse_pex_scale(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    parse_fields(p,get(n,"arguments"),kind,command);
    p->window=outer;
}

static void invalid(Doc *d,V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static V *scale_value(V *field) {
    return is_node(field,N_GeometryOption) ? (V *)svrf_at(get(field,"arguments"),0) : field;
}

static void check_factor(Doc *d,V *value,int magnify,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && magnify && x<=0)
        invalid(d,value,"Expected a positive PEX magnification");
}

void validate_pex_scale(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args) || (kind==RESISTANCE_SCALE && svrf_count(args)==1)) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected scale arguments"),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *value=scale_value((V *)svrf_at(args,i));
        if (is_node(value,N_StringLiteral) && !svrf_text(get(value,"value")).size)
            invalid(d,value,"Expected a nonempty LVS layer name");
        if (is_node(value,N_NumberLiteral)) check_factor(d,value,kind==PEX_MAGNIFY,NULL,NULL);
    }
}

void validate_pex_scale_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    int magnify=pex_scale_head(n)==PEX_MAGNIFY;
    if (!magnify && svrf_count(args)<2) return;
    for (size_t i=0;i<svrf_count(args);i++) {
        if (!magnify && i+1<svrf_count(args)) continue;
        V *value=scale_value((V *)svrf_at(args,i));
        if (!value) continue;
        visit(ctx,value);
        if (!is_node(value,N_NumberLiteral)) check_factor(d,value,magnify,lookup,ctx);
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } MagnifyState;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || pex_scale_head(n)!=PEX_MAGNIFY) return;
    MagnifyState *state=ctx;
    int level=pp_coverage(state->guards,state->seen,region);
    if (level) result_config_note(d,n,"semantic.pex.duplicate_magnify",
                                  "PEX MAGNIFY may be specified only once",level==2);
    pp_remember(state->guards,&state->seen,region);
}

void check_pex_magnify(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    MagnifyState state={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_setting,&state);
}
