#include "directive_scalars.h"
#include "typed_directives.h"

enum { K_OVERFLOW=1, K_ALL, K_HCELL, K_PRIMARY };
static const char *const keys[]={"OVERFLOW","ALL","HCELL_ONLY","PRIMARY_ONLY",NULL};
static const char *const expected_count="Expected a number or ALL after TEXT PRINT MAXIMUM";
static const char *const invalid="semantic.directive.invalid_value";

int text_print_maximum_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"TEXT") &&
           equals(svrf_text(svrf_at(words,1)),"PRINT") && equals(svrf_text(svrf_at(words,2)),"MAXIMUM");
}

static int boundary(const Parser *p,size_t i,int operand) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (i>=p->limit) return 1;
    if (p->t[i].tag==T_ID || p->t[i].tag==T_NUM) {
        size_t end=compact_field_end(p,i,1);
        if (at(p,end-1,":") || at(p,end-1,"::")) return 0;
        if (end>i+1 && !at(p,i+1,":") && !at(p,i+1,"::")) return field_definition(p,i);
    }
    /* A group cannot be the count or filename before a prefix operation. */
    if (scalar_boundary(p,i,operand && !at(p,i,"("))) return 1;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID) return 0;
    if (measure_key(p,op,size)) return measure_key(p,nonl(p,op+1),by);
    return (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && !at(p,op+1,":") && !at(p,op+1,"::") &&
           !field_definition(p,op) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            end=after!=SIZE_MAX ? after : end+1;
        } else if (at(p,end,"+") || at(p,end,"-")) end++;
        else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    if (!k || compact_field_end(p,i,1)!=i+1) return 0;
    if (!boundary(p,i,1)) return k;
    /* A filename can start with an infix word. A mode or new statement is not its RHS. */
    if (k==K_OVERFLOW && i+1<p->limit && p->t[i+1].tag==T_ID) {
        size_t rhs=nonl(p,i+2);
        if (compact_field_end(p,i+1,1)>i+2) return k;
        if (!field_starts_statement(p,i+1) && (measure_key(p,rhs,keys) || field_starts_statement(p,rhs))) return k;
    }
    return 0;
}

static V *flag(Parser *p,size_t i,int k) {
    p->i=i+1;
    return measure_option(p,keys[k-1],list(p->d),i);
}

static V *limit_field(Parser *p,size_t i) {
    if (key(p,i)==K_ALL) return flag(p,i,K_ALL);
    size_t j=at(p,i,"-") || at(p,i,"+") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || (j!=i && boundary(p,j,1)))
        issue(p,i,expected_count);
    Str digits=raw(p,j);
    if (at(p,i,"-")) digits=join(p->d,lit("-"),digits);
    p->i=j+1;
    return measure_item(p,N_NumberLiteral,"value",numv(p->d,digits),i);
}

static V *filename(Parser *p) {
    size_t i=nonl(p,p->i);
    int quoted=i<p->limit && p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,"Unterminated overflow filename");
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_NUM)) {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) issue(p,last,"Incomplete overflow filename");
    }
    V *value=key(p,i) || boundary(p,i,1) ? NULL : field_literal(p,NULL,1);
    if (!value) issue(p,i,"Expected a filename after OVERFLOW");
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
}

void parse_text_print_maximum(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (!boundary(p,i,1)) {
        add(p->d,args,limit_field(p,i));
        i=nonl(p,p->i);
        while (key(p,i)==K_OVERFLOW) {
            p->i=i+1;
            V *values=list(p->d);
            add(p->d,values,filename(p));
            size_t j=nonl(p,p->i);
            int mode=key(p,j);
            if (mode>=K_ALL) add(p->d,values,flag(p,j,mode));
            add(p->d,args,measure_option(p,"OVERFLOW",values,i));
            i=nonl(p,p->i);
        }
        if (!boundary(p,i,0)) issue(p,i,"Unexpected field after TEXT PRINT MAXIMUM");
    }
    p->window=outer;
}

void validate_text_print_maximum(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    V *limit=(V *)svrf_at(args,0);
    if (!limit) {
        diagnostic(d,"semantic.directive.missing_argument",lit(expected_count),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (is_node(limit,N_NumberLiteral)) {
        int plain=0;
        for (size_t i=1;i<svrf_count(args);i++)
            if (svrf_count(svrf_field(svrf_at(args,i),"arguments"))==1) plain=1;
        double count;
        if (checked_finite_scalar(d,limit,&count,NULL,NULL) &&
            (!is_integer(count) || !integral_literal(d,limit) || count<0 || (count==0 && !plain)))
            diagnostic(d,invalid,lit("Expected a positive integer, or zero with a plain OVERFLOW file"),
                       SVRF_ERROR,svrf_node_span(limit));
    }
    Str names[4],modes[4];
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        if (i>4) {
            diagnostic(d,invalid,lit("At most four OVERFLOW destinations are allowed"),SVRF_ERROR,svrf_node_span(opt));
            break;
        }
        const V *values=svrf_field(opt,"arguments");
        const V *file=svrf_at(values,0),*mode=svrf_at(values,1);
        Str name=svrf_text(svrf_field(file,is_node(file,N_StringLiteral) ? "value" : "name"));
        Str category=mode ? svrf_text(svrf_field(mode,"kind")) : lit("");
        int duplicate_name=0,duplicate_mode=0;
        for (size_t j=0;j<i-1;j++) {
            duplicate_name|=equal(names[j],name);
            duplicate_mode|=equal(modes[j],category);
        }
        if (!name.size)
            diagnostic(d,invalid,lit("Expected a nonempty overflow filename"),SVRF_ERROR,svrf_node_span(file));
        else if (duplicate_name)
            diagnostic(d,"semantic.text_print_maximum.duplicate_filename",lit("Repeated OVERFLOW filename"),
                       SVRF_ERROR,svrf_node_span(file));
        if (duplicate_mode)
            diagnostic(d,"semantic.text_print_maximum.duplicate_mode",lit("Repeated OVERFLOW mode"),
                       SVRF_ERROR,svrf_node_span(mode ? mode : opt));
        names[i-1]=name;
        modes[i-1]=category;
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !text_print_maximum_head(n)) return;
    Settings *settings=ctx;
    int level=pp_coverage(settings->guards,settings->seen,region);
    if (level) result_config_note(d,n,"semantic.text_print_maximum.duplicate",
                                  "Repeated TEXT PRINT MAXIMUM setting",level==2);
    pp_remember(settings->guards,&settings->seen,region);
}

void check_text_print_maximum(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
