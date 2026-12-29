#include "layer_fields.h"
#include "typed_directives.h"

static const char *const keys[]={"LAYOUT","SOURCE","SHORT",NULL};
enum { END_FIELD=-1, OPERAND, K_LAYOUT, K_SOURCE, K_SHORT };

int pex_netlist_filter_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"NETLIST") &&
           equals(svrf_text(svrf_at(words,2)),"FILTER");
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (p->t[op].tag!=T_ID || field_definition(p,op) ||
        (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1),stop;
        if (end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
            at(p,end,"}") || field_definition(p,end)) return 1;
        size_t next=nonl(p,end+1);
        if (p->t[end].tag!=T_ID || at(p,next,":") || at(p,next,"::")) return 0;
        return at(p,end,"MASK") ? manual_at(p,end,&stop)!=NULL : field_starts_statement(p,end);
    }
    return 0;
}

/* Count inputs after the entire operator, including multiword heads. */
static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    if (head && at(p,op,"NOT")) {
        if (!strcmp(head->name,"NOT RECTANGLE")) return !rectangle_postfix(p,end);
        if (head->kind==H_SELECTION || head->kind==H_WIDTH || head->kind==H_NEIGHBOR ||
            !strcmp(head->name,"NOT ANGLE")) return !has(p,left,F_COMPARISON_SYMBOLS);
    }
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!field_starts_statement(p,right) && !has(p,right,F_MODIFIER_STARTERS)));
}

static int field_at(const Parser *p,size_t i,int side_slot) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}") || field_definition(p,i)) return END_FIELD;
    size_t end=measure_atom_end(p,i);
    if (end<p->limit) {
        if (postfix(p,end)) return END_FIELD;
        Parser view=*p;
        view.i=i;
        int grouped=at(p,i,"(") && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
                    !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
        if ((grouped || next_layer_infix(&view)) && !prefix_operation(p,end)) return END_FIELD;
    }
    if (p->t[i].tag==T_ID) {
        size_t next=nonl(p,i+1);
        if (at(p,next,":") || at(p,next,"::")) return OPERAND;
        int key=measure_key(p,i,keys);
        /* LAYOUT can precede TEXT DEPTH, but LAYOUT PATH starts a new command. */
        if ((key==K_LAYOUT || key==K_SOURCE) &&
            (side_slot ? selector_command_at(p,i,&next) : manual_at(p,i,&next))) return END_FIELD;
        if (key) return key;
        if (field_starts_statement(p,i)) return END_FIELD;
    }
    return OPERAND;
}

static void issue(Parser *p,size_t i,const char *message,size_t opening) {
    /* Do not restart at a definition inside a rejected, balanced subtype. */
    size_t after=opening==SIZE_MAX ? SIZE_MAX : measure_atom_end(p,opening);
    size_t end=after==SIZE_MAX ? i : nonl(p,after);
    while (field_at(p,end,0)!=END_FIELD) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=layer_field_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *selector_name(Parser *p,size_t i,size_t opening) {
    int model=opening!=SIZE_MAX;
    size_t end=name_end(p,i),next=nonl(p,end);
    if (at(p,next,":") || at(p,next,"::")) issue(p,i,"Expected a qualified name",opening);
    int key=field_at(p,i,0);
    /* A dangling qualifier cannot make the next statement part of this selector. */
    for (size_t j=i+1;j<end && !at(p,next,")");j++) {
        if (!at(p,j,":") && !at(p,j,"::")) continue;
        size_t rhs=nonl(p,j+1);
        int attached=p->t[j-1].b.byte==p->t[j].a.byte && p->t[j].b.byte!=p->t[rhs].a.byte;
        if ((rhs==j+1 && !attached) || field_at(p,rhs,0)!=END_FIELD) continue;
        /* Keep a spaced keyword in a complete type unless a longer command starts here. */
        if (rhs==j+1 && !model && key!=END_FIELD && (at(p,next,"(") || field_at(p,next,1)!=OPERAND)) {
            size_t stop;
            if (!selector_command_at(p,rhs,&stop) || stop<=end) continue;
        }
        issue(p,j,"Expected a qualified name",opening);
    }
    if (!model && key==END_FIELD) return NULL;
    if (!part(p,i) || (end==i+1 && p->t[i].tag==T_NUM) ||
        (key==END_FIELD && !at(p,next,")")) || (!model && key!=OPERAND))
        issue(p,i,model ? "Expected a component subtype" : "Expected a device component type",opening);
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
            issue(p,j,"Unterminated device name",opening);
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_pex_netlist_filter(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    size_t start=nonl(p,p->i);
    V *component=selector_name(p,start,SIZE_MAX),*model=NULL;
    if (!component) return;
    size_t i=nonl(p,p->i);
    if (at(p,i,"(") && field_at(p,i,0)!=END_FIELD) {
        p->i=i+1;
        model=selector_name(p,nonl(p,p->i),i);
        if (!field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after a component subtype",i);
    }
    V *args=get(n,"arguments");
    V *selector=node(p->d,N_DeviceSelector,range(p,start,p->i));
    field(selector,"component_type",component);
    field(selector,"component_subtype",model);
    add(p->d,args,selector);
    int key=field_at(p,i=nonl(p,p->i),1);
    if (key==K_LAYOUT || key==K_SOURCE) {
        p->i=i+1;
        add(p->d,args,measure_option(p,keys[key-1],list(p->d),i));
        key=field_at(p,i=nonl(p,p->i),0);
    }
    if (key==K_SHORT) {
        p->i=i+1;
        add(p->d,args,measure_option(p,"SHORT",list(p->d),i));
        key=field_at(p,i=nonl(p,p->i),0);
    }
    if (key!=END_FIELD) issue(p,i,"Unexpected field in PEX NETLIST FILTER",SIZE_MAX);
}

void validate_pex_netlist_filter(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a device component type"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    const V *selector=svrf_at(args,0);
    const V *names[]={svrf_field(selector,"component_type"),svrf_field(selector,"component_subtype")};
    for (int i=0;i<2;i++) {
        const V *name=names[i];
        if (!name) continue;
        Str text=svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
        const char *message;
        if (!text.size) message="Expected a nonempty device name";
        else if (!i && (memchr(text.data,'*',text.size) || memchr(text.data,'?',text.size)))
            message="Component types cannot contain wildcards";
        else continue;
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(name));
    }
}
