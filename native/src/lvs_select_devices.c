#include "layer_fields.h"
#include "typed_directives.h"

int lvs_select_devices_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    return (count==4 || (count==5 && equals(svrf_text(svrf_at(words,1)),"RECON"))) &&
        equals(svrf_text(svrf_at(words,0)),"LVS") &&
        equals(svrf_text(svrf_at(words,count-3)),"ERC") &&
        equals(svrf_text(svrf_at(words,count-2)),"SELECT") &&
        equals(svrf_text(svrf_at(words,count-1)),"DEVICE");
}

static int bare(const Parser *p,size_t i) {
    size_t next=nonl(p,i+1);
    return !at(p,next,":") && !at(p,next,"::");
}

static int group_at(const Parser *p,size_t i) {
    return (at(p,i,"MOS") || at(p,i,"RES")) && bare(p,i);
}

static int alias_name(const Parser *p,size_t i) {
    size_t j=nonl(p,i+1);
    if (raw_word_is(raw(p,i),"DEV")) {
        Parser view=*p;
        view.i=j;
        return j>=p->limit || (p->t[j].tag!=T_ID && p->t[j].tag!=T_STR) ||
               field_definition(p,j) || next_layer_infix(&view) ||
               (field_starts_statement(p,j) && !at(p,j,"LAYER"));
    }
    if (!raw_word_is(raw(p,i),"PERIM")) return 0;
    size_t end=measure_atom_end(p,j);
    return end==SIZE_MAX || !has(p,nonl(p,end),F_COMPARISON_SYMBOLS);
}

static int postfix(const Parser *p,size_t op) {
    if (op>=p->limit || p->t[op].tag!=T_ID || field_definition(p,op)) return 0;
    size_t j=nonl(p,op+1);
    if (at(p,j,":") || at(p,j,"::")) return 0;
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
    if (at(p,op,"NET") && j<p->limit && p->t[j].tag==T_STR)
        return layer_field_boundary(p,nonl(p,j+1),1);
    if (at(p,op,"WITH") && measure_key(p,j,width)) j=nonl(p,j+1);
    else if (!has(p,op,F_MEASUREMENT_OPS) && !at(p,op,"AND")) return 0;
    return has(p,j,F_COMPARISON_SYMBOLS);
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

int lvs_selection_boundary(const Parser *p,size_t i,int seed) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}") || field_definition(p,i)) return 1;
    if (!part(p,i)) return 0;
    size_t end=name_end(p,i);
    if (postfix(p,end)) return 1;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) {
        /* A complete prefix operation doesn't need the final selector as input. */
        if (at(p,end,"NOT")) {
            size_t op=nonl(p,end+1);
            if (has(p,op,F_MEASUREMENT_OPS) && bare(p,op) && !field_definition(p,op))
                return postfix(p,op);
        }
        if (!prefix_operation(p,end)) return 1;
    }
    return p->t[i].tag==T_ID && bare(p,i) && !group_at(p,i) &&
           (field_starts_statement(p,i) || (seed && has(p,i,F_INFIX_BP))) && !alias_name(p,i);
}

static void bad_field(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!lvs_selection_boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *selector_name(Parser *p,int model) {
    size_t i=nonl(p,p->i),end=name_end(p,i),next=nonl(p,end);
    if (at(p,next,":") || at(p,next,"::")) bad_field(p,i,"Expected a qualified name");
    if (!part(p,i) || (end==i+1 && p->t[i].tag==T_NUM) ||
        (model && !at(p,next,")") && lvs_selection_boundary(p,i,0)))
        bad_field(p,i,model ? "Expected a component subtype" : "Expected a device selector");
    int quoted=p->t[i].tag==T_STR && end==i+1;
    V *value=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    Str text=quoted ? spelling(p,i) : pack(p,i,end,0,0,0);
    field(value,quoted ? "value" : "name",strv(p->d,text));
    p->i=end;
    return value;
}

void parse_lvs_select_devices(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    for (;;) {
        size_t i=nonl(p,p->i);
        if (lvs_selection_boundary(p,i,0)) return;
        if (group_at(p,i)) {
            p->i=i+1;
            add(d,args,measure_option(p,at(p,i,"MOS") ? "MOS" : "RES",list(d),i));
            continue;
        }
        V *type=selector_name(p,0),*model=NULL;
        if (field_take(p,"(")) {
            model=selector_name(p,1);
            if (!field_take(p,")")) bad_field(p,nonl(p,p->i),"Expected ')' after a component subtype");
        }
        V *selector=node(d,N_DeviceSelector,range(p,i,p->i));
        field(selector,"component_type",type);
        field(selector,"component_subtype",model);
        add(d,args,selector);
    }
}

static Str name_text(const V *name) {
    return svrf_text(svrf_field(name,is_node(name,N_StringLiteral) ? "value" : "name"));
}

void validate_lvs_select_devices(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected at least one device selector"),
                   SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_DeviceSelector)) continue;
        const V *names[]={svrf_field(arg,"component_type"),svrf_field(arg,"component_subtype")};
        for (size_t j=0;j<2;j++) if (names[j] && !name_text(names[j]).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty device name"),
                       SVRF_ERROR,svrf_value_span(names[j]));
    }
}

/* A group contains component types, and a type contains its individual models.
   Record selections separately from selections of a narrower domain. */
typedef struct Domain {
    struct Domain *next;
    Str type,model;
    PPPath *exact,*narrower;
} Domain;

typedef struct {
    PPIndex *guards;
    size_t count;
    Domain **table;
} Selections;

static Domain *domain(Doc *d,Selections *s,Str type,Str model) {
    Domain **slot=s->table+(str_hash(type)^str_hash(model))%s->count;
    for (Domain *entry=*slot;entry;entry=entry->next)
        if (equal(type,entry->type) && equal(model,entry->model)) return entry;
    Domain *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Domain){.next=*slot,.type=type,.model=model};
    *slot=entry;
    return entry;
}

static void check_selector(Doc *d,Selections *s,V *arg,PPRegion *region) {
    Domain *key,*parents[2];
    size_t count=0;
    if (is_node(arg,N_GeometryOption)) {
        key=domain(d,s,lit(""),svrf_text(get(arg,"kind")));
    } else {
        V *subtype=get(arg,"component_subtype");
        Str type=upper(d,name_text(get(arg,"component_type")));
        Str model=subtype ? upper(d,name_text(subtype)) : lit("");
        if (!type.size || (subtype && !model.size)) return;
        key=domain(d,s,type,model);
        if (subtype) parents[count++]=domain(d,s,type,lit(""));
        Str family=lvs_component_family(type);
        if (equals(family,"M") || equals(family,"R"))
            parents[count++]=domain(d,s,lit(""),equals(family,"M") ? lit("MOS") : lit("RES"));
    }
    int level=pp_coverage(s->guards,key->exact,region);
    int overlap=pp_reachable(key->narrower,region);
    for (size_t j=0;j<count;j++) {
        if (pp_reachable(parents[j]->exact,region)) overlap=1;
        pp_remember(s->guards,&parents[j]->narrower,region);
    }
    if (level) result_config_note(d,arg,"semantic.lvs_select_devices.duplicate","Repeated device selector",level==2);
    else if (overlap) result_config_note(d,arg,"semantic.lvs_select_devices.redundant","Overlapping device selections",0);
    pp_remember(s->guards,&key->exact,region);
}

static void visit(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_select_devices_head(n)) return;
    Selections *s=ctx;
    V *args=get(n,"arguments");
    if (!s->table) s->count+=svrf_count(args);
    else for (size_t i=0;i<svrf_count(args);i++) check_selector(d,s,(V *)svrf_at(args,i),region);
}

void check_lvs_select_devices(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Selections s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,visit,&s);
    if (s.count<2) return;
    s.table=alloc_array(d,s.count,sizeof(*s.table));
    memset(s.table,0,s.count*sizeof(*s.table));
    pp_visit_configuration(d,statements,guards,root,visit,&s);
}
