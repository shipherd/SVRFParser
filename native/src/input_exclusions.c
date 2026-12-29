#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { EXCLUDE_CELL=1, EXCLUDE_LAYER };

int input_exclusions_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"EXCLUDE")) return 0;
    Str key=svrf_text(svrf_at(words,1));
    if (equals(key,"CELL")) return EXCLUDE_CELL;
    if (equals(key,"ACUTE") || equals(key,"ANGLED") || equals(key,"OFFGRID") || equals(key,"SKEW"))
        return EXCLUDE_LAYER;
    return 0;
}

static V *wrapped_name(Parser *p,size_t i,int kind) {
    /* A line comment may precede a qualifier, even after a command word. */
    if (!part(p,i) || p->t[i].tag==T_NUM) return NULL;
    size_t sep=nonl(p,i+1);
    if (!at(p,sep,":") && !at(p,sep,"::")) return NULL;
    size_t end=name_end(p,i);
    if (p->t[end-1].a.line==p->t[i].a.line || field_definition(p,i) || next_layer_infix(p)) return NULL;
    for (size_t j=i;j<end;j++) {
        Tag tag=p->t[j].tag;
        if (tag==T_NL && (at(p,j-1,":") || at(p,j-1,"::")))
            layer_field_issue(p,j-1,"Incomplete qualified name");
        if (tag==T_STR && !closed_quoted_field(raw(p,j))) layer_field_issue(p,j,"Unterminated name");
        if (tag==T_ID && memchr(raw(p,j).data,'?',raw(p,j).size)) layer_field_issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    Str source=pack(p,i,end,0,0,0);
    if (kind==EXCLUDE_CELL) return measure_item(p,N_TraceName,"name",strv(p->d,source),i);
    Str id=pack(p,i,end,0,1,1);
    V *value=spelled_str(p->d,id,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static V *cell_name(Parser *p,size_t i) {
    if (at(p,i,"*")) layer_field_issue(p,i,"Quote cell name wildcards");
    if (!part(p,i) && !at(p,i,"$")) layer_field_issue(p,i,"Expected a cell name");
    if (p->t[i].tag==T_STR || (p->t[i].tag==T_ID && (at(p,i+1,":") || at(p,i+1,"::"))))
        return layer_field_operand(p,i,1);
    /* Preserve compact names, variables and leading zeroes as cell spelling. */
    size_t end=compact_field_end(p,i,0);
    if (at(p,i,"$")) {
        size_t j=i+2;
        if (at(p,i+1,"{")) while (j<end && !at(p,j,"}")) j++;
        if (end==i+1 || (at(p,i+1,"{") && j==end)) layer_field_issue(p,i,"Incomplete cell variable");
    }
    for (size_t j=i;j<end;j++)
        if (at(p,j,"*")) layer_field_issue(p,j,"Quote cell name wildcards");
    if (at(p,end-1,":") || at(p,end-1,"::"))
        layer_field_issue(p,end-1,"Incomplete qualified cell name");
    p->i=end;
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_input_exclusions(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        V *wrapped=wrapped_name(p,i,kind);
        if (wrapped) add(p->d,args,wrapped);
        else if (layer_field_boundary(p,i,1)) break;
        else if (kind==EXCLUDE_CELL) add(p->d,args,cell_name(p,i));
        else {
            if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
                layer_field_issue(p,i,"Expected an original layer name");
            add(p->d,args,layer_field_operand(p,i,0));
        }
    }
    p->window=outer;
}

void validate_input_exclusions(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an exclusion name"),
                   SVRF_ERROR,svrf_node_span(n));
    /* Named original layers are resolved by the caller in the active scope. */
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *unsupported,*other;
} Formats;

static void collect_format(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!is_node(n,N_Directive) || result_control(n)!=RC_LAYOUT_SYSTEM) return;
    Formats *formats=ctx;
    V *words=get(n,"keywords");
    Str format=svrf_text(svrf_count(words)>2 ? svrf_at(words,2) : svrf_at(get(n,"arguments"),0));
    int blocked=certain && layout_system_setting(NULL,n)!=LF_UNKNOWN &&
                (equals(format,"ASCII") || equals(format,"SPICE"));
    pp_remember(formats->guards,blocked ? &formats->unsupported : &formats->other,region);
}

static void check_cell(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || input_exclusions_head(n)!=EXCLUDE_CELL ||
        !svrf_count(get(n,"arguments"))) return;
    Formats *formats=ctx;
    int level=pp_coverage_excluding(formats->guards,formats->unsupported,formats->other,region);
    if (level) result_config_note(d,n,"semantic.input_exclusions.layout",
                                  "EXCLUDE CELL is unavailable for this layout format",level==2);
}

void check_input_exclusions(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Formats formats={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_format,&formats);
    if (formats.unsupported) pp_visit_configuration(d,statements,guards,root,check_cell,&formats);
}
