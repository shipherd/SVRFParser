#include "measurement_fields.h"
#include "typed_directives.h"

int erc_tvf_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"ERC") &&
           equals(svrf_text(svrf_at(words,1)),"TVF");
}

/* As in DFM YS AUTOSTART, a detached ::proc starts a Tcl name. */
static int absolute_name(const Parser *p,size_t i) {
    return i && at(p,i,"::") && (p->t[i-1].tag==T_NL || p->t[i-1].b.byte!=p->t[i].a.byte) &&
           part(p,i+1) && p->t[i].b.byte==p->t[i+1].a.byte;
}

static size_t field_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && !absolute_name(p,end)) {
        if (!part(p,end+1) || (p->t[end-1].b.byte==p->t[end].a.byte &&
                               p->t[end].b.byte!=p->t[end+1].a.byte)) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}")) return 1;
    if (at(p,i,"[")) return at(p,nonl(p,i+1),"PROPERTY");
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    size_t end=field_end(p,i);
    if (at(p,end,":") || at(p,end,"::") || at(p,nonl(p,end),"::")) return 0;
    Parser view=*p;
    view.i=i;
    return field_definition(p,i) || next_layer_infix(&view) ||
           (p->t[i].tag==T_ID && end==i+1 && field_starts_statement(p,i));
}

static int before_prefix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    if (!part(p,i) || !next_layer_infix(&view)) return 0;
    size_t op=name_end(p,i);
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,nonl(p,op+1));
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) && !field_starts_statement(p,right);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) end=stop-1;
        } else if (part(p,end)) end=field_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

void parse_erc_tvf(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    for (size_t index=0;index<3;index++) {
        size_t i=nonl(p,p->i);
        if (boundary(p,i) && !(index==2 && before_prefix(p,i))) break;
        size_t first=index==2 && absolute_name(p,i) ? i+1 : i;
        if (!part(p,first)) issue(p,i,join(p->d,lit("Expected a name in "),lit(command)));
        size_t end=field_end(p,first);
        if ((at(p,end,":") || at(p,end,"::")) && !absolute_name(p,end))
            issue(p,end,lit("Incomplete qualified name"));
        int quoted=0;
        for (size_t j=first;j<end;j+=2) {
            if (p->t[j].tag!=T_STR) continue;
            if (!closed_quoted_field(raw(p,j))) issue(p,j,lit("Unterminated quoted name"));
            quoted=1;
        }
        p->i=end;
        V *value=strv(p->d,pack(p,i,end,0,1,0));
        add(p->d,args,measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i));
    }
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_TraceName) ? "name" : "value"));
}

void validate_erc_tvf(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    if (svrf_count(args)<3) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a check, TVF function and Tcl procedure"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    for (size_t i=0;i<3;i++) {
        const V *arg=svrf_at(args,i);
        if (!name_text(arg).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),SVRF_ERROR,svrf_value_span(arg));
    }
}

typedef struct Function {
    struct Function *next;
    Str id;
    PPProviders paths;
    TvfLibrary library;
} Function;

typedef struct {
    PPIndex *guards;
    Function **buckets;
    size_t capacity;
    PPProviders cci;
} Configuration;

static Function **function_slot(Configuration *c,Str id) {
    Function **slot=c->buckets+str_hash(id)%c->capacity;
    while (*slot && !equal((*slot)->id,id)) slot=&(*slot)->next;
    return slot;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    Configuration *c=ctx;
    V *args=get(n,"arguments"),*words=get(n,"keywords");
    size_t count=svrf_count(args);
    if (count<2) return;
    if (svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"TVF") &&
        equals(svrf_text(svrf_at(words,1)),"FUNCTION")) {
        /* Optional return kind, name, body. */
        Str id=upper(d,svrf_text(svrf_at(args,count-2)));
        Function **slot=function_slot(c,id);
        if (!*slot) {
            *slot=alloc_mem(d,sizeof(**slot));
            **slot=(Function){.id=id};
        }
        PPProviders *paths=&(*slot)->paths;
        pp_remember(c->guards,certain ? &paths->certain : &paths->possible,region);
        tvf_declare(d,c->guards,&(*slot)->library,svrf_text(svrf_at(args,count-1)),region,certain);
    } else if (result_control(n)==RC_SVDB && svrf_text(svrf_field(svrf_at(args,0),"value")).size) {
        PPFieldFrame first={NULL,args,1,region},*stack=&first;
        PPRegion *arm;
        V *flag;
        while ((flag=pp_next_field(c->guards,&stack,&arm))) {
            if (equals(svrf_text(get(flag,"kind")),"CCI"))
                pp_remember(c->guards,certain ? &c->cci.certain : &c->cci.possible,arm);
        }
    }
}

static void check_use(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !erc_tvf_head(n)) return;
    V *args=get(n,"arguments");
    if (svrf_count(args)!=3) return;
    for (size_t i=0;i<3;i++) if (!name_text(svrf_at(args,i)).size) return;
    Configuration *c=ctx;
    V *site=(V *)svrf_at(args,1);
    Function *fn=*function_slot(c,upper(d,name_text(site)));
    int level=fn ? pp_coverage(c->guards,fn->paths.certain,region) : 0;
    if (level<2)
        result_config_note(d,site,"semantic.erc.tvf_function","ERC TVF requires a matching TVF FUNCTION",
                           certain && !level && (!fn || !pp_reachable(fn->paths.possible,region)));
    else tvf_check_proc(d,c->guards,&fn->library,(V *)svrf_at(args,2),region,certain);
    level=pp_coverage(c->guards,c->cci.certain,region);
    if (level<2)
        result_config_note(d,n,"semantic.erc.missing_cci","ERC TVF requires MASK SVDB DIRECTORY with CCI",
                           certain && !level && !pp_reachable(c->cci.possible,region));
}

void check_erc_tvf(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.guards=guards,.capacity=svrf_count(statements)+64};
    c.buckets=alloc_array(d,c.capacity,sizeof(*c.buckets));
    memset(c.buckets,0,c.capacity*sizeof(*c.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    pp_visit_configuration(d,statements,guards,root,check_use,&c);
}
