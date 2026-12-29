#include "pp_guards.h"

enum { OTHER, EMPTY, WHITESPACE, NON_STRING, SHAPES };
enum { STRING_MASK=1u<<NON_STRING, NET_MASK=STRING_MASK|(1u<<EMPTY), LAYOUT_MASK=NET_MASK|(1u<<WHITESPACE) };
typedef struct { StringBinding *changes; } NameScope;
struct StringBinding {
    NameVariable *name; NameScope *scope; StringBinding *outer,*changed;
    PPPath *all,*shape[SHAPES];
};
typedef struct Frame {
    struct Frame *next; V *body; PPRegion *region; NameScope *scope; size_t at; int local;
} Frame;

static int value_shape(V *node) {
    if (svrf_boolean(get(node,"environment"))) return OTHER;
    V *args=get(node,"values");
    for (size_t i=0;i<svrf_count(args);i++) if (is_node(svrf_at(args,i),N_Include)) return OTHER;
    if (svrf_count(args)!=1) return NON_STRING;
    const V *v=svrf_at(args,0);
    if (is_node(v,N_StringLiteral)) {
        Str s=svrf_text(svrf_field(v,"value"));
        if (!s.size) return EMPTY;
        for (size_t i=0;i<s.size;i++) if (s.data[i]==' ' || (s.data[i]>='\t' && s.data[i]<='\r')) return WHITESPACE;
    } else if (is_node(v,N_NumberLiteral) || is_node(v,N_UnaryOp) || is_node(v,N_BinaryOp) || is_node(v,N_FuncCall))
        return NON_STRING;
    return OTHER;
}
static void bind_name(Doc *d,PPIndex *guards,NameVariable *name,NameScope *scope,PPRegion *r,int shape) {
    StringBinding *b=name->current;
    if (!b || b->scope!=scope) {
        b=alloc_mem(d,sizeof(*b));
        *b=(StringBinding){.name=name,.scope=scope,.outer=name->current,.changed=scope->changes};
        scope->changes=name->current=b;
    }
    pp_remember(guards,b->shape+shape,r); pp_remember(guards,&b->all,r);
}
static int invalid_level(PPIndex *g,NameVariable *name,PPRegion *q,unsigned invalid) {
    int bad=0,safe=0; PPPath *hidden=NULL;
    for (StringBinding *b=name->current;b;b=b->outer) {
        for (int k=0;k<SHAPES;k++) if (pp_coverage_excluding(g,b->shape[k],hidden,q)) {
            if (invalid&(1u<<k)) bad=1; else safe=1;
        }
        /* Inner declarations shadow outer ones only in their own regions. */
        if (!hidden) hidden=b->all;
        else for (PPPath *p=b->all;p;p=p->next) pp_remember(g,&hidden,p->region);
        if (pp_coverage(g,hidden,q)==2) return bad && !safe ? 2 : bad;
    }
    return bad;
}
static Frame *frame(Doc *d,Frame *next,V *body,PPRegion *r,NameScope *scope,int local) {
    if (!r || !svrf_count(body)) return next;
    Frame *f=alloc_mem(d,sizeof(*f)); *f=(Frame){next,body,r,scope,0,local}; return f;
}
static Frame *runtime_arms(Doc *d,PPIndex *g,Frame *rest,V *v,PPRegion *r,NameScope *s) {
    Frame *start=rest,**tail=&start;
    V *elseifs=get(v,"elseifs");
    for (size_t j=0;r && j<=svrf_count(elseifs);j++) {
        const V *pair=j ? svrf_at(elseifs,j-1) : NULL;
        V *test=j ? (V *)svrf_at(pair,0) : get(v,"condition");
        V *body=j ? (V *)svrf_at(pair,1) : get(v,"then_body");
        if (svrf_count(body)) {
            Frame *arm=frame(d,rest,body,pp_arm(g,r,test,1),s,0);
            if (arm!=rest) { *tail=arm; tail=&arm->next; }
        }
        r=pp_arm(g,r,test,0);
    }
    *tail=frame(d,rest,get(v,"else_body"),r,s,0);
    return start;
}
size_t string_name_fields(V *args,int kind) {
    if (top_cell_kind(kind)) return svrf_count(args)!=0;
    if (!virtual_nets(kind)) return 0;
    size_t n=0;
    while (n<svrf_count(args) && !is_node(svrf_at(args,n),N_GeometryOption)) n++;
    return n;
}
void check_name_variables(Doc *d,V *statements,PPIndex *g,NameVariable *(*lookup)(void *,Str),void *ctx) {
    NameScope global={0}; Frame *stack=frame(d,NULL,statements,pp_root(g),&global,0);
    while (stack) {
        Frame *f=stack; PPRegion *r=f->region; NameScope *s=f->scope;
        if (f->at==svrf_count(f->body)) {
            if (f->local) for (StringBinding *b=s->changes;b;b=b->changed) b->name->current=b->outer;
            stack=f->next; continue;
        }
        V *v=(V *)svrf_at(f->body,f->at++);
        if (is_node(v,N_VariableDef)) {
            NameVariable *name=lookup(ctx,svrf_text(get(v,"name")));
            if (name) {
                int kind=value_shape(v);
                V *values=get(v,"values"),*rhs=(V *)svrf_at(values,0);
                if (kind==OTHER && svrf_count(values)==1 && is_node(rhs,N_LayerRef)) {
                    NameVariable *alias=lookup(ctx,svrf_text(get(rhs,"name")));
                    if (alias && invalid_level(g,alias,r,STRING_MASK)==2) kind=NON_STRING;
                }
                bind_name(d,g,name,s,r,kind);
            }
        } else if (is_node(v,N_Directive)) {
            int kind=result_control(v);
            V *args=get(v,"arguments"); size_t n=string_name_fields(args,kind);
            unsigned mask=virtual_nets(kind) ? NET_MASK : kind==RC_SOURCE_PRIMARY ? STRING_MASK : LAYOUT_MASK;
            for (size_t i=0;i<n;i++) {
                V *site=(V *)svrf_at(args,i);
                if (!is_node(site,N_TraceName)) continue;
                NameVariable *name=lookup(ctx,svrf_text(get(site,"name")));
                int level=name ? invalid_level(g,name,r,mask) : 0;
                if (level) result_config_note(d,site,mask==NET_MASK ? "semantic.virtual_connect.net_variable" : "semantic.input.top_cell_variable",
                    mask==NET_MASK ? "Expected one nonempty string for the net name" : mask==LAYOUT_MASK ?
                    "Expected one nonempty string without whitespace for the layout top cell" : "Expected one string for the source top cell",level==2);
            }
        } else if (is_control(v)) {
            stack=frame(d,stack,get(v,"else_body"),pp_arm(g,r,v,0),s,0);
            stack=frame(d,stack,get(v,"then_body"),pp_arm(g,r,v,1),s,0);
        } else if (is_node(v,N_IfExpr)) stack=runtime_arms(d,g,stack,v,r,s);
        else if (is_node(v,N_DMacro) || is_node(v,N_RuleCheckBlock) || is_node(v,N_PropertyBlock)) {
            V *body=get(v,"body"); if (!svrf_count(body)) continue;
            NameScope *local=alloc_mem(d,sizeof(*local)); local->changes=NULL;
            V *params=get(v,is_node(v,N_PropertyBlock) ? "properties" : "params");
            for (size_t j=0;j<svrf_count(params);j++) {
                NameVariable *name=lookup(ctx,svrf_text(svrf_at(params,j)));
                if (name) bind_name(d,g,name,local,r,OTHER);
            }
            stack=frame(d,stack,body,r,local,1);
        } else if (is_node(v,N_EncryptedBlock) || is_node(v,N_TvfScript)) {
            Str status=svrf_text(get(v,"parse_status"));
            if (equals(status,"plaintext") || equals(status,"literal")) stack=frame(d,stack,get(v,"body"),r,s,0);
        } else if (is_node(v,N_DfmSpec) || is_node(v,N_PercLoad)) stack=frame(d,stack,get(v,"body"),r,s,0);
    }
}
