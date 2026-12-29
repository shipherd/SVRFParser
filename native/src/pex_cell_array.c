#include "directive_scalars.h"
#include "typed_directives.h"

enum {
    X_AXIS=1, Y_AXIS, Z_AXIS, NEGATIVE_SIDE, POSITIVE_SIDE,
    REFLECTIVE, PERIODIC, GROUND, BY_EXTENT, BY_ENCLOSURE, OPEN_BOUNDARY
};
static const char *const keys[]={
    "X","Y","Z","NEGATIVE","POSITIVE","REFLECTIVE","PERIODIC","GROUND",
    "BY_EXTENT","BY_ENCLOSURE","OPEN_BOUNDARY",NULL
};

int pex_cell_array_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"FIELDSOLVER") &&
           equals(svrf_text(svrf_at(words,2)),"CELL_ARRAY");
}

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,keys) || scalar_reserved(p,i);
}

static svrf_visit preserve_spelling(void *ctx,const V *node) {
    if (is_node(node,N_LayerRef)) {
        Span span=svrf_node_span(node);
        Str name=svrf_text(svrf_field(node,"name"));
        field((V *)node,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *paired_coordinate(Parser *p,size_t i,int k) {
    /* A sign between coordinates starts the second, but calls own their arguments. */
    size_t j=i;
    while (at(p,j,"+") || at(p,j,"-") || at(p,j,"!") || at(p,j,"~")) j=nonl(p,j+1);
    size_t end=reserved(p,j) ? SIZE_MAX : measure_atom_end(p,j);
    if (end<p->limit && p->t[j].tag==T_ID && at(p,end,"(") &&
        (p->t[end-1].b.byte==p->t[end].a.byte || (end==j+1 && has(p,j,F_FUNCTION_LIKE_NAMES))))
        end=measure_atom_end(p,end);
    if (end==SIZE_MAX) scalar_issue(p,i,join(p->d,lit(keys[k-1]),lit(" requires a coordinate")));
    for (j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            scalar_issue(p,i,join(p->d,lit(keys[k-1]),lit(" requires a coordinate")));
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,keys,SCALAR,50,MEASURE_NUMERIC,keys[k-1],"a coordinate");
    p->recovery_stop=previous;
    return value;
}

static V *coordinate(Parser *p,int k) {
    size_t i=scalar_peek(p);
    V *value=k==GROUND ? directive_scalar(p,i,keys[k-1],"a coordinate",reserved) : paired_coordinate(p,i,k);
    int quoted=0;
    for (size_t j=i+1;j<p->i;j++) {
        if (p->t[j].tag!=T_STR) continue;
        if (!closed_quoted_field(raw(p,j))) scalar_issue(p,j,lit("Unterminated name in CELL_ARRAY"));
        quoted=1;
    }
    if (quoted && k!=GROUND && svrf_walk(value,preserve_spelling,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static int option(Parser *p,V *args,int first,int last,const char *required) {
    size_t i=scalar_peek(p);
    int k=measure_key(p,i,keys);
    if (k<first || k>last || scalar_boundary(p,i,1)) {
        if (required) scalar_issue(p,i,lit(required));
        return 0;
    }
    p->i=i+1;
    V *values=list(p->d);
    int count=k==BY_EXTENT || k==BY_ENCLOSURE ? 2 : k==GROUND;
    for (int j=0;j<count;j++) add(p->d,values,coordinate(p,k));
    add(p->d,args,measure_option(p,keys[k-1],values,i));
    return k;
}

void parse_pex_cell_array(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    int axis=option(p,args,X_AXIS,Z_AXIS,"Expected X, Y or Z in CELL_ARRAY");
    int side=option(p,args,NEGATIVE_SIDE,POSITIVE_SIDE,axis==Z_AXIS ? "Expected a ground plane direction" : NULL);
    int opposite=side==POSITIVE_SIDE ? NEGATIVE_SIDE : POSITIVE_SIDE;
    for (int clause=0;clause<(side ? 2 : 1);clause++) {
        if (clause && !option(p,args,opposite,opposite,NULL)) break;
        int mode=option(p,args,axis==Z_AXIS ? GROUND : REFLECTIVE,side ? GROUND : PERIODIC,
                        "Expected a CELL_ARRAY boundary mode");
        if (mode!=GROUND) {
            option(p,args,BY_EXTENT,BY_ENCLOSURE,NULL);
            option(p,args,OPEN_BOUNDARY,OPEN_BOUNDARY,NULL);
        }
    }
    size_t i=scalar_peek(p);
    if (!scalar_boundary(p,i,0)) scalar_issue(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
    p->window=outer;
}

static void invalid(Doc *d,V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void coordinates(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    V *plane=NULL;
    double previous=0;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *option_node=(V *)svrf_at(args,i);
        V *values=get(option_node,"arguments");
        size_t count=svrf_count(values);
        if (!count) continue;
        V *a=(V *)svrf_at(values,0),*b=(V *)svrf_at(values,1);
        if (visit) {
            visit(ctx,a);
            if (b) visit(ctx,b);
        }
        Str key=svrf_text(get(option_node,"kind"));
        if (equals(key,"GROUND")) {
            double value;
            int literal=is_node(a,N_NumberLiteral);
            /* Reuse literals for mixed pairs without reporting their range twice. */
            if (!literal && !lookup) continue;
            if (literal && lookup) {
                if (!checked_scalar(d,a,&value,lookup,ctx)) continue;
            } else if (!checked_finite_scalar(d,a,&value,lookup,ctx)) continue;
            /* Without layout extents only the relative ordering is known. */
            if (plane && !(lookup && literal && is_node(plane,N_NumberLiteral))) {
                int positive=equals(svrf_text(svrf_field(svrf_at(args,i-1),"kind")),"POSITIVE");
                if (positive ? previous>=value : previous<=value)
                    invalid(d,a,"Ground planes must be strictly ordered");
            }
            plane=a;
            previous=value;
        } else {
            int literals=is_node(a,N_NumberLiteral) && is_node(b,N_NumberLiteral);
            if (literals != (lookup==NULL)) continue;
            double low,high;
            int known_low=checked_finite_scalar(d,a,&low,lookup,ctx);
            int known_high=checked_finite_scalar(d,b,&high,lookup,ctx);
            if (known_low && known_high && low>high && equals(key,"BY_EXTENT"))
                invalid(d,b,"Maximum extent is below the minimum");
        }
    }
}

void validate_pex_cell_array(Doc *d,V *n,int kind) {
    (void)kind;
    coordinates(d,n,NULL,NULL,NULL);
}

void validate_pex_cell_array_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    coordinates(d,n,lookup,visit,ctx);
}

typedef struct {
    PPIndex *guards;
    PPPath *axes[3];
} Settings;

static void check_axis(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_cell_array_head(n)) return;
    Settings *settings=ctx;
    V *axis=(V *)svrf_at(get(n,"arguments"),0);
    Str key=svrf_text(get(axis,"kind"));
    PPPath **owners=&settings->axes[equals(key,"X") ? 0 : equals(key,"Y") ? 1 : 2];
    int level=pp_coverage(settings->guards,*owners,region);
    if (level)
        result_config_note(d,axis,"semantic.directive.argument_shape","Repeated CELL_ARRAY axis",level==2);
    pp_remember(settings->guards,owners,region);
}

void check_pex_cell_array(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_axis,&settings);
}
