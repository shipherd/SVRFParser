#include "measurement_fields.h"
#include "typed_directives.h"

enum { DB_LAYER=1, DB_CONNECTIVITY_LAYER };

int lvs_db_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"LVS") ||
        !equals(svrf_text(svrf_at(words,1)),"DB") ||
        !equals(svrf_text(svrf_at(words,count-1)),"LAYER")) return 0;
    if (count==3) return DB_LAYER;
    return equals(svrf_text(svrf_at(words,2)),"CONNECTIVITY") ? DB_CONNECTIVITY_LAYER : 0;
}

void parse_lvs_db(Parser *p,V *n,int kind,const char *command) {
    if (kind==DB_CONNECTIVITY_LAYER) p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    named_layers(p,get(n,"arguments"),command,NULL);
}

void validate_lvs_db(Doc *d,V *n,int kind) {
    const V *layers=svrf_field(n,"arguments");
    if (!kind) return;
    /* The caller resolves layer references and polygon kinds in the active scope. */
    for (size_t i=0;i<svrf_count(layers);i++) {
        const V *layer=svrf_at(layers,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
            diagnostic(d,"semantic.lvs_db.name",lit("Expected a nonempty layer name"),SVRF_ERROR,svrf_node_span(layer));
    }
}
