#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { IGNORE_PARAMETER=1, RENAME_PARAMETER };
static const char *const keys[]={
    "C","D","J","L","M","Q","R","V","X","SUBCKT","PARAM","OPTIONS",
    "LEFT","RIGHT","LAYOUT","SOURCE","COMMENT","NOCOMMENT",NULL
};
enum { CAP=1, DIODE, JFET, INDUCTOR, MOS, BIPOLAR, RESISTOR, VOLTAGE, CALL, SUBCKT,
       PARAM, OPTIONS, LEFT, RIGHT, LAYOUT, SOURCE, COMMENT, NOCOMMENT };

#define BIT(k) (1u<<((k)-1))
#define ELEMENTS (BIT(CALL)-1)
#define TYPES (BIT(LEFT)-1)
#define ITEM(a,i) ((V *)svrf_at(a,i))

int lvs_spice_parameters_head(const V *n) {
    const V *kw=svrf_field(n,"keywords");
    if (svrf_count(kw)!=4 || !equals(svrf_text(svrf_at(kw,0)),"LVS") ||
        !equals(svrf_text(svrf_at(kw,1)),"SPICE") || !equals(svrf_text(svrf_at(kw,3)),"PARAMETER"))
        return 0;
    Str action=svrf_text(svrf_at(kw,2));
    return equals(action,"IGNORE") ? IGNORE_PARAMETER : equals(action,"RENAME") ? RENAME_PARAMETER : 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int qualified_name(const Parser *p,size_t i) {
    return separator(p,nonl(p,i+1));
}

static int key_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    if (!k || qualified_name(p,i)) return 0;
    size_t end=i;
    if ((k==LAYOUT || k==SOURCE) && selector_command_at(p,i,&end)) {
        /* A side option cannot form a command with the next declaration. */
        size_t second=nonl(p,i+1);
        if (!field_definition(p,second) && !qualified_name(p,second)) return 0;
    }
    return k;
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !qualified_name(p,i) &&
           !key_at(p,i) && field_starts_statement(p,i);
}

static int postfix_operation(const Parser *p,size_t op,int can_be_name) {
    static const char *const by[]={"BY",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || qualified_name(p,op) || field_definition(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t j=nonl(p,head ? end : op+1);
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH)) || at(p,op,"ANGLE") || at(p,op,"AND"))
        return has(p,j,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY"))
        return !can_expr(p,j) || field_definition(p,j) || (j>op+1 && (starts_line(p,j) || op_start(p,j)));
    if (head && head->kind==H_NET_NAMES && j<p->limit && (p->t[j].tag==T_STR || p->t[j].tag==T_ID)) {
        if (!can_be_name) return 1;
        end=measure_atom_end(p,j);
        if (end==SIZE_MAX) return 0;
        end=nonl(p,end);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || field_definition(p,end) || field_starts_statement(p,end);
    }
    return 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    if (at(p,op,"NOT") && has(p,left,F_PREFIX_BOOLEAN_OPS) && !separator(p,left+1) &&
        !field_definition(p,left)) left=nonl(p,left+1);
    if (left<p->limit && p->t[left].tag==T_ID && !qualified_name(p,left) && field_starts_statement(p,left))
        return 0;
    size_t right=measure_atom_end(p,left);
    if (head && head->kind==H_SELECTION && at(p,op,"NOT") && at(p,end-1,"DONUT"))
        return right!=SIZE_MAX;
    if (right>=p->limit) return 0;
    int comparison=has(p,nonl(p,right),F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_SELECTION || head->kind==H_WIDTH ||
                 (head->kind==H_NEGATIVE && at(p,end-1,"ANGLE")))) return comparison;
    if (at(p,op,"AND") && comparison) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int parameter_infix(const Parser *p,size_t i) {
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit) return 0;
    if (postfix_operation(p,op,p->t[i].tag==T_ID || p->t[i].tag==T_STR)) return 1;
    if (at(p,i,"(")) {
        if (p->t[op].tag!=T_ID || at(p,op,"BY") ||
            !(has(p,op,F_INFIX_BP) || at(p,op,"NOT")) || separator(p,op+1) || field_definition(p,op))
            return 0;
        size_t rhs=nonl(p,op+1);
        if (!can_expr(p,rhs) || field_definition(p,rhs)) return 0;
    } else {
        Parser view=*p;
        view.i=i;
        if (!next_layer_infix(&view)) return 0;
    }
    /* A complete prefix operation can immediately follow the final name or flag. */
    return !prefix_operation(p,op);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}") || field_definition(p,i)) return 1;
    return statement_head(p,i) || ((part(p,i) || at(p,i,"(")) && parameter_infix(p,i));
}

static void bad_field(Parser *p,size_t i,Str message) {
    /* Recover through wrapped selectors and flags, not the next statement. */
    size_t end=i,depth=0;
    while (!boundary(p,end)) {
        if (p->t[end].tag==T_NL) {
            size_t j=nonl(p,end);
            if (!depth && !at(p,j,"(") && !at(p,j,")") && !key_at(p,j)) break;
            end=j;
            continue;
        }
        if (at(p,end,"(")) depth++;
        else if (at(p,end,")") && depth) depth--;
        end++;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *literal_name(Parser *p,size_t i,size_t end) {
    int quoted=p->t[i].tag==T_STR && end==i+1;
    /* Printing a line-terminated component inline would absorb the next field. */
    for (size_t j=i;!quoted && j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) quoted=1;
    V *v=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    field(v,quoted ? "value" : "name",strv(p->d,pack(p,i,end,0,quoted,0)));
    p->i=end;
    return v;
}

static size_t parameter_end(Parser *p,size_t i) {
    size_t end=i+1,sep;
    while (separator(p,sep=nonl(p,end))) {
        size_t next=nonl(p,sep+1);
        /* Check an attached separator before looking through a following definition. */
        if (!part(p,next) || ((p->t[end-1].b.byte==p->t[sep].a.byte || next!=sep+1) &&
            p->t[sep].b.byte!=p->t[next].a.byte && boundary(p,next)))
            bad_field(p,sep,lit("Expected a qualified name"));
        end=next+1;
    }
    return end;
}

static V *parameter_name(Parser *p,int kind) {
    size_t i=nonl(p,p->i);
    /* Keep an attached sign with the number for the invalid-name diagnostic. */
    if (kind==RENAME_PARAMETER && (at(p,i,"+") || at(p,i,"-")) && i+1<p->limit &&
        p->t[i+1].tag==T_NUM && p->t[i].b.byte==p->t[i+1].a.byte)
        return literal_name(p,i,i+2);
    if (!part(p,i)) return NULL;
    /* A model before ')' and the SPICE property AREA can resemble commands. */
    size_t end=kind==0 ? name_end(p,i) : i;
    if (kind!=0 || !at(p,nonl(p,end),")")) {
        end=parameter_end(p,i);
        if (field_definition(p,i) || parameter_infix(p,i)) return NULL;
        if (statement_head(p,i) && !(kind==RENAME_PARAMETER && at(p,i,"AREA") && !prefix_operation(p,i)))
            return NULL;
    }
    if (end==i+1 && p->t[i].tag==T_NUM && kind!=RENAME_PARAMETER) return NULL;
    return literal_name(p,i,end);
}

static void options(Parser *p,V *args) {
    Doc *d=p->d;
    unsigned seen=0;
    int last=0,qualified=0;
    for (;;) {
        size_t i=nonl(p,p->i);
        int k=key_at(p,i);
        if (!k || parameter_infix(p,i)) return;
        if (seen&BIT(k)) bad_field(p,i,lit("Repeated LVS SPICE RENAME PARAMETER option"));
        if (k<=OPTIONS) {
            if (last || qualified) bad_field(p,i,lit("Unexpected SPICE statement type"));
        } else {
            if (k<last) bad_field(p,i,lit("Out-of-order LVS SPICE RENAME PARAMETER option"));
            last=k;
        }
        if (k<=SUBCKT) {
            V *type=literal_name(p,i,i+1),*model=NULL;
            size_t j=nonl(p,p->i);
            if (at(p,j,"(") && !parameter_infix(p,j)) {
                if (seen || k==VOLTAGE)
                    bad_field(p,j,lit("Invalid subtype for these SPICE statement types"));
                qualified=1;
                p->i=j+1;
                model=parameter_name(p,0);
                if (!model) bad_field(p,nonl(p,p->i),lit("Expected a model or subcircuit name"));
                if (!field_take(p,")")) bad_field(p,nonl(p,p->i),lit("Expected ')' after SPICE selector"));
            }
            V *selector=node(d,N_DeviceSelector,range(p,i,p->i));
            field(selector,"component_type",type);
            field(selector,"component_subtype",model);
            add(d,args,selector);
        } else {
            p->i=i+1;
            add(d,args,measure_option(p,keys[k-1],list(d),i));
        }
        seen|=BIT(k);
    }
}

void parse_lvs_spice_parameters(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    while (kind==IGNORE_PARAMETER || svrf_count(args)<2) {
        V *name=parameter_name(p,kind);
        if (!name) break;
        add(p->d,args,name);
    }
    if (kind==RENAME_PARAMETER && svrf_count(args)==2) options(p,args);
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) bad_field(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
}

static Str text(const V *name) {
    return svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
}

static Str comparison_name(Doc *d,const V *name) {
    /* TraceName retains component quotes for printing, not for comparisons. */
    Str s=text(name);
    if (!is_node(name,N_TraceName) || (!memchr(s.data,'"',s.size) && !memchr(s.data,'\'',s.size))) return s;
    Span span=svrf_node_span(name);
    Token *tokens;
    size_t count,bad;
    Temp *mem=lex(d,span.begin,span.end.byte,1,&tokens,&count,&bad);
    Parser view={.d=d,.t=tokens,.n=count,.limit=count-1};
    if (!bad) s=pack(&view,0,view.limit,0,1,0);
    temp_drop(d,mem);
    return s;
}

static int numeric_parameter_name(Str s) {
    size_t i=0;
    if (i<s.size && (s.data[i]=='+' || s.data[i]=='-')) i++;
    size_t start=i;
    while (i<s.size && digit_((unsigned char)s.data[i])) i++;
    int digits=i>start;
    if (i<s.size && s.data[i]=='.') {
        start=++i;
        while (i<s.size && digit_((unsigned char)s.data[i])) i++;
        digits|=i>start;
    }
    if (!digits) return 0;
    if (i<s.size && (s.data[i]=='E' || s.data[i]=='e')) {
        i++;
        if (i<s.size && (s.data[i]=='+' || s.data[i]=='-')) i++;
        start=i;
        while (i<s.size && digit_((unsigned char)s.data[i])) i++;
        if (i==start) return 0;
    }
    return i==s.size;
}

static int invalid_parameter(const V *name) {
    Str s=text(name);
    if (!s.size || numeric_parameter_name(s)) return 1;
    if (is_node(name,N_StringLiteral) || raw_word_is(s,"AREA")) return 0;
    for (int k=SUBCKT;k<=NOCOMMENT;k++) if (raw_word_is(s,keys[k-1])) return 1;
    const Word *w=lookup(s);
    return w && raw_word_is(s,w->text) && (w->flags&(F_DIRECTIVE_HEAD|F_SVRF_KEYWORD|F_EXPR_STARTER|
                                                  F_BINARY_OP|F_UNARY_OP|F_DRC_OP|F_DRC_MODIFIER));
}

void validate_lvs_spice_parameters(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    int rename=kind==RENAME_PARAMETER;
    if (svrf_count(args)<(rename ? 2u : 1u)) {
        diagnostic(d,"semantic.directive.missing_argument",
                   lit(rename ? "LVS SPICE RENAME PARAMETER requires at least 2 argument(s)" :
                                "LVS SPICE IGNORE PARAMETER requires at least 1 argument(s)"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_DeviceSelector)) {
            const V *model=svrf_field(arg,"component_subtype");
            if (model && !text(model).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty model or subcircuit name"),
                           SVRF_ERROR,svrf_value_span(model));
        } else if (!is_node(arg,N_GeometryOption) && (!text(arg).size || (rename && invalid_parameter(arg))))
            diagnostic(d,"semantic.directive.invalid_value",lit("Invalid SPICE parameter name"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct Rename {
    struct Rename *next,*previous;
    V *site;
    Str name,key,model,model_key;
    unsigned mask;
    PPRegion *region;
} Rename;

typedef struct {
    PPIndex *guards;
    PPPath *cases[2];
    Rename *first,*last;
    size_t count;
} Rules;

static const unsigned axes[]={TYPES,BIT(LEFT)|BIT(RIGHT),BIT(LAYOUT)|BIT(SOURCE),BIT(COMMENT)|BIT(NOCOMMENT)};

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    Rules *rules=ctx;
    if (lvs_spice_parameters_head(n)!=RENAME_PARAMETER) {
        unsigned flags=trace_case_flags(n);
        if (flags&(1u<<TRACE_LAYOUT_CASE)) pp_remember(rules->guards,rules->cases,region);
        if (flags&(1u<<TRACE_SOURCE_CASE)) pp_remember(rules->guards,rules->cases+1,region);
        return;
    }
    V *args=get(n,"arguments");
    if (svrf_count(args)<2 || invalid_parameter(ITEM(args,0)) || invalid_parameter(ITEM(args,1))) return;
    Rename *r=alloc_mem(d,sizeof(*r));
    *r=(Rename){.site=ITEM(args,0),.region=region};
    r->name=comparison_name(d,r->site);
    r->key=upper(d,r->name);
    for (size_t i=2;i<svrf_count(args);i++) {
        V *field=ITEM(args,i);
        Str key;
        if (is_node(field,N_DeviceSelector)) {
            key=text(get(field,"component_type"));
            V *model=get(field,"component_subtype");
            if (model) {
                r->model=comparison_name(d,model);
                if (!r->model.size) return; /* Invalid, not an unrestricted rule. */
                r->model_key=upper(d,r->model);
            }
        } else key=svrf_text(get(field,"kind"));
        for (int k=1;k<=NOCOMMENT;k++) if (raw_word_is(key,keys[k-1])) r->mask|=BIT(k);
    }
    /* A missing filter means all choices in that dimension. */
    for (size_t i=0;i<sizeof(axes)/sizeof(*axes);i++)
        if (!(r->mask&axes[i])) r->mask|=axes[i];
    if (rules->last) rules->last->next=r;
    else rules->first=r;
    rules->last=r;
    rules->count++;
}

static int overlap(const Rename *r,const Rename *other) {
    unsigned common=r->mask&other->mask;
    for (size_t i=0;i<sizeof(axes)/sizeof(*axes);i++) if (!(common&axes[i])) return 0;
    if (r->model.size && other->model.size) {
        if (!equal(r->model_key,other->model_key)) return 0;
        if (!equal(r->model,other->model)) return 1;
    }
    return (common&ELEMENTS) || equal(r->name,other->name) ? 2 : 1;
}

void check_lvs_spice_renames(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Rules rules={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&rules);
    if (rules.count<2) return;
    Rename **index=alloc_array(d,rules.count,sizeof(*index));
    memset(index,0,rules.count*sizeof(*index));
    for (Rename *r=rules.first;r;r=r->next) {
        Rename **bucket=index+str_hash(r->key)%rules.count;
        PPPath *conflicts=NULL;
        int possible=0;
        for (Rename *o=*bucket;o;o=o->previous) {
            if (!equal(o->key,r->key)) continue;
            int match=overlap(r,o);
            if (match==2) pp_remember(guards,&conflicts,o->region);
            else if (match && pp_compatible(o->region,r->region)) {
                /* Different branches can conflict on different sides or by exact spelling. */
                for (int j=0;j<2;j++) if (r->mask&o->mask&BIT(LAYOUT+j)) {
                    int blocked=rules.cases[j] ? pp_coverage_within(guards,rules.cases[j],r->region,o->region) : 0;
                    if (!blocked) {
                        pp_remember(guards,&conflicts,o->region);
                        break;
                    }
                    if (blocked==1) possible=1;
                }
            }
        }
        int level=pp_coverage(guards,conflicts,r->region);
        if (level || possible) result_config_note(d,r->site,"semantic.lvs_spice.conflicting_rename",
                                                  "Conflicting SPICE parameter rename",level==2);
        r->previous=*bucket;
        *bucket=r;
    }
}
