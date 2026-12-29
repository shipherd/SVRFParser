#include "dependency_graph.h"

typedef struct DependencyEdge {
    struct DependencyEdge *next,*out,*in;
    Vertex *from,*to;
    V *call;
    PPRegion *guard,*definition;
} Edge;

struct Vertex {
    Vertex *next;
    Edge *out,*in;
    size_t component;
    int seen;
    DependencyKind family;
};

Vertex *dependency_vertex(Doc *d,DependencyGraph *graph,DependencyKind kind) {
    Vertex *v=alloc_mem(d,sizeof(*v));
    *v=(Vertex){.next=graph->vertices,.family=kind};
    graph->vertices=v;
    return v;
}

void dependency_edge(Doc *d,DependencyGraph *graph,Vertex *from,Vertex *to,V *site,
                     PPRegion *use,PPRegion *definition) {
    Edge *e=alloc_mem(d,sizeof(*e));
    *e=(Edge){graph->edges,from->out,to->in,from,to,site,use,definition};
    graph->edges=from->out=to->in=e;
}

static int compatible(PPRegion *a,PPRegion *b) {
    return a && b && pp_compatible(a,b);
}
static void cycle_error(Doc *d,V *node,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(node));
}

static int cycle_position(const void *left,const void *right) {
    const Edge *a=*(Edge *const *)left,*b=*(Edge *const *)right;
    size_t i=svrf_node_span(a->call).begin.byte,j=svrf_node_span(b->call).begin.byte;
    return (i>j)-(i<j);
}
static PPRegion *cycle_witness(PPRegion *common,PPRegion *next) {
    if (!common || !next) return NULL;
    if (common==next || pp_guaranteed(next,common)) return common;
    return pp_guaranteed(common,next) ? next : NULL;
}
/* Search only branch-compatible paths. Keep the path on an explicit stack
   so a large acyclic macro chain cannot exhaust the C call stack. */
void dependency_cycles(Doc *d,DependencyGraph *graph,PPRegion *root) {
    typedef struct { Vertex *node; Edge *next,*via; } Visit;
    Edge *first,*e; Vertex *v,**order; PPRegion **witness;
    size_t count=0,done=0,components=0,n,reported=0;
    Visit *path; V *last_cell=NULL; Edge *layer_cycles=NULL;
    if (!graph->edges) return;
    for (v=graph->vertices;v;v=v->next) count++;
    order=alloc_array(d,count,sizeof(*order));
    path=alloc_array(d,count+1,sizeof(*path));
    /* Restrict guarded path searches to strongly connected components. A
       million paths through an acyclic diamond graph need no searches. */
    for (v=graph->vertices;v;v=v->next) if (!v->seen) {
        v->seen=1; path[0]=(Visit){v,v->out,NULL}; n=1;
        while (n) {
            Visit *top=path+n-1;
            if (!(e=top->next)) { order[done++]=top->node; n--; continue; }
            top->next=e->out;
            if (!e->to->seen) { e->to->seen=1; path[n++]=(Visit){e->to,e->to->out,NULL}; }
        }
    }
    while (done) {
        v=order[--done]; if (v->component) continue; v->component=++components;
        path[0]=(Visit){v,v->in,NULL}; n=1;
        while (n) {
            Visit *top=path+n-1;
            if (!(e=top->next)) { n--; continue; }
            top->next=e->in;
            if (!e->from->component) { e->from->component=components; path[n++]=(Visit){e->from,e->from->in,NULL}; }
        }
    }
    /* One path covering all internal edges proves a cycle for every site,
       including a long chain inside a single conditional branch. */
    witness=alloc_array(d,components+1,sizeof(*witness));
    for (size_t i=1;i<=components;i++) witness[i]=root;
    for (e=graph->edges;e;e=e->next) {
        size_t k=e->from->component;
        if (k!=e->to->component || !witness[k]) continue;
        witness[k]=cycle_witness(witness[k],e->guard);
        witness[k]=cycle_witness(witness[k],e->definition);
    }
    for (first=graph->edges;first;first=first->next) {
        if (!first->call) continue;
        if (first->from->component!=first->to->component) continue;
        int cell=first->from->family==GRAPH_CELL,found=witness[first->from->component]!=NULL;
        if (cell && last_cell==first->call) continue;
        n=found ? 0 : 1; path[0]=(Visit){first->to,first->to->out,first};
        while (n) {
            size_t i;
            Visit *top=path+n-1;
            if (top->node==first->from) { found=1; break; }
            e=top->next;
            if (!e) { n--; continue; }
            top->next=e->out;
            if (e->to->component!=first->from->component) continue;
            if (e->out && e->out->to==e->to && e->out->guard==e->guard && e->out->definition==e->definition) continue;
            for (i=0;i<n;i++) {
                Edge *via=path[i].via;
                if (path[i].node==e->to || !compatible(via->guard,e->guard)||!compatible(via->guard,e->definition)||
                    !compatible(via->definition,e->guard)||!compatible(via->definition,e->definition)) break;
            }
            if (i==n) path[n++]=(Visit){e->to,e->to->out,e};
        }
        if (found) {
            if (cell) { cycle_error(d,first->call,"semantic.cell_list.cycle","Circular layout cell list reference"); last_cell=first->call; }
            else if (first->from->family==GRAPH_LAYER || first->from->family==GRAPH_ASSIGNMENT) {
                if (!layer_cycles || layer_cycles->call!=first->call) {
                    first->in=layer_cycles; layer_cycles=first; reported++;
                }
            } else cycle_error(d,first->call,"semantic.macro.recursive","Recursive macro expansion");
        }
    }
    if (!reported) return;
    Edge **sites=alloc_array(d,reported,sizeof(*sites));
    size_t k=0;
    for (e=layer_cycles;e;e=e->in) sites[k++]=e;
    qsort(sites,reported,sizeof(*sites),cycle_position);
    for (size_t i=0;i<reported;i++) {
        e=sites[i];
        if (i && sites[i-1]->call==e->call) continue;
        if (e->from->family==GRAPH_ASSIGNMENT)
            cycle_error(d,e->call,"semantic.assignment.cycle","Circular derived layer definition");
        else cycle_error(d,e->call,"semantic.layer.cycle","Circular original layer definition");
    }
}
