#include "directive_scalars.h"
#include "layer_fields.h"

static const char *const flags[]={"PRIMARY","ALL",NULL};
static const char *const ignore[]={"IGNORE",NULL},*const none[]={NULL};
static const char *const expected="Expected PRIMARY, ALL or a depth";

int text_control_head(const V *n) {
    const V *k=svrf_field(n,"keywords");
    size_t count=svrf_count(k);
    if (count<2 || count>5) return 0;
    Str a=svrf_text(svrf_at(k,0)),b=svrf_text(svrf_at(k,1));
    if (equals(a,"TEXT") && count==2)
        return equals(b,"LAYER") ? TC_LAYER : equals(b,"DEPTH") ? TC_DEPTH : 0;
    if (equals(a,"PORT")) {
        if (count==2 && equals(b,"DEPTH")) return TC_DEPTH;
        if (count<3 || !equals(b,"LAYER")) return 0;
        Str c=svrf_text(svrf_at(k,2));
        if (count==3 && (equals(c,"TEXT") || equals(c,"POLYGON"))) return TC_LAYER;
        if (count==4 && equals(c,"MERGED") && equals(svrf_text(svrf_at(k,3)),"POLYGON")) return TC_LAYER;
    }
    if (count==4 && equals(a,"DRC") && equals(b,"MAP") && equals(svrf_text(svrf_at(k,2)),"TEXT")) {
        Str tail=svrf_text(svrf_at(k,3));
        return equals(tail,"LAYER") ? TC_MAP_LAYER : equals(tail,"DEPTH") ? TC_DEPTH : 0;
    }
    if (count==5 && equals(a,"LVS") && equals(b,"BLACK") && equals(svrf_text(svrf_at(k,2)),"BOX") &&
        equals(svrf_text(svrf_at(k,3)),"PORT") && equals(svrf_text(svrf_at(k,4)),"DEPTH")) return TC_DEPTH;
    return 0;
}

static int operator_word(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
           (has(p,i,F_INFIX_BP|PREFIX_FLAGS) || at(p,i,"WITH") || at(p,i,"BY") || at(p,i,"MASK"));
}

static int depth_boundary(const Parser *p,size_t i) {
    /* A complete prefix operation after a group has both its own inputs. */
    if (at(p,i,"(")) return scalar_boundary(p,i,1);
    if (at(p,i,"$") && i+1<p->limit && p->t[i].b.byte!=p->t[i+1].a.byte)
        return layer_field_boundary(p,i+1,0);
    return layer_field_boundary(p,i,1);
}

static int reserved(const Parser *p,size_t i) {
    return depth_boundary(p,i) || measure_key(p,i,flags) || operator_word(p,i);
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

static V *depth_value(Parser *p,size_t i,const char *op) {
    size_t name_stop=i;
    if (p->t[i].tag==T_ID || p->t[i].tag==T_STR) {
        name_stop=layer_field_end(p,i);
        if (at(p,name_stop,":") || at(p,name_stop,"::"))
            layer_field_issue(p,name_stop,"Incomplete qualified name");
    }
    size_t end=measure_scalar_end(p,i,reserved);
    /* Check operator-led continuations before the expression parser claims a command as the RHS. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t j=nonl(p,end);
        if (!has(p,j,F_ARITHMETIC_BP) || at(p,j,"&&") || at(p,j,"||")) break;
        end=measure_scalar_end(p,nonl(p,j+1),reserved);
    }
    if (end==name_stop && end>i+1) return layer_field_operand(p,i,0);
    if (end==SIZE_MAX || p->t[i].tag==T_STR) layer_field_issue(p,i,expected);
    p->i=i;
    /* A malformed group must not absorb the next same-line statement. */
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=end;
    V *value=measure_arg(p,flags,SCALAR,35,MEASURE_NUMERIC,op,"PRIMARY, ALL or a depth");
    p->recovery_stop=previous;
    for (size_t j=i+1;j<end;j++) {
        if (p->t[j].tag!=T_STR) continue;
        if (svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
        break;
    }
    return value;
}

static int list_boundary(const Parser *p,size_t i,int allow_postfix);

static void depth(Parser *p,V *n,const char *op) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    if (depth_boundary(p,i)) layer_field_issue(p,i,expected);
    int flag=measure_key(p,i,flags);
    if (flag) {
        p->i=i+1;
        add(d,get(n,"keywords"),strv(d,lit(flags[flag-1])));
    } else add(d,get(n,"arguments"),depth_value(p,i,op));
    i=nonl(p,p->i);
    if (!layer_field_boundary(p,i,0) && !list_boundary(p,i,1))
        layer_field_issue(p,i,"Unexpected field after hierarchy depth");
}

static int list_boundary(const Parser *p,size_t i,int allow_postfix) {
    int stop=layer_field_boundary(p,i,1);
    if (!allow_postfix) return stop;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || field_definition(p,op)) return stop;
    size_t j=nonl(p,op+1);
    if (at(p,j,":") || at(p,j,"::")) return stop;
    if (stop) {
        /* AND layer > n and NOT AREA layer > n already have their own input. */
        if ((!at(p,op,"AND") && !at(p,op,"NOT")) || (op==i+1 && field_starts_statement(p,i))) return 1;
        if (at(p,op,"NOT")) {
            if (!has(p,j,F_MEASUREMENT_OPS) || at(p,j+1,":") || at(p,j+1,"::") || field_definition(p,j))
                return 1;
            j=nonl(p,j+1);
        }
        size_t end=measure_atom_end(p,j);
        return end>=p->limit || !has(p,end,F_COMPARISON_SYMBOLS);
    }
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
    if (at(p,op,"NET") && j<p->limit && p->t[j].tag==T_STR)
        return layer_field_boundary(p,nonl(p,j+1),1);
    if (at(p,op,"WITH") && measure_key(p,j,width)) j=nonl(p,j+1);
    else if (!has(p,op,F_MEASUREMENT_OPS) && !at(p,op,"AND")) return 0;
    return has(p,j,F_COMPARISON_SYMBOLS);
}

static size_t layer_list(Parser *p,V *args,const char *const keys[],int polygon) {
    size_t i;
    while (!list_boundary(p,i=nonl(p,p->i),polygon)) {
        if (measure_key(p,i,keys)) return i;
        if ((p->t[i].tag==T_ID || p->t[i].tag==T_STR) && (at(p,i+1,":") || at(p,i+1,"::"))) {
            add(p->d,args,layer_field_operand(p,i,0));
            continue;
        }
        int sign=at(p,i,"+") || at(p,i,"-");
        if (operator_word(p,i) || (sign && layer_field_boundary(p,nonl(p,i+1),1)) ||
            (!part(p,i) && !at(p,i,"(") && !at(p,i,"$") && !sign))
            layer_field_issue(p,i,"Expected an original layer");
        p->i=i;
        add(p->d,args,expr(p,50,sign ? SCALAR : LAYER));
    }
    return SIZE_MAX;
}

void parse_text_control(Parser *p,V *n,int kind,const char *op) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    if (kind==TC_DEPTH) depth(p,n,op);
    else {
        Doc *d=p->d;
        V *args=get(n,"arguments");
        const char *const *keys=kind==TC_MAP_LAYER ? ignore : none;
        int polygon=!strcmp(op,"PORT LAYER POLYGON") || !strcmp(op,"PORT LAYER MERGED POLYGON");
        size_t i=layer_list(p,args,keys,polygon);
        if (i!=SIZE_MAX) {
            p->i=i+1;
            V *ignored=list(d);
            size_t j=layer_list(p,ignored,keys,0);
            if (j!=SIZE_MAX) layer_field_issue(p,j,"Repeated IGNORE in DRC MAP TEXT LAYER");
            if (!svrf_count(ignored))
                layer_field_issue(p,nonl(p,p->i),"DRC MAP TEXT LAYER IGNORE requires an original layer");
            add(d,args,measure_option(p,"IGNORE",ignored,i));
        } else if (!svrf_count(args)) {
            p->window.claimed=p->recovery_stop=nonl(p,p->i);
            syntax_at(p,p->recovery_stop,join(d,lit(op),lit(" requires an original layer")));
        }
    }
    p->window=outer;
}
