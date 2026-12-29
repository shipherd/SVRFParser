#include "configuration_macros.h"
#include "macro_numbers.h"

typedef struct { size_t a,b; Str key; int local; } Piece;
typedef struct Template { struct Template *next; V *node; Str source; size_t n; Piece *pieces; } Template;
struct InstanceText { Doc *d; Template **table; size_t slots,n; Str prefix; };
typedef struct { size_t a,b; V *site; } Origin;
typedef struct { Str text; size_t count; Origin *origins; int has_formals; } Render;

int projected_control(V *n) {
    if (is_node(n,N_TraceProperty)) return 1;
    if (!is_node(n,N_Directive)) return 0;
    V *k=get(n,"keywords"); Str a=svrf_text(svrf_at(k,0)),b=svrf_text(svrf_at(k,1)),c=svrf_text(svrf_at(k,2));
    return (equals(a,"VIRTUAL") && equals(b,"CONNECT")) || (equals(b,"CASE") && (equals(a,"LAYOUT") || equals(a,"SOURCE"))) ||
           (equals(a,"LVS") && ((equals(b,"COMPARE") && equals(c,"CASE")) || (equals(b,"CELL") && equals(c,"LIST") && svrf_count(k)==3)));
}
InstanceText *instance_text_new(Doc *d) {
    InstanceText *s=alloc_mem(d,sizeof(*s)); *s=(InstanceText){.d=d}; return s;
}
int configuration_has_formals(Doc *d,V *statement,V *definition) {
    V *params=get(definition,"params");
    if (!svrf_count(params)) return 0;
    Span span=svrf_value_span(statement); Token *tokens; size_t count,bad; int found=0;
    Temp *mem=lex(d,span.begin,span.end.byte,1,&tokens,&count,&bad);
    for (size_t i=0;i<count && !found;i++) if (tokens[i].tag==T_ID) {
        Str key=upper(d,sub((Str){d->src,d->size},tokens[i].a.byte,tokens[i].b.byte));
        for (size_t j=0;j<svrf_count(params);j++) if (equal(key,svrf_text(svrf_at(params,j)))) { found=1; break; }
    }
    temp_drop(d,mem);
    return found;
}
MacroArg *instance_formal(ConfigCall *call,Str key) {
    if (call) for (size_t i=0;i<call->n;i++) if (equal(key,call->args[i].formal)) return &call->args[i];
    return NULL;
}
static size_t bucket(V *node,size_t cap) { return ((size_t)(uintptr_t)node>>4)&(cap-1); }
static Template *recipe(InstanceText *s,V *n) {
    Doc *d=s->d;
    if (s->n>=s->slots) {
        size_t cap=s->slots ? doubled(d,s->slots,sizeof(Template *)) : 32;
        Template **table=alloc_array(d,cap,sizeof(*table)); memset(table,0,cap*sizeof(*table));
        for (size_t i=0;i<s->slots;i++) for (Template *t=s->table[i],*next;t;t=next) {
            size_t b=bucket(t->node,cap); next=t->next; t->next=table[b]; table[b]=t;
        }
        s->table=table; s->slots=cap;
    }
    Template **slot=s->table+bucket(n,s->slots);
    for (Template *t=*slot;t;t=t->next) if (t->node==n) return t;
    Span span=svrf_value_span(n); Template *t=alloc_mem(d,sizeof(*t));
    *t=(Template){.next=*slot,.node=n,.source=svrf_source(d,span)}; *slot=t; s->n++;
    size_t count,bad; Token *tokens; Temp *mem=lex(d,span.begin,span.end.byte,1,&tokens,&count,&bad);
    t->pieces=alloc_array(d,count,sizeof(*t->pieces));
    for (size_t i=0;i<count;i++) {
        Token *tok=&tokens[i]; int local=tok->tag==T_STR;
        if (!local && tok->tag!=T_ID) continue;
        size_t a=tok->a.byte-span.begin.byte,b=tok->b.byte-span.begin.byte;
        Str key=sub(t->source,a,b);
        if (local) {
            key=decoded(d,key);
            if (key.size<=7 || !raw_word_is(sub(key,0,6),"LOCAL(") || key.data[key.size-1]!=')') continue;
            key=sub(key,6,key.size-1);
        }
        t->pieces[t->n++]=(Piece){a,b,upper(d,key),local};
    }
    temp_drop(d,mem); return t;
}
static char up(char x) { return x>='a' && x<='z' ? (char)(x-'a'+'A') : x; }
static int contains(Str text,Str key) {
    for (size_t i=0;i<text.size && key.size<=text.size-i;i++) {
        size_t j=0; while (j<key.size && up(text.data[i+j])==key.data[j]) j++;
        if (j==key.size) return 1;
    }
    return 0;
}
static Str local_name(InstanceText *s,ConfigCall *call,Str key) {
    static const char digits[]="0123456789abcdef";
    if (!s->prefix.size) {
        s->prefix=lit("__SVRF_CALL_LOCAL_");
        while (contains((Str){s->d->src,s->d->size},s->prefix)) s->prefix=join(s->d,s->prefix,lit("_"));
    }
    char id[48]; snprintf(id,sizeof(id),"%zu_",call->serial);
    if (key.size>(SIZE_MAX-1)/2) longjmp(s->d->failure,SVRF_NO_MEMORY);
    char *hex=alloc_mem(s->d,2*key.size+1);
    for (size_t i=0;i<key.size;i++) {
        unsigned char c=(unsigned char)key.data[i]; hex[2*i]=digits[c>>4]; hex[2*i+1]=digits[c&15];
    }
    hex[2*key.size]='"';
    return join(s->d,join(s->d,lit("\""),s->prefix),
                join(s->d,(Str){id,strlen(id)},(Str){hex,2*key.size+1}));
}
typedef struct { Piece p; Str value; V *site; } Replacement;
static Render render(InstanceText *s,V *n,ConfigCall *call) {
    Template *t=recipe(s,n); Render out={.text=t->source}; Replacement *items=NULL;
    size_t size=t->source.size;
    for (size_t i=0;i<t->n;i++) {
        Piece p=t->pieces[i]; MacroArg *arg=p.local ? NULL : instance_formal(call,p.key);
        if (!arg && !p.local) continue;
        if (arg) out.has_formals=1;
        if (!items) items=alloc_array(s->d,t->n,sizeof(*items));
        Str value=arg ? arg->text : local_name(s,call,p.key);
        size-=p.b-p.a; if (value.size>SIZE_MAX-size) longjmp(s->d->failure,SVRF_NO_MEMORY);
        size+=value.size; items[out.count++]=(Replacement){p,value,arg ? arg->site : call->site};
    }
    if (!out.count) return out;
    char *buf=alloc_mem(s->d,size ? size : 1); size_t old=0,at=0;
    out.origins=alloc_array(s->d,out.count,sizeof(*out.origins));
    for (size_t i=0;i<out.count;i++) {
        Replacement x=items[i]; size_t gap=x.p.a-old;
        if (gap) memcpy(buf+at,t->source.data+old,gap);
        at+=gap; out.origins[i]=(Origin){at,at+x.value.size,x.site};
        if (x.value.size) memcpy(buf+at,x.value.data,x.value.size);
        at+=x.value.size; old=x.p.b;
    }
    if (old<t->source.size) memcpy(buf+at,t->source.data+old,t->source.size-old);
    out.text=(Str){buf,size}; return out;
}
static int bound_number(void *ctx,V *ref,double *number) {
    MacroArg *arg=instance_formal(ctx,svrf_text(get(ref,"name")));
    if (!arg || !arg->known) return 0;
    *number=arg->number; return 1;
}
MacroArg instance_argument(InstanceText *s,V *arg,ConfigCall *outer) {
    if (outer && is_node(arg,N_LayerRef)) {
        MacroArg *f=instance_formal(outer,svrf_text(get(arg,"name"))); if (f) return *f;
    }
    Render x=outer ? render(s,arg,outer) : (Render){.text=svrf_source(s->d,svrf_value_span(arg))};
    V *site=x.count ? x.origins[0].site : outer ? outer->site : arg;
    MacroArg result={.text=x.text,.site=site};
    if (is_node(arg,N_NumberLiteral)) result.known=known_scalar(s->d,arg,&result.number);
    else if (!is_node(arg,N_LayerRef) && !is_node(arg,N_StringLiteral)) {
        V *expr=get(arg,"expression");
        if (!is_node(arg,N_MacroNumericArgument)) {
            if (!signed_macro_literal(s->d,arg)) return (MacroArg){0};
            expr=arg;
        }
        if (!known_scalar_using(s->d,expr,&result.number,bound_number,outer)) return (MacroArg){0};
        result.known=1;
        char buf[64]; int n=snprintf(buf,sizeof(buf),"%.17g",result.number);
        if (n>0 && (size_t)n<sizeof(buf)) {
            char *v=alloc_mem(s->d,(size_t)n); memcpy(v,buf,(size_t)n); result.text=(Str){v,(size_t)n};
        }
    }
    return result;
}
static V *origin(Render *x,Span span,V *fallback) {
    for (size_t i=0;i<x->count;i++) {
        Origin o=x->origins[i];
        if (o.a<span.end.byte && span.begin.byte<o.b) return o.site;
    }
    return fallback;
}
static Str retained(Doc *d,Str s) {
    if (!s.size) return lit("");
    char *v=alloc_mem(d,s.size); memcpy(v,s.data,s.size); return (Str){v,s.size};
}
typedef struct Import { struct Import *parent; V *old,**to; size_t n,i; } Import;
static V *import_statement(Doc *d,V *n,Render *x,V *fallback,int borrowed) {
    V *answer=NULL; Import root={.old=n,.to=&answer,.n=1},*work=&root;
    while (work) {
        if (work->i==work->n) { work=work->parent; continue; }
        size_t i=work->i++; V *v=work==&root ? n : work->old->type==SVRF_NODE ? ((Node *)work->old)->fields[i] : ((List *)work->old)->items[i];
        V **target=work->to+i,**items=NULL; size_t count=0; svrf_type kind=svrf_typeof(v);
        if (kind==SVRF_NULL || kind==SVRF_BOOL) { *target=v; continue; }
        Span span=svrf_value_span(origin(x,svrf_value_span(v),fallback));
        if (kind==SVRF_NODE) {
            Kind k=((Node *)v)->kind;
            *target=node(d,k,span); items=((Node *)*target)->fields; count=field_counts[k];
        } else if (kind==SVRF_ARRAY) {
            *target=list(d); List *a=(List *)*target; count=((List *)v)->n;
            if (count) { a->items=items=alloc_array(d,count,sizeof(*items)); a->n=a->cap=count; }
        } else {
            Atom *a=(Atom *)v; Str s=borrowed ? a->s : retained(d,a->s);
            *target=kind==SVRF_NUMBER ? numv(d,s) : a->quoted ? quotedv(d,s) : strv(d,s);
            if (a->located) *target=locate_scalar(d,*target,span);
        }
        if (count) { Import *next=alloc_mem(d,sizeof(*next)); *next=(Import){work,v,items,count,0}; work=next; }
    }
    return answer;
}
V *instance_statement(InstanceText *s,V *n,ConfigCall *call,V **invalid,int *local_check) {
    Render x=render(s,n,call);
    *local_check=x.has_formals;
    if (!x.count) return import_statement(s->d,n,&x,call->site,1);
    Doc *d=s->d; svrf_options opts={.max_nesting=d->options.max_nesting};
    Temp *owner=temp_new(d);
    svrf_status rc=svrf_parse(x.text.data,x.text.size,&opts,&owner->document);
    if (rc==SVRF_NO_MEMORY) longjmp(d->failure,rc);
    Doc *unit=owner->document;
    V *rows=get(unit ? unit->root : NULL,"statements"),*stmt=(V *)svrf_at(rows,0),*answer=NULL;
    if (rc!=SVRF_OK || !unit || unit->nd || svrf_count(rows)!=1 || !projected_control(stmt)) {
        *invalid=unit && unit->nd ? origin(&x,unit->diag[0].span,call->site) : call->site;
    } else answer=import_statement(d,stmt,&x,call->site,0);
    temp_drop(d,owner);
    return answer;
}
