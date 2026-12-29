#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { SELECT_FILE=1, POSITION_FILE, POSTPROCESS };
static const char *const switches[]={"YES","NO",NULL};
static const char shape[]="semantic.directive.argument_shape";
static const char invalid[]="semantic.directive.invalid_value";

int pex_netlist_files_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") || !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(third,"POSTPROCESS")) return POSTPROCESS;
    if (svrf_count(words)!=4 || !equals(svrf_text(svrf_at(words,3)),"FILE")) return 0;
    if (equals(third,"SELECT")) return SELECT_FILE;
    if (equals(third,"POSITION")) return POSITION_FILE;
    return 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    /* Count inputs after the full operator (e.g. NOT INSIDE), not after NOT. */
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t right=measure_atom_end(p,nonl(p,end));
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int filename) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (field_definition(p,i)) return 1;
    /* A command word can be the first component of a compact path. */
    if (p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1 && field_starts_statement(p,i)) return 1;
    /* After a complete field, $name can be the left input of an operation. */
    if (!filename && at(p,i,"$") && i+1<p->limit && p->t[i].b.byte==p->t[i+1].a.byte) i++;
    if (!part(p,i)) return 0;
    size_t op=measure_atom_end(p,i),end;
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    const ExprHead *head=expression_head(p,op,&end);
    if (!head) end=op+1;
    size_t arg=nonl(p,end);
    static const char *const by[]={"BY",NULL};
    static const char *const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE") || (head && at(p,op,"NOT") && at(p,nonl(p,op+1),"RECTANGLE")))
        return rectangle_postfix(p,end);
    if (at(p,op,"HOLES") && measure_key(p,arg,holes)) return 1;
    int copy=at(p,end-1,"COPY");
    if (copy || at(p,end-1,"DONUT") || at(p,end-1,"HOLES")) {
        /* COPY can precede a nested operation, but an infix needs its left input. */
        if (!filename && arg<p->limit && p->t[arg].tag==T_ID && !at(p,arg+1,":") && !at(p,arg+1,"::") &&
            ((has(p,arg,F_INFIX_BP) && !at(p,arg,"BY")) || (!copy && field_starts_statement(p,arg)))) return 1;
        return !can_expr(p,arg) || field_definition(p,arg) ||
               (arg>end && (starts_line(p,arg) || op_start(p,arg)));
    }
    /* A comparison immediately after the full selector needs the preceding layer. */
    if (head && head->kind==H_NEIGHBOR && !filename) return 1; /* Optional second layer. */
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH || head->kind==H_NEIGHBOR)) ||
        at(p,end-1,"ANGLE")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_NET_NAMES || head->kind==H_TEXT)) {
        /* Prefix NET and WITH TEXT require a name, possibly wrapped or wildcarded. */
        static const char *const fields[]={"PRIMARY","DEPTH","CASE","UNIQUE","INSIDE",NULL};
        size_t after=measure_atom_end(p,arg);
        if (!filename || after==SIZE_MAX) return 1;
        size_t name=nonl(p,after);
        if (at(p,name,"?")) return 0;
        return !part(p,name) || field_definition(p,name) || field_starts_statement(p,name) ||
               (name!=after && infix_line(p,name)) || (head->kind==H_TEXT && measure_key(p,name,fields));
    }
    if (at(p,op,"AND")) {
        if (has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
        /* Single-layer prefix AND with a polygon count. */
        if (filename && has(p,measure_atom_end(p,arg),F_COMPARISON_SYMBOLS)) return 0;
    }
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view) ||
        ((at(p,op,"NET") || at(p,op,"WITH")) && head && head->kind!=H_PRIMARY))
        return !filename || !prefix_operation(p,op);
    return 0;
}

static void bad_field(Parser *p,size_t i,Str message) {
    size_t end=i;
    int unclosed=0;
    while (end<p->limit && p->t[end].tag!=T_NL && !boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close>=p->limit) unclosed=1;
            else end=close;
        } else if (p->t[end].tag==T_ID || p->t[end].tag==T_NUM || at(p,end,"$") || at(p,end,"/") ||
                   at(p,end,".") || at(p,end,"~") || at(p,end,"\\") || at(p,end,"%")) {
            /* Neither a keyword component nor the brace in ${name} ends the field. */
            end=compact_field_end(p,end,1)-1;
        }
        end=unclosed ? nonl(p,end+1) : end+1;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *postprocess(Parser *p,size_t i) {
    if (!at(p,i,"[")) bad_field(p,i,lit("Expected a bracketed PEX NETLIST POSTPROCESS command"));
    size_t close=closing_bracket(p,i);
    if (close>=p->limit) bad_field(p,i,lit("Unclosed PEX NETLIST POSTPROCESS command"));
    size_t start=nonl(p,i+1),end=close;
    if (start==close) bad_field(p,close,lit("Expected a postprocessing command"));
    while (p->t[end-1].tag==T_NL) end--;
    /* Keep shell quoting and adjacency intact, without parsing SVRF expressions. */
    Doc *d=p->d;
    Span span=range(p,start,end);
    V *body=node(d,N_OperationClause,span);
    field(body,"text",strv(d,verbatim_source(d,span)));
    p->i=close+1;
    V *brackets=node(d,N_BracketExpr,range(p,i,p->i));
    add(d,array_field(d,brackets,"items"),body);
    return brackets;
}

static V *file_field(Parser *p,size_t i,int kind) {
    int key=kind==POSITION_FILE ? measure_key(p,i,switches) : 0;
    if (key && compact_field_end(p,i,1)==i+1) {
        p->i=i+1;
        return measure_option(p,switches[key-1],list(p->d),i);
    }
    int quoted=p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) bad_field(p,i,lit("Unterminated netlist filename"));
    V *value=field_literal(p,NULL,1);
    if (!value) bad_field(p,i,lit("Expected a netlist filename"));
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,p->i));
    field(name,quoted ? "value" : "name",value);
    return name;
}

void parse_pex_netlist_files(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    if (kind==POSTPROCESS) add(p->d,args,postprocess(p,nonl(p,p->i)));
    size_t i;
    while (!boundary(p,i=nonl(p,p->i),!svrf_count(args))) {
        /* Keep POSITION FILE arity errors in the existing semantic category. */
        if (svrf_count(args) && kind!=POSITION_FILE)
            bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
        add(p->d,args,file_field(p,i,kind));
    }
}

static void issue(Doc *d,const V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}

static int missing_env_name(Str path) {
    /* Only a component-leading dollar introduces a pathname variable. */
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

void validate_pex_netlist_files(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments"),*first=svrf_at(args,0);
    if (kind==POSITION_FILE && svrf_count(args)!=1)
        issue(d,n,shape,"PEX NETLIST POSITION FILE expects exactly one value");
    else if (!first)
        issue(d,n,"semantic.directive.missing_argument","Expected a netlist filename");
    else if (is_node(first,N_StringLiteral) || is_node(first,N_TraceName)) {
        Str path=svrf_text(svrf_field(first,is_node(first,N_StringLiteral) ? "value" : "name"));
        if (!path.size) issue(d,first,invalid,"Expected a nonempty netlist filename");
        else if (missing_env_name(path))
            issue(d,first,invalid,"Expected an environment variable name in netlist filename");
    } else if (kind==POSTPROCESS) {
        const V *body=svrf_at(svrf_field(first,"items"),0);
        Str text=svrf_text(svrf_field(body,"text"));
        if (equals(text,"\"\"") || equals(text,"''"))
            issue(d,body,invalid,"Expected a nonempty postprocessing command");
    }
}

typedef struct { PPIndex *guards; PPPath *selected; } Selection;

static void collect_selection(Doc *d,V *n,PPRegion *r,int certain,void *ctx) {
    (void)d;
    Selection *s=ctx;
    if (certain && is_node(n,N_Directive) && pex_netlist_files_head(n)==SELECT_FILE && svrf_count(get(n,"arguments")))
        pp_remember(s->guards,&s->selected,r);
}

static void check_prune(Doc *d,V *n,PPRegion *r,int certain,void *ctx) {
    Selection *s=ctx;
    if (!certain || !is_node(n,N_Directive) || svrf_count(get(n,"keywords"))!=2 ||
        !pex_netlist_head(n) || !pp_reachable(s->selected,r)) return;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption) && equals(svrf_text(svrf_field(arg,"kind")),"PRUNE")) {
            issue(d,arg,shape,"PRUNE conflicts with PEX NETLIST SELECT FILE");
            break;
        }
    }
}

void check_pex_netlist_files(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Selection s={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,collect_selection,&s);
    if (s.selected) pp_visit_configuration(d,statements,guards,root,check_prune,&s);
}
