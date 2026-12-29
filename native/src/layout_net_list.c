#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

#define CODE(s) "semantic.net_list." s

int layout_net_list_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LAYOUT") &&
           equals(svrf_text(svrf_at(words,1)),"NET") && equals(svrf_text(svrf_at(words,2)),"LIST");
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}") ||
        field_definition(p,i) || field_starts_statement(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static void bad_field(Parser *p,const char *message,size_t i) {
    size_t j=i,parens_checked=i;
    while (!boundary(p,j)) {
        /* Keep assignments and keywords inside malformed fields out of statement lookahead. */
        if (j>=parens_checked && at(p,j,"(")) {
            size_t depth=1,k=j+1;
            while (depth && k<p->limit && p->t[k].tag!=T_NL && p->t[k].tag!=T_PP &&
                   p->t[k].tag!=T_AT && !at(p,k,"{") && !at(p,k,"}")) {
                if (at(p,k,"(")) depth++;
                else if (at(p,k,")")) depth--;
                k++;
            }
            parens_checked=k;
            if (!depth) j=k-1;
        } else if (at(p,j,"[")) {
            size_t close=closing_bracket(p,j);
            j++;
            while (j<close && j<p->limit && p->t[j].tag!=T_PP && p->t[j].tag!=T_AT &&
                   !at(p,j,"{") && !at(p,j,"}")) {
                if (close>=p->limit && (p->t[j].tag==T_NL ||
                    (field_starts_statement(p,j) && !at(p,nonl(p,name_end(p,j)),"=")))) break;
                j++;
            }
            if (j!=close || j>=p->limit) break;
        } else if (p->t[j].tag==T_ID || p->t[j].tag==T_NUM || at(p,j,"!") ||
                   at(p,j,"?") || at(p,j,"/") || at(p,j,"*")) {
            j=compact_field_end(p,j,0)-1;
        }
        j++;
        if (j<p->limit && p->t[j].tag==T_NL) break;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=j;
    syntax_at(p,i,lit(message));
}

void parse_layout_net_list(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    V *args=get(n,"arguments");
    size_t i;
    while (!boundary(p,i=nonl(p,p->i))) {
        int pattern=svrf_count(args)!=0,quoted=p->t[i].tag==T_STR;
        if (!part(p,i) && !(pattern && (at(p,i,"!") || at(p,i,"?"))))
            bad_field(p,pattern ? "Expected a literal net pattern" : "Expected a net list name",i);
        size_t end=quoted ? i+1 : compact_field_end(p,i,0);
        if (!quoted) {
            size_t body=at(p,i,"!") ? i+1 : i;
            if (body+1==end && p->t[body].tag==T_NUM)
                bad_field(p,"Quote numeric net names",i);
            if (body==end) bad_field(p,"Quote this net pattern",i);
            for (size_t j=i;j<end;j++)
                if (at(p,j,"/") || at(p,j,"*") || at(p,j,"&") ||
                    (pattern && (at(p,j,"+") || at(p,j,"-") || at(p,j,"~") || at(p,j,"$") || at(p,j,"::"))))
                    bad_field(p,"Quote this net pattern",i);
        }
        Span span=range(p,i,end);
        V *value=node(p->d,quoted ? N_StringLiteral : N_TraceName,span);
        field(value,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : svrf_source(p->d,span)));
        add(p->d,args,value);
        p->i=end;
    }
    if (svrf_count(args)<2)
        bad_field(p,svrf_count(args) ? "Expected a net pattern" : "Expected a net list name",i);
}

static Str text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_TraceName) ? "name" : "value"));
}

static void issue(Doc *d,const V *arg,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(arg));
}

static Str pattern_body(Str s) {
    return s.size && s.data[0]=='!' ? sub(s,1,s.size) : s;
}

static int valid_flags(Str flags) {
    int syntax=0,match=0;
    for (size_t i=0;i<flags.size;i++) {
        switch (flags.data[i]) {
        case 'e': case 'b': if (syntax++) return 0; break;
        case 'i': case 'm': if (match++) return 0; break;
        default: return 0;
        }
    }
    return 1;
}

void validate_layout_net_list(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    const V *name=svrf_at(args,0);
    if (!valid_cell_list_name(text(name)))
        issue(d,name,CODE("name"),"Invalid layout net list name");
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        Str pattern=text(arg),body=pattern_body(pattern);
        if (!body.size) {
            issue(d,arg,CODE("pattern"),"Expected a nonempty net pattern");
            continue;
        }
        if (i==1 && pattern.data[0]=='!')
            issue(d,arg,CODE("first_exclusive"),"The first net pattern must be inclusive");
        if (body.data[0]=='&' && !valid_cell_list_name(sub(body,1,body.size)))
            issue(d,arg,CODE("list_reference"),"Invalid referenced net list name");
        if (body.data[0]=='/' && !valid_flags(cell_regex_suffix(body)))
            issue(d,arg,CODE("regex_flags"),"Invalid or incompatible net pattern regex flags");
    }
}

typedef struct NetList NetList;
typedef struct Link {
    struct Link *next;
    NetList *target;
    const V *site;
} Link;

struct NetList {
    NetList *next,*bucket;
    V *args;
    Str name;
    PPRegion *region;
    Link *links;
    size_t incoming;
    Link *visited;
    PPRegion *path;
};

typedef struct {
    NetList *first,*last;
    size_t count;
} NetLists;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)certain;
    if (!is_node(n,N_Directive) || !layout_net_list_head(n)) return;
    NetLists *lists=ctx;
    NetList *row=alloc_mem(d,sizeof(*row));
    *row=(NetList){.args=get(n,"arguments"),.region=region};
    if (lists->last) lists->last->next=row;
    else lists->first=row;
    lists->last=row;
    lists->count++;
}

/* Remove acyclic prefixes before searching for a return path. All definitions
   on a cycle must be reachable together, not just each adjacent pair. */
static void cycles(Doc *d,NetLists *lists,PPIndex *guards) {
    typedef struct { NetList *row; Link *next; PPRegion *path; } Step;
    Step *stack=alloc_array(d,lists->count,sizeof(*stack));
    size_t count=0;
    for (NetList *row=lists->first;row;row=row->next)
        if (!row->incoming) stack[count++].row=row;
    while (count) {
        NetList *row=stack[--count].row;
        for (Link *e=row->links;e;e=e->next)
            if (!--e->target->incoming) stack[count++].row=e->target;
    }
    for (NetList *row=lists->first;row;row=row->next) {
        if (!row->incoming) continue;
        const V *reported=NULL;
        for (Link *first=row->links;first;first=first->next) {
            if (first->site==reported) continue;
            stack[0]=(Step){row,first,row->region};
            count=1;
            while (count) {
                Step *top=&stack[count-1];
                Link *e=top->next;
                if (!e) { count--; continue; }
                top->next=count==1 ? NULL : e->next;
                NetList *target=e->target;
                PPRegion *path=pp_intersect(guards,top->path,target->region);
                if (!path) continue;
                if (target==row) {
                    reported=first->site;
                    issue(d,reported,CODE("cycle"),"Circular layout net list reference");
                    break;
                }
                /* Revisiting a vertex under a stricter guard adds no paths. */
                if (target->visited==first && pp_guaranteed(target->path,path)) continue;
                target->visited=first;
                target->path=path;
                stack[count++]=(Step){target,target->links,path};
            }
        }
    }
}

void check_layout_net_lists(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    NetLists lists={0};
    pp_visit_configuration(d,statements,guards,root,collect,&lists);
    if (!lists.count) return;
    NetList **buckets=alloc_array(d,lists.count,sizeof(*buckets));
    memset(buckets,0,lists.count*sizeof(*buckets));
    for (NetList *row=lists.first;row;row=row->next) {
        const V *site=svrf_at(row->args,0);
        Str name=text(site);
        if (!valid_cell_list_name(name)) continue;
        row->name=upper(d,name);
        NetList **slot=buckets+str_hash(row->name)%lists.count;
        for (NetList *prev=*slot;prev;prev=prev->bucket) {
            if (equal(prev->name,row->name) && pp_compatible(prev->region,row->region)) {
                issue(d,site,CODE("duplicate"),"Duplicate layout net list");
                break;
            }
        }
        row->bucket=*slot;
        *slot=row;
    }
    for (NetList *row=lists.first;row;row=row->next) {
        for (size_t i=1;i<svrf_count(row->args);i++) {
            const V *site=svrf_at(row->args,i);
            Str body=pattern_body(text(site));
            if (!body.size || body.data[0]!='&') continue;
            Str ref=sub(body,1,body.size);
            if (!valid_cell_list_name(ref)) continue;
            ref=upper(d,ref);
            PPPath *paths=NULL;
            for (NetList *other=buckets[str_hash(ref)%lists.count];other;other=other->bucket) {
                if (!equal(other->name,ref) || !pp_compatible(other->region,row->region)) continue;
                pp_remember(guards,&paths,other->region);
                if (!row->name.size) continue;
                Link *link=alloc_mem(d,sizeof(*link));
                *link=(Link){row->links,other,site};
                row->links=link;
                other->incoming++;
            }
            int level=pp_coverage(guards,paths,row->region);
            if (level<2)
                diagnostic(d,level ? CODE("conditional_net_list") : CODE("unknown_net_list"),
                           lit(level ? "Net list exists on only some paths" : "No matching LAYOUT NET LIST"),
                           d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(site));
        }
    }
    cycles(d,&lists,guards);
}
