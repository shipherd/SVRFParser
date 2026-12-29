#include "layer_fields.h"
#include "result_files.h"
#include "typed_directives.h"
#include <math.h>

int layout_coordinates_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"LAYOUT")) return 0;
    Str mode=svrf_text(svrf_at(words,1));
    return equals(mode,"WINDOW") || equals(mode,"WINDEL");
}

void parse_layout_coordinates(Parser *p,V *n,int kind,const char *command) {
    (void)kind; (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (!layer_field_boundary(p,i,1)) {
        add(p->d,args,layer_field_signed(p,i,"Expected a signed coordinate"));
        i=nonl(p,p->i);
    }
    p->window=outer;
}

static void invalid(Doc *d,const V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_layout_coordinates(Doc *d,V *n,int kind) {
    (void)kind;
    size_t count=svrf_count(get(n,"arguments"));
    if (count<4)
        invalid(d,n,"semantic.directive.missing_argument","Expected at least two coordinate pairs");
    else if (count%2)
        invalid(d,n,"semantic.directive.argument_shape","Expected complete coordinate pairs");
}

void validate_layout_coordinates_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (count<4 || count%2) return;
    double rectangle[4];
    double *xy=count==4 ? rectangle : alloc_array(d,count,sizeof(*xy));
    for (size_t i=0;i<count;i++) {
        V *arg=(V *)svrf_at(args,i);
        if (!is_node(arg,N_StringLiteral) && known_scalar_using(d,arg,xy+i,lookup,ctx)) continue;
        xy[i]=NAN;
        if (is_node(arg,N_LayerRef)) {
            /* Use a quoted reference for lookup only: even keywords must resolve. */
            V *ref=node(d,N_StringLiteral,svrf_node_span(arg));
            field(ref,"value",get(arg,"name"));
            visit(ctx,ref);
        } else {
            invalid(d,arg,"semantic.layout_shape.coordinate","Expected a numeric coordinate");
        }
    }
    if (count==4) {
        for (size_t i=2;i<4;i++) {
            if (xy[i]<=xy[i-2]) {
                invalid(d,svrf_at(args,i),"semantic.directive.polygon_rectangle",
                        "Expected the upper-right corner after the lower-left corner");
                break;
            }
        }
    } else if (invalid_substitute_ring(d,xy,count))
        invalid(d,svrf_at(args,0),"semantic.layout_shape.polygon","Coordinates must form a simple polygon");
}
