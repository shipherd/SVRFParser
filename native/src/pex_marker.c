#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const modes[]={"NONE","ANCHOR","MASK","EXTRACT","LEE",NULL};

int pex_marker_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"MARKER");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,nonl(p,op+1));
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (part(p,i) && (at(p,i+1,":") || at(p,i+1,"::"))) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
    }
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Parser view=*p;
    view.i=i;
    if (measure_key(p,i,modes)) {
        /* Bare MASK and ANCHOR dispatch as directives, not left operands.
           Only a complete command such as MASK SVDB DIRECTORY takes precedence. */
        if (starts_line(p,i)) {
            size_t end=i;
            return manual_at(p,i,&end)!=NULL;
        }
        return next_layer_infix(&view) && !prefix_operation(p,i+1);
    }
    return field_definition(p,i) || next_layer_infix(&view) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *marker_name(Parser *p,size_t i) {
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
        issue(p,i,"Expected a calibrated name or marker mode");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name in PEX MARKER");
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated calibrated name");
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_pex_marker(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (!boundary(p,i) && !measure_key(p,i,modes)) {
        add(p->d,args,marker_name(p,i));
        i=nonl(p,p->i);
    }
    int mode=measure_key(p,i,modes);
    if (mode && !boundary(p,i)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,modes[mode-1],list(p->d),i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) issue(p,i,"Unexpected field in PEX MARKER");
    p->window=outer;
}

static V *selector(V *n) {
    V *first=(V *)svrf_at(get(n,"arguments"),0);
    return is_node(first,N_GeometryOption) ? NULL : first;
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

void validate_pex_marker(Doc *d,V *n,int kind) {
    (void)kind;
    V *arg=selector(n);
    if (arg && !name_text(arg).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty calibrated name"),
                   SVRF_ERROR,svrf_node_span(arg));
}

typedef struct Marker {
    struct Marker *next;
    Str name;
    PPPath *owners;
} Marker;

typedef struct {
    PPIndex *guards;
    PPPath *global;
    Marker **buckets;
    size_t capacity;
} Settings;

static PPPath **layer_owners(Doc *d,Settings *settings,Str name) {
    name=upper(d,name);
    Marker **slot=settings->buckets+str_hash(name)%settings->capacity;
    for (Marker *entry=*slot;entry;entry=entry->next)
        if (equal(entry->name,name)) return &entry->owners;
    Marker *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Marker){.next=*slot,.name=name};
    *slot=entry;
    return &entry->owners;
}

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_marker_head(n)) return;
    Settings *settings=ctx;
    V *arg=selector(n);
    PPPath **owners=&settings->global;
    if (arg) {
        Str name=name_text(arg);
        if (!name.size) return;
        owners=layer_owners(d,settings,name);
    }
    int level=pp_coverage(settings->guards,*owners,region);
    if (level) result_config_note(d,arg ? arg : n,"semantic.pex.duplicate_marker",
                                  "Repeated PEX MARKER setting",level==2);
    pp_remember(settings->guards,owners,region);
}

void check_pex_marker(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards,.capacity=svrf_count(statements)+64};
    settings.buckets=alloc_array(d,settings.capacity,sizeof(*settings.buckets));
    memset(settings.buckets,0,settings.capacity*sizeof(*settings.buckets));
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
