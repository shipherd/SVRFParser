#include "measurement_fields.h"
#include "typed_directives.h"

enum { K_ALL=1, K_SIMPLE, K_NONE, K_MIX, K_XALSO, K_WITHIN, K_WITH, K_CELL };
static const char *const keys[]={"ALL","SIMPLE","NONE","MIX","XALSO","WITHIN","WITH","CELL",NULL};
static const char *const tails[]={NULL,NULL,NULL,NULL,"SUBTYPES",NULL,"TOLERANCE","SUBSTRATE","LIST"};
static const char *const labels[]={NULL,"ALL","SIMPLE","NONE","MIX SUBTYPES","XALSO",
                                   "WITHIN TOLERANCE","WITH SUBSTRATE","CELL LIST"};

int lvs_gate_recognition_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"RECOGNIZE") &&
           equals(svrf_text(svrf_at(words,2)),"GATES");
}

static int boundary(const Parser *p,size_t i,int mode) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}") || field_definition(p,i) ||
        (at(p,i,"(") && infix_line(p,i))) return 1;
    /* A required mode may directly precede a prefix operation such as AND. */
    if (mode && (at(p,i,"ALL") || at(p,i,"SIMPLE") || at(p,i,"NONE")) &&
        p->t[i].tag==T_ID && compact_field_end(p,i,0)==i+1) return 0;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return 1;
    if (p->t[i].tag!=T_ID || compact_field_end(p,i,0)!=i+1) return 0;
    /* WITH can also introduce an independent geometry operation. */
    size_t end=i;
    return at(p,i,"WITH") ? manual_at(p,i,&end)!=NULL : field_starts_statement(p,i);
}

static V *literal(Parser *p,size_t i) {
    if (p->t[i].tag==T_STR) {
        p->i=i+1;
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    }
    if (!part(p,i) && !at(p,i,"$") && !at(p,i,":") && !at(p,i,"::") && !at(p,i,"?") && !at(p,i,"*")) {
        if (at(p,i,"[")) {
            p->i=i;
            reject_bracket_field(p,lit("Gate recognition"));
        }
        size_t end=i;
        while (!boundary(p,end,0)) end=nonl(p,end+1);
        p->window.claimed=p->recovery_stop=end;
        syntax_at(p,i,lit("Unexpected gate recognition field"));
    }
    p->i=compact_field_end(p,i,0);
    return measure_item(p,N_TraceName,"name",strv(p->d,svrf_source(p->d,range(p,i,p->i))),i);
}

void parse_lvs_gate_recognition(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        if (boundary(p,i,!svrf_count(args))) break;
        int k=measure_key(p,i,keys);
        size_t end=i+1;
        if (k && compact_field_end(p,i,0)!=end) k=0;
        if (tails[k]) {
            size_t j=nonl(p,end);
            if (j<p->limit && p->t[j].tag==T_ID && at(p,j,tails[k]) &&
                compact_field_end(p,j,0)==j+1 && !field_definition(p,j)) end=j+1;
            else k=0;
        }
        if (!k) {
            add(p->d,args,literal(p,i));
            continue;
        }
        p->i=end;
        V *values=list(p->d);
        if (k==K_CELL) {
            size_t j=nonl(p,end);
            if (!boundary(p,j,0)) add(p->d,values,literal(p,j));
        }
        add(p->d,args,measure_option(p,labels[k],values,i));
    }
    p->window=outer;
}

static int option(const V *arg) {
    if (!is_node(arg,N_GeometryOption)) return 0;
    Str name=svrf_text(svrf_field(arg,"kind"));
    for (int k=K_ALL;k<=K_CELL;k++) if (equals(name,labels[k])) return k;
    return 0;
}

static Str name_of(const V *site) {
    return svrf_text(svrf_field(site,is_node(site,N_StringLiteral) ? "value" : "name"));
}

static unsigned error_at(Doc *d,V *site,const char *code,const char *message) {
    if (d) diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
    return 0;
}

/* A zero mask excludes malformed statements from the configuration check. */
static unsigned setting(Doc *d,V *n,V **selector) {
    const char *invalid="semantic.directive.invalid_value";
    V *args=get(n,"arguments"),*first=(V *)svrf_at(args,0);
    if (!first) return error_at(d,n,"semantic.directive.missing_argument","Expected a gate recognition mode");
    int mode=option(first),last=K_NONE;
    if (!mode || mode>K_NONE) return error_at(d,first,invalid,"Expected ALL, SIMPLE or NONE");
    unsigned mask=1u<<mode;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *field=(V *)svrf_at(args,i);
        int key=option(field);
        if (key<=last) return error_at(d,field,invalid,"Invalid gate recognition option or option order");
        last=key;
        if (key==K_CELL) {
            *selector=(V *)svrf_at(get(field,"arguments"),0);
            if (!*selector) return error_at(d,field,"semantic.directive.argument_shape","Expected a name after CELL LIST");
            if (!name_of(*selector).size) return error_at(d,*selector,invalid,"Expected a nonempty cell list name");
        } else if (mode!=K_NONE) mask|=1u<<key;
    }
    return mask;
}

void validate_lvs_gate_recognition(Doc *d,V *n,int kind) {
    (void)kind;
    V *selector=NULL;
    setting(d,n,&selector);
}

typedef struct Rule {
    struct Rule *next;
    Str name;
    unsigned mask;
    PPPath path;
} Rule;

typedef struct {
    PPIndex *guards;
    PPPath *defaults;
    Rule **buckets;
    size_t capacity;
} Settings;

static void check_rule(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_gate_recognition_head(n)) return;
    Settings *s=ctx;
    V *selector=NULL;
    unsigned mask=setting(NULL,n,&selector);
    if (!mask) return;
    if (!selector) {
        int level=pp_coverage(s->guards,s->defaults,region);
        if (level) result_config_note(d,n,"semantic.lvs_gate_recognition.duplicate",
                                      "Repeated global gate recognition setting",level==2);
        pp_remember(s->guards,&s->defaults,region);
        return;
    }
    Str name=upper(d,name_of(selector));
    if (!s->buckets) {
        s->buckets=alloc_array(d,s->capacity,sizeof(*s->buckets));
        memset(s->buckets,0,s->capacity*sizeof(*s->buckets));
    }
    Rule **slot=s->buckets+str_hash(name)%s->capacity;
    PPPath *conflicts=NULL;
    int known=0;
    /* Reuse path links for the union of incompatible settings at this use. */
    for (Rule *r=*slot;r;r=r->next) {
        if (!equal(r->name,name)) continue;
        if (r->mask!=mask) {
            r->path.next=conflicts;
            conflicts=&r->path;
        } else if (r->path.region==region) known=1;
    }
    int level=pp_coverage(s->guards,conflicts,region);
    if (level) result_config_note(d,selector,"semantic.lvs_gate_recognition.conflict",
                                  "Conflicting gate recognition settings for the same cell list",level==2);
    if (!known) {
        Rule *r=alloc_mem(d,sizeof(*r));
        *r=(Rule){.next=*slot,.name=name,.mask=mask,.path={.region=region}};
        *slot=r;
    }
}

void check_lvs_gate_recognition(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.guards=guards,.capacity=svrf_count(statements)+64};
    pp_visit_configuration(d,statements,guards,root,check_rule,&s);
}
