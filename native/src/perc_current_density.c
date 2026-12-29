#include "measurement_fields.h"
#include "typed_directives.h"

enum { CD_LAYER=1, CD_DEFAULT };
enum { CONSTRAINT_KEY=1, VALUE_KEY, CMACRO_KEY };
static const char *const keys[]={"CONSTRAINT","VALUE","CMACRO",NULL};

int perc_current_density_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PERC") ||
        !equals(svrf_text(svrf_at(words,1)),"LDL") ||
        !equals(svrf_text(svrf_at(words,2)),"CD")) return 0;
    if (svrf_count(words)==3) return CD_LAYER;
    if (svrf_count(words)==4 && equals(svrf_text(svrf_at(words,3)),"CONSTRAINT")) return CD_DEFAULT;
    return 0;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || field_definition(p,i) || infix_at(p,i)) return 1;
    return p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
            else {
                /* Retain an initial program binding, not a following layer definition. */
                size_t first=nonl(p,end+1),rhs=first+2;
                if (rhs<p->limit && p->t[first].tag==T_ID && at(p,first+1,"=") &&
                    (p->t[rhs].tag==T_NUM || at(p,rhs,"[") ||
                     (p->t[rhs].tag==T_ID && at(p,rhs+1,"(")))) end=rhs-1;
            }
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t checked_name_end(Parser *p,size_t i) {
    /* A dangling qualifier must not pull in the next row's definition. */
    size_t end=i+1;
    while (at(p,end,":") || at(p,end,"::")) {
        if (!part(p,end+1)) issue(p,end,lit("Expected a qualified name"));
        end+=2;
    }
    return end;
}

static V *layer(Parser *p,size_t i) {
    Doc *d=p->d;
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || measure_key(p,i,keys))
        issue(p,i,lit("Expected a current-density layer"));
    size_t end=checked_name_end(p,i);
    if (boundary(p,i)) issue(p,i,lit("Expected a current-density layer"));
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            issue(p,j,lit("Unterminated quoted layer name"));
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str name=pack(p,i,end,0,1,1),original=pack(p,i,end,0,0,0);
    V *id=equal(name,original) ? strv(d,name) : spelled_str(d,name,original,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",id,i);
}

static V *number_field(Parser *p) {
    /* GeometryOption prints a negative literal in parentheses. */
    size_t start=nonl(p,p->i);
    int grouped=field_take(p,"(");
    size_t i=nonl(p,p->i),j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (part(p,j)) checked_name_end(p,j);
    if (j>=p->limit || p->t[j].tag!=T_NUM || boundary(p,j))
        issue(p,i,lit("VALUE requires a number"));
    Str digits=at(p,i,"-") ? join(p->d,lit("-"),raw(p,j)) : raw(p,j);
    p->i=j+1;
    if (grouped && !field_take(p,")"))
        issue(p,nonl(p,p->i),lit("Expected ')' after VALUE number"));
    return measure_item(p,N_NumberLiteral,"value",numv(p->d,digits),start);
}

static int stop_macro(const Parser *p,size_t i) {
    return at(p,i,"CONSTRAINT") || at(p,i,"VALUE") || boundary(p,i);
}

V *perc_cd_program(Parser *p,size_t i) {
    Doc *d=p->d;
    size_t close=closing_bracket(p,i);
    if (close>=p->limit || nonl(p,i+1)==close)
        issue(p,i,lit("Expected a nonempty bracketed current-density program"));
    p->i=close+1;
    Span span=range(p,i,p->i);
    V *script=node(d,N_TvfScript,span);
    field(script,"content",strv(d,verbatim_source(d,span)));
    field(script,"body",list(d));
    field(script,"parse_status",strv(d,lit("opaque")));
    return script;
}

static V *limit_field(Parser *p,size_t i,int per_layer) {
    Doc *d=p->d;
    int key=measure_key(p,i,keys);
    if (key==VALUE_KEY && !infix_at(p,i)) {
        p->i=i+1;
        V *args=list(d);
        add(d,args,number_field(p));
        return measure_option(p,"VALUE",args,i);
    }
    if (!per_layer) issue(p,i,lit("Expected VALUE for the default current-density limit"));
    if (at(p,i,"[")) return perc_cd_program(p,i);
    if (key==CMACRO_KEY && !infix_at(p,i)) {
        size_t j=nonl(p,i+1);
        if (part(p,j)) checked_name_end(p,j);
        if (!part(p,j) || boundary(p,j)) issue(p,j,lit("Expected a program macro name"));
        p->i=i;
        return macro_invocation_until(p,1,stop_macro);
    }
    issue(p,i,lit("Expected VALUE or a current-density program"));
    return NULL;
}

void parse_perc_current_density(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    /* A qualified layer or a new definition can start with CONSTRAINT. */
    if (kind==CD_DEFAULT && (at(p,p->i,":") || at(p,p->i,"::") ||
                             field_definition(p,p->i-1) || infix_at(p,p->i-1))) {
        ((List *)get(n,"keywords"))->n--;
        p->i--;
        kind=CD_LAYER;
        command="PERC LDL CD";
    }
    size_t i=nonl(p,p->i);
    if (kind==CD_LAYER) {
        add(p->d,args,layer(p,i));
        i=nonl(p,p->i);
        if (measure_key(p,i,keys)!=CONSTRAINT_KEY || infix_at(p,i))
            issue(p,i,lit("Expected CONSTRAINT after the current-density layer"));
        p->i=i+1;
        V *values=list(p->d);
        add(p->d,values,limit_field(p,nonl(p,p->i),1));
        add(p->d,args,measure_option(p,"CONSTRAINT",values,i));
    } else add(p->d,args,limit_field(p,i,0));
    i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

void validate_perc_current_density(Doc *d,V *n,int kind) {
    const V *args=get(n,"arguments"),*limit=svrf_at(args,0);
    if (kind==CD_LAYER) {
        const V *name=svrf_field(limit,is_node(limit,N_StringLiteral) ? "value" : "name");
        if (!svrf_text(name).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_value_span(limit));
        limit=svrf_at(svrf_field(svrf_at(args,1),"arguments"),0);
    }
    if (is_node(limit,N_GeometryOption)) {
        const V *value=svrf_at(svrf_field(limit,"arguments"),0);
        double x;
        if (!numeric(d,value,&x) || x<0)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonnegative current-density limit"),
                       SVRF_ERROR,svrf_value_span(value));
    }
}
