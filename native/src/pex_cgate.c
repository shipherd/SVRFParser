#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { K_ALL=1, K_COUPLING, K_CENTER, K_GATEENDS };
static const char *const keys[]={"ALL","COUPLING","CENTER","GATEENDS",NULL};

int pex_cgate_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"EXTRACT") && equals(svrf_text(svrf_at(words,2)),"CGATE");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i,int required) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag t=p->t[i].tag;
    if (!part(p,i)) return t==T_END || t==T_PP || t==T_AT || at(p,i,"}");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) || (t==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    if (!infix_at(p,i)) return 0;
    /* A required selector or mode can precede a complete prefix operation. */
    if (required && field_starts_statement(p,end)) {
        size_t right=measure_atom_end(p,nonl(p,end+1));
        if (right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right))
            return 0;
    }
    return 1;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *gate(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) issue(p,i,"Expected a gate layer name");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified gate layer name");
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated gate layer name");
    p->i=end;
    if (end==i+1 && p->t[i].tag==T_STR)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_pex_cgate(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (!boundary(p,i,!svrf_count(args))) {
        int key=measure_key(p,i,keys);
        if (key) {
            if (!svrf_count(args) && key==K_ALL) {
                p->i=i+1;
                add(p->d,args,measure_option(p,"ALL",list(p->d),i));
                i=nonl(p,p->i);
            }
            break;
        }
        add(p->d,args,gate(p,i));
        i=nonl(p,p->i);
    }
    if (!svrf_count(args)) issue(p,i,"Expected ALL or a gate layer name");
    if (measure_key(p,i,keys)==K_COUPLING && !infix_at(p,i)) {
        size_t j=nonl(p,i+1);
        int mode=measure_key(p,j,keys);
        if ((mode!=K_CENTER && mode!=K_GATEENDS) || boundary(p,j,1))
            issue(p,j,"Expected CENTER or GATEENDS after COUPLING");
        p->i=j+1;
        V *values=list(p->d);
        add(p->d,values,measure_option(p,keys[mode-1],list(p->d),j));
        add(p->d,args,measure_option(p,"COUPLING",values,i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field in PEX EXTRACT CGATE");
    p->window=outer;
}

void validate_pex_cgate(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty gate layer name"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct Gate {
    struct Gate *next;
    Str name;
    PPPath *owners;
} Gate;

typedef struct {
    PPIndex *guards;
    PPPath *all;
    Gate **buckets;
    size_t capacity;
} Settings;

static PPPath **gate_owners(Doc *d,Settings *s,Str name) {
    name=upper(d,name);
    Gate **slot=s->buckets+str_hash(name)%s->capacity;
    for (Gate *entry=*slot;entry;entry=entry->next)
        if (equal(entry->name,name)) return &entry->owners;
    Gate *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Gate){.name=name,.next=*slot};
    *slot=entry;
    return &entry->owners;
}

static void visit(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_cgate_head(n)) return;
    Settings *s=ctx;
    const V *args=get(n,"arguments");
    if (!s->buckets) {
        s->capacity+=svrf_count(args);
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        PPPath **owners;
        if (is_node(arg,N_GeometryOption)) {
            if (equals(svrf_text(get(arg,"kind")),"COUPLING")) break;
            owners=&s->all;
        } else {
            Str name=svrf_text(get(arg,is_node(arg,N_TraceName) ? "name" : "value"));
            if (!name.size) continue;
            owners=gate_owners(d,s,name);
        }
        int level=pp_coverage(s->guards,*owners,region);
        if (level) result_config_note(d,arg,"semantic.pex.duplicate_cgate","Repeated PEX EXTRACT CGATE selector",level==2);
        pp_remember(s->guards,owners,region);
    }
}

void check_pex_cgate(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,visit,&s);
    if (s.capacity<2) return;
    s.buckets=alloc_array(d,s.capacity,sizeof(*s.buckets));
    memset(s.buckets,0,s.capacity*sizeof(*s.buckets));
    pp_visit_configuration(d,statements,guards,root,visit,&s);
}
