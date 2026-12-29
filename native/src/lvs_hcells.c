#include "measurement_fields.h"
#include "typed_directives.h"

enum { EXCLUDE_HCELL=1, FLATTEN_INSIDE };
enum { OPT_LAYOUT=1, OPT_SOURCE, OPT_YES, OPT_NO };
enum { CELL_LIST, CELL_SELECTOR, CELL_FULL };
static const char *const options[]={"LAYOUT","SOURCE","YES","NO",NULL};

int lvs_hcells_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(keys,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(keys,1)),third=svrf_text(svrf_at(keys,2));
    if (svrf_count(keys)==3 && equals(second,"EXCLUDE") && equals(third,"HCELL")) return EXCLUDE_HCELL;
    if (svrf_count(keys)==4 && equals(second,"FLATTEN") && equals(third,"INSIDE") &&
        equals(svrf_text(svrf_at(keys,3)),"CELL")) return FLATTEN_INSIDE;
    return 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int qualified(const Parser *p,size_t i) {
    return separator(p,nonl(p,i+1));
}

static int side(const Parser *p,size_t i,int selecting) {
    int key=measure_key(p,i,options);
    if (key!=OPT_LAYOUT && key!=OPT_SOURCE) return 0;
    size_t end=i;
    const ManualCommand *command=selecting ? selector_command_at(p,i,&end) : manual_at(p,i,&end);
    if (command && end>i+1) {
        size_t second=nonl(p,i+1);
        if (!qualified(p,second) && !field_definition(p,second)) return 0;
    }
    return key;
}

static int postfix(const Parser *p,size_t op,int can_be_name) {
    static const char *const by[]={"BY",NULL},*const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || qualified(p,op) || field_definition(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t j=nonl(p,head ? end : op+1);
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY"))
        return !can_expr(p,j) || field_definition(p,j) || (j>op+1 && (starts_line(p,j) || op_start(p,j)));
    if (at(p,op,"HOLES") && measure_key(p,j,holes)) return 1;
    if (at(p,op,"HOLES") || at(p,op,"DONUT"))
        return !can_expr(p,j) || field_definition(p,j) || (j>op+1 && field_starts_statement(p,j));
    if (head && head->kind==H_NET_NAMES && j<p->limit && (p->t[j].tag==T_STR || p->t[j].tag==T_ID)) {
        /* A closed mode cannot take the input layer as another cell name. */
        if (!can_be_name) return 1;
        end=nonl(p,name_end(p,j));
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || field_definition(p,end) || field_starts_statement(p,end);
    }
    return (at(p,op,"AND") || at(p,op,"ANGLE") || (head && (head->kind==H_SELECTION ||
            head->kind==H_WIDTH || !strcmp(head->name,"WITH LENGTH")))) && has(p,j,F_COMPARISON_SYMBOLS);
}

static size_t cell_end(const Parser *p,size_t i) {
    size_t end=i+1,sep;
    while (separator(p,sep=nonl(p,end))) {
        size_t next=nonl(p,sep+1);
        if (!part(p,next)) return sep+1;
        /* Do not join a dangling qualifier to the next statement. */
        if (p->t[sep].b.byte!=p->t[next].a.byte &&
            (p->t[end-1].b.byte==p->t[sep].a.byte || next!=sep+1)) {
            Parser view=*p;
            view.i=next;
            if (field_definition(p,next) || next_layer_infix(&view) || postfix(p,measure_atom_end(p,next),0) ||
                (!qualified(p,next) && field_starts_statement(p,next))) return sep+1;
        }
        end=next+1;
    }
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    /* Count operands after the full head, including NOT AND/OR/XOR. */
    if (at(p,op,"NOT") && has(p,left,F_PREFIX_BOOLEAN_OPS) && !separator(p,left+1) &&
        !field_definition(p,left)) left=nonl(p,left+1);
    size_t right=measure_atom_end(p,left);
    if (right==SIZE_MAX) return 0;
    if (p->t[left].tag==T_ID && !qualified(p,left) && field_starts_statement(p,left)) return 0;
    if (head && !strcmp(head->name,"NOT DONUT")) return 1;
    if (right>=p->limit) return 0;
    int constrained=has(p,nonl(p,right),F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_SELECTION || head->kind==H_WIDTH || !strcmp(head->name,"NOT ANGLE")))
        return constrained;
    if (at(p,op,"AND") && constrained) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int slot) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t op=measure_atom_end(p,i);
        if (postfix(p,op,0)) return 1;
        if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op,"BY") ||
            !(has(p,op,F_INFIX_BP) || at(p,op,"NOT")) || separator(p,op+1) || field_definition(p,op))
            return 0;
        size_t rhs=nonl(p,op+1);
        return can_expr(p,rhs) && !field_definition(p,rhs);
    }
    if (!part(p,i)) return p->t[i].tag!=T_SYM || at(p,i,"{") || at(p,i,"}");
    size_t op=cell_end(p,i);
    if (separator(p,op-1)) return 0;
    if (field_definition(p,i) || postfix(p,op,slot!=CELL_FULL && p->t[i].tag!=T_NUM)) return 1;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view) && !prefix_operation(p,op)) return 1;
    return p->t[i].tag==T_ID && !qualified(p,i) && field_starts_statement(p,i) && !side(p,i,slot==CELL_SELECTOR);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,CELL_FULL)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        } else end=part(p,end) ? cell_end(p,end) : end+1;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static int option(Parser *p,V *args,int key) {
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,options)!=key || qualified(p,i) || boundary(p,i,CELL_SELECTOR)) return 0;
    p->i=i+1;
    add(p->d,args,measure_option(p,options[key-1],list(p->d),i));
    return 1;
}

static void sides(Parser *p,V *args) {
    option(p,args,OPT_LAYOUT);
    option(p,args,OPT_SOURCE);
}

static V *cell(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) issue(p,i,"Expected a cell name");
    size_t end=cell_end(p,i);
    if (separator(p,end-1)) issue(p,end-1,"Incomplete qualified cell name");
    for (size_t j=i;j<end;j++) {
        if (p->t[j].tag==T_ID) {
            Str text=raw(p,j);
            if (text.size && text.data[text.size-1]=='?') issue(p,j,"Quote cell names containing ?");
        }
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated cell name");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_lvs_hcells(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    int flatten=kind==FLATTEN_INSIDE,mode=0;
    if (flatten) {
        mode=option(p,args,OPT_NO);
        if (!mode) {
            sides(p,args);
            mode=option(p,args,OPT_YES);
            /* YES may also precede the side selection. */
            if (mode && svrf_count(args)==1) sides(p,args);
        }
    }
    size_t first=svrf_count(args),i;
    while (!boundary(p,i=nonl(p,p->i),mode ? CELL_FULL : CELL_LIST)) {
        if (mode || (flatten && measure_key(p,i,options) && !qualified(p,i)))
            issue(p,i,"Unexpected field in LVS FLATTEN INSIDE CELL");
        add(p->d,args,cell(p,i));
    }
    if (!mode && svrf_count(args)==first)
        issue(p,i,flatten ? "Expected a flattening mode or cell name" : "Expected a cell name");
    p->window=outer;
}

void validate_lvs_hcells(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty cell name"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *disabled,*enabled;
} Settings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || lvs_hcells_head(n)!=FLATTEN_INSIDE) return;
    Settings *s=ctx;
    const V *first=svrf_at(svrf_field(n,"arguments"),0);
    int off=is_node(first,N_GeometryOption) && equals(svrf_text(svrf_field(first,"kind")),"NO");
    int level=pp_coverage(s->guards,off ? s->enabled : s->disabled,region);
    if (level) result_config_note(d,n,"semantic.lvs_hcells.mixed_flatten",
                                  "NO conflicts with enabled LVS FLATTEN INSIDE CELL",level==2);
    pp_remember(s->guards,off ? &s->disabled : &s->enabled,region);
}

void check_lvs_hcells(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
