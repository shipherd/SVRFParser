#include "measurement_fields.h"
#include "typed_directives.h"

#define ITEM(a,i) ((V *)svrf_at(a,i))
#define CODE(s) "semantic.lvs_split_ratio." s

enum { LAYOUT_SIDE=1, SOURCE_SIDE=2, BOTH=3 };
static const char *const sides[]={"LAYOUT","SOURCE",NULL};
static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};

int lvs_split_ratio_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"SPLIT") && equals(svrf_text(svrf_at(words,2)),"GATE") &&
           equals(svrf_text(svrf_at(words,3)),"RATIO");
}

static int side_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,sides);
    size_t end=i;
    return k && name_end(p,i)==i+1 && !manual_at(p,i,&end) ? k : 0;
}

static int postfix(const Parser *p,size_t i) {
    return measure_key(p,i,measures) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

/* A broken namespace qualifier must not absorb the next definition. */
static size_t literal_end(const Parser *p,size_t i) {
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!at(p,sep,":") && !at(p,sep,"::")) return i+1;
        i=nonl(p,sep+1);
        if (!part(p,i)) return sep;
        if (i!=sep+1) {
            Parser view=*p;
            view.i=i;
            if (field_starts_statement(p,i) || next_layer_infix(&view)) return sep;
        }
    }
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && (postfix(p,end) || (has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end)));
    }
    if (!part(p,i)) return 0;
    size_t tail=literal_end(p,i);
    if (at(p,tail,":") || at(p,tail,"::")) return 0;
    if (field_definition(p,i) || postfix(p,tail)) return 1;
    Parser view=*p;
    view.i=i;
    if (side_at(p,i)) return next_field_infix(&view,sides);
    if (next_layer_infix(&view)) {
        if (at(p,tail,"NOT")) {
            size_t op=nonl(p,tail+1);
            if (measure_key(p,op,measures)) return postfix(p,op);
        }
        return 1;
    }
    if (p->t[i].tag!=T_ID || tail!=i+1) return 0;
    if (measure_key(p,i,measures)) {
        size_t j=nonl(p,i+1),end=measure_atom_end(p,j);
        return has(p,end==SIZE_MAX ? j : nonl(p,end),F_COMPARISON_SYMBOLS);
    }
    return field_starts_statement(p,i);
}

static int field_boundary(const Parser *p,size_t i) {
    if (!boundary(p,i)) return 0;
    if (i>=p->limit || (!part(p,i) && !at(p,i,"("))) return 1;
    /* A prefix boolean with two inputs does not own the preceding field. */
    Parser view=*p;
    view.i=i;
    if (at(p,i,"(") || next_field_infix(&view,sides)) {
        size_t op=measure_atom_end(p,i);
        if (op<p->limit && field_starts_statement(p,op)) {
            size_t right=measure_atom_end(p,nonl(p,op+1));
            if (right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
                !field_starts_statement(p,right)) return 0;
        }
    }
    return 1;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *literal_name(Parser *p,size_t i) {
    size_t end=literal_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Expected a qualified name");
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

static int spice_letter(Str s) {
    static const char allowed[]="WLCRAPwlcrap";
    return s.size==1 && memchr(allowed,s.data[0],sizeof(allowed)-1)!=NULL;
}

static V *parameter(Parser *p) {
    size_t opening=nonl(p,p->i);
    if (!at(p,opening,"(") || boundary(p,opening)) return NULL;
    size_t i=nonl(p,opening+1),end=measure_atom_end(p,i);
    size_t next=end<p->limit ? nonl(p,end) : p->limit;
    if (at(p,i,")") || (!at(p,next,")") && boundary(p,i))) issue(p,i,"Expected a SPICE parameter");
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) ||
        at(p,next,"+") || at(p,next,"-") || at(p,next,"*") || at(p,next,"/") ||
        at(p,next,"%") || at(p,next,"^") || at(p,next,"(")) return NULL;
    /* A separated, grouped variable can supply the tolerance itself. */
    if (p->t[opening].a.byte>p->t[p->i-1].b.byte && p->t[i].tag==T_ID &&
        !spice_letter(raw(p,i)) && at(p,next,")")) {
        size_t after=nonl(p,next+1);
        if (side_at(p,after) || boundary(p,after)) return NULL;
    }
    V *name=literal_name(p,i);
    if (!field_take(p,")")) issue(p,nonl(p,p->i),"Expected ')' after SPICE parameter");
    return name;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || side_at(p,i) || field_boundary(p,i);
}

static svrf_visit preserve_spelling(void *ctx,const V *n) {
    if (is_node(n,N_LayerRef)) {
        Span span=svrf_node_span(n);
        Str name=svrf_text(svrf_field(n,"name"));
        field((V *)n,"name",spelled_str(ctx,name,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *tolerance(Parser *p,size_t i) {
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,"Expected a numeric split gate tolerance");
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,"Expected a numeric split gate tolerance");
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,sides,SCALAR,35,MEASURE_NUMERIC,"Split gate ratio","a numeric tolerance");
    p->recovery_stop=previous;
    if (!is_node(value,N_NumberLiteral) && svrf_walk(value,preserve_spelling,p->d)==SVRF_NO_MEMORY)
        longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

void parse_lvs_split_ratio(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    for (int j=0;j<2;j++) {
        size_t i=nonl(p,p->i);
        if (boundary(p,i)) {
            p->window=outer;
            return;
        }
        if (side_at(p,i) || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR))
            issue(p,i,j ? "Expected a property name" : "Expected a component type");
        V *name=literal_name(p,i);
        V *param=j ? parameter(p) : NULL;
        V *item=node(d,j ? N_FilterProperty : N_DeviceSelector,range(p,i,p->i));
        field(item,j ? "property_name" : "component_type",name);
        field(item,j ? "parameter" : "component_subtype",param);
        if (j) array_field(d,item,"constraints");
        add(d,args,item);
    }
    for (;;) {
        size_t i=nonl(p,p->i);
        int side=side_at(p,i);
        if ((side || svrf_count(args)==2) ? field_boundary(p,i) : boundary(p,i)) break;
        if (side) {
            p->i=i+1;
            add(d,args,measure_option(p,sides[side-1],list(d),i));
        } else if (svrf_count(args)==2 || p->t[i].tag==T_NUM) {
            add(d,args,tolerance(p,i));
        } else issue(p,i,"Unexpected field after split gate tolerance");
    }
    p->window=outer;
}

static Str text(V *name) {
    return svrf_text(get(name,is_node(name,N_StringLiteral) ? "value" : "name"));
}

static int invalid(Doc *d,V *site,const char *message) {
    if (d) diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
    return 0;
}

/* Return the selected side mask, or zero for a malformed rule. */
static int selected(Doc *d,V *n) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (count<3 || is_node(ITEM(args,2),N_GeometryOption)) {
        if (d) diagnostic(d,"semantic.directive.argument_shape",
                          lit("Expected a component, property and split gate tolerance"),SVRF_ERROR,svrf_node_span(n));
        return 0;
    }
    V *prop=ITEM(args,1),*param=get(prop,"parameter");
    V *names[]={get(ITEM(args,0),"component_type"),get(prop,"property_name")};
    for (int i=0;i<2;i++) if (!text(names[i]).size) return invalid(d,names[i],"Expected a nonempty name");
    if (param && !spice_letter(text(param))) return invalid(d,param,"Invalid SPICE parameter for a split gate ratio");
    int mask=0;
    for (size_t i=3;i<count;i++) {
        V *arg=ITEM(args,i);
        if (!is_node(arg,N_GeometryOption)) return invalid(d,arg,"Unexpected or repeated split gate ratio field");
        int side=equals(svrf_text(get(arg,"kind")),"LAYOUT") ? LAYOUT_SIDE : SOURCE_SIDE;
        if (side<=mask) return invalid(d,arg,"Unexpected or repeated split gate ratio field");
        mask|=side;
    }
    return mask ? mask : BOTH;
}

void validate_lvs_split_ratio(Doc *d,V *n,int kind) {
    (void)kind;
    selected(d,n);
}

void validate_lvs_split_ratio_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    if (!selected(NULL,n)) return;
    V *value=ITEM(get(n,"arguments"),2);
    visit(ctx,value);
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) ? x<0 : is_node(value,N_NumberLiteral))
        invalid(d,value,"Split gate tolerance must be nonnegative");
}

typedef struct Rule {
    struct Rule *next;
    Str type,key;
    int exact;
    PPPath *owners[BOTH+1];
} Rule;

typedef struct Definition {
    struct Definition *next;
    Str type,folded;
    PPRegion *region;
    V *device;
} Definition;

typedef struct {
    PPIndex *guards;
    PPPath *cases,*geometric[3],*excluded[3];
    Rule **rules;
    Definition **devices;
    size_t count;
} Ratios;

static Str element(Doc *d,V *n) {
    V *type=get(n,"device_type");
    Str name=svrf_text(type ? type : get(n,"device_name"));
    /* DEVICE stores a normalized identifier, but TYPES compares its spelling. */
    Str src=svrf_source(d,svrf_node_span(n));
    size_t i=0;
    while (i<src.size && (unsigned char)src.data[i]>' ') i++;
    while (i<src.size && (unsigned char)src.data[i]<=' ') i++;
    if (name.size<=src.size-i) {
        Str spelling=sub(src,i,i+name.size);
        if (equal(upper(d,spelling),name)) return spelling;
    }
    return name;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Ratios *r=ctx;
    if (is_node(n,N_Device)) {
        Str type=element(d,n);
        if (!type.size) return;
        Str folded=upper(d,type);
        Definition **slot=&r->devices[str_hash(folded)%r->count];
        Definition *def=alloc_mem(d,sizeof(*def));
        *def=(Definition){*slot,type,folded,region,certain ? n : NULL};
        *slot=def;
        return;
    }
    if (!is_node(n,N_Directive)) return;
    V *keys=get(n,"keywords");
    Str first=svrf_text(svrf_at(keys,0));
    if (equals(svrf_text(svrf_at(keys,1)),"SYSTEM") && (equals(first,"LAYOUT") || equals(first,"SOURCE"))) {
        int side=equals(first,"LAYOUT") ? LAYOUT_SIDE : SOURCE_SIDE;
        LayoutFormat format=layout_system_setting(NULL,n);
        int mask=certain && (format==LF_MASK || format==LF_OPENACCESS);
        pp_remember(r->guards,mask ? &r->geometric[side] : &r->excluded[side],region);
    } else if (certain && (trace_case_flags(n)&(1u<<TRACE_TYPES_CASE))) {
        pp_remember(r->guards,&r->cases,region);
    }
}

static int default_property(Str type,Str key) {
    if (equals(type,"MN") || equals(type,"MP") || equals(type,"MD") || equals(type,"ME"))
        return equals(key,"W") || equals(key,"L");
    if (equals(type,"D")) return equals(key,"A") || equals(key,"P");
    return (equals(type,"C") || equals(type,"R")) && equal(type,key);
}

static int nonnumeric(V *value) {
    if (is_node(value,N_StringLiteral)) return 1;
    if (!is_node(value,N_FuncCall)) return 0;
    static const char *const names[]={
        "VECTOR","VSTRING","VNETID","EMPTYSTRING","SPROPERTY","PSPROPERTY",
        "DFM_VEC_VAL","DFM_VECTOR_VAL","DFM_STR_VAL","DFM_STRING_VAL",
        "DFM_VEC_VALUE","DFM_VECTOR_VALUE","DFM_STR_VALUE","DFM_STRING_VALUE",NULL
    };
    Str name=svrf_text(get(value,"name"));
    for (int i=0;names[i];i++) if (equals(name,names[i])) return 1;
    return 0;
}

static int declares(Doc *d,V *n,Str key) {
    V *names=get(n,"properties");
    for (size_t i=0;i<svrf_count(names);i++)
        if (equal(upper(d,svrf_text(svrf_at(names,i))),key)) return 1;
    return 0;
}

static int bad_property(Doc *d,Definition *def,Str key) {
    V *n=def->device;
    if (!n || get(n,"cmacro") || svrf_count(get(n,"text_property_layers"))) return 0;
    V *programs[]={get(n,"property_specification"),get(n,"annotation_program")};
    if (svrf_count(get(n,"annotation_layers")) && (!programs[1] ||
        (!svrf_count(get(programs[1],"properties")) && !svrf_count(get(programs[1],"body"))))) return 0;
    int found=!is_node(programs[0],N_PropertyBlock) && default_property(def->folded,key);
    for (int i=0;i<2;i++) {
        if (!is_node(programs[i],N_PropertyBlock)) continue;
        int declared=declares(d,programs[i],key),computed=0;
        V *body=get(programs[i],"body");
        for (size_t j=0;j<svrf_count(body);j++) {
            V *item=ITEM(body,j);
            if (is_node(item,N_PropertyDeclaration)) declared|=declares(d,item,key);
            else if (!is_node(item,N_LayerAssignment)) computed=1;
            else if (equal(upper(d,svrf_text(get(item,"name"))),key)) {
                computed=1;
                if (nonnumeric(get(item,"expression"))) return 1;
            }
        }
        found|=declared && computed;
    }
    return !found;
}

static PPPath *overlap(PPIndex *guards,PPPath *left,PPPath *right) {
    PPPath *out=NULL;
    for (PPPath *a=left;a;a=a->next) for (PPPath *b=right;b;b=b->next) {
        PPRegion *row=pp_intersect(guards,a->region,b->region);
        if (row) pp_remember(guards,&out,row);
    }
    return out;
}

static void extraction(Doc *d,Ratios *r,V *args,Str type,Str folded,Str key,int side,PPRegion *region) {
    PPIndex *g=r->guards;
    PPPath *geo=r->geometric[side],*excluded=r->excluded[side];
    int level=pp_coverage_excluding(g,geo,excluded,region);
    if (!level) return;
    V *prop=ITEM(args,1),*param=get(prop,"parameter");
    if (param) {
        result_config_note(d,param,CODE("mask_spice"),"Extracted devices cannot use a SPICE parameter",level==2);
        return;
    }
    PPPath *exact=excluded,*any=excluded,*bad=NULL,*other_bad=NULL;
    int different=0;
    for (Definition *def=r->devices[str_hash(folded)%r->count];def;def=def->next) {
        if (!equal(folded,def->folded)) continue;
        int same=!r->cases || equal(type,def->type);
        pp_remember(g,&any,def->region);
        if (same) pp_remember(g,&exact,def->region);
        else different=1;
        if (bad_property(d,def,key)) pp_remember(g,same ? &bad : &other_bad,def->region);
    }
    int missing=pp_coverage_excluding(g,geo,any,region);
    if (different) {
        int hit=pp_coverage_excluding(g,overlap(g,geo,r->cases),exact,region);
        if (hit>missing) missing=hit;
    }
    if (missing) result_config_note(d,ITEM(args,0),CODE("device"),"No matching DEVICE for the split gate ratio",missing==2);
    int invalid_type=pp_coverage_excluding(g,overlap(g,geo,bad),excluded,region);
    if (other_bad) {
        for (PPPath *p=r->cases;p;p=p->next) pp_remember(g,&excluded,p->region);
        int hit=pp_coverage_excluding(g,overlap(g,geo,other_bad),excluded,region);
        if (hit>invalid_type) invalid_type=hit;
    }
    if (invalid_type) result_config_note(d,prop,CODE("property"),
        "Expected a numeric scalar property on every matching DEVICE",invalid_type==2);
}

/* Index overlap with each possible side mask, including the implicit BOTH. */
static int remember(Doc *d,Ratios *r,Str type,Str key,int exact,int mask,PPRegion *region) {
    size_t hash=str_hash(type)*31u+str_hash(key);
    Rule **slot=&r->rules[hash%r->count];
    Rule *rule=*slot;
    while (rule && (rule->exact!=exact || !equal(rule->type,type) || !equal(rule->key,key))) rule=rule->next;
    if (!rule) {
        rule=alloc_mem(d,sizeof(*rule));
        *rule=(Rule){.next=*slot,.type=type,.key=key,.exact=exact};
        *slot=rule;
    }
    int level=pp_coverage_excluding(r->guards,rule->owners[mask],exact ? NULL : r->cases,region);
    for (int i=1;i<=BOTH;i++) if (i&mask) pp_remember(r->guards,&rule->owners[i],region);
    return level;
}

static void check_rule(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_split_ratio_head(n)) return;
    int mask=selected(NULL,n);
    if (!mask) return;
    Ratios *r=ctx;
    V *args=get(n,"arguments"),*prop=ITEM(args,1);
    Str type=text(get(ITEM(args,0),"component_type")),folded=upper(d,type);
    Str key=upper(d,text(get(prop,"property_name")));
    int level=remember(d,r,folded,key,0,mask,region);
    if (r->cases) {
        int hit=remember(d,r,type,key,1,mask,region);
        if (hit>level) level=hit;
    }
    if (level) result_config_note(d,prop,CODE("duplicate"),"Repeated split gate ratio for this property",level==2);
    for (int side=LAYOUT_SIDE;side<=SOURCE_SIDE;side++) if ((side&mask) && r->geometric[side])
        extraction(d,r,args,type,folded,key,side,region);
}

void check_lvs_split_ratio(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Ratios r={.guards=guards,.count=svrf_count(statements)+64};
    r.rules=alloc_array(d,r.count,sizeof(*r.rules));
    r.devices=alloc_array(d,r.count,sizeof(*r.devices));
    memset(r.rules,0,r.count*sizeof(*r.rules));
    memset(r.devices,0,r.count*sizeof(*r.devices));
    pp_visit_configuration(d,statements,guards,root,collect,&r);
    pp_visit_configuration(d,statements,guards,root,check_rule,&r);
}
