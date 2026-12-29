#include "typed_directives.h"
#include "directive_scalars.h"

enum { GDSII_KEY=1, GDS_KEY, GDS2_KEY, OASIS_KEY, PREC_KEY, EMPTY_KEY };
static const char *const keys[]={"GDSII","GDS","GDS2","OASIS","PREC","EMPTY",NULL};
static const char *const labels[]={"magnification","angle","reflection","x coordinate","y coordinate"};

int layout_place_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LAYOUT") &&
           equals(svrf_text(svrf_at(words,1)),"PLACE") && equals(svrf_text(svrf_at(words,2)),"CELL");
}

static int key(const Parser *v,size_t i) {
    int k=measure_key(v,i,keys);
    return k && compact_field_end(v,i,1)==i+1 ? k : 0;
}

static Str expected(Parser *p,const char *label) {
    Str msg=join(p->d,lit("Expected "),lit(label));
    return join(p->d,msg,lit(" in LAYOUT PLACE CELL"));
}

static int boundary(const Parser *p,size_t i,int path,int required) {
    /* A command word can be the first component of a compact name. */
    if (i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
        !field_definition(p,i) && compact_field_end(p,i,path)>i+1) return 0;
    return scalar_boundary(p,i,required);
}

static V *place_name(Parser *p,const char *label,int path) {
    Parser v;
    size_t i=field_peek(p,&v);
    /* A braced environment variable may cross the initial statement window. */
    if (p->limit==p->window.end) v.limit=p->window.ceiling;
    int symbol=at(&v,i,"$") || (path ? at(&v,i,"/") || at(&v,i,".") || at(&v,i,"~") ||
        at(&v,i,"\\") || at(&v,i,"%") || at(&v,i,"-") || at(&v,i,"+") : at(&v,i,"*"));
    if ((!part(&v,i) && !symbol) || field_definition(&v,i) || key(&v,i) || boundary(&v,i,path,1))
        scalar_issue(p,i,expected(p,label));
    int quoted=v.t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(&v,i,path);
    claim_token(p,&v,end-1);
    p->i=end;
    Span span=range(&v,i,end);
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,span);
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(&v,i) : svrf_source(p->d,span)));
    return name;
}

static V *place_value(Parser *p,const char *label,int literal) {
    size_t i=scalar_peek(p);
    /* Parse a single signed field, never a difference between coordinates. */
    size_t j=i;
    if (at(p,i,"-") || at(p,i,"+")) {
        p->i=i+1;
        j=scalar_peek(p);
    }
    if (scalar_boundary(p,j,1)) {
        /* Partial commands and bare measurement names can be variables. */
        size_t stop;
        if (j!=p->i || j>=p->limit || p->t[j].tag!=T_ID || field_definition(p,j) ||
            !field_starts_statement(p,j) || next_layer_infix(p) ||
            (manual_at(p,j,&stop) && !has(p,j,F_MEASUREMENT_OPS)))
            scalar_issue(p,j,join(p->d,lit("LAYOUT PLACE CELL requires "),lit(label)));
        if (literal || i!=j) measure_issue(p,expected(p,label),i);
    }
    V *value;
    size_t end=j+1;
    if (j<p->limit && p->t[j].tag==T_NUM) {
        Str digits=raw(p,j);
        value=node(p->d,N_NumberLiteral,range(p,i,end));
        field(value,"value",numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),digits) : digits));
    } else if (!literal && i==j && i<p->limit && p->t[i].tag==T_ID && !key(p,i)) {
        end=name_end(p,i);
        Span span=range(p,i,end);
        Str id=pack(p,i,end,0,1,1);
        value=node(p->d,N_LayerRef,span);
        field(value,"name",end==i+1 ? strv(p->d,id) : spelled_str(p->d,id,pack(p,i,end,0,0,0),span,0));
    } else {
        scalar_issue(p,i,expected(p,label));
        return NULL;
    }
    p->window.claimed=p->i=end;
    return value;
}

static int option(Parser *p,V *args,int first,int last) {
    Parser v;
    size_t i=field_peek(p,&v);
    int k=key(&v,i);
    if (k<first || k>last) return 0;
    claim_token(p,&v,i);
    p->i=i+1;
    V *values=list(p->d);
    if (k==PREC_KEY) {
        int grouped=field_take(p,"(");
        add(p->d,values,place_value(p,"precision",1));
        if (grouped && !field_take(p,")"))
            scalar_issue(p,nonl(p,p->i),lit("Expected ')' after placement precision"));
    }
    add(p->d,args,measure_option(p,keys[k-1],values,i));
    return 1;
}

void parse_layout_place(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    /* Dictionary dispatch bypasses simple_unit. Claim each consumed field so
       recovery includes wrapped records but not the next statement. */
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    add(p->d,args,place_name(p,"a filename",1));
    option(p,args,GDSII_KEY,OASIS_KEY);
    option(p,args,PREC_KEY,PREC_KEY);
    add(p->d,args,place_name(p,"a top cell",0));
    int empty=option(p,args,EMPTY_KEY,EMPTY_KEY);
    size_t i;
    if (!empty) {
        do {
            add(p->d,args,place_name(p,"a placed cell",0));
            for (int j=0;j<5;j++) add(p->d,args,place_value(p,labels[j],j==2));
        } while (!boundary(p,nonl(p,p->i),0,0));
    } else if (!boundary(p,i=nonl(p,p->i),0,0)) {
        scalar_issue(p,i,lit("Unexpected field after LAYOUT PLACE CELL"));
    }
    p->window=outer;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void check_name(Doc *d,const V *name) {
    if (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)
        invalid(d,name,"Expected a nonempty placement name");
}

static void check_magnification(Doc *d,V *mag,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,mag,&x,lookup,ctx) && x<=0)
        invalid(d,mag,"Expected a positive placement magnification");
}

void validate_layout_place_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    const V *args=svrf_field(n,"arguments");
    size_t top=1;
    while (is_node(svrf_at(args,top),N_GeometryOption)) top++;
    for (size_t i=top+2;i<svrf_count(args);i+=6) {
        V *mag=(V *)svrf_at(args,i);
        if (is_node(mag,N_LayerRef)) check_magnification(d,mag,lookup,ctx);
    }
}

void validate_layout_place(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    size_t i=1;
    double x;
    check_name(d,svrf_at(args,0));
    while (is_node(svrf_at(args,i),N_GeometryOption)) {
        const V *opt=svrf_at(args,i++);
        if (equals(svrf_text(svrf_field(opt,"kind")),"PREC")) {
            V *prec=(V *)svrf_at(svrf_field(opt,"arguments"),0);
            if (checked_scalar(d,prec,&x,NULL,NULL) && x<=0)
                invalid(d,prec,"Expected a positive placement precision");
        }
    }
    check_name(d,svrf_at(args,i++));
    for (;i+5<svrf_count(args);i+=6) {
        V *mag=(V *)svrf_at(args,i+1),*reflection=(V *)svrf_at(args,i+3);
        check_name(d,svrf_at(args,i));
        if (is_node(mag,N_NumberLiteral)) check_magnification(d,mag,NULL,NULL);
        /* A real literal can round to 0 or 1 without being an integer token. */
        Str flag=svrf_text(svrf_field(reflection,"value"));
        int negative=flag.size && flag.data[0]=='-';
        Str digits=layer_digits(negative ? sub(flag,1,flag.size) : flag);
        if (!equals(digits,"0") && (negative || !equals(digits,"1")))
            invalid(d,reflection,"Placement reflection must be the integer 0 or 1");
    }
}

typedef struct PlacementFile {
    struct PlacementFile *next;
    Str name;
    PPPath *owners;
} PlacementFile;

typedef struct {
    PPIndex *guards;
    PPPath *enabled;
    PlacementFile **buckets;
    size_t capacity;
} Placements;

static Str filename(const V *site) {
    return svrf_text(svrf_field(site,is_node(site,N_StringLiteral) ? "value" : "name"));
}

static PlacementFile **file_slot(Placements *files,Str name) {
    PlacementFile **slot=files->buckets+str_hash(name)%files->capacity;
    while (*slot && !equal((*slot)->name,name)) slot=&(*slot)->next;
    return slot;
}

static int database_precision(const V *n) {
    const V *words=svrf_field(n,"keywords"),*args=svrf_field(n,"arguments");
    if (svrf_count(words)+svrf_count(args)!=5 || !equals(svrf_text(svrf_at(words,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(words,1)),"USE") || !equals(svrf_text(svrf_at(words,2)),"DATABASE") ||
        !equals(svrf_text(svrf_at(words,3)),"PRECISION")) return 0;
    /* Closed directives can retain the mode in the keyword list. */
    const V *mode=svrf_count(args) ? svrf_at(args,0) : svrf_at(words,4);
    return svrf_typeof(mode)==SVRF_STRING && !((const Atom *)mode)->quoted && equals(svrf_text(mode),"YES");
}

static void collect_placement(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    Placements *files=ctx;
    if (database_precision(n)) pp_remember(files->guards,&files->enabled,region);
    if (!layout_place_head(n)) return;
    V *site=(V *)svrf_at(get(n,"arguments"),0);
    Str path=filename(site);
    if (!path.size) return;
    PlacementFile **slot=file_slot(files,path);
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(PlacementFile){.name=path};
    }
    int level=pp_coverage(files->guards,(*slot)->owners,region);
    if (level) result_config_note(d,site,"semantic.layout_place.duplicate_filename",
                                  "Repeated placement output filename",level==2);
    pp_remember(files->guards,&(*slot)->owners,region);
}

static void check_first_input(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || result_control(n)!=RC_LAYOUT_PATH) return;
    V *first=(V *)svrf_at(get(n,"arguments"),0);
    if (!is_node(first,N_LayoutInputFile)) return;
    Placements *files=ctx;
    V *site=get(first,"path");
    PlacementFile *file=*file_slot(files,filename(site));
    if (!file) return;
    for (PPPath *p=files->enabled;p;p=p->next) {
        if (!pp_compatible(p->region,region) ||
            !pp_coverage_within(files->guards,file->owners,region,p->region)) continue;
        int definite=pp_coverage(files->guards,files->enabled,region)==2 &&
                     pp_coverage(files->guards,file->owners,region)==2;
        result_config_note(d,site,"semantic.layout_place.database_precision",
                           "The first layout input cannot be a placement output when using database precision",definite);
        break;
    }
}

void check_layout_place(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Placements files={.guards=guards,.capacity=svrf_count(statements)+64};
    files.buckets=alloc_array(d,files.capacity,sizeof(*files.buckets));
    memset(files.buckets,0,files.capacity*sizeof(*files.buckets));
    pp_visit_configuration(d,statements,guards,root,collect_placement,&files);
    if (files.enabled) pp_visit_configuration(d,statements,guards,root,check_first_input,&files);
}
