#include "measurement_fields.h"
#include "pp_guards.h"

#define ITEM(a,i) ((V *)svrf_at((a),(i)))
#define CODE(s) "semantic.virtual_connect." s
enum { VC_CELL=1, VC_OPEN, VC_PORTS, VC_LIST, VC_ONLY, VC_YES, VC_NO, VC_UNSAT, VC_LAYOUT, VC_SOURCE,
       VC_CELL_LIST, VC_PORTS_ONLY };
static const char *const labels[]={NULL,"CELL","OPEN","PORTS","LIST","ONLY","YES","NO","UNSATISFIED",
                                  "LAYOUT","SOURCE","CELL LIST","PORTS ONLY"};

int virtual_typed_name(const char *name) {
    return !strcmp(name,"LVS CELL LIST") || !strcmp(name,"VIRTUAL CONNECT NAME") || !strcmp(name,"VIRTUAL CONNECT BOX NAME") ||
           !strcmp(name,"VIRTUAL CONNECT REPORT") || !strcmp(name,"VIRTUAL CONNECT REPORT MAXIMUM");
}
static int word(const Parser *v,size_t i,int first,int last) {
    if (i>=v->limit || v->t[i].tag!=T_ID) return 0;
    for (int k=first;k<=last;k++) if (at(v,i,labels[k]))
        return compact_field_end(v,i,0)==i+1 && !field_definition(v,i) ? k : 0;
    return 0;
}
static void claim(Parser *p,const Parser *v,size_t end) { claim_token(p,v,end-1); p->i=end; }
static int name_infix(const Parser *v,size_t i,int plain) {
    if (!plain) return directive_infix(v,i,1);
    if (!infix_line(v,i)) return 0;
    /* A complete directive or prefix operation does not need a left operand. */
    size_t op=i+1,end;
    const ManualCommand *m=manual_at(v,op,&end);
    if (m && (m->route==M_STATEMENT || m->route==M_CLOSED || m->route==M_FILENAME || m->route==M_QUOTED)) return 0;
    static const char *const prefix[]={"COPY","MERGE","AREA","LENGTH","PERIMETER","ANGLE",NULL};
    if (measure_key(v,op,prefix)) {
        size_t rhs=nonl(v,op+1);
        if (can_expr(v,rhs) && !field_definition(v,rhs)) return 0;
    }
    return 1;
}
static V *take_name(Parser *p,const Parser *v,size_t i) {
    if (i>=v->limit || (!part(v,i) && !at(v,i,"?") && !at(v,i,"*") && !at(v,i,"$") &&
                         !at(v,i,":") && !at(v,i,"::")) || field_definition(v,i)) return NULL;
    int quoted=v->t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(v,i,0);
    int plain=v->t[i].tag==T_ID && end==i+1;
    if ((plain && field_starts_statement(v,i)) || (i!=p->i && name_infix(v,i,plain))) return NULL;
    claim(p,v,end);
    Span span=range(v,i,end);
    V *f=node(p->d,quoted ? N_StringLiteral : N_TraceName,span);
    field(f,quoted ? "value" : "name",strv(p->d,quoted ? spelling(v,i) : svrf_source(p->d,span)));
    return f;
}
void parse_virtual_connect(Parser *p,V *args,int kind) {
    Parser v=*p;
    if (v.limit==v.window.end) v.limit=v.window.ceiling;
    int sides=kind==RC_LVS_CELL_LIST,nets=virtual_nets(kind);
    for (;;) {
        size_t i=nonl(&v,p->i),j;
        int k=kind==RC_VC_NAME ? word(&v,i,VC_CELL,VC_PORTS) : kind==RC_VC_REPORT ? word(&v,i,VC_YES,VC_UNSAT) :
              sides ? word(&v,i,VC_LAYOUT,VC_SOURCE) : 0;
        if (k && !(sides && manual_at(&v,i,&j))) {
            nets=0;
            claim(p,&v,i+1); j=nonl(&v,p->i);
            if (k==VC_CELL && word(&v,j,VC_LIST,VC_LIST)) { k=VC_CELL_LIST; claim(p,&v,j+1); }
            else if (k==VC_PORTS && word(&v,j,VC_ONLY,VC_ONLY)) { k=VC_PORTS_ONLY; claim(p,&v,j+1); }
            V *fields=list(p->d);
            if (k==VC_CELL || k==VC_CELL_LIST) for (;;) {
                j=nonl(&v,p->i);
                if (word(&v,j,VC_CELL,VC_PORTS)) break;
                V *name=take_name(p,&v,j);
                if (!name) break;
                add(p->d,fields,name);
                if (k==VC_CELL_LIST) break;
            }
            add(p->d,args,measure_option(p,labels[k],fields,i));
        } else {
            V *name=take_name(p,&v,i);
            if (!name) break;
            if (nets && is_node(name,N_TraceName)) p->d->semantic_features|=HAS_NAME_VARIABLES;
            add(p->d,args,name); sides=0;
        }
    }
}

static int option(const V *f) {
    if (!is_node(f,N_GeometryOption)) return 0;
    Str k=svrf_text(svrf_field(f,"kind"));
    for (int i=1;i<=VC_PORTS_ONLY;i++) if (equals(k,labels[i])) return i;
    return 0;
}
static Str name_of(const V *f) { return svrf_text(svrf_field(f,is_node(f,N_StringLiteral) ? "value" : "name")); }
static size_t first_name(V *args) {
    size_t i=0; while (is_node(svrf_at(args,i),N_GeometryOption)) i++; return i;
}
static void issue(Doc *d,V *site,const char *code,const char *msg) {
    diagnostic(d,code,lit(msg),SVRF_ERROR,svrf_value_span(site));
}
static void check_name(Doc *d,V *f,int cell) {
    Str name=name_of(f);
    if (!name.size) issue(d,f,CODE("empty_name"),"Expected a nonempty name");
    else if (cell && is_node(f,N_TraceName) && memchr(name.data,'*',name.size))
        issue(d,f,CODE("cell_wildcard"),"Cell names containing * must be quoted");
}
void validate_virtual_connect(Doc *d,V *n,int kind) {
    V *a=get(n,"arguments"); size_t len=svrf_count(a);
    if (kind==RC_VC_REPORT) {
        int first=option(svrf_at(a,0));
        size_t valid=first==VC_YES && option(svrf_at(a,1))==VC_UNSAT ? 2 : (size_t)(first==VC_YES || first==VC_NO);
        if (!valid || len!=valid) issue(d,len ? ITEM(a,valid) : n,CODE("report"),"Expected NO or YES [UNSATISFIED]");
        return;
    }
    if (kind==RC_LVS_CELL_LIST) {
        size_t i=first_name(a);
        if (i>2 || (i==2 && (option(svrf_at(a,0))!=VC_LAYOUT || option(svrf_at(a,1))!=VC_SOURCE)))
            issue(d,ITEM(a,i-1),CODE("list_side"),"Expected LAYOUT, SOURCE or LAYOUT SOURCE");
        if (len-i<2) issue(d,n,CODE("list_fields"),"LVS CELL LIST requires a list name and at least one cell");
        for (size_t j=i;j<len;j++) check_name(d,ITEM(a,j),j!=i);
        return;
    }
    if (!len || option(svrf_at(a,0))) issue(d,n,CODE("missing_net"),"Expected at least one net name");
    unsigned seen=0;
    for (size_t i=0;i<len;i++) {
        V *f=ITEM(a,i); int k=option(f);
        if (!k) {
            if (seen && !(seen&(1u<<VC_PORTS_ONLY))) issue(d,f,CODE("extra_name"),"Net names must precede selectors");
            check_name(d,f,0); continue;
        }
        if (seen&(1u<<k)) issue(d,f,CODE("duplicate_option"),"Repeated virtual connection option");
        if (k==VC_PORTS_ONLY && (seen || i+1!=len))
            issue(d,f,CODE("ports_only"),"PORTS ONLY must be last and cannot be combined with other options");
        if (k==VC_PORTS) issue(d,f,CODE("ports_only"),"Expected ONLY after PORTS");
        if (k==VC_CELL || k==VC_CELL_LIST) {
            V *fields=get(f,"arguments");
            if (!svrf_count(fields)) issue(d,f,CODE("missing_selector"),k==VC_CELL ? "Expected a name after CELL" : "Expected a name after CELL LIST");
            for (size_t j=0;j<svrf_count(fields);j++) check_name(d,ITEM(fields,j),k==VC_CELL);
        }
        seen|=1u<<k;
    }
}

typedef PPProviders Providers;
typedef struct Entry { struct Entry *next; Str name; Providers paths; V *last; } Entry;
typedef struct { Entry **buckets; size_t slots; } Names;
struct VirtualConfiguration {
    Doc *d; PPIndex *guards; Providers depth; PPPath *singletons[2];
    Names lists,members;
};
static Names names(Doc *d,size_t slots) {
    Names t={.slots=slots};
    if (slots) { t.buckets=alloc_array(d,slots,sizeof(*t.buckets)); memset(t.buckets,0,slots*sizeof(*t.buckets)); }
    return t;
}
VirtualConfiguration *virtual_config_new(Doc *d,PPIndex *guards,size_t lists,size_t members) {
    VirtualConfiguration *c=alloc_mem(d,sizeof(*c));
    *c=(VirtualConfiguration){.d=d,.guards=guards,.lists=names(d,lists),.members=names(d,members)};
    return c;
}
static Entry *entry(Doc *d,Names *t,Str key,int create) {
    if (!t->slots || !key.size) return NULL;
    Entry **slot=t->buckets+str_hash(key)%t->slots;
    for (Entry *p=*slot;p;p=p->next) if (equal(p->name,key)) return p;
    if (!create) return NULL;
    Entry *p=alloc_mem(d,sizeof(*p)); *p=(Entry){.next=*slot,.name=key}; *slot=p; return p;
}
static Providers *list_paths(VirtualConfiguration *c,Str key,int create) {
    Entry *p=entry(c->d,&c->lists,upper(c->d,key),create);
    return p ? &p->paths : NULL;
}
const PPProviders *lvs_list_paths(VirtualConfiguration *c,Str name) {
    return c ? list_paths(c,name,0) : NULL;
}
static void remember(PPIndex *g,Providers *out,PPRegion *r,int certain) {
    pp_remember(g,&out->possible,r);
    if (certain) pp_remember(g,&out->certain,r);
}
void virtual_config_collect(VirtualConfiguration *c,V *n,int kind,PPRegion *r,int certain) {
    V *a=get(n,"arguments"),*k=get(n,"keywords"); Providers *out=NULL;
    if (kind==RC_VC_DEPTH && svrf_count(k)==4 && equals(svrf_text(svrf_at(k,3)),"ALL") && !svrf_count(a))
        out=&c->depth;
    else if (kind==RC_LVS_CELL_LIST) {
        size_t i=first_name(a);
        if (svrf_count(a)-i>=2) out=list_paths(c,name_of(svrf_at(a,i)),1);
    }
    if (out) remember(c->guards,out,r,certain);
}
static void require(VirtualConfiguration *c,Providers *p,PPRegion *r,int certain,V *site,const char *code,const char *msg) {
    if (!p || pp_coverage(c->guards,p->certain,r)!=2)
        result_config_note(c->d,site,code,msg,certain && (!p || !pp_coverage(c->guards,p->possible,r)));
}
void virtual_config_check(VirtualConfiguration *c,V *n,int kind,PPRegion *r,int certain) {
    if (kind==RC_LVS_CELL_LIST) {
        V *a=get(n,"arguments");
        for (size_t i=first_name(a)+1;i<svrf_count(a);i++) {
            V *f=ITEM(a,i); Str key=name_of(f);
            if (!key.size || memchr(key.data,'*',key.size) || memchr(key.data,'$',key.size)) continue;
            Entry *e=entry(c->d,&c->members,key,1);
            if (e->last==n) continue;
            if (pp_coverage(c->guards,e->paths.possible,r))
                result_config_note(c->d,f,CODE("duplicate_cell"),"The same cell name appears in multiple LVS CELL LIST statements",
                                   certain && pp_coverage(c->guards,e->paths.certain,r)==2);
            e->last=n; remember(c->guards,&e->paths,r,certain);
        }
        return;
    }
    if (kind==RC_VC_DEPTH || kind==RC_VC_BOX_COLON) {
        if (certain) {
            PPPath **prior=c->singletons+(kind==RC_VC_BOX_COLON);
            int level=pp_coverage(c->guards,*prior,r);
            if (level) result_config_note(c->d,n,CODE("duplicate"),"This configuration can be specified only once",level==2);
            pp_remember(c->guards,prior,r);
        }
        return;
    }
    if (kind!=RC_VC_NAME) return;
    V *a=get(n,"arguments"); int scoped=0;
    for (size_t i=0;i<svrf_count(a);i++) {
        int k=option(svrf_at(a,i)); if (k==VC_PORTS || k==VC_PORTS_ONLY) return;
    }
    for (size_t i=0;i<svrf_count(a);i++) {
        V *f=ITEM(a,i); int k=option(f);
        if (k!=VC_CELL && k!=VC_CELL_LIST) continue;
        V *first=ITEM(get(f,"arguments"),0); if (!first) continue;
        if (!scoped) { require(c,&c->depth,r,certain,f,CODE("depth"),"Cell selectors require VIRTUAL CONNECT DEPTH ALL"); scoped=1; }
        if (k==VC_CELL_LIST && name_of(first).size)
            require(c,list_paths(c,name_of(first),0),r,certain,first,CODE("cell_list"),"No matching LVS CELL LIST");
    }
}
