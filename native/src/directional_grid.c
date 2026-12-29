#include "measurement_fields.h"
#include "conditional_fields.h"
#include "pp_guards.h"

enum { LEFT=1, RIGHT, TOP_SIDE, BOTTOM, EDGE, FACE, NOFACE, INSIDE };
static const char *const words[]={"LEFT","RIGHT","TOP","BOTTOM","EDGE","FACE","NOFACE","INSIDE",NULL};

static int next_field(Parser *p,Parser *view,size_t *i) {
    operation_lookahead(p,view); *i=nonl(view,p->i);
    int k=measure_key(view,*i,words);
    return !k || k==INSIDE || (*i!=p->i && infix_line(view,*i)) ? 0 : k;
}
static V *row(Parser *p,const Parser *view,size_t i,int guarded) {
    int k=measure_key(view,i,words);
    if (!k || k==INSIDE || ((guarded || i!=p->i) && infix_line(view,i))) return NULL;
    if (k==FACE || k==NOFACE)
        measure_issue(p,join(p->d,lit(words[k-1]),lit(" requires an immediately preceding direction pair")),i);
    claim_token(p,view,i); p->i=i+1;
    V *args=list(p->d);
    if (k<=BOTTOM) {
        add(p->d,args,measure_arg(p,words,SCALAR,35,1,words[k-1],"an initial distance"));
        add(p->d,args,measure_arg(p,words,SCALAR,35,1,words[k-1],"a step"));
        Parser look; size_t j; int facing=next_field(p,&look,&j);
        if (facing==FACE || facing==NOFACE) {
            claim_token(p,&look,j); p->i=j+1;
            add(p->d,args,measure_option(p,words[facing-1],list(p->d),j));
        }
    }
    V *out=measure_option(p,words[k-1],args,i);
    if (guarded) check_offgrid_tail(p);
    return out;
}
static V *guarded_row(Parser *p,size_t i,void *ctx) {
    (void)ctx; return row(p,p,i,1);
}
static int owns_row(const Parser *p,size_t i) {
    int k=measure_key(p,i,words); return k && k!=INSIDE;
}
static void rows(Parser *p,V *out) {
    for (;;) {
        Parser view; size_t i=choice_peek(p,&view);
        V *m=condition_open(&view,i) ? field_choice(p,&view,i,guarded_row,NULL,owns_row) : row(p,&view,i,0);
        if (!m) return;
        add(p->d,out,m);
    }
}
void directional_grid(Parser *p,V *op) {
    const char *name="OFFGRID DIRECTIONAL"; V *args=get(op,"operands");
    add(p->d,args,measure_arg(p,words,LAYER,50,0,name,"an input layer"));
    measure_require(p,"INSIDE",name); measure_require(p,"OF",name); measure_require(p,"LAYER",name);
    add(p->d,args,measure_arg(p,words,LAYER,50,0,name,"an enclosing layer"));
    rows(p,get(op,"modifiers")); measure_resume(p);
}
V *grid_header(const V *body) {
    if (svrf_count(body)!=1) return NULL;
    V *v=(V *)svrf_at(body,0);
    if (is_node(v,N_LayerAssignment)) v=get(v,"expression");
    return is_node(v,N_DRCOp) && equals(svrf_text(get(v,"op")),"OFFGRID DIRECTIONAL") ? v : NULL;
}
V *shared_grid_rows(Parser *p,V *cond,size_t a) {
    Parser view; size_t i=choice_peek(p,&view); int k=measure_key(&view,i,words);
    if (((!k || k>EDGE) && !condition_open(&view,i)) ||
        !grid_header(get(cond,"then_body")) || !grid_header(get(cond,"else_body"))) return cond;
    StatementWindow before=p->window;
    p->window.ceiling=p->limit; p->window.claimed=p->i;
    V *out=list(p->d); rows(p,out);
    if (!svrf_count(out)) { p->window=before; return cond; }
    check_offgrid_tail(p);
    p->window=before;
    V *n=node(p->d,N_GridDirectionChoice,range(p,a,p->i));
    static const char *const common[]={"name","value","negated","then_body","else_body"};
    for (size_t j=0;j<sizeof(common)/sizeof(*common);j++) field(n,common[j],get(cond,common[j]));
    field(n,"rows",out); field(n,"expression_test",boolv(is_node(cond,N_IfDefExp))); return n;
}

static int kind(const V *row) {
    Str s=svrf_text(svrf_field(row,"kind"));
    for (int k=LEFT;k<=NOFACE;k++) if (equals(s,words[k-1])) return k;
    return 0;
}
static int field_coverage(V *ms,V *shared,int edges,PPIndex *guards,PPRegion *owner,PPRegion *query) {
    PPPath *paths=NULL;
    V *lists[]={ms,shared};
    for (size_t j=0;j<2;j++) {
        PPFieldFrame root={NULL,lists[j],0,owner},*stack=&root;
        V *m; PPRegion *r;
        while ((m=pp_next_field(guards,&stack,&r))!=NULL) {
            int k=kind(m);
            if (edges ? k==EDGE : k>=LEFT && k<=BOTTOM) {
                if (r==owner) return 2;
                pp_remember(guards,&paths,r);
            }
        }
    }
    return pp_coverage_within(guards,paths,query,owner);
}
GridKind directional_output(V *op,V *shared,PPIndex *guards,PPRegion *owner,PPRegion *query) {
    int level=field_coverage(get(op,"modifiers"),shared,1,guards,owner,query);
    return level==2 ? GRID_EDGE : level ? GRID_UNKNOWN : GRID_ERROR;
}
typedef struct Seen { struct Seen *next; PPRegion *region; int face; } Seen;
static int record(Doc *d,Seen **seen,V *row,PPRegion *region) {
    int k=kind(row),face=kind(svrf_at(get(row,"arguments"),2)),conflict=0;
    if (k<LEFT || k>EDGE) return 0;
    for (Seen *a=seen[k];a && !conflict;a=a->next) {
        if (!pp_compatible(a->region,region)) continue;
        if (a->face==face) { conflict=1; break; }
        /* A third field needs a single reachable configuration for all three. */
        for (Seen *b=a->next;b;b=b->next)
            if (pp_compatible(b->region,region) && pp_compatible(b->region,a->region)) { conflict=1; break; }
    }
    Seen *s=alloc_mem(d,sizeof(*s)); *s=(Seen){seen[k],region,face}; seen[k]=s;
    return conflict;
}
typedef struct { const GridCheck *check; PPRegion *region; } RowLookup;
static int row_number(void *ctx,V *value,double *out) {
    RowLookup *r=ctx; return r->check->number(r->check->ctx,r->region,value,out);
}
#define issue(v,k,msg) diagnostic(d,"semantic.directional_grid." k,lit(msg),SVRF_ERROR,svrf_value_span(v))
static void validate_rows(Doc *d,V *rows,Seen **seen,const GridCheck *g) {
    PPFieldFrame root={NULL,rows,0,g->query},*stack=&root;
    V *row; RowLookup r={g,NULL};
    while ((row=pp_next_field(g->guards,&stack,&r.region))!=NULL) {
        V *args=get(row,"arguments");
        if (record(d,seen,row,r.region)) issue(row,"duplicate","Repeated or ambiguous directional grid field");
        for (size_t j=0;j<2 && j<svrf_count(args);j++) {
            V *x=(V *)svrf_at(args,j); double n;
            if (!checked_scalar(d,x,&n,row_number,&r)) continue;
            if (n<0 || (!j && n==0)) issue(x,"distance","Expected a positive initial distance or a nonnegative step");
            else if (off_database_grid(n,db_scale(g->units,r.region),x,NULL)) issue(x,"precision","Distance must be integral in database units");
        }
    }
}
void validate_grid_choice(Doc *d,V *choice,const GridCheck *g) {
    if (!g->query) return;
    Seen *seen[EDGE+1]={0};
    for (int side=1;side>=0;side--) {
        PPRegion *arm=pp_arm(g->guards,g->query,choice,side),*r;
        if (!arm) continue;
        V *op=grid_header(get(choice,side ? "then_body" : "else_body")),*row;
        PPFieldFrame root={NULL,get(op,"modifiers"),0,arm},*stack=&root;
        while ((row=pp_next_field(g->guards,&stack,&r))!=NULL) record(d,seen,row,r);
    }
    validate_rows(d,get(choice,"rows"),seen,g);
}
void validate_directional(Doc *d,V *op,V *shared,const GridCheck *g) {
    if (!g->query) return;
    V *args=get(op,"operands"),*ms=get(op,"modifiers");
    for (size_t i=0;i<2 && i<svrf_count(args);i++) {
        V *x=(V *)svrf_at(args,i); GridKind k=g->layer(g->ctx,x);
        if (k==GRID_ERROR || (i && k==GRID_EDGE))
            issue(x,"layer_kind",i ? "Expected an enclosing polygon layer" : "Expected polygon or edge input");
    }
    int level=field_coverage(ms,shared,0,g->guards,g->query,g->query);
    if (!level)
        issue(op,"direction","At least one directional grid measurement is required");
    else if (level==1)
        diagnostic(d,"semantic.directional_grid.conditional_direction",lit("A directional grid measurement is present on only some branches"),
                   d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(op));
    Seen *seen[EDGE+1]={0};
    validate_rows(d,ms,seen,g);
}
