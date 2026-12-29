#include "measurement_fields.h"

enum { MAPPING_BA=1, MAPPING_CMP };
enum { VCMP_KEY=1, PRAESAGUS_KEY, CMPA_KEY, SUFFIX_KEY, FILENAME_KEY, DIRECTORY_KEY, DENSITY_KEY };
static const char *const map_keys[]={"CALIBREVIEW",NULL};
static const char *const cmp_keys[]={
    "VCMP","PRAESAGUS","CMPA","SUFFIX","FILENAME","DIRECTORY","DEFAULT_DENSITY",NULL
};

int pex_mapping_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str second=svrf_text(svrf_at(words,1)),third=svrf_text(svrf_at(words,2));
    if (equals(second,"BA") && equals(third,"MAPFILE")) return MAPPING_BA;
    if (equals(second,"CMP") && equals(third,"MODE")) return MAPPING_CMP;
    return 0;
}

static int option_key(const Parser *p,size_t i,const char *const keys[]) {
    int k=measure_key(p,i,keys);
    return k && compact_field_end(p,i,1)==i+1 ? k : 0;
}

static void mapping_issue(Parser *p,Str message,size_t i) {
    if (field_starts_statement(p,i) || infix_line(p,i)) {
        p->window.claimed=p->i;
        p->recovery_stop=i;
        syntax_at(p,i,message);
        return;
    }
    /* Claim the malformed continuation, stopping at field_fail's fence. */
    p->i=i;
    size_t end=i;
    while (end<p->limit && p->t[end].tag!=T_NL) end++;
    p->window.claimed=end;
    measure_issue(p,message,i);
}

static V *mapping_name(Parser *p,const char *const keys[],const char *label) {
    size_t i=nonl(p,p->i);
    measure_next_infix(p,label,"a name");
    int keyword=i<p->limit && p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1;
    if (keyword && (measure_key(p,i,keys) || field_starts_statement(p,i)))
        mapping_issue(p,join(p->d,lit(label),lit(" requires a name")),i);
    V *value=field_literal(p,NULL,1);
    if (!value) mapping_issue(p,join(p->d,lit(label),lit(" requires a name")),i);
    int quoted=p->t[i].tag==T_STR;
    V *n=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,p->i));
    field(n,quoted ? "value" : "name",value);
    return n;
}

static V *density_value(Parser *p) {
    size_t start=nonl(p,p->i);
    int grouped=field_take(p,"(");
    size_t i=nonl(p,p->i),j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || field_definition(p,j))
        mapping_issue(p,lit("DEFAULT_DENSITY requires a number"),i);
    p->i=j+1;
    if (grouped && !field_take(p,")"))
        mapping_issue(p,lit("Expected ')' after DEFAULT_DENSITY"),nonl(p,p->i));
    V *value=node(p->d,N_NumberLiteral,range(p,start,p->i));
    field(value,"value",numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),raw(p,j)) : raw(p,j)));
    return value;
}

static void cmp_mode(Parser *p,V *args) {
    static const char *const modes[]={"VCMP SUFFIX","PRAESAGUS FILENAME","CMPA SUFFIX"};
    Doc *d=p->d;
    size_t start=nonl(p,p->i);
    int mode=option_key(p,start,cmp_keys);
    if (mode<VCMP_KEY || mode>CMPA_KEY) mapping_issue(p,lit("Expected VCMP, PRAESAGUS or CMPA"),start);
    p->i=start+1;
    int operand=mode==PRAESAGUS_KEY ? FILENAME_KEY : SUFFIX_KEY;
    size_t i=nonl(p,p->i);
    if (option_key(p,i,cmp_keys)!=operand)
        mapping_issue(p,join(d,join(d,lit(cmp_keys[mode-1]),lit(" requires ")),lit(cmp_keys[operand-1])),i);
    p->i=i+1;
    V *fields=list(d);
    add(d,fields,mapping_name(p,cmp_keys,cmp_keys[operand-1]));
    add(d,args,measure_option(p,modes[mode-1],fields,start));
    for (int k=DIRECTORY_KEY;k<=DENSITY_KEY;k++) {
        i=nonl(p,p->i);
        if (option_key(p,i,cmp_keys)!=k) continue;
        p->i=i+1;
        fields=list(d);
        add(d,fields,k==DENSITY_KEY ? density_value(p) : mapping_name(p,cmp_keys,cmp_keys[k-1]));
        add(d,args,measure_option(p,cmp_keys[k-1],fields,i));
    }
}

void parse_pex_mapping(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    const char *const *keys=kind==MAPPING_BA ? map_keys : cmp_keys;
    if (kind==MAPPING_BA) {
        add(p->d,args,mapping_name(p,keys,command));
        size_t i=nonl(p,p->i);
        if (option_key(p,i,keys)) {
            p->i=i+1;
            add(p->d,args,measure_option(p,"CALIBREVIEW",list(p->d),i));
        }
    } else cmp_mode(p,args);
    size_t i=nonl(p,p->i);
    if (at(p,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit(command));
    }
    if (option_key(p,i,keys) || at(p,i,",") || has(p,i,F_COMPARISON_SYMBOLS) ||
        (i==p->i && has(p,i,F_ARITHMETIC_BP)))
        mapping_issue(p,join(p->d,lit("Unexpected option in "),lit(command)),i);
    measure_no_extra_field(p,command);
}

void validate_pex_mapping(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i),*value=arg;
        if (kind==MAPPING_CMP) {
            value=svrf_at(svrf_field(arg,"arguments"),0);
            if (equals(svrf_text(svrf_field(arg,"kind")),"DEFAULT_DENSITY")) {
                double x;
                if (!equals(svrf_text(svrf_field(svrf_at(args,0),"kind")),"VCMP SUFFIX"))
                    diagnostic(d,"semantic.directive.argument_shape",lit("DEFAULT_DENSITY requires VCMP"),
                               SVRF_ERROR,svrf_value_span(arg));
                else if (!numeric(d,value,&x) || !(x>=0 && x<=1))
                    diagnostic(d,"semantic.directive.invalid_value",lit("Expected a density between 0 and 1"),
                               SVRF_ERROR,svrf_value_span(value));
                continue;
            }
        }
        if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_value_span(value));
    }
}
