#include "directive_scalars.h"
#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { CONNECTION_SECTION=1, UPPERCASE_FLAGS };
static const char *const groups[]={"KEYWORDS","MODELNAMES","PARAMETERS",NULL};
static const char *const switches[]={"YES","NO","INST_LOC",NULL};
static const char expected[]="Expected YES or NO";
static const char invalid[]="semantic.directive.invalid_value";

int pex_netlist_flags_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") || !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(third,"UPPERCASE")) return UPPERCASE_FLAGS;
    if (svrf_count(words)==4 && equals(third,"CONNECTION") && equals(svrf_text(svrf_at(words,3)),"SECTION"))
        return CONNECTION_SECTION;
    return 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    /* Count inputs after the full operator, including a possible NOT prefix. */
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t right=measure_atom_end(p,nonl(p,end));
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    if (measure_key(p,i,switches)) {
        Parser view=*p;
        view.i=i;
        if (next_layer_infix(&view)) return !prefix_operation(p,i+1);
    }
    if (layer_field_boundary(p,i,1)) return 1;
    if (part(p,i) || at(p,i,"(")) {
        static const char *const selectors[]={"NET","WITH",NULL};
        size_t op=measure_atom_end(p,i),end;
        if (measure_key(p,op,selectors)) {
            const ExprHead *head=expression_head(p,op,&end);
            return head && head->kind!=H_PRIMARY;
        }
        if (infix_line(p,i)) return scalar_boundary(p,i,1);
    }
    return 0;
}

static void issue(Parser *p,size_t i,const char *message) {
    /* Keep the left operand of a postfix selection after a malformed switch. */
    if (part(p,i)) {
        size_t end=nonl(p,layer_field_end(p,i));
        if (boundary(p,end)) {
            p->window.claimed=p->recovery_stop=end;
            syntax_at(p,i,lit(message));
        }
    }
    layer_field_issue(p,i,message);
}

static V *read_switch(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID || at(p,i+1,":") || at(p,i+1,"::") ||
        memchr(raw(p,i).data,'?',raw(p,i).size) || measure_key(p,i,groups) || at(p,i,"INST_LOC"))
        issue(p,i,expected);
    /* Preserve an invalid switch and its own span for semantic validation. */
    p->i=i+1;
    V *value=measure_item(p,N_GeometryOption,"kind",strv(p->d,spelling(p,i)),i);
    field(value,"arguments",list(p->d));
    return value;
}

void parse_pex_netlist_flags(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (kind==CONNECTION_SECTION) {
        if (!boundary(p,i)) {
            add(p->d,args,read_switch(p,i));
            i=nonl(p,p->i);
            if (measure_key(p,i,switches)==3 && !boundary(p,i)) {
                p->i=i+1;
                add(p->d,args,measure_option(p,"INST_LOC",list(p->d),i));
                i=nonl(p,p->i);
            }
        }
    } else {
        int group;
        while ((group=measure_key(p,i,groups)) && !boundary(p,i)) {
            size_t j=nonl(p,i+1);
            if (boundary(p,j)) {
                p->window.claimed=p->recovery_stop=j;
                syntax_at(p,j,lit(expected));
            }
            V *values=list(p->d);
            add(p->d,values,read_switch(p,j));
            add(p->d,args,measure_option(p,groups[group-1],values,i));
            i=nonl(p,p->i);
        }
    }
    if (!boundary(p,i))
        issue(p,i,kind==CONNECTION_SECTION ? "Unexpected field after PEX NETLIST CONNECTION SECTION" :
                                             "Unexpected field after PEX NETLIST UPPERCASE");
    p->window=outer;
    (void)command;
}

static Str option(const V *v) {
    return svrf_text(svrf_field(v,"kind"));
}

static void check_switch(Doc *d,const V *value) {
    Str mode=option(value);
    if (!equals(mode,"YES") && !equals(mode,"NO"))
        diagnostic(d,invalid,lit(expected),SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_netlist_flags(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) {
        const char *message=kind==CONNECTION_SECTION ? expected : "Expected at least one UPPERCASE option";
        diagnostic(d,"semantic.directive.argument_shape",lit(message),SVRF_ERROR,svrf_value_span(n));
        return;
    }
    if (kind==CONNECTION_SECTION) {
        const V *mode=svrf_at(args,0);
        check_switch(d,mode);
        if (equals(option(mode),"NO") && svrf_count(args)>1)
            diagnostic(d,invalid,lit("INST_LOC requires YES"),SVRF_ERROR,svrf_value_span(svrf_at(args,1)));
        return;
    }
    unsigned seen=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *group=svrf_at(args,i);
        Str key=option(group);
        unsigned bit=equals(key,groups[0]) ? 1u : equals(key,groups[1]) ? 2u : 4u;
        if (seen & bit)
            diagnostic(d,invalid,lit("Repeated UPPERCASE option"),SVRF_ERROR,svrf_value_span(group));
        else if (seen>bit)
            diagnostic(d,invalid,lit("Out-of-order UPPERCASE option"),SVRF_ERROR,svrf_value_span(group));
        seen|=bit;
        check_switch(d,svrf_at(svrf_field(group,"arguments"),0));
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *outputs,*connection,*locations,*uppercase;
} Formats;

static void collect_output(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    const V *words=svrf_field(n,"keywords");
    if (!(svrf_count(words)==2 && pex_netlist_head(n)) &&
        !(pex_netlist_comments_head(n) && equals(svrf_text(svrf_at(words,2)),"SIMPLE"))) return;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) return;
    Formats *f=ctx;
    size_t format=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
    Str fmt=option(svrf_at(args,format));
    pp_remember(f->guards,&f->outputs,region);
    if (equals(fmt,"DSPF") || equals(fmt,"SPEF")) pp_remember(f->guards,&f->connection,region);
    if (equals(fmt,"DSPF")) pp_remember(f->guards,&f->locations,region);
    if (equals(fmt,"DSPF") || equals(fmt,"HSPICE") || equals(fmt,"SPECTRE"))
        pp_remember(f->guards,&f->uppercase,region);
}

static void check_format(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    int kind=pex_netlist_flags_head(n);
    const V *args=svrf_field(n,"arguments");
    if (!kind || !svrf_count(args)) return;
    Formats *f=ctx;
    V *site=n;
    PPPath *supported;
    const char *message;
    if (kind==UPPERCASE_FLAGS) {
        supported=f->uppercase;
        message="UPPERCASE requires DSPF, HSPICE or SPECTRE output";
    } else if (svrf_count(args)==1) {
        supported=f->connection;
        message="CONNECTION SECTION requires DSPF or SPEF output";
    } else if (equals(option(svrf_at(args,0)),"YES")) {
        site=(V *)svrf_at(args,1);
        supported=f->locations;
        message="INST_LOC requires DSPF output";
    } else return;
    int level=pp_coverage_excluding(f->guards,f->outputs,supported,region);
    if (level) result_config_note(d,site,"semantic.pex.netlist_flag_format",message,level==2);
}

void check_pex_netlist_flags(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Formats formats={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_output,&formats);
    if (formats.outputs) pp_visit_configuration(d,statements,guards,root,check_format,&formats);
}
