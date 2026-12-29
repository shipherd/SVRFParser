#include "result_files.h"
#include <float.h>
#include <math.h>


ResultFiles *result_files_new(Doc *d,PPIndex *guards,size_t slots,OutputNumber number,void *ctx) {
    ResultFiles *c=alloc_mem(d,sizeof(*c));
    *c=(ResultFiles){.d=d,.guards=guards,.slots=slots,.number=number,.ctx=ctx};
    c->files=alloc_array(d,slots,sizeof(*c->files)); memset(c->files,0,slots*sizeof(*c->files));
    c->selectors=alloc_array(d,slots,sizeof(*c->selectors)); memset(c->selectors,0,slots*sizeof(*c->selectors));
    return c;
}
/* NULL + a site is an unresolved explicit target; NULL without a site is an omitted filename. */
static Output *destination(ResultFiles *c,V *args,size_t start,V **site) {
    for (size_t i=start;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i); if (!is_node(f,N_StringLiteral)) continue;
        *site=f; Str key=svrf_text(get(f,"value"));
        if (!key.size || memchr(key.data,'$',key.size) || (key.size>=5 && equals(upper(c->d,sub(key,0,5)),"PIPE "))) break;
        Output **slot=&c->files[str_hash(key)%c->slots];
        for (Output *o=*slot;o;o=o->next) if (equal(o->name,key)) return o;
        Output *o=alloc_mem(c->d,sizeof(*o)); *o=(Output){.next=*slot,.name=key}; *slot=o; return o;
    }
    return NULL;
}
static Format output_format(V *args,Format fallback,V **site) {
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i); Str k=svrf_text(svrf_field(f,"kind"));
        Format fmt=equals(k,"ASCII") ? RF_ASCII : equals(k,"OASIS") ? RF_OASIS :
            equals(k,"GDS") || equals(k,"GDSII") || equals(k,"GDS2") ? RF_GDS : RF_DEFAULT;
        if (fmt==RF_DEFAULT) continue;
        if (*site) { *site=NULL; return RF_UNKNOWN; }
        *site=f; fallback=fmt;
    }
    return fallback;
}
Format file_effective(Format fmt,Format global) {
    return fmt!=RF_DEFAULT ? fmt : global==RF_UNKNOWN ? RF_EITHER : global==RF_OASIS ? RF_OASIS : RF_GDS;
}
static int different(Format a,Format b) {
    if (a==b || a==RF_UNKNOWN || b==RF_UNKNOWN) return 0;
    return (a!=RF_EITHER && b!=RF_EITHER) || a==RF_ASCII || b==RF_ASCII;
}
void result_file_global(ResultFiles *c,V *node,PPRegion *region) {
    V *args=get(node,"arguments"),*dest=NULL,*fmt=NULL; Output *target=destination(c,args,0,&dest);
    Global *g=alloc_mem(c->d,sizeof(*g));
    *g=(Global){.next=c->configurations,.target=target,.format=dest ? output_format(args,RF_ASCII,&fmt) : RF_UNKNOWN,.region=region};
    file_labels(c,args,g->labels,!dest);
    c->configurations=g; pp_remember(c->guards,&c->declared,region);
    if (target) pp_remember(c->guards,&target->globals,region);
}
Selector *file_selector(ResultFiles *c,Output *target,Str name,uint64_t hash,int create) {
    if (!name.size) return NULL;
    Selector **slot=c->selectors+(hash^(uintptr_t)target)%c->slots;
    for (Selector *s=*slot;s;s=s->next) if (s->target==target && equal(s->name,name)) return s;
    if (!create) return NULL;
    Selector *s=alloc_mem(c->d,sizeof(*s)); *s=(Selector){.next=*slot,.target=target,.name=name}; *slot=s; return s;
}
PPPath *file_union(ResultFiles *c,PPPath *a,PPPath *b) {
    if (!a || (b && !b->region->parent)) return b;
    if (!b || a==b || !a->region->parent) return a;
    for (;b;b=b->next) pp_remember(c->guards,&a,b->region);
    return a;
}
int file_level_within(ResultFiles *c,PPPath *owners,PPRegion *query,const Global *g) {
    if (!owners) return 0;
    if (g || !c->declared) return pp_coverage_within(c->guards,owners,query,g ? g->region : NULL);
    int level=pp_coverage_excluding(c->guards,owners,c->declared,query);
    return level && pp_coverage(c->guards,file_union(c,owners,c->declared),query)==2 ? 2 : level;
}
typedef struct {
    Output *target; Format format; Str name; uint64_t hash; PPRegion *query; unsigned possible,always,modes;
} Mapping;
static void observe(Mapping *m,unsigned bit,int level) {
    if (level) m->possible|=bit;
    if (level!=2) m->always&=~bit;
}
/* Keep each declared file paired with its format. The fallback world is outside all declarations. */
int file_sources(ResultFiles *c,Output *key,const Global *g,Output *sources[2]) {
    Output *target=g ? g->target : NULL;
    int implicit=key==&c->implicit,shares=implicit || (target && key==target);
    sources[0]=key; sources[1]=shares && target ? implicit ? target : &c->implicit : NULL;
    return shares;
}
static void check_world(ResultFiles *c,Mapping *m,const Global *g) {
    Output *sources[2]; int shares=file_sources(c,m->target,g,sources);
    Format global=g ? g->format : RF_DEFAULT,fmt=file_effective(m->format,global);
    m->modes|=1u<<fmt;
    int conflict=g && shares && different(fmt,global);
    PPPath *others=NULL,*duplicates=NULL;
    for (int i=0;i<2;i++) if (sources[i]) {
        Output *s=sources[i];
        if (!conflict) for (int j=0;j<RF_UNKNOWN;j++)
            if (different(fmt,file_effective((Format)j,global))) others=file_union(c,others,s->formats[j]);
        Selector *prior=file_selector(c,s,m->name,m->hash,0);
        if (prior) duplicates=file_union(c,duplicates,prior->paths);
    }
    observe(m,1,conflict ? 2 : file_level_within(c,others,m->query,g));
    observe(m,2,file_level_within(c,duplicates,m->query,g));
}
static int disagree(Factors a,Factors b) {
    if (a.present!=b.present) return 1;
    for (unsigned i=0;i<3;i++) if ((a.known&b.known)&(1u<<i)) {
        double x=a.values[i],y=b.values[i];
        if (fabs(x-y)>8*DBL_EPSILON*fmax(fabs(x),fabs(y))) return 1;
    }
    return 0;
}
static int conflict(Doc *d,ResultFiles *c,Variant **list,Factors factors,PPRegion *region) {
    Variant *same=NULL; PPPath *incompatible=NULL; int definite=0;
    for (Variant *v=*list;v;v=v->next) {
        if (v->factors.present==factors.present && v->factors.known==factors.known &&
            !memcmp(v->factors.values,factors.values,sizeof(factors.values))) same=v;
        if (definite || !disagree(factors,v->factors)) continue;
        for (PPPath *p=v->paths;p;p=p->next) {
            if (pp_guaranteed(p->region,region)) { definite=1; break; }
            if (pp_compatible(p->region,region)) pp_remember(c->guards,&incompatible,p->region);
        }
    }
    if (!same) {
        same=alloc_mem(d,sizeof(*same)); *same=(Variant){.next=*list,.factors=factors}; *list=same;
    }
    pp_remember(c->guards,&same->paths,region);
    return definite ? 2 : pp_coverage(c->guards,incompatible,region);
}
static void file_factors(ResultFiles *c,Output *out,V *args,V *dest,PPRegion *region) {
    Doc *d=c->d;
    V *options[4]={NULL}; const char *keys[]={"PREC","MAG","MAGX","MAGY"};
    for (size_t i=1;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i); Str k=svrf_text(svrf_field(f,"kind"));
        for (int j=0;j<4;j++) if (equals(k,keys[j])) options[j]=f;
    }
    int global=pp_coverage(c->guards,out->globals,region);
    for (int family=0;family<2;family++) {
        Factors factors={0}; V *site=dest;
        for (unsigned i=0;i<(family ? 3u : 1u);i++) {
            V *f=options[family+i]; if (!f) continue;
            if (!factors.present) site=f;
            factors.present|=1u<<i; double x;
            if (c->number(c->ctx,region,(V *)svrf_at(get(f,"arguments"),0),&x) && x>0) {
                factors.known|=1u<<i; factors.values[i]=x;
            }
        }
        if (factors.present && global) result_config_note(d,site,"semantic.check_map.global_override",
            family ? "Per-map magnification cannot override the global results file" :
                     "Per-map precision cannot override the global results file",global==2);
        int level=conflict(d,c,&out->variants[family],factors,region);
        if (level) result_config_note(d,site,family ? "semantic.check_map.magnification_conflict" : "semantic.check_map.precision_conflict",
            family ? "Maps writing to one file must agree on magnification" : "Maps writing to one file must agree on precision",level==2);
    }
}
void result_file_map(ResultFiles *c,V *node,PPRegion *region) {
    V *args=get(node,"arguments"),*rule=(V *)svrf_at(args,0),*dest=NULL,*fmt_site=NULL;
    Output *target=destination(c,args,1,&dest);
    if (!dest) target=&c->implicit;
    Str name=svrf_text(get(rule,"value"));
    if (!name.size || memchr(name.data,'$',name.size) || memchr(name.data,'*',name.size) || memchr(name.data,'?',name.size) ||
        name.data[0]=='/' || (name.size>1 && name.data[0]=='!' && name.data[1]=='/')) name=(Str){0};
    else name=upper(c->d,name);
    Mapping m={.target=target,.format=output_format(args,RF_DEFAULT,&fmt_site),.name=name,.hash=str_hash(name),
               .query=region,.always=3};
    for (Global *g=c->configurations;g;g=g->next)
        if (pp_compatible(g->region,region)) check_world(c,&m,g);
    if (pp_coverage(c->guards,c->declared,region)<2) check_world(c,&m,NULL);
    if (m.possible&1) result_config_note(c->d,fmt_site ? fmt_site : dest ? dest : rule,"semantic.check_map.format_conflict",
        "A results file cannot have different output formats",(m.always&1)!=0);
    if (m.possible&2) result_config_note(c->d,rule,"semantic.check_map.duplicate_mapping",
        "A rule or group cannot be mapped to the same results file twice",(m.always&2)!=0);
    if (m.format==RF_DEFAULT) for (size_t i=1;i<svrf_count(args);i++) {
        V *f=(V *)svrf_at(args,i); Str k=svrf_text(svrf_field(f,"kind"));
        unsigned disallowed=equals(k,"AUTOREF") ? 1u<<RF_OASIS : equals(k,"PSEUDO SNAPREDUCE") ? 1u<<RF_GDS : 0;
        if (disallowed) {
            if (m.modes&disallowed) result_config_note(c->d,f,"semantic.check_map.option_format",
                "This map option is incompatible with the output format",m.modes==disallowed);
        } else if ((m.modes&(1u<<RF_GDS)) && !is_node(f,N_GeometryOption) && !is_node(f,N_StringLiteral)) {
            double x;
            if (c->number(c->ctx,region,f,&x)==SCALAR_KNOWN && x>65535 && x<=4294967295.0 && trunc(x)==x)
                result_config_note(c->d,f,"semantic.directive.invalid_value","Invalid output layer or datatype",m.modes==(1u<<RF_GDS));
        }
    }
    if (c->policies) file_policies(c,args,target,name,m.hash,m.format,region);
    if (c->arrays) file_arrays(c,args,target,m.format,region);
    if (target) {
        if (m.format<RF_UNKNOWN) pp_remember(c->guards,&target->formats[m.format],region);
        Selector *entry=file_selector(c,target,name,m.hash,1);
        if (entry) pp_remember(c->guards,&entry->paths,region);
        if (dest) file_factors(c,target,args,dest,region);
    }
}
