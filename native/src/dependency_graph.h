#ifndef SVRF_DEPENDENCY_GRAPH_H
#define SVRF_DEPENDENCY_GRAPH_H
#include "pp_guards.h"

typedef struct Vertex Vertex;
typedef struct { Vertex *vertices; struct DependencyEdge *edges; } DependencyGraph;
typedef enum { GRAPH_MACRO, GRAPH_CELL, GRAPH_LAYER, GRAPH_ASSIGNMENT } DependencyKind;

Vertex *dependency_vertex(Doc *d,DependencyGraph *graph,DependencyKind kind);
void dependency_edge(Doc *d,DependencyGraph *graph,Vertex *from,Vertex *to,V *site,
                     PPRegion *use,PPRegion *definition);
/* Final pass: consumes the graph's traversal marks and incoming links. */
void dependency_cycles(Doc *d,DependencyGraph *graph,PPRegion *root);
#endif
