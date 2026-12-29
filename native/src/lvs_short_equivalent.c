#include "typed_directives.h"
#include "lvs_matrix.h"
#include "directive_scalars.h"

#define CODE(s) "semantic.lvs_short_equivalent." s
#define ITEM(a,i) ((V *)svrf_at((a),(i)))

static const char *const modes[]={"NO","MATRIX","PARALLEL","SPLIT",NULL};
static const char *const starts[]={"BY","WITHIN","CELL",NULL};
static const char *const tails[]={"SUBTYPE","TOLERANCE","LIST",NULL};
static const char *const labels[]={"BY SUBTYPE","WITHIN TOLERANCE","CELL LIST"};

static int word(const V *words,size_t i,const char *s) {
    return equals(svrf_text(svrf_at(words,i)),s);
}

int lvs_short_equivalent_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && word(words,0,"LVS") && word(words,1,"SHORT") &&
           word(words,2,"EQUIVALENT") && word(words,3,"NODES");
}

static int dangling(const Parser *p,size_t i) {
    /* Definition lookahead may otherwise join a qualifier to the next row. */
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_NUM)) return 0;
    size_t last=compact_field_end(p,i,0)-1;
    return at(p,last,":") || at(p,last,"::");
}

static int boundary(const Parser *p,size_t i,int field) {
    static const char *const size[]={"SIZE",NULL},*const by[]={"BY",NULL};
    if (i>=p->limit || at(p,i,"{")) return 1;
    if (dangling(p,i)) return 0;
    if (p->t[i].tag==T_ID && compact_field_end(p,i,0)!=i+1 && !at(p,i+1,":") &&
        !at(p,i+1,"::") && field_starts_statement(p,i)) return 0;
    if (scalar_boundary(p,i,field) || (at(p,i,"(") && infix_line(p,i))) return 1;
    if (!part(p,i)) return 0;
    size_t op=name_end(p,i);
    return measure_key(p,op,size) && measure_key(p,nonl(p,op+1),by);
}

static void bad_field(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,compact_field_end(p,end,0));
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int key(const Parser *p,size_t i,const char *const keys[]) {
    int k=measure_key(p,i,keys);
    return k && compact_field_end(p,i,0)==i+1 && !boundary(p,i,1) ? k : 0;
}

static V *list_name(Parser *p) {
    size_t i=nonl(p,p->i);
    if (dangling(p,i) || boundary(p,i,1) || (!part(p,i) && !at(p,i,"?") && !at(p,i,"*") &&
        !at(p,i,"$") && !at(p,i,":") && !at(p,i,"::")))
        bad_field(p,i,lit("Expected an LVS cell list name"));
    int quoted=p->t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(p,i,0);
    p->i=end;
    Span span=range(p,i,p->i);
    V *value=node(p->d,quoted ? N_StringLiteral : N_TraceName,span);
    field(value,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : svrf_source(p->d,span)));
    return value;
}

void parse_lvs_short_equivalent(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int mode=key(p,i,modes);
    if (!mode) bad_field(p,i,lit("Expected NO, MATRIX, PARALLEL or SPLIT after LVS SHORT EQUIVALENT NODES"));
    p->i=i+1;
    add(d,args,measure_option(p,modes[mode-1],list(d),i));
    for (int k=0;starts[k];k++) {
        i=nonl(p,p->i);
        if (key(p,i,starts)!=k+1) continue;
        if (k==0 && mode!=4) bad_field(p,i,lit("BY SUBTYPE requires SPLIT"));
        if (k==2 && mode==2) bad_field(p,i,lit("CELL LIST is not allowed with MATRIX"));
        size_t j=nonl(p,i+1);
        if (key(p,j,tails)!=k+1) bad_field(p,j,join(d,lit("Expected "),lit(tails[k])));
        p->i=j+1;
        V *fields=list(d);
        if (k==2) add(d,fields,list_name(p));
        add(d,args,measure_option(p,labels[k],fields,i));
    }
    i=nonl(p,p->i);
    if (!boundary(p,i,0)) bad_field(p,i,join(d,lit("Unexpected field after "),lit(command)));
}

static int option(const V *args,size_t i,const char *s) {
    return equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),s);
}

static V *scope_name(V *args) {
    size_t last=svrf_count(args)-1;
    return option(args,last,"CELL LIST") ? ITEM(get(ITEM(args,last),"arguments"),0) : NULL;
}

static Str name_of(const V *f) {
    return svrf_text(svrf_field(f,is_node(f,N_StringLiteral) ? "value" : "name"));
}

void validate_lvs_short_equivalent(Doc *d,V *n,int kind) {
    (void)kind;
    V *site=scope_name(get(n,"arguments"));
    if (site && !name_of(site).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty LVS cell list name"),
                   SVRF_ERROR,svrf_value_span(site));
}

enum { PARALLEL_OFF, SPLIT_OFF, INJECT_OFF, RECOGNIZE_OFF, CONFLICT, SETTINGS };

static int matrix_setting(Doc *d,V *words,V *args) {
    size_t len=svrf_count(words);
    if (len==3 && word(words,1,"INJECT") && word(words,2,"LOGIC"))
        return svrf_count(args)==1 && word(args,0,"NO") ? INJECT_OFF : CONFLICT;
    if (len==3 && word(words,1,"RECOGNIZE") && word(words,2,"GATES") &&
        is_node(svrf_at(args,0),N_GeometryOption)) {
        if (!option(args,0,"NONE")) return CONFLICT;
        for (size_t i=1;i<svrf_count(args);i++)
            if (option(args,i,"CELL LIST")) return -1;
        return RECOGNIZE_OFF;
    }
    if (!word(words,1,"REDUCE")) return -1;
    if (len==4 && word(words,2,"PARALLEL") && word(words,3,"MOS"))
        return option(args,0,"NO") ? PARALLEL_OFF : CONFLICT;
    if (len==4 && word(words,2,"SPLIT") && word(words,3,"GATES"))
        return option(args,0,"NO") ? SPLIT_OFF : CONFLICT;
    if (len==4 && word(words,2,"SERIES") && word(words,3,"MOS") && option(args,0,"YES"))
        return CONFLICT;
    if (len==5 && word(words,2,"SEMI") && word(words,3,"SERIES") && word(words,4,"MOS") && word(args,0,"YES"))
        return CONFLICT;
    if (len==2 && !option(args,2,"NO")) {
        Str type=name_of(svrf_field(svrf_at(args,0),"component_type"));
        if (equals(lvs_component_family(upper(d,type)),"M")) return CONFLICT;
    }
    return -1;
}

/* Each scope has four possible modes (counting SPLIT BY SUBTYPE separately),
   with or without WITHIN TOLERANCE. Only different settings conflict. */
typedef struct Scope {
    struct Scope *next;
    Str name;
    PPPath *conflicts[8];
} Scope;

typedef struct {
    PPIndex *guards;
    PPPath *controls[SETTINGS],*defaults,*split_enabled;
    VirtualConfiguration *lists;
    size_t slots,count;
    Scope **table;
} Configuration;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    V *words=get(n,"keywords");
    if (!word(words,0,"LVS")) return;
    Configuration *c=ctx;
    if (svrf_count(words)==3 && word(words,1,"CELL") && word(words,2,"LIST")) {
        if (!c->lists) c->lists=virtual_config_new(d,c->guards,c->slots,0);
        virtual_config_collect(c->lists,n,RC_LVS_CELL_LIST,region,certain);
    } else if (lvs_short_equivalent_head(n)) {
        if (scope_name(get(n,"arguments"))) c->count++;
    } else if (certain) {
        int k=matrix_setting(d,words,get(n,"arguments"));
        if (k>=0) pp_remember(c->guards,&c->controls[k],region);
        if (k==CONFLICT && word(words,1,"REDUCE") && word(words,2,"SPLIT") &&
            word(words,3,"GATES") && option(get(n,"arguments"),0,"YES"))
            pp_remember(c->guards,&c->split_enabled,region);
    }
}

static int scoped_conflict(Doc *d,Configuration *c,Str name,V *args,PPRegion *region) {
    Scope **slot=c->table+str_hash(name)%c->count;
    Scope *s=*slot;
    while (s && !equal(s->name,name)) s=s->next;
    if (!s) {
        s=alloc_mem(d,sizeof(*s));
        *s=(Scope){.name=name,.next=*slot};
        *slot=s;
    }
    int mode=option(args,0,"NO") ? 0 : option(args,0,"PARALLEL") ? 1 : 2+option(args,1,"BY SUBTYPE");
    int index=2*mode+option(args,svrf_count(args)-2,"WITHIN TOLERANCE");
    for (int i=0;i<8;i++)
        if (i!=index) pp_remember(c->guards,&s->conflicts[i],region);
    return pp_coverage(c->guards,s->conflicts[index],region);
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !lvs_short_equivalent_head(n)) return;
    Configuration *c=ctx;
    V *args=get(n,"arguments"),*site=scope_name(args);
    int level;
    if (site) {
        Str name=name_of(site);
        if (!name.size) return;
        const PPProviders *paths=lvs_list_paths(c->lists,name);
        if (!paths || pp_coverage(c->guards,paths->certain,region)!=2)
            result_config_note(d,site,CODE("cell_list"),"No matching LVS CELL LIST",
                               certain && (!paths || !pp_reachable(paths->possible,region)));
        if (!certain) return;
        level=scoped_conflict(d,c,upper(d,name),args,region);
    } else {
        if (!certain) return;
        site=n;
        level=pp_coverage(c->guards,c->defaults,region);
        pp_remember(c->guards,&c->defaults,region);
    }
    if (level) result_config_note(d,site,CODE("duplicate"),"Conflicting LVS SHORT EQUIVALENT NODES settings",level==2);
    if (option(args,0,"PARALLEL")) {
        int conflict=pp_coverage(c->guards,c->split_enabled,region);
        if (conflict) result_config_note(d,ITEM(args,0),CODE("parallel"),
            "PARALLEL conflicts with LVS REDUCE SPLIT GATES YES",conflict==2);
    }
    if (option(args,0,"MATRIX")) {
        int conflict=lvs_matrix_severity(c->guards,c->controls,CONFLICT,region);
        if (conflict) result_config_note(d,ITEM(args,0),CODE("matrix"),
            "MATRIX requires disabled MOS reduction, split gates, gate recognition and logic injection",conflict==2);
    }
}

void check_lvs_short_equivalent(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.guards=guards,.slots=svrf_count(statements)};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (c.count) {
        c.table=alloc_array(d,c.count,sizeof(*c.table));
        memset(c.table,0,c.count*sizeof(*c.table));
    }
    pp_visit_configuration(d,statements,guards,root,check,&c);
}
