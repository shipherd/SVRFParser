#include "result_files.h"
#include <math.h>

enum { MAX_RESULTS, MAX_VERTICES, PREFIX_LABEL, APPEND_LABEL, POLICY_N };
#define ITEM(v,i) ((V *)svrf_at(v,i))
static int axis_of(V *f) {
    Str k=svrf_text(svrf_field(f,"kind"));
    if (equals(k,"MAXIMUM RESULTS") || equals(k,"MAXIMUM RESULTS ALL")) return MAX_RESULTS;
    if (equals(k,"MAXIMUM VERTICES") || equals(k,"MAXIMUM VERTICES ALL")) return MAX_VERTICES;
    return equals(k,"PREFIX") ? PREFIX_LABEL : equals(k,"APPEND") ? APPEND_LABEL : -1;
}
static PolicySpec fixed(PolicyValue v) { return (PolicySpec){.value=v}; }
static PolicyValue number(ResultFiles *c,V *v,PPRegion *r,unsigned floor) {
    if (!v) return (PolicyValue){.kind=P_UNKNOWN};
    if (is_node(v,N_GeometryOption)) return (PolicyValue){.kind=P_ALL};
    if (is_node(v,N_NumberLiteral)) {
        Str s=svrf_text(get(v,"value")); size_t i=0; uint64_t n=0; int overflow=0;
        while (s.size>1 && *s.data=='0') { s.data++; s.size--; }
        if (equals(s,"18446744073709551616")) return (PolicyValue){.kind=P_TWO64};
        for (;i<s.size && s.data[i]>='0' && s.data[i]<='9';i++) {
            unsigned digit=(unsigned)(s.data[i]-'0');
            if (n>(UINT64_MAX-digit)/10) overflow=1;
            else n=n*10+digit;
        }
        if (i && i==s.size) return !overflow && n>=floor ? (PolicyValue){.kind=P_COUNT,.count=n} : (PolicyValue){.kind=P_UNKNOWN};
    }
    double x;
    if (c->number(c->ctx,r,v,&x)==SCALAR_KNOWN && x>=floor && x<9007199254740992.0 && trunc(x)==x)
        return (PolicyValue){.kind=P_COUNT,.count=(uint64_t)x};
    return (PolicyValue){.kind=P_UNKNOWN};
}
static Watch *watch(ResultFiles *c,Str key,int create) {
    if (!c->watches) {
        if (!create) return NULL;
        c->watches=alloc_array(c->d,c->slots,sizeof(*c->watches)); memset(c->watches,0,c->slots*sizeof(*c->watches));
    }
    Watch **slot=c->watches+str_hash(key)%c->slots;
    for (Watch *w=*slot;w;w=w->next) if (equal(w->name,key)) return w;
    if (!create) return NULL;
    Watch *w=alloc_mem(c->d,sizeof(*w)); *w=(Watch){.next=*slot,.name=key}; *slot=w; return w;
}
void result_file_watch(ResultFiles *c,V *node,int mapping) {
    V *args=get(node,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=ITEM(args,i); int a=axis_of(f);
        if (a<0) {
            Str kind=svrf_text(svrf_field(f,"kind"));
            if (mapping && (equals(kind,"AREF") || equals(kind,"AUTOREF"))) {
                c->arrays=1; V *name=ITEM(get(f,"arguments"),0);
                if (name) watch(c,upper(c->d,svrf_text(get(name,"value"))),1);
            }
            continue;
        }
        if (mapping) c->policies|=1u<<a;
        if (a>=PREFIX_LABEL) watch(c,upper(c->d,svrf_text(svrf_field(svrf_at(get(f,"arguments"),0),"value"))),1);
    }
}
int result_watches_labels(ResultFiles *c) { return c->watches && ((c->policies&12u) || c->arrays); }
static void bind(ResultFiles *c,Binding **list,PPRegion *region,size_t end,PolicyValue value) {
    Binding *b=alloc_mem(c->d,sizeof(*b)); *b=(Binding){*list,region,end,value}; *list=b;
}
void result_file_variable(Doc *d,V *node,PPRegion *r,int certain,void *state) {
    (void)d; ResultFiles *c=state;
    if (!certain || !is_node(node,N_VariableDef)) return;
    Watch *w=watch(c,svrf_text(get(node,"name")),0); if (!w) return;
    V *values=get(node,"values"),*f=ITEM(values,0); PolicyValue v={.kind=P_UNKNOWN};
    if (!svrf_boolean(get(node,"environment"))) {
        if (svrf_count(values)!=1 || is_node(f,N_NumberLiteral)) v=(PolicyValue){.kind=P_NOT_STRING};
        else if (is_node(f,N_StringLiteral)) v=(PolicyValue){.kind=P_STRING,.text=svrf_text(get(f,"value"))};
    }
    size_t end=svrf_node_span(node).end.byte;
    bind(c,&w->facts,r,end,v); if (end>w->latest) w->latest=end;
}
void result_file_limit(ResultFiles *c,V *node,PPRegion *r,int kind) {
    int a=kind==RC_DRC_MAXIMUM_VERTEX; V *f=result_limit_field(get(node,"arguments"),kind);
    bind(c,&c->defaults[a],r,0,number(c,f,r,a ? 4u : 0u));
}
PolicySpec file_string_spec(ResultFiles *c,V *field) {
    Str text=svrf_text(get(field,"value")); Watch *w=watch(c,upper(c->d,text),0);
    PolicyValue value=memchr(text.data,'$',text.size) ? (PolicyValue){.kind=P_UNKNOWN} : (PolicyValue){.kind=P_STRING,.text=text};
    Binding *facts=w ? w->facts : NULL;
    size_t use=svrf_node_span(field).begin.byte;
    return (PolicySpec){value,facts,!facts ? 0 : use>=w->latest ? SIZE_MAX : use};
}
void file_labels(ResultFiles *c,V *args,PolicySpec labels[2],int unknown) {
    labels[0]=labels[1]=fixed((PolicyValue){.kind=unknown ? P_UNKNOWN : P_MISSING});
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=ITEM(args,i); int a=axis_of(f);
        if (a>=PREFIX_LABEL) labels[a-PREFIX_LABEL]=file_string_spec(c,ITEM(get(f,"arguments"),0));
    }
}
static int equal_value(PolicyValue a,PolicyValue b) {
    return a.kind==b.kind && (a.kind==P_COUNT ? a.count==b.count : a.kind!=P_STRING || equal(a.text,b.text));
}
int file_spec_equal(PolicySpec a,PolicySpec b) {
    return a.facts==b.facts && a.before==b.before && equal_value(a.value,b.value);
}
PolicyValue file_resolve(ResultFiles *c,PolicySpec s,PPRegion *q,PPRegion **pivot) {
    if (!s.facts) return s.value;
    PPPath *live=NULL; PPRegion *undecided=NULL; PolicyValue first={0}; int varied=0;
    for (Binding *b=s.facts;b;b=b->next) if (b->end<=s.before && pp_compatible(b->region,q)) {
        if (!live) first=b->value;
        else varied|=!equal_value(first,b->value);
        pp_remember(c->guards,&live,b->region);
        if (!undecided && !pp_guaranteed(b->region,q)) undecided=b->region;
    }
    if (!live) return s.value;
    if (pp_coverage(c->guards,live,q)<2 && !equal_value(first,s.value)) varied=1;
    if (!varied) return first;
    if (!*pivot) *pivot=undecided;
    return (PolicyValue){.kind=P_UNKNOWN};
}
static int count_diff(PolicyValue a,PolicyValue b,int axis,Format left,Format right) {
    if (a.kind==P_UNKNOWN || b.kind==P_UNKNOWN || equal_value(a,b)) return 0;
    if (a.kind!=P_ALL && b.kind!=P_ALL) return 1;
    Format mode=a.kind==P_ALL ? left : right; PolicyValue n=a.kind==P_ALL ? b : a;
    if (axis==MAX_RESULTS) return n.kind!=P_TWO64;
    if (n.kind==P_TWO64) return 0;
    return mode==RF_GDS ? n.count<8190 : mode==RF_OASIS && n.count<UINT64_C(4294967296);
}
static int label_diff(PolicyValue a,PolicyValue b) {
    return a.kind!=P_UNKNOWN && b.kind!=P_UNKNOWN && a.kind!=P_NOT_STRING && b.kind!=P_NOT_STRING &&
           !equal(a.kind==P_STRING ? a.text : lit(""),b.kind==P_STRING ? b.text : lit(""));
}
static void remember(ResultFiles *c,History **head,PolicySpec s,Format f,PPRegion *r) {
    History *h=*head; while (h && (!file_spec_equal(h->spec,s) || h->format!=f)) h=h->next;
    if (!h) { h=alloc_mem(c->d,sizeof(*h)); *h=(History){*head,s,f,NULL}; *head=h; }
    pp_remember(c->guards,&h->paths,r);
}
typedef struct {
    ResultFiles *c; int axis; PolicySpec spec; Output *out; History *limits; Format format; int type_only;
} PolicyCheck;
static int check_policy_world(void *ctx,PPRegion *q,Global *g,PPRegion **pivot) {
    PolicyCheck *p=ctx;
    ResultFiles *c=p->c; int axis=p->axis; PPPath *wrong=NULL;
    if (p->type_only) return file_resolve(c,p->spec,q,pivot).kind==P_NOT_STRING ? 2 : 0;
    Format def=g ? g->format : RF_DEFAULT;
    if (axis<PREFIX_LABEL) {
        PolicySpec base={{.kind=P_COUNT,.count=axis ? 4096 : 1000},c->defaults[axis],SIZE_MAX};
        for (History *h=p->limits;h;h=h->next) {
            if (file_spec_equal(h->spec,p->spec)) continue;
            PolicyValue a=p->spec.value,b=h->spec.value;
            if (a.kind==P_MISSING || b.kind==P_MISSING) {
                PolicyValue inherited=file_resolve(c,base,q,pivot);
                if (a.kind==P_MISSING) a=inherited; else b=inherited;
            }
            if (count_diff(a,b,axis,file_effective(p->format,def),file_effective(h->format,def)))
                wrong=file_union(c,wrong,h->paths);
        }
    } else {
        int index=axis-PREFIX_LABEL; Output *sources[2]; int shares=file_sources(c,p->out,g,sources);
        PolicySpec base=g ? g->labels[index] : fixed((PolicyValue){.kind=p->out==&c->implicit ? P_UNKNOWN : P_MISSING});
        PolicyValue a=file_resolve(c,p->spec.value.kind==P_MISSING ? base : p->spec,q,pivot);
        if (shares && g && p->spec.value.kind!=P_MISSING && label_diff(a,file_resolve(c,base,q,pivot))) return 2;
        for (int i=0;i<2;i++) if (sources[i]) for (History *h=sources[i]->labels[index];h;h=h->next) {
            if (!file_spec_equal(h->spec,p->spec) && label_diff(a,file_resolve(c,h->spec.value.kind==P_MISSING ? base : h->spec,q,pivot)))
                wrong=file_union(c,wrong,h->paths);
        }
    }
    return file_level_within(c,wrong,q,g);
}
static int prove(ResultFiles *c,PPRegion *q,int worlds,PolicyEval evaluate,void *ctx,unsigned *budget) {
    PPRegion *pivot=NULL; int some=0,all=1;
    Mark scratch=arena_mark(c->d);
    if (worlds) for (Global *g=c->configurations;g;g=g->next) if (pp_compatible(g->region,q)) {
        int a=evaluate(ctx,q,g,&pivot); some|=a!=0; all&=a==2;
    }
    if (!worlds || pp_coverage(c->guards,c->declared,q)<2) {
        int a=evaluate(ctx,q,NULL,&pivot); some|=a!=0; all&=a==2;
    }
    arena_reset(c->d,scratch);
    if (all || !pivot || !*budget) return all ? 2 : some;
    PPRegion arms[2]; pp_split_query(q,pivot,arms); --*budget;
    int a=prove(c,arms,worlds,evaluate,ctx,budget),b=prove(c,arms+1,worlds,evaluate,ctx,budget);
    return a==2 && b==2 ? 2 : (some || a || b);
}
int file_prove(ResultFiles *c,PPRegion *q,int worlds,PolicyEval evaluate,void *ctx) {
    unsigned budget=128;
    return prove(c,q,worlds,evaluate,ctx,&budget);
}
void file_policies(ResultFiles *c,V *args,Output *target,Str name,uint64_t hash,Format fmt,PPRegion *region) {
    static const char *const codes[]={"semantic.check_map.maximum_results","semantic.check_map.maximum_vertices",
                                      "semantic.check_map.prefix_conflict","semantic.check_map.append_conflict"};
    V *opts[POLICY_N]={NULL},*rule=ITEM(args,0); PolicySpec labels[2];
    for (size_t i=1;i<svrf_count(args);i++) { V *f=ITEM(args,i); int a=axis_of(f); if (a>=0) opts[a]=f; }
    if (c->policies&12u) file_labels(c,args,labels,0);
    Selector *selector=(c->policies&3u) ? file_selector(c,NULL,name,hash,1) : NULL;
    for (int a=0;a<POLICY_N;a++) {
        if (!(c->policies&(1u<<a))) continue;
        History **hist; PolicySpec s; Format stored=RF_DEFAULT;
        if (a<PREFIX_LABEL) {
            if (!selector) continue;
            V *values=opts[a] ? get(opts[a],"arguments") : NULL;
            s=fixed(!opts[a] ? (PolicyValue){.kind=P_MISSING} : !svrf_count(values) ? (PolicyValue){.kind=P_ALL} :
                    number(c,ITEM(values,0),region,a ? 4u : 0u));
            hist=&selector->limits[a];
            if (a && (s.value.kind==P_MISSING || s.value.kind==P_ALL)) stored=fmt;
        } else {
            s=labels[a-PREFIX_LABEL];
            if (s.facts) {
                PolicyCheck type={c,a,s,target,NULL,fmt,1};
                int level=file_prove(c,region,0,check_policy_world,&type);
                if (level) result_config_note(c->d,ITEM(get(opts[a],"arguments"),0),"semantic.check_map.label_value",
                    "A map label requires a single string value",level==2);
            }
            if (!target) continue;
            hist=&target->labels[a-PREFIX_LABEL];
        }
        if (a>=PREFIX_LABEL || *hist) {
            PolicyCheck policy={c,a,s,target,*hist,fmt,0};
            int level=file_prove(c,region,1,check_policy_world,&policy);
            if (level) result_config_note(c->d,opts[a] ? opts[a] : rule,codes[a],
                a<PREFIX_LABEL ? "Maps for one rule or group must agree on its maximum count" :
                a==PREFIX_LABEL ? "Maps writing to one file must agree on PREFIX" :
                                  "Maps writing to one file must agree on APPEND",level==2);
        }
        remember(c,hist,s,stored,region);
    }
}
