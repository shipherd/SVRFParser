#include "measurement_fields.h"
#include "typed_directives.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { K_SHEET=1, K_WIDTH, K_RHO, K_THICKNESS, K_SPACE, K_DRAWN_WIDTH, K_VALUE };
static const char *const keys[]={"SHEET","WIDTH","RHO","THICKNESS","SPACE","DRAWN_WIDTH","VALUE",NULL};

int parasitic_variation_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==2 && equals(svrf_text(svrf_at(words,0)),"PARASITIC") &&
           equals(svrf_text(svrf_at(words,1)),"VARIATION");
}

static int infix(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_field_infix(&view,keys);
}

static int boundary(const Parser *p,size_t i,int operand) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i))) return 1;
    size_t op;
    if (at(p,i,"(")) {
        op=measure_atom_end(p,i);
        if (op>=p->limit || !has(p,op,F_INFIX_BP) || at(p,op+1,":") || at(p,op+1,"::") ||
            field_definition(p,op)) return 0;
    } else if (infix(p,i)) op=name_end(p,i);
    else return 0;
    if (operand && field_starts_statement(p,op)) {
        size_t right=measure_atom_end(p,nonl(p,op+1));
        if (right<p->limit && measure_atom_end(p,right)!=SIZE_MAX && !field_starts_statement(p,right)) return 0;
    }
    return 1;
}

static size_t dangling(const Parser *p,size_t i) {
    if (part(p,i))
        for (size_t j=nonl(p,i+1);at(p,j,":") || at(p,j,"::");j=nonl(p,j+2))
            if (!part(p,j+1)) return j;
    return SIZE_MAX;
}

static void issue(Parser *p,size_t i,Str message,int braced) {
    size_t end=i;
    for (;;) {
        size_t sep=dangling(p,end);
        if (sep!=SIZE_MAX) end=sep;
        else if (boundary(p,end,0)) {
            if (braced && at(p,end,"}")) end++;
            break;
        } else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *name_field(Parser *p,size_t i,size_t end) {
    p->i=end;
    Str id=pack(p,i,end,0,1,1);
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,id),i);
    V *value=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i,1);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static int arithmetic(const Parser *p,size_t i,int positional) {
    return at(p,i,"*") || at(p,i,"/") || at(p,i,"%") || at(p,i,"^") ||
           (!positional && (at(p,i,"+") || at(p,i,"-")));
}

static V *scalar_field(Parser *p,int key,int braced) {
    size_t i=nonl(p,p->i),sep=dangling(p,i);
    if (sep!=SIZE_MAX) issue(p,sep,lit("Expected a qualified name"),braced);
    /* A sign separates the two positional coefficients. */
    int positional=key==K_THICKNESS;
    if (i<p->limit && p->t[i].tag==T_NUM && !arithmetic(p,nonl(p,i+1),positional) && !boundary(p,i,1)) {
        p->i=i+1;
        return measure_item(p,N_NumberLiteral,"value",numv(p->d,raw(p,i)),i);
    }
    if (positional && i<p->limit && p->t[i].tag==T_ID && !reserved(p,i)) {
        size_t stop=name_end(p,i);
        if (at(p,stop,"+") || at(p,stop,"-")) return name_field(p,i,stop);
    }
    const char *word=keys[key-1];
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!arithmetic(p,op,positional)) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(word),lit(" requires a numeric value")),braced);
    if (p->t[i].tag==T_ID && end==name_end(p,i)) return name_field(p,i,end);
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") && !at(p,j-1,"::") && reserved(p,j))
            issue(p,i,join(p->d,lit(word),lit(" requires a numeric value")),braced);
    }
    V *value=measure_arg(p,keys,SCALAR,positional ? 36 : 35,MEASURE_NUMERIC,word,"a numeric value");
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static void table(Parser *p,V *fields,int braced) {
    Doc *d=p->d;
    size_t i;
    do {
        for (int key=K_SPACE;key<=K_VALUE;key++) {
            i=nonl(p,p->i);
            const char *word=keys[key-1];
            if (measure_key(p,i,keys)!=key || infix(p,i))
                issue(p,i,join(d,join(d,lit("Expected "),lit(word)),lit(" in PARASITIC VARIATION")),braced);
            p->i=i+1;
            V *values=list(d);
            if (key==K_VALUE) add(d,values,scalar_field(p,key,braced));
            else {
                size_t j=nonl(p,p->i);
                while (has(p,j,F_COMPARISON_SYMBOLS)) {
                    p->i=j+1;
                    V *value=scalar_field(p,key,braced);
                    V *bound=node(d,N_Constraint,range(p,j,p->i));
                    field(bound,"op",strv(d,raw(p,j)));
                    field(bound,"value",value);
                    add(d,values,bound);
                    j=nonl(p,p->i);
                }
                if (!svrf_count(values)) issue(p,j,join(d,lit("Expected an interval after "),lit(word)),braced);
            }
            add(d,fields,measure_option(p,word,values,i));
        }
        i=nonl(p,p->i);
    } while (measure_key(p,i,keys)==K_SPACE && !infix(p,i));
    if (braced) {
        if (!at(p,i,"}")) issue(p,i,lit("Expected '}' after variation table"),1);
        p->i=i+1;
    }
}

void parse_parasitic_variation(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i),sep=dangling(p,i);
    if (sep!=SIZE_MAX) issue(p,sep,lit("Expected a qualified name"),0);
    if (boundary(p,i,0)) {
        p->window=outer;
        return;
    }
    if ((p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || measure_key(p,i,keys))
        issue(p,i,lit("Expected a variation layer"),0);
    add(p->d,args,name_field(p,i,name_end(p,i)));
    i=nonl(p,p->i);
    int key=measure_key(p,i,keys),braced=0;
    size_t opening=i<p->limit ? nonl(p,i+1) : i;
    /* A braced table property otherwise looks like a named rule. */
    if (!key && i<p->limit && p->t[i].tag==T_ID && at(p,opening,"{")) {
        size_t first=nonl(p,opening+1);
        if (first>=p->limit || p->t[first].tag==T_END || at(p,first,"}") || !boundary(p,first,0)) {
            for (int k=K_SHEET;k<=K_RHO;k++)
                if (at(p,i,keys[k-1])) { key=k; braced=1; break; }
        }
    }
    if (!key || key>K_THICKNESS || (!braced && infix(p,i)))
        issue(p,i,lit("Expected SHEET, WIDTH, RHO or THICKNESS"),0);
    p->i=braced ? opening+1 : i+1;
    V *values=list(p->d);
    if (key==K_THICKNESS) {
        add(p->d,values,scalar_field(p,key,0));
        add(p->d,values,scalar_field(p,key,0));
    } else table(p,values,braced);
    add(p->d,args,measure_option(p,keys[key-1],values,i));
    i=nonl(p,p->i);
    if (!boundary(p,i,0)) issue(p,i,join(p->d,lit("Unexpected field after "),lit(command)),0);
    p->window=outer;
}

static void invalid(Doc *d,V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_parasitic_variation(Doc *d,V *n,int kind) {
    (void)kind;
    V *layer=(V *)svrf_at(get(n,"arguments"),0);
    if (!layer)
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a variation layer"),SVRF_ERROR,svrf_node_span(n));
    else if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size)
        invalid(d,layer,"Expected a nonempty layer name");
}

typedef struct { double x; int side; } Endpoint;
typedef struct { Endpoint low,high; } Interval;
typedef struct { Interval space,width; V *site; } Row;
typedef struct { Doc *d; ScalarLookup lookup; void (*visit)(void *,V *); void *ctx; } Scalars;

static int number(Scalars *s,V *v,double *out) {
    s->visit(s->ctx,v);
    return checked_scalar(s->d,v,out,s->lookup,s->ctx);
}

/* At an equal endpoint, open upper < closed < open lower. */
static int compare(Endpoint a,Endpoint b) {
    return a.x<b.x ? -1 : a.x>b.x ? 1 : a.side-b.side;
}

static int interval(Scalars *s,V *option,Interval *out) {
    V *values=get(option,"arguments"),*c=NULL;
    int sides=0,known=1;
    *out=(Interval){{0,1},{INFINITY,0}};
    for (size_t i=0;i<svrf_count(values);i++) {
        c=(V *)svrf_at(values,i);
        double x;
        int resolved=number(s,get(c,"value"),&x);
        Str op=svrf_text(get(c,"op"));
        int side=equals(op,">") || equals(op,">=") ? 1 : 2;
        if (equals(op,"==") || equals(op,"!=") || (sides&side)) {
            diagnostic(s->d,"semantic.pex.variation_interval",lit("Expected one lower or upper bound per side"),
                       SVRF_ERROR,svrf_value_span(c));
            known=0;
        } else if (!resolved) known=0;
        else if (x<0 || (x==0 && !equals(op,">"))) {
            invalid(s->d,c,"Expected a positive variation threshold");
            known=0;
        } else if (side==1) out->low=(Endpoint){x,equals(op,">")};
        else out->high=(Endpoint){x,-equals(op,"<")};
        sides|=side;
    }
    if (known && compare(out->low,out->high)>=0) {
        diagnostic(s->d,"semantic.pex.variation_interval",lit("Expected a nonempty, nonsingleton interval"),
                   SVRF_ERROR,svrf_value_span(c));
        return 0;
    }
    return known;
}

static int compare_rows(const void *a,const void *b) {
    const Row *x=a,*y=b;
    int cmp=compare(x->space.low,y->space.low);
    if (cmp) return cmp;
    size_t left=svrf_node_span(x->site).begin.byte,right=svrf_node_span(y->site).begin.byte;
    return (left>right)-(left<right);
}

static void overlap(Doc *d,Row *rows,size_t count) {
    if (count<2) return;
    size_t k=1;
    while (k<count && !compare(rows[0].space.low,rows[k].space.low)) k++;
    if (k==count) {
        for (size_t i=0;i<count;i++) {
            Interval space=rows[i].space;
            rows[i].space=rows[i].width;
            rows[i].width=space;
        }
    }
    qsort(rows,count,sizeof(*rows),compare_rows);
    for (size_t i=0;i<count;i++) {
        const Row *a=rows+i;
        for (size_t j=i+1;j<count;j++) {
            const Row *b=rows+j;
            if (compare(a->space.high,b->space.low)<0) break;
            if (compare(a->width.low,b->width.high)<=0 && compare(b->width.low,a->width.high)<=0) {
                Span left=svrf_node_span(a->site),right=svrf_node_span(b->site);
                diagnostic(d,"semantic.pex.variation_overlap",lit("Overlapping variation rules"),SVRF_ERROR,
                           left.begin.byte>right.begin.byte ? left : right);
                return;
            }
        }
    }
}

void validate_parasitic_variation_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *prop=(V *)svrf_at(get(n,"arguments"),1);
    if (!prop) return;
    Scalars s={d,lookup,visit,ctx};
    V *fields=get(prop,"arguments");
    Str key=svrf_text(get(prop,"kind"));
    double x;
    if (equals(key,"THICKNESS")) {
        for (size_t i=0;i<svrf_count(fields);i++) number(&s,(V *)svrf_at(fields,i),&x);
        return;
    }
    size_t count=0;
    Row *rows=alloc_array(d,svrf_count(fields)/3,sizeof(*rows));
    for (size_t i=0;i+2<svrf_count(fields);i+=3) {
        Row *row=rows+count;
        row->site=(V *)svrf_at(fields,i);
        int space=interval(&s,row->site,&row->space);
        int width=interval(&s,(V *)svrf_at(fields,i+1),&row->width);
        if (space && width) count++;
        V *value=(V *)svrf_at(svrf_field(svrf_at(fields,i+2),"arguments"),0);
        if (number(&s,value,&x) && equals(key,"SHEET") && x<0)
            invalid(d,value,"SHEET value must be nonnegative");
    }
    overlap(d,rows,count);
}

typedef struct Model {
    struct Model *next;
    Str name;
    PPPath *paths;
} Model;
typedef struct { PPIndex *guards; Model **buckets; size_t capacity; } Models;

/* Legacy resistance directives retain the components of a qualified name separately. */
static Str model_name(Doc *d,V *args) {
    const V *first=svrf_at(args,0);
    if (svrf_typeof(first)!=SVRF_STRING) return (Str){0};
    size_t end=1,size=svrf_text(first).size;
    while (end+1<svrf_count(args)) {
        const V *sep=svrf_at(args,end),*part_value=svrf_at(args,end+1);
        if (svrf_typeof(sep)!=SVRF_STRING || ((const Atom *)sep)->quoted ||
            (!equals(svrf_text(sep),":") && !equals(svrf_text(sep),"::")) ||
            (svrf_typeof(part_value)!=SVRF_STRING && svrf_typeof(part_value)!=SVRF_NUMBER)) break;
        size+=svrf_text(sep).size+svrf_text(part_value).size;
        end+=2;
    }
    if (end==1) return upper(d,svrf_text(first));
    char *buf=alloc_mem(d,size);
    size=0;
    for (size_t i=0;i<end;i++) {
        Str text=svrf_text(svrf_at(args,i));
        memcpy(buf+size,text.data,text.size);
        size+=text.size;
    }
    return upper(d,(Str){buf,size});
}

static Model **model_slot(Models *models,Str id) {
    Model **slot=&models->buckets[str_hash(id)%models->capacity];
    while (*slot && !equal((*slot)->name,id)) slot=&(*slot)->next;
    return slot;
}

static void collect_model(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    V *words=get(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"RESISTANCE")) return;
    Str kind=svrf_text(svrf_at(words,1));
    if (!equals(kind,"SHEET") && !equals(kind,"RHO")) return;
    Str id=model_name(d,get(n,"arguments"));
    if (!id.size) return;
    Models *models=ctx;
    Model **slot=model_slot(models,id);
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(Model){.name=id};
    }
    pp_remember(models->guards,&(*slot)->paths,region);
}

static void check_model(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !parasitic_variation_head(n)) return;
    V *layer=(V *)svrf_at(get(n,"arguments"),0);
    if (!layer) return;
    Str id=upper(d,svrf_text(get(layer,is_node(layer,N_StringLiteral) ? "value" : "name")));
    if (!id.size) return;
    Models *models=ctx;
    Model *model=*model_slot(models,id);
    int level=model ? pp_coverage(models->guards,model->paths,region) : 0;
    if (level<2) result_config_note(d,layer,"semantic.pex.variation_model",
                                    "Variation requires a layer resistance model",level==0);
}

void check_parasitic_variation(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Models models={.guards=guards,.capacity=svrf_count(statements)+64};
    models.buckets=alloc_array(d,models.capacity,sizeof(*models.buckets));
    memset(models.buckets,0,models.capacity*sizeof(*models.buckets));
    pp_visit_configuration(d,statements,guards,root,collect_model,&models);
    pp_visit_configuration(d,statements,guards,root,check_model,&models);
}
