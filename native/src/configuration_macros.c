#include "configuration_macros.h"

enum { EXPANSION_LIMIT=65536, EFFECT=1, IMPURE=2 };
typedef struct Name Name;
typedef struct Edge { struct Edge *next; Name *parent; } Edge;
struct MacroDef { MacroDef *next; Name *name; V *node; PPRegion *region; int certain; };
struct Name {
    Name *next,*all,*work; Str key; MacroDef *first,*last; Edge *parents;
    unsigned flags; int called;
};
typedef struct Event { V v; V *node; ConfigCall *call; MacroDef *definition; int limit; } Event;
typedef struct Work { struct Work *parent; V *rows,*dest; size_t i; ConfigCall *call; } Work;
struct MacroProjection {
    Doc *d; Name **table,*names; size_t slots,n,serial,left; int limited;
    V *rows; PPIndex *guards; PPPath *enabled; InstanceText *text; InstanceVisit visit; void *context;
};
static Name *lookup_name(MacroProjection *p,Str key,int create) {
    if (create && p->n==p->slots) {
        size_t cap=p->slots ? doubled(p->d,p->slots,sizeof(Name *)) : 32;
        Name **table=alloc_array(p->d,cap,sizeof(*table)); memset(table,0,cap*sizeof(*table));
        for (Name *n=p->names;n;n=n->all) { size_t b=str_hash(n->key)&(cap-1); n->next=table[b]; table[b]=n; }
        p->table=table; p->slots=cap;
    }
    if (!p->slots) return NULL;
    size_t b=str_hash(key)&(p->slots-1);
    for (Name *n=p->table[b];n;n=n->next) if (equal(key,n->key)) return n;
    if (!create) return NULL;
    Name *n=alloc_mem(p->d,sizeof(*n)); *n=(Name){.next=p->table[b],.all=p->names,.key=key};
    p->table[b]=p->names=n; p->n++; return n;
}
static void push(Doc *d,Work **stack,V *rows,V *dest,ConfigCall *call) {
    if (!svrf_count(rows)) return;
    Work *w=alloc_mem(d,sizeof(*w)); *w=(Work){*stack,rows,dest,0,call}; *stack=w;
}
static int transparent(V *v) {
    if (!is_node(v,N_EncryptedBlock) && !is_node(v,N_TvfScript)) return 0;
    Str s=svrf_text(get(v,"parse_status")); return equals(s,"literal") || equals(s,"plaintext");
}
static int barrier(V *v) {
    if (is_node(v,N_Define)||is_node(v,N_Include)||is_node(v,N_ErrorNode)||is_node(v,N_EncryptedBlock)||is_node(v,N_TvfScript)) return 1;
    Str s=svrf_text(svrf_at(get(v,"keywords"),0)); return equals(s,"#UNDEFINE") || equals(s,"#PRAGMA");
}
static int using_head(V *n) { return equals(svrf_text(svrf_at(get(n,"keywords"),0)),"#USING"); }
static V *shallow(Doc *d,V *v) {
    Node *from=(Node *)v,*to=(Node *)node(d,from->kind,from->span);
    memcpy(to->fields,from->fields,field_counts[from->kind]*sizeof(V *)); return &to->v;
}
static void bind_key(Doc *d,V *h,const char *key,ConfigCall *call) {
    Str s=svrf_text(get(h,key)); MacroArg *arg=s.size ? instance_formal(call,upper(d,s)) : NULL;
    if (arg) field(h,key,strv(d,arg->text));
}
static void branch(Doc *d,Work **stack,V *n,V *dest,ConfigCall *call) {
    if (transparent(n)) { push(d,stack,get(n,"body"),dest,call); return; }
    V *out=NULL,*yes=NULL,*no=NULL;
    if (dest) {
        out=shallow(d,n); add(d,dest,out);
        yes=array_field(d,out,"then_body"); no=array_field(d,out,"else_body");
        if (is_control(n) && call) { bind_key(d,out,"name",call); bind_key(d,out,"value",call); }
    }
    push(d,stack,get(n,"else_body"),no,call);
    if (is_node(n,N_IfExpr)) {
        V *arms=get(n,"elseifs"),*copies=dest ? array_field(d,out,"elseifs") : NULL;
        if (copies) for (size_t i=0;i<svrf_count(arms);i++) {
            V *pair=list(d); add(d,pair,(V *)svrf_at(svrf_at(arms,i),0)); add(d,pair,list(d)); add(d,copies,pair);
        }
        for (size_t i=svrf_count(arms);i;i--)
            push(d,stack,(V *)svrf_at(svrf_at(arms,i-1),1),(V *)svrf_at(svrf_at(copies,i-1),1),call);
    }
    push(d,stack,get(n,"then_body"),yes,call);
}
static void catalog(MacroProjection *p,V *rows,Name *owner) {
    Doc *d=p->d; Work *stack=NULL; push(d,&stack,rows,NULL,NULL);
    while (stack) {
        Work *w=stack; if (w->i==svrf_count(w->rows)) { stack=w->parent; continue; }
        V *v=(V *)svrf_at(w->rows,w->i++);
        if (is_control(v)||is_node(v,N_IfExpr)||transparent(v)) branch(d,&stack,v,NULL,NULL);
        else if (!owner && is_node(v,N_DMacro)) {
            Name *n=lookup_name(p,upper(d,svrf_text(get(v,"name"))),1);
            MacroDef *def=alloc_mem(d,sizeof(*def)); *def=(MacroDef){.name=n,.node=v};
            if (n->last) n->last->next=def; else n->first=def;
            n->last=def;
        } else if (is_node(v,N_MacroCall)) {
            Name *n=lookup_name(p,upper(d,svrf_text(get(v,"name"))),1);
            if (!owner) n->called=1;
            else {
                Edge *e=alloc_mem(d,sizeof(*e)); *e=(Edge){n->parents,owner}; n->parents=e;
                if (!n->first) owner->flags|=IMPURE;
            }
        } else if (owner) {
            if (projected_control(v)) owner->flags|=EFFECT;
            else if (barrier(v)) owner->flags|=IMPURE;
        }
    }
}
static void propagate(MacroProjection *p,unsigned flag) {
    Name *work=NULL;
    for (Name *n=p->names;n;n=n->all) if (n->flags&flag) { n->work=work; work=n; }
    while (work) {
        Name *n=work; work=n->work;
        for (Edge *e=n->parents;e;e=e->next) if (!(e->parent->flags&flag)) {
            e->parent->flags|=flag; e->parent->work=work; work=e->parent;
        }
    }
}
static void mark(Doc *d,V *dest,V *n,ConfigCall *call,MacroDef *def,int limit) {
    Event *e=alloc_mem(d,sizeof(*e)); *e=(Event){{SVRF_NULL},n,call,def,limit}; add(d,dest,&e->v);
}
static void call_frames(MacroProjection *p,Work **stack,Work *w,V *v,Name *name) {
    Doc *d=p->d; ConfigCall *outer=w->call;
    if (!outer) { p->left=EXPANSION_LIMIT; p->limited=0; }
    Work *alts=NULL;
    V *actual=get(v,"arguments"); size_t n=svrf_count(actual);
    for (MacroDef *def=name->first;def;def=def->next) {
        if (!p->left) {
            if (!p->limited) mark(d,w->dest,outer ? outer->site : v,outer,NULL,1);
            p->limited=1; break;
        }
        V *params=get(def->node,"params"); if (svrf_count(params)!=n) continue;
        ConfigCall *ancestor=outer;
        while (ancestor && ancestor->definition!=def) ancestor=ancestor->parent;
        if (ancestor) continue;
        if (n>(SIZE_MAX-sizeof(ConfigCall))/sizeof(MacroArg)) longjmp(d->failure,SVRF_NO_MEMORY);
        ConfigCall *call=alloc_mem(d,sizeof(*call)+n*sizeof(MacroArg));
        *call=(ConfigCall){.parent=outer,.definition=def,.site=outer ? outer->site : v,.n=n,
                           .function=equals(svrf_text(get(v,"kind")),"FMACRO")};
        int repeated=0;
        for (size_t i=0;i<n;i++) {
            Str formal=upper(d,svrf_text(svrf_at(params,i)));
            for (size_t j=0;j<i;j++) if (equal(formal,call->args[j].formal)) { repeated=1; break; }
            if (repeated) break;
            call->args[i]=instance_argument(p->text,(V *)svrf_at(actual,i),outer); call->args[i].formal=formal;
            if (!call->args[i].site) { repeated=1; break; }
        }
        if (!repeated) {
            p->left--; call->serial=++p->serial;
            push(d,&alts,get(def->node,"body"),w->dest,call);
        }
    }
    while (alts) { Work *top=alts; alts=top->parent; top->parent=*stack; *stack=top; }
}
static void build(MacroProjection *p,V *statements) {
    Doc *d=p->d; Work *stack=NULL; p->rows=list(d); push(d,&stack,statements,p->rows,NULL);
    while (stack) {
        Work *w=stack; if (w->i==svrf_count(w->rows)) { stack=w->parent; continue; }
        V *v=(V *)svrf_at(w->rows,w->i++);
        if (is_control(v)||is_node(v,N_IfExpr)||transparent(v)) branch(d,&stack,v,w->dest,w->call);
        else if (is_node(v,N_DMacro) && !w->call) {
            Name *name=lookup_name(p,upper(d,svrf_text(get(v,"name"))),0);
            for (MacroDef *def=name->first;def;def=def->next) if (def->node==v) { mark(d,w->dest,v,NULL,def,0); break; }
        } else if (is_node(v,N_MacroCall)) {
            Name *name=lookup_name(p,upper(d,svrf_text(get(v,"name"))),0);
            if (name && (name->flags&EFFECT)) call_frames(p,&stack,w,v,name);
            else if (!name || !name->first || (name->flags&IMPURE)) add(d,w->dest,v);
        } else if (projected_control(v)||using_head(v)) mark(d,w->dest,v,w->call,NULL,0);
        else if (barrier(v)) {
            if (w->call && is_node(v,N_Define)) {
                v=shallow(d,v); bind_key(d,v,"name",w->call);
            } else if (w->call && is_node(v,N_Directive) && equals(svrf_text(svrf_at(get(v,"keywords"),0)),"#UNDEFINE")) {
                V *args=get(v,"arguments");
                MacroArg *arg=svrf_count(args)==1 ? instance_formal(w->call,upper(d,svrf_text(svrf_at(args,0)))) : NULL;
                if (arg) { v=shallow(d,v); add(d,array_field(d,v,"arguments"),strv(d,arg->text)); }
            }
            add(d,w->dest,v);
        }
    }
}
MacroProjection *macro_projection(Doc *d,V *statements) {
    if (!(d->semantic_features&HAS_MACRO_DEFS)) return NULL;
    MacroProjection *p=alloc_mem(d,sizeof(*p)); *p=(MacroProjection){.d=d};
    catalog(p,statements,NULL);
    int called=0;
    for (Name *n=p->names;n;n=n->all) called|=n->called && n->first;
    if (!called) return NULL;
    for (Name *n=p->names;n;n=n->all) for (MacroDef *def=n->first;def;def=def->next) catalog(p,get(def->node,"body"),n);
    propagate(p,EFFECT); propagate(p,IMPURE);
    for (Name *n=p->names;n;n=n->all) if (n->called && (n->flags&EFFECT)) {
        p->text=instance_text_new(d); build(p,statements); p->guards=pp_build(d,p->rows); return p;
    }
    return NULL;
}
PPIndex *macro_guards(MacroProjection *p) { return p->guards; }
static void owners(Doc *d,V *v,PPRegion *r,int certain,void *ctx) {
    (void)d; if (v->type!=SVRF_NULL) return;
    MacroProjection *p=ctx; Event *e=(Event *)v;
    if (e->definition) { e->definition->region=r; e->definition->certain=certain; }
    else if (!e->call && using_head(e->node) && certain) {
        V *k=get(e->node,"keywords"),*a=get(e->node,"arguments");
        if (svrf_count(k)==2 && equals(svrf_text(svrf_at(k,1)),"KEYWORD") &&
            svrf_count(a)==1 && equals(svrf_text(svrf_at(a,0)),"FMACRO")) pp_remember(p->guards,&p->enabled,r);
    }
}
static void emit(Doc *d,V *v,PPRegion *r,int certain,void *ctx) {
    if (v->type!=SVRF_NULL) return;
    MacroProjection *p=ctx; Event *e=(Event *)v; int function=0;
    if (e->definition || using_head(e->node)) return;
    for (ConfigCall *call=e->call;call;call=call->parent) {
        MacroDef *def=call->definition;
        if (!(r=pp_intersect(p->guards,r,def->region))) return;
        for (MacroDef *other=def->name->first;other;other=other->next)
            if (other!=def && other->region && pp_compatible(other->region,r)) return;
        certain&=def->certain; function|=call->function;
    }
    if (function && !pp_reachable(p->enabled,r)) return;
    if (e->limit) {
        result_config_note(d,e->node,"semantic.macro.configuration_limit","Macro configuration expansion limit reached",0); return;
    }
    int local_check=0;
    V *invalid=NULL,*n=e->call ? instance_statement(p->text,e->node,e->call,&invalid,&local_check) : e->node;
    if (!n) {
        result_config_note(d,invalid,"semantic.macro.configuration_syntax","Macro arguments do not form a configuration statement",1); return;
    }
    if (!function) { p->visit(d,n,r,certain,local_check,p->context); return; }
    PPPath first={NULL,r},*pending=&first;
    while (pending) {
        PPRegion *q=pending->region; pending=pending->next;
        int level=pp_coverage(p->guards,p->enabled,q);
        if (level==2) {
            p->visit(d,n,q,certain,local_check,p->context);
            local_check=0;
        }
        else if (level) for (PPPath *o=p->enabled;o;o=o->next)
            if (pp_compatible(o->region,q) && !pp_guaranteed(o->region,q)) {
                PPRegion *parts[2]; pp_partition(p->guards,q,o->region,parts);
                for (int i=0;i<2;i++) { PPPath *s=alloc_mem(d,sizeof(*s)); *s=(PPPath){pending,parts[i]}; pending=s; }
                break;
            }
    }
}
void macro_events(MacroProjection *p,InstanceVisit visit,void *ctx) {
    p->visit=visit; p->context=ctx;
    pp_visit_configuration(p->d,p->rows,p->guards,pp_root(p->guards),owners,p);
    pp_visit_configuration(p->d,p->rows,p->guards,pp_root(p->guards),emit,p);
}
