#include "measurement_fields.h"
#include "typed_directives.h"

enum { K_AREA=1, K_EXTENT, K_PERIMETER };

int drc_print_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"DRC") ||
        !equals(svrf_text(svrf_at(words,1)),"PRINT")) return 0;
    Str measure=svrf_text(svrf_at(words,2));
    if (equals(measure,"AREA")) return K_AREA;
    if (equals(measure,"EXTENT")) return K_EXTENT;
    return equals(measure,"PERIMETER") ? K_PERIMETER : 0;
}

static int bare_path(const Parser *p,size_t i) {
    return p->t[i].tag==T_ID && at(p,i+1,"/") && p->t[i].b.byte==p->t[i+1].a.byte;
}

static int starts_statement(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    size_t next=nonl(p,i+1);
    if (at(p,next,":") || at(p,next,"::")) return 0;
    /* MASK can name a layer unless it starts MASK SVDB DIRECTORY. */
    if (at(p,i,"MASK")) return manual_at(p,i,&next)!=NULL;
    return field_starts_statement(p,i);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL};
    static const char *const width[]={"WIDTH",NULL};
    if (op>=p->limit || p->t[op].tag!=T_ID || bare_path(p,op) || field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND"))
        return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width))
        return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || starts_statement(p,end);
    }
    return 0;
}

/* SIZE_MAX starts another statement; i is an invalid operand. */
static size_t layer_end(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return SIZE_MAX;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        if (postfix(p,end) || (end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
            !at(p,end,"BY") && !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end)))
            return SIZE_MAX;
    }
    if (!part(p,i)) return i;
    if (bare_path(p,i)) return i+1; /* Diagnose the slash, not a keyword in the path. */
    size_t end=i+1,sep;
    while (at(p,sep=nonl(p,end),":") || at(p,sep,"::")) {
        size_t next=nonl(p,sep+1);
        if (!part(p,next)) return sep;
        /* A wrapped qualifier must not borrow a new statement's first word. */
        if (p->t[sep].b.byte!=p->t[next].a.byte && (next!=sep+1 || p->t[end-1].b.byte==p->t[sep].a.byte)) {
            Parser view=*p;
            view.i=next;
            if (starts_statement(p,next) || next_layer_infix(&view) || postfix(p,measure_atom_end(p,next)))
                return sep;
        }
        end=next+1;
    }
    if (starts_statement(p,i) || postfix(p,end)) return SIZE_MAX;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) {
        /* Count operands after the whole head: INSIDE EDGE A B vs. A INSIDE EDGE B. */
        size_t after=end+1;
        if (!manual_at(p,end,&after) && !field_starts_statement(p,end)) return SIZE_MAX;
        size_t left=nonl(p,after);
        if (starts_statement(p,left)) return SIZE_MAX;
        size_t right=measure_atom_end(p,left);
        /* A count constraint takes just one input after AND. */
        if (right<p->limit && at(p,end,"AND") && has(p,nonl(p,right),F_COMPARISON_SYMBOLS)) return end;
        static const char *const modes[]={"CONNECTED","LVSCAREFUL",NULL};
        if (right>=p->limit || !can_expr(p,right) || starts_statement(p,right) ||
            (at(p,end,"AND") && measure_key(p,right,modes))) return SIZE_MAX;
    }
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i,tail;
    while ((tail=layer_end(p,end))!=SIZE_MAX) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) tail=close+1;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) tail=after;
        } else if (at(p,end,"/") || at(p,end,".") || at(p,end,"$") || at(p,end,"~")) {
            tail=compact_field_end(p,end,1);
        }
        end=nonl(p,tail>end ? tail : end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *print_layer(Parser *p,size_t i,size_t end) {
    Doc *d=p->d;
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified layer name"));
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            issue(p,j,lit("Unterminated quoted layer name"));
    p->i=end;
    if (end==i+1 && p->t[i].tag==T_NUM)
        return measure_item(p,N_NumberLiteral,"value",numv(d,raw(p,i)),i);
    if (end==i+1 && p->t[i].tag==T_STR)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    V *id=spelled_str(d,pack(p,i,end,0,1,1),pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",id,i);
}

void parse_drc_print(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i),end=layer_end(p,i);
        if (end==SIZE_MAX) break;
        if (end==i) issue(p,i,join(p->d,lit("Expected a layer in "),lit(command)));
        add(p->d,args,print_layer(p,i,end));
    }
    if (svrf_count(args)) p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    p->window=outer;
}

void validate_drc_print(Doc *d,V *n,int kind) {
    (void)kind;
    if (!svrf_count(get(n,"arguments"))) {
        Str measure=svrf_text(svrf_at(get(n,"keywords"),2));
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Expected a layer in DRC PRINT "),measure),
                   SVRF_ERROR,svrf_node_span(n));
    }
}

V *drc_print_layers(Doc *d,V *n,GridLookup lookup,void *ctx) {
    V *args=get(n,"arguments");
    int area=drc_print_head(n)==K_AREA;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *layer=(V *)svrf_at(args,i);
        if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size) {
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                       SVRF_ERROR,svrf_value_span(layer));
            continue;
        }
        GridKind kind;
        if (is_node(layer,N_NumberLiteral)) {
            kind=original_layer_number(d,layer)>=0 ? GRID_ORIGINAL : GRID_INVALID;
        } else kind=lookup(ctx,layer);
        if (kind==GRID_ERROR || kind==GRID_INVALID || (area && kind==GRID_EDGE))
            diagnostic(d,"semantic.drc_print.layer_kind",
                       lit(area ? "Expected a polygon layer" : "Expected a polygon or edge layer"),
                       SVRF_ERROR,svrf_value_span(layer));
    }
    return args;
}
