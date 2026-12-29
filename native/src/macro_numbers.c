#include "macro_numbers.h"

typedef struct Plan Plan;
typedef struct Parent { struct Parent *next; Plan *plan; } Parent;
typedef struct Target { struct Target *next; Plan *plan; MacroGuard *path; PPRegion *region; } Target;
struct NumericCall {
    NumericCall *prev; V *node,*args; Plan *owner; MacroGuard *path; PPRegion *region; Target *targets; int dependent,function;
};
struct Plan {
    Plan *next,*all,*work; V *node; Parent *parents; NumericCall *last; int needed,active,invalid;
};
struct MacroNumbers { Doc *d; PPIndex *guards; Plan **table,*plans,*work,root; Target *enablers; size_t n,cap; int open; };

int signed_macro_literal(Doc *d,V *v) {
    if (!is_node(v,N_UnaryOp)) return 0;
    Str sign=svrf_text(get(v,"op")); V *child=get(v,"operand");
    Str raw=svrf_source(d,svrf_value_span(child));
    return (equals(sign,"+") || equals(sign,"-")) && is_node(child,N_NumberLiteral) && (!raw.size || raw.data[0]!='(');
}
V *macro_numeric_argument(Doc *d,V *arg) {
    if (is_node(arg,N_MacroNumericArgument)) return get(arg,"expression");
    return is_node(arg,N_NumberLiteral) || signed_macro_literal(d,arg) ? arg : NULL;
}
int distinct_macro_params(V *macro) {
    V *params=get(macro,"params");
    for (size_t i=0;i<svrf_count(params);i++) for (size_t j=0;j<i;j++)
        if (equal(svrf_text(svrf_at(params,i)),svrf_text(svrf_at(params,j)))) return 0;
    return 1;
}
static size_t param_index(V *params,Str name) {
    for (size_t i=0;i<svrf_count(params);i++)
        if (equal(name,svrf_text(svrf_at(params,i)))) return i;
    return SIZE_MAX;
}
static size_t formal(const MacroBindings *b,const V *ref) {
    return is_node(ref,N_LayerRef) ? param_index(b->params,svrf_text(svrf_field(ref,"name"))) : SIZE_MAX;
}
MacroBindings macro_bindings(Doc *d,V *macro,V *call) {
    return (MacroBindings){.d=d,.params=get(macro,"params"),.args=get(call,"arguments"),.call=call};
}
V *macro_actual(const MacroBindings *b,const V *ref) {
    size_t i=formal(b,ref);
    return i==SIZE_MAX ? NULL : (V *)svrf_at(b->args,i);
}
static V *merge_site(V *site,V *actual,V *fallback) {
    return site && site!=actual ? fallback : actual;
}
static V *domain_term(V *expr) {
    Str op=svrf_text(get(expr,"op"));
    return is_node(expr,N_BinaryOp) && (equals(op,"/") || equals(op,"%")) ? get(expr,"right") : expr;
}
typedef struct {
    MacroBindings *bindings;
    MacroInput visit;
    void *ctx;
    V *site;
} Inputs;
static svrf_visit input_site(void *ctx,const V *ref) {
    Inputs *in=ctx;
    MacroBindings *b=in->bindings;
    size_t i=formal(b,ref);
    if (i==SIZE_MAX) return SVRF_VISIT_CHILDREN;
    V *actual=(V *)svrf_at(b->args,i);
    in->site=merge_site(in->site,actual,b->call);
    if (in->visit) {
        if (!b->checked) {
            size_t n=svrf_count(b->args);
            b->checked=alloc_mem(b->d,n);
            memset(b->checked,0,n);
        }
        if (!b->checked[i]) {
            b->checked[i]=1;
            in->visit(in->ctx,actual,i);
        }
    }
    return SVRF_VISIT_CHILDREN;
}
V *macro_inputs(MacroBindings *b,V *expr,MacroInput visit,void *ctx) {
    Inputs in={.bindings=b,.visit=visit,.ctx=ctx};
    if (is_node(expr,N_LayerRef)) input_site(&in,expr);
    else if (svrf_walk(expr,input_site,&in)==SVRF_NO_MEMORY) longjmp(b->d->failure,SVRF_NO_MEMORY);
    return in.site;
}
static void read_number(void *ctx,V *actual,size_t i) {
    MacroScalars *b=ctx;
    if (!b->values) {
        size_t n=svrf_count(b->inputs.args);
        b->values=n<=sizeof(b->local)/sizeof(*b->local) ? b->local : alloc_array(b->inputs.d,n,sizeof(*b->values));
    }
    MacroValue *v=b->values+i;
    v->status=b->read(b,actual,&v->x);
}
int macro_bound_scalar(void *ctx,V *ref,double *x) {
    MacroScalars *b=ctx;
    size_t i=formal(&b->inputs,ref);
    if (i==SIZE_MAX) return b->caller(b->ctx,ref,x);
    MacroValue *v=b->values+i;
    if (v->status) *x=v->x;
    return v->status;
}
typedef struct { MacroScalars *b; int failed; } RangeProbe;
static int range_lookup(void *ctx,V *ref,double *x) {
    return macro_bound_scalar(((RangeProbe *)ctx)->b,ref,x);
}
static void range_issue(void *ctx,const char *code,const char *message,V *expr) {
    (void)code; (void)message; (void)expr;
    ((RangeProbe *)ctx)->failed=1;
}
static V *range_term(MacroScalars *b,V *expr) {
    /* Finite checks report the entire operand. Bound the extra work on errors
       even for long left-associated expressions. */
    for (int depth=0;depth<16;depth++) {
        V *first=NULL,*second=NULL;
        if (is_node(expr,N_BinaryOp)) {
            first=get(expr,"left"); second=get(expr,"right");
        } else if (is_node(expr,N_FuncCall)) {
            V *args=get(expr,"args");
            first=(V *)svrf_at(args,0); second=(V *)svrf_at(args,1);
        } else if (is_node(expr,N_UnaryOp)) first=get(expr,"operand");
        else return expr;
        RangeProbe probe={.b=b};
        double x;
        probe_finite_scalar(b->inputs.d,first,&x,range_lookup,range_issue,&probe);
        if (probe.failed) { expr=first; continue; }
        if (second) probe_finite_scalar(b->inputs.d,second,&x,range_lookup,range_issue,&probe);
        if (!probe.failed) return expr;
        expr=second;
    }
    /* Keep deep constant failures at their definition after the probe limit. */
    RangeProbe probe={.b=b};
    double x;
    probe_finite_scalar(b->inputs.d,expr,&x,NULL,range_issue,&probe);
    return probe.failed ? NULL : expr;
}
static void bound_issue(void *ctx,const char *code,const char *message,V *expr) {
    MacroScalars *b=ctx;
    if (!strcmp(code,"semantic.numeric.domain")) expr=domain_term(expr);
    else if (!strcmp(code,"semantic.directive.invalid_value")) expr=range_term(b,expr);
    else return; /* Syntax belongs to the definition. */
    V *site=expr ? macro_inputs(&b->inputs,expr,NULL,NULL) : NULL;
    if (site) diagnostic(b->inputs.d,code,lit(message),SVRF_ERROR,svrf_node_span(site));
}
V *macro_bound_number(MacroScalars *b,V *expr,double *x) {
    /* A failed fold may stop before visiting a later numeric formal. */
    V *site=macro_inputs(&b->inputs,expr,read_number,b);
    return site && probe_finite_scalar(b->inputs.d,expr,x,macro_bound_scalar,bound_issue,b) ? site : NULL;
}

MacroNumbers *macro_numbers_new(Doc *d,PPIndex *guards) {
    MacroNumbers *m=alloc_mem(d,sizeof(*m)); *m=(MacroNumbers){.d=d,.guards=guards}; return m;
}
static size_t slot(V *n,size_t cap) { return ((uintptr_t)n>>4)&(cap-1); }
static Plan *plan(MacroNumbers *m,V *node) {
    if (!node) return &m->root;
    if (m->n==m->cap) {
        size_t cap=m->cap ? doubled(m->d,m->cap,sizeof(Plan *)) : 32;
        Plan **tab=alloc_array(m->d,cap,sizeof(*tab)); memset(tab,0,cap*sizeof(*tab));
        for (Plan *p=m->plans;p;p=p->all) { size_t b=slot(p->node,cap); p->next=tab[b]; tab[b]=p; }
        m->cap=cap; m->table=tab;
    }
    size_t b=slot(node,m->cap);
    for (Plan *p=m->table[b];p;p=p->next) if (p->node==node) return p;
    Plan *p=alloc_mem(m->d,sizeof(*p)); *p=(Plan){.next=m->table[b],.all=m->plans,.node=node};
    p->invalid=!distinct_macro_params(node);
    m->n++; return m->table[b]=m->plans=p;
}
static void need(MacroNumbers *m,Plan *p) {
    if (!p->needed) { p->needed=1; p->work=m->work; m->work=p; }
}
NumericCall *macro_numbers_record(MacroNumbers *m,V *node,V *args,V *owner,MacroGuard *path,PPRegion *region,int dependent) {
    if (!region) return NULL;
    Plan *p=plan(m,owner); NumericCall *c=alloc_mem(m->d,sizeof(*c));
    *c=(NumericCall){.prev=p->last,.node=node,.args=args,.owner=p,.path=path,.region=region,.dependent=dependent,
                     .function=equals(svrf_text(get(node,"kind")),"FMACRO")};
    p->last=c; if (dependent) need(m,p); return c;
}
void macro_numbers_target(MacroNumbers *m,NumericCall *c,V *definition,MacroGuard *path,PPRegion *r) {
    if (!c || !r) return;
    Plan *p=plan(m,definition); if (p->invalid) return;
    Target *t=alloc_mem(m->d,sizeof(*t)); *t=(Target){c->targets,p,path,r}; c->targets=t;
    if (c->owner->node) { Parent *e=alloc_mem(m->d,sizeof(*e)); *e=(Parent){p->parents,c->owner}; p->parents=e; }
}
static int relevant(NumericCall *c) {
    if (c->dependent) return 1;
    for (Target *t=c->targets;t;t=t->next) if (t->plan->needed) return 1;
    return 0;
}
typedef struct { V *site; Str word; double n; int numeric,known; } Value;
typedef struct Frame { struct Frame *next; Plan *p; PPRegion *r; MacroGuard *declaration; Value *values; uint64_t hash; } Frame;
typedef struct Finding { struct Finding *next; const char *code,*message; V *site; PPPath *regions; } Finding;
typedef struct { MacroNumbers *m; Frame *frame; PPPath *regions; Finding *first,**tail; V *origin,*fallback; int invalid; } BindingCheck;
static Value *bound(Frame *f,Str name) {
    if (!f) return NULL;
    size_t i=param_index(get(f->p->node,"params"),name);
    return i==SIZE_MAX ? NULL : f->values+i;
}
static PPRegion *conditions(MacroNumbers *m,PPRegion *base,MacroGuard *path,PPRegion *original,Frame *frame) {
    if (m->open) return pp_intersect(m->guards,base,original);
    MacroGuard *stop=frame ? frame->declaration : NULL,**list=NULL; size_t n=0;
    for (MacroGuard *g=path;g && !(stop && g->key==stop->key && g->yes==stop->yes);g=g->parent) n++;
    if (n) list=alloc_array(m->d,n,sizeof(*list));
    for (size_t i=0;i<n;i++,path=path->parent) list[i]=path;
    while (n && base) {
        MacroGuard *g=list[--n]; V *v=g->key;
        Str name=svrf_text(get(v,"name")),value=svrf_text(get(v,"value"));
        Value *a=frame ? bound(frame,upper(m->d,name)) : NULL;
        if (a && a->word.size) {
            name=a->word;
            if (name.size>=2 && (name.data[0]=='"' || name.data[0]=='\'') && name.data[name.size-1]==name.data[0])
                name=sub(name,1,name.size-1);
        }
        a=frame && value.size ? bound(frame,upper(m->d,value)) : NULL;
        if (a && a->word.size) value=a->word;
        base=pp_immutable_arm(m->guards,base,v,g->yes,name,value);
    }
    return base;
}
static int lookup_value(void *ctx,V *ref,double *out) {
    BindingCheck *c=ctx; Value *val=bound(c->frame,svrf_text(get(ref,"name")));
    if (!val) return 0;
    c->origin=merge_site(c->origin,val->site,c->fallback);
    if (!val->numeric) return 0;
    if (!val->known) return -1;
    *out=val->n; return 1;
}
typedef struct { Frame *frame; V *site; int multiple; } Origins;
static svrf_visit find_origin(void *ctx,const V *node) {
    Origins *o=ctx;
    if (is_node(node,N_LayerRef)) {
        Value *v=bound(o->frame,svrf_text(svrf_field(node,"name")));
        if (v && o->site && o->site!=v->site) { o->multiple=1; return SVRF_STOP; }
        if (v) o->site=v->site;
    }
    return SVRF_VISIT_CHILDREN;
}
static void record_issue(void *ctx,const char *code,const char *message,V *v) {
    BindingCheck *c=ctx; c->invalid=1;
    Value *val=is_node(v,N_LayerRef) ? bound(c->frame,svrf_text(get(v,"name"))) : NULL;
    V *site=val ? val->site : c->fallback;
    if (!val && c->frame) {
        V *term=domain_term(v);
        Origins o={.frame=c->frame};
        if (svrf_walk(term,find_origin,&o)==SVRF_NO_MEMORY) longjmp(c->m->d->failure,SVRF_NO_MEMORY);
        if (o.site && !o.multiple) site=o.site;
    }
    Finding *f=c->first;
    while (f && (f->site!=site || strcmp(f->code,code))) f=f->next;
    if (!f) {
        f=alloc_mem(c->m->d,sizeof(*f)); *f=(Finding){.code=code,.message=message,.site=site};
        *c->tail=f; c->tail=&f->next;
    }
    for (PPPath *r=c->regions;r;r=r->next) pp_remember(c->m->guards,&f->regions,r->region);
}
static Value bind(BindingCheck *c,V *arg,V *root) {
    c->origin=NULL; c->fallback=c->frame ? root : arg;
    Doc *d=c->m->d; Value v={.site=c->fallback,.word=svrf_source(d,svrf_value_span(arg))};
    if (is_node(arg,N_MacroNumericArgument)) {
        v.numeric=1; v.known=probe_macro_number(d,get(arg,"expression"),&v.n,lookup_value,record_issue,c);
        if (c->origin) v.site=c->origin;
        v.word=lit("");
        if (v.known) {
            char buf[64]; int n=snprintf(buf,sizeof(buf),"%.17g",v.n);
            if (n>0 && (size_t)n<sizeof(buf)) { char *s=alloc_mem(d,(size_t)n); memcpy(s,buf,(size_t)n); v.word=(Str){s,(size_t)n}; }
        }
    } else if (svrf_typeof(arg)==SVRF_NUMBER || is_node(arg,N_NumberLiteral) || signed_macro_literal(d,arg)) {
        v.numeric=1; v.known=known_scalar(d,arg,&v.n);
    } else if (is_node(arg,N_LayerRef) || (svrf_typeof(arg)==SVRF_STRING && !((Atom *)arg)->quoted)) {
        Value *val=bound(c->frame,svrf_text(is_node(arg,N_LayerRef) ? get(arg,"name") : arg)); if (val) return *val;
    }
    return v;
}
typedef struct { Frame **tab; size_t n,cap; } Memo;
static int visited(Doc *d,Memo *memo,Frame *f) {
    size_t count=svrf_count(get(f->p->node,"params"));
    uint64_t h=(uintptr_t)f->p ^ ((uint64_t)(uintptr_t)f->r>>3);
    for (size_t i=0;i<count;i++) {
        Value v=f->values[i]; h=(h^(uintptr_t)v.site)*UINT64_C(1099511628211);
        if (v.known) h^=str_hash((Str){(const char *)&v.n,sizeof(v.n)});
    }
    if (memo->n==memo->cap) {
        size_t cap=memo->cap ? doubled(d,memo->cap,sizeof(Frame *)) : 16;
        Frame **table=alloc_array(d,cap,sizeof(*table)); memset(table,0,cap*sizeof(*table));
        for (size_t i=0;i<memo->cap;i++) for (Frame *p=memo->tab[i],*next;p;p=next) {
            size_t b=p->hash&(cap-1); next=p->next; p->next=table[b]; table[b]=p;
        }
        memo->tab=table; memo->cap=cap;
    }
    size_t b=h&(memo->cap-1);
    for (Frame *p=memo->tab[b];p;p=p->next) if (p->p==f->p && p->r==f->r && p->hash==h) {
        size_t i=0;
        for (;i<count;i++) {
            Value a=f->values[i],z=p->values[i];
            if (a.site!=z.site || a.numeric!=z.numeric || a.known!=z.known || (a.known && a.n!=z.n) || !equal(a.word,z.word)) break;
        }
        if (i==count) return 1;
    }
    f->hash=h; f->next=memo->tab[b]; memo->tab[b]=f; memo->n++; return 0;
}
typedef struct Work { struct Work *next; NumericCall *call; Frame *frame; PPRegion *base; int leave; } Work;
static void push(Doc *d,Work **stack,NumericCall *call,Frame *f,PPRegion *r,int leave) {
    Work *w=alloc_mem(d,sizeof(*w)); *w=(Work){*stack,call,f,r,leave}; *stack=w;
}
static void trace(MacroNumbers *m,NumericCall *root,PPPath *enabled) {
    Doc *d=m->d; Memo memo={0}; BindingCheck c={.m=m}; c.tail=&c.first;
    PPRegion *query=conditions(m,pp_root(m->guards),root->path,root->region,NULL);
    if (!query) return;
    Work start={.call=root,.base=query},*stack=&start; size_t count=0; int limited=0;
    while (stack) {
        Work *w=stack; stack=w->next; Frame *f=w->frame; NumericCall *call=w->call;
        if (!call) {
            if (w->leave) { f->p->active=0; continue; }
            if (f->p->active || visited(d,&memo,f)) continue;
            f->p->active=1; push(d,&stack,NULL,f,w->base,1);
            for (NumericCall *q=f->p->last;q;q=q->prev) if (relevant(q)) push(d,&stack,q,f,w->base,0);
            continue;
        }
        if (limited) continue;  /* Still unwind active frames. */
        PPRegion *r=f ? conditions(m,w->base,call->path,call->region,f) : w->base; if (!r) continue;
        PPPath single={NULL,r}; c.regions=call->function ? NULL : &single;
        if (call->function) for (PPPath *e=enabled;e;e=e->next) {
            PPRegion *part=pp_intersect(m->guards,r,e->region); if (part) pp_remember(m->guards,&c.regions,part);
        }
        if (!c.regions) continue;
        if (count==65536) { limited=1; continue; }
        count++; c.frame=f; c.invalid=0;
        size_t n=svrf_count(call->args); Value *values=alloc_array(d,n,sizeof(*values));
        for (size_t i=0;i<n;i++) values[i]=bind(&c,(V *)svrf_at(call->args,i),root->node);
        if (c.invalid) continue;
        for (Target *t=call->targets;t;t=t->next) if (t->plan->needed) for (PPPath *arm=c.regions;arm;arm=arm->next) {
            PPRegion *q=pp_intersect(m->guards,arm->region,t->region); if (!q) continue;
            Target *other=call->targets;
            while (other && (other==t || !other->region || !pp_compatible(other->region,q))) other=other->next;
            if (other) continue;
            Frame *next=alloc_mem(d,sizeof(*next)); *next=(Frame){.p=t->plan,.r=q,.declaration=t->path,.values=values};
            push(d,&stack,NULL,next,q,0);
        }
    }
    if (limited) result_config_note(d,root->node,"semantic.macro.numeric_limit","Macro numeric validation limit reached",0);
    for (Finding *f=c.first;f;f=f->next)
        result_config_note(d,f->site,f->code,f->message,pp_coverage(m->guards,f->regions,query)==2);
}
void macro_numbers_external(MacroNumbers *m) { m->open=1; }
void macro_numbers_enable(MacroNumbers *m,MacroGuard *path,PPRegion *r) {
    Target *t=alloc_mem(m->d,sizeof(*t)); *t=(Target){m->enablers,NULL,path,r}; m->enablers=t;
}
int macro_control_change(const V *v) {
    Str h=svrf_text(svrf_at(svrf_field(v,"keywords"),0));
    Str tail=svrf_text(svrf_at(svrf_field(v,"keywords"),1)),status=svrf_text(svrf_field(v,"parse_status"));
    return is_node(v,N_Define)||is_node(v,N_Include)||is_node(v,N_ErrorNode)||
           ((is_node(v,N_TvfScript)||is_node(v,N_EncryptedBlock)) && !equals(status,"literal") && !equals(status,"plaintext")) ||
           equals(h,"#UNDEFINE") || (equals(h,"#PRAGMA") && (equals(tail,"ENV") || equals(tail,"DEFENV")));
}
static svrf_visit state_change(void *ctx,const V *v) {
    MacroNumbers *m=ctx;
    if (macro_control_change(v)) { m->open=1; return SVRF_STOP; }
    return SVRF_VISIT_CHILDREN;
}
void macro_numbers_finish(MacroNumbers *m,V *statements) {
    if (!m || !m->work) return;
    while (m->work) { Plan *p=m->work; m->work=p->work; for (Parent *e=p->parents;e;e=e->next) need(m,e->plan); }
    if (!m->open && svrf_walk(statements,state_change,m)==SVRF_NO_MEMORY) longjmp(m->d->failure,SVRF_NO_MEMORY);
    PPRegion *base=pp_root(m->guards); PPPath *enabled=NULL;
    for (Target *e=m->enablers;e;e=e->next) {
        PPRegion *r=conditions(m,base,e->path,e->region,NULL); if (r) pp_remember(m->guards,&enabled,r);
    }
    for (Plan *p=&m->root;p;p=p==&m->root ? m->plans : p->all) if (!m->open)
        for (NumericCall *q=p->last;q;q=q->prev) for (Target *t=q->targets;t;t=t->next)
            t->region=conditions(m,base,t->path,t->region,NULL);
    Work *roots=NULL;
    for (NumericCall *c=m->root.last;c;c=c->prev) if (relevant(c)) push(m->d,&roots,c,NULL,NULL,0);
    for (;roots;roots=roots->next) trace(m,roots->call,enabled);
}
