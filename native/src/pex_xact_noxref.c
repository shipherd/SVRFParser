#include "directive_scalars.h"
#include "typed_directives.h"

enum { END_FIELD=-1, OPERAND, K_SUFFIX, K_PREFIX, K_NOPORTS, K_NONE };
static const char *const keys[]={"INSTANCE_SUFFIX","NET_PREFIX","NOPORTS","NONE",NULL};

int pex_xact_noxref_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"XACT") && equals(svrf_text(svrf_at(words,2)),"NOXREF");
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count inputs after the entire operator, not after just NOT or INSIDE. */
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t right=measure_atom_end(p,nonl(p,head ? end : op+1));
    if (right>=p->limit) return 0;
    if (has(p,right,F_COMPARISON_SYMBOLS) &&
        ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH)) || at(p,op,"AND")))
        return 1; /* A single input followed by a constraint is complete. */
    return can_expr(p,right) &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int postfix(const Parser *p,size_t i) {
    static const char *const by[]={"BY",NULL};
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID) return 0;
    if (at(p,op,"SIZE") && !field_definition(p,op)) return measure_key(p,nonl(p,op+1),by);
    if (at(p,op,"AND") && !field_definition(p,op) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS))
        return 1;
    return scalar_boundary(p,i,0);
}

static int field_at(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return END_FIELD;
    if (at(p,i,"(")) return postfix(p,i) ? END_FIELD : OPERAND;
    if (!part(p,i)) return OPERAND;
    size_t end=p->t[i].tag==T_STR ? i+1 : compact_field_end(p,i,1);
    /* A dangling qualifier must not join the next definition to this field. */
    if (at(p,end-1,":") || at(p,end-1,"::")) return OPERAND;
    if (field_definition(p,i)) return END_FIELD;
    Parser view=*p;
    view.i=i;
    if (end!=i+1) return next_layer_infix(&view) || postfix(p,i) ? END_FIELD : OPERAND;
    int key=measure_key(p,i,keys);
    if (!key && p->t[i].tag==T_ID && field_starts_statement(p,i)) return END_FIELD;
    size_t op=i+1;
    /* An operator spelling may start a compact replacement such as AND-X or COPY%. */
    if ((key==K_SUFFIX || key==K_PREFIX) && op<p->limit && p->t[op].tag==T_ID &&
        compact_field_end(p,op,1)>op+1) return key;
    if (next_layer_infix(&view)) {
        if (!prefix_operation(p,op)) return END_FIELD;
    } else if (postfix(p,i)) return END_FIELD;
    return key;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (field_at(p,end)!=END_FIELD) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            end=after==SIZE_MAX ? end+1 : after;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *replacement(Parser *p,int key) {
    size_t i=nonl(p,p->i);
    int which=field_at(p,i);
    if (which==K_NONE) {
        p->i=i+1;
        return measure_option(p,"NONE",list(p->d),i);
    }
    if (which==OPERAND && p->t[i].tag==T_STR) {
        if (!closed_quoted_field(raw(p,i))) issue(p,i,lit("Unterminated replacement string"));
        p->i=i+1;
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    }
    if (which==OPERAND && (p->t[i].tag==T_ID || p->t[i].tag==T_NUM ||
                           at(p,i,"-") || at(p,i,"$") || at(p,i,"%"))) {
        size_t end=compact_field_end(p,i,1);
        if (at(p,end-1,":") || at(p,end-1,"::")) issue(p,end-1,lit("Incomplete qualified name"));
        p->i=end;
        return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
    }
    issue(p,i,join(p->d,lit("Expected a string or NONE after "),lit(keys[key-1])));
    return NULL;
}

void parse_pex_xact_noxref(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int which=field_at(p,i);
    for (int key=K_SUFFIX;key<=K_NOPORTS;key++) {
        if (which!=key) continue;
        p->i=i+1;
        V *values=list(p->d);
        if (key!=K_NOPORTS) add(p->d,values,replacement(p,key));
        add(p->d,args,measure_option(p,keys[key-1],values,i));
        i=nonl(p,p->i);
        which=field_at(p,i);
    }
    if (!svrf_count(args)) issue(p,i,lit("Expected INSTANCE_SUFFIX, NET_PREFIX or NOPORTS"));
    if (which!=END_FIELD) issue(p,i,lit("Unexpected field in PEX XACT NOXREF"));
    p->window=outer;
}

static int valid_replacement(Str text) {
    for (size_t i=0;i<text.size;i++) {
        char c=text.data[i];
        if ((c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9') ||
            c=='_' || c=='-' || c=='$' || c=='%') continue;
        return 0;
    }
    return text.size!=0;
}

void validate_pex_xact_noxref(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *option=svrf_at(args,i);
        const V *value=svrf_at(svrf_field(option,"arguments"),0);
        if (!value || is_node(value,N_GeometryOption)) continue;
        Str text=svrf_text(svrf_field(value,is_node(value,N_StringLiteral) ? "value" : "name"));
        const char *message;
        if (!valid_replacement(text)) message="Invalid replacement string";
        else if (equals(svrf_text(svrf_field(option,"kind")),"NET_PREFIX") &&
                 text.data[0]>='0' && text.data[0]<='9') message="NET_PREFIX cannot start with a digit";
        else continue;
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(value));
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *owners;
} Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_xact_noxref_head(n)) return;
    Settings *settings=ctx;
    int level=pp_coverage(settings->guards,settings->owners,region);
    if (level) result_config_note(d,n,"semantic.pex.duplicate_xact_noxref","Repeated PEX XACT NOXREF",level==2);
    pp_remember(settings->guards,&settings->owners,region);
}

void check_pex_xact_noxref(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
