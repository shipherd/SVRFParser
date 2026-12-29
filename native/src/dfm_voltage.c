#include "pp_guards.h"
#include "conditional_fields.h"
#include "directive_scalars.h"

enum { DV_CHECK=1, DV_INTERACT=2, DV_OVERRIDE=4, DV_ANALYZE=8 };
typedef enum { VP_PARAMS,VP_SOURCE,VP_PROPERTIES,VP_OVERRIDE,VP_LAYER,VP_SHIELD,VP_FILE,VP_MAXIMUM,
               VP_FLAG,VP_SCALAR,VP_BOUNDS } Shape;
typedef struct { const char *key; int mask; Shape shape; const char *words[6]; } Option;
static const Option options[]={
#include "voltage_options.inc"
};
int voltage_variant(Str op) {
    if (op.size<6 || !equals(sub(op,0,6),"DFM DV")) return 0;
    return equals(op,"DFM DV") ? DV_CHECK : equals(op,"DFM DV INTERACT") ? DV_INTERACT :
           equals(op,"DFM DV OVERRIDE") ? DV_OVERRIDE : equals(op,"DFM DV ANALYZE") ? DV_ANALYZE : 0;
}
int take_voltage_head(Parser *p,size_t start,Str *op) {
    Parser view; operation_lookahead(p,&view);
    size_t dv=nonl(&view,start+1);
    if (dv>=view.limit || view.t[dv].tag!=T_ID || !at(&view,dv,"DV") || field_definition(&view,dv)) return 0;
    size_t i=nonl(&view,dv+1),last=dv;
    *op=lit("DFM DV");
    if (i<view.limit && view.t[i].tag==T_ID && !field_definition(&view,i) && !at(&view,i+1,":") && !at(&view,i+1,"::")) {
        if (at(&view,i,"ANALYZE")) *op=lit("DFM DV ANALYZE");
        else if (at(&view,i,"INTERACT")) *op=lit("DFM DV INTERACT");
        else if (at(&view,i,"OVERRIDE")) *op=lit("DFM DV OVERRIDE");
        if (op->size>6) last=i;
    }
    claim_token(p,&view,last); p->i=last+1; return voltage_variant(*op);
}
static const Option *head(const Parser *p,size_t i,size_t *end) {
    if (i>=p->limit || p->t[i].tag!=T_ID) return NULL;
    for (size_t k=0;k<sizeof options/sizeof *options;k++) {
        const Option *opt=options+k;
        size_t j=i,w=0;
        while (j<p->limit && p->t[j].tag==T_ID && at(p,j,opt->words[w])) {
            if (!opt->words[++w]) {
                if (at(p,j+1,":") || at(p,j+1,"::") || field_definition(p,j)) break;
                if (end) *end=j+1;
                return opt;
            }
            j=nonl(p,j+1);
        }
    }
    return NULL;
}
static int stop_macro(const Parser *p,size_t i) { return head(p,i,NULL)!=NULL; }
static size_t peek(Parser *p,Parser *view) { operation_lookahead(p,view); return nonl(view,p->i); }
static void required(Parser *p,Str op,const char *label,size_t i) {
    field_fail(p,join(p->d,join(p->d,op,lit(" requires ")),lit(label)),i);
}
static V *argument(Parser *p,Str op,Context role,const char *label) {
    Parser view;
    size_t i=peek(p,&view);
    int named=i<view.limit && view.t[i].tag==T_ID,qualified=named && (at(&view,i+1,":") || at(&view,i+1,"::"));
    int macro=named && role==LAYER && (at(&view,i,"CMACRO") || at(&view,i,"FMACRO"));
    if (!(part(&view,i) || at(&view,i,"(") || at(&view,i,"$") || (role==SCALAR && (at(&view,i,"+") || at(&view,i,"-")))) ||
        head(&view,i,NULL) || field_definition(&view,i) || (named && !qualified && !macro && field_starts_statement(&view,i))) {
        if (label) required(p,op,label,i);
        return NULL;
    }
    claim_token(p,&view,i); p->i=i;
    if (macro) {
        V *v=macro_invocation_until(p,1,stop_macro);
        ((Node *)v)->span=range(p,i,p->i); return v;
    }
    return expr(p,role==LAYER ? 50 : 35,role);
}
static int count_boundary(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           (head(p,i,NULL) || field_starts_statement(p,i));
}
static V *maximum(Parser *p,Str op) {
    Parser view;
    size_t i=peek(p,&view),end=measure_scalar_end(&view,i,count_boundary);
    while (end<view.limit && view.t[end].tag==T_NL) {
        size_t next=nonl(&view,end);
        if (!has(&view,next,F_ARITHMETIC_BP) || at(&view,next,"&&") || at(&view,next,"||")) break;
        end=measure_scalar_end(&view,nonl(&view,next+1),count_boundary);
    }
    if (end==SIZE_MAX || at(&view,i,"!") || at(&view,i,"~")) {
        p->limit=view.limit;
        scalar_issue(p,i,join(p->d,op,lit(" requires an option value")));
    }
    claim_token(p,&view,end-1); p->i=i;
    size_t previous=p->recovery_stop;
    p->recovery_stop=end;
    V *value=expr(p,35,SCALAR);
    p->recovery_stop=previous;
    return value;
}
static V *literal(Parser *p,Str op,int path) {
    Parser view;
    size_t i=peek(p,&view);
    V *v=NULL;
    if (i<view.limit && (path || view.t[i].tag==T_ID || view.t[i].tag==T_STR) && !head(&view,i,NULL)) {
        if (i>=p->limit && i==p->i) claim_token(p,&view,i);
        v=field_literal(p,NULL,path);
    }
    if (!v) {
        if (!path) required(p,op,"a property name",i);
        return NULL;
    }
    V *n=node(p->d,N_StringLiteral,range(p,i,p->i));
    field(n,"value",strv(p->d,svrf_text(v))); return n;
}
static void bounds(Parser *p,Str op,V *out) {
    for (;;) {
        Parser view; size_t i=peek(p,&view);
        if (!has(&view,i,F_COMPARISON_SYMBOLS)) return;
        claim_token(p,&view,i); p->i=i+1;
        V *v=argument(p,op,SCALAR,"a constraint value"),*n=node(p->d,N_Constraint,range(p,i,p->i));
        field(n,"op",strv(p->d,spelling(p,i))); field(n,"value",v); add(p->d,out,n);
    }
}
static V *layer(Parser *p,Str op,int variant,size_t priority,const char *label) {
    Parser view;
    size_t a=peek(p,&view),end;
    V *v=argument(p,op,LAYER,label);
    if (!v) return NULL;
    size_t i=peek(p,&view);
    const Option *opt=head(&view,i,&end);
    int source=(variant & (DV_CHECK|DV_INTERACT)) && opt && (opt->shape==VP_SOURCE || opt->shape==VP_PROPERTIES);
    if (!source && priority==SIZE_MAX) return v;
    V *props=list(p->d),*n;
    if (source) {
        claim_token(p,&view,end-1); p->i=end;
        if (opt->shape==VP_PROPERTIES) {
            add(p->d,props,literal(p,op,0)); add(p->d,props,literal(p,op,0));
        }
    }
    n=node(p->d,N_VoltageLayer,range(p,priority==SIZE_MAX ? a : priority,p->i)); field(n,"layer",v);
    field(n,"mode",source ? strv(p->d,lit(opt->key)) : NULL);
    field(n,"properties",props); field(n,"lower_priority",boolv(priority!=SIZE_MAX)); return n;
}
static V *parameters(Parser *p,Str op,int variant,size_t i) {
    V *n=node(p->d,N_VoltageParameters,range(p,i,p->i));
    field(n,"net_layer",argument(p,op,LAYER,"a DVPARAMS net layer"));
    field(n,"min_property",literal(p,op,0)); field(n,"min_default",argument(p,op,SCALAR,"a default minimum voltage"));
    field(n,"max_property",literal(p,op,0)); field(n,"max_default",argument(p,op,SCALAR,"a default maximum voltage"));
    field(n,"sync_property",literal(p,op,0));
    V *cs=array_field(p->d,n,"constraints");
    if (variant!=DV_OVERRIDE) bounds(p,op,cs);
    ((Node *)n)->span=range(p,i,p->i); return n;
}
static V *option(Parser *p,const Parser *view,Str op,int variant,size_t i,const Option *opt,size_t end) {
    if (!(opt->mask & variant) || opt->shape==VP_SOURCE || opt->shape==VP_PROPERTIES) return NULL;
    claim_token(p,view,end-1); p->i=end;
    if (p->window.claimed<end) p->window.claimed=end;
    if (opt->shape==VP_PARAMS) return parameters(p,op,variant,i);
    V *a=list(p->d);
    if (opt->shape==VP_FILE) {
        V *f=literal(p,op,1); if (f) add(p->d,a,f);
    } else if (opt->shape==VP_MAXIMUM && variant!=DV_ANALYZE) {
        add(p->d,a,maximum(p,op));
    } else if (opt->shape==VP_LAYER || (opt->shape==VP_OVERRIDE && variant!=DV_ANALYZE) ||
               opt->shape==VP_MAXIMUM || opt->shape==VP_SCALAR) {
        int scalar=opt->shape==VP_MAXIMUM || opt->shape==VP_SCALAR;
        add(p->d,a,argument(p,op,scalar ? SCALAR : LAYER,scalar ? "an option value" : "an option layer"));
    } else if (opt->shape==VP_SHIELD) add(p->d,a,layer(p,op,variant,SIZE_MAX,"a shield layer"));
    else if (opt->shape==VP_BOUNDS) bounds(p,op,a);
    V *item=node(p->d,N_VoltageOption,range(p,i,p->i));
    field(item,"kind",strv(p->d,lit(opt->key))); field(item,"arguments",a);
    return item;
}
typedef struct { Str op; int variant; } VoltageGrammar;
static V *voltage_field(Parser *p,size_t i,void *context) {
    VoltageGrammar *g=context; size_t end;
    const Option *opt=head(p,i,&end);
    return opt ? option(p,p,g->op,g->variant,i,opt,end) : NULL;
}
void parse_voltage(Parser *p,V *n,int variant) {
    Doc *d=p->d;
    Str op=svrf_text(get(n,"op"));
    V *args=get(n,"operands"),*cs=get(n,"constraints"),*ms=get(n,"modifiers");
    for (;;) {
        Parser view; size_t i=choice_peek(p,&view),end;
        const Option *opt=head(&view,i,&end);
        if (condition_open(&view,i)) {
            VoltageGrammar grammar={op,variant};
            V *m=field_choice(p,&view,i,voltage_field,&grammar,NULL);
            if (!m) break;
            add(d,ms,m);
        } else if (opt) {
            V *m=option(p,&view,op,variant,i,opt,end);
            if (!m) break;
            add(d,ms,m);
        } else if (variant==DV_OVERRIDE && at(&view,i,">") && !svrf_count(ms)) {
            claim_token(p,&view,i); p->i=i+1;
            if (!svrf_count(args)) required(p,op,"a layer before a priority separator",i);
            add(d,args,layer(p,op,variant,i,"a layer after a priority separator"));
        } else if (variant==DV_CHECK && has(&view,i,F_COMPARISON_SYMBOLS)) bounds(p,op,cs);
        else if (!svrf_count(cs) && !svrf_count(ms)) {
            V *v=layer(p,op,variant,SIZE_MAX,NULL);
            if (!v) break;
            add(d,args,v);
        } else break;
    }
}

Context voltage_option_role(Str key) {
    if (equals(key,"RDB")) return MODIFIER;
    if (equals(key,"SELECTED") || equals(key,"INVALID") || equals(key,"OVERRIDE") ||
        (key.size>=16 && equals(sub(key,0,16),"EXCLUDE SHIELDED"))) return LAYER;
    return SCALAR;
}
static void issue(Doc *d,V *v,const char *code,const char *msg) {
    diagnostic(d,code,lit(msg),SVRF_ERROR,svrf_value_span(v));
}
typedef struct { OutputNumber number; void *ctx; PPRegion *region; } VoltageVariables;
static int voltage_scalar(void *ctx,V *ref,double *x) {
    VoltageVariables *vars=ctx;
    return vars->number(vars->ctx,vars->region,ref,x);
}
static void validate_maximum(Doc *d,V *value,VoltageVariables *vars) {
    double x;
    if (checked_finite_named_scalar(d,value,&x,voltage_scalar,vars) &&
        (x<=0 || !is_integer(x) || !integral_named_operand(d,value,voltage_scalar,vars)))
        issue(d,value,"semantic.dv.maximum","MAXIMUM requires a positive integer or ALL");
}
static Str layer_name(Doc *d,const V *v) {
    if (is_node(v,N_VoltageLayer)) v=svrf_field(v,"layer");
    if (!is_node(v,N_LayerRef) && !is_node(v,N_StringLiteral)) return (Str){0};
    Str name=svrf_text(svrf_field(v,is_node(v,N_LayerRef) ? "name" : "value"));
    for (size_t j=0;j<name.size;j++) if (strchr("$*?",name.data[j])) return (Str){0};
    return upper(d,name);
}
void validate_voltage(Doc *d,V *n,int variant,PPIndex *index,PPRegion *query,OutputNumber number,void *ctx) {
    V *args=get(n,"operands"),*cs=get(n,"constraints"),*ms=get(n,"modifiers");
    size_t count=svrf_count(args),min=variant==DV_INTERACT ? 2u : 1u,max=variant==DV_INTERACT ? 3u : 2u;
    int source=0;
    PPPath *supplied=NULL,*reports=NULL,*modes=NULL,*selections=NULL;
    if (!query) return;
    if (count<min && variant!=DV_CHECK) issue(d,n,"semantic.drc.missing_operand","Too few input layers");
    else if ((variant & (DV_CHECK|DV_INTERACT)) && count>max)
        issue(d,(V *)svrf_at(args,max),"semantic.dv.layer_count","Too many input layers");
    for (size_t j=0;j<count;j++) {
        const V *v=svrf_at(args,j);
        source|=is_node(v,N_VoltageLayer) && svrf_text(svrf_field(v,"mode")).size>0;
    }
    if (variant==DV_INTERACT && is_node(svrf_at(args,0),N_VoltageLayer))
        issue(d,(V *)svrf_at(args,0),"semantic.dv.source","The interaction marker cannot select a voltage source");
    if (variant==DV_CHECK) {
        if (!svrf_count(cs)) issue(d,n,"semantic.dv.distance","A separation bound is required");
        for (size_t j=0;j<svrf_count(cs);j++) {
            V *c=(V *)svrf_at(cs,j); Str cmp=svrf_text(get(c,"op")); double x;
            if (!(equals(cmp,"<") || equals(cmp,"<=")) || (known_scalar(d,get(c,"value"),&x) && x<0))
                issue(d,c,"semantic.dv.distance","Expected a nonnegative upper separation bound");
        }
    }
    PPFieldFrame root={NULL,ms,0,query},*stack=&root;
    V *m; PPRegion *region;
    while ((m=pp_next_field(index,&stack,&region))!=NULL) {
        if (is_node(m,N_VoltageParameters)) {
            V *bs=get(m,"constraints"); size_t nb=svrf_count(bs); int lo=0,hi=0,eq=0;
            pp_remember(index,&supplied,region);
            if (variant==DV_OVERRIDE) continue;
            for (size_t k=0;k<nb;k++) {
                Str cmp=svrf_text(svrf_field(svrf_at(bs,k),"op"));
                lo|=equals(cmp,">") || equals(cmp,">="); hi|=equals(cmp,"<") || equals(cmp,"<="); eq|=equals(cmp,"==");
            }
            if (!(nb==1 && (lo||eq)) && !(nb==2 && lo && hi))
                issue(d,nb ? (V *)svrf_at(bs,0) : m,"semantic.dv.voltage","Expected a lower bound, equality or voltage range");
            continue;
        }
        Str key=svrf_text(get(m,"kind"));
        V *v=(V *)svrf_at(get(m,"arguments"),0);
        if (equals(key,"RDB") && svrf_text(get(v,"value")).size) pp_remember(index,&reports,region);
        if (variant==DV_ANALYZE && (equals(key,"OVERRIDE") || equals(key,"LOCALIZE") || equals(key,"DVLAYER"))) {
            if (pp_reachable(modes,region)) issue(d,m,"semantic.dv.mode","Specify one analysis mode");
            pp_remember(index,&modes,region);
        } else if (source && (equals(key,"CONNECTED") || equals(key,"NOT CONNECTED") || equals(key,"OVERRIDE")))
            issue(d,m,"semantic.dv.source","Explicit input voltage sources exclude OVERRIDE and connectivity filters");
        if ((equals(key,"INSIDE ALSO") || equals(key,"MEASURE ALL")) && count!=2)
            issue(d,m,"semantic.dv.two_layers","This option requires two inputs");
        if (is_node(v,N_VoltageLayer) && voltage_option_role(key)==LAYER) {
            Str shield=layer_name(d,v);
            for (size_t k=0;shield.size && k<count;k++)
                if (equal(shield,layer_name(d,svrf_at(args,k)))) {
                    issue(d,v,"semantic.dv.shield_source","A shield that is also an input cannot override its voltage source"); break;
                }
        }
        if (equals(key,"MAXIMUM") && variant!=DV_ANALYZE) {
            VoltageVariables vars={number,ctx,region};
            validate_maximum(d,v,&vars);
        }
        if (variant==DV_OVERRIDE && (equals(key,"SELECTED") || equals(key,"INVALID"))) {
            if (pp_reachable(selections,region)) issue(d,m,"semantic.dv.mode","Specify one override output selection");
            pp_remember(index,&selections,region);
        }
    }
    if (variant!=DV_OVERRIDE) {
        int report=variant==DV_ANALYZE;
        PPPath *paths=report ? reports : supplied;
        int level=paths && paths->region==query ? 2 : pp_coverage(index,paths,query);
        if (!level) issue(d,n,report ? "semantic.drc.missing_modifier" : "semantic.dv.parameters",
                           report ? "DFM DV ANALYZE requires RDB and a filename" : "DVPARAMS is required");
        else if (level==1) diagnostic(d,report ? "semantic.dv.conditional_report" : "semantic.dv.conditional_parameters",
                        lit(report ? "RDB and a filename is present on only some branches" : "DVPARAMS is present on only some branches"),
                        d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(n));
    }
}
