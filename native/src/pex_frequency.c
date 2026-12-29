#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const keys[]={"FREQUENCY",NULL};

int pex_frequency_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"FRACTURE");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int boundary(const Parser *p,size_t i) {
    /* Do not join a dangling qualifier in a bad field to the next row's assignment. */
    if (part(p,i)) {
        size_t end=local_name_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
    }
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || field_definition(p,i)) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    return infix_at(p,i) || (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
                             field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,Str message) {
    /* Claim wrapped fields, not the next definition or operation. */
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *layer_name(Parser *p,size_t i) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
        issue(p,i,lit("Expected a layer name or FREQUENCY"));
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified layer name"));
    if (boundary(p,i)) issue(p,i,lit("Expected FREQUENCY in PEX FRACTURE"));
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

static V *frequency(Parser *p,size_t start) {
    p->i=start+1;
    size_t i=nonl(p,p->i);
    /* GeometryOption groups signed literals when formatting. */
    int grouped=!boundary(p,i) && field_take(p,"(");
    i=nonl(p,p->i);
    int negative=at(p,i,"-");
    size_t j=negative || at(p,i,"+") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || boundary(p,j))
        issue(p,i,lit("Expected a frequency in hertz"));
    p->i=j+1;
    Str digits=raw(p,j);
    V *number=numv(p->d,negative ? join(p->d,lit("-"),digits) : digits);
    V *values=list(p->d);
    add(p->d,values,measure_item(p,N_NumberLiteral,"value",number,i));
    if (grouped && !field_take(p,")"))
        issue(p,nonl(p,p->i),lit("Expected ')' after frequency"));
    return measure_option(p,"FREQUENCY",values,start);
}

void parse_pex_frequency(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (!measure_key(p,i,keys) || infix_at(p,i)) {
        add(p->d,args,layer_name(p,i));
        i=nonl(p,p->i);
    }
    add(p->d,args,frequency(p,i));
    i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static Str layer_text(const V *layer) {
    return svrf_text(svrf_field(layer,is_node(layer,N_StringLiteral) ? "value" : "name"));
}

void validate_pex_frequency(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    for (size_t i=0;i+1<count;i++) {
        const V *layer=svrf_at(args,i);
        if (!layer_text(layer).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty fracture layer name"),
                       SVRF_ERROR,svrf_value_span(layer));
    }
    const V *option=svrf_at(args,count-1);
    V *value=(V *)svrf_at(svrf_field(option,"arguments"),0);
    double hertz;
    if (!known_scalar(d,value,&hertz) || hertz<=0)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a positive frequency in hertz"),
                   SVRF_ERROR,svrf_value_span(value));
}

typedef struct Layer {
    struct Layer *next;
    Str name;
    PPPath *owners;
} Layer;

typedef struct {
    PPIndex *guards;
    PPPath *global;
    Layer **buckets;
    size_t capacity;
} Settings;

static PPPath **layer_owners(Doc *d,Settings *settings,Str name) {
    name=upper(d,name);
    Layer **slot=settings->buckets+str_hash(name)%settings->capacity;
    for (Layer *entry=*slot;entry;entry=entry->next)
        if (equal(entry->name,name)) return &entry->owners;
    Layer *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Layer){.next=*slot,.name=name};
    *slot=entry;
    return &entry->owners;
}

static void record(Doc *d,Settings *settings,PPPath **owners,PPRegion *region,V *site) {
    int level=pp_coverage(settings->guards,*owners,region);
    if (level) result_config_note(d,site,"semantic.pex.duplicate_frequency","Repeated PEX FRACTURE frequency",level==2);
    pp_remember(settings->guards,owners,region);
}

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_frequency_head(n)) return;
    Settings *settings=ctx;
    const V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (count==1) record(d,settings,&settings->global,region,n);
    for (size_t i=0;i+1<count;i++) {
        V *layer=(V *)svrf_at(args,i);
        Str name=layer_text(layer);
        if (name.size) record(d,settings,layer_owners(d,settings,name),region,layer);
    }
}

void check_pex_frequency(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards,.capacity=svrf_count(statements)+64};
    settings.buckets=alloc_array(d,settings.capacity,sizeof(*settings.buckets));
    memset(settings.buckets,0,settings.capacity*sizeof(*settings.buckets));
    pp_visit_configuration(d,statements,guards,root,check_setting,&settings);
}
