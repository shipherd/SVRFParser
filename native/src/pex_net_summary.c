#include "directive_scalars.h"
#include "layer_fields.h"
#include "typed_directives.h"

static const char *const keys[]={
    "FULL","LOCAL","ALL","DETAIL","SUMMARY","LAYOUT","SOURCE","NETFILE","CELL","SCALE","COLUMNS",
    "BASIC","ADVANCED",NULL
};
enum { K_LAYOUT=6, K_SOURCE, K_NETFILE, K_CELL, K_SCALE, K_COLUMNS };
static const int ranks[]={0,1,1,1,2,2,3,3,3,4,5,6};

int pex_net_summary_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"REPORT") && equals(svrf_text(svrf_at(words,2)),"NETSUMMARY");
}

static int qualifier(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static int boundary(const Parser *p,size_t i,int path) {
    if (i>=p->limit) return 1;
    if (part(p,i)) {
        if (path) {
            size_t end=compact_field_end(p,i,1);
            /* A quoted component can finish a definition beyond the compact path. */
            if (end>i+1) return field_definition(p,i) && !qualifier(p,layer_field_end(p,i));
        } else if (qualifier(p,layer_field_end(p,i))) return 0;
    }
    int k=measure_key(p,i,keys);
    if (k==K_LAYOUT || k==K_SOURCE) {
        /* A qualified first net can begin with the second word of a command. */
        size_t end;
        if (manual_at(p,i,&end) && !qualifier(p,end) && !field_definition(p,end-1)) return 1;
        Parser view=*p;
        view.i=i;
        return next_layer_infix(&view);
    }
    if (scalar_boundary(p,i,1)) return 1;
    /* A complete prefix selection leaves the preceding report field intact. */
    if (part(p,i)) {
        static const char *const selections[]={"NET","WITH",NULL};
        size_t op=measure_atom_end(p,i),end;
        if (measure_key(p,op,selections)) {
            const ExprHead *head=expression_head(p,op,&end);
            if (head && head->kind==H_WIDTH) return has(p,nonl(p,end),F_COMPARISON_SYMBOLS);
            if (head && head->kind==H_NET_NAMES) {
                size_t right=measure_atom_end(p,nonl(p,end));
                return !field_starts_statement(p,op) || right>=p->limit || measure_atom_end(p,right)==SIZE_MAX ||
                       (has(p,right,F_MODIFIER_STARTERS) && !qualifier(p,right+1)) ||
                       field_definition(p,right) || field_starts_statement(p,right);
            }
        }
    }
    return 0;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            end=stop!=SIZE_MAX ? stop : end+1;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *filename(Parser *p,size_t i) {
    int quoted=p->t[i].tag==T_STR;
    if (quoted) {
        if (!closed_quoted_field(raw(p,i))) issue(p,i,"Unterminated filename");
    } else {
        size_t end=compact_field_end(p,i,1);
        if (qualifier(p,end-1)) issue(p,end-1,"Incomplete filename");
        if (end==i+1 && measure_key(p,i,keys)) issue(p,i,"Expected a filename");
    }
    V *value=field_literal(p,NULL,1);
    if (!value) issue(p,i,"Expected a filename");
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
}

static size_t checked_end(Parser *p,size_t i) {
    size_t end=layer_field_end(p,i);
    if (qualifier(p,end)) issue(p,end,"Incomplete qualified name");
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated name");
    return end;
}

static V *literal_name(Parser *p,size_t i) {
    if (!part(p,i)) issue(p,i,"Expected a net or cell name");
    size_t end=checked_end(p,i);
    p->i=end;
    int quoted=end==i+1 && p->t[i].tag==T_STR;
    Str text=quoted ? spelling(p,i) : pack(p,i,end,0,0,0);
    return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",strv(p->d,text),i);
}

static int reserved(const Parser *p,size_t i) {
    /* directive_scalar calls this on the live parser for each operand. */
    if (part(p,i)) checked_end((Parser *)p,i);
    else if (at(p,i,"(") && measure_atom_end(p,i)==SIZE_MAX)
        issue((Parser *)p,i,"Incomplete scale expression");
    if (measure_key(p,i,keys)) issue((Parser *)p,nonl(p,p->i),"SCALE requires a numeric value");
    return scalar_reserved(p,i);
}

static V *option(Parser *p,size_t i,int k) {
    p->i=i+1;
    V *values=list(p->d);
    size_t j=nonl(p,p->i);
    if (k==K_LAYOUT || k==K_SOURCE || k==K_CELL) {
        while (!boundary(p,j,0) && !measure_key(p,j,keys)) {
            add(p->d,values,literal_name(p,j));
            if (k==K_CELL) break;
            j=nonl(p,p->i);
        }
    } else if (k==K_NETFILE) {
        if (!boundary(p,j,1) && !(measure_key(p,j,keys) && compact_field_end(p,j,1)==j+1))
            add(p->d,values,filename(p,j));
    } else if (k==K_SCALE) {
        j=scalar_peek(p);
        if (!boundary(p,j,0) && !measure_key(p,j,keys))
            add(p->d,values,directive_scalar(p,j,"SCALE","a numeric value",reserved));
    } else if (k==K_COLUMNS && !boundary(p,j,0)) {
        int key=measure_key(p,j,keys);
        if (p->t[j].tag!=T_ID || (key && key<=K_COLUMNS) || compact_field_end(p,j,1)!=j+1)
            issue(p,j,"Expected BASIC or ADVANCED");
        p->i=j+1;
        V *choice=node(p->d,N_GeometryOption,range(p,j,p->i));
        field(choice,"kind",strv(p->d,upper(p->d,raw(p,j))));
        field(choice,"arguments",list(p->d));
        add(p->d,values,choice);
    }
    return measure_option(p,keys[k-1],values,i);
}

void parse_pex_net_summary(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    size_t i=nonl(p,p->i);
    if (boundary(p,i,1)) return;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    add(p->d,args,filename(p,i));
    int previous=0;
    while (!boundary(p,i=nonl(p,p->i),0)) {
        int k=measure_key(p,i,keys);
        if (!k || k>K_COLUMNS) issue(p,i,"Unexpected field in PEX REPORT NETSUMMARY");
        if (ranks[k]<=previous) issue(p,i,"Repeated or out-of-order net summary option");
        previous=ranks[k];
        add(p->d,args,option(p,i,k));
    }
    p->window=outer;
}

static Str literal_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

static int missing_env_name(Str path) {
    for (size_t i=0;i<path.size;i++) {
        if (path.data[i]!='$' || (i && path.data[i-1]!='/')) continue;
        if (++i==path.size || path.data[i]=='/') return 1;
        if (path.data[i]!='{') continue;
        size_t start=++i;
        while (i<path.size && path.data[i]!='/' && path.data[i]!='}') i++;
        if (i==start || i==path.size || path.data[i]!='}') return 1;
    }
    return 0;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_node_span(site));
}

static void validate_path(Doc *d,const V *arg) {
    Str path=literal_text(arg);
    if (!path.size || missing_env_name(path))
        invalid(d,arg,"Expected a nonempty filename with valid environment references");
}

void validate_pex_net_summary(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.argument_shape",lit("Expected a net summary filename"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    validate_path(d,svrf_at(args,0));
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i),*values=svrf_field(opt,"arguments"),*value=svrf_at(values,0);
        Str key=svrf_text(svrf_field(opt,"kind"));
        if (equals(key,"COLUMNS")) {
            Str mode=svrf_text(svrf_field(value,"kind"));
            if (!equals(mode,"BASIC") && !equals(mode,"ADVANCED"))
                invalid(d,value ? value : opt,"COLUMNS expects BASIC or ADVANCED");
        } else if (!value) {
            if (equals(key,"LAYOUT") || equals(key,"SOURCE") || equals(key,"NETFILE") ||
                equals(key,"CELL") || equals(key,"SCALE"))
                diagnostic(d,"semantic.directive.argument_shape",join(d,lit("Missing argument after "),key),
                           SVRF_ERROR,svrf_node_span(opt));
        } else if (equals(key,"NETFILE")) validate_path(d,value);
        else if (!equals(key,"SCALE")) {
            for (size_t j=0;j<svrf_count(values);j++) {
                const V *arg=svrf_at(values,j);
                Str name=literal_text(arg);
                if (!name.size || memchr(name.data,'*',name.size) || memchr(name.data,'?',name.size))
                    invalid(d,arg,"Expected a nonempty name without wildcards");
            }
        }
    }
}

void validate_pex_net_summary_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    const V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        if (!equals(svrf_text(svrf_field(opt,"kind")),"SCALE")) continue;
        V *value=(V *)svrf_at(svrf_field(opt,"arguments"),0);
        if (!value) return;
        visit(ctx,value);
        double x;
        checked_finite_scalar(d,value,&x,lookup,ctx);
    }
}

typedef struct { PPIndex *guards; PPProviders wild; } Config;

static void collect_primary(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!is_node(n,N_Directive) || result_control(n)!=RC_LAYOUT_PRIMARY) return;
    const V *arg=svrf_at(get(n,"arguments"),0);
    if (!is_node(arg,N_StringLiteral) && !is_node(arg,N_TraceName)) return;
    Str name=literal_text(arg);
    Config *c=ctx;
    if (name.size && memchr(name.data,'*',name.size))
        pp_remember(c->guards,certain ? &c->wild.certain : &c->wild.possible,region);
}

static void check_default(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pex_net_summary_head(n)) return;
    const V *args=get(n,"arguments");
    if (!svrf_count(args)) return;
    for (size_t i=1;i<svrf_count(args);i++)
        if (equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),"CELL")) return;
    Config *c=ctx;
    int level=pp_coverage(c->guards,c->wild.certain,region);
    if (level || pp_reachable(c->wild.possible,region))
        result_config_note(d,n,"semantic.pex.netsummary_primary","Cannot default CELL to a wildcard LAYOUT PRIMARY",
                           certain && level==2);
}

void check_pex_net_summary(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Config config={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect_primary,&config);
    if (config.wild.certain || config.wild.possible)
        pp_visit_configuration(d,statements,guards,root,check_default,&config);
}
