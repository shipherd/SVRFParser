#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const keys[]={"AG","RC","RE","RG","SOURCE","LAYOUT","DEVICES",NULL};
static const char *const families[]={"M","R","C","D"};
enum { END_FIELD=-1, OPERAND, K_AG, K_RC, K_RE, K_RG, K_SOURCE, K_LAYOUT, K_DEVICES };

int pex_filter_unused_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=5) return 0;
    Str last=svrf_text(svrf_at(words,4));
    return equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"NETLIST") &&
           equals(svrf_text(svrf_at(words,2)),"FILTER") &&
           equals(svrf_text(svrf_at(words,3)),"UNUSED") &&
           (equals(last,"OPTION") || equals(last,"OPTIONS"));
}

static int field_at(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}") || field_definition(p,i)) return END_FIELD;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return END_FIELD;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        if (end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
            !at(p,end+1,"::") && !field_definition(p,end)) return END_FIELD;
    }
    if (p->t[i].tag==T_ID) {
        size_t next=nonl(p,i+1);
        if (at(p,next,":") || at(p,next,"::")) return OPERAND;
        int key=measure_key(p,i,keys);
        /* SOURCE PATH and LAYOUT PRIMARY are independent commands. */
        if ((key==K_SOURCE || key==K_LAYOUT) && manual_at(p,i,&next)) return END_FIELD;
        if (key) return key;
        if (field_starts_statement(p,i)) return END_FIELD;
    }
    return OPERAND;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (field_at(p,end)!=END_FIELD) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static size_t selector_start(Parser *p) {
    size_t i=nonl(p,p->i),end=name_end(p,i);
    /* A dangling qualifier cannot claim the next row's command or assignment. */
    for (size_t sep=i+1;sep<end;sep++) {
        if ((at(p,sep,":") || at(p,sep,"::")) && p->t[sep+1].tag==T_NL &&
            field_at(p,nonl(p,sep+1))==END_FIELD && !at(p,nonl(p,end),")"))
            issue(p,sep,"Expected a qualified name");
    }
    return i;
}

static V *selector_name(Parser *p,size_t i,int model) {
    size_t end=name_end(p,i),next=nonl(p,end);
    if (at(p,next,":") || at(p,next,"::")) issue(p,i,"Expected a qualified name");
    if (!part(p,i) || (end==i+1 && p->t[i].tag==T_NUM) || field_definition(p,i) ||
        (model && !at(p,next,")") && field_at(p,i)==END_FIELD))
        issue(p,i,model ? "Expected a component subtype" : "Expected a device component type");
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

static V *devices(Parser *p,size_t start) {
    V *selectors=list(p->d);
    p->i=start+1;
    size_t i;
    while (field_at(p,i=selector_start(p))==OPERAND) {
        V *component=selector_name(p,i,0),*model=NULL;
        size_t j=nonl(p,p->i);
        if (at(p,j,"(") && field_at(p,j)!=END_FIELD) {
            p->i=j+1;
            model=selector_name(p,selector_start(p),1);
            if (!field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after a component subtype");
        }
        V *selector=node(p->d,N_DeviceSelector,range(p,i,p->i));
        field(selector,"component_type",component);
        field(selector,"component_subtype",model);
        add(p->d,selectors,selector);
    }
    if (!svrf_count(selectors)) issue(p,i,"Expected a device after DEVICES");
    return measure_option(p,"DEVICES",selectors,start);
}

void parse_pex_filter_unused(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int key=field_at(p,i);
    while (key>=K_AG && key<=K_RG) {
        p->i=i+1;
        add(p->d,args,measure_option(p,keys[key-1],list(p->d),i));
        key=field_at(p,i=nonl(p,p->i));
    }
    if (!svrf_count(args) && key!=END_FIELD) issue(p,i,"Expected a PEX unused-device filter option");
    for (int side=K_SOURCE;side<=K_LAYOUT;side++) {
        if (key!=side) continue;
        p->i=i+1;
        add(p->d,args,measure_option(p,keys[key-1],list(p->d),i));
        key=field_at(p,i=nonl(p,p->i));
    }
    if (key==K_DEVICES) {
        add(p->d,args,devices(p,i));
        key=field_at(p,i=nonl(p,p->i));
    }
    if (key!=END_FIELD) issue(p,i,"Unexpected field in PEX unused-device filter");
}

static void invalid(Doc *d,const V *value,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_filter_unused(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args);
    if (!count) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a PEX unused-device filter option"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<count;i++) {
        if (!is_node(svrf_at(args,i),N_GeometryOption)) {
            diagnostic(d,"semantic.directive.argument_shape",lit("Expected unused-device filter options"),
                       SVRF_ERROR,svrf_node_span(n));
            return;
        }
    }
    const V *last=svrf_at(args,count-1);
    if (!equals(svrf_text(svrf_field(last,"kind")),"DEVICES")) return;
    int enabled[K_RG]={0};
    for (size_t i=0;i+1<count;i++) {
        Str option=svrf_text(svrf_field(svrf_at(args,i),"kind"));
        for (int k=0;k<K_RG;k++) if (equals(option,keys[k])) enabled[k]=1;
    }
    const V *selectors=svrf_field(last,"arguments");
    for (size_t i=0;i<svrf_count(selectors);i++) {
        const V *selector=svrf_at(selectors,i);
        const V *component=svrf_field(selector,"component_type"),*model=svrf_field(selector,"component_subtype");
        Str type=svrf_text(svrf_field(component,is_node(component,N_StringLiteral) ? "value" : "name"));
        if (!type.size) invalid(d,component,"Expected a nonempty device name");
        if (is_node(model,N_StringLiteral) && !svrf_text(svrf_field(model,"value")).size)
            invalid(d,model,"Expected a nonempty device name");
        Str family=lvs_component_family(upper(d,type));
        if (!family.size) continue;
        int k=0;
        while (k<K_RG && !(enabled[k] && equals(family,families[k]))) k++;
        if (k==K_RG) invalid(d,component,"Device is incompatible with the selected filter options");
    }
}
