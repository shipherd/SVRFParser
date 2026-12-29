#include "directive_scalars.h"
#include "typed_directives.h"
#include <string.h>

enum { CHECK_DRC=1, CHECK_ERC };
enum { MODE_COMMENTS=1, MODE_ALL, MODE_RFI, MODE_NONE };
static const char *const modes[]={"COMMENTS","ALL","RFI","NONE",NULL};

int drc_check_text_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,1)),"CHECK") ||
        !equals(svrf_text(svrf_at(words,2)),"TEXT")) return 0;
    Str family=svrf_text(svrf_at(words,0));
    if (equals(family,"DRC")) return CHECK_DRC;
    if (equals(family,"ERC")) return CHECK_ERC;
    return 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    static const char *const selections[]={"NOT","WITH","NET",NULL};
    static const char *const copy[]={"COPY",NULL},*const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (!part(p,i) && !at(p,i,"(")) return scalar_boundary(p,i,0);
    if (p->t[i].tag==T_ID || p->t[i].tag==T_NUM) {
        size_t end=compact_field_end(p,i,1);
        /* A dangling qualifier cannot borrow the next statement's name. */
        if (separator(p,end-1) && (end>=p->limit || p->t[end].tag!=T_STR ||
            p->t[end-1].b.byte!=p->t[end].a.byte)) return 0;
        if (end>i+1 && !separator(p,i+1)) return field_definition(p,i);
        if (end==i+1 && p->t[i].tag==T_ID && field_starts_statement(p,i)) return 1;
    }
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || compact_field_end(p,op,1)!=op+1)
        return field_definition(p,i);
    /* Look past the complete operator before deciding whether it needs a left input. */
    if (measure_key(p,op,selections)) {
        size_t end;
        const ExprHead *h=expression_head(p,op,&end);
        if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || !strcmp(h->name,"NOT ANGLE")))
            return has(p,nonl(p,end),F_COMPARISON_SYMBOLS);
        if (h && h->kind==H_NET) return !prefix_operation(p,op);
    }
    if (at(p,i,"(") && !measure_key(p,op,copy)) return infix_line(p,i);
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return !prefix_operation(p,op);
    if (measure_key(p,op,size) && measure_key(p,nonl(p,op+1),by)) return 1;
    if ((has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && !separator(p,op+1) &&
        !field_definition(p,op) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    return scalar_boundary(p,i,0);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            end=after!=SIZE_MAX ? after : end+1;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

void parse_drc_check_text(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int mode,previous=0;
    /* A mode word inside a compact filename belongs to the filename. */
    for (;;) {
        if (boundary(p,i)) return;
        mode=measure_key(p,i,modes);
        if (!mode || compact_field_end(p,i,1)!=i+1) break;
        if (previous && ((previous!=MODE_COMMENTS && previous!=MODE_ALL) || mode!=MODE_RFI))
            issue(p,i,"Unexpected CHECK TEXT option");
        p->i=i+1;
        add(p->d,args,measure_option(p,modes[mode-1],list(p->d),i));
        previous=mode;
        i=nonl(p,p->i);
    }
    if (!previous && kind==CHECK_ERC) issue(p,i,"Expected an ERC CHECK TEXT option before the filename");
    if (p->t[i].tag==T_ID || p->t[i].tag==T_NUM) {
        size_t last=compact_field_end(p,i,1)-1;
        if (separator(p,last)) issue(p,last,"Incomplete CHECK TEXT filename");
    }
    int quoted=p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,"Unterminated CHECK TEXT filename");
    V *value=field_literal(p,NULL,1);
    if (!value) issue(p,i,"Expected a CHECK TEXT filename");
    add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
    i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,"Unexpected field after CHECK TEXT filename");
}

static int missing_env_name(Str path) {
    for (size_t i=0;i<path.size;i++) {
        if (path.data[i]!='$' || (i && path.data[i-1]!='/')) continue;
        if (++i==path.size || path.data[i]=='/') return 1;
        if (path.data[i]!='{') continue;
        size_t start=++i;
        while (i<path.size && path.data[i]!='/' && path.data[i]!='}') i++;
        if (i==start || i==path.size || path.data[i]!='}') return 1;
    }
    return 0;
}

void validate_drc_check_text(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args);
    if (!count) {
        diagnostic(d,"semantic.directive.missing_argument",
                   lit(kind==CHECK_DRC ? "CHECK TEXT requires an option or filename" : "CHECK TEXT requires an option"),
                   SVRF_ERROR,svrf_value_span(n));
        return;
    }
    const V *name=svrf_at(args,count-1);
    if (is_node(name,N_GeometryOption)) return;
    Str path=svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
    if (!path.size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty CHECK TEXT filename"),
                   SVRF_ERROR,svrf_value_span(name));
    else if (missing_env_name(path))
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected an environment variable name in CHECK TEXT filename"),
                   SVRF_ERROR,svrf_value_span(name));
}

typedef struct { PPIndex *guards; PPPath *seen[2]; } CheckText;

static void check_once(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !svrf_count(get(n,"arguments"))) return;
    int kind=drc_check_text_head(n);
    if (!kind) return;
    CheckText *state=ctx;
    PPPath **owners=&state->seen[kind-1];
    int level=pp_coverage(state->guards,*owners,region);
    if (level) result_config_note(d,n,"semantic.results.duplicate",
                                  kind==CHECK_DRC ? "Repeated DRC CHECK TEXT" : "Repeated ERC CHECK TEXT",level==2);
    pp_remember(state->guards,owners,region);
}

void check_drc_check_text(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    CheckText state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_once,&state);
}
