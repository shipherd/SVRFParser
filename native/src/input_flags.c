#include "measurement_fields.h"
#include "typed_directives.h"

enum { ACUTE=1, ANGLED, OFFGRID, SKEW, NONSIMPLE, NONSIMPLE_PATH };
static const char *const modes[]={"YES","NO",NULL};
static const char *const expected_mode="Expected YES or NO";

int input_flags_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"FLAG")) return 0;
    Str name=svrf_text(svrf_at(words,1));
    if (equals(name,"ACUTE")) return ACUTE;
    if (equals(name,"ANGLED")) return ANGLED;
    if (equals(name,"OFFGRID")) return OFFGRID;
    if (equals(name,"SKEW")) return SKEW;
    return equals(name,"NONSIMPLE") ? NONSIMPLE : 0;
}

int input_flags_path_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)>=3 && equals(svrf_text(svrf_at(words,0)),"FLAG") &&
           equals(svrf_text(svrf_at(words,1)),"NONSIMPLE") && equals(svrf_text(svrf_at(words,2)),"PATH");
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while (separator(p,end) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int word(const Parser *p,size_t i,const char *name) {
    return i<p->limit && p->t[i].tag==T_ID && at(p,i,name) &&
           !separator(p,i+1) && !field_definition(p,i);
}

static int infix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int operand(const Parser *p,size_t i) {
    if (!infix(p,i)) return 1;
    /* The following operator may already have two inputs of its own. */
    if (!field_starts_statement(p,i+1)) return 0;
    size_t right=measure_atom_end(p,nonl(p,i+2));
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int statement(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
               !separator(p,end+1) && !field_definition(p,end);
    }
    if (!part(p,i) || (separator(p,i+1) && separator(p,local_name_end(p,i)))) return 0;
    return field_definition(p,i) || infix(p,i) ||
           (p->t[i].tag==T_ID && !separator(p,i+1) && field_starts_statement(p,i));
}

static int postfix_input(const Parser *p,size_t i) {
    if (i>=p->limit || (p->t[i].tag!=T_NUM && !at(p,i,"("))) return 0;
    size_t op=p->t[i].tag==T_NUM ? i+1 : measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || separator(p,op+1) || field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1),end;
    if (at(p,op,"COPY")) end=arg;
    else if (at(p,op,"NET")) end=measure_atom_end(p,arg);
    else {
        if (!(at(p,op,"SIZE") && word(p,arg,"BY"))) {
            if (at(p,op,"WITH") && word(p,arg,"WIDTH")) arg=nonl(p,arg+1);
            else if (!has(p,op,F_MEASUREMENT_OPS)) return 0;
            if (!has(p,arg,F_COMPARISON_SYMBOLS)) return 0;
        }
        end=measure_scalar_end(p,nonl(p,arg+1),statement);
    }
    /* A prefix operation may put its own layer expression after the bound. */
    if (end==SIZE_MAX) return 0;
    size_t j=nonl(p,end);
    return j>=p->limit || p->t[j].tag==T_END || p->t[j].tag==T_PP || p->t[j].tag==T_AT ||
           at(p,j,"}") || field_definition(p,j) || (starts_line(p,j) && part(p,j+1));
}

static int polygon(const Parser *p,size_t i,int extension) {
    if (!word(p,i,"POLYGON") || infix(p,i)) return 0;
    size_t j=nonl(p,i+1);
    if (measure_key(p,j,modes) || statement(p,j)) return 1;
    /* A lone malformed switch cannot supply the coordinates of a polygon. */
    if (extension && part(p,j)) {
        size_t end=local_name_end(p,j);
        return separator(p,end) || statement(p,nonl(p,end));
    }
    return 0;
}

static int boundary(const Parser *p,size_t i) {
    return (statement(p,i) && !polygon(p,i,0)) || postfix_input(p,i);
}

static void issue(Parser *p,size_t i,Str message) {
    /* The error site belongs to the flag even when WARNINGS precedes a prefix AND. */
    size_t end=i;
    do {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t next=measure_atom_end(p,end);
            end=next==SIZE_MAX ? end+1 : next;
        } else if (part(p,end)) end=local_name_end(p,end);
        else end++;
        end=nonl(p,end);
    } while (!boundary(p,end));
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t second(Parser *p,size_t i,const char *name,const char *message) {
    size_t j=nonl(p,i+1);
    if (!word(p,j,name) || !operand(p,j)) issue(p,boundary(p,j) ? i : j,lit(message));
    return j;
}

static V *warning_count(Parser *p,size_t warnings) {
    size_t i=nonl(p,warnings+1);
    if (word(p,i,"ALL") && operand(p,i)) {
        p->i=i+1;
        return measure_option(p,"ALL",list(p->d),i);
    }
    int negative=at(p,i,"-");
    size_t j=negative || at(p,i,"+") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || separator(p,j+1) || field_definition(p,j) ||
        !operand(p,j) || postfix_input(p,j))
        issue(p,boundary(p,i) ? warnings : i,lit("Expected a warning count or ALL"));
    p->i=j+1;
    Str digits=raw(p,j);
    V *number=numv(p->d,negative ? join(p->d,lit("-"),digits) : digits);
    return measure_item(p,N_NumberLiteral,"value",number,i);
}

void parse_input_flags(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (kind==NONSIMPLE && polygon(p,i,1)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,"POLYGON",list(p->d),i));
        i=nonl(p,p->i);
    }
    int mode=measure_key(p,i,modes);
    if (mode && operand(p,i)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,modes[mode-1],list(p->d),i));
        i=nonl(p,p->i);
        if (mode==1 && kind!=NONSIMPLE) {
            if (word(p,i,"MAXIMUM") && !infix(p,i)) {
                size_t warnings=second(p,i,"WARNINGS","Expected WARNINGS after MAXIMUM");
                V *values=list(p->d);
                add(p->d,values,warning_count(p,warnings));
                add(p->d,args,measure_option(p,"MAXIMUM WARNINGS",values,i));
                i=nonl(p,p->i);
            }
            if ((kind==ACUTE || kind==SKEW) && word(p,i,"LIST") && !infix(p,i)) {
                p->i=second(p,i,"ALL","Expected ALL after LIST")+1;
                add(p->d,args,measure_option(p,"LIST ALL",list(p->d),i));
                i=nonl(p,p->i);
            }
        }
        if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected option after "),lit(command)));
    } else if (!boundary(p,i)) issue(p,i,lit(expected_mode));
    p->window=outer;
}

static int has_mode(const V *args) {
    size_t count=svrf_count(args);
    return count && !equals(svrf_text(svrf_field(svrf_at(args,count-1),"kind")),"POLYGON");
}

void validate_input_flags(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!has_mode(args)) {
        diagnostic(d,"semantic.directive.missing_argument",lit(expected_mode),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *value=(V *)svrf_at(svrf_field(svrf_at(args,i),"arguments"),0);
        double count;
        if (is_node(value,N_NumberLiteral) && (!known_scalar(d,value,&count) || count<=0 ||
            !is_integer(count) || !integral_literal(d,value)))
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive integer warning count"),
                       SVRF_ERROR,svrf_value_span(value));
    }
}

typedef struct { PPIndex *guards; PPPath *seen[NONSIMPLE_PATH+1]; } Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    int kind=input_flags_head(n);
    const V *args=svrf_field(n,"arguments");
    if (input_flags_path_head(n)) {
        /* The closed form may store the mode as the final keyword. */
        const V *words=svrf_field(n,"keywords");
        if (svrf_count(words)+svrf_count(args)!=4) return;
        const V *value=svrf_count(args) ? svrf_at(args,0) : svrf_at(words,3);
        if (svrf_typeof(value)!=SVRF_STRING || ((const Atom *)value)->quoted) return;
        Str mode=svrf_text(value);
        if (!equals(mode,"YES") && !equals(mode,"NO")) return;
        kind=NONSIMPLE_PATH;
    } else if (!kind || !has_mode(args)) return;
    Settings *settings=ctx;
    PPPath **seen=&settings->seen[kind];
    int level=pp_coverage(settings->guards,*seen,region);
    if (level) result_config_note(d,n,"semantic.input_flags.duplicate","Repeated input flag setting",level==2);
    pp_remember(settings->guards,seen,region);
}

void check_input_flags(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
