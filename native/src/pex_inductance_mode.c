#include "directive_scalars.h"
#include "typed_directives.h"
#include <string.h>

static const char *const modes[]={"LOOP","PEEC",NULL};
static const char *const nets[]={"NETS",NULL};
static const char *const names[]={"LAYOUTNAMES","SOURCENAMES",NULL};
static const char *const scopes[]={"TOPLEVEL","RECURSIVE",NULL};

int pex_inductance_mode_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"INDUCTANCE") && equals(svrf_text(svrf_at(words,2)),"MODE");
}

static size_t qualified_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

/* A complete prefix operation doesn't take the last quoted net as its input. */
static int prefix_operation(const Parser *p,size_t op) {
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return !rectangle_postfix(p,end);
    size_t left=nonl(p,h ? end : op+1);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"NOT ANGLE"))) return !has(p,left,F_COMPARISON_SYMBOLS);
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i) {
    static const char *const by[]={"BY",NULL};
    if (i>=p->limit) return 1;
    size_t op;
    if (part(p,i)) {
        op=qualified_end(p,i);
        if (at(p,op,":") || at(p,op,"::")) return 0;
    } else if (at(p,i,"(")) op=measure_atom_end(p,i);
    else return p->t[i].tag==T_END || p->t[i].tag==T_AT || p->t[i].tag==T_PP || at(p,i,"}");
    if (scalar_boundary(p,i,0)) return 1;
    if (op>=p->limit || p->t[op].tag!=T_ID || field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (at(p,op,"AND") || has(p,op,F_MEASUREMENT_OPS)) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    return at(p,op,"COPY") && arg>op+1 && (starts_line(p,arg) || op_start(p,arg));
}

static int quoted_boundary(const Parser *p,size_t i,int required) {
    Parser view=*p;
    view.i=i;
    if (!at(p,i+1,":") && !at(p,i+1,"::") && next_layer_infix(&view))
        return !required && !prefix_operation(p,i+1);
    return boundary(p,i);
}

static void bad(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=qualified_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int option(Parser *p,V *args,const char *const choices[]) {
    size_t i=nonl(p,p->i);
    int k=measure_key(p,i,choices);
    if (!k || (svrf_count(args) && boundary(p,i))) return 0;
    p->i=i+1;
    add(p->d,args,measure_option(p,choices[k-1],list(p->d),i));
    return k;
}

void parse_pex_inductance_mode(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    /* The longest dictionary match may end inside a qualified net name. */
    if (at(p,p->i,":") || at(p,p->i,"::") || field_definition(p,p->i-1)) {
        ((List *)get(n,"keywords"))->n--;
        p->i--;
        parse_pex_inductance_freq(p,n,pex_inductance_freq_head(n),"PEX INDUCTANCE");
        return;
    }
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    int mode=option(p,args,modes);
    if (!mode) bad(p,nonl(p,p->i),lit("Expected LOOP or PEEC"));
    /* A worked PEEC form puts LAYOUTNAMES immediately before NETS. */
    int prefix=mode==2 && at(p,nonl(p,p->i),"LAYOUTNAMES") && option(p,args,names);
    if (option(p,args,nets)) {
        if (!prefix) option(p,args,names);
        option(p,args,scopes);
        size_t start=svrf_count(args),i;
        while ((i=nonl(p,p->i))<p->limit && p->t[i].tag==T_STR && !quoted_boundary(p,i,svrf_count(args)==start)) {
            if (!closed_quoted_field(raw(p,i)) || at(p,i+1,":") || at(p,i+1,"::"))
                bad(p,i,lit("Expected a fully quoted net name"));
            p->i=i+1;
            add(p->d,args,measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i));
        }
        if (svrf_count(args)==start) bad(p,i,lit("Expected a quoted net name after NETS"));
    } else if (prefix) bad(p,nonl(p,p->i),lit("Expected NETS after LAYOUTNAMES"));
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) bad(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    p->window=outer;
}

void validate_pex_inductance_mode(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *field=svrf_at(args,i);
        if (is_node(field,N_StringLiteral) && !svrf_text(svrf_field(field,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty net name"),
                       SVRF_ERROR,svrf_node_span(field));
    }
}

static int extract_control(Doc *d,const V *args) {
    const V *first=svrf_at(args,0);
    if (equals(svrf_text(first),"FILE")) return svrf_text(svrf_field(svrf_at(args,1),"value")).size!=0;
    if (!is_node(first,N_OperationClause)) return 0;
    /* Ignore comments and quoted labels in the already validated control body. */
    Span span=svrf_node_span(first);
    if (span.end.byte>d->size) return 0;
    size_t count,bad_count;
    Token *tokens;
    Temp *mem=lex(d,span.begin,span.end.byte,1,&tokens,&count,&bad_count);
    Parser view={.d=d,.t=tokens,.limit=count-1};
    int found=0;
    for (size_t i=0;i<view.limit;i++) {
        if (at(&view,i,"EXTRACT_CONTROL") && at(&view,nonl(&view,i+1),"{")) {
            found=1;
            break;
        }
    }
    temp_drop(d,mem);
    return found;
}

typedef struct Included {
    struct Included *next;
    PPRegion *region;
    Str key,pattern;
    int source,recursive;
} Included;

typedef struct {
    PPIndex *guards;
    PPPath *controls,*includes,*unknown[2];
    Included *allowed,**buckets;
    size_t count;
} Selection;

static size_t leaf_start(Str name) {
    size_t i=name.size;
    while (i && name.data[i-1]!='/') i--;
    return i;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX")) return;
    Selection *s=ctx;
    if (svrf_count(words)==3 && equals(svrf_text(svrf_at(words,1)),"XACT") &&
        equals(svrf_text(svrf_at(words,2)),"CONTROL") && certain && extract_control(d,args))
        pp_remember(s->guards,&s->controls,region);
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,1)),"EXTRACT") ||
        !equals(svrf_text(svrf_at(words,2)),"INCLUDE"))
        return;
    if (certain) pp_remember(s->guards,&s->includes,region);
    int source=0,recursive=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) {
            Str key=svrf_text(svrf_field(arg,"kind"));
            source|=equals(key,"SOURCENAMES");
            recursive|=equals(key,"RECURSIVE");
            continue;
        }
        Str name=upper(d,svrf_text(svrf_field(arg,is_node(arg,N_TraceName) ? "name" : "value")));
        pp_remember(s->guards,&s->unknown[!source],region);
        size_t start=leaf_start(name);
        if (!name.size || (recursive && start) || memchr(name.data,'?',start)) {
            pp_remember(s->guards,&s->unknown[source],region);
            continue;
        }
        /* Index literals by full name, patterns by their fixed hierarchy prefix. */
        int wildcard=memchr(name.data,'?',name.size)!=NULL;
        Included *entry=alloc_mem(d,sizeof(*entry));
        *entry=(Included){s->allowed,region,wildcard ? sub(name,0,start) : name,
                          wildcard ? sub(name,start,name.size) : lit(""),source,recursive};
        s->allowed=entry;
        s->count++;
    }
}

static void lookup_nets(Selection *s,PPPath **matches,int source,int recursive,Str key,Str leaf,int wildcard) {
    if (!s->count) return;
    for (Included *e=s->buckets[str_hash(key)%s->count];e;e=e->next) {
        if (e->source!=source || e->recursive!=recursive || (e->pattern.size!=0)!=wildcard || !equal(e->key,key)) continue;
        if (!wildcard || matches_name(e->pattern,leaf,'?')) pp_remember(s->guards,matches,e->region);
    }
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pex_inductance_mode_head(n)) return;
    Selection *s=ctx;
    V *args=get(n,"arguments"),*mode=(V *)svrf_at(args,0);
    if (svrf_count(args)==1 && equals(svrf_text(get(mode,"kind")),"PEEC")) {
        int level=pp_coverage(s->guards,s->controls,region);
        if (level<2) result_config_note(d,mode,"semantic.pex.inductance_selection",
                                      "PEEC requires NETS or XACT extraction control",certain && !level);
    }
    if (!s->includes) return;
    int source=0;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *field=(V *)svrf_at(args,i);
        if (is_node(field,N_GeometryOption)) {
            if (equals(svrf_text(get(field,"kind")),"SOURCENAMES")) source=1;
            continue;
        }
        Str name=upper(d,svrf_text(get(field,"value")));
        if (!name.size || memchr(name.data,'?',name.size)) continue;
        size_t start=leaf_start(name);
        Str leaf=sub(name,start,name.size);
        PPPath *matches=s->unknown[source];
        lookup_nets(s,&matches,source,0,name,leaf,0);
        lookup_nets(s,&matches,source,1,leaf,leaf,0);
        lookup_nets(s,&matches,source,0,sub(name,0,start),leaf,1);
        lookup_nets(s,&matches,source,1,lit(""),leaf,1);
        int level=pp_coverage_excluding(s->guards,s->includes,matches,region);
        if (level) result_config_note(d,field,"semantic.pex.inductance_include",
                                      "Net is outside PEX EXTRACT INCLUDE",certain && level==2);
    }
}

void check_pex_inductance_mode(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Selection s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&s);
    if (s.count && s.includes) {
        s.buckets=alloc_array(d,s.count,sizeof(*s.buckets));
        memset(s.buckets,0,s.count*sizeof(*s.buckets));
        while (s.allowed) {
            Included *e=s.allowed;
            s.allowed=e->next;
            size_t slot=str_hash(e->key)%s.count;
            e->next=s.buckets[slot];
            s.buckets[slot]=e;
        }
    }
    pp_visit_configuration(d,statements,guards,root,check,&s);
}
