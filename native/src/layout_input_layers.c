#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { INPUT_MERGE=1, INPUT_TOP };
static const char *const modes[]={"YES","NO",NULL};

int layout_input_layers_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"LAYOUT")) return 0;
    Str key=svrf_text(svrf_at(words,1));
    if (svrf_count(words)==3 && equals(key,"TOP") && equals(svrf_text(svrf_at(words,2)),"LAYER"))
        return INPUT_TOP;
    if (svrf_count(words)==4 && equals(key,"MERGE") && equals(svrf_text(svrf_at(words,2)),"ON") &&
        equals(svrf_text(svrf_at(words,3)),"INPUT")) return INPUT_MERGE;
    return 0;
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int postfix(const Parser *p,size_t op) {
    if (op>=p->limit || p->t[op].tag!=T_ID) return 0;
    size_t j=nonl(p,op+1);
    if (qualifier(p,j) || field_definition(p,op)) return 0;
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
    if (at(p,op,"NET") && j<p->limit && p->t[j].tag==T_STR)
        return layer_field_boundary(p,nonl(p,j+1),1);
    if (at(p,op,"WITH") && measure_key(p,j,width)) j=nonl(p,j+1);
    else if (!has(p,op,F_MEASUREMENT_OPS) && !at(p,op,"AND")) return 0;
    return has(p,j,F_COMPARISON_SYMBOLS);
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count operands after the full head, including multiword negations. */
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

/* SIZE_MAX leaves the entire following statement with its own parser. */
static size_t input_field_end(Parser *p,size_t i) {
    if (!part(p,i)) {
        if (at(p,i,"(") && postfix(p,measure_atom_end(p,i))) return SIZE_MAX;
        return layer_field_boundary(p,i,1) ? SIZE_MAX : i+1;
    }
    /* A line can wrap before a qualifier but not after it. Check before
       definition lookahead can borrow the next assignment or rule name. */
    size_t end=layer_field_end(p,i),sep,stop;
    while (qualifier(p,sep=nonl(p,end))) {
        if (sep==end || !part(p,sep+1)) layer_field_issue(p,sep,"Incomplete qualified name");
        end=layer_field_end(p,sep+1);
    }
    if (field_definition(p,i) || (end==i+1 && p->t[i].tag==T_ID && field_starts_statement(p,i) &&
        (!at(p,i,"MASK") || manual_at(p,i,&stop)))) return SIZE_MAX;
    Parser view=*p;
    view.i=i;
    if (postfix(p,end)) return SIZE_MAX;
    if (next_layer_infix(&view)) {
        if (at(p,end,"NOT")) {
            size_t op=nonl(p,end+1);
            if (has(p,op,F_MEASUREMENT_OPS) && !qualifier(p,op+1) && !field_definition(p,op))
                return postfix(p,op) ? SIZE_MAX : end;
        }
        if (!prefix_operation(p,end)) return SIZE_MAX;
    }
    return end;
}

static V *qualified_layer(Parser *p,size_t i,size_t end) {
    for (size_t j=i;j<end;j++) {
        Tag tag=p->t[j].tag;
        if (tag==T_STR && !closed_quoted_field(raw(p,j))) layer_field_issue(p,j,"Unterminated name");
        Str word=raw(p,j);
        if (tag==T_ID && memchr(word.data,'?',word.size)) layer_field_issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    V *name=spelled_str(p->d,pack(p,i,end,0,1,1),pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",name,i);
}

void parse_layout_input_layers(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t conflict=SIZE_MAX;
    int switched=0;
    for (;;) {
        size_t i=nonl(p,p->i),end=input_field_end(p,i);
        if (end==SIZE_MAX) {
            if (conflict!=SIZE_MAX) {
                p->window.claimed=p->recovery_stop=i;
                syntax_at(p,conflict,lit("A merge switch must appear alone"));
            }
            break;
        }
        int mode=kind==INPUT_MERGE && end==i+1 ? measure_key(p,i,modes) : 0;
        if (svrf_count(args) && conflict==SIZE_MAX && (mode || switched)) conflict=i;
        if (end>i+1 && p->t[i].tag!=T_NUM) {
            add(p->d,args,qualified_layer(p,i,end));
        } else if (mode) {
            p->i=i+1;
            add(p->d,args,measure_option(p,modes[mode-1],list(p->d),i));
            switched=1;
        } else if (kind==INPUT_MERGE && (p->t[i].tag==T_NUM || at(p,i,"+") || at(p,i,"-"))) {
            size_t j=p->t[i].tag==T_NUM ? i : nonl(p,i+1);
            if (j>=p->limit || p->t[j].tag!=T_NUM || (j!=i && input_field_end(p,j)==SIZE_MAX))
                layer_field_issue(p,i,"Expected an original layer number");
            Str digits=raw(p,j);
            if (at(p,i,"-")) digits=join(p->d,lit("-"),digits);
            p->i=j+1;
            add(p->d,args,measure_item(p,N_NumberLiteral,"value",numv(p->d,digits),i));
        } else {
            if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
                layer_field_issue(p,i,"Expected an original layer name");
            add(p->d,args,layer_field_operand(p,i,0));
        }
    }
    p->window=outer;
}

void validate_layout_input_layers(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        const char *message=kind==INPUT_TOP ? "Expected an argument for LAYOUT TOP LAYER" :
                                             "Expected an argument for LAYOUT MERGE ON INPUT";
        diagnostic(d,"semantic.directive.missing_argument",lit(message),SVRF_ERROR,svrf_node_span(n));
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (is_node(arg,N_NumberLiteral)) {
            if (original_layer_number(d,arg)<0)
                diagnostic(d,"semantic.layout_input_layers.layer_number",
                           lit("Original layer number must be an integer from 0 to 1048575"),
                           SVRF_ERROR,svrf_node_span(arg));
        } else if (is_node(arg,N_StringLiteral) && !svrf_text(get(arg,"value")).size) {
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_node_span(arg));
        }
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *seen,*switches;
} MergeSettings;

static void check_merge(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || layout_input_layers_head(n)!=INPUT_MERGE) return;
    const V *first=svrf_at(get(n,"arguments"),0);
    if (!first) return;
    MergeSettings *settings=ctx;
    int mode=is_node(first,N_GeometryOption);
    int level=pp_coverage(settings->guards,mode ? settings->seen : settings->switches,region);
    if (level) result_config_note(d,n,"semantic.layout_input_layers.duplicate",
                                  "LAYOUT MERGE ON INPUT cannot repeat with YES or NO",level==2);
    pp_remember(settings->guards,&settings->seen,region);
    if (mode) pp_remember(settings->guards,&settings->switches,region);
}

void check_layout_input_layers(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    MergeSettings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_merge,&settings);
}
