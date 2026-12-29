#include "measurement_fields.h"
#include "typed_directives.h"

enum { DIFFERENTIAL=1, VICTIM, VICTIM_PATH };
enum { NET_NAME, NET_PATTERN, PIN_NAME, PIN_TAG };
static const char *const modes[]={"LAYOUTNAMES","SOURCENAMES",NULL};

int pex_inductance_nets_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=3 && count!=4) || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"INDUCTANCE")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (count==3) return equals(third,"VICTIM") ? VICTIM : 0;
    Str last=svrf_text(svrf_at(words,3));
    if (equals(third,"DIFFERENTIAL") && equals(last,"PAIR")) return DIFFERENTIAL;
    return equals(third,"VICTIM") && equals(last,"PATH") ? VICTIM_PATH : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        /* Only a keyword infix starts a layer operation; arithmetic continues the radius. */
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag t=p->t[i].tag;
    if (t==T_END || t==T_PP || t==T_AT || at(p,i,"}") || field_definition(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) ||
           (t==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void bad(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (part(p,end)) {
            while ((at(p,end+1,":") || at(p,end+1,"::")) && part(p,end+2)) end+=2;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t peek_field(Parser *p) {
    size_t i=nonl(p,p->i);
    /* Reject a dangling qualifier before definition lookahead crosses a row. */
    if (part(p,i)) {
        for (size_t j=i+1;at(p,j,":") || at(p,j,"::");j+=2)
            if (!part(p,j+1)) bad(p,j,lit("Expected a qualified name"));
    }
    return i;
}

static int tag_boundary(const Parser *p,size_t i) {
    if ((at(p,i,"SOURCE") || at(p,i,"PORT")) && !field_definition(p,i)) {
        size_t end=i;
        Parser view=*p;
        view.i=i;
        return next_layer_infix(&view) || manual_at(p,i,&end)!=NULL;
    }
    return boundary(p,i);
}

static V *name_field(Parser *p,int role) {
    size_t i=peek_field(p);
    int pattern=role==NET_PATTERN;
    if ((role==PIN_TAG ? tag_boundary(p,i) : boundary(p,i)) || measure_key(p,i,modes) ||
        (!part(p,i) && !(pattern && at(p,i,"?"))) ||
        (role==PIN_TAG && p->t[i].tag==T_NUM))
        bad(p,i,lit(role==PIN_TAG ? "Expected a pin tag" : role==PIN_NAME ? "Expected a pin name" :
                    "Expected a net name"));
    size_t end=part(p,i) ? name_end(p,i) : i+1;
    size_t next=nonl(p,end);
    if (at(p,next,":") || at(p,next,"::")) bad(p,i,lit("Expected a qualified name"));
    int quoted=p->t[i].tag==T_STR && end==i+1;
    if (pattern && !quoted) {
        size_t compact=compact_field_end(p,i,0);
        for (size_t j=i;j<compact;j++)
            if (at(p,j,"/") || at(p,j,"*") || at(p,j,"+") || at(p,j,"-") || at(p,j,"$") || at(p,j,"\\"))
                bad(p,i,lit("Quote special characters in a victim net name"));
        if (compact>end) end=compact;
    }
    p->i=end;
    V *value=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    field(value,quoted ? "value" : "name",strv(p->d,quoted ? spelling(p,i) : pack(p,i,end,0,0,0)));
    return value;
}

static int has_pin(const Parser *p,size_t i) {
    /* An isolated identifier can be a scalar radius, unlike a quoted name. */
    if (p->t[i].tag==T_STR) return 1;
    if (p->t[i].tag!=T_ID) return 0;
    size_t j=nonl(p,name_end(p,i));
    return part(p,j) && !tag_boundary(p,j);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,modes) || boundary(p,i);
}

static V *radius(Parser *p,size_t i,const char *command) {
    size_t end=measure_scalar_end(p,i,reserved);
    if (end==SIZE_MAX) bad(p,i,lit("Expected a numeric tube radius"));
    for (size_t j=i+1;j<end;j++)
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") &&
            !at(p,j-1,"::") && reserved(p,j))
            bad(p,i,lit("Expected a numeric tube radius"));
    return measure_arg(p,modes,SCALAR,35,MEASURE_NUMERIC,command,"a numeric tube radius");
}

void parse_pex_inductance_nets(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    /* The longest dictionary head may include the prefix of PATH::Net. */
    if (kind==VICTIM_PATH && (at(p,p->i,":") || at(p,p->i,"::") || field_definition(p,p->i-1))) {
        ((List *)get(n,"keywords"))->n--;
        kind=VICTIM;
        command="PEX INDUCTANCE VICTIM";
        p->window.claimed=--p->i;
    }
    V *args=get(n,"arguments");
    Doc *d=p->d;
    size_t i=peek_field(p);
    int mode=measure_key(p,i,modes);
    if (mode && !boundary(p,i)) {
        p->i=i+1;
        add(d,args,measure_option(p,modes[mode-1],list(d),i));
    }
    add(d,args,name_field(p,kind==VICTIM ? NET_PATTERN : NET_NAME));
    if (kind==DIFFERENTIAL) add(d,args,name_field(p,NET_NAME));
    else {
        i=peek_field(p);
        int pairs=kind==VICTIM_PATH ? 2 : !boundary(p,i) && has_pin(p,i);
        for (int j=0;j<pairs;j++) {
            add(d,args,name_field(p,PIN_NAME));
            add(d,args,name_field(p,PIN_TAG));
        }
        i=peek_field(p);
        if (!boundary(p,i)) add(d,args,radius(p,i,command));
    }
    i=peek_field(p);
    if (!boundary(p,i)) bad(p,i,join(d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

static Str name_text(const V *value) {
    return svrf_text(svrf_field(value,is_node(value,N_TraceName) ? "name" : "value"));
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void check_radius(Doc *d,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,value,&x,lookup,ctx) && x<=0) invalid(d,value,"Expected a positive tube radius");
}

void validate_pex_inductance_nets(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    size_t start=is_node(svrf_at(args,0),N_GeometryOption);
    for (size_t i=start;i<svrf_count(args);i++) {
        V *arg=(V *)svrf_at(args,i);
        if (is_node(arg,N_NumberLiteral)) check_radius(d,arg,NULL,NULL);
        if (!is_node(arg,N_TraceName) && !is_node(arg,N_StringLiteral)) continue;
        Str name=name_text(arg);
        if (!name.size) invalid(d,arg,"Expected a nonempty name or tag");
        else if (i==start+2 || i==start+4) {
            for (size_t j=0;j<name.size;j++) {
                if (name.data[j]>='A' && name.data[j]<='Z') {
                    invalid(d,arg,"Expected a lowercase pin tag");
                    break;
                }
            }
        } else if (kind==DIFFERENTIAL && i==start+1 && equal(name,name_text(svrf_at(args,start))))
            invalid(d,arg,"Expected two distinct nets");
    }
}

void validate_pex_inductance_nets_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) return;
    V *last=(V *)svrf_at(args,svrf_count(args)-1);
    if (!last || is_node(last,N_TraceName) || is_node(last,N_StringLiteral)) return;
    visit(ctx,last);
    if (!is_node(last,N_NumberLiteral)) check_radius(d,last,lookup,ctx);
}

typedef struct Supply {
    struct Supply *next;
    Str name;
    PPPath *owners[2];
} Supply;

typedef struct Pattern {
    struct Pattern *next;
    Str name;
    PPRegion *region;
} Pattern;

typedef struct {
    PPIndex *guards;
    PPPath *paths,*primaries;
    Supply **buckets;
    Pattern *patterns[2];
    size_t capacity;
} Configuration;

static PPPath **supply(Doc *d,Configuration *c,Str name,int source) {
    Supply **slot=c->buckets+str_hash(name)%c->capacity;
    for (Supply *s=*slot;s;s=s->next)
        if (equal(s->name,name)) return &s->owners[source];
    Supply *s=alloc_mem(d,sizeof(*s));
    *s=(Supply){.name=name,.next=*slot};
    *slot=s;
    return &s->owners[source];
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    if (svrf_count(words)!=2) return;
    Configuration *c=ctx;
    Str first=svrf_text(svrf_at(words,0)),second=svrf_text(svrf_at(words,1));
    if (equals(first,"SOURCE")) {
        if (equals(second,"PATH") && svrf_count(args)) pp_remember(c->guards,&c->paths,region);
        if (equals(second,"PRIMARY")) pp_remember(c->guards,&c->primaries,region);
    } else if (certain && equals(first,"PEX") && (equals(second,"POWER") || equals(second,"GROUND"))) {
        const V *arg=svrf_at(args,0);
        Str mode=is_node(arg,N_GeometryOption) ? svrf_text(svrf_field(arg,"kind")) :
                 svrf_typeof(arg)==SVRF_STRING && !((const Atom *)arg)->quoted ? svrf_text(arg) : lit("");
        if (equals(mode,"LAYER")) return;
        int source=equals(mode,"SOURCE");
        for (size_t i=source || equals(mode,"LAYOUT");i<svrf_count(args);i++) {
            arg=svrf_at(args,i);
            Str name=upper(d,svrf_typeof(arg)==SVRF_STRING ? svrf_text(arg) : name_text(arg));
            if (!name.size) continue;
            if (memchr(name.data,'?',name.size)) {
                Pattern *entry=alloc_mem(d,sizeof(*entry));
                *entry=(Pattern){c->patterns[source],name,region};
                c->patterns[source]=entry;
            } else pp_remember(c->guards,supply(d,c,name,source),region);
        }
    }
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    int kind=pex_inductance_nets_head(n);
    if (!kind) return;
    Configuration *c=ctx;
    V *args=get(n,"arguments"),*mode=(V *)svrf_at(args,0);
    int source=is_node(mode,N_GeometryOption) && equals(svrf_text(get(mode,"kind")),"SOURCENAMES");
    if (source) {
        int paths=pp_coverage(c->guards,c->paths,region),primaries=pp_coverage(c->guards,c->primaries,region);
        if (paths<2 || primaries<2)
            result_config_note(d,mode,"semantic.pex.inductance_source",
                               "SOURCENAMES requires SOURCE PATH and SOURCE PRIMARY",certain && (!paths || !primaries));
    }
    if (kind!=DIFFERENTIAL) return;
    for (size_t i=svrf_count(args)-2;i<svrf_count(args);i++) {
        V *net=(V *)svrf_at(args,i);
        Str name=upper(d,name_text(net));
        if (!name.size) continue;
        PPPath *owners=*supply(d,c,name,source);
        /* Combine exact and wildcard owners without changing the exact-name index. */
        Mark mark=arena_mark(d);
        for (Pattern *entry=c->patterns[source];entry;entry=entry->next)
            if (matches_name(entry->name,name,'?')) pp_remember(c->guards,&owners,entry->region);
        int level=pp_coverage(c->guards,owners,region);
        arena_reset(d,mark);
        if (level) result_config_note(d,net,"semantic.pex.inductance_supply",
                                      "A differential pair cannot include a supply net",certain && level==2);
    }
}

void check_pex_inductance_nets(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Configuration c={.guards=guards,.capacity=svrf_count(statements)+64};
    c.buckets=alloc_array(d,c.capacity,sizeof(*c.buckets));
    memset(c.buckets,0,c.capacity*sizeof(*c.buckets));
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    pp_visit_configuration(d,statements,guards,root,check,&c);
}
