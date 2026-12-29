#include "connectivity.h"
#include "directive_scalars.h"
#include "macro_numbers.h"
#include "typed_directives.h"
#include <math.h>

enum { LAYERS=1, NUMBER, SCOPE };
static const char *const forms[]={"LAYERS","NUMBER","SCOPE",NULL};
static const char *const scopes[]={"GLOBAL","LOCAL",NULL};
static const char *const layers[]={"EDGE","ERROR","GLOBAL","LOCAL","NODAL","ORIGINAL","POLYGON",NULL};
static const char *const numbers[]={"POSITIVE","NONNEGATIVE","NONZERO","INTEGER","GRID",NULL};

int dfm_assert_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"ASSERT");
}

static int infix(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static size_t field_end(const Parser *p,size_t i) {
    size_t end=i+1;
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR))
        while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int boundary(const Parser *p,size_t i,int in_field) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_ID || tag==T_STR) {
        size_t end=field_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
    }
    return !at(p,i,"[") && scalar_boundary(p,i,in_field);
}

static size_t recovery_end(const Parser *p,size_t end) {
    while (!boundary(p,end,0)) {
        if (p->t[end].tag==T_ID || p->t[end].tag==T_STR) {
            /* A qualified suffix cannot start a statement. */
            end=field_end(p,end)-1;
        } else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            /* A definition inside a closed group is not a recovery point. */
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        }
        end=nonl(p,end+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,size_t end,const char *message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,end);
    syntax_at(p,i,lit(message));
}

static V *flag(Parser *p,size_t i,const char *key) {
    p->i=i+1;
    return measure_option(p,key,list(p->d),i);
}

static V *restrictions(Parser *p,size_t start,const char *const choices[]) {
    size_t i=nonl(p,start+1);
    unsigned seen=0;
    V *items=list(p->d);
    while (!seen || !at(p,i,"]")) {
        int k=measure_key(p,i,choices);
        if (!k || (seen&(1u<<k))) {
            /* Ignore any assignments inside a malformed but closed group. */
            size_t close=closing_bracket(p,start);
            issue(p,i,close<p->limit ? nonl(p,close+1) : i,"Expected a DFM ASSERT restriction");
        }
        seen|=1u<<k;
        add(p->d,items,flag(p,i,choices[k-1]));
        i=nonl(p,p->i);
    }
    p->i=i+1;
    return measure_item(p,N_BracketExpr,"items",items,start);
}

static V *name_field(Parser *p,size_t i,size_t end) {
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1);
    V *name=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",name,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,forms) ||
           measure_key(p,i,numbers) || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Span span=svrf_node_span(v);
        Str raw_name=svrf_source(ctx,span);
        if (raw_name.size)
            field((V *)v,"name",spelled_str(ctx,svrf_text(svrf_field(v,"name")),raw_name,span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *number_argument(Parser *p,size_t end) {
    Handler h,*parent=p->handler;
    if (parent) {
        p->handler=&h;
        if (setjmp(h.jump)) {
            p->handler=parent;
            /* A failed group can still have more operands before the next statement. */
            p->window.claimed=p->recovery_stop=recovery_end(p,nonl(p,end));
            if (p->i>p->recovery_stop) p->i=p->recovery_stop;
            longjmp(parent->jump,1);
        }
    }
    V *value=measure_arg(p,numbers,SCALAR,35,MEASURE_NUMERIC,"DFM ASSERT NUMBER","a numeric expression");
    p->handler=parent;
    return value;
}

static V *number_field(Parser *p,size_t i,size_t tail) {
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,i,"Expected a numeric expression in DFM ASSERT");
    size_t depth=0;
    for (size_t j=i,previous=i;j<end;j++) {
        if (p->t[j].tag==T_NL) continue;
        if (at(p,j,"(")) {
            /* A function-like namespace does not own a separate group. */
            if (!depth && j>=i+3 && (at(p,j-2,":") || at(p,j-2,"::")) &&
                p->t[j-1].b.byte!=p->t[j].a.byte) {
                end=j;
                break;
            }
            depth++;
        } else if (at(p,j,")")) {
            depth--;
        } else if (at(p,j,"[") || (depth && p->t[j].tag==T_ID && has(p,j,F_MODIFIER_STARTERS|F_DRC_MODIFIER) &&
                   (part(p,previous) || at(p,previous,")")))) {
            issue(p,j,i,"Expected a numeric expression in DFM ASSERT");
        } else if (j>i && (p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
                   !at(p,j-1,"::") && reserved(p,j)) {
            issue(p,i,i,"Expected a numeric expression in DFM ASSERT");
        }
        previous=j;
    }
    if (end==tail && p->t[i].tag==T_ID) return name_field(p,i,end);
    V *value=number_argument(p,end);
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_dfm_assert(Parser *p,V *n,int kind,const char *command) {
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    (void)kind; (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t first=nonl(p,p->i);
    int form=measure_key(p,first,forms);
    if (!form || infix(p,first)) issue(p,first,first,"Expected LAYERS, NUMBER or SCOPE in DFM ASSERT");
    p->i=first+1;
    size_t i=nonl(p,p->i);
    V *args=list(p->d);
    if (form==SCOPE) {
        int mode=measure_key(p,i,scopes);
        if (!mode || infix(p,i)) issue(p,i,i,"Expected GLOBAL or LOCAL in DFM ASSERT SCOPE");
        add(p->d,args,flag(p,i,scopes[mode-1]));
        i=nonl(p,p->i);
        if (!boundary(p,i,0)) issue(p,i,i,"Unexpected field after DFM ASSERT SCOPE");
    } else {
        if (at(p,i,"[")) {
            add(p->d,args,restrictions(p,i,form==LAYERS ? layers : numbers));
            i=nonl(p,p->i);
        }
        /* Only the first number is required. Later inputs can start an infix operation. */
        if (boundary(p,i,form==NUMBER))
            issue(p,i,i,form==LAYERS ? "Missing operand in DFM ASSERT LAYERS" : "Missing operand in DFM ASSERT NUMBER");
        do {
            size_t tail=field_end(p,i);
            if ((p->t[i].tag==T_ID || p->t[i].tag==T_STR) && (at(p,tail,":") || at(p,tail,"::")))
                issue(p,tail,tail,"Incomplete qualified name");
            if (form==LAYERS) {
                if ((p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || measure_key(p,i,forms) || measure_key(p,i,layers))
                    issue(p,i,i,"Expected a layer name in DFM ASSERT LAYERS");
                add(p->d,args,name_field(p,i,tail));
            } else add(p->d,args,number_field(p,i,tail));
            i=nonl(p,p->i);
        } while (!boundary(p,i,0));
    }
    add(p->d,get(n,"arguments"),measure_option(p,forms[form-1],args,first));
    p->window=outer;
}

static V *item(V *args,size_t i) { return (V *)svrf_at(args,i); }
static Str key(V *v) { return svrf_text(get(v,"kind")); }
static V *clause(V *n) { return item(get(n,"arguments"),0); }
static V *operands(V *n) { return get(clause(n),"arguments"); }
static size_t first_operand(V *args) { return is_node(item(args,0),N_BracketExpr) ? 1 : 0; }

static int restricted(V *args,const char *name) {
    if (!first_operand(args)) return 0;
    V *items=get(item(args,0),"items");
    for (size_t i=0;i<svrf_count(items);i++) if (equals(key(item(items,i)),name)) return 1;
    return 0;
}

static void report(Doc *d,V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_node_span(site));
}

void validate_dfm_assert(Doc *d,V *n,int kind) {
    (void)kind;
    if (!equals(key(clause(n)),"LAYERS")) return;
    V *args=operands(n);
    for (size_t i=first_operand(args);i<svrf_count(args);i++) {
        V *v=item(args,i);
        if (is_node(v,N_StringLiteral) && !svrf_text(get(v,"value")).size)
            report(d,v,"semantic.directive.invalid_value","Expected a nonempty layer name");
    }
}

static void check_layer(Doc *d,V *args,V *arg,GridLookup layer,void *ctx) {
    if (!first_operand(args)) return;
    GridKind k=layer(ctx,arg);
    if (k!=GRID_UNKNOWN && ((restricted(args,"EDGE") && k!=GRID_EDGE) ||
        (restricted(args,"ERROR") && k!=GRID_ERROR) ||
        (restricted(args,"ORIGINAL") && k!=GRID_ORIGINAL) ||
        (restricted(args,"POLYGON") && k!=GRID_ORIGINAL && k!=GRID_POLYGON)))
        report(d,arg,"semantic.dfm_assert.layer","Layer does not meet DFM ASSERT restrictions");
}

int dfm_assert_only(V *macro) {
    V *body=get(macro,"body");
    for (size_t i=0;i<svrf_count(body);i++) {
        V *stmt=item(body,i);
        if (!is_node(stmt,N_Directive) || !dfm_assert_head(stmt)) return 0;
    }
    return svrf_count(body)!=0 && distinct_macro_params(macro);
}

static void check_number(Doc *d,V *args,V *expr,V *site,double x,ScalarLookup lookup,void *ctx,const DatabaseScale *scale) {
    if ((restricted(args,"POSITIVE") && x<=0) || (restricted(args,"NONNEGATIVE") && x<0) ||
        (restricted(args,"NONZERO") && x==0) ||
        (restricted(args,"INTEGER") && (floor(x)!=x || !integral_operand(d,expr,lookup,ctx))) ||
        (restricted(args,"GRID") && off_database_grid(x,scale,expr,site)))
        report(d,site,"semantic.dfm_assert.number","Number does not meet DFM ASSERT restrictions");
}

static int actual_number(MacroScalars *b,V *actual,double *x) {
    Doc *d=b->inputs.d;
    if (is_node(actual,N_StringLiteral)) {
        report(d,actual,"semantic.dfm_assert.number","Expected a numeric argument for DFM ASSERT NUMBER");
        return SCALAR_UNKNOWN;
    }
    V *expr=is_node(actual,N_LayerRef) ? actual : macro_numeric_argument(d,actual);
    if (!expr) return SCALAR_UNKNOWN; /* Ordinary macro validation owns malformed expressions. */
    b->visit(b->ctx,expr);
    /* Do not bind names inside the actual, even when they match a formal. */
    if (!checked_finite_scalar(d,expr,x,b->caller,b->ctx)) return SCALAR_UNKNOWN;
    if (floor(*x)==*x && !integral_operand(d,expr,b->caller,b->ctx)) return SCALAR_FRACTION;
    return SCALAR_KNOWN;
}

unsigned char *validate_dfm_assert_call(Doc *d,V *macro,V *call,ScalarLookup lookup,GridLookup layer,
                                        void (*scalar)(void *,V *),void (*visit)(void *,V *),void *ctx,const DatabaseScale *scale) {
    V *body=get(macro,"body");
    MacroScalars b={.inputs=macro_bindings(d,macro,call),.caller=lookup,.visit=scalar,.read=actual_number,.ctx=ctx};
    if (!svrf_count(b.inputs.args)) return NULL;
    for (size_t i=0;i<svrf_count(body);i++) {
        V *stmt=item(body,i);
        Str form=key(clause(stmt));
        if (equals(form,"SCOPE")) continue;
        V *args=operands(stmt);
        for (size_t j=first_operand(args);j<svrf_count(args);j++) {
            V *expr=item(args,j);
            if (equals(form,"NUMBER")) {
                double x;
                V *site=macro_bound_number(&b,expr,&x);
                if (site) check_number(d,args,expr,site,x,macro_bound_scalar,&b,scale);
                continue;
            }
            V *value=macro_actual(&b.inputs,expr);
            if (!value) continue;
            if (!is_node(value,N_LayerRef) && !is_node(value,N_StringLiteral)) {
                if (macro_numeric_argument(d,value))
                    report(d,value,"semantic.dfm_assert.layer","Expected a layer name for DFM ASSERT LAYERS");
                continue;
            }
            if (is_node(value,N_StringLiteral) && !svrf_text(get(value,"value")).size) {
                report(d,value,"semantic.directive.invalid_value","Expected a nonempty layer name");
                continue;
            }
            visit(ctx,value);
            check_layer(d,args,value,layer,ctx);
        }
    }
    return b.inputs.checked;
}

void validate_dfm_assert_scalars(Doc *d,V *n,ScalarLookup lookup,GridLookup layer,
                                 void (*visit)(void *,V *),void *ctx,const DatabaseScale *scale) {
    V *args=operands(n);
    Str form=key(clause(n));
    if (equals(form,"NUMBER")) {
        for (size_t i=first_operand(args);i<svrf_count(args);i++) {
            V *expr=item(args,i);
            double x;
            visit(ctx,expr);
            if (checked_finite_scalar(d,expr,&x,lookup,ctx))
                check_number(d,args,expr,expr,x,lookup,ctx,scale);
        }
    } else if (equals(form,"LAYERS") && first_operand(args)) {
        for (size_t i=1;i<svrf_count(args);i++) check_layer(d,args,item(args,i),layer,ctx);
    }
}

typedef struct Use {
    struct Use *next;
    V *site,*rule;
    PPRegion *region;
    Str id;
    int global,local,nodal,scalar;
} Use;

typedef struct Definition {
    struct Definition *next;
    Str id;
    V *rule;
    PPPath *original,*derived,*variables;
} Definition;

typedef struct Connection {
    struct Connection *next;
    V *node;
    PPRegion *region;
} Connection;

typedef struct ScopeRule {
    struct ScopeRule *next;
    Str id;
    PPPath *required[2];
    V *macro;
    size_t definitions;
} ScopeRule;

typedef struct {
    PPIndex *guards;
    V *rule;
    Use *uses,*last_use;
    size_t count,variables;
    Definition **table;
    ConnectLayers *network;
    Connection *connections;
    PPPath *opaque;
    ScopeRule **requirements;
    size_t slots;
    PPRegion *root;
    int has_bindings;
} Assertions;

static ScopeRule *scope_rule(Doc *d,Assertions *s,V *n,int create) {
    if (!s->requirements) {
        if (!create) return NULL;
        s->requirements=alloc_array(d,s->slots,sizeof(*s->requirements));
        for (size_t i=0;i<s->slots;i++) s->requirements[i]=NULL;
    }
    Str id=upper(d,svrf_text(get(n,"name")));
    size_t slot=(size_t)str_hash(id)%s->slots;
    for (ScopeRule *v=s->requirements[slot];v;v=v->next)
        if (equal(v->id,id)) return v;
    if (!create) return NULL;
    ScopeRule *v=alloc_mem(d,sizeof(*v));
    *v=(ScopeRule){.next=s->requirements[slot],.id=id};
    s->requirements[slot]=v;
    return v;
}

static Definition *definition(Doc *d,Assertions *s,Str id,V *rule,int create) {
    size_t slot=(size_t)(str_hash(id)^(rule ? svrf_node_span(rule).begin.byte : 0))%s->count;
    for (Definition *v=s->table[slot];v;v=v->next)
        if (v->rule==rule && equal(v->id,id)) return v;
    if (!create) return NULL;
    Definition *v=alloc_mem(d,sizeof(*v));
    *v=(Definition){.next=s->table[slot],.id=id,.rule=rule};
    s->table[slot]=v;
    return v;
}

static void remember_use(Doc *d,Assertions *s,Use use) {
    use.id=layer_operand_key(d,use.site).name;
    if (!use.id.size) return;
    use.rule=s->rule;
    Use *u=alloc_mem(d,sizeof(*u));
    *u=use;
    if (s->last_use) s->last_use->next=u;
    else s->uses=u;
    s->last_use=u;
}

typedef struct { Doc *d; Assertions *s; PPRegion *region; } NumberUses;
static svrf_visit number_reference(void *ctx,const V *ref) {
    NumberUses *n=ctx;
    if (is_node(ref,N_LayerRef))
        remember_use(n->d,n->s,(Use){.site=(V *)ref,.region=n->region,.scalar=1});
    return SVRF_VISIT_CHILDREN;
}
static void remember_number(void *ctx,V *actual,size_t index) {
    NumberUses *n=ctx;
    (void)index;
    if (is_node(actual,N_LayerRef)) number_reference(ctx,actual);
    else if (is_node(actual,N_MacroNumericArgument) && svrf_walk(actual,number_reference,ctx)==SVRF_NO_MEMORY)
        longjmp(n->d->failure,SVRF_NO_MEMORY);
}

static void remember_layers(Doc *d,Assertions *s,V *args,PPRegion *r,MacroBindings *bindings) {
    int global=restricted(args,"GLOBAL"),local=restricted(args,"LOCAL"),nodal=restricted(args,"NODAL");
    if (!global && !local && !nodal) return;
    if (nodal && !s->network) s->network=connect_layers_new(d,s->guards);
    for (size_t i=first_operand(args);i<svrf_count(args);i++) {
        V *arg=item(args,i);
        if (bindings) {
            arg=macro_actual(bindings,arg);
            if (!is_node(arg,N_LayerRef) && !is_node(arg,N_StringLiteral)) continue;
        }
        remember_use(d,s,(Use){.site=arg,.region=r,.global=global,.local=local,.nodal=nodal});
    }
}

static void collect_uses(Doc *d,V *n,PPRegion *r,int certain,void *ctx) {
    Assertions *s=ctx;
    if (!certain) return;
    if (!s->rule && is_node(n,N_RuleCheckBlock)) {
        s->rule=n;
        pp_visit_configuration(d,get(n,"body"),s->guards,r,collect_uses,s);
        s->rule=NULL;
    } else if (!s->rule && is_node(n,N_DMacro)) {
        /* A direct call has the caller's scope, not the definition's. */
        V *body=get(n,"body");
        ScopeRule *v=scope_rule(d,s,n,1);
        v->definitions++;
        v->macro=v->definitions==1 && r==s->root && dfm_assert_only(n) ? n : NULL;
        if (v->macro) s->has_bindings=1;
        for (size_t i=0;i<svrf_count(body);i++) {
            V *stmt=item(body,i);
            /* Prepare connectivity before visiting any calls or layer declarations. */
            if (v->macro && !s->network && restricted(operands(stmt),"NODAL"))
                s->network=connect_layers_new(d,s->guards);
            if (is_node(stmt,N_Directive) && dfm_assert_head(stmt) && equals(key(clause(stmt)),"SCOPE")) {
                int local=equals(key(item(operands(stmt),0)),"LOCAL");
                pp_remember(s->guards,&v->required[local],r);
            }
        }
    } else if (is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment)) {
        s->count++;
    } else if (is_node(n,N_VariableDef)) {
        s->variables++;
    } else if (is_node(n,N_Directive) && dfm_assert_head(n)) {
        Str form=key(clause(n));
        V *args=operands(n);
        if (equals(form,"SCOPE")) {
            V *v=item(args,0);
            if (equals(key(v),"LOCAL")!=(s->rule!=NULL))
                report(d,v,"semantic.dfm_assert.scope","Calling scope does not meet DFM ASSERT");
        } else if (equals(form,"LAYERS")) {
            remember_layers(d,s,args,r,NULL);
        }
    }
}

static void collect_layers(Doc *d,V *n,PPRegion *r,int certain,void *ctx) {
    Assertions *s=ctx;
    if (!certain) return;
    if (is_node(n,N_MacroCall) && equals(key(n),"CMACRO")) {
        ScopeRule *v=scope_rule(d,s,n,0);
        if (v && pp_coverage(s->guards,v->required[s->rule==NULL],r)==2)
            report(d,n,"semantic.dfm_assert.scope","Calling scope does not meet DFM ASSERT");
        if (v && v->macro && svrf_count(get(v->macro,"params"))==svrf_count(get(n,"arguments"))) {
            V *body=get(v->macro,"body");
            MacroBindings bindings=macro_bindings(d,v->macro,n);
            NumberUses uses={d,s,r};
            for (size_t i=0;i<svrf_count(body);i++) {
                V *stmt=item(body,i),*args=operands(stmt);
                if (equals(key(clause(stmt)),"LAYERS"))
                    remember_layers(d,s,args,r,&bindings);
                else if (s->table && equals(key(clause(stmt)),"NUMBER"))
                    for (size_t j=first_operand(args);j<svrf_count(args);j++)
                        macro_inputs(&bindings,item(args,j),remember_number,&uses);
            }
            return;
        }
    }
    if (!s->rule && is_node(n,N_RuleCheckBlock)) {
        s->rule=n;
        pp_visit_configuration(d,get(n,"body"),s->guards,r,collect_layers,s);
        s->rule=NULL;
    } else if (s->table && s->has_bindings && is_node(n,N_VariableDef)) {
        Definition *v=definition(d,s,upper(d,svrf_text(get(n,"name"))),NULL,1);
        pp_remember(s->guards,&v->variables,r);
    } else if (s->table && (is_node(n,N_LayerDef) || is_node(n,N_LayerAssignment))) {
        int original=is_node(n,N_LayerDef);
        Definition *v=definition(d,s,upper(d,svrf_text(get(n,"name"))),s->rule,1);
        pp_remember(s->guards,original ? &v->original : &v->derived,r);
        if (s->network && !s->rule) {
            if (original) connect_layers_alias(s->network,n,r);
            else connect_layers_copy(s->network,n,r);
        }
    } else if (s->network && is_node(n,N_Connect)) {
        Connection *c=alloc_mem(d,sizeof(*c));
        *c=(Connection){s->connections,n,r};
        s->connections=c;
    } else if (s->network && (is_node(n,N_Include) || is_node(n,N_MacroCall) || is_node(n,N_EncryptedBlock) ||
                             is_node(n,N_TvfScript) || is_node(n,N_ErrorNode))) {
        pp_remember(s->guards,&s->opaque,r);
    }
}

void check_dfm_assert(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Assertions s={.guards=guards,.slots=svrf_count(statements)+1,.root=root};
    pp_visit_configuration(d,statements,guards,root,collect_uses,&s);
    if ((!s.uses || !s.count) && !s.requirements) return;
    if ((s.uses || s.has_bindings) && s.count) {
        if (s.has_bindings) s.count+=s.variables;
        s.table=alloc_array(d,s.count,sizeof(*s.table));
        for (size_t i=0;i<s.count;i++) s.table[i]=NULL;
    }
    pp_visit_configuration(d,statements,guards,root,collect_layers,&s);
    if (!s.table) return;
    if (s.network) {
        connect_layers_project(s.network);
        /* Track all participants, not just upper SCONNECT inputs. */
        for (Connection *c=s.connections;c;c=c->next) {
            V *args=get(c->node,"layers"),*via=get(c->node,"via_layer");
            for (size_t i=0;i<svrf_count(args);i++)
                connect_layers_input(s.network,item(args,i),c->region,0,1);
            if (via) connect_layers_input(s.network,via,c->region,0,1);
        }
        connect_layers_prepare(s.network,s.opaque,1);
    }
    for (Use *u=s.uses;u;u=u->next) {
        Definition *v=u->rule ? definition(d,&s,u->id,u->rule,0) : NULL;
        Definition *global=definition(d,&s,u->id,NULL,0);
        /* Rules can shadow layers but share the deck's variable namespace. */
        if (u->scalar && global && pp_reachable(global->variables,u->region)) continue;
        if (!v || (!pp_reachable(v->original,u->region) && !pp_reachable(v->derived,u->region)))
            v=global;
        if (!v) continue;
        int original=pp_coverage(guards,v->original,u->region)==2;
        if (!original && pp_coverage(guards,v->derived,u->region)!=2) continue;
        if (u->scalar) {
            report(d,u->site,"semantic.dfm_assert.number","Expected a numeric argument for DFM ASSERT NUMBER");
            continue;
        }
        if ((u->local && (original || !v->rule)) || (u->global && (original || v->rule)))
            report(d,u->site,"semantic.dfm_assert.layer_scope","Expected a derived layer in the specified scope");
        if (u->nodal) {
            V *name=get(u->site,is_node(u->site,N_StringLiteral) ? "value" : "name");
            if (!connect_layers_upper(s.network,name,u->region))
                report(d,u->site,"semantic.dfm_assert.nodal","Expected a connectivity layer");
        }
    }
}
