#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum {
    K_SPACE=1, K_SPACEX, K_SPACEY, K_SPACEXY, K_EDGE, K_DEANGLED, K_INTERIOR,
    K_INSIDE, K_OUTSIDE, K_EXTEND, K_BY, K_BEVEL, K_ALL, K_KEEP45, K_NONE
};
static const char *const keys[]={
    "SPACE","SPACEX","SPACEY","SPACEXY","EDGE","DEANGLED","INTERIOR",
    "INSIDE","OUTSIDE","EXTEND","BY","BEVEL","ALL","KEEP45","NONE","WRAP","SPACEGROUP",NULL
};
static const char *const by[]={"BY",NULL};

int dfm_spec_spacegroup_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"SPEC") && equals(svrf_text(svrf_at(words,2)),"FILL") &&
           equals(svrf_text(svrf_at(words,3)),"SPACEGROUP");
}

static int infix(const Parser *p,size_t i,const char *const fields[]) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_field_infix(&view,fields);
}

static int peek(const Parser *p) {
    size_t i=nonl(p,p->i);
    int k=measure_key(p,i,keys);
    return k && !infix(p,i,k<=K_SPACEXY ? by : keys) ? k : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end,"BY") && !measure_key(p,nonl(p,end+1),by) &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    int distance=tag==T_NUM || (i && measure_key(p,i-1,by));
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
        infix(p,i,distance ? keys : by)) return 1;
    /* INSIDE and OUTSIDE can also start independent layer operations. */
    int k=measure_key(p,i,keys);
    if ((k==K_INSIDE || k==K_OUTSIDE) && measure_key(p,nonl(p,i+1),keys)==K_BY) return 0;
    return tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i);
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static size_t take_key(Parser *p,int k) {
    size_t i=nonl(p,p->i);
    if (peek(p)!=k)
        issue(p,i,join(p->d,join(p->d,lit("Expected "),lit(keys[k-1])),lit(" in DFM SPEC FILL SPACEGROUP")));
    p->i=i+1;
    return i;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static size_t checked_end(Parser *p,size_t i) {
    size_t end=i+1;
    if (i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR)) {
        while (at(p,end,":") || at(p,end,"::")) {
            if (!part(p,end+1)) issue(p,end,lit("Incomplete qualified name"));
            end+=2;
        }
    }
    return end;
}

static V *reference_value(Parser *p,size_t i,size_t end) {
    p->i=end;
    Str id=pack(p,i,end,0,1,1);
    V *name_value=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",name_value,i);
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

static void distances(Parser *p,V *out,const char *word,int count) {
    for (int j=0;j<count;j++) {
        size_t i=nonl(p,p->i),name_tail=checked_end(p,i);
        size_t end=measure_scalar_end(p,i,reserved);
        /* The scalar parser can consume arithmetic operators on a continuation row. */
        while (end<p->limit && p->t[end].tag==T_NL) {
            size_t op=nonl(p,end);
            if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
            end=measure_scalar_end(p,nonl(p,op+1),reserved);
        }
        if (end==SIZE_MAX)
            issue(p,i,join(p->d,lit(word),lit(" requires a numeric value")));
        if (end==name_tail && end>i+1) {
            add(p->d,out,reference_value(p,i,end));
            continue;
        }
        int quoted=0;
        for (size_t m=i+1;m<end;m++) {
            quoted|=p->t[m].tag==T_STR;
            if ((p->t[m].tag==T_STR || measure_key(p,m,keys)) && !at(p,m-1,":") && !at(p,m-1,"::"))
                issue(p,i,join(p->d,lit(word),lit(" requires a numeric value")));
        }
        V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,word,"a numeric value");
        if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
        add(p->d,out,value);
    }
}

static void option(Parser *p,V *out,int k,int count) {
    size_t i=take_key(p,k);
    const char *word=keys[k-1];
    V *values=list(p->d);
    if (k==K_INSIDE || k==K_OUTSIDE || k==K_EXTEND) {
        take_key(p,K_BY);
        word=k==K_INSIDE ? "INSIDE BY" : k==K_OUTSIDE ? "OUTSIDE BY" : "EXTEND BY";
    }
    if (k==K_DEANGLED) {
        int mode=peek(p);
        if (mode<K_ALL || mode>K_NONE)
            issue(p,nonl(p,p->i),lit("Expected ALL, KEEP45 or NONE after DEANGLED"));
        option(p,values,mode,0);
    } else distances(p,values,word,count);
    add(p->d,out,measure_option(p,word,values,i));
}

static V *spacing_rule(Parser *p,int k) {
    size_t i=take_key(p,k);
    V *values=list(p->d);
    const char *word=keys[k-1];
    int width=k==K_SPACEXY ? 2 : 1;
    if (k==K_SPACE && peek(p)==K_BEVEL) {
        option(p,values,K_BEVEL,1);
        distances(p,values,word,1);
    } else {
        int edge=(k==K_SPACE || k==K_SPACEXY) && peek(p)==K_EDGE;
        if (edge) option(p,values,K_EDGE,0);
        if (width==2 && peek(p)==K_DEANGLED) option(p,values,K_DEANGLED,0);
        if (peek(p)==K_INTERIOR) option(p,values,K_INTERIOR,0);
        if (edge && peek(p)==K_INSIDE) {
            option(p,values,K_INSIDE,width);
            option(p,values,K_OUTSIDE,width);
        } else {
            if (width==2 && peek(p)==K_EXTEND) option(p,values,K_EXTEND,1);
            distances(p,values,word,width);
        }
    }
    size_t j=nonl(p,p->i),end=checked_end(p,j);
    if (measure_key(p,j,keys) || boundary(p,j) || (p->t[j].tag==T_STR && !spelling(p,j).size) ||
        (!part(p,j) && !at(p,j,"(") && !at(p,j,"$")))
        issue(p,j,join(p->d,lit(word),lit(" requires a spacing layer")));
    V *input;
    if (p->t[j].tag==T_ID || end>j+1) input=reference_value(p,j,end);
    else {
        input=measure_arg(p,keys,LAYER,50,0,word,"a spacing layer");
        if (is_node(input,N_StringLiteral) && !svrf_text(get(input,"value")).size)
            issue(p,j,join(p->d,lit(word),lit(" requires a spacing layer")));
        if (is_node(input,N_LayerRef)) {
            Str id=svrf_text(get(input,"name"));
            for (int m=0;keys[m];m++) if (equals(id,keys[m]))
                issue(p,j,join(p->d,lit(word),lit(" requires a spacing layer")));
        }
    }
    add(p->d,values,input);
    return measure_option(p,word,values,i);
}

void parse_dfm_spec_spacegroup(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (i>=p->limit || p->t[i].tag!=T_STR || !spelling(p,i).size || boundary(p,i))
        issue(p,i,lit("Expected a nonempty quoted space group name"));
    p->i=i+1;
    add(p->d,args,measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i));
    int k;
    while ((k=peek(p))>=K_SPACE && k<=K_SPACEXY) add(p->d,args,spacing_rule(p,k));
    i=nonl(p,p->i);
    if (svrf_count(args)==1 || !boundary(p,i))
        issue(p,i,lit("Expected a spacing rule in DFM SPEC FILL SPACEGROUP"));
    p->window=outer;
}

static void check_value(Doc *d,V *value,int xy,int bevel,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    /* Check literals directly and evaluate expressions once the scope is available. */
    if (visit) {
        visit(ctx,value);
        if (is_node(value,N_NumberLiteral)) return;
    } else if (!is_node(value,N_NumberLiteral)) return;
    double x;
    if (!checked_scalar(d,value,&x,lookup,ctx)) return;
    if (bevel) {
        if (x<=0 || !is_integer(x) || !integral_operand(d,value,lookup,ctx))
            diagnostic(d,"semantic.dfm_spacegroup.bevel",lit("BEVEL requires a positive integer"),
                       SVRF_ERROR,svrf_value_span(value));
    } else if (x<0 || (!xy && x==0)) {
        diagnostic(d,"semantic.dfm_spacegroup.distance",
                   lit(xy ? "SPACEXY requires nonnegative distances" : "Spacing must be positive"),
                   SVRF_ERROR,svrf_value_span(value));
    }
}

void validate_dfm_spec_spacegroup_scalars(Doc *d,V *n,ScalarLookup lookup,GridLookup layer,
                                         void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *rule=(V *)svrf_at(args,i),*values=get(rule,"arguments"),*interior=NULL;
        int xy=equals(svrf_text(get(rule,"kind")),"SPACEXY"),edge=0;
        size_t count=svrf_count(values);
        for (size_t j=0;j+1<count;j++) {
            V *item=(V *)svrf_at(values,j);
            if (!is_node(item,N_GeometryOption)) {
                check_value(d,item,xy,0,lookup,visit,ctx);
                continue;
            }
            Str key=svrf_text(get(item,"kind"));
            if (equals(key,"EDGE")) edge=1;
            if (equals(key,"INTERIOR")) interior=item;
            if (equals(key,"DEANGLED")) continue;
            V *nested=get(item,"arguments");
            for (size_t m=0;m<svrf_count(nested);m++)
                check_value(d,(V *)svrf_at(nested,m),xy,equals(key,"BEVEL"),lookup,visit,ctx);
        }
        if (!layer || !count) continue;
        V *input=(V *)svrf_at(values,count-1);
        GridKind type=layer(ctx,input);
        if (type==GRID_ERROR || type==GRID_INVALID)
            diagnostic(d,"semantic.dfm_spacegroup.layer",lit("Expected a polygon or edge layer"),
                       SVRF_ERROR,svrf_value_span(input));
        else if (type==GRID_EDGE && interior && !edge)
            diagnostic(d,"semantic.dfm_spacegroup.interior",lit("INTERIOR requires a polygon layer or EDGE"),
                       SVRF_ERROR,svrf_value_span(interior));
    }
}

void validate_dfm_spec_spacegroup(Doc *d,V *n,int kind) {
    (void)kind;
    validate_dfm_spec_spacegroup_scalars(d,n,NULL,NULL,NULL,NULL);
}
