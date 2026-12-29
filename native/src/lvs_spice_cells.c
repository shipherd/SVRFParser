#include "measurement_fields.h"
#include "typed_directives.h"

enum { EXCLUDE_CELLS=1, MOS_PROPERTIES };
static const char *const sides[]={"LAYOUT","SOURCE",NULL};

int lvs_spice_cells_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    if (svrf_count(keys)!=4 || !equals(svrf_text(svrf_at(keys,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(keys,1)),third=svrf_text(svrf_at(keys,2)),last=svrf_text(svrf_at(keys,3));
    if (equals(second,"SPICE") && equals(third,"EXCLUDE") && (equals(last,"CELL") || equals(last,"CELLS")))
        return EXCLUDE_CELLS;
    if (equals(second,"MOS") && equals(third,"SWAPPABLE") && equals(last,"PROPERTIES"))
        return MOS_PROPERTIES;
    return 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int qualified(const Parser *p,size_t i) {
    return separator(p,nonl(p,i+1));
}

static int side(const Parser *p,size_t i,int selecting) {
    int key=measure_key(p,i,sides);
    if (!key || qualified(p,i)) return 0;
    size_t end=i;
    /* A qualified name or a new definition cannot complete a command head. */
    const ManualCommand *command=selecting ? selector_command_at(p,i,&end) : manual_at(p,i,&end);
    if (command && end>i+1) {
        size_t second=nonl(p,i+1);
        if (!qualified(p,second) && !field_definition(p,second)) return 0;
    }
    return key;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int postfix(const Parser *p,size_t op,int can_be_name) {
    /* A comparison or an option in place of a layer requires a preceding input. */
    static const char *const by[]={"BY",NULL},*const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || qualified(p,op) || field_definition(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t j=nonl(p,head ? end : op+1);
    if (at(p,op,"HOLES") && measure_key(p,j,holes)) return 1;
    if (at(p,op,"COPY") || at(p,op,"DONUT") || at(p,op,"HOLES"))
        return !can_expr(p,j) || field_definition(p,j) || (j>op+1 && (starts_line(p,j) || op_start(p,j)));
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH)) || at(p,op,"ANGLE") || at(p,op,"AND"))
        return has(p,j,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    /* Prefer a complete NET prefix only if the prior input can still be a name. */
    if (head && head->kind==H_NET_NAMES && j<p->limit && (p->t[j].tag==T_STR || p->t[j].tag==T_ID)) {
        if (!can_be_name) return 1;
        end=measure_atom_end(p,j);
        if (end==SIZE_MAX) return 0;
        end=nonl(p,end);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || field_definition(p,end) || field_starts_statement(p,end);
    }
    return 0;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    /* NOT AND/OR/XOR are not single expression heads. Count both words. */
    if (at(p,op,"NOT") && has(p,left,F_PREFIX_BOOLEAN_OPS) && !separator(p,left+1) &&
        !field_definition(p,left)) left=nonl(p,left+1);
    if (left<p->limit && p->t[left].tag==T_ID && !qualified(p,left) && field_starts_statement(p,left))
        return 0;
    size_t right=measure_atom_end(p,left);
    /* NOT DONUT needs an input, but the constraint is optional. */
    if (head && head->kind==H_SELECTION && at(p,op,"NOT") && at(p,end-1,"DONUT"))
        return right!=SIZE_MAX;
    if (right>=p->limit) return 0;
    int comparison=has(p,nonl(p,right),F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_SELECTION || head->kind==H_WIDTH ||
                 (head->kind==H_NEGATIVE && at(p,end-1,"ANGLE")))) return comparison;
    if (at(p,op,"AND") && comparison) return 1;
    /* Compound binary heads can wrap between their two required inputs. */
    if (head && (head->kind==H_NEGATIVE || head->kind==H_EDGE || head->kind==H_WITH) && p->t[right].tag==T_NL) {
        right=nonl(p,right);
        if (infix_line(p,right)) return 0;
    }
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !separator(p,right+1)) &&
           !field_definition(p,right) && (qualified(p,right) || !field_starts_statement(p,right));
}

static int name_boundary(const Parser *p,size_t i,size_t end,int full) {
    if (field_definition(p,i) || postfix(p,end,!full && p->t[i].tag!=T_NUM) ||
        (infix_at(p,i) && !prefix_operation(p,end))) return 1;
    return p->t[i].tag==T_ID && !qualified(p,i) && field_starts_statement(p,i) && !side(p,i,0);
}

static size_t local_end(const Parser *p,size_t i) {
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!separator(p,sep)) return i+1;
        size_t next=nonl(p,sep+1);
        /* A trailing separator must not pull a separate statement into the name. */
        if (!part(p,next) || (p->t[sep].b.byte!=p->t[next].a.byte &&
            (p->t[i].b.byte==p->t[sep].a.byte || next!=sep+1) &&
            name_boundary(p,next,measure_atom_end(p,next),0))) return sep;
        i=next;
    }
}

static int boundary(const Parser *p,size_t i,int full) {
    if (i>=p->limit) return 1;
    Tag t=p->t[i].tag;
    if ((!part(p,i) && t!=T_SYM) || at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t op=measure_atom_end(p,i);
        if (postfix(p,op,0)) return 1;
        if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op,"BY") ||
            !(has(p,op,F_INFIX_BP) || at(p,op,"NOT")) || qualified(p,op) || field_definition(p,op))
            return 0;
        size_t rhs=nonl(p,op+1);
        return can_expr(p,rhs) && !field_definition(p,rhs);
    }
    if (!part(p,i)) return 0;
    size_t end=local_end(p,i);
    if (separator(p,end)) return 0;
    return name_boundary(p,i,end,full);
}

static void bad_field(Parser *p,size_t i,const char *message,const char *command) {
    /* Wrapped list fields belong to the error, but LAYOUT PATH etc. do not. */
    Parser view;
    statement_lookahead(p,&view);
    view.i=i;
    while (!boundary(&view,view.i,0)) {
        if (at(&view,view.i,"[")) {
            size_t close=closing_bracket(&view,view.i);
            view.i=(close<view.limit ? close : view.i)+1;
        } else if (at(&view,view.i,"(")) {
            size_t end=measure_atom_end(&view,view.i);
            view.i=end==SIZE_MAX ? view.i+1 : end;
        } else view.i=part(&view,view.i) ? local_end(&view,view.i) : view.i+1;
        view.i=nonl(&view,view.i);
    }
    p->window.claimed=p->recovery_stop=view.i;
    syntax_at(p,i,join(p->d,lit(message),lit(command)));
}

static V *name_field(Parser *p,const Parser *view,size_t i,const char *command) {
    size_t end=local_end(view,i);
    if (separator(view,end)) bad_field(p,end,"Incomplete qualified name in ",command);
    int quoted=view->t[i].tag==T_STR && end==i+1;
    for (size_t j=i;j<end;j++) {
        if (view->t[j].tag==T_ID) {
            Str text=raw(view,j);
            if (text.size && text.data[text.size-1]=='?')
                bad_field(p,j,"Quote names containing ? in ",command);
        }
        /* An open quote printed inline would absorb the next field. */
        if (view->t[j].tag==T_STR && !closed_quoted_field(raw(view,j))) quoted=1;
    }
    claim_token(p,view,end-1);
    p->i=end;
    V *item=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    Str text=pack(p,i,end,0,quoted,0);
    field(item,quoted ? "value" : "name",strv(p->d,text));
    return item;
}

void parse_lvs_spice_cells(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Parser view;
    size_t i;
    if (kind==EXCLUDE_CELLS) {
        for (int key=1;key<=2;key++) {
            i=field_peek(p,&view);
            if (side(&view,i,1)!=key) continue;
            claim_token(p,&view,i);
            p->i=i+1;
            add(p->d,args,measure_option(p,sides[key-1],list(p->d),i));
        }
    }
    size_t first=svrf_count(args);
    for (;;) {
        i=field_peek(p,&view);
        int full=kind==MOS_PROPERTIES && svrf_count(args)==2;
        if (boundary(&view,i,full)) break;
        if (side(&view,i,0) || full)
            bad_field(p,i,"Unexpected field in ",command);
        if (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR)
            bad_field(p,i,"Expected a name in ",command);
        add(p->d,args,name_field(p,&view,i,command));
    }
    if (kind==EXCLUDE_CELLS && svrf_count(args)==first)
        bad_field(p,i,"Expected a subcircuit name in ",command);
    p->window=outer;
}

static Str property_text(Doc *d,const V *field) {
    if (is_node(field,N_StringLiteral)) return svrf_text(svrf_field(field,"value"));
    Str text=svrf_text(svrf_field(field,"name"));
    if (!memchr(text.data,'"',text.size) && !memchr(text.data,'\'',text.size)) return text;
    /* Decode quoted parts for comparison only. TraceName retains their spelling. */
    Span span=svrf_node_span(field);
    Parser view={.d=d};
    size_t bad;
    Temp *tokens=lex(d,span.begin,span.end.byte,1,&view.t,&view.n,&bad);
    view.limit=view.n-1;
    if (!bad) text=pack(&view,0,view.limit,0,1,0);
    temp_drop(d,tokens);
    return text;
}

static int property_name(Str text) {
    return text.size && alpha_((unsigned char)text.data[0]) && text.data[0]!='_';
}

void validate_lvs_spice_cells(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (kind==EXCLUDE_CELLS) {
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i);
            if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty subcircuit name"),
                           SVRF_ERROR,svrf_value_span(arg));
        }
        return;
    }
    if (svrf_count(args)<2) {
        diagnostic(d,"semantic.directive.missing_argument",lit("LVS MOS SWAPPABLE PROPERTIES requires at least 2 argument(s)"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<2;i++) {
        const V *arg=svrf_at(args,i);
        if (!property_name(property_text(d,arg))) {
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a property name starting with a letter"),
                       SVRF_ERROR,svrf_value_span(arg));
            return;
        }
    }
}

typedef struct Pair {
    struct Pair *next;
    Str source,drain;
    PPPath *owners;
} Pair;
typedef struct { PPIndex *guards; Pair *pairs; } PairIndex;

static void record_pair(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || lvs_spice_cells_head(n)!=MOS_PROPERTIES) return;
    const V *args=svrf_field(n,"arguments");
    if (svrf_count(args)!=2) return;
    Str source=property_text(d,svrf_at(args,0)),drain=property_text(d,svrf_at(args,1));
    if (!property_name(source) || !property_name(drain)) return;
    source=upper(d,source);
    drain=upper(d,drain);
    PairIndex *index=ctx;
    Pair *pair=index->pairs;
    while (pair && (!equal(source,pair->source) || !equal(drain,pair->drain))) pair=pair->next;
    if (!pair) {
        pair=alloc_mem(d,sizeof(*pair));
        *pair=(Pair){index->pairs,source,drain,NULL};
        index->pairs=pair;
    }
    int level=pp_coverage(index->guards,pair->owners,region);
    if (level) result_config_note(d,n,"semantic.lvs_property.duplicate_pair",
                                  "Repeated MOS source/drain property pair",level==2);
    pp_remember(index->guards,&pair->owners,region);
}

void check_lvs_mos_pairs(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    PairIndex index={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,record_pair,&index);
}
