#include "measurement_fields.h"
#include "typed_directives.h"

enum { FRACTURE=1, IGNORE_MARKER };
enum { STOP, VIA, VIANAME, NAME };
static const char *const keys[]={"VIA","VIANAME",NULL};

int pex_fracture_2d_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=2 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str second=svrf_text(svrf_at(words,1));
    if (count==2) return equals(second,"FRACTURE_2D") ? FRACTURE : 0;
    return equals(second,"IGNORE") && equals(svrf_text(svrf_at(words,2)),"RESISTANCE") &&
           equals(svrf_text(svrf_at(words,3)),"MARKER") ? IGNORE_MARKER : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i)) return 1;
    if (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i)) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP);
    }
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            p->i=end;
            reject_bracket_field(p,lit("A PEX marker field"));
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

/* Check a dangling qualifier before definition lookahead can join it to a new row. */
static size_t peek(Parser *p,size_t *end) {
    size_t i=nonl(p,p->i),j=i+1;
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR)) {
        while (at(p,j,":") || at(p,j,"::")) {
            if (!part(p,j+1)) issue(p,j,lit("Expected a qualified name"));
            j+=2;
        }
    }
    if (end) *end=j;
    return i;
}

static int selector(Parser *p) {
    size_t i=peek(p,NULL);
    if (boundary(p,i)) return STOP;
    int k=measure_key(p,i,keys);
    return k ? k : NAME;
}

static V *read_name(Parser *p,int selectors,int via_name) {
    size_t end,i=peek(p,&end);
    if (boundary(p,i) || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) ||
        (selectors && measure_key(p,i,keys)))
        issue(p,i,lit(via_name ? "Expected a via name" : "Expected a layer name"));
    p->i=end;
    Doc *d=p->d;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str raw_name=pack(p,i,end,0,0,0);
    if (via_name) return measure_item(p,N_TraceName,"name",strv(d,raw_name),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,raw_name) ? strv(d,name) : spelled_str(d,name,raw_name,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static V *vianame(Parser *p) {
    size_t start=nonl(p,p->i);
    p->i=start+1;
    V *names=list(p->d);
    add(p->d,names,read_name(p,1,1));
    return measure_option(p,"VIANAME",names,start);
}

static void ignore_marker(Parser *p,V *args) {
    Doc *d=p->d;
    int key;
    while ((key=selector(p))==NAME) add(d,args,read_name(p,0,0));
    if (key==STOP) {
        /* With no VIA or VIANAME, the last plain name is the marker. */
        if (svrf_count(args)<2) issue(p,nonl(p,p->i),lit("Expected a resistance selector and a marker layer"));
        return;
    }
    while (key==VIA) {
        size_t start=nonl(p,p->i);
        p->i=start+1;
        V *pair=list(d);
        add(d,pair,read_name(p,1,0));
        add(d,pair,read_name(p,1,0));
        key=selector(p);
        if (key==VIANAME) {
            add(d,pair,vianame(p));
            key=selector(p);
        }
        add(d,args,measure_option(p,"VIA",pair,start));
    }
    while (key==VIANAME) {
        add(d,args,vianame(p));
        key=selector(p);
    }
    add(d,args,read_name(p,1,0));
}

void parse_pex_fracture_2d(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    p->d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    V *args=get(n,"arguments");
    if (kind==FRACTURE) {
        add(p->d,args,read_name(p,0,0));
        add(p->d,args,read_name(p,0,0));
    } else ignore_marker(p,args);
    size_t i=peek(p,NULL);
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static Str text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

static void check_names(Doc *d,const V *args) {
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) check_names(d,svrf_field(arg,"arguments"));
        else if (!text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

void validate_pex_fracture_2d(Doc *d,V *n,int kind) {
    (void)kind;
    /* Scoped layer checks apply to both FRACTURE operands but only the IGNORE marker. */
    check_names(d,svrf_field(n,"arguments"));
}

typedef struct Entry {
    struct Entry *next;
    Str name;
    PPPath *exports,*conductors;
} Entry;

typedef struct {
    PPIndex *guards;
    Entry **buckets;
    size_t capacity;
} Layers;

static Entry *layer_entry(Doc *d,Layers *layers,Str name) {
    name=upper(d,name);
    Entry **slot=layers->buckets+str_hash(name)%layers->capacity;
    for (Entry *e=*slot;e;e=e->next)
        if (equal(e->name,name)) return e;
    Entry *e=alloc_mem(d,sizeof(*e));
    *e=(Entry){.next=*slot,.name=name};
    *slot=e;
    return e;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    Layers *layers=ctx;
    const V *args=get(n,"arguments");
    if (svrf_count(get(n,"keywords"))==3 && lvs_db_head(n)) {
        for (size_t i=0;i<svrf_count(args);i++) {
            Entry *e=layer_entry(d,layers,text(svrf_at(args,i)));
            pp_remember(layers->guards,&e->exports,region);
        }
    } else if (certain && pex_fracture_2d_head(n)==FRACTURE) {
        const V *arg=svrf_at(args,0);
        Str name=text(arg);
        if (!name.size) return;
        Entry *e=layer_entry(d,layers,name);
        if (pp_reachable(e->conductors,region))
            diagnostic(d,"semantic.pex.duplicate_fracture",lit("Repeated fracture conductor"),
                       d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(arg));
        pp_remember(layers->guards,&e->conductors,region);
    }
}

static void check_marker(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || pex_fracture_2d_head(n)!=IGNORE_MARKER) return;
    Layers *layers=ctx;
    const V *args=get(n,"arguments"),*marker=svrf_at(args,svrf_count(args)-1);
    Str name=text(marker);
    if (!name.size) return;
    int level=pp_coverage(layers->guards,layer_entry(d,layers,name)->exports,region);
    if (level<2)
        diagnostic(d,"semantic.pex.marker_layer",lit("Expected a marker exported by LVS DB LAYER"),
                   d->options.strict || (certain && !level) ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(marker));
}

void check_pex_fracture_2d(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Layers layers={.guards=guards,.capacity=svrf_count(statements)+64};
    layers.buckets=alloc_array(d,layers.capacity,sizeof(*layers.buckets));
    memset(layers.buckets,0,layers.capacity*sizeof(*layers.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&layers);
    pp_visit_configuration(d,statements,guards,root,check_marker,&layers);
}
