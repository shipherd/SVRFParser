#include "measurement_fields.h"
#include "typed_directives.h"

#define CODE(s) "semantic.lvs_unused_filters." s
#define ITEM(a,i) ((V *)svrf_at((a),(i)))

enum { CONFIGURE_FILTER=1, APPLY_FILTER };
enum { FILTER_NAME, LIST_NAME, COMPONENT, SUBTYPE };
static const char *const keys[]={"LAYOUT","SOURCE","DEVICES","PROPERTY","CELL","LIST",NULL};
enum { LAYOUT_KEY=1, SOURCE_KEY, DEVICES_KEY, PROPERTY_KEY, CELL_KEY, LIST_KEY };

/* Same vocabulary as LVS FILTER UNUSED OPTION, but only one flag per row. */
static const char *const flags[]={
    "AB","AC","AD","AE","AF","AG","AH","AI","AJ","AK","B","C","D","E","EG",
    "F","FF","FG","FY","G","GF","GG","GY","H","I","IH","INV","J","K","KF",
    "L","M","MG","N","NP","O","P","Q","RB","RC","RD","RE","RF","RG","S",
    "T","U","V","YB","YC","ZB","ZC","ZD","ZE",NULL
};

static int word(const V *words,size_t i,const char *s) {
    return equals(svrf_text(svrf_at(words,i)),s);
}

int lvs_unused_filters_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=4 || !word(words,0,"LVS") ||
        !word(words,2,"UNUSED") || !word(words,3,"FILTER")) return 0;
    return word(words,1,"CONFIGURE") ? CONFIGURE_FILTER : word(words,1,"APPLY") ? APPLY_FILTER : 0;
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int prefix_operation(const Parser *p,size_t i) {
    if (!field_starts_statement(p,i)) return 0;
    size_t right=measure_atom_end(p,nonl(p,i+1));
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static size_t local_end(const Parser *p,size_t i) {
    /* Do not let a trailing namespace separator claim a new definition. */
    for (;;) {
        size_t sep=nonl(p,i+1);
        if (!qualifier(p,sep)) return i+1;
        i=nonl(p,sep+1);
        if (!part(p,i) || (p->t[sep].b.byte!=p->t[i].a.byte &&
            (field_definition(p,i) || field_starts_statement(p,i) || infix_at(p,i)))) return sep;
    }
}

static int postfix_measure(const Parser *p,size_t i) {
    return (at(p,i,"AREA") || at(p,i,"LENGTH") || at(p,i,"PERIMETER")) &&
           !qualifier(p,i+1) && !field_definition(p,i) && has(p,nonl(p,i+1),F_COMPARISON_SYMBOLS);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && (postfix_measure(p,end) ||
               (has(p,end,F_INFIX_BP) && !qualifier(p,end+1) && !field_definition(p,end) && !prefix_operation(p,end)));
    }
    if (!part(p,i)) return 0;
    size_t end=local_end(p,i);
    if (qualifier(p,end)) return 0;
    if (field_definition(p,i) || postfix_measure(p,end) || (infix_at(p,i) && !prefix_operation(p,end))) return 1;
    if (p->t[i].tag!=T_ID || end!=i+1 || compact_field_end(p,i,0)!=end) return 0;
    if (at(p,i,"LAYOUT") || at(p,i,"SOURCE")) return manual_at(p,i,&end)!=NULL;
    return field_starts_statement(p,i);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,part(p,end) ? local_end(p,end) : end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int key_at(const Parser *p,size_t i,const char *const choices[]) {
    int key=measure_key(p,i,choices);
    return key && !qualifier(p,nonl(p,i+1)) && compact_field_end(p,i,0)==i+1 && !boundary(p,i) ? key : 0;
}

static V *literal_name(Parser *p,int role) {
    static const char *const errors[]={
        "Expected an unused filter name","Expected an LVS cell list name",
        "Expected a device component type","Expected a component subtype"
    };
    size_t i=nonl(p,p->i);
    if (!part(p,i)) issue(p,i,lit(errors[role]));
    /* A closing parenthesis disambiguates a wrapped keyword-shaped subtype. */
    size_t end=role==SUBTYPE ? name_end(p,i) : i;
    int enclosed=role==SUBTYPE && at(p,nonl(p,end),")");
    if (!enclosed) end=local_end(p,i);
    if (qualifier(p,end)) issue(p,end,lit("Expected a qualified name"));
    int key=role==COMPONENT ? key_at(p,i,keys) : 0;
    if ((!enclosed && boundary(p,i)) || (role!=LIST_NAME && p->t[i].tag==T_NUM && end==i+1) ||
        (key && key<=PROPERTY_KEY)) issue(p,i,lit(errors[role]));
    for (size_t j=i;j<end;j++)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,lit("Unterminated name"));
    if ((role==FILTER_NAME || role==LIST_NAME) && p->t[i].tag!=T_STR) {
        size_t compact=compact_field_end(p,i,0);
        if (compact>end) {
            if (qualifier(p,compact-1)) issue(p,compact-1,lit("Expected a qualified name"));
            end=compact;
        }
    }
    p->i=end;
    if (end==i+1 && p->t[i].tag==T_STR)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

static V *devices(Parser *p,size_t start) {
    p->i=start+1;
    size_t i=nonl(p,p->i);
    V *type=literal_name(p,COMPONENT),*model=NULL;
    size_t opening=nonl(p,p->i);
    if (at(p,opening,"(") && !boundary(p,opening)) {
        p->i=opening+1;
        model=literal_name(p,SUBTYPE);
        if (!field_take(p,")")) issue(p,nonl(p,p->i),lit("Expected ')' after a component subtype"));
    }
    V *selector=node(p->d,N_DeviceSelector,range(p,i,p->i)),*fields=list(p->d);
    field(selector,"component_type",type);
    field(selector,"component_subtype",model);
    add(p->d,fields,selector);
    return measure_option(p,"DEVICES",fields,start);
}

void parse_lvs_unused_filters(Parser *p,V *n,int kind,const char *command) {
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int key=key_at(p,i,keys);
    if (kind==APPLY_FILTER ? key==CELL_KEY : key && key<=PROPERTY_KEY)
        issue(p,i,lit("Expected an unused filter name"));
    add(d,args,literal_name(p,FILTER_NAME));
    i=nonl(p,p->i);
    if (kind==APPLY_FILTER) {
        if (key_at(p,i,keys)!=CELL_KEY) issue(p,i,lit("Expected CELL LIST after the filter name"));
        size_t j=nonl(p,i+1);
        if (key_at(p,j,keys)!=LIST_KEY) issue(p,j,lit("Expected LIST after CELL"));
        p->i=j+1;
        V *fields=list(d);
        add(d,fields,literal_name(p,LIST_NAME));
        add(d,args,measure_option(p,"CELL LIST",fields,i));
    } else {
        int flag=key_at(p,i,flags);
        if (flag) {
            p->i=i+1;
            add(d,args,measure_option(p,flags[flag-1],list(d),i));
            i=nonl(p,p->i);
        }
        for (int side=LAYOUT_KEY;side<=SOURCE_KEY;side++) {
            if (key_at(p,i,keys)!=side) continue;
            p->i=i+1;
            add(d,args,measure_option(p,keys[side-1],list(d),i));
            i=nonl(p,p->i);
        }
        while (key_at(p,i,keys)==DEVICES_KEY) {
            add(d,args,devices(p,i));
            i=nonl(p,p->i);
        }
    }
    i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,join(d,lit("Unexpected field in "),lit(command)));
}

static Str name_of(const V *site) {
    return svrf_text(svrf_field(site,is_node(site,N_StringLiteral) ? "value" : "name"));
}

static void check_name(Doc *d,V *site,const char *message) {
    if (!name_of(site).size)
        diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_lvs_unused_filters(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    check_name(d,ITEM(args,0),"Expected a nonempty unused filter name");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *option=ITEM(args,i);
        if (kind==APPLY_FILTER)
            check_name(d,ITEM(get(option,"arguments"),0),"Expected a nonempty LVS cell list name");
        else if (equals(svrf_text(get(option,"kind")),"DEVICES"))
            validate_lvs_select_devices(d,option,0);
    }
}

typedef struct Entry {
    struct Entry *next;
    Str name;
    PPProviders filters,applied;
} Entry;

typedef struct {
    PPIndex *guards;
    VirtualConfiguration *lists;
    size_t slots;
    Entry **table;
} Configuration;

static Entry *entry(Doc *d,Configuration *c,Str name) {
    Str key=upper(d,name);
    Entry **slot=c->table+str_hash(key)%c->slots;
    for (Entry *e=*slot;e;e=e->next)
        if (equal(e->name,key)) return e;
    Entry *e=alloc_mem(d,sizeof(*e));
    *e=(Entry){.next=*slot,.name=key};
    *slot=e;
    return e;
}

static void remember(Configuration *c,PPProviders *paths,PPRegion *region,int certain) {
    pp_remember(c->guards,&paths->possible,region);
    if (certain) pp_remember(c->guards,&paths->certain,region);
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    V *words=get(n,"keywords");
    if (!word(words,0,"LVS")) return;
    Configuration *c=ctx;
    if (svrf_count(words)==3 && word(words,1,"CELL") && word(words,2,"LIST")) {
        if (!c->lists) c->lists=virtual_config_new(d,c->guards,c->slots,0);
        virtual_config_collect(c->lists,n,RC_LVS_CELL_LIST,region,certain);
    } else if (lvs_unused_filters_head(n)==CONFIGURE_FILTER) {
        Str name=name_of(svrf_at(get(n,"arguments"),0));
        if (name.size) remember(c,&entry(d,c,name)->filters,region,certain);
    }
}

static void require(Doc *d,Configuration *c,V *site,const PPProviders *paths,PPRegion *region,
                    int certain,const char *code,const char *message) {
    if (!paths || pp_coverage(c->guards,paths->certain,region)!=2)
        result_config_note(d,site,code,message,certain && (!paths || !pp_reachable(paths->possible,region)));
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || lvs_unused_filters_head(n)!=APPLY_FILTER) return;
    Configuration *c=ctx;
    V *args=get(n,"arguments"),*filter=ITEM(args,0),*target=ITEM(get(ITEM(args,1),"arguments"),0);
    Str name=name_of(filter),cells=name_of(target);
    if (name.size)
        require(d,c,filter,&entry(d,c,name)->filters,region,certain,
                CODE("filter"),"No matching LVS CONFIGURE UNUSED FILTER");
    if (!cells.size) return;
    require(d,c,target,lvs_list_paths(c->lists,cells),region,certain,CODE("cell_list"),"No matching LVS CELL LIST");
    /* Only applications are exclusive, keyed by the list, not the filter. */
    PPProviders *prior=&entry(d,c,cells)->applied;
    if (pp_reachable(prior->possible,region))
        result_config_note(d,target,CODE("duplicate"),"Repeated unused filter application to this LVS cell list",
                           certain && pp_coverage(c->guards,prior->certain,region)==2);
    remember(c,prior,region,certain);
}

void check_lvs_unused_filters(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.guards=guards,.slots=svrf_count(statements)};
    if (!c.slots) return;
    c.table=alloc_array(d,c.slots,sizeof(*c.table));
    memset(c.table,0,c.slots*sizeof(*c.table));
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    pp_visit_configuration(d,statements,guards,root,check,&c);
}
