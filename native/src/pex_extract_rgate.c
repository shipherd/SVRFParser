#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { K_ALL=1, K_DELTA, K_SINGLE, K_DOUBLE, K_VGDELTA, K_NEGATIVE, K_POSITIVE, K_NO };
static const char *const keys[]={"ALL","DELTA","SINGLE","DOUBLE","VGDELTA","NEGATIVE","POSITIVE","NO",NULL};

int pex_extract_rgate_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"EXTRACT") && equals(svrf_text(svrf_at(words,2)),"RGATE");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,nonl(p,op+1));
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int value) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end) &&
               !(value && prefix_operation(p,end));
    }
    Tag tag=p->t[i].tag;
    if (!part(p,i)) return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) || (tag==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) && !(value && prefix_operation(p,end));
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *name_field(Parser *p,size_t i) {
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name");
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated name");
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1);
    V *value=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static V *flag(Parser *p,size_t i,int key) {
    p->i=i+1;
    return measure_option(p,keys[key-1],list(p->d),i);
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

static V *scalar_field(Parser *p,size_t i,int factor) {
    size_t tail=SIZE_MAX;
    if (p->t[i].tag==T_ID) {
        tail=local_name_end(p,i);
        if (at(p,tail,":") || at(p,tail,"::")) issue(p,tail,"Incomplete qualified name");
    }
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,"Expected a numeric RGATE operand");
    if (end==tail) return name_field(p,i);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j)) issue(p,i,"Expected a numeric RGATE operand");
        quoted|=p->t[j].tag==T_STR;
    }
    /* Stop before a separately signed scale, not before an earlier sum. */
    V *value=measure_arg(p,keys,SCALAR,factor ? 36 : 35,MEASURE_NUMERIC,"RGATE","a numeric operand");
    while (factor) {
        size_t j=nonl(p,p->i);
        if ((!at(p,j,"+") && !at(p,j,"-")) ||
            ((p->t[j-1].tag==T_NL || p->t[j-1].b.byte<p->t[j].a.byte) &&
             p->t[j].b.byte==p->t[j+1].a.byte)) break;
        p->i=j+1;
        V *right=measure_arg(p,keys,SCALAR,36,MEASURE_NUMERIC,"RGATE","a numeric operand");
        V *sum=measure_item(p,N_BinaryOp,"op",strv(p->d,spelling(p,j)),i);
        field(sum,"left",value);
        field(sum,"right",right);
        value=sum;
    }
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_pex_extract_rgate(Parser *p,V *n,int kind,const char *command) {
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (!boundary(p,i,1)) {
        int key=measure_key(p,i,keys);
        if (key) {
            if (!svrf_count(args) && key==K_ALL) {
                add(p->d,args,flag(p,i,key));
                i=nonl(p,p->i);
            }
            break;
        }
        if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) issue(p,i,"Expected a gate layer name");
        add(p->d,args,name_field(p,i));
        i=nonl(p,p->i);
    }
    if (!svrf_count(args)) issue(p,i,"Expected ALL or a gate layer name");

    /* A polarity without DELTA opens the same model slot. */
    const unsigned delta=(1u<<K_DELTA)|(1u<<K_NEGATIVE)|(1u<<K_POSITIVE);
    unsigned remaining=delta|(1u<<K_SINGLE)|(1u<<K_DOUBLE)|(1u<<K_VGDELTA);
    int key;
    while ((key=measure_key(p,i,keys)) && (remaining&(1u<<key)) && !boundary(p,i,1)) {
        remaining&=~((delta&(1u<<key)) ? delta : (1u<<key));
        p->i=i+1;
        size_t j=nonl(p,p->i);
        V *values=list(p->d);
        int mode=measure_key(p,j,keys);
        if (key==K_SINGLE || key==K_DOUBLE) {
            if (!mode && !boundary(p,j,1)) {
                add(p->d,values,scalar_field(p,j,!(remaining&(1u<<K_DELTA))));
                j=nonl(p,p->i);
            }
        } else if ((key==K_DELTA || key==K_VGDELTA) &&
                   (mode==K_POSITIVE || mode==K_NEGATIVE || (key==K_VGDELTA && mode==K_NO)) &&
                   !boundary(p,j,1)) {
            add(p->d,values,flag(p,j,mode));
            j=nonl(p,p->i);
        }
        if (key==K_VGDELTA) remaining=0;
        else if (!(remaining&(1u<<K_DELTA)) && !measure_key(p,j,keys) && !boundary(p,j,1)) {
            add(p->d,values,scalar_field(p,j,0));
            remaining&=1u<<K_VGDELTA;
            j=nonl(p,p->i);
        }
        add(p->d,args,measure_option(p,keys[key-1],values,i));
        i=j;
    }
    if (!boundary(p,i,1)) issue(p,i,"Unexpected field in PEX EXTRACT RGATE");
    p->window=outer;
}

static int delta_model(const V *arg) {
    Str key=svrf_text(svrf_field(arg,"kind"));
    return equals(key,"DELTA") || equals(key,"POSITIVE") || equals(key,"NEGATIVE");
}

static void check_value(Doc *d,V *value,int scale,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && scale && x>=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a negative RGATE scale"),
                   SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_extract_rgate(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    int delta=0,vgdelta=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty gate layer name"),
                       SVRF_ERROR,svrf_value_span(arg));
        delta|=delta_model(arg);
        vgdelta|=equals(svrf_text(svrf_field(arg,"kind")),"VGDELTA");
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i),*values=svrf_field(arg,"arguments");
        for (size_t j=0;j<svrf_count(values);j++) {
            V *value=(V *)svrf_at(values,j);
            if (is_node(value,N_GeometryOption)) continue;
            int scale=j==1 || delta_model(arg);
            if (is_node(value,N_NumberLiteral)) check_value(d,value,scale,NULL,NULL);
            if (vgdelta && (scale || !delta))
                diagnostic(d,"semantic.directive.argument_shape",lit("Unexpected numeric field with VGDELTA"),
                           SVRF_ERROR,svrf_value_span(value));
        }
    }
}

void validate_pex_extract_rgate_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i),*values=svrf_field(arg,"arguments");
        for (size_t j=0;j<svrf_count(values);j++) {
            V *value=(V *)svrf_at(values,j);
            if (is_node(value,N_GeometryOption)) continue;
            visit(ctx,value);
            if (!is_node(value,N_NumberLiteral))
                check_value(d,value,j==1 || delta_model(arg),lookup,ctx);
        }
    }
}

typedef struct { PPIndex *guards; PPPath *seeds; } Models;

static void collect_seed(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Models *models=ctx;
    const V *words=get(n,"keywords");
    if (svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"RESISTANCE") &&
        equals(svrf_text(svrf_at(words,1)),"DEVICE_SEED"))
        pp_remember(models->guards,&models->seeds,region);
}

static void check_gate(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_extract_rgate_head(n)) return;
    Models *models=ctx;
    int level=pp_coverage(models->guards,models->seeds,region);
    if (level) result_config_note(d,n,"semantic.pex.rgate_device_seed",
                                  "PEX EXTRACT RGATE conflicts with RESISTANCE DEVICE_SEED",level==2);
}

void check_pex_extract_rgate(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Models models={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_seed,&models);
    if (models.seeds) pp_visit_configuration(d,statements,guards,root,check_gate,&models);
}
