#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { CORNER_CUSTOM=1, DENSITY_OUTSIDE, FOUNDRY, XACT };
static const char *const xact_keys[]={"DP","TEMPERATURE",NULL};
enum { REFERENCE_KEY=1, VARIATION_KEY, PROFILE_KEY, DELTA_KEY, PERCENT_KEY, FIRST_PARAMETER };
static const char *const keys[]={
    "REFERENCE","VARIATION","PROFILE","DELTA","PERCENT",
    "THICKNESS","WIDTH","DIELECTRIC_CONSTANT","N1","N2","RSH","RHO",NULL
};

int pex_corner_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX")) return 0;
    Str second=svrf_text(svrf_at(words,1)),third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==2 && equals(second,"CORNER")) return FOUNDRY;
    if (svrf_count(words)!=3) return 0;
    if (equals(second,"XACT") && equals(third,"CORNER")) return XACT;
    if (equals(second,"CORNER") && equals(third,"CUSTOM")) return CORNER_CUSTOM;
    if (equals(second,"DENSITY") && equals(third,"OUTSIDE")) return DENSITY_OUTSIDE;
    return 0;
}

static int bare(const Parser *p,size_t i) {
    return name_end(p,i)==i+1 && compact_field_end(p,i,0)==i+1;
}

static int infix_at(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_field_infix(&view,keys);
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && bare(p,i) && !infix_at(p,i) ? k : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i)) return 1;
    if (tag==T_ID && field_starts_statement(p,i) && bare(p,i)) return 1;
    return infix_at(p,i);
}

static void issue(Parser *p,size_t i,Str message) {
    /* Skip malformed continuations but leave even a same-line definition intact. */
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) {
                end=close+1;
                continue;
            }
        }
        if (p->t[end].tag==T_NL) {
            size_t following=nonl(p,end);
            if (!key(p,following)) break;
            end=following;
        }
        end++;
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int name_stop(const Parser *p,size_t i,const char *const stops[]) {
    return stops && measure_key(p,i,stops) && bare(p,i) && !infix_at(p,i);
}

static void names(Parser *p,V *fields,const char *label,size_t limit,const char *const stops[]) {
    size_t count=0;
    while (count<limit) {
        size_t i=nonl(p,p->i);
        if (!part(p,i) || name_stop(p,i,stops) || boundary(p,i)) break;
        size_t end=name_end(p,i),tail=nonl(p,end);
        if (at(p,tail,":") || at(p,tail,"::"))
            issue(p,i,join(p->d,lit("Expected "),lit(label)));
        int quoted=p->t[i].tag==T_STR && end==i+1;
        p->i=i+1;
        if (!quoted) {
            size_t compact=compact_field_end(p,i,0);
            p->i=end>compact ? end : compact;
        }
        V *value=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,p->i));
        Str text=quoted ? spelling(p,i) : pack(p,i,p->i,0,0,0);
        field(value,quoted ? "value" : "name",strv(p->d,text));
        add(p->d,fields,value);
        count++;
    }
    if (!count) issue(p,nonl(p,p->i),join(p->d,lit("Expected "),lit(label)));
}

static V *number_field(Parser *p,const char *label) {
    /* Do not fold consecutive signed fields into an arithmetic expression. */
    size_t start=nonl(p,p->i);
    int grouped=field_take(p,"(");
    size_t i=nonl(p,p->i),j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (j>=p->limit || p->t[j].tag!=T_NUM || boundary(p,j))
        issue(p,i,join(p->d,lit(label),lit(" requires a number")));
    p->i=j+1;
    if (grouped && !field_take(p,")"))
        issue(p,nonl(p,p->i),join(p->d,lit("Expected ')' after "),lit(label)));
    V *value=node(p->d,N_NumberLiteral,range(p,start,p->i));
    field(value,"value",numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),raw(p,j)) : raw(p,j)));
    return value;
}

static V *parameter(Parser *p,size_t start,int k) {
    Doc *d=p->d;
    p->i=start+1;
    V *fields=list(d);
    size_t i=nonl(p,p->i);
    if (key(p,i)==PROFILE_KEY) {
        p->i=i+1;
        V *profile=list(d);
        names(p,profile,"a profile name",1,keys);
        add(d,fields,measure_option(p,"PROFILE",profile,i));
        i=nonl(p,p->i);
    }
    int mode=key(p,i);
    if (mode!=DELTA_KEY && mode!=PERCENT_KEY)
        issue(p,i,join(d,lit("Expected DELTA or PERCENT after "),lit(keys[k-1])));
    p->i=i+1;
    V *values=list(d);
    for (;;) {
        add(d,values,number_field(p,keys[mode-1]));
        size_t j=nonl(p,p->i);
        if (j>=p->limit || (p->t[j].tag!=T_NUM && !at(p,j,"+") && !at(p,j,"-") && !at(p,j,"("))
            || boundary(p,j)) break;
    }
    add(d,fields,measure_option(p,keys[mode-1],values,i));
    return measure_option(p,keys[k-1],fields,start);
}

static void custom(Parser *p,V *args) {
    Doc *d=p->d;
    names(p,args,"a custom corner name",SIZE_MAX,keys);
    size_t i=nonl(p,p->i);
    if (key(p,i)==REFERENCE_KEY) {
        p->i=i+1;
        V *bases=list(d);
        names(p,bases,"a reference corner",SIZE_MAX,keys);
        add(d,args,measure_option(p,"REFERENCE",bases,i));
        i=nonl(p,p->i);
    }
    if (key(p,i)!=VARIATION_KEY) issue(p,i,lit("Expected VARIATION in PEX CORNER CUSTOM"));
    while (key(p,i)==VARIATION_KEY) {
        p->i=i+1;
        V *fields=list(d);
        names(p,fields,"a variation layer",2,keys);
        size_t j=nonl(p,p->i);
        int k=key(p,j);
        if (k<FIRST_PARAMETER) issue(p,j,lit("Expected a variation parameter"));
        while (k>=FIRST_PARAMETER) {
            add(d,fields,parameter(p,j,k));
            j=nonl(p,p->i);
            k=key(p,j);
        }
        add(d,args,measure_option(p,"VARIATION",fields,i));
        i=j;
    }
}

static void xact(Parser *p,V *args) {
    Doc *d=p->d;
    names(p,args,"a process corner name",1,xact_keys);
    size_t i=nonl(p,p->i);
    if (name_stop(p,i,xact_keys) && at(p,i,"DP")) {
        V *values=list(d);
        p->i=i+1;
        names(p,values,"a DP corner name",SIZE_MAX,xact_keys);
        add(d,args,measure_option(p,"DP",values,i));
        i=nonl(p,p->i);
    }
    if (name_stop(p,i,xact_keys) && at(p,i,"TEMPERATURE")) {
        p->i=i+1;
        V *values=pex_corner_temperatures(p);
        add(d,args,measure_option(p,"TEMPERATURE",values,i));
    }
}

void parse_pex_corner(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (i>=p->limit || p->t[i].tag==T_END) return;
    /* Dictionary dispatch has no unit window for a wrapped clause error. */
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (kind==CORNER_CUSTOM) custom(p,args);
    else if (kind==FOUNDRY) names(p,args,"a foundry corner name",SIZE_MAX,NULL);
    else if (kind==XACT) xact(p,args);
    else add(p->d,args,number_field(p,command));
    i=nonl(p,p->i);
    if (at(p,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit(command));
    }
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
    p->window=outer;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static Str name_text(const V *value) {
    return svrf_text(svrf_field(value,is_node(value,N_TraceName) ? "name" : "value"));
}

static void check_name(Doc *d,const V *value) {
    if (!name_text(value).size) invalid(d,value,"Expected a nonempty name");
}

static void check_reference(Doc *d,const V *args,size_t count,const V *option) {
    const V *bases=svrf_field(option,"arguments");
    for (size_t i=0;i<svrf_count(bases);i++) check_name(d,svrf_at(bases,i));
    if (svrf_count(bases)!=count)
        diagnostic(d,"semantic.directive.argument_shape",lit("Expected one reference per custom corner"),
                   SVRF_ERROR,svrf_value_span(option));
    for (size_t i=0;i<count;i++) {
        const V *corner=svrf_at(args,i);
        Str id=name_text(corner);
        for (size_t j=0;id.size && j<svrf_count(bases);j++) {
            if (equal(id,name_text(svrf_at(bases,j)))) {
                invalid(d,corner,"Custom corner conflicts with a reference corner");
                break;
            }
        }
    }
}

static void check_variation(Doc *d,size_t count,const V *fields) {
    for (size_t i=0;i<svrf_count(fields);i++) {
        const V *item=svrf_at(fields,i);
        if (!is_node(item,N_GeometryOption)) {
            check_name(d,item);
            continue;
        }
        const V *parts=svrf_field(item,"arguments");
        if (svrf_count(parts)==2) {
            const V *profile=svrf_at(parts,0);
            check_name(d,svrf_at(svrf_field(profile,"arguments"),0));
            if (!equals(svrf_text(svrf_field(item,"kind")),"DIELECTRIC_CONSTANT"))
                diagnostic(d,"semantic.directive.argument_shape",lit("PROFILE only applies to DIELECTRIC_CONSTANT"),
                           d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(profile));
        }
        const V *adjustment=svrf_at(parts,svrf_count(parts)-1);
        if (svrf_count(svrf_field(adjustment,"arguments"))!=count)
            diagnostic(d,"semantic.directive.argument_shape",lit("Expected one adjustment per custom corner"),
                       SVRF_ERROR,svrf_value_span(adjustment));
    }
}

static void check_foundry(Doc *d,V *args) {
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        Str name=name_text(arg);
        if (!name.size) { check_name(d,arg); continue; }
        char c=name.data[0];
        if (!((c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9')))
            invalid(d,arg,"A process corner must start with a letter or digit");
        else if (!i && !equals(name,"typical"))
            diagnostic(d,"semantic.pex.first_corner",lit("The first calibrated corner must be typical"),
                       SVRF_ERROR,svrf_node_span(arg));
        for (size_t j=0;j<i;j++) if (equal(name,name_text(svrf_at(args,j)))) {
            diagnostic(d,"semantic.pex.duplicate_corner",lit("Repeated process corner name"),
                       SVRF_ERROR,svrf_node_span(arg));
            break;
        }
    }
}

void validate_pex_corner(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        const char *command=kind==CORNER_CUSTOM ? "PEX CORNER CUSTOM" : kind==FOUNDRY ? "PEX CORNER" :
                            kind==XACT ? "PEX XACT CORNER" : "PEX DENSITY OUTSIDE";
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Expected an argument for "),lit(command)),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (kind==FOUNDRY) {
        check_foundry(d,args);
        return;
    }
    if (kind==XACT) {
        check_name(d,svrf_at(args,0));
        const V *dp=svrf_at(args,1);
        if (dp && equals(svrf_text(svrf_field(dp,"kind")),"DP")) {
            const V *names=svrf_field(dp,"arguments");
            for (size_t i=0;i<svrf_count(names);i++) check_name(d,svrf_at(names,i));
            if (svrf_count(names)>3)
                diagnostic(d,"semantic.pex.dp_corner_limit",lit("Only the first three DP corners are used"),
                           d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(svrf_at(names,3)));
        }
        return;
    }
    if (kind==DENSITY_OUTSIDE) {
        V *value=(V *)svrf_at(args,0);
        double x;
        if (!numeric(d,value,&x) || !(x>0 && x<=1) ||
            (x==1 && unit_sides(d,value,NULL,NULL)==SCALAR_ABOVE_ONE))
            invalid(d,value,"Expected a positive density no greater than 1");
        return;
    }
    size_t count=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) {
            check_name(d,arg);
            count++;
        } else if (equals(svrf_text(svrf_field(arg,"kind")),"REFERENCE"))
            check_reference(d,args,count,arg);
        else check_variation(d,count,svrf_field(arg,"arguments"));
    }
}

typedef struct Corner {
    struct Corner *next;
    Str name;
    PPPath *foundry,*custom;
} Corner;
typedef struct { PPIndex *guards; PPPath *declared; Corner *names; } Corners;

static Corner *corner_entry(Doc *d,Corners *table,Str name) {
    for (Corner *c=table->names;c;c=c->next) if (equal(c->name,name)) return c;
    Corner *c=alloc_mem(d,sizeof(*c));
    *c=(Corner){table->names,name,NULL,NULL};
    table->names=c;
    return c;
}

static void collect(Doc *d,V *node,PPRegion *owner,int certain,void *ctx) {
    if (!certain || !is_node(node,N_Directive)) return;
    int kind=pex_corner_head(node);
    if (kind!=FOUNDRY && kind!=CORNER_CUSTOM) return;
    Corners *table=ctx;
    V *args=get(node,"arguments");
    if (kind==FOUNDRY && svrf_count(args)) pp_remember(table->guards,&table->declared,owner);
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) break;
        Str name=name_text(arg);
        if (!name.size) continue;
        Corner *c=corner_entry(d,table,name);
        pp_remember(table->guards,kind==FOUNDRY ? &c->foundry : &c->custom,owner);
    }
}

static void check_use(Doc *d,Corners *table,const V *field,PPRegion *owner,int allow_custom) {
    Str name=name_text(field);
    if (!name.size || pp_coverage(table->guards,table->declared,owner)!=2) return;
    Corner *c=corner_entry(d,table,name);
    PPPath *paths=c->foundry;
    if (allow_custom) for (PPPath *p=c->custom;p;p=p->next)
        pp_remember(table->guards,&paths,p->region);
    int level=pp_coverage(table->guards,paths,owner);
    if (level<2)
        diagnostic(d,"semantic.pex.unknown_corner",lit("Process corner is not defined on all paths"),
                   !level || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(field));
}

static void check_row(Doc *d,V *node,PPRegion *owner,int certain,void *ctx) {
    if (!certain || !is_node(node,N_Directive)) return;
    int kind=pex_corner_head(node);
    if (kind!=XACT && kind!=CORNER_CUSTOM) return;
    Corners *table=ctx;
    V *args=get(node,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (kind==XACT) { check_use(d,table,arg,owner,1); break; }
        if (is_node(arg,N_GeometryOption)) {
            if (equals(svrf_text(svrf_field(arg,"kind")),"REFERENCE")) {
                const V *refs=svrf_field(arg,"arguments");
                for (size_t j=0;j<svrf_count(refs);j++) check_use(d,table,svrf_at(refs,j),owner,0);
            }
            break;
        }
        if (pp_reachable(corner_entry(d,table,name_text(arg))->foundry,owner))
            diagnostic(d,"semantic.pex.corner_conflict",lit("Custom name is already a foundry corner"),
                       SVRF_ERROR,svrf_node_span(arg));
    }
}

void check_pex_corner(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Corners table={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&table);
    if (table.declared) pp_visit_configuration(d,statements,guards,root,check_row,&table);
}
