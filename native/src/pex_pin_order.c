#include "measurement_fields.h"
#include "typed_directives.h"

enum { K_LAYOUT=1, K_SOURCE, K_FILE, K_NOXREF, K_ALLPINS };
static const char *const keys[]={"LAYOUT","SOURCE","FILE","NOXREF","ALLPINS",NULL};

int pex_pin_order_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"PIN") && equals(svrf_text(svrf_at(words,2)),"ORDER");
}

static size_t coordinate_pair_end(const Parser *p,size_t i) {
    for (int n=0;n<2;n++) {
        i=nonl(p,i);
        if (i<p->limit && p->t[i].tag==T_ID) i=name_end(p,i);
        else {
            if (at(p,i,"+") || at(p,i,"-")) i=nonl(p,i+1);
            if (i>=p->limit || p->t[i].tag!=T_NUM) return SIZE_MAX;
            i++;
        }
    }
    return nonl(p,i);
}

static int boundary(const Parser *p,size_t i,int field) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || field_definition(p,i)) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) {
        /* Distinguish a following infix expression from a field followed by AND a b. */
        size_t op=measure_atom_end(p,i);
        if (!field || !field_starts_statement(p,op)) return 1;
        size_t right=measure_atom_end(p,nonl(p,op+1));
        return right>=p->limit || !can_expr(p,right) || field_definition(p,right) ||
               field_starts_statement(p,right);
    }
    if (p->t[i].tag!=T_ID || compact_field_end(p,i,1)!=i+1 || at(p,i+1,":") || at(p,i+1,"::"))
        return 0;
    if (at(p,i,"LAYOUT") || at(p,i,"SOURCE")) {
        /* SOURCE PATH starts a command, but SOURCE followed by PATH = ... does not. */
        size_t end,j=nonl(p,i+1);
        const ManualCommand *hit=field ? selector_command_at(p,i,&end) : manual_at(p,i,&end);
        if (!hit || field_definition(p,j)) return 0;
        /* Only standalone TEXT can end after two erase coordinates. */
        if (field && !strcmp(hit->name,"LAYOUT TEXT")) {
            size_t stop=coordinate_pair_end(p,end);
            if (stop!=SIZE_MAX && boundary(p,stop,0)) return 0;
        }
        return 1;
    }
    return field_starts_statement(p,i);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && compact_field_end(p,i,1)==i+1 && !boundary(p,i,1) ? k : 0;
}

static V *filename(Parser *p) {
    size_t i=nonl(p,p->i);
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_NUM)) {
        size_t last=compact_field_end(p,i,1)-1;
        if (at(p,last,":") || at(p,last,"::")) issue(p,last,lit("Incomplete pin order filename"));
    }
    int quoted=i<p->limit && p->t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(p,i))) issue(p,i,lit("Unterminated pin order filename"));
    V *value=key(p,i) || boundary(p,i,1) ? NULL : field_literal(p,NULL,1);
    if (!value) issue(p,i,lit("Expected a pin order filename after FILE"));
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
}

void parse_pex_pin_order(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int source=key(p,i);
    if (source<K_LAYOUT || source>K_FILE)
        issue(p,i,lit("Expected LAYOUT, SOURCE or FILE in PEX PIN ORDER"));
    p->i=i+1;
    V *values=list(p->d);
    if (source==K_FILE) add(p->d,values,filename(p));
    add(p->d,args,measure_option(p,keys[source-1],values,i));
    for (int flag=K_NOXREF;flag<=K_ALLPINS;flag++) {
        if (source==K_LAYOUT || (flag==K_NOXREF && source!=K_FILE)) continue;
        i=nonl(p,p->i);
        if (key(p,i)==flag) {
            p->i=i+1;
            add(p->d,args,measure_option(p,keys[flag-1],list(p->d),i));
        }
    }
    i=nonl(p,p->i);
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

void validate_pex_pin_order(Doc *d,V *n,int kind) {
    (void)kind;
    const V *source=svrf_at(get(n,"arguments"),0);
    const V *name=svrf_at(svrf_field(source,"arguments"),0);
    if (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty pin order filename"),
                   SVRF_ERROR,svrf_value_span(name));
}
