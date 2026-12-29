#include "macro_layers.h"

/* Project only macros that can assign a layer through an argument. Private
   intermediates are indexed by invocation, never by a generated public name. */
typedef struct Family Family;
typedef struct Row {
    struct Row *next;
    V *stmt;
    struct Def *source;
    PPRegion *region;
    Family *callee;
} Row;
struct LayerTemplate {
    LayerTemplate *next;
    Family *family;
    V *macro;
    Str *params;
    size_t count;
    PPRegion *region;
    Row *first,*last;
    int valid,assignments;
};
typedef struct Caller { struct Caller *next; Family *parent; } Caller;
struct Family {
    Family *next,*pending;
    Str name;
    Caller *parents;
    LayerTemplate *definitions;
    int writes;
};
typedef struct Root {
    struct Root *next,*classified;
    struct Scope *scope;
    Row *row;
} Root;
struct LayerPlan {
    Family *buckets[127],*pending;
    Root *first,*last;
    Root *known[127];
    LayerOutput *projections;
};
typedef struct Local {
    struct Local *next;
    Str name;
    struct Def *defs;
    struct DerivedName *derived[2];
} Local;
struct LayerFrame {
    LayerFrame *parent;
    LayerTemplate *body;
    Local *locals;
    LayerBinding arguments[];
};
typedef struct Work {
    struct Work *next;
    Row *row;
    LayerFrame *outer;
    PPRegion *region;
} Work;

static Family *family(Doc *d,LayerPlan **index,V *node) {
    if (!*index) {
        *index=alloc_mem(d,sizeof(LayerPlan));
        memset(*index,0,sizeof(LayerPlan));
    }
    Str name=upper(d,svrf_text(get(node,"name")));
    Family **slot=(*index)->buckets+str_hash(name)%127;
    for (Family *p=*slot;p;p=p->next) if (equal(p->name,name)) return p;
    Family *p=alloc_mem(d,sizeof(*p));
    *p=(Family){.next=*slot,.name=name};
    *slot=p;
    return p;
}

static void mark(LayerPlan *index,Family *group) {
    if (group->writes) return;
    group->writes=1;
    group->pending=index->pending;
    index->pending=group;
}

static size_t formal(LayerTemplate *body,Str key) {
    for (size_t i=0;i<body->count;i++) if (equal(body->params[i],key)) return i;
    return SIZE_MAX;
}

LayerTemplate *layer_template(Doc *d,LayerPlan **plan,V *macro,PPRegion *region) {
    Family *group=family(d,plan,macro);
    LayerTemplate *body=alloc_mem(d,sizeof(*body));
    V *params=get(macro,"params");
    *body=(LayerTemplate){.next=group->definitions,.family=group,.macro=macro,.region=region,.valid=1};
    group->definitions=body;
    V *rows=get(macro,"body");
    body->assignments=1;
    for (size_t i=0;i<svrf_count(rows);i++) {
        const V *v=svrf_at(rows,i);
        if (!is_node(v,N_LayerAssignment) && !is_node(v,N_MacroCall)) { body->assignments=0; break; }
    }
    body->params=alloc_array(d,svrf_count(params),sizeof(Str));
    for (size_t i=0;i<svrf_count(params);i++) {
        Str key=upper(d,svrf_text(svrf_at(params,i)));
        if (formal(body,key)!=SIZE_MAX) body->valid=0;
        body->params[body->count++]=key;
    }
    return body;
}

static void append(LayerTemplate *body,Row *row) {
    if (body->last) body->last->next=row;
    else body->first=row;
    body->last=row;
}

void layer_template_assignment(Doc *d,LayerTemplate *body,V *stmt,struct Def *source,PPRegion *region) {
    Row *row=alloc_mem(d,sizeof(*row));
    *row=(Row){.stmt=stmt,.source=source,.region=region};
    append(body,row);
    if (formal(body,upper(d,svrf_text(get(stmt,"name"))))!=SIZE_MAX) body->family->writes=1;
}

void layer_macro_call(Doc *d,LayerPlan **plan,LayerTemplate *body,V *call,struct Scope *scope,PPRegion *region) {
    Family *target=family(d,plan,call);
    Row *row=alloc_mem(d,sizeof(*row));
    *row=(Row){.stmt=call,.region=region,.callee=target};
    if (body) {
        append(body,row);
        Caller *edge=alloc_mem(d,sizeof(*edge));
        *edge=(Caller){target->parents,body->family};
        target->parents=edge;
        /* Forwarding only formals cannot introduce new names in the template. */
        V *args=get(call,"arguments");
        size_t i=0;
        for (;i<svrf_count(args);i++) {
            V *arg=(V *)svrf_at(args,i);
            if (is_node(arg,N_StringLiteral) || (is_node(arg,N_LayerRef) &&
                formal(body,upper(d,svrf_text(get(arg,"name"))))==SIZE_MAX)) break;
        }
        if (i==svrf_count(args)) return;
    }
    Root *root=alloc_mem(d,sizeof(*root));
    *root=(Root){.scope=scope,.row=row};
    if ((*plan)->last) (*plan)->last->next=root;
    else (*plan)->first=root;
    (*plan)->last=root;
}

LayerBinding layer_binding(LayerFrame *frame,Str name,int quoted) {
    if (!quoted) {
        size_t i=formal(frame->body,name);
        if (i!=SIZE_MAX) return frame->arguments[i];
    }
    return (LayerBinding){frame,name,NULL,NULL};
}

struct Def **private_layer(Doc *d,LayerBinding key,int create) {
    Local **list=&key.local->locals;
    for (Local *n=*list;n;n=n->next) if (equal(n->name,key.name)) return &n->defs;
    if (!create) return NULL;
    Local *n=alloc_mem(d,sizeof(*n));
    *n=(Local){.next=*list,.name=key.name};
    *list=n;
    return &n->defs;
}

struct DerivedName **layer_derivation(LayerBinding key,int device) {
    for (Local *p=key.local->locals;p;p=p->next)
        if (equal(p->name,key.name)) return &p->derived[device];
    return NULL;
}

LayerOutput *layer_projections(LayerPlan *plan) { return plan ? plan->projections : NULL; }

int layer_assignment_only(LayerPlan *plan,V *call) {
    if (plan) for (Root *r=plan->known[((uintptr_t)call>>4)%127];r;r=r->classified)
        if (r->row->stmt==call) return 1;
    return 0;
}

static LayerBinding argument(Doc *d,V *n,LayerFrame *outer,unsigned char *reported) {
    if (is_node(n,N_NumberLiteral)) return (LayerBinding){.site=n};
    int quoted=is_node(n,N_StringLiteral);
    if (!quoted && !is_node(n,N_LayerRef)) return (LayerBinding){0};
    Str name=upper(d,svrf_text(get(n,quoted ? "value" : "name")));
    if (!name.size || name.data[0]=='$') return (LayerBinding){0};
    return outer ? layer_binding(outer,name,quoted) : (LayerBinding){NULL,name,n,reported};
}

LayerOutput *layer_outputs(Doc *d,LayerPlan *plan,PPIndex *guards) {
    if (!plan || !plan->first) return NULL;
    for (size_t i=0;i<127;i++) for (Family *g=plan->buckets[i];g;g=g->next) {
        if (g->writes) { g->pending=plan->pending; plan->pending=g; }
    }
    while (plan->pending) {
        Family *f=plan->pending;
        plan->pending=f->pending;
        for (Caller *p=f->parents;p;p=p->next) mark(plan,p->parent);
    }
    LayerOutput *outputs=NULL,**tail=&outputs;
    for (Root *root=plan->first;root;root=root->next) {
        if (!root->row->callee->writes) continue;
        LayerOutput **start=tail;
        int complete=!root->scope;
        size_t count=svrf_count(get(root->row->stmt,"arguments"));
        unsigned char *reported=alloc_array(d,count+1,1);
        memset(reported,0,count+1);
        Work first={NULL,root->row,NULL,root->row->region},*pending=&first;
        size_t budget=65536;
        while (pending) {
            Work job=*pending;
            pending=job.next;
            V *args=get(job.row->stmt,"arguments");
            if (!budget) {
                complete=0;
                result_config_note(d,root->row->stmt,"semantic.macro.layer_limit","Macro layer expansion limit reached",0);
                break;
            }
            size_t matches=0;
            for (LayerTemplate *body=job.row->callee->definitions;body;body=body->next) {
                if (!body->valid || body->count!=svrf_count(args) || !pp_compatible(body->region,job.region)) continue;
                LayerFrame *parent=job.outer;
                while (parent && parent->body!=body) parent=parent->parent;
                if (parent) { complete=0; continue; }
                matches++;
                if (!body->assignments || !pp_guaranteed(body->region,job.region)) complete=0;
                if (body->count>(SIZE_MAX-sizeof(LayerFrame))/sizeof(LayerBinding)) longjmp(d->failure,SVRF_NO_MEMORY);
                LayerFrame *frame=alloc_mem(d,sizeof(*frame)+body->count*sizeof(LayerBinding));
                frame->parent=job.outer; frame->body=body; frame->locals=NULL;
                for (size_t i=0;i<body->count;i++)
                    frame->arguments[i]=argument(d,(V *)svrf_at(args,i),job.outer,job.outer ? NULL : reported+i);
                if (budget) budget--;
                for (Row *r=body->first;r;r=r->next) {
                    if (budget) budget--;
                    PPRegion *active=pp_intersect(guards,job.region,r->region);
                    if (!active) continue;
                    if (r->callee) {
                        if (!r->callee->writes) { complete=0; continue; }
                        Work *next=alloc_mem(d,sizeof(*next));
                        *next=(Work){pending,r,frame,active};
                        pending=next;
                    } else if (get(r->stmt,"expression")) {
                        LayerBinding target=layer_binding(frame,upper(d,svrf_text(get(r->stmt,"name"))),0);
                        if (!target.name.size) { complete=0; continue; }
                        LayerOutput *out=alloc_mem(d,sizeof(*out));
                        *out=(LayerOutput){.source=r->source,.expression=get(r->stmt,"expression"),.target=target,
                            .instance={.frame=frame,.scope=root->scope,.region=active}};
                        *tail=out;
                        tail=&out->next;
                    }
                }
            }
            if (matches!=1) complete=0;
        }
        if (complete && *start) {
            Root **slot=&plan->known[((uintptr_t)root->row->stmt>>4)%127];
            root->classified=*slot;
            *slot=root;
        }
    }
    plan->projections=outputs;
    return outputs;
}
