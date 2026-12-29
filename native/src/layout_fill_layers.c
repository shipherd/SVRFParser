#include "typed_directives.h"
#include <string.h>

int layout_fill_layers_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,2)),"LAYER")) return 0;
    Str mode=svrf_text(svrf_at(words,1));
    return equals(mode,"FILL") || equals(mode,"DUMMY");
}

void parse_layout_fill_layers(Parser *p,V *n,int kind,const char *command) {
    /* Both families take the same open list of qualified names and quoted patterns. */
    parse_layout_optics(p,n,kind,command);
}

void validate_layout_fill_layers(Doc *d,V *n,int kind) {
    validate_layout_optics(d,n,kind);
    /* A quoted component of a qualified name does not quote the whole pattern. */
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *layer=svrf_at(args,i);
        if (!is_node(layer,N_LayerRef)) continue;
        Str name=svrf_text(svrf_field(layer,"name"));
        if (name.size && memchr(name.data,'*',name.size))
            diagnostic(d,"semantic.directive.invalid_value",lit("Quote the entire layer pattern"),
                       SVRF_ERROR,svrf_value_span(layer));
    }
}
