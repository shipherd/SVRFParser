#include "measurement_fields.h"
#include "typed_directives.h"
#include <math.h>

enum { VIA_CAPACITANCE=1, VIA_RESISTANCE };
enum { K_STANDARD=1, K_FLEXIBLE, K_OFF, K_COUNT, K_DISTANCE, K_MINSTEP, K_POWER, K_GROUND, K_BY };
static const char *const keys[]={
    "STANDARD","FLEXIBLE","OFF","COUNT","DISTANCE","MINSTEP","POWERNETS","GROUNDNETS","BY",NULL
};
static const char *const net_key[]={"NET",NULL};

int pex_reduce_via_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=4 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"REDUCE") || !equals(svrf_text(svrf_at(words,2)),"VIA")) return 0;
    Str kind=svrf_text(svrf_at(words,3));
    if (equals(kind,"CAPACITANCE")) return VIA_CAPACITANCE;
    if (equals(kind,"RESISTANCE")) return VIA_RESISTANCE;
    return 0;
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i,int operand) {
    if (i>=p->limit) return 1;
    if (part(p,i) && (at(p,i+1,":") || at(p,i+1,"::"))) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
    }
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (op>=p->limit || !has(p,op,F_INFIX_BP) || at(p,op,"BY") ||
            at(p,op+1,":") || at(p,op+1,"::") || field_definition(p,op)) return 0;
    } else {
        if (!part(p,i) || !infix_at(p,i)) return 0;
        op=name_end(p,i);
    }
    /* Distinguish a field before a prefix operation (AND A B) from a new infix statement. */
    if (operand && field_starts_statement(p,op)) {
        size_t right=measure_atom_end(p,nonl(p,op+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
            !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static size_t recovery_end(const Parser *p,size_t end) {
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (measure_key(p,end,keys)==K_BY && measure_key(p,nonl(p,end+1),net_key)) {
            end=nonl(p,end+1);
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,i);
    syntax_at(p,i,message);
}

static size_t checked_end(Parser *p,size_t i) {
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified name"));
    return end;
}

static V *name_field(Parser *p,size_t i,int net) {
    if (!part(p,i) || (!net && p->t[i].tag==T_NUM) || measure_key(p,i,keys) || boundary(p,i,net))
        issue(p,i,lit(net ? "Expected a net name" : "Expected a layer name"));
    size_t end=checked_end(p,i);
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,lit("Unterminated name"));
        if (net && p->t[j].tag==T_ID && memchr(word.data,'?',word.size))
            issue(p,j,lit("Quote wildcard net names"));
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str text=pack(p,i,end,0,0,0);
    if (net) return measure_item(p,N_TraceName,"name",strv(p->d,text),i);
    V *name=spelled_str(p->d,pack(p,i,end,0,1,1),text,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",name,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *scalar_field(Parser *p,const char *key) {
    size_t i=nonl(p,p->i);
    if (part(p,i)) checked_end(p,i);
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") && !at(p,j-1,"::")) {
            checked_end(p,j);
            if (reserved(p,j)) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
        }
    }
    /* A malformed group owns the remaining options, not the next statement. */
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=recovery_end(p,nonl(p,end));
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value");
    p->recovery_stop=previous;
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *option(Parser *p,size_t i,int key) {
    const char *word=keys[key-1];
    p->i=i+1;
    V *values=list(p->d);
    if (key>=K_COUNT && key<=K_MINSTEP) add(p->d,values,scalar_field(p,word));
    else if (key==K_BY) {
        size_t j=nonl(p,p->i);
        if (!measure_key(p,j,net_key) || infix_at(p,j)) issue(p,j,lit("Expected NET after BY"));
        p->i=j+1;
        word="BY NET";
        while (!boundary(p,j=nonl(p,p->i),1)) add(p->d,values,name_field(p,j,1));
        if (!svrf_count(values)) issue(p,j,lit("Expected a net name after BY NET"));
    }
    return measure_option(p,word,values,i);
}

void parse_pex_reduce_via(Parser *p,V *n,int kind,const char *command) {
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (!measure_key(p,i,keys) && !boundary(p,i,0)) {
        add(p->d,args,name_field(p,i,0));
        add(p->d,args,name_field(p,nonl(p,p->i),0));
        i=nonl(p,p->i);
    }
    int mode=measure_key(p,i,keys);
    if (!mode || mode>K_OFF || (kind==VIA_CAPACITANCE && mode==K_FLEXIBLE) || boundary(p,i,1))
        issue(p,i,join(p->d,lit("Expected a reduction mode in "),lit(command)));
    add(p->d,args,option(p,i,mode));
    /* Keys are in grammar order; advance once per possible field. */
    i=nonl(p,p->i);
    int next=measure_key(p,i,keys);
    for (int key=K_COUNT;next && key<=K_BY;key++) {
        if (key!=next) continue;
        if (kind==VIA_CAPACITANCE && key!=K_DISTANCE) continue;
        if ((key==K_COUNT && mode!=K_STANDARD) || (key==K_MINSTEP && mode!=K_FLEXIBLE) ||
            (key==K_DISTANCE && mode==K_OFF)) continue;
        if (boundary(p,i,key==K_POWER || key==K_GROUND)) break;
        add(p->d,args,option(p,i,key));
        i=nonl(p,p->i);
        next=measure_key(p,i,keys);
    }
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static void check_name(Doc *d,const V *v,const char *message) {
    if (is_node(v,N_StringLiteral) && !svrf_text(svrf_field(v,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(v));
}

static void check_values(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) {
            if (!visit) check_name(d,arg,"Expected a nonempty layer name");
            continue;
        }
        const V *values=svrf_field(arg,"arguments");
        if (!svrf_count(values)) continue;
        Str key=svrf_text(svrf_field(arg,"kind"));
        if (equals(key,"BY NET")) {
            if (!visit) {
                for (size_t j=0;j<svrf_count(values);j++)
                    check_name(d,svrf_at(values,j),"Expected a nonempty net name");
            }
            continue;
        }
        V *value=(V *)svrf_at(values,0);
        if (visit) visit(ctx,value);
        if (is_node(value,N_NumberLiteral)!=(visit==NULL)) continue;
        int count=equals(key,"COUNT"),step=equals(key,"MINSTEP");
        double x;
        if (!(count || step ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) continue;
        const char *message;
        if (count && (x<=0 || floor(x)!=x || !integral_operand(d,value,lookup,ctx)))
            message="COUNT requires a positive integer";
        else if (step && (x<0 || floor(x)!=x || !integral_operand(d,value,lookup,ctx)))
            message="MINSTEP requires a nonnegative integer";
        else if (x<0) message="DISTANCE must be nonnegative";
        else continue;
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
    }
}

void validate_pex_reduce_via(Doc *d,V *n,int kind) {
    (void)kind;
    check_values(d,n,NULL,NULL,NULL);
}

void validate_pex_reduce_via_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    check_values(d,n,lookup,visit,ctx);
}

typedef struct {
    PPIndex *guards;
    PPPath *power,*ground;
} Supplies;

static void collect_names(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    (void)certain;
    if (!is_node(n,N_Directive)) return;
    const V *words=get(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"LVS") ||
        !equals(svrf_text(svrf_at(words,2)),"NAME") || !svrf_count(get(n,"arguments"))) return;
    Supplies *s=ctx;
    Str kind=svrf_text(svrf_at(words,1));
    if (equals(kind,"POWER")) pp_remember(s->guards,&s->power,region);
    if (equals(kind,"GROUND")) pp_remember(s->guards,&s->ground,region);
}

static void check_supplies(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_reduce_via_head(n)!=VIA_RESISTANCE) return;
    Supplies *s=ctx;
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) continue;
        Str key=svrf_text(get(arg,"kind"));
        int power=equals(key,"POWERNETS");
        if (!power && !equals(key,"GROUNDNETS")) continue;
        int level=pp_coverage(s->guards,power ? s->power : s->ground,region);
        if (level<2) result_config_note(d,arg,"semantic.pex.supply_names",
            power ? "POWERNETS requires LVS POWER NAME" : "GROUNDNETS requires LVS GROUND NAME",certain && !level);
    }
}

void check_pex_reduce_via(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Supplies supplies={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_names,&supplies);
    pp_visit_configuration(d,statements,guards,root,check_supplies,&supplies);
}
