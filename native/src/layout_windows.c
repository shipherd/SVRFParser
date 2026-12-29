#include "layer_fields.h"

enum { LIST=1, HALO, OVER, HIER, PRESERVE, BY, PRIMARY, ORIGINAL, OCCUPIED };
static const char *const keys[]={"LIST","HALO","OVER","HIER","PRESERVE","BY","PRIMARY","ORIGINAL","OCCUPIED",NULL};
static const char *const layer_word[]={"LAYER",NULL},*const no_keys[]={NULL};

int layout_window_head(const V *n) {
    const V *k=svrf_field(n,"keywords");
    if (svrf_count(k)!=3 || !equals(svrf_text(svrf_at(k,0)),"LAYOUT")) return 0;
    Str word=svrf_text(svrf_at(k,1)),type=svrf_text(svrf_at(k,2));
    if (equals(type,"CELL")) return equals(word,"WINDOW") ? CW_WINDOW : equals(word,"WINDEL") ? CW_WINDEL : 0;
    if (equals(type,"LAYER")) return equals(word,"WINDOW") ? LW_WINDOW : equals(word,"WINDEL") ? LW_WINDEL : 0;
    return 0;
}

/* A complete multiword command cannot supply a missing scalar operand. */
static int window_command(const Parser *p,size_t i) {
    size_t end;
    return manual_at(p,i,&end) && end>i+1;
}

static int window_layer_stop(const Parser *p) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    return next_layer_infix(p) || ((at(&view,i,"+") || at(&view,i,"-")) &&
           window_command(&view,nonl(&view,i+1)));
}

static void window_issue(Parser *p,const Parser *view,size_t i,const char *message) {
    p->limit=view->limit;
    layer_field_issue(p,i,message);
}

/* BY looks like an infix operator to the generic wrapped-field guard. */
static int before_by_layer(const Parser *p,const Parser *view,size_t i) {
    if (i==p->i) return 0;
    size_t end=measure_atom_end(view,i);
    return end!=SIZE_MAX && measure_key(view,end,keys)==BY &&
           measure_key(view,nonl(view,end+1),layer_word);
}

static int window_key(const Parser *p,const Parser *view,size_t i) {
    int k=measure_key(view,i,keys);
    return k && i!=p->i && next_layer_infix(p) ? 0 : k;
}

static V *window_field(Parser *p,int role,int optional) {
    Parser view; size_t i=field_peek(p,&view);
    if (!optional && at(&view,i,"[")) window_issue(p,&view,i,"Expected a window name");
    if ((optional || i!=p->i) && next_field_infix(p,optional ? keys : no_keys)) return NULL;
    if (i<view.limit && view.t[i].tag==T_ID && before_by_layer(p,&view,i)) {
        claim_token(p,&view,i); p->i=i;
    }
    V *value=cell_field(p,keys,role);
    if (value && role==CELL_LAYER_NAME && p->i==i+1) {
        if (view.t[i].tag==T_NUM) measure_issue(p,lit("Expected a layer name, not a layer number"),i);
        if (at(&view,i,"$")) measure_issue(p,lit("Expected a layer variable name after $"),i);
    }
    return value;
}

static int take_keyword(Parser *p,int key,size_t *start) {
    Parser view; size_t i=field_peek(p,&view);
    if (window_key(p,&view,i)!=key) return 0;
    claim_token(p,&view,i); p->i=i+1;
    if (start) *start=i;
    return 1;
}

void parse_layout_window(Parser *p,V *n,int kind) {
    Doc *d=p->d; V *args=get(n,"arguments"),*v=NULL; Parser view;
    size_t i=field_peek(p,&view);
    if (kind==LW_WINDOW || kind==LW_WINDEL) {
        const char *name=kind==LW_WINDOW ? "LAYOUT WINDOW LAYER" : "LAYOUT WINDEL LAYER";
        original_layer_list(p,args,no_keys,window_layer_stop);
        size_t tail=field_peek(p,&view);
        if (at(&view,tail,"+") || at(&view,tail,"-") || (!svrf_count(args) && at(&view,tail,"[")))
            window_issue(p,&view,tail,"Expected an original layer");
        if (!svrf_count(args)) {
            measure_next_infix(p,name,"an original layer");
            measure_issue(p,join(d,lit(name),lit(" requires an original layer")),i);
        }
        for (size_t k=0;k<svrf_count(args);k++) {
            const V *layer=svrf_at(args,k);
            if (is_node(layer,N_StringLiteral) && !cell_list_value(layer).size) {
                size_t begin=svrf_node_span(layer).begin.byte;
                while (i<p->i && p->t[i].a.byte<begin) i++;
                p->window.ceiling=p->limit;
                measure_issue(p,lit("Expected a nonempty original layer name"),i);
            }
        }
        return;
    }
    const char *op=kind==CW_WINDEL ? "LAYOUT WINDEL CELL" : "LAYOUT WINDOW CELL";
    if (take_keyword(p,LIST,NULL)) {
        size_t j=field_peek(p,&view); V *items=list(d);
        if (at(&view,j,"$") || !(v=window_field(p,CELL_LIST_NAME,0)))
            measure_issue(p,lit("LIST requires a literal cell list name"),j);
        add(d,items,v); add(d,args,measure_option(p,"LIST",items,i));
    } else {
        while ((v=window_field(p,CELL_PATTERN,svrf_count(args)!=0))) add(d,args,v);
        if (!svrf_count(args)) measure_issue(p,join(d,lit(op),lit(" requires a cell name or LIST")),i);
    }
    for (;;) {
        i=field_peek(p,&view); int k=window_key(p,&view,i);
        if (!k) {
            if (window_field(p,CELL_PATTERN,1)) measure_issue(p,lit("Unexpected extra window field"),i);
            return;
        }
        claim_token(p,&view,i); p->i=i+1;
        const char *key=keys[k-1]; V *items=list(d); size_t j;
        if (k==HIER && kind==CW_WINDEL) {
            if (take_keyword(p,PRESERVE,&j)) {
                V *layers=list(d);
                while ((v=window_field(p,CELL_LAYER_NAME,svrf_count(layers)!=0))) add(d,layers,v);
                if (!svrf_count(layers)) measure_issue(p,lit("HIER PRESERVE requires an original layer"),SIZE_MAX);
                add(d,items,measure_option(p,"PRESERVE",layers,j));
            }
        } else if (k==BY) {
            j=field_peek(p,&view);
            if (!measure_key(&view,j,layer_word) || (j!=p->i && next_layer_infix(p)))
                measure_issue(p,lit("Expected LAYER after BY"),j);
            claim_token(p,&view,j); p->i=j+1;
            if (!(v=window_field(p,CELL_LAYER_NAME,0))) measure_issue(p,lit("BY LAYER requires a named layer"),SIZE_MAX);
            add(d,items,v); key="BY LAYER";
            if (take_keyword(p,PRIMARY,&j)) add(d,items,measure_option(p,"PRIMARY",list(d),j));
        } else if (k==ORIGINAL) {
            if (take_keyword(p,OCCUPIED,NULL)) key="ORIGINAL OCCUPIED";
        } else if (k==HALO) {
            if (kind==CW_WINDOW && take_keyword(p,OVER,NULL)) key="HALO OVER";
            j=field_peek(p,&view);
            if ((j<view.limit && view.t[j].tag==T_STR) || measure_scalar_end(&view,j,window_command)==SIZE_MAX)
                window_issue(p,&view,j,"Expected a numeric HALO distance");
            int guard=before_by_layer(p,&view,j) ? 0 : MEASURE_KEEP_NEXT;
            add(d,items,measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|guard,key,"a distance"));
        } else {
            measure_issue(p,join(d,join(d,lit("Unexpected "),lit(key)),join(d,lit(" in "),lit(op))),i);
        }
        add(d,args,measure_option(p,key,items,i));
    }
}
