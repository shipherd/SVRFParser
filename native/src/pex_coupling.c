#include "directive_scalars.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { COUPLING=1, REFERENCE };
enum { ANALOG_KEY=1, DIGITAL_KEY, DISTANCE_KEY };
static const char *const coupling_keys[]={"ANALOG","DIGITAL","MAXDISTANCE",NULL};
static const char *const settings[]={
    "GRID_SIZE","ITERATION_LIMIT","REGRID_LIMIT","ITERATION_TOLERANCE",
    "REGRID_ABORT_FACTOR","REGRID_MULTIPLIER",NULL
};

int pex_coupling_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str second=svrf_text(svrf_at(words,1));
    if (svrf_count(words)==2 && equals(second,"3DREFERENCE")) return REFERENCE;
    if (svrf_count(words)==3 && equals(second,"3DIC") &&
        equals(svrf_text(svrf_at(words,2)),"COUPLING")) return COUPLING;
    return 0;
}

static size_t recovery_end(const Parser *p,size_t end) {
    /* Keep wrapped options with a malformed expression, including nested fields. */
    end=nonl(p,end);
    while (!scalar_boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        }
        end=nonl(p,end+1);
    }
    return end;
}

static V *tsv_layer(Parser *p,size_t i) {
    Tag t=p->t[i].tag;
    size_t end=name_end(p,i);
    size_t after=nonl(p,end);
    if ((t!=T_ID && t!=T_STR) || at(p,after,":") || at(p,after,"::"))
        scalar_issue(p,i,lit("Expected a TSV layer name"));
    if (t==T_ID) {
        size_t compact=compact_field_end(p,i,0);
        if (compact>end) end=compact;
    }
    if (end==i+1 && measure_key(p,i,coupling_keys))
        scalar_issue(p,i,lit("Expected a TSV layer name"));
    int quoted=t==T_STR && end==i+1;
    p->i=end;
    V *layer=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    field(layer,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : pack(p,i,end,0,0,0)));
    return layer;
}

static int reserved_value(const Parser *p,size_t i,const char *const keys[]) {
    /* A compact dollar name can itself spell a statement keyword. */
    if (at(p,i,"$") && i+1<p->limit && p->t[i+1].tag==T_ID && p->t[i].b.byte==p->t[i+1].a.byte)
        return field_definition(p,i+1);
    return measure_key(p,i,keys) || scalar_reserved(p,i);
}

static int coupling_reserved(const Parser *p,size_t i) {
    return reserved_value(p,i,coupling_keys);
}

static int reference_reserved(const Parser *p,size_t i) {
    return reserved_value(p,i,settings);
}

static V *option(Parser *p,size_t i,const char *const keys[],int k) {
    const char *key=keys[k-1];
    V *fields=list(p->d);
    p->i=i+1;
    if (keys!=coupling_keys || k!=ANALOG_KEY) {
        int (*reserved)(const Parser *,size_t)=keys==coupling_keys ? coupling_reserved : reference_reserved;
        size_t j=nonl(p,p->i),end=measure_scalar_end(p,j,reserved);
        /* The expression parser also continues across an operator-led line. */
        while (end<p->limit && p->t[end].tag==T_NL) {
            size_t op=nonl(p,end);
            if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
            end=measure_scalar_end(p,nonl(p,op+1),reserved);
        }
        if (end==SIZE_MAX)
            scalar_issue(p,j,join(p->d,lit(key),lit(" requires a numeric value")));
        size_t previous=p->recovery_stop;
        /* Reuse the same recovery boundary across successive option pairs. */
        if (p->window.claimed<=end) p->window.claimed=recovery_end(p,end);
        p->recovery_stop=p->window.claimed;
        add(p->d,fields,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value"));
        p->recovery_stop=previous;
    }
    return measure_option(p,key,fields,i);
}

void parse_pex_coupling(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (scalar_boundary(p,i,0)) return;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (kind==COUPLING) {
        add(p->d,args,tsv_layer(p,i));
        i=nonl(p,p->i);
        int k=measure_key(p,i,coupling_keys);
        if ((k!=ANALOG_KEY && k!=DIGITAL_KEY) || scalar_boundary(p,i,0))
            scalar_issue(p,i,lit("Expected ANALOG or DIGITAL"));
        add(p->d,args,option(p,i,coupling_keys,k));
        i=nonl(p,p->i);
        if (measure_key(p,i,coupling_keys)!=DISTANCE_KEY || scalar_boundary(p,i,0))
            scalar_issue(p,i,lit("Expected MAXDISTANCE"));
        add(p->d,args,option(p,i,coupling_keys,DISTANCE_KEY));
    } else {
        int k;
        while ((k=measure_key(p,i,settings)) && !scalar_boundary(p,i,0)) {
            add(p->d,args,option(p,i,settings,k));
            i=nonl(p,p->i);
        }
    }
    i=nonl(p,p->i);
    if (!scalar_boundary(p,i,0)) scalar_issue(p,i,join(p->d,lit("Unexpected option in "),lit(command)));
    p->window=outer;
}

static void invalid(Doc *d,V *value,Str message) {
    diagnostic(d,"semantic.directive.invalid_value",message,SVRF_ERROR,svrf_value_span(value));
}

/* After rounding, the first nonzero digit must still be at or before units
   for a multiplier, and the last nonzero digit for an integer count. */
static int multiplier_in_range(V *value) {
    while (is_node(value,N_UnaryOp)) {
        Str op=svrf_text(get(value,"op"));
        if (!equals(op,"+") && !equals(op,"-")) return 1;
        value=get(value,"operand");
    }
    if (!is_node(value,N_NumberLiteral)) return 1;
    Str raw=svrf_text(get(value,"value"));
    size_t i=0,digits=0,units=0,required=0,exponent=0;
    int point=0;
    for (;i<raw.size && raw.data[i]!='e' && raw.data[i]!='E';i++) {
        char c=raw.data[i];
        if (c=='.') { point=1; continue; }
        if (c=='-' || c=='+') continue;
        digits++;
        if (!point) units++;
        if (c!='0' && !required) required=digits;
    }
    if (i==raw.size) return required<=units;
    i++;
    int negative=i<raw.size && raw.data[i]=='-';
    if (negative || (i<raw.size && raw.data[i]=='+')) i++;
    for (;i<raw.size;i++) {
        size_t digit=(size_t)(raw.data[i]-'0');
        if (exponent>(SIZE_MAX-digit)/10) return !negative;
        exponent=10*exponent+digit;
    }
    if (negative) return units>=required && units-required>=exponent;
    return units>=required || exponent>=required-units;
}

static void check_value(Doc *d,Str key,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (!checked_finite_scalar(d,value,&x,lookup,ctx) || equals(key,"DIGITAL")) return;
    if (equals(key,"GRID_SIZE") || equals(key,"ITERATION_LIMIT") || equals(key,"REGRID_LIMIT")) {
        if (!is_integer(x) || (x==0 && !equals(key,"REGRID_LIMIT")) ||
            !integral_operand(d,value,lookup,ctx))
            invalid(d,value,join(d,lit("Invalid integer count for "),key));
    } else if (equals(key,"REGRID_MULTIPLIER")) {
        if (x<1 || (x==1 && !multiplier_in_range(value)))
            invalid(d,value,lit("REGRID_MULTIPLIER must be at least one"));
    } else if (x<=0) invalid(d,value,join(d,lit("Expected a positive value for "),key));
}

void validate_pex_coupling_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        if (!is_node(opt,N_GeometryOption)) continue;
        V *value=(V *)svrf_at(svrf_field(opt,"arguments"),0);
        if (value && !is_node(value,N_NumberLiteral))
            check_value(d,svrf_text(svrf_field(opt,"kind")),value,lookup,ctx);
    }
}

void validate_pex_coupling(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        const char *cmd=kind==COUPLING ? "PEX 3DIC COUPLING" : "PEX 3DREFERENCE";
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Expected arguments for "),lit(cmd)),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (kind==COUPLING) {
        V *layer=(V *)svrf_at(args,0);
        if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size)
            invalid(d,layer,lit("Expected a nonempty TSV layer name"));
    }
    unsigned seen=0;
    for (size_t i=kind==COUPLING ? 1 : 0;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        Str key=svrf_text(svrf_field(opt,"kind"));
        if (kind==REFERENCE) {
            unsigned k=0;
            while (settings[k] && !equals(key,settings[k])) k++;
            if (seen & (1u<<k))
                diagnostic(d,"semantic.directive.argument_shape",lit("Repeated 3DREFERENCE option"),
                           SVRF_ERROR,svrf_value_span(opt));
            seen|=1u<<k;
        }
        V *value=(V *)svrf_at(svrf_field(opt,"arguments"),0);
        if (is_node(value,N_NumberLiteral)) check_value(d,key,value,NULL,NULL);
    }
}

typedef struct Request {
    struct Request *next;
    V *node;
    PPRegion *region;
    int certain;
} Request;
typedef struct {
    PPIndex *guards;
    PPPath *references,*models,*subnodes,*outputs,*supported;
    Request *requests;
} Configuration;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    V *args=get(n,"arguments");
    if (!svrf_count(args)) return;
    Configuration *c=ctx;
    int kind=pex_coupling_head(n);
    if (kind==REFERENCE && certain) {
        int level=pp_coverage(c->guards,c->references,region);
        if (level) result_config_note(d,n,"semantic.pex.duplicate_3dreference","Repeated PEX 3DREFERENCE",level==2);
        pp_remember(c->guards,&c->references,region);
    } else if (kind==COUPLING) {
        Request *r=alloc_mem(d,sizeof(*r));
        *r=(Request){c->requests,n,region,certain};
        c->requests=r;
    } else if (pex_netlist_head(n)) {
        if (svrf_count(get(n,"keywords"))==3) {
            pp_remember(c->guards,&c->models,region);
            for (size_t i=1;i<svrf_count(args);i++)
                if (equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),"SUBNODE"))
                    pp_remember(c->guards,&c->subnodes,region);
        } else if (certain) {
            size_t i=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
            Str format=svrf_text(svrf_field(svrf_at(args,i),"kind"));
            pp_remember(c->guards,&c->outputs,region);
            if (equals(format,"DSPF") || equals(format,"SPEF") || equals(format,"HSPICE"))
                pp_remember(c->guards,&c->supported,region);
        }
    }
}

void check_pex_coupling(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={0};
    c.guards=guards;
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    /* A model can follow the request; SUBNODE is needed only for netlisting. */
    for (Request *r=c.requests;r;r=r->next) {
        int level=pp_coverage(guards,c.models,r->region),conflict;
        if (!level)
            result_config_note(d,r->node,"semantic.pex.coupling_companion",
                               "PEX 3DIC COUPLING requires PEX NETLIST 3DIC",r->certain);
        else if (level==1)
            result_config_note(d,r->node,"semantic.pex.conditional_companion","The 3DIC model is conditional",0);
        else if ((conflict=pp_coverage_excluding(guards,c.outputs,c.supported,r->region)))
            result_config_note(d,r->node,"semantic.pex.coupling_format",
                               "TSV coupling requires DSPF, SPEF or HSPICE output",r->certain && conflict==2);
        else if ((conflict=pp_coverage_excluding(guards,c.supported,c.subnodes,r->region)))
            result_config_note(d,r->node,"semantic.pex.coupling_subnode",
                               "TSV coupling output requires a SUBNODE",r->certain && conflict==2);
    }
}
