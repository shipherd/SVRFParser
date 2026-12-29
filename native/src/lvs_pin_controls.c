#include "measurement_fields.h"
#include "pp_guards.h"

static const char *const no_keys[]={NULL};

int lvs_pin_controls_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    return svrf_count(keys)==4 && equals(svrf_text(svrf_at(keys,0)),"LVS") &&
        equals(svrf_text(svrf_at(keys,1)),"IGNORE") && equals(svrf_text(svrf_at(keys,2)),"DEVICE") &&
        equals(svrf_text(svrf_at(keys,3)),"PIN");
}

static void pin_error(Parser *p,Str message) {
    Parser view;
    size_t i=field_peek(p,&view),end=i;
    if (at(&view,i,"[")) {
        /* Keep name=value entries inside an unexpected pin map out of the deck. */
        size_t close=closing_bracket(&view,i);
        while (end<view.limit && end<=close) {
            Tag tag=view.t[end].tag;
            if (tag==T_PP || tag==T_AT || at(&view,end,"{") || at(&view,end,"}") ||
                (close>=view.limit && tag==T_NL)) break;
            end++;
        }
    } else if (!next_field_infix(&view,no_keys)) {
        while (end<view.limit && view.t[end].tag!=T_NL && view.t[end].tag!=T_PP &&
               view.t[end].tag!=T_AT && !at(&view,end,"{") && !at(&view,end,"}") &&
               !field_starts_statement(&view,end)) end++;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *pin_field(Parser *p,const char *expected,int subtype) {
    Parser view;
    size_t i=field_peek(p,&view);
    int quoted=i<view.limit && view.t[i].tag==T_STR;
    int available=i<view.limit && (quoted || view.t[i].tag==T_ID) && !field_definition(&view,i);
    if (available && !quoted) {
        const Word *word=view.t[i].word;
        int alias=expected && i==p->i && word && !raw_word_is(raw(&view,i),word->text);
        int enclosed=subtype && at(&view,nonl(&view,i+1),")");
        if (!alias && !enclosed && (field_starts_statement(&view,i) || next_field_infix(&view,no_keys)))
            available=0;
    }
    if (!available) {
        if (expected) pin_error(p,lit(expected));
        return NULL;
    }
    claim_token(p,&view,i);
    p->i=i+1;
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,p->i));
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : raw(p,i)));
    return name;
}

void parse_lvs_pin_controls(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    Doc *d=p->d;
    Parser view;
    size_t start=field_peek(p,&view);
    V *type=pin_field(p,"Expected a device component type",0),*model=NULL;
    if (field_take(p,"(")) {
        model=pin_field(p,"Expected a component subtype",1);
        if (!field_take(p,")")) pin_error(p,lit("Expected ')' after a component subtype"));
    }
    V *selector=node(d,N_DeviceSelector,range(p,start,p->i));
    field(selector,"component_type",type);
    field(selector,"component_subtype",model);
    V *args=get(n,"arguments"),*pin;
    add(d,args,selector);
    add(d,args,pin_field(p,"Expected a device pin name",0));
    while ((pin=pin_field(p,NULL,0))) add(d,args,pin);
    size_t i=field_peek(p,&view);
    if (at(&view,i,"(") || at(&view,i,")") || at(&view,i,"[") || at(&view,i,"]") ||
        at(&view,i,",") || has(&view,i,F_COMPARISON_SYMBOLS))
        pin_error(p,join(d,lit("Unexpected option in "),lit(command)));
    measure_no_extra_field(p,command);
}

static void check_name(Doc *d,const V *name) {
    if (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty device or pin name"),
                   SVRF_ERROR,svrf_value_span(name));
}

void validate_lvs_pin_controls(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments"),*selector=svrf_at(args,0);
    check_name(d,svrf_field(selector,"component_type"));
    check_name(d,svrf_field(selector,"component_subtype"));
    for (size_t i=1;i<svrf_count(args);i++) check_name(d,svrf_at(args,i));
}

/* Closed YES/NO commands share the guard index, not their occurrence sets. */
typedef struct { PPIndex *guards; PPPath *swaps,*ports; } PinPolicies;

static void check_policy(Doc *d,V *n,PPRegion *region,int certain,void *context) {
    if (!certain || !is_node(n,N_Directive)) return;
    const V *keys=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(keys,0)),"LVS")) return;
    PinPolicies *policies=context;
    PPPath **seen;
    const char *code,*message;
    if (svrf_count(keys)==5 && equals(svrf_text(svrf_at(keys,1)),"BUILTIN") &&
        equals(svrf_text(svrf_at(keys,2)),"DEVICE") && equals(svrf_text(svrf_at(keys,3)),"PIN") &&
        equals(svrf_text(svrf_at(keys,4)),"SWAP")) {
        seen=&policies->swaps;
        code="semantic.lvs_pin_controls.duplicate_swap";
        message="LVS BUILTIN DEVICE PIN SWAP may be specified only once";
    } else if (svrf_count(keys)==4 && equals(svrf_text(svrf_at(keys,1)),"PREFER") &&
               equals(svrf_text(svrf_at(keys,2)),"PORT") && equals(svrf_text(svrf_at(keys,3)),"NETS")) {
        seen=&policies->ports;
        code="semantic.lvs_prefer.duplicate_port_nets";
        message="LVS PREFER PORT NETS may be specified only once";
    } else return;
    int level=pp_coverage(policies->guards,*seen,region);
    if (level) result_config_note(d,n,code,message,level==2);
    pp_remember(policies->guards,seen,region);
}

void check_lvs_pin_swaps(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    PinPolicies policies={guards,NULL,NULL};
    pp_visit_configuration(d,statements,guards,root,check_policy,&policies);
}
