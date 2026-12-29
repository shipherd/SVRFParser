#include "measurement_fields.h"
#include "typed_directives.h"

enum {
    ACTUAL_KEY=1, CONTEXT_KEY, ESTIMATE_KEY, MODE_KEY, WINDOW_KEY,
    STEP_KEY, CENTER_KEY, TRUNCATE_KEY, BACKUP_KEY, WRAP_KEY, YES_KEY, NO_KEY
};
static const char *const keys[]={
    "ACTUAL","CONTEXT","ESTIMATE","MODE","WINDOW","STEP","CENTER",
    "TRUNCATE","BACKUP","WRAP","YES","NO",NULL
};

int pex_density_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"DENSITY");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag t=p->t[i].tag;
    return t==T_END || t==T_PP || t==T_AT || at(p,i,"}") || field_definition(p,i) ||
           infix_at(p,i) || (t==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void bad_field(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    /* Do not complete a dangling qualifier with the next row's definition. */
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR))
        for (size_t j=nonl(p,i+1);at(p,j,":") || at(p,j,"::");j=nonl(p,j+2))
            if (!part(p,j+1)) bad_field(p,j,"Expected a qualified name");
    return i;
}

static int key_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && !infix_at(p,i) ? k : 0;
}

static V *density_name(Parser *p,size_t i,size_t end) {
    p->i=end;
    Str name=pack(p,i,end,0,1,1);
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,name),i);
    V *value=spelled_str(p->d,name,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str name=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(name.data,':',name.size))
            field((V *)v,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *density_scalar(Parser *p,int positional) {
    size_t i=peek_field(p),end=measure_scalar_end(p,i,reserved);
    /* Guard the RHS of an operator on a continuation line before parsing it. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) bad_field(p,i,"Expected a numeric density parameter");
    if (p->t[i].tag==T_ID && end>i+1 && end==name_end(p,i))
        return density_name(p,i,end);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            bad_field(p,i,"Expected a numeric density parameter");
    }
    /* Signs delimit adjacent dimensions, not a single sum. */
    V *value=measure_arg(p,keys,SCALAR,positional ? 36 : 35,MEASURE_NUMERIC,"PEX DENSITY","a numeric parameter");
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static int mode_key(int k) {
    return k==TRUNCATE_KEY || k==BACKUP_KEY || k==WRAP_KEY || k==CONTEXT_KEY;
}

static V *choice(Parser *p,int actual) {
    size_t i=peek_field(p);
    int k=key_at(p,i);
    if (actual ? (k!=YES_KEY && k!=NO_KEY) : !mode_key(k))
        bad_field(p,i,actual ? "Expected YES or NO" : "Expected a density mode");
    p->i=i+1;
    V *args=list(p->d);
    if (k==CONTEXT_KEY) {
        size_t j=peek_field(p);
        if (key_at(p,j)==CENTER_KEY) {
            p->i=j+1;
            add(p->d,args,measure_option(p,"CENTER",list(p->d),j));
        }
    }
    return measure_option(p,keys[k-1],args,i);
}

static V *density_window(Parser *p,size_t i) {
    Doc *d=p->d;
    V *args=list(d);
    p->i=i+1;
    add(d,args,density_scalar(p,1));
    size_t j=peek_field(p);
    while (svrf_count(args)<3 && !key_at(p,j) && !boundary(p,j)) {
        add(d,args,density_scalar(p,1));
        j=peek_field(p);
    }
    if (key_at(p,j)==STEP_KEY) {
        V *step=list(d);
        p->i=j+1;
        add(d,step,density_scalar(p,1));
        add(d,step,density_scalar(p,1));
        add(d,args,measure_option(p,"STEP",step,j));
        j=peek_field(p);
    }
    if (mode_key(key_at(p,j))) add(d,args,choice(p,0));
    return measure_option(p,"WINDOW",args,i);
}

void parse_pex_density(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i=peek_field(p);
    if (key_at(p,i)!=MODE_KEY) {
        if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || key_at(p,i) || boundary(p,i))
            bad_field(p,i,"Expected an LVS layer name or MODE");
        add(d,args,density_name(p,i,name_end(p,i)));
        i=peek_field(p);
    }
    int k=key_at(p,i);
    if (k<ACTUAL_KEY || k>WINDOW_KEY) bad_field(p,i,"Expected a PEX DENSITY selector");
    if (k==WINDOW_KEY) {
        do {
            add(d,args,density_window(p,i));
            i=peek_field(p);
        } while (key_at(p,i)==WINDOW_KEY);
    } else {
        V *values=list(d);
        p->i=i+1;
        if (k==ACTUAL_KEY || k==MODE_KEY) add(d,values,choice(p,k==ACTUAL_KEY));
        else add(d,values,density_scalar(p,0));
        add(d,args,measure_option(p,keys[k-1],values,i));
        i=peek_field(p);
    }
    if (!boundary(p,i)) bad_field(p,i,"Unexpected field in PEX DENSITY");
    p->window=outer;
}

static void invalid(Doc *d,V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static Str layer_text(V *layer) {
    return svrf_text(get(layer,is_node(layer,N_StringLiteral) ? "value" : "name"));
}

static void check_option(Doc *d,V *option,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *values=get(option,"arguments");
    Str key=svrf_text(get(option,"kind"));
    for (size_t i=0;i<svrf_count(values);i++) {
        V *value=(V *)svrf_at(values,i);
        if (is_node(value,N_GeometryOption)) {
            if (equals(svrf_text(get(value,"kind")),"STEP")) check_option(d,value,lookup,visit,ctx);
            continue;
        }
        if (visit) visit(ctx,value);
        if (is_node(value,N_NumberLiteral) != (visit==NULL)) continue;
        double x;
        int fraction=equals(key,"ESTIMATE") || (i==2 && equals(key,"WINDOW"));
        int bounded=fraction || equals(key,"CONTEXT");
        if (!(bounded ? checked_finite_scalar : checked_scalar)(d,value,&x,lookup,ctx)) continue;
        int above=x>1 || (bounded && x==1 && unit_sides(d,value,lookup,ctx)==SCALAR_ABOVE_ONE);
        if (fraction) {
            if (x<0 || above) invalid(d,value,"Expected a fraction from 0 to 1");
        } else if (equals(key,"CONTEXT")) {
            if (x<=0 || above) invalid(d,value,"Expected a positive density no greater than 1");
        } else if (x<=0) invalid(d,value,"Expected a positive window dimension or step");
    }
}

void validate_pex_density(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    if (svrf_count(args)<2) return;
    V *layer=(V *)svrf_at(args,0);
    if (!layer_text(layer).size) invalid(d,layer,"Expected a nonempty LVS layer name");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *option=(V *)svrf_at(args,i);
        V *values=get(option,"arguments");
        if (svrf_count(args)>2 && (svrf_count(values)<3 || is_node(svrf_at(values,2),N_GeometryOption)))
            diagnostic(d,"semantic.directive.argument_shape",lit("Repeated windows need both dimensions and a weight"),
                       SVRF_ERROR,svrf_node_span(option));
        check_option(d,option,NULL,NULL,NULL);
    }
}

void validate_pex_density_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++)
        check_option(d,(V *)svrf_at(args,i),lookup,visit,ctx);
}

typedef struct LayerEntry {
    struct LayerEntry *next;
    Str name;
    PPPath *seen;
} LayerEntry;
typedef struct {
    PPIndex *guards;
    size_t capacity;
    LayerEntry **buckets;
} ActualLayers;

static void check_actual(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_density_head(n)) return;
    V *args=get(n,"arguments");
    if (svrf_count(args)!=2 || !equals(svrf_text(svrf_field(svrf_at(args,1),"kind")),"ACTUAL")) return;
    Str name=upper(d,layer_text((V *)svrf_at(args,0)));
    if (!name.size) return;
    ActualLayers *layers=ctx;
    LayerEntry **slot=layers->buckets+str_hash(name)%layers->capacity;
    while (*slot && !equal((*slot)->name,name)) slot=&(*slot)->next;
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(LayerEntry){.name=name};
    }
    int level=pp_coverage(layers->guards,(*slot)->seen,region);
    if (level) result_config_note(d,n,"semantic.pex.duplicate_density_actual",
                                  "Repeated PEX DENSITY ACTUAL for this layer",level==2);
    pp_remember(layers->guards,&(*slot)->seen,region);
}

void check_pex_density(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    ActualLayers layers={.guards=guards,.capacity=svrf_count(statements)+64};
    layers.buckets=alloc_array(d,layers.capacity,sizeof(*layers.buckets));
    memset(layers.buckets,0,layers.capacity*sizeof(*layers.buckets));
    pp_visit_configuration(d,statements,guards,root,check_actual,&layers);
}
