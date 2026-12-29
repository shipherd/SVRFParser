#include "layer_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { WAIVER_PATH=1, WAIVER_COMMENT };
enum { ABORT_KEY=1, UNWAIVABLE_KEY };
static const char *const keys[]={"ABORT","UNWAIVABLE",NULL};

int perc_waivers_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PERC") ||
        !equals(svrf_text(svrf_at(words,1)),"WAIVER")) return 0;
    Str last=svrf_text(svrf_at(words,2));
    if (equals(last,"PATH")) return WAIVER_PATH;
    return equals(last,"COMMENT") ? WAIVER_COMMENT : 0;
}

static int postfix(const Parser *v,size_t op) {
    if (op>=v->limit || v->t[op].tag!=T_ID || field_definition(v,op)) return 0;
    size_t j=nonl(v,op+1);
    if (at(v,j,":") || at(v,j,"::")) return 0;
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(v,op,"SIZE")) return measure_key(v,j,by);
    if (at(v,op,"COPY")) return !can_expr(v,j) || field_definition(v,j);
    if (at(v,op,"NET") && j<v->limit && v->t[j].tag==T_STR)
        return layer_field_boundary(v,nonl(v,j+1),1);
    if (at(v,op,"WITH") && measure_key(v,j,width)) j=nonl(v,j+1);
    else if (!has(v,op,F_MEASUREMENT_OPS) && !at(v,op,"AND")) return 0;
    return has(v,j,F_COMPARISON_SYMBOLS);
}

static int operation(const Parser *v,int required) {
    size_t i=v->i;
    int grouped=at(v,i,"(");
    if (!grouped && !part(v,i)) return 0;
    size_t end=measure_atom_end(v,i);
    if (end==SIZE_MAX) return 0;
    if (postfix(v,end)) return 1;
    if (grouped) return layer_field_boundary(v,i,0);
    /* A complete prefix operation does not take a required field as its left input. */
    return next_layer_infix(v) && (!required || layer_field_boundary(v,i,1));
}

static int boundary(const Parser *v,int required) {
    size_t i=v->i;
    return i>=v->limit || v->t[i].tag==T_END || v->t[i].tag==T_PP || v->t[i].tag==T_AT ||
           at(v,i,"}") || field_definition(v,i) || operation(v,required) ||
           (v->t[i].tag==T_ID && field_starts_statement(v,i) && compact_field_end(v,i,1)==i+1);
}

static int key(const Parser *v,int required) {
    int k=measure_key(v,v->i,keys);
    return k && compact_field_end(v,v->i,1)==v->i+1 && !operation(v,required) ? k : 0;
}

static int path_start(const Parser *v,size_t i) {
    return part(v,i) || at(v,i,"$") || at(v,i,"/") || at(v,i,".") || at(v,i,"~") ||
           at(v,i,"\\") || at(v,i,"%") || at(v,i,"-") || at(v,i,"+");
}

static void bad_field(Parser *p,Parser *v,Str message) {
    size_t i=v->i;
    while (!boundary(v,0)) {
        /* Keep a rejected list together, including wrapped literals and options. */
        if (at(v,v->i,"(")) {
            size_t end=measure_atom_end(v,v->i);
            v->i=end==SIZE_MAX ? v->i+1 : end;
        } else if (at(v,v->i,"[")) {
            size_t close=closing_bracket(v,v->i);
            v->i=close<v->limit ? close+1 : v->i+1;
        } else if (key(v,0)==ABORT_KEY) {
            Parser tail=*v;
            tail.i=nonl(v,v->i+1);
            v->i=key(&tail,1)==UNWAIVABLE_KEY ? tail.i+1 : v->i+1;
        } else {
            v->i=path_start(v,v->i) && v->t[v->i].tag!=T_STR ? compact_field_end(v,v->i,1) : v->i+1;
        }
        if (v->i<v->limit && v->t[v->i].tag==T_NL) {
            Parser tail=*v;
            tail.i=nonl(v,v->i);
            if (tail.i>=v->limit || (v->t[tail.i].tag!=T_STR && !key(&tail,0))) break;
            v->i=tail.i;
        }
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=v->i;
    syntax_at(p,i,message);
}

static V *operand(Parser *p,int kind) {
    Parser v;
    size_t i=field_peek(p,&v);
    v.i=i;
    /* A braced environment name can cross the initial statement window. */
    if (p->limit==p->window.end && p->window.ceiling>v.limit) v.limit=p->window.ceiling;
    int quoted=i<v.limit && v.t[i].tag==T_STR;
    size_t end=i+1;
    if (quoted && !closed_quoted_field(raw(&v,i)))
        bad_field(p,&v,lit(kind==WAIVER_PATH ? "Unterminated quoted field in PERC WAIVER PATH" :
                                               "Unterminated quoted field in PERC WAIVER COMMENT"));
    if (kind==WAIVER_PATH) {
        if (!path_start(&v,i) || key(&v,1) || boundary(&v,1))
            bad_field(p,&v,lit("Expected a filename in PERC WAIVER PATH"));
        if (!quoted) end=compact_field_end(&v,i,1);
    } else if (!quoted || boundary(&v,1)) {
        bad_field(p,&v,lit("Expected a quoted string in PERC WAIVER COMMENT"));
    }
    claim_token(p,&v,end-1);
    p->i=end;
    Span span=range(&v,i,end);
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,span);
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(&v,i) : svrf_source(p->d,span)));
    return name;
}

void parse_perc_waivers(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    add(p->d,args,operand(p,kind));
    Parser v;
    v.i=field_peek(p,&v);
    if (kind==WAIVER_PATH && key(&v,0)==ABORT_KEY) {
        size_t start=v.i;
        claim_token(p,&v,start);
        p->i=start+1;
        v.i=field_peek(p,&v);
        if (key(&v,1)!=UNWAIVABLE_KEY) bad_field(p,&v,lit("Expected UNWAIVABLE after ABORT"));
        claim_token(p,&v,v.i);
        p->i=v.i+1;
        add(p->d,args,measure_option(p,"ABORT UNWAIVABLE",list(p->d),start));
        v.i=field_peek(p,&v);
    }
    if (!boundary(&v,0)) bad_field(p,&v,join(p->d,lit("Unexpected field after "),lit(command)));
}

void validate_perc_waivers(Doc *d,V *n,int kind) {
    const V *site=svrf_at(svrf_field(n,"arguments"),0);
    if (is_node(site,N_StringLiteral) && !svrf_text(svrf_field(site,"value")).size) {
        const char *msg=kind==WAIVER_PATH ? "Expected a nonempty waiver filename" : "Expected a nonempty waiver comment";
        diagnostic(d,"semantic.directive.invalid_value",lit(msg),SVRF_ERROR,svrf_value_span(site));
    }
}

static Str next_reference(Doc *d,Str s,size_t *cursor) {
    /* Two backslashes in source decode to one in the string literal. */
    for (size_t i=*cursor;i<s.size;) {
        size_t mark=i++;
        if (s.data[mark]!='^' || (mark && s.data[mark-1]=='\\')) continue;
        size_t start=i;
        while (i<s.size && s.data[i]!=' ' && s.data[i]!='^' && s.data[i]!='\\') i++;
        if (i==start) continue;
        *cursor=i;
        return upper(d,sub(s,start,i));
    }
    return (Str){0};
}

typedef struct Reference {
    struct Reference *next,*bucket;
    const V *site;
    Str name;
    PPRegion *region;
    PPPath *prior,*all;
    int invalid;
} Reference;

typedef struct {
    PPIndex *guards;
    PPPath *paths;
    Reference *first,*last,**index;
    size_t count;
} Waivers;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    Waivers *w=ctx;
    int kind=perc_waivers_head(n);
    if (kind==WAIVER_PATH) {
        int level=pp_coverage(w->guards,w->paths,region);
        if (level) result_config_note(d,n,"semantic.perc_waivers.duplicate_path",
                                      "PERC WAIVER PATH may be specified only once",level==2);
        pp_remember(w->guards,&w->paths,region);
    } else if (kind==WAIVER_COMMENT) {
        const V *site=svrf_at(svrf_field(n,"arguments"),0);
        Str s=svrf_text(svrf_field(site,"value")),name;
        size_t cursor=0;
        while ((name=next_reference(d,s,&cursor)).size) {
            Reference *ref=alloc_mem(d,sizeof(*ref));
            *ref=(Reference){.site=site,.name=name,.region=region};
            if (w->last) w->last->next=ref;
            else w->first=ref;
            w->last=ref;
            w->count++;
        }
    }
}

static int invalid_value(V *n) {
    if (svrf_boolean(get(n,"environment"))) return 0;
    const V *values=svrf_field(n,"values");
    size_t count=svrf_count(values);
    if (count==1) return 0;
    for (size_t i=0;i<count;i++) {
        const V *item=svrf_at(values,i);
        if (!is_node(item,N_StringLiteral) && !is_node(item,N_LayerRef)) return 1;
    }
    return !count;
}

static void declaration(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_VariableDef)) return;
    Waivers *w=ctx;
    Str name=svrf_text(get(n,"name"));
    for (Reference *r=w->index[str_hash(name)%w->count];r;r=r->bucket) {
        if (!equal(r->name,name) || !pp_compatible(region,r->region)) continue;
        pp_remember(w->guards,&r->all,region);
        if (svrf_node_span(n).end.byte>svrf_value_span(r->site).begin.byte) continue;
        pp_remember(w->guards,&r->prior,region);
        if (region==pp_root(w->guards) && invalid_value(n)) r->invalid=1;
    }
}

static void issue(Doc *d,const V *site,Str name,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
    d->diag[d->nd-1].symbol=name;
}

void check_perc_waivers(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Waivers w={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&w);
    if (!w.count) return;
    /* Index only the names used by comments, not every VARIABLE in the deck. */
    w.index=alloc_array(d,w.count,sizeof(*w.index));
    memset(w.index,0,w.count*sizeof(*w.index));
    for (Reference *r=w.first;r;r=r->next) {
        Reference **slot=w.index+str_hash(r->name)%w.count;
        r->bucket=*slot;
        *slot=r;
    }
    pp_visit_configuration(d,statements,guards,root,declaration,&w);
    for (Reference *r=w.first;r;r=r->next) {
        if (pp_coverage(guards,r->prior,r->region)!=2) {
            if (pp_coverage(guards,r->all,r->region)==2)
                issue(d,r->site,r->name,"semantic.variable.before_definition","Waiver comment precedes its variable declaration");
            else issue(d,r->site,r->name,"semantic.varref.undefined","Unresolved PERC waiver comment variable");
        } else if (r->invalid)
            issue(d,r->site,r->name,"semantic.directive.invalid_value","Expected a scalar or string array in a waiver comment");
    }
}

void validate_perc_waiver_context(Doc *d,V *n,int kind,PPIndex *guards,PPRegion *region,PPPath **seen,
                                  SvrfKnownVariable known,void *ctx) {
    if (!region) return;
    if (seen) {
        /* Check the whole configuration once; local macros have their own scope. */
        if (!*seen) {
            pp_remember(guards,seen,pp_root(guards));
            check_perc_waivers(d,get(d->root,"statements"),guards,pp_root(guards));
        }
    } else if (kind==WAIVER_COMMENT) {
        const V *site=svrf_at(svrf_field(n,"arguments"),0);
        Str s=svrf_text(svrf_field(site,"value")),name;
        size_t cursor=0;
        while ((name=next_reference(d,s,&cursor)).size)
            if (!known(ctx,name))
                issue(d,site,name,"semantic.varref.undefined","Unresolved PERC waiver comment variable");
    }
}
