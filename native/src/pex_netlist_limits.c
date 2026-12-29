#include "directive_scalars.h"
#include "layer_fields.h"
#include "typed_directives.h"
#include <ctype.h>
#include <math.h>

enum { CAP_UNIT=1, NODE_PREFIX, LINEWRAP };
static const char *const units[]={"AF","FF","PF","NF","UF","MF","F","KF","MEGF","GF","TF",NULL};
static const double scales[]={1e-18,1e-15,1e-12,1e-9,1e-6,1e-3,1,1e3,1e6,1e9,1e12};
static const char *const disabled[]={"NO",NULL};
static const char *const commands[]={NULL,"PEX NETLIST CAPACITANCE UNIT","PEX NETLIST NODE PREFIX","PEX NETLIST LINEWRAP"};

int pex_netlist_limits_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") || !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(third,"LINEWRAP")) return LINEWRAP;
    if (svrf_count(words)!=4) return 0;
    Str fourth=svrf_text(svrf_at(words,3));
    if (equals(third,"CAPACITANCE") && equals(fourth,"UNIT")) return CAP_UNIT;
    return equals(third,"NODE") && equals(fourth,"PREFIX") ? NODE_PREFIX : 0;
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) {
        size_t end=layer_field_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) scalar_issue(p,end,lit("Incomplete qualified name"));
    }
    return i;
}

static int postfix(const Parser *p,size_t op) {
    static const char *const angle[]={"ANGLE",NULL},*const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    /* Unlike prefix ANGLE and SIZE, these forms need the preceding layer. */
    if (op>=p->limit) return 0;
    if (measure_key(p,op,angle)) return has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS);
    return measure_key(p,op,size) && measure_key(p,nonl(p,op+1),by);
}

static int reserved(const Parser *p,size_t i) {
    return measure_key(p,i,disabled) || scalar_reserved(p,i) || postfix(p,measure_atom_end(p,i));
}

static int boundary(const Parser *p,size_t i,int field) {
    return scalar_boundary(p,i,field) || postfix(p,measure_atom_end(p,i));
}

static void recover_postfix(Parser *p,size_t i) {
    /* The shared scalar recovery window can include the next layer operand. */
    while (i<p->recovery_stop && i<p->limit) {
        size_t end=measure_atom_end(p,i);
        if (postfix(p,end)) {
            p->window.claimed=p->recovery_stop=i;
            if (p->i>i) p->i=i;
            return;
        }
        if (at(p,i,"[")) {
            size_t close=closing_bracket(p,i);
            if (close<p->limit) end=close+1;
        } else if (end==SIZE_MAX && at(p,i,"(")) return;
        i=nonl(p,end==SIZE_MAX ? i+1 : end);
    }
}

static void reject(Parser *p,size_t i,size_t end,const char *message) {
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static int selection(const Parser *p,size_t i) {
    static const char *const selectors[]={"NET","WITH",NULL};
    static const char *const area[]={"AREA",NULL}, *const ratio[]={"RATIO",NULL};
    size_t op=measure_atom_end(p,i);
    if (!measure_key(p,op,selectors)) return 0;
    /* NET AREA RATIO starts its own operation, not a postfix NET selection. */
    size_t key=nonl(p,op+1);
    return !(at(p,op,"NET") && measure_key(p,key,area) && measure_key(p,nonl(p,key+1),ratio));
}

static V *read_field(Parser *p,size_t i,int kind,const char *command) {
    if (kind==NODE_PREFIX) {
        if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) scalar_issue(p,i,lit("Expected a node prefix string"));
        return layer_field_operand(p,i,1);
    }
    const char *const *keys=kind==CAP_UNIT ? units : disabled;
    int key=measure_key(p,i,keys);
    if (key) {
        p->i=i+1;
        return measure_option(p,keys[key-1],list(p->d),i);
    }
    if (kind==LINEWRAP) {
        V *value=directive_scalar(p,i,command,"NO or a character count",reserved);
        /* The general expression parser also permits bracketed property formulas. */
        for (size_t j=i;j<p->i;j++)
            if (at(p,j,"[")) reject(p,j,p->i,"Use parentheses in a character count");
        return value;
    }
    const char *expected="Expected a unit factor or numeric literal";
    size_t j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (j!=i && boundary(p,j,1)) reject(p,i,j,expected);
    if (j>=p->limit || p->t[j].tag!=T_NUM || at(p,j+1,":") || at(p,j+1,"::"))
        scalar_issue(p,i,lit(expected));
    return layer_field_signed(p,i,expected);
}

void parse_pex_netlist_limits(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t start=peek_field(p);
    if (!boundary(p,start,1)) {
        Handler h,*parent=p->handler;
        if (parent) {
            p->handler=&h;
            if (setjmp(h.jump)) {
                p->handler=parent;
                recover_postfix(p,start);
                longjmp(parent->jump,1);
            }
        }
        add(p->d,get(n,"arguments"),read_field(p,start,kind,command));
        size_t i=peek_field(p);
        /* Once the field is complete, a selection owns its left operand. */
        if (!boundary(p,i,0) && !selection(p,i))
            scalar_issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
        p->handler=parent;
    }
    p->window=outer;
}

static void invalid(Doc *d,V *value,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_node_span(value));
}

/* Legal scales are powers of ten. The rounded value must also match
   an allowed unit, but only one mantissa digit may be nonzero. */
static int exact_scale(V *value) {
    while (is_node(value,N_UnaryOp)) value=get(value,"operand");
    if (!is_node(value,N_NumberLiteral)) return 1;
    Str raw=svrf_text(get(value,"value"));
    int one=0;
    for (size_t i=0;i<raw.size && raw.data[i]!='e' && raw.data[i]!='E';i++) {
        char c=raw.data[i];
        if (c<'1' || c>'9') continue;
        if (one || c!='1') return 0;
        one=1;
    }
    return one;
}

static void check_count(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_finite_scalar(d,value,&x,lookup,ctx) && (x<80 || floor(x)!=x || !integral_operand(d,value,lookup,ctx)))
        invalid(d,value,"Expected NO or an integer count of at least 80");
}

void validate_pex_netlist_limits(Doc *d,V *n,int kind) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value) {
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Expected an argument for "),lit(commands[kind])),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (is_node(value,N_GeometryOption)) return;
    if (kind==NODE_PREFIX) {
        Str s=svrf_text(get(value,is_node(value,N_StringLiteral) ? "value" : "name"));
        size_t i=0;
        while (i<s.size && !isspace((unsigned char)s.data[i])) i++;
        if (!s.size || i<s.size) invalid(d,value,"Expected a nonempty node prefix without whitespace");
    } else if (kind==CAP_UNIT) {
        double x;
        if (known_scalar(d,value,&x) && exact_scale(value))
            for (size_t i=0;i<sizeof(scales)/sizeof(scales[0]);i++) if (x==scales[i]) return;
        invalid(d,value,"Unsupported numeric capacitance unit");
    } else if (is_node(value,N_NumberLiteral)) check_count(d,value,NULL,NULL);
}

void validate_pex_netlist_limits_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *value=(V *)svrf_at(get(n,"arguments"),0);
    if (!value || pex_netlist_limits_head(n)!=LINEWRAP || is_node(value,N_GeometryOption)) return;
    visit(ctx,value);
    if (!is_node(value,N_NumberLiteral)) check_count(d,value,lookup,ctx);
}

typedef struct WrapInput {
    struct WrapInput *next;
    Str name;
    PPPath *invalid,*possible;
} WrapInput;

typedef struct {
    Doc *d;
    PPIndex *guards;
    PPPath *seen[NODE_PREFIX+1],*views,*others;
    WrapInput *inputs;
    PPRegion *query;
} Settings;

static void unresolved(void *ctx,const char *code,const char *message,V *site) {
    (void)code; (void)message; (void)site;
    *(int *)ctx=1;
}

static int possible_number(Doc *d,V *node) {
    if (!is_node(node,N_VariableDef)) return 0;
    if (svrf_boolean(get(node,"environment"))) return 1;
    V *values=get(node,"values"),*value=(V *)svrf_at(values,0);
    if (svrf_count(values)!=1 || is_node(value,N_StringLiteral)) return 0;
    /* With no bindings the probe reports any reference or expression issue.
       A failed fold without one is a closed expression outside finite range. */
    int unknown=0;
    double x;
    return probe_macro_number(d,value,&x,NULL,unresolved,&unknown) || unknown;
}

static WrapInput *find_input(Settings *s,Str name) {
    for (WrapInput *input=s->inputs;input;input=input->next)
        if (equal(input->name,name)) return input;
    return NULL;
}

static svrf_visit wrap_reference(void *ctx,const V *ref) {
    if (!is_node(ref,N_LayerRef)) return SVRF_VISIT_CHILDREN;
    Settings *s=ctx;
    Str name=upper(s->d,svrf_text(svrf_field(ref,"name")));
    WrapInput *input=find_input(s,name);
    if (!s->query && !input) {
        input=alloc_mem(s->d,sizeof(*input));
        *input=(WrapInput){.next=s->inputs,.name=name};
        s->inputs=input;
    } else if (s->query && input && !pp_reachable(input->possible,s->query) &&
               pp_coverage(s->guards,input->invalid,s->query)==2) {
        diagnostic(s->d,"semantic.directive.invalid_value",lit("Expected one finite numeric value for a character count"),
                   SVRF_ERROR,svrf_node_span(ref));
    }
    return SVRF_SKIP_CHILDREN;
}

static void visit_inputs(Settings *s,V *n,PPRegion *query) {
    const V *value=svrf_at(get(n,"arguments"),0);
    if (!value || is_node(value,N_NumberLiteral) || is_node(value,N_GeometryOption)) return;
    s->query=query;
    svrf_status status=svrf_walk(value,wrap_reference,s);
    if (status!=SVRF_OK) longjmp(s->d->failure,status);
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !svrf_count(get(n,"arguments"))) return;
    Settings *s=ctx;
    int kind=pex_netlist_limits_head(n);
    if (kind==LINEWRAP) {
        visit_inputs(s,n,NULL);
    } else if (kind==CAP_UNIT || kind==NODE_PREFIX) {
        PPPath **previous=&s->seen[kind];
        int level=pp_coverage(s->guards,*previous,region);
        if (level) result_config_note(d,n,
            kind==CAP_UNIT ? "semantic.pex.duplicate_capacitance_unit" : "semantic.pex.duplicate_node_prefix",
            kind==CAP_UNIT ? "Repeated PEX NETLIST CAPACITANCE UNIT" : "Repeated PEX NETLIST NODE PREFIX",level==2);
        pp_remember(s->guards,previous,region);
    } else if ((svrf_count(get(n,"keywords"))==2 && pex_netlist_head(n)) ||
               (pex_netlist_comments_head(n) && equals(svrf_text(svrf_at(get(n,"keywords"),2)),"SIMPLE"))) {
        const V *args=get(n,"arguments");
        const V *format=svrf_at(args,is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1);
        if (is_node(format,N_GeometryOption)) {
            int view=equals(svrf_text(svrf_field(format,"kind")),"CALIBREVIEW");
            pp_remember(s->guards,view ? &s->views : &s->others,region);
        }
    }
}

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Settings *s=ctx;
    /* Only declarations preceding the reference can provide its value. */
    if (s->inputs && (is_node(n,N_VariableDef) || is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment))) {
        WrapInput *input=find_input(s,upper(d,svrf_text(get(n,"name"))));
        if (input) pp_remember(s->guards,!certain || possible_number(d,n) ? &input->possible : &input->invalid,region);
        return;
    }
    if (!certain || !is_node(n,N_Directive) || !svrf_count(get(n,"arguments"))) return;
    int kind=pex_netlist_limits_head(n);
    if (kind==LINEWRAP && s->inputs) visit_inputs(s,n,region);
    if (kind==NODE_PREFIX && s->others && pp_coverage_excluding(s->guards,s->others,s->views,region))
        result_config_note(d,n,"semantic.pex.node_prefix_format","NODE PREFIX is ignored without CALIBREVIEW output",0);
}

void check_pex_netlist_limits(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.d=d,.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&s);
    if (s.inputs || (s.others && s.seen[NODE_PREFIX])) pp_visit_configuration(d,statements,guards,root,check_setting,&s);
}
