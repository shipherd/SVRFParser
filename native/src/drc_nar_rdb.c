#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { DETAILED=1, FILE_PREFIX, ALL_LAYERS };
static const char *const keys[]={"DETAILED","FILE","ALL",NULL};
static const char *const settings[]={"DETAILED","FILE PREFIX","ALL LAYERS"};
static const char *const choices[]={"YES","NO",NULL};

int drc_nar_rdb_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"DRC") &&
           equals(svrf_text(svrf_at(words,1)),"NAR") && equals(svrf_text(svrf_at(words,2)),"RDB");
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int keyword(const Parser *p,size_t i,const char *const words[]) {
    int k=measure_key(p,i,words);
    return k && !separator(p,nonl(p,i+1)) ? k : 0;
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !separator(p,nonl(p,i+1)) && field_starts_statement(p,i);
}

static int bare_path(const Parser *p,size_t i) {
    return p->t[i].tag==T_ID && at(p,i+1,"/") && p->t[i].b.byte==p->t[i+1].a.byte;
}

static int left_operand(const Parser *p,size_t op,int can_be_name) {
    static const char *const modifiers[]={"SINGULAR","ENDPOINT","CONNECTED","LVSCAREFUL",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || bare_path(p,op) || at(p,op,"BY") ||
        separator(p,op+1) || field_definition(p,op)) return 0;
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    size_t left=nonl(p,h ? end : op+1);
    if (at(p,op,"COPY")) return !can_expr(p,left) || field_definition(p,left);
    if (at(p,op,"SIZE")) return at(p,left,"BY") && !separator(p,left+1) && !field_definition(p,left);
    /* A prefix selection supplies its own layer before the comparison. */
    int comparison=has(p,left,F_COMPARISON_SYMBOLS);
    if (has(p,op,F_MEASUREMENT_OPS) ||
        (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || !strcmp(h->name,"NOT ANGLE")))) return comparison;
    if ((h && h->kind==H_PRIMARY) || (!has(p,op,F_INFIX_BP) && !at(p,op,"NET") &&
        !(h && at(p,op,"WITH")))) return 0;
    if (at(p,op,"AND") && comparison) return 1;
    if (!can_expr(p,left) || field_definition(p,left)) return 0;
    if (!can_be_name || !field_starts_statement(p,op) || statement_head(p,left)) return 1;
    /* Count inputs after the full operator, including any wrapped words. */
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit) return 1;
    if (p->t[right].tag==T_NL) {
        right=nonl(p,right);
        if (right>=p->limit || p->t[right].a.column<=p->t[op].a.column || infix_line(p,right)) return 1;
    }
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 0;
    return !can_expr(p,right) || field_definition(p,right) || statement_head(p,right) ||
           measure_key(p,right,modifiers);
}

/* SIZE_MAX leaves the next statement to its own parser. */
static size_t field_end(const Parser *p,size_t i,int prefix) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return SIZE_MAX;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        if (left_operand(p,end,0)) return SIZE_MAX;
        return end!=SIZE_MAX ? end : i+1;
    }
    if (at(p,i,"[")) {
        size_t close=closing_bracket(p,i);
        return close<p->limit ? close+1 : i+1;
    }
    if (!part(p,i)) {
        if (at(p,i,"/") || at(p,i,"$") || at(p,i,".") || at(p,i,"~") || at(p,i,"-"))
            return compact_field_end(p,i,1);
        return i+1;
    }
    if (bare_path(p,i)) return i+1; /* Diagnose the slash, not a command in the path. */
    /* Inside FILE PREFIX, check for a dangling separator before giving
       the entire qualified name to a following definition. */
    int definition=field_definition(p,i);
    if (definition && !prefix) return SIZE_MAX;
    size_t end=i+1,sep;
    while (separator(p,sep=nonl(p,end))) {
        size_t next=nonl(p,sep+1);
        if (!part(p,next)) return end;
        /* A wrapped suffix can precede a complete prefix operation. */
        if ((next!=sep+1 || p->t[end-1].b.byte==p->t[sep].a.byte) && p->t[sep].b.byte!=p->t[next].a.byte &&
            (field_definition(p,next) || statement_head(p,next) ||
             (prefix && left_operand(p,measure_atom_end(p,next),1)))) return end;
        end=next+1;
    }
    if (definition || statement_head(p,i) || left_operand(p,end,p->t[i].tag!=T_NUM)) return SIZE_MAX;
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i,stop;
    while ((stop=field_end(p,end,0))!=SIZE_MAX) end=nonl(p,stop);
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *prefix_name(Parser *p,size_t i) {
    size_t end=field_end(p,i,1);
    if (end==SIZE_MAX || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || keyword(p,i,keys))
        issue(p,i,lit("Expected a name after FILE PREFIX"));
    size_t sep=nonl(p,end);
    if (separator(p,sep)) issue(p,sep,lit("Incomplete qualified prefix name"));
    for (size_t j=i;j<end;j++) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word))
            issue(p,j,lit("Unterminated prefix name"));
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size))
            issue(p,j,lit("Quote wildcard names"));
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_drc_nar_rdb(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    while (field_end(p,i=nonl(p,p->i),0)!=SIZE_MAX) {
        int k=keyword(p,i,keys);
        if (k<DETAILED || k>ALL_LAYERS) {
            issue(p,i,lit("Unexpected field in DRC NAR RDB"));
            return;
        }
        const char *key=settings[k-1];
        size_t j=nonl(p,i+1);
        if (k!=DETAILED) {
            const char *const tail[]={k==FILE_PREFIX ? "PREFIX" : "LAYERS",NULL};
            if (!keyword(p,j,tail) || field_end(p,j,0)==SIZE_MAX)
                issue(p,j,lit(k==FILE_PREFIX ? "Expected PREFIX in FILE PREFIX" : "Expected LAYERS in ALL LAYERS"));
            j=nonl(p,j+1);
        }
        V *values=list(p->d);
        if (k==FILE_PREFIX) {
            add(p->d,values,prefix_name(p,j));
        } else {
            int mode=keyword(p,j,choices);
            if (!mode || field_end(p,j,0)==SIZE_MAX)
                issue(p,j,join(p->d,lit("Expected YES or NO after "),lit(key)));
            p->i=j+1;
            add(p->d,values,measure_option(p,choices[mode-1],list(p->d),j));
        }
        add(p->d,args,measure_option(p,key,values,i));
    }
    p->window=outer;
}

void validate_drc_nar_rdb(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a DRC NAR RDB setting"),
                   SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *value=svrf_at(svrf_field(svrf_at(args,i),"arguments"),0);
        if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty prefix name"),
                       SVRF_ERROR,svrf_node_span(value));
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *owners[ALL_LAYERS];
} NarSettings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !drc_nar_rdb_head(n)) return;
    NarSettings *state=ctx;
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *option=(V *)svrf_at(args,i);
        Str key=svrf_text(get(option,"kind"));
        for (size_t k=0;k<ALL_LAYERS;k++) {
            if (!equals(key,settings[k])) continue;
            int level=pp_coverage(state->guards,state->owners[k],region);
            if (level) result_config_note(d,option,"semantic.drc_nar_rdb.duplicate",
                                          "Repeated DRC NAR RDB setting",level==2);
            pp_remember(state->guards,&state->owners[k],region);
            break;
        }
    }
}

void check_drc_nar_rdb(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    NarSettings state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&state);
}
