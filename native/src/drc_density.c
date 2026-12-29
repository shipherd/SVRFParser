#include "measurement_fields.h"
#include "typed_directives.h"

enum { K_INTERSECTING=1, K_INSIDE, K_FILE, K_PRINT };
static const char *const keys[]={"INTERSECTING","INSIDE","FILE","PRINT",NULL};
static const char *const settings[]={"INTERSECTING","INSIDE OF LAYER FILTER","FILE PREFIX","PRINT"};
static const char *const choices[]={"YES","NO",NULL};
static const char *const filter_tail[]={"OF","LAYER","FILTER",NULL};
static const char *const file_tail[]={"PREFIX",NULL};

int drc_density_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"DRC") &&
           equals(svrf_text(svrf_at(words,1)),"DENSITY");
}

static int word_at(const Parser *p,size_t i,const char *word) {
    return at(p,i,word) && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           !field_definition(p,i);
}

static int inside_of(const Parser *p,size_t i) {
    return word_at(p,i,"INSIDE") && word_at(p,nonl(p,i+1),"OF");
}

static int infix_at(const Parser *p,size_t i,int operand) {
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    size_t op=name_end(p,i);
    if (inside_of(p,op)) return 0;
    /* A following prefix operation may already have both operands. */
    if (operand && field_starts_statement(p,op)) {
        size_t right=measure_atom_end(p,nonl(p,op+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
            !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static int boundary(const Parser *p,size_t i,int operand) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || field_definition(p,i) || infix_at(p,i,operand)) return 1;
    if (p->t[i].tag!=T_ID || compact_field_end(p,i,1)!=i+1) return 0;
    if (at(p,i,"INSIDE")) {
        size_t j=nonl(p,i+1);
        return word_at(p,j,"CELL") || word_at(p,j,"EDGE");
    }
    return field_starts_statement(p,i);
}

static int phrase_word(const Parser *p,size_t i,const char *word) {
    if (!word_at(p,i,word)) return 0;
    /* Preserve a layer declaration after an incomplete INSIDE OF. */
    if (at(p,i,"LAYER")) {
        size_t name=nonl(p,i+1);
        if (part(p,name) && !word_at(p,name,"FILTER")) {
            size_t number=nonl(p,name_end(p,name));
            if (number<p->limit && p->t[number].tag==T_NUM) return 0;
        }
    }
    return 1;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (inside_of(p,end)) {
            end++;
            for (size_t k=0;filter_tail[k];k++) {
                size_t j=nonl(p,end);
                if (!phrase_word(p,j,filter_tail[k])) break;
                end=j+1;
            }
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *filter_layer(Parser *p,size_t i) {
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    size_t end=i+1;
    /* A trailing separator must not qualify the next statement's first word. */
    while (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR) &&
           (at(p,end,":") || at(p,end,"::"))) {
        if (!part(p,end+1) || (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte))
            issue(p,end,lit("Incomplete qualified layer name"));
        end+=2;
    }
    if (!part(p,i) || measure_key(p,i,keys) || boundary(p,i,1))
        issue(p,i,lit("Expected a density filter layer"));
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            issue(p,j,lit("Unterminated quoted layer name"));
    p->i=end;
    if (p->t[i].tag==T_NUM)
        return measure_item(p,N_NumberLiteral,"value",numv(d,raw(p,i)),i);
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    V *id=spelled_str(d,pack(p,i,end,0,1,1),pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",id,i);
}

static V *file_prefix(Parser *p,size_t i) {
    int quoted=i<p->limit && p->t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(p,i,1);
    if (at(p,end-1,":") || at(p,end-1,"::"))
        issue(p,end-1,lit("Incomplete density file prefix"));
    if (boundary(p,i,1) || (end==i+1 && measure_key(p,i,keys)))
        issue(p,i,lit("Expected a density file prefix"));
    V *value=field_literal(p,NULL,1);
    if (!value || (quoted && !closed_quoted_field(raw(p,i))))
        issue(p,i,lit("Expected a density file prefix"));
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
}

void parse_drc_density(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    while (!boundary(p,i=nonl(p,p->i),0)) {
        int k=measure_key(p,i,keys);
        if (k<1 || (size_t)k>sizeof(settings)/sizeof(settings[0])) {
            issue(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
            return;
        }
        p->i=i+1;
        const char *key=settings[k-1];
        V *value;
        if (k==K_INSIDE || k==K_FILE) {
            const char *const *tail=k==K_INSIDE ? filter_tail : file_tail;
            for (;*tail;tail++) {
                size_t j=nonl(p,p->i);
                if (!phrase_word(p,j,*tail)) {
                    Str expected=join(p->d,lit("Expected "),lit(*tail));
                    issue(p,j,join(p->d,expected,join(p->d,lit(" in "),lit(key))));
                }
                p->i=j+1;
            }
            size_t j=nonl(p,p->i);
            value=k==K_INSIDE ? filter_layer(p,j) : file_prefix(p,j);
        } else {
            size_t j=nonl(p,p->i);
            int mode=measure_key(p,j,choices);
            if (!mode || infix_at(p,j,1)) issue(p,j,join(p->d,lit("Expected YES or NO after "),lit(key)));
            p->i=j+1;
            value=measure_option(p,choices[mode-1],list(p->d),j);
        }
        V *values=list(p->d);
        add(p->d,values,value);
        add(p->d,args,measure_option(p,key,values,i));
    }
    p->window=outer;
}

void validate_drc_density(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a DRC DENSITY setting"),
                   SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *value=svrf_at(svrf_field(svrf_at(args,i),"arguments"),0);
        if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty density operand"),
                       SVRF_ERROR,svrf_value_span(value));
    }
}

V *drc_density_layers(Doc *d,V *n,GridLookup lookup,void *ctx) {
    V *args=get(n,"arguments"),*layers=list(d);
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *option=svrf_at(args,i);
        if (!equals(svrf_text(svrf_field(option,"kind")),settings[K_INSIDE-1])) continue;
        V *layer=(V *)svrf_at(svrf_field(option,"arguments"),0);
        if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size) continue;
        GridKind kind=lookup(ctx,layer);
        if (kind==GRID_EDGE || kind==GRID_ERROR || kind==GRID_INVALID)
            diagnostic(d,"semantic.drc_density.polygon",lit("Expected a polygon filter layer"),
                       SVRF_ERROR,svrf_value_span(layer));
        add(d,layers,layer);
    }
    return layers;
}

typedef struct {
    PPIndex *guards;
    PPPath *owners[K_PRINT];
} DensitySettings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !drc_density_head(n)) return;
    DensitySettings *state=ctx;
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *option=(V *)svrf_at(args,i);
        Str key=svrf_text(get(option,"kind"));
        for (size_t k=0;k<K_PRINT;k++) {
            if (!equals(key,settings[k])) continue;
            int level=pp_coverage(state->guards,state->owners[k],region);
            if (level) result_config_note(d,option,"semantic.drc_density.duplicate",
                                          "Repeated DRC DENSITY setting",level==2);
            pp_remember(state->guards,&state->owners[k],region);
            break;
        }
    }
}

void check_drc_density(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    DensitySettings state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&state);
}
