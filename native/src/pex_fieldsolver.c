#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { BOUNDARY=1, SPACING, ENVIRONMENT };
enum { X_AXIS=1, Y_AXIS, REFLECTIVE, PERIODIC, BY_EXTENT, BY_ENCLOSURE };
static const char *const keys[]={"X","Y","REFLECTIVE","PERIODIC","BY_EXTENT","BY_ENCLOSURE",NULL};

int pex_fieldsolver_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"FIELDSOLVER")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3) {
        if (equals(third,"BOUNDARY")) return BOUNDARY;
        if (equals(third,"ENVIRONMENT")) return ENVIRONMENT;
    }
    if (svrf_count(words)==4 && equals(third,"ENDCAP") &&
        equals(svrf_text(svrf_at(words,3)),"SPACING")) return SPACING;
    return 0;
}

static int fence(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_AT || tag==T_PP || at(p,i,"}") || field_definition(p,i)) return 1;
    Parser v=*p;
    v.i=i;
    return next_layer_infix(&v) || (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
                                    field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    Parser v;
    statement_lookahead(p,&v);
    if (at(&v,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit("A fieldsolver directive"));
    }
    size_t end=i;
    while (!fence(&v,end)) {
        if (v.t[end].tag==T_NL) {
            end=nonl(&v,end);
            if (end>=v.limit || (!measure_key(&v,end,keys) && v.t[end].tag!=T_NUM &&
                v.t[end].tag!=T_STR && !at(&v,end,"+") && !at(&v,end,"-"))) break;
        } else end++;
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek(Parser *p,Parser *v) {
    size_t i=field_peek(p,v);
    /* A dangling qualifier must not take a name from the next statement. */
    if (i<v->limit && v->t[i].tag==T_ID) {
        for (size_t j=i+1;at(v,j,":") || at(v,j,"::");j+=2)
            if (!part(v,j+1)) bad_field(p,j,lit("Expected a qualified name in PEX FIELDSOLVER"));
    }
    return i;
}

static V *choice(Parser *p,int first,int last,const char *label) {
    Parser v;
    size_t i=peek(p,&v);
    int k=measure_key(&v,i,keys);
    if (k<first || k>last || next_layer_infix(p)) {
        Str msg=join(p->d,lit("Expected "),lit(label));
        bad_field(p,i,join(p->d,msg,lit(" in PEX FIELDSOLVER BOUNDARY")));
    }
    claim_token(p,&v,i);
    p->i=i+1;
    return measure_option(p,keys[k-1],list(p->d),i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || fence(p,i);
}

static V *number_field(Parser *p,const char *command,const char *label,int coordinate) {
    static const char *const none[]={NULL};
    Parser v;
    size_t i=peek(p,&v);
    /* A sign between two coordinates starts the second field. */
    int missing;
    if (coordinate) {
        size_t j=i;
        while (at(&v,j,"+") || at(&v,j,"-") || at(&v,j,"!") || at(&v,j,"~")) j=nonl(&v,j+1);
        missing=reserved(&v,j) || measure_key(&v,j,keys) || measure_atom_end(&v,j)==SIZE_MAX;
    } else missing=measure_scalar_end(&v,i,reserved)==SIZE_MAX;
    if (missing) {
        Str msg=join(p->d,lit(command),lit(" requires "));
        bad_field(p,i,join(p->d,msg,lit(label)));
    }
    return measure_arg(p,coordinate ? keys : none,SCALAR,coordinate ? 50 : 35,
                       MEASURE_NUMERIC,command,label);
}

static void boundary(Parser *p,V *args) {
    add(p->d,args,choice(p,X_AXIS,Y_AXIS,"X or Y"));
    add(p->d,args,choice(p,REFLECTIVE,PERIODIC,"REFLECTIVE or PERIODIC"));
    Parser v;
    size_t i=peek(p,&v);
    int k=measure_key(&v,i,keys);
    if ((k==BY_EXTENT || k==BY_ENCLOSURE) && !next_layer_infix(p)) {
        claim_token(p,&v,i);
        p->i=i+1;
        V *fields=list(p->d);
        add(p->d,fields,number_field(p,keys[k-1],"a minimum",1));
        add(p->d,fields,number_field(p,keys[k-1],"a maximum",1));
        add(p->d,args,measure_option(p,keys[k-1],fields,i));
    }
}

static void environment(Parser *p,V *args) {
    Parser v;
    size_t i;
    for (;;) {
        i=peek(p,&v);
        if (i>=v.limit || v.t[i].tag!=T_STR || field_definition(&v,i) || next_layer_infix(p)) break;
        if (!closed_quoted_field(raw(&v,i))) bad_field(p,i,lit("Unterminated environment setting"));
        claim_token(p,&v,i);
        p->i=i+1;
        V *setting=node(p->d,N_StringLiteral,range(p,i,p->i));
        field(setting,"value",strv(p->d,spelling(p,i)));
        add(p->d,args,setting);
    }
    if (!svrf_count(args)) bad_field(p,i,lit("Expected a quoted environment setting"));
}

void parse_pex_fieldsolver(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    if (kind==BOUNDARY) boundary(p,args);
    else if (kind==SPACING) add(p->d,args,number_field(p,command,"a spacing value",0));
    else environment(p,args);
    Parser v;
    size_t i=peek(p,&v);
    if (!fence(&v,i)) bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static size_t blanks(Str s,size_t i) {
    while (i<s.size && (s.data[i]==' ' || s.data[i]=='\t')) i++;
    return i;
}

static int valid_setting(Str s) {
    size_t i=blanks(s,0);
    if (i==s.size || !alpha_((unsigned char)s.data[i])) return 0;
    while (i<s.size && (alpha_((unsigned char)s.data[i]) || digit_((unsigned char)s.data[i]))) i++;
    i=blanks(s,i);
    if (i==s.size || s.data[i]!='=') return 0;
    i=blanks(s,i+1);
    if (i==s.size) return 0;
    if (alpha_((unsigned char)s.data[i])) {
        while (i<s.size && (alpha_((unsigned char)s.data[i]) || digit_((unsigned char)s.data[i]) ||
                            s.data[i]=='.')) i++;
    } else {
        if (s.data[i]=='+' || s.data[i]=='-') i++;
        if (i==s.size || !digit_((unsigned char)s.data[i])) return 0;
        while (i<s.size && digit_((unsigned char)s.data[i])) i++;
    }
    return blanks(s,i)==s.size;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void check_coordinates(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    V *location=(V *)svrf_at(get(n,"arguments"),2);
    if (!location) return;
    V *pair=get(location,"arguments");
    V *lo=(V *)svrf_at(pair,0),*hi=(V *)svrf_at(pair,1);
    int literals=is_node(lo,N_NumberLiteral) && is_node(hi,N_NumberLiteral);
    if (literals && lookup) return;
    if (!literals && !lookup) return;
    double x,y;
    int known_lo=checked_scalar(d,lo,&x,lookup,ctx);
    int known_hi=checked_scalar(d,hi,&y,lookup,ctx);
    if (known_lo && known_hi && x>y && equals(svrf_text(get(location,"kind")),"BY_EXTENT"))
        invalid(d,hi,"Maximum extent is below the minimum");
}

void validate_pex_fieldsolver_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    int kind=pex_fieldsolver_head(n);
    if (kind==BOUNDARY) check_coordinates(d,n,lookup,ctx);
    if (kind==SPACING) {
        double width;
        checked_scalar(d,(V *)svrf_at(get(n,"arguments"),0),&width,lookup,ctx);
    }
}

void validate_pex_fieldsolver(Doc *d,V *n,int kind) {
    if (kind==BOUNDARY) check_coordinates(d,n,NULL,NULL);
    if (kind!=ENVIRONMENT) return;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *setting=svrf_at(args,i);
        if (!valid_setting(svrf_text(svrf_field(setting,"value"))))
            invalid(d,setting,"Expected an environment name assigned a name or integer");
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *axes[2];
} Arrays;

static int axis_index(Str axis) {
    return equals(axis,"X") ? 0 : equals(axis,"Y") ? 1 : -1;
}

static void collect_array(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive) || !pex_cell_array_head(n)) return;
    const V *axis=svrf_at(get(n,"arguments"),0);
    int index=axis_index(svrf_text(svrf_field(axis,"kind")));
    Arrays *a=ctx;
    if (index>=0) pp_remember(a->guards,&a->axes[index],region);
}

static void check_boundary(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_fieldsolver_head(n)!=BOUNDARY) return;
    const V *axis=svrf_at(get(n,"arguments"),0);
    int index=axis_index(svrf_text(svrf_field(axis,"kind")));
    Arrays *a=ctx;
    if (index<0) return;
    int level=pp_coverage(a->guards,a->axes[index],region);
    if (level)
        diagnostic(d,"semantic.directive.argument_shape",lit("BOUNDARY and CELL_ARRAY share an axis"),
                   (certain && level==2) || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(axis));
}

void check_pex_fieldsolver_boundaries(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Arrays a={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_array,&a);
    if (a.axes[0] || a.axes[1]) pp_visit_configuration(d,statements,guards,root,check_boundary,&a);
}
