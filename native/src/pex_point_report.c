#include "measurement_fields.h"
#include "typed_directives.h"

enum { UNIT_LENGTH_KEY=1, DBU_KEY, LAYOUT_KEY, SOURCE_KEY, VIEW_KEY, PORT_KEY };
static const char *const keys[]={"UNIT_LENGTH","DBU","LAYOUTNAMES","SOURCENAMES","CALIBREVIEW","SAMEPORT",NULL};

int pex_point_report_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"REPORT") && equals(svrf_text(svrf_at(words,2)),"POINT2POINT");
}

static int prefix_operation(const Parser *p,size_t op,size_t arg) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,arg);
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int operand) {
    static const char *const by[]={"BY",NULL};
    static const char *const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (!part(p,i)) return 0;
    size_t stop=compact_field_end(p,i,1);
    if ((at(p,stop-1,":") || at(p,stop-1,"::")) &&
        !(stop<p->limit && p->t[stop].tag==T_STR && p->t[stop-1].b.byte==p->t[stop].a.byte)) return 0;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && stop==i+1 && field_starts_statement(p,i))) return 1;

    /* A second filename may start with an operator word. */
    size_t op=name_end(p,i),end;
    if (op>=p->limit || p->t[op].tag!=T_ID || compact_field_end(p,op,1)!=op+1 ||
        at(p,op+1,":") || at(p,op+1,"::") || field_definition(p,op)) return 0;
    const ExprHead *head=expression_head(p,op,&end);
    if (!head) end=op+1;
    size_t arg=nonl(p,end);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE") || (head && at(p,op,"NOT") && at(p,nonl(p,op+1),"RECTANGLE")))
        return rectangle_postfix(p,end);
    if (at(p,op,"HOLES") && measure_key(p,arg,holes)) return 1;
    if (at(p,end-1,"COPY") || at(p,end-1,"DONUT") || at(p,end-1,"HOLES"))
        return !can_expr(p,arg) || field_definition(p,arg) ||
               (arg>end && (starts_line(p,arg) || op_start(p,arg)));

    /* A comparison directly after a selector needs the preceding layer. */
    if (head && head->kind==H_NEIGHBOR && !operand) return 1;
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH || head->kind==H_NEIGHBOR)) ||
        at(p,end-1,"ANGLE")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_NET_NAMES || head->kind==H_TEXT)) {
        static const char *const fields[]={"PRIMARY","DEPTH","CASE","UNIQUE","INSIDE",NULL};
        size_t after=measure_atom_end(p,arg);
        if (!operand || after==SIZE_MAX) return 1;
        size_t name=nonl(p,after);
        if (at(p,name,"?")) return 0;
        return !part(p,name) || field_definition(p,name) || field_starts_statement(p,name) ||
               (name!=after && infix_line(p,name)) || (head->kind==H_TEXT && measure_key(p,name,fields));
    }
    if (at(p,op,"AND")) {
        if (has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
        /* Counted AND takes just one layer, even with a wrapped comparison. */
        size_t after=measure_atom_end(p,arg);
        if (after!=SIZE_MAX && has(p,nonl(p,after),F_COMPARISON_SYMBOLS)) return 0;
    }
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view) || ((at(p,op,"NET") || at(p,op,"WITH")) && head && head->kind!=H_PRIMARY))
        return !operand || !prefix_operation(p,op,arg);
    return 0;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            end=after==SIZE_MAX ? end+1 : after;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static int key_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && compact_field_end(p,i,1)==i+1 ? k : 0;
}

static V *filename(Parser *p,size_t i) {
    int quoted=p->t[i].tag==T_STR;
    if (quoted) {
        if (!closed_quoted_field(raw(p,i))) issue(p,i,"Unterminated report filename");
    } else {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) issue(p,last,"Incomplete report filename");
    }
    V *value=field_literal(p,NULL,1);
    if (!value) issue(p,i,"Expected a report filename");
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
}

static V *option(Parser *p,size_t i,int k) {
    V *values=list(p->d);
    p->i=i+1;
    if (k==PORT_KEY) {
        size_t j=nonl(p,p->i);
        if (!boundary(p,j,1)) {
            if (p->t[j].tag!=T_ID || compact_field_end(p,j,1)!=j+1 || key_at(p,j))
                issue(p,j,"Expected OPEN or SHORT after SAMEPORT");
            p->i=j+1;
            V *choice=node(p->d,N_GeometryOption,range(p,j,p->i));
            field(choice,"kind",strv(p->d,upper(p->d,raw(p,j))));
            field(choice,"arguments",list(p->d));
            add(p->d,values,choice);
        }
    }
    return measure_option(p,keys[k-1],values,i);
}

void parse_pex_point_report(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int k=key_at(p,i);
    if ((k==UNIT_LENGTH_KEY || k==DBU_KEY) && !boundary(p,i,1)) {
        add(p->d,args,option(p,i,k));
        i=nonl(p,p->i);
    }
    if (boundary(p,i,1)) return;
    if (key_at(p,i)) issue(p,i,"Expected a point input filename");
    add(p->d,args,filename(p,i));
    i=nonl(p,p->i);
    if (!key_at(p,i) && !boundary(p,i,1)) {
        add(p->d,args,filename(p,i));
        i=nonl(p,p->i);
    }
    for (int group=SOURCE_KEY;group<=PORT_KEY;group++) {
        k=key_at(p,i);
        if ((k==group || (group==SOURCE_KEY && k==LAYOUT_KEY)) && !boundary(p,i,1)) {
            add(p->d,args,option(p,i,k));
            i=nonl(p,p->i);
        }
    }
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field in PEX REPORT POINT2POINT");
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

static int is_option(const V *arg,const char *key) {
    return is_node(arg,N_GeometryOption) && equals(svrf_text(svrf_field(arg,"kind")),key);
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_node_span(site));
}

void validate_pex_point_report(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    int source=0,input=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) {
            input=1;
            Str path=svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
            if (!path.size) invalid(d,arg,"Expected a nonempty report filename");
            else if (missing_env_name(path)) invalid(d,arg,"Expected an environment variable name in report filename");
        } else if (is_option(arg,"SOURCENAMES")) source=1;
        else if (is_option(arg,"CALIBREVIEW") && !source) invalid(d,arg,"CALIBREVIEW requires SOURCENAMES");
        else if (is_option(arg,"SAMEPORT")) {
            const V *choice=svrf_at(svrf_field(arg,"arguments"),0);
            if (!is_option(choice,"OPEN") && !is_option(choice,"SHORT"))
                invalid(d,choice ? choice : arg,"SAMEPORT expects OPEN or SHORT");
        }
    }
    if (!input)
        diagnostic(d,"semantic.directive.argument_shape",lit("Expected a point input filename"),SVRF_ERROR,svrf_node_span(n));
}

typedef struct {
    PPIndex *guards;
    PPPath *outputs,*views;
} Formats;

static void collect_format(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive) || svrf_count(get(n,"keywords"))!=2 || !pex_netlist_head(n)) return;
    const V *args=get(n,"arguments");
    if (!svrf_count(args)) return;
    Formats *formats=ctx;
    size_t index=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
    pp_remember(formats->guards,&formats->outputs,region);
    if (is_option(svrf_at(args,index),"CALIBREVIEW")) pp_remember(formats->guards,&formats->views,region);
}

static void check_format(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pex_point_report_head(n)) return;
    Formats *formats=ctx;
    const V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *site=(V *)svrf_at(args,i);
        if (!is_option(site,"CALIBREVIEW") || !is_option(svrf_at(args,i-1),"SOURCENAMES")) continue;
        int level=pp_coverage_excluding(formats->guards,formats->outputs,formats->views,region);
        if (level) result_config_note(d,site,"semantic.pex.point2point_format",
                                      "CALIBREVIEW requires CalibreView netlist output",certain && level==2);
    }
}

void check_pex_point_report(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Formats formats={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_format,&formats);
    pp_visit_configuration(d,statements,guards,root,check_format,&formats);
}
