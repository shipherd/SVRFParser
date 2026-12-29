#include "pp_guards.h"

typedef struct Declaration {
    struct Declaration *next;
    PPRegion *region;
    Str element,key,*roles;
    size_t count;
} Declaration;

typedef struct Request {
    struct Request *next;
    PPRegion *region;
    V *args;
} Request;

typedef struct {
    PPIndex *guards;
    PPPath *geometric,*excluded,*cases;
    Declaration *declarations,**bins;
    size_t count;
    Request *first,*last;
} PinChecks;

typedef struct { Str name; const char *alias; const V *site; } Pin;

static Str name_text(const V *v) {
    return svrf_text(svrf_field(v,is_node(v,N_StringLiteral) ? "value" : "name"));
}

static int literal(Str s) {
    for (size_t i=0;i<s.size;i++) if (s.data[i]=='$' || s.data[i]=='*' || s.data[i]=='?') return 0;
    return s.size!=0;
}

static void device_roles(Doc *d,V *n,Declaration *decl) {
    V *pins=get(n,"pins");
    size_t count=svrf_count(pins);
    if (!count || !svrf_text(get(n,"seed_layer")).size || get(n,"cmacro")) return;
    Str *roles=alloc_array(d,count,sizeof(*roles));
    for (size_t i=0;i<count;i++) {
        Str role=svrf_text(svrf_at(svrf_at(pins,i),1));
        if (!literal(role)) return;
        roles[i]=upper(d,role);
        for (size_t j=0;j<i;j++) if (equal(roles[j],roles[i])) return;
    }
    decl->roles=roles;
    decl->count=count;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    PinChecks *c=ctx;
    if (is_node(n,N_Device)) {
        V *element=get(n,"device_type");
        Str name=svrf_text(element ? element : get(n,"device_name"));
        if (!literal(name)) return;
        Declaration *decl=alloc_mem(d,sizeof(*decl));
        *decl=(Declaration){c->declarations,region,name,upper(d,name),NULL,0};
        if (certain) device_roles(d,n,decl);
        c->declarations=decl;
        c->count++;
        return;
    }
    if (!is_node(n,N_Directive)) return;
    V *keys=get(n,"keywords");
    if (equals(svrf_text(svrf_at(keys,0)),"LAYOUT") && equals(svrf_text(svrf_at(keys,1)),"SYSTEM")) {
        LayoutFormat fmt=layout_system_setting(NULL,n);
        int geo=certain && (fmt==LF_MASK || fmt==LF_OPENACCESS);
        pp_remember(c->guards,geo ? &c->geometric : &c->excluded,region);
    } else if (trace_case_flags(n) & ((1u<<TRACE_LAYOUT_CASE)|(1u<<TRACE_TYPES_CASE))) {
        pp_remember(c->guards,&c->cases,region);
    } else if (certain && lvs_device_head(n)==LVS_DEVICE_TYPE) {
        V *args=get(n,"arguments");
        for (size_t i=2;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i);
            if (!is_node(arg,N_GeometryOption)) continue;
            if (equals(svrf_text(svrf_field(arg,"kind")),"SOURCE")) return;
            break;
        }
        Request *req=alloc_mem(d,sizeof(*req));
        *req=(Request){NULL,region,args};
        if (c->last) c->last->next=req;
        else c->first=req;
        c->last=req;
    }
}

typedef struct {
    const char *names[4],*aliases[3];
    unsigned required;
} PinRule;

static const PinRule *pin_rule(Str type) {
    static const PinRule mos={{"S","G","D","B"},{"SOURCE","GATE","DRAIN"},3};
    static const PinRule bipolar={{"C","B","E","S"},{"COLLECTOR","BASE","EMITTER"},3};
    static const PinRule pair={{"POS","NEG"},{"P","N"},2};
    static const char *const types[]={
        "MOS","NMOS","PMOS","ENH","ENHANCEMENT","DEPL","DEPLETION",
        "LDDMOS","LDDNMOS","LDDPMOS","LDDENH","LDDENHANCEMENT","LDDDEPL","LDDDEPLETION",NULL
    };
    for (int i=0;types[i];i++) if (equals(type,types[i])) return &mos;
    if (equals(type,"BIPOLAR")) return &bipolar;
    if (equals(type,"CAPACITOR") || equals(type,"DIODE") || equals(type,"RESISTOR")) return &pair;
    return NULL;
}

static unsigned requested(Doc *d,const V *args,Pin pins[4]) {
    const PinRule *rule=pin_rule(upper(d,name_text(svrf_at(args,0))));
    if (!rule) return 0;
    const V *block=NULL;
    for (size_t i=2;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_BracketExpr)) { block=arg; break; }
    }
    if (!block) {
        for (unsigned i=0;i<rule->required;i++)
            pins[i]=(Pin){lit(rule->names[i]),rule->aliases[i],NULL};
        return rule->required;
    }

    /* Leave invalid local mappings to validate_device_types. */
    const V *items=svrf_field(block,"items");
    size_t count=svrf_count(items);
    if (count>4) return 0;
    int seen[4]={0};
    for (size_t i=0;i<count;i++) {
        const V *item=svrf_at(items,i),*user=svrf_field(item,"user_pin");
        Str builtin=upper(d,name_text(svrf_field(item,"builtin_pin"))),name=upper(d,name_text(user));
        unsigned k=0;
        while (k<4 && rule->names[k] && !equals(builtin,rule->names[k])) k++;
        if (k==4 || !rule->names[k] || seen[k] || !literal(name)) return 0;
        seen[k]=1;
        for (size_t j=0;j<i;j++) if (equal(pins[j].name,name)) return 0;
        pins[i]=(Pin){name,NULL,user};
    }
    for (unsigned i=0;i<rule->required;i++) if (!seen[i]) return 0;
    return (unsigned)count;
}

static int has_pin(const Declaration *decl,Pin pin) {
    for (size_t i=0;i<decl->count;i++)
        if (equal(decl->roles[i],pin.name) || (pin.alias && equals(decl->roles[i],pin.alias))) return 1;
    return 0;
}

static unsigned missing_pins(PinChecks *c,Str name,Str key,Pin pins[4],unsigned count,PPRegion *query) {
    PPPath *missing[4]={0},*possible[4];
    for (unsigned i=0;i<count;i++) possible[i]=c->excluded;
    for (Declaration *decl=c->bins[str_hash(key)%c->count];decl;decl=decl->next) {
        PPRegion *r=decl->region;
        if (!equal(decl->key,key) || !pp_compatible(r,query)) continue;
        if (!equal(decl->element,name) && pp_coverage_within(c->guards,c->cases,query,r)) continue;
        int known=decl->roles && pp_witnessed(query,r);
        for (unsigned i=0;i<count;i++) {
            /* Incomplete or competing declarations block only their own configurations. */
            int supplied=!known || has_pin(decl,pins[i]);
            pp_remember(c->guards,supplied ? &possible[i] : &missing[i],r);
        }
    }
    unsigned result=0;
    for (unsigned i=0;i<count;i++)
        if (missing[i] && pp_coverage_excluding(c->guards,missing[i],possible[i],query)) result|=1u<<i;
    return result;
}

static void check_request(Doc *d,PinChecks *c,Request *req) {
    Pin pins[4];
    unsigned count=requested(d,req->args,pins),mapped=0;
    if (!count) return;
    PPPath *queries=NULL;
    for (PPPath *p=c->geometric;p;p=p->next) {
        if (!pp_witnessed(req->region,p->region)) continue;
        PPRegion *query=pp_intersect(c->guards,req->region,p->region);
        if (query) pp_remember(c->guards,&queries,query);
    }
    for (size_t i=1;i<svrf_count(req->args);i++) {
        const V *user=svrf_at(req->args,i);
        if (!is_node(user,N_TraceName) && !is_node(user,N_StringLiteral)) break;
        Str name=name_text(user),key=upper(d,name);
        for (PPPath *q=queries;q;q=q->next) {
            unsigned missing=missing_pins(c,name,key,pins,count,q->region);
            if (missing && !pins[0].site) {
                diagnostic(d,"semantic.lvs_device.missing_builtin_pin",
                           lit("DEVICE lacks a required built-in pin for this type"),
                           d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(user));
                break;
            }
            mapped|=missing;
        }
    }
    for (unsigned i=0;i<count;i++) if (mapped & (1u<<i))
        diagnostic(d,"semantic.lvs_device.missing_user_pin",lit("Mapped user pin is absent from DEVICE"),
                   SVRF_ERROR,svrf_value_span(pins[i].site));
}

void check_lvs_pins(Doc *d,V *statements,PPIndex *guards,PPRegion *base) {
    PinChecks c={0};
    c.guards=guards;
    pp_visit_configuration(d,statements,guards,base,collect,&c);
    if (!c.first || !c.geometric || !c.count) return;
    c.bins=alloc_array(d,c.count,sizeof(*c.bins));
    memset(c.bins,0,c.count*sizeof(*c.bins));
    while (c.declarations) {
        Declaration *decl=c.declarations;
        c.declarations=decl->next;
        size_t slot=str_hash(decl->key)%c.count;
        decl->next=c.bins[slot];
        c.bins[slot]=decl;
    }
    for (Request *req=c.first;req;req=req->next) check_request(d,&c,req);
}
