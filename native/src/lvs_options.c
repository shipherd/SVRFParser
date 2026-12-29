#include "directive_scalars.h"
#include "typed_directives.h"
#include <string.h>

enum { REPORT_OPTIONS=1, NON_USER_NAMES };
static const char *const targets[]={"INSTANCE","NET","PORT",NULL};
static const char *const flags[]={
    "A","AV","B","BPE","BPW","BV","BX","C","CV","D","E","E1","EB","EC","EERC","EO","ES",
    "F","FX","G","H","I","IM","LPE","LPW","MC","N","NCA","NE","NOK","NONE","NP","NSC","O",
    "P","PG","PMV","R","RA","RD","S","SP","SPE","UP","V","W","X","XC","XR","Y",NULL
};

int lvs_options_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(keys,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(keys,1)),third=svrf_text(svrf_at(keys,2));
    if (svrf_count(keys)==3 && equals(second,"REPORT") && equals(third,"OPTION"))
        return REPORT_OPTIONS;
    if (svrf_count(keys)==4 && equals(second,"NON") && equals(third,"USER") &&
        equals(svrf_text(svrf_at(keys,3)),"NAME")) return NON_USER_NAMES;
    return 0;
}

/* Count operands after the full prefix, not inside a nested right operand. */
static int prefix_operation(const Parser *p,size_t op,size_t left,int kind) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (kind==REPORT_OPTIONS && at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int kind) {
    int scalar=scalar_boundary(p,i,0);
    if (!scalar && kind!=REPORT_OPTIONS) return 0;
    size_t op,end;
    if (at(p,i,"(") || (!scalar && part(p,i))) op=measure_atom_end(p,i);
    else {
        Parser view=*p;
        view.i=i;
        if (!part(p,i) || !next_layer_infix(&view) || field_starts_statement(p,i)) return scalar;
        op=i+1;
    }
    if (op>=p->limit) return scalar;
    const ExprHead *h=expression_head(p,op,&end);
    if (!h) end=op+1;
    size_t left=nonl(p,end);
    if (kind!=REPORT_OPTIONS) return !prefix_operation(p,op,left,kind);
    if (p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") || field_definition(p,op))
        return scalar;
    static const char *const by[]={"BY",NULL},*const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (at(p,end-1,"SIZE")) return measure_key(p,left,by);
    if ((!h && at(p,op,"RECTANGLE")) || (h && !strcmp(h->name,"NOT RECTANGLE")))
        return rectangle_postfix(p,end);
    if (at(p,end-1,"HOLES") && measure_key(p,left,holes)) return 1;
    if ((at(p,end-1,"HOLES") || at(p,end-1,"DONUT")) && !can_expr(p,left)) return 1;
    /* A prefix selection supplies its own layer before the comparison. */
    int comparison=has(p,left,F_COMPARISON_SYMBOLS);
    if ((h && (h->kind==H_SELECTION || h->kind==H_WIDTH)) || at(p,end-1,"ANGLE")) return comparison;
    if (at(p,end-1,"AND") && comparison) return 1;
    /* Numeric and grouped layers cannot be flags, even with optional inputs. */
    int layer=p->t[i].tag==T_NUM || at(p,i,"(");
    if (h && h->kind==H_NEIGHBOR) return comparison || layer;
    if (h && (h->kind==H_NET_NAMES || h->kind==H_NET || h->kind==H_TEXT || h->kind==H_WITH) &&
        part(p,left) && !field_starts_statement(p,left))
        return layer || !prefix_operation(p,op,left,kind);
    return scalar && !prefix_operation(p,op,left,kind);
}

static void issue(Parser *p,size_t i,int kind,Str message) {
    size_t end=i;
    while (!boundary(p,end,kind)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static Str variable_key(const Parser *p,size_t i) {
    return upper(p->d,p->t[i].tag==T_STR ? spelling(p,i) : raw(p,i));
}

static int selector_variable(const Parser *p,size_t i) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || boundary(p,i,NON_USER_NAMES)) return 0;
    /* Look only for earlier scalar declarations outside closed blocks and other branches. */
    Str key=variable_key(p,i);
    if (!key.size) return 0;
    size_t depth=0;
    for (size_t j=i;j;) {
        j--;
        if (at(p,j,"}") || at(p,j,"]") || at(p,j,"#ENDIF") || (!depth && at(p,j,"#ELSE"))) depth++;
        else if (depth && (at(p,j,"{") || at(p,j,"[") || condition_open(p,j))) depth--;
        else if (!depth && at(p,j,"VARIABLE")) {
            if ((p->t[j+1].tag!=T_ID && p->t[j+1].tag!=T_STR) || !equal(variable_key(p,j+1),key)) continue;
            /* A preprocessor payload is literal text, not a declaration. */
            size_t start=j;
            while (start && p->t[start-1].tag!=T_NL && p->t[start-1].tag!=T_PP) start--;
            if (start && p->t[start-1].tag==T_PP) continue;
            if (unit_end(p,j,TOP,0)!=j+3) return 0;
            if (p->t[j+2].tag!=T_STR) return at(p,j+2,"ENVIRONMENT");
            Str value=spelling(p,j+2);
            for (size_t k=0;targets[k];k++) if (raw_word_is(value,targets[k])) return 1;
            return 0;
        }
    }
    return 0;
}

static V *literal(Parser *p,size_t i) {
    p->i=i+1;
    if (p->t[i].tag==T_STR) return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,raw(p,i)),i);
}

static V *selector(Parser *p) {
    size_t i=nonl(p,p->i),end=i;
    int key=measure_key(p,i,targets);
    /* NET alone is a selector, but a longer command owns its first word. */
    if (key && !(manual_at(p,i,&end) && end>i+1)) {
        p->i=i+1;
        return measure_option(p,targets[key-1],list(p->d),i);
    }
    if (!selector_variable(p,i))
        issue(p,i,NON_USER_NAMES,lit("Expected INSTANCE, NET or PORT in LVS NON USER NAME"));
    return literal(p,i);
}

void parse_lvs_options(Parser *p,V *n,int kind,const char *command) {
    Doc *d=p->d;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    if (kind==NON_USER_NAMES) add(d,args,selector(p));
    size_t i=nonl(p,p->i);
    while (!boundary(p,i,kind)) {
        Tag tag=p->t[i].tag;
        if (!part(p,i)) issue(p,i,kind,join(d,lit("Unexpected option in "),lit(command)));
        if (kind==REPORT_OPTIONS && tag==T_NUM)
            issue(p,i,kind,lit("Expected an LVS report option"));
        if (kind==NON_USER_NAMES && tag==T_ID && memchr(raw(p,i).data,'?',raw(p,i).size))
            issue(p,i,kind,lit("Quote special characters in a regular expression"));
        int key=kind==REPORT_OPTIONS ? measure_key(p,i,flags) : 0;
        if (key) {
            p->i=i+1;
            add(d,args,measure_option(p,flags[key-1],list(d),i));
        } else add(d,args,literal(p,i));
        i=nonl(p,p->i);
    }
    if (kind==NON_USER_NAMES && svrf_count(args)==1)
        issue(p,i,kind,lit("Expected a regular expression in LVS NON USER NAME"));
    p->window=outer;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_lvs_options(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args);
    if (kind==NON_USER_NAMES) {
        for (size_t i=1;i<count;i++) {
            const V *pattern=svrf_at(args,i);
            if (is_node(pattern,N_StringLiteral) && !svrf_text(svrf_field(pattern,"value")).size)
                invalid(d,pattern,"Expected a nonempty regular expression");
        }
        return;
    }
    if (!count)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected an LVS report option"),
                   SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<count;i++) {
        const V *f=svrf_at(args,i);
        if (!is_node(f,N_GeometryOption)) invalid(d,f,"Unknown LVS report option");
        else if (count>1 && equals(svrf_text(svrf_field(f,"kind")),"NONE")) {
            invalid(d,i ? f : svrf_at(args,1),"NONE must appear alone in LVS REPORT OPTION");
            return;
        }
    }
}
