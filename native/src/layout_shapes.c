#include "measurement_fields.h"
#include "result_files.h"
#include "typed_directives.h"
#include <math.h>

int layout_shapes_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    Str first=svrf_text(svrf_at(keys,0));
    if (svrf_count(keys)==1) {
        const V *first_arg=svrf_at(svrf_field(n,"arguments"),0);
        if (first_arg && svrf_typeof(first_arg)!=SVRF_NODE) return 0;
        return equals(first,"POLYGON") ? LS_POLYGON : equals(first,"TEXT") ? LS_TEXT : 0;
    }
    if (svrf_count(keys)==2 && equals(first,"LAYOUT")) {
        Str second=svrf_text(svrf_at(keys,1));
        return equals(second,"POLYGON") ? LS_LAYOUT_POLYGON : equals(second,"TEXT") ? LS_LAYOUT_TEXT : 0;
    }
    if (svrf_count(keys)!=4 || !equals(svrf_text(svrf_at(keys,0)),"LAYOUT") ||
        !equals(svrf_text(svrf_at(keys,1)),"CLONE") || !equals(svrf_text(svrf_at(keys,2)),"BY")) return 0;
    Str mode=svrf_text(svrf_at(keys,3));
    return equals(mode,"LAYER") ? LS_CLONE_LAYER : equals(mode,"POLYGON") ? LS_CLONE_POLYGON : 0;
}

static size_t local_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

enum FieldPosition { MORE_FIELDS, FINAL_FIELD, OPTIONAL_FIELDS, COMPLETE_FIELDS };

static int shape_postfix(const Parser *p,size_t op,enum FieldPosition position) {
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    size_t next=nonl(p,op+1);
    static const char *const by[]={"BY",NULL},*const text[]={"TEXT",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,next,by);
    if (at(p,op,"WITH")) return position==COMPLETE_FIELDS && measure_key(p,next,text);
    return (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && has(p,next,F_COMPARISON_SYMBOLS);
}

static int boundary(const Parser *p,size_t i,enum FieldPosition position) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    /* A comparison or BY needs the preceding input. WITH TEXT can also be
       a prefix after an optional type, cell or additional clone layer. */
    if (position!=MORE_FIELDS && (part(p,i) || at(p,i,"(")) &&
        shape_postfix(p,measure_atom_end(p,i),position)) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    /* A dangling qualifier must not borrow a name from the next definition. */
    size_t end=local_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) ||
        (p->t[i].tag==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    Parser view=*p;
    view.i=i;
    /* A prefix operation with its own inputs does not take the required layer or set. */
    return next_layer_infix(&view) &&
           !(position==FINAL_FIELD && prefix_operation(p,measure_atom_end(p,i)));
}

static int field_boundary(const Parser *p,size_t i,int kind,size_t n,size_t layer) {
    if (kind==LS_POLYGON || kind==LS_CLONE_POLYGON)
        return boundary(p,i,n<4 ? MORE_FIELDS : n%2 ? COMPLETE_FIELDS : FINAL_FIELD);
    if (n<=layer) return boundary(p,i,n==layer ? FINAL_FIELD : MORE_FIELDS);
    /* After the optional type, a bare number cannot be a cell name. */
    if (kind==LS_TEXT || at(p,i,"(") ||
        (kind!=LS_CLONE_LAYER && n>layer+1 && i<p->limit && p->t[i].tag==T_NUM))
        return boundary(p,i,COMPLETE_FIELDS);
    return boundary(p,i,OPTIONAL_FIELDS);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,COMPLETE_FIELDS)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) end=stop-1;
        }
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *shape_field(Parser *p,size_t i,int layers) {
    Tag tag=p->t[i].tag;
    /* Read a signed literal without binding the next field as a subtraction. */
    if (tag==T_NUM || at(p,i,"+") || at(p,i,"-")) {
        size_t j=tag==T_NUM ? i : nonl(p,i+1);
        if (j>=p->limit || p->t[j].tag!=T_NUM || (i!=j && boundary(p,j,FINAL_FIELD)))
            issue(p,i,"Expected a signed number");
        p->i=j+1;
        Str digits=raw(p,j);
        V *value=numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),digits) : digits);
        return measure_item(p,N_NumberLiteral,"value",value,i);
    }
    if (tag!=T_ID && !(layers && tag==T_STR))
        issue(p,i,layers ? "Expected an original layer" : "Expected a coordinate or clone set");
    size_t end=local_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name");
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated quoted name");
    p->i=end;
    if (tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    V *name=spelled_str(p->d,pack(p,i,end,0,1,1),pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",name,i);
}

static V *label(Parser *p,size_t i) {
    Tag tag=p->t[i].tag;
    if (tag==T_STR) {
        if (!closed_quoted_field(raw(p,i))) issue(p,i,"Unterminated name");
        p->i=i+1;
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    }
    if (tag!=T_ID && tag!=T_NUM && !at(p,i,"*") && !at(p,i,"$") && !at(p,i,"?"))
        issue(p,i,"Expected a text or cell name");
    p->i=compact_field_end(p,i,0);
    if (at(p,p->i-1,":") || at(p,p->i-1,"::")) issue(p,p->i-1,"Incomplete name");
    return measure_item(p,N_TraceName,"name",strv(p->d,svrf_source(p->d,range(p,i,p->i))),i);
}

static int label_before_coordinates(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_ID || at(p,i,"POLYGON") || field_definition(p,i)) return 0;
    size_t j=nonl(p,i+1);
    for (int k=0;k<2;k++) {
        if (at(p,j,"+") || at(p,j,"-")) j=nonl(p,j+1);
        if (j>=p->limit || p->t[j].tag!=T_NUM) return 0;
        j=nonl(p,j+1);
    }
    return part(p,j) && !boundary(p,j,MORE_FIELDS);
}

static void parse_shape(Parser *p,V *args,int kind) {
    size_t i=nonl(p,p->i),layer=3;
    int text=kind==LS_TEXT || kind==LS_LAYOUT_TEXT;
    if (kind==LS_LAYOUT_POLYGON) {
        if (boundary(p,i,MORE_FIELDS) || p->t[i].tag!=T_NUM) issue(p,i,"Expected a polygon vertex count");
        V *count=shape_field(p,i,0);
        Str digits=raw(p,i);
        double value=0;
        if (memchr(digits.data,'.',digits.size) || memchr(digits.data,'e',digits.size) ||
            memchr(digits.data,'E',digits.size) || !known_scalar(p->d,count,&value) || value<2 || value>(double)p->limit)
            issue(p,i,"Expected an integer vertex count of at least two");
        layer=1+2*(size_t)value;
        add(p->d,args,count);
        i=nonl(p,p->i);
    }
    size_t first=i;
    while (!field_boundary(p,i,kind,svrf_count(args),layer) ||
           (text && !svrf_count(args) && label_before_coordinates(p,i))) {
        size_t n=svrf_count(args);
        int number=p->t[i].tag==T_NUM || at(p,i,"+") || at(p,i,"-");
        V *field;
        if (kind==LS_POLYGON) {
            if (n && is_node(svrf_at(args,n-1),N_StringLiteral))
                issue(p,i,"Expected a coordinate before the polygon layer");
            field=shape_field(p,i,1);
        } else if (text && !n && (kind==LS_LAYOUT_TEXT || !number)) field=label(p,i);
        else if (n<=layer) field=shape_field(p,i,n==layer);
        else if (kind==LS_TEXT || n>layer+2 || (n==layer+2 && !is_node(svrf_at(args,n-1),N_NumberLiteral))) {
            issue(p,i,"Unexpected field after layout object");
            return;
        } else if (n==layer+1 && number) field=shape_field(p,i,0);
        else {
            if (number) issue(p,i,"Quote a numeric cell name");
            field=label(p,i);
        }
        add(p->d,args,field);
        i=nonl(p,p->i);
    }
    size_t n=svrf_count(args);
    if (kind==LS_TEXT && n==2) {
        /* A two-field TEXT statement erases text at the given coordinates. */
        if (!is_node(svrf_at(args,0),N_NumberLiteral)) {
            size_t stop=p->i;
            ((List *)args)->items[0]=shape_field(p,first,0);
            if (p->t[nonl(p,p->i)].a.byte!=svrf_node_span(svrf_at(args,1)).begin.byte)
                issue(p,first,"Expected a numeric coordinate");
            p->i=stop;
        }
    } else if (kind!=LS_POLYGON && n<=layer) issue(p,i,"Expected coordinate pairs and an original layer");
    else if (kind==LS_TEXT && is_node(svrf_at(args,0),N_NumberLiteral)) {
        if (p->t[first].tag!=T_NUM) issue(p,first,"Quote a signed numeric label");
        size_t stop=p->i;
        ((List *)args)->items[0]=label(p,first);
        p->i=stop;
    }
}

void parse_layout_shapes(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    if (kind!=LS_CLONE_LAYER && kind!=LS_CLONE_POLYGON) {
        parse_shape(p,args,kind);
        p->window=outer;
        return;
    }
    size_t i=nonl(p,p->i),last=i;
    while (!field_boundary(p,i,kind,svrf_count(args),0)) {
        last=i;
        add(p->d,args,shape_field(p,i,kind==LS_CLONE_LAYER));
        i=nonl(p,p->i);
    }
    size_t count=svrf_count(args);
    if (kind==LS_CLONE_LAYER) {
        if (!count) issue(p,i,"LAYOUT CLONE BY LAYER requires an original layer");
    } else {
        if (count<5 || count%2==0) issue(p,i,"Expected at least two coordinate pairs followed by a clone set");
        if (!is_node(svrf_at(args,count-1),N_NumberLiteral)) issue(p,last,"Expected a constant clone set number");
    }
    p->window=outer;
}

static void invalid(Doc *d,const V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_layout_shapes(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (kind==LS_CLONE_LAYER) {
        for (size_t i=0;i<count;i++) {
            const V *layer=svrf_at(args,i);
            if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
                invalid(d,layer,"semantic.layout_clone.layer_name","Expected a nonempty original layer name");
        }
    } else if (kind==LS_CLONE_POLYGON) {
        V *set=(V *)svrf_at(args,count-1);
        double x;
        if (!known_scalar(d,set,&x) || x<0 || !is_integer(x) || !integral_literal(d,set))
            invalid(d,set,"semantic.layout_clone.set","Expected a nonnegative integer clone set");
    } else if (kind==LS_POLYGON && (count<5 || !(count%2))) {
        invalid(d,n,"semantic.directive.polygon_coordinates","Expected coordinate pairs followed by a layer");
    } else if (kind==LS_LAYOUT_TEXT || (kind==LS_TEXT && count>2)) {
        const V *item=svrf_at(args,0);
        Str name=svrf_text(svrf_field(item,is_node(item,N_TraceName) ? "name" : "value"));
        size_t length=0;
        for (size_t i=0;i<name.size;i++) length+=((unsigned char)name.data[i]&0xc0)!=0x80;
        if (!length || (kind==LS_LAYOUT_TEXT && (length>16383 || memchr(name.data,'\n',name.size) ||
                                                memchr(name.data,'\r',name.size))))
            invalid(d,item,"semantic.layout_shape.label","Invalid text label");
    }
}

static V *lookup_field(Doc *d,int kind,V *item) {
    if (kind!=LS_POLYGON || !is_node(item,N_LayerRef)) return item;
    /* A quoted lookup keeps keyword-like names mandatory without changing the AST. */
    V *ref=node(d,N_StringLiteral,svrf_node_span(item));
    field(ref,"value",get(item,"name"));
    return ref;
}

V *validate_layout_shape_fields(Doc *d,V *n,int kind,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    size_t len=svrf_count(args);
    if (kind==LS_POLYGON && (len<5 || !(len%2))) return NULL;
    int clone=kind==LS_CLONE_POLYGON;
    size_t start=0,end=len-1;
    if (kind==LS_LAYOUT_POLYGON) {
        double vertices;
        if (!known_scalar(d,(V *)svrf_at(args,0),&vertices) || vertices>(double)len) return NULL;
        start=1;
        end=1+2*(size_t)vertices;
    } else if (kind==LS_TEXT || kind==LS_LAYOUT_TEXT) {
        start=len==2 ? 0 : 1;
        end=start+2;
    }
    V *layer=clone ? NULL : (V *)svrf_at(args,end);
    if (is_node(layer,N_StringLiteral) && !svrf_text(svrf_field(layer,"value")).size)
        invalid(d,layer,"semantic.layout_shape.layer_name","Expected a nonempty original layer name");
    for (size_t i=end+1;i<len;i++) {
        V *field=(V *)svrf_at(args,i);
        if (is_node(field,N_NumberLiteral)) {
            double x;
            if (!known_scalar(d,field,&x) || !is_integer(fabs(x)) || !integral_literal(d,field) ||
                (kind==LS_LAYOUT_TEXT && x<0))
                invalid(d,field,"semantic.layout_shape.type","Invalid text type or polygon datatype");
        } else if (is_node(field,N_StringLiteral) && !svrf_text(svrf_field(field,"value")).size)
            invalid(d,field,"semantic.layout_shape.cell","Expected a nonempty cell name");
    }
    size_t count=end-start;
    double rectangle[4];
    double *xy=count<=4 ? rectangle : alloc_array(d,count,sizeof(*xy));
    for (size_t i=0;i<count;i++) {
        V *field=(V *)svrf_at(args,start+i);
        visit(ctx,lookup_field(d,kind,field));
        if (!known_scalar_using(d,field,xy+i,lookup,ctx)) {
            xy[i]=NAN;
            if (is_node(field,N_NumberLiteral))
                invalid(d,field,clone ? "semantic.layout_clone.coordinate" : "semantic.layout_shape.coordinate",
                        "Expected a numeric coordinate");
        }
    }
    if (count==2) return layer;
    if (count==4) {
        for (size_t i=2;i<4;i++) {
            if (xy[i]<=xy[i-2]) {
                invalid(d,svrf_at(args,start+i),clone ? "semantic.layout_clone.rectangle" : "semantic.directive.polygon_rectangle",
                        "Expected the upper-right corner after the lower-left corner");
                break;
            }
        }
    } else if (invalid_substitute_ring(d,xy,count))
        invalid(d,svrf_at(args,start),clone ? "semantic.layout_clone.polygon" : "semantic.layout_shape.polygon",
                "Coordinates must form a simple polygon");
    return lookup_field(d,kind,layer);
}
