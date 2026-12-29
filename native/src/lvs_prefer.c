#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const keys[]={"FILTER","LAYOUT","SOURCE",NULL};
static const char *const variable_code="semantic.lvs_prefer.net_variable";
enum { FILTER_KEY=1, LAYOUT_KEY, SOURCE_KEY };

int lvs_prefer_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"PREFER") && equals(svrf_text(svrf_at(words,2)),"NETS");
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int statement_head(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !qualifier(p,i+1) && field_starts_statement(p,i);
}

static size_t pattern_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while (end<p->limit) {
        const Token *prev=&p->t[end-1],*t=&p->t[end];
        if (qualifier(p,end)) {
            if (!part(p,end+1) && !at(p,end+1,"?")) break;
            /* Do not join a dangling qualifier to the next definition. */
            if (prev->b.byte==t->a.byte && t->b.byte!=p->t[end+1].a.byte &&
                (field_definition(p,end+1) || statement_head(p,end+1))) break;
            end+=2;
        } else {
            if (prev->b.byte!=t->a.byte || prev->tag==T_STR) break;
            if (t->tag!=T_ID && t->tag!=T_NUM && !at(p,end,"?") && !at(p,end,".")) break;
            end++;
        }
    }
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (!part(p,i) && !at(p,i,"(")) return 0;
    int key=measure_key(p,i,keys);
    if (!key) {
        if (qualifier(p,i+1) && qualifier(p,pattern_end(p,i))) return 0;
        if (field_definition(p,i) || statement_head(p,i)) return 1;
    } else if (key>=LAYOUT_KEY) {
        /* A side may precede a longer command or a definition named like its suffix. */
        size_t end;
        if (selector_command_at(p,i,&end) && !qualifier(p,end) && !field_definition(p,end-1)) return 1;
    }
    size_t op=measure_atom_end(p,i),end;
    if (op>=p->limit || p->t[op].tag!=T_ID || op<pattern_end(p,i) ||
        qualifier(p,op+1) || field_definition(p,op)) return 0;
    /* A postfix bound belongs to the preceding layer, not the pattern list. */
    const ExprHead *head=expression_head(p,op,&end);
    size_t j=nonl(p,head ? end : op+1);
    if (head && (head->kind==H_SELECTION || head->kind==H_WIDTH))
        return has(p,j,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) {
        static const char *const by[]={"BY",NULL};
        return measure_key(p,j,by);
    }
    if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
    if (at(p,op,"AND") && has(p,j,F_COMPARISON_SYMBOLS)) return 1;
    if (at(p,i,"(")) return (has(p,op,F_INFIX_BP) && !at(p,op,"BY")) || at(p,op,"NOT");
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    if (!head && at(p,op,"NOT") && has(p,j,F_PREFIX_BOOLEAN_OPS) && !qualifier(p,j+1) && !field_definition(p,j))
        op=j;
    return !prefix_operation(p,op);
}

static void bad_field(Parser *p,Str message,size_t i) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        } else if (part(p,end) || at(p,end,"?")) end=pattern_end(p,end);
        else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *pattern(Parser *p,size_t i) {
    size_t end;
    if (at(p,i,"$") && i+1<p->limit && p->t[i].b.byte==p->t[i+1].a.byte &&
        (at(p,i+1,"PRECISION") || at(p,i+1,"PRECISION_N") || at(p,i+1,"PRECISION_D"))) {
        end=i+2;
    } else {
        if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR && !at(p,i,"?") &&
            !((p->t[i].tag==T_NUM || at(p,i,".")) && i+1<p->limit &&
              p->t[i].b.byte==p->t[i+1].a.byte &&
              (p->t[i+1].tag==T_ID || p->t[i+1].tag==T_NUM || at(p,i+1,"?"))))
            return NULL;
        end=pattern_end(p,i);
    }
    if (qualifier(p,end)) bad_field(p,lit("Incomplete qualified net name"),end);
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            bad_field(p,lit("Unterminated net name"),j);
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_lvs_prefer(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments"),*names=list(p->d);
    size_t opening=nonl(p,p->i),i;
    if (measure_key(p,opening,keys)!=FILTER_KEY || boundary(p,opening))
        bad_field(p,lit("LVS PREFER NETS requires FILTER"),opening);
    p->i=opening+1;
    i=nonl(p,p->i);
    while (!measure_key(p,i,keys) && !boundary(p,i)) {
        V *name=pattern(p,i);
        if (!name) break;
        add(p->d,names,name);
        i=nonl(p,p->i);
    }
    if (!svrf_count(names)) bad_field(p,lit("Expected a preferred net name after FILTER"),i);
    add(p->d,args,measure_option(p,"FILTER",names,opening));
    for (int side=LAYOUT_KEY;side<=SOURCE_KEY;side++) {
        if (measure_key(p,i,keys)!=side || boundary(p,i)) continue;
        p->i=i+1;
        add(p->d,args,measure_option(p,keys[side-1],list(p->d),i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) {
        if (measure_key(p,i,keys) || at(p,i,"[") || has(p,i,F_COMPARISON_SYMBOLS))
            bad_field(p,lit("Unexpected option in LVS PREFER NETS"),i);
        if (svrf_count(args)>1 && (p->t[i].tag==T_ID || p->t[i].tag==T_STR || at(p,i,"?")))
            bad_field(p,lit("Preferred net names must precede LAYOUT and SOURCE"),i);
        bad_field(p,lit("Unexpected extra value after LVS PREFER NETS"),i);
    }
    p->window=outer;
}

static Str pattern_text(const V *name) {
    return svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
}

static int system_variable(Str text) {
    return raw_word_is(text,"$PRECISION") || raw_word_is(text,"$PRECISION_N") || raw_word_is(text,"$PRECISION_D");
}

void validate_lvs_prefer(Doc *d,V *n,int kind) {
    (void)kind;
    const V *names=svrf_field(svrf_at(get(n,"arguments"),0),"arguments");
    for (size_t i=0;i<svrf_count(names);i++) {
        const V *name=svrf_at(names,i);
        Str text=pattern_text(name);
        if (!text.size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty net name"),
                       SVRF_ERROR,svrf_value_span(name));
        else if (system_variable(text))
            diagnostic(d,variable_code,lit("Expected a string variable for the net name"),
                       SVRF_ERROR,svrf_value_span(name));
    }
}

typedef struct Binding {
    struct Binding *next;
    Str key;
    PPPath *invalid;
} Binding;

typedef struct {
    PPIndex *guards;
    Binding **table;
    size_t slots;
} Preferences;

static Binding **binding(Preferences *prefs,Str key) {
    Binding **slot=prefs->table+str_hash(key)%prefs->slots;
    while (*slot && !equal((*slot)->key,key)) slot=&(*slot)->next;
    return slot;
}

static void remember_variable(Doc *d,Preferences *prefs,V *n,PPRegion *region) {
    if (svrf_boolean(get(n,"environment"))) return;
    V *values=get(n,"values");
    Str key=upper(d,svrf_text(get(n,"name")));
    Binding **slot=binding(prefs,key);
    PPPath *invalid=*slot ? (*slot)->invalid : NULL;
    for (size_t i=0;i<svrf_count(values);i++) {
        const V *v=svrf_at(values,i);
        if (is_node(v,N_Include)) return;
        if (is_node(v,N_NumberLiteral) || is_node(v,N_UnaryOp) || is_node(v,N_BinaryOp) ||
            is_node(v,N_FuncCall) || (is_node(v,N_StringLiteral) && !pattern_text(v).size) ||
            (is_node(v,N_LayerRef) && system_variable(pattern_text(v)))) {
            pp_remember(prefs->guards,&invalid,region);
        } else if (is_node(v,N_LayerRef)) {
            /* A bare reference inherits only overlapping earlier declarations. */
            Binding *prior=*binding(prefs,upper(d,pattern_text(v)));
            for (PPPath *path=prior ? prior->invalid : NULL;path;path=path->next) {
                PPRegion *use=pp_intersect(prefs->guards,region,path->region);
                if (use) pp_remember(prefs->guards,&invalid,use);
            }
        }
    }
    if (!invalid) return;
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(Binding){.key=key};
    }
    (*slot)->invalid=invalid;
}

static void check_row(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain) return;
    Preferences *prefs=ctx;
    /* Only earlier declarations can substitute a pattern. Unbound names are literals. */
    if (is_node(n,N_VariableDef)) {
        remember_variable(d,prefs,n,region);
    } else if (is_node(n,N_Directive) && lvs_prefer_head(n)) {
        const V *names=svrf_field(svrf_at(get(n,"arguments"),0),"arguments");
        for (size_t i=0;i<svrf_count(names);i++) {
            V *name=(V *)svrf_at(names,i);
            Binding *b=*binding(prefs,upper(d,pattern_text(name)));
            int level=b ? pp_coverage(prefs->guards,b->invalid,region) : 0;
            if (level) result_config_note(d,name,variable_code,"Expected nonempty string values for the net name",level==2);
        }
    }
}

void check_lvs_prefer(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Preferences prefs={.guards=guards,.slots=svrf_count(statements)};
    if (!prefs.slots) return;
    prefs.table=alloc_array(d,prefs.slots,sizeof(*prefs.table));
    memset(prefs.table,0,prefs.slots*sizeof(*prefs.table));
    pp_visit_configuration(d,statements,guards,root,check_row,&prefs);
}
