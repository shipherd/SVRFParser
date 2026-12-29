#include "measurement_fields.h"

static const char op_name[]="DFM TRANSFORM";
enum { ROTATION=1, CENTER, FLIPX, FLIPY, INPLACE, CLUSTER, CENTROID };
static const char *const keys[]={"ROTATION","CENTER","FLIPX","FLIPY","INPLACE","CLUSTER","CENTROID",NULL};

static int take_key(Parser *p,int wanted) {
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    int key=measure_key(&view,i,keys);
    if (!key || (wanted && key!=wanted) || measure_next_infix(p,op_name,NULL)) return 0;
    claim_token(p,&view,i); p->i=i+1;
    return key;
}

static void claim_rows(Parser *p) {
    /* Include only subsequent option rows, never a definition or infix line. */
    Parser view; operation_lookahead(p,&view);
    size_t end=line_end(&view,p->i),next=nonl(&view,end);
    while (measure_key(&view,next,keys) && !infix_line(&view,next)) {
        end=line_end(&view,next);
        next=nonl(&view,end);
    }
    p->window.claimed=end;
}

static void issue(Parser *p,const char *message,size_t i) {
    claim_rows(p);
    measure_issue(p,lit(message),i);
}

static int reserved(const Parser *p,size_t i) {
    return i<p->limit && (p->t[i].tag==T_STR || measure_key(p,i,keys));
}

static int valid_layer(V *value) {
    if (is_node(value,N_NumberLiteral)) {
        Str digits=layer_digits(svrf_text(get(value,"value")));
        return digits.size && in_layer_range(digits);
    }
    if (is_node(value,N_StringLiteral)) return svrf_text(get(value,"value")).size!=0;
    if (is_node(value,N_UnaryOp) || is_node(value,N_BinaryOp) || is_node(value,N_ConstrainedExpr))
        return dimensional_implicit(value);
    return 1;
}

static svrf_visit check_numeric(void *ctx,const V *v) {
    if (is_node(v,N_ConstrainedExpr) || is_node(v,N_StringLiteral) || dimensional_implicit(v)) {
        *(int *)ctx=1;
        return SVRF_STOP;
    }
    return SVRF_VISIT_CHILDREN;
}

static V *argument(Parser *p,int owner,int first_coord) {
    const char *name=owner ? keys[owner-1] : op_name;
    int layer=!owner || owner==CLUSTER;
    const char *label=layer ? "a layer" : owner==ROTATION ? "an angle or property" : "a numeric value";
    Parser view; operation_lookahead(p,&view);
    size_t i=nonl(&view,p->i);
    if (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i;
        reject_bracket_field(p,lit(name));
    }
    if (at(&view,i,"(")) {
        size_t end=measure_atom_end(&view,i);
        if (end==SIZE_MAX) {
            claim_token(p,&view,i); p->i=i;
            issue(p,"Expected ) after DFM TRANSFORM argument",i);
        }
        /* Keep a missing operand inside the transform's row recovery. */
        size_t last=end-2;
        while (view.t[last].tag==T_NL) last--;
        if (!layer && (last==i || has(&view,last,F_ARITHMETIC_BP))) {
            claim_token(p,&view,i); p->i=end-1;
            issue(p,"Expected a numeric value before )",p->i);
        }
    }
    measure_next_infix(p,name,label);
    if (measure_key(&view,i,keys)) {
        claim_token(p,&view,i); p->i=i;
        issue(p,"Missing DFM TRANSFORM argument",i);
    }
    if (i==p->i && part(&view,i) && !field_definition(&view,i)) claim_token(p,&view,i);
    if (layer) {
        if (at(&view,i,"+") || at(&view,i,"-")) {
            claim_token(p,&view,i); p->i=i;
            issue(p,"Expected a DFM TRANSFORM layer",i);
        }
        V *value=measure_arg(p,keys,LAYER,50,0,name,label);
        if (!valid_layer(value)) issue(p,"Expected a DFM TRANSFORM layer",i);
        return value;
    }
    if (i<view.limit && view.t[i].tag==T_STR && !field_definition(&view,i)) {
        Str property=spelling(&view,i);
        claim_token(p,&view,i); p->i=i+1;
        if (owner!=ROTATION || !property.size) issue(p,"Invalid DFM TRANSFORM string argument",i);
        return measure_item(p,N_DfmPropertyLabel,"name",strv(p->d,property),i);
    }
    size_t end=measure_scalar_end(&view,i,reserved);
    if (end==SIZE_MAX) {
        /* A wrapped, unfinished sum belongs to this field, not a new statement. */
        if (i<view.limit && !field_definition(&view,i) && !field_starts_statement(&view,i)) {
            claim_token(p,&view,i); p->i=i;
        }
        issue(p,"Expected a numeric DFM TRANSFORM argument",i);
    }
    int bp=35;
    if (first_coord) {
        /* Keep a sign for y if parsing x as a sum would leave no second coordinate. */
        size_t j=nonl(&view,end);
        if (j>=view.limit || reserved(&view,j) || field_definition(&view,j) || field_starts_statement(&view,j) ||
            (j!=end && infix_line(&view,j)) || measure_atom_end(&view,j)==SIZE_MAX) bp=36;
    }
    V *value=measure_arg(p,keys,SCALAR,bp,MEASURE_NUMERIC,name,label);
    if (!is_node(value,N_NumberLiteral)) {
        int invalid=0;
        svrf_status status=svrf_walk(value,check_numeric,&invalid);
        if (status!=SVRF_OK) longjmp(p->d->failure,status);
        if (invalid) issue(p,"Expected a numeric DFM TRANSFORM argument",i);
    }
    return value;
}

void dfm_transform(Parser *p,V *op) {
    Doc *d=p->d;
    V *mods=get(op,"modifiers");
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    measure_resume_before_field(p,1,keys);
    add(d,get(op,"operands"),argument(p,0,0));
    int property_angle=0,center=0;
    if (take_key(p,ROTATION)) {
        size_t start=p->i-1;
        V *args=list(d),*angle=argument(p,ROTATION,0);
        property_angle=is_node(angle,N_DfmPropertyLabel);
        add(d,args,angle);
        center=take_key(p,CENTER);
        if (center) {
            size_t i=p->i-1;
            if (property_angle) issue(p,"A rotation property cannot have CENTER",i);
            V *coords=list(d);
            add(d,coords,argument(p,CENTER,1));
            add(d,coords,argument(p,CENTER,0));
            add(d,args,measure_option(p,"CENTER",coords,i));
        }
        add(d,mods,measure_option(p,"ROTATION",args,start));
    }
    for (int k=FLIPX;k<=FLIPY;k++) {
        if (!take_key(p,k)) continue;
        size_t start=p->i-1;
        V *args=list(d);
        add(d,args,argument(p,k,0));
        add(d,mods,measure_option(p,keys[k-1],args,start));
    }
    if (take_key(p,INPLACE)) {
        size_t start=p->i-1;
        if (center) issue(p,"CENTER cannot be combined with INPLACE",start);
        V *args=list(d);
        if (take_key(p,CLUSTER) || take_key(p,CENTROID)) {
            size_t i=p->i-1;
            V *layers=list(d);
            int cluster=at(p,i,"CLUSTER");
            if (cluster) add(d,layers,argument(p,CLUSTER,0));
            add(d,args,measure_option(p,cluster ? "CLUSTER" : "CENTROID",layers,i));
        }
        add(d,mods,measure_option(p,"INPLACE",args,start));
    } else if (property_angle) issue(p,"A rotation property requires INPLACE",SIZE_MAX);
    if (take_key(p,0)) issue(p,"Unexpected or repeated DFM TRANSFORM option",p->i-1);
    Parser view; operation_lookahead(p,&view);
    if (has(&view,p->i,F_COMPARISON_SYMBOLS)) issue(p,"Unexpected constraint after DFM TRANSFORM",p->i);
    if (has(&view,p->i,F_ARITHMETIC_BP)) issue(p,"Unexpected arithmetic after DFM TRANSFORM",p->i);
    if (at(&view,p->i,"[")) reject_bracket_field(p,lit(op_name));
    size_t claimed=p->window.claimed;
    if (part(&view,p->i) || at(&view,p->i,"(") || at(&view,p->i,"$")) claim_rows(p);
    measure_no_extra_field(p,op_name);
    p->window.claimed=claimed;
    measure_resume(p);
}
