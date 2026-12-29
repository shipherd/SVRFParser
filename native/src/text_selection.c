#include "measurement_fields.h"

enum { NONE, PRIMARY, DEPTH, CASE_OPTION, UNIQUE_OPTION, INSIDE };
static const char *const heads[]={"PRIMARY","DEPTH","CASE","UNIQUE","INSIDE",NULL};
static const char *const names[]={NULL,"PRIMARY ONLY","DEPTH","CASE SENSITIVE","UNIQUE","INSIDE OF CELL"};
static const int order[]={-1,0,0,1,2,3};

static size_t peek(const Parser *p,Parser *v) {
    operation_lookahead(p,v); return nonl(v,p->i);
}
static int inside_cell(const Parser *v,size_t i) {
    size_t j=nonl(v,i+1), k=nonl(v,j+1);
    return at(v,i,"INSIDE") && at(v,j,"OF") && at(v,k,"CELL") &&
           !at(v,k+1,":") && !at(v,k+1,"::") && !field_definition(v,k);
}
static int next_infix(const Parser *v,size_t i) {
    return infix_line(v,i) && !(part(v,i) && inside_cell(v,nonl(v,name_end(v,i))));
}
static int option(Parser *p,const Parser *v,size_t i) {
    if (!has(v,i,F_TEXT_MODIFIER)) return NONE;
    int k=measure_key(v,i,heads);
    if (!k || (k==INSIDE && !inside_cell(v,i)) || (i!=p->i && next_infix(v,i))) return NONE;
    return k;
}
static int complete_field(Parser *p,const Parser *v,size_t i) {
    int k=option(p,v,i);
    if (!k || k==UNIQUE_OPTION || k==INSIDE) return k;
    size_t j=nonl(v,i+1);
    if (k==DEPTH) return has(v,j,F_COMPARISON_SYMBOLS) ? k : NONE;
    return at(v,j,k==PRIMARY ? "ONLY" : "SENSITIVE") && !at(v,j+1,":") &&
           !at(v,j+1,"::") && !field_definition(v,j) ? k : NONE;
}
static int text_end(Parser *p,const Parser *v,size_t i) {
    size_t end=i;
    return i>=v->limit || complete_field(p,v,i) || field_definition(v,i) ||
           v->t[i].tag==T_END || v->t[i].tag==T_PP || v->t[i].tag==T_AT || at(v,i,"}") || at(v,i,")") ||
           (i && v->t[i-1].tag==T_NL && (manual_at(v,i,&end) || next_infix(v,i)));
}
static int command_name(Parser *p,const Parser *v,size_t i,int allow_next) {
    if (i>=v->limit || v->t[i].tag!=T_ID) return 0;
    if (at(v,i+1,":") || at(v,i+1,"::")) return 1;
    size_t end=i;
    int compound=at(v,i,"PATH") || at(v,i,"WITH") || at(v,i,"EXPAND") || at(v,i,"CONVEX") || at(v,i,"COINCIDENT");
    if (compound) {
        if (expression_head(v,i,&end)) return 0;
    } else if (!at(v,i,"TRACE") && (!has(v,i,F_DIRECTIVE_HEAD) || has(v,i,PREFIX_FLAGS))) return 0;
    const ManualCommand *match=manual_at(v,i,&end);
    if (!match && !compound) return 1;
    size_t j=nonl(v,i+1);
    if (match && end>i+1) {
        /* A DEPTH comparison or CASE SENSITIVE belongs to the selection,
           unlike a directive such as TEXT DEPTH PRIMARY. */
        int k=complete_field(p,v,j);
        return end==j+1 && (k==DEPTH || k==CASE_OPTION);
    }
    /* A TEXT statement requires two coordinates, not one text layer. */
    if (match && !at(v,i,"TEXT")) return 0;
    return text_end(p,v,j) || (allow_next && part(v,j) && text_end(p,v,nonl(v,name_end(v,j))));
}
static int continues_name(Parser *p,const Parser *v,size_t i,int cell) {
    if (command_name(p,v,i,!cell)) return 1;
    if (i+1>=v->limit || v->t[i+1].tag!=T_NL) return 0;
    size_t end=i;
    if (manual_at(v,i,&end) && end>i+1) return 0;
    size_t j=nonl(v,i+1);
    return complete_field(p,v,j) || (part(v,j) && !field_definition(v,j) && complete_field(p,v,nonl(v,j+1)));
}
static V *text_name(Parser *p,int cell) {
    Parser v; size_t i=peek(p,&v);
    if (i>=v.limit || field_definition(&v,i)) return NULL;
    if (!cell) {
        int k=complete_field(p,&v,i);
        if (k && k!=UNIQUE_OPTION) return NULL;
    }
    if (i!=p->i && (next_infix(&v,i) || (field_starts_statement(&v,i) && !continues_name(p,&v,i,cell)))) return NULL;
    if (cell && (v.t[i].tag==T_ID || v.t[i].tag==T_NUM || at(&v,i,"*"))) {
        size_t end=i+1;
        while (end<v.limit && v.t[end].a.byte==v.t[end-1].b.byte &&
               (v.t[end].tag==T_ID || v.t[end].tag==T_NUM || at(&v,end,"*") || at(&v,end,":") || at(&v,end,"::"))) end++;
        claim_token(p,&v,end-1); p->i=end;
        svrf_span site=range(p,i,end);
        V *n=node(p->d,N_LayerRef,site);
        field(n,"name",strv(p->d,svrf_source(p->d,site))); return n;
    }
    if (!part(&v,i) && !at(&v,i,"$") && (cell || !at(&v,i,"?"))) return NULL;
    claim_token(p,&v,i); p->i=i;
    return filter_name(p,!cell);
}
static V *text_selection_layer(Parser *p,int first) {
    Parser v; size_t i=peek(p,&v);
    if (field_definition(&v,i) || option(p,&v,i)) return NULL;
    int infix=i!=p->i && next_infix(&v,i);
    /* A bare PATH before a selector is a layer, not a PATH LENGTH operation. */
    if (!infix && command_name(p,&v,i,first)) {
        claim_token(p,&v,i); p->i=i;
        return measure_item(p,N_LayerRef,"name",strv(p->d,name(p,0)),i);
    }
    if (first) {
        if (!can_expr(&v,i) || (i!=p->i && field_starts_statement(&v,i))) return NULL;
        claim_token(p,&v,i); p->i=i;
        return expr(p,50,LAYER);
    }
    if (infix) return NULL;
    V *layer=measure_arg(p,heads,LAYER,50,0,"WITH TEXT",NULL);
    size_t end=i;
    if (!layer && i<v.limit && v.t[i].tag==T_ID && !measure_key(&v,i,heads) &&
        complete_field(p,&v,nonl(&v,i+1)) && !manual_at(&v,i,&end)) {
        claim_token(p,&v,i); p->i=i;
        layer=measure_arg(p,heads,LAYER,50,0,"WITH TEXT","a text layer");
    }
    return layer;
}
void parse_text_selection(Parser *p,V *op,V *left) {
    Doc *d=p->d; V *args=get(op,"operands"),*mods=get(op,"modifiers");
    Parser v; size_t i;
    if (!left) left=text_selection_layer(p,1);
    if (left) add(d,args,left);
    if (svrf_count(args)) {
        V *name=text_name(p,0);
        if (name) {
            add(d,args,name);
            V *layer=text_selection_layer(p,0);
            if (layer) add(d,args,layer);
        }
    }
    for (;;) {
        i=peek(p,&v); int k=option(p,&v,i);
        if (!k) break;
        claim_token(p,&v,i); p->i=i+1;
        V *values=list(d);
        if (k==PRIMARY) measure_require(p,"ONLY","PRIMARY");
        else if (k==CASE_OPTION) measure_require(p,"SENSITIVE","CASE");
        else if (k==INSIDE) {
            measure_require(p,"OF","INSIDE"); measure_require(p,"CELL","INSIDE OF");
            V *val=text_name(p,1);
            if (!val) measure_issue(p,lit("INSIDE OF CELL requires a cell name"),SIZE_MAX);
            add(d,values,val);
        } else if (k==DEPTH) {
            measure_bounds(p,values,heads,"DEPTH",1);
            if (!svrf_count(values)) measure_issue(p,lit("DEPTH requires a constraint"),SIZE_MAX);
        }
        add(d,mods,measure_option(p,names[k],values,i));
    }
    measure_resume(p);
}

#define issue(site,code,msg) diagnostic(d,code,lit(msg),SVRF_ERROR,svrf_value_span(site))
void validate_text_selection(Doc *d,V *op,int place_cell) {
    V *args=get(op,"operands"),*mods=get(op,"modifiers");
    unsigned seen=0;
    int highest=-1;
    if (svrf_count(args)<2) issue(op,"semantic.drc.with_text.missing_filter","Text selection requires an input layer and text name");
    else if (is_node(svrf_at(args,1),N_NumberLiteral))
        issue(svrf_at(args,1),"semantic.text_filter.numeric_name","Quote a numeric text name");
    const V *layer=svrf_at(args,2);
    if (is_node(layer,N_UnaryOp) || is_node(layer,N_BinaryOp) || is_node(layer,N_DRCOp) || is_node(layer,N_ConstrainedExpr))
        issue(layer,"semantic.text_filter.text_layer","The text layer must be an original layer or layer set");
    for (size_t i=0;i<svrf_count(mods);i++) {
        V *m=(V *)svrf_at(mods,i);
        if (!is_node(m,N_GeometryOption)) continue;
        int k=1; while (k<=INSIDE && !equals(svrf_text(get(m,"kind")),names[k])) k++;
        if (k>INSIDE) continue;
        if (k==DEPTH && place_cell)
            diagnostic(d,"semantic.text_filter.place_cell",lit("DEPTH cannot be used with LAYOUT PLACE CELL"),
                       place_cell==2 || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(m));
        if (seen&(1u<<k)) issue(m,"semantic.text_filter.duplicate","Repeated text-selection option");
        else if ((k==PRIMARY || k==DEPTH) && (seen&((1u<<PRIMARY)|(1u<<DEPTH))))
            issue(m,"semantic.text_filter.hierarchy","Choose PRIMARY ONLY or DEPTH");
        else if (order[k]<highest) issue(m,"semantic.text_filter.order","Text-selection options are out of order");
        if (k==UNIQUE_OPTION && equals(svrf_text(get(op,"op")),"NOT WITH TEXT"))
            issue(m,"semantic.text_filter.unique","UNIQUE is only available with positive WITH TEXT");
        if (k==INSIDE) {
            V *val=(V *)svrf_at(get(m,"arguments"),0);
            if (is_node(val,N_LayerRef)) {
                Str s=svrf_text(get(val,"name"));
                if (memchr(s.data,'*',s.size)) issue(val,"semantic.text_filter.cell_pattern","Quote a cell wildcard");
            } else if (is_node(val,N_StringLiteral)) {
                Str s=svrf_text(get(val,"value"));
                size_t prefix=s.size && s.data[0]=='/' ? 1 : s.size>1 && s.data[0]=='!' && s.data[1]=='/' ? 2 : 0;
                if (prefix && s.size>prefix && s.data[s.size-1]=='/') {
                    size_t j=s.size-1;
                    while (j>prefix && s.data[j-1]=='\\') j--;
                    if ((s.size-1-j)%2==0)
                        diagnostic(d,"semantic.text_filter.regex_delimiter",lit("A cell regex has no closing slash delimiter"),
                                   d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(val));
                }
            }
        }
        seen|=1u<<k;
        if (order[k]>highest) highest=order[k];
    }
}
