#include "directive_scalars.h"
#include "pp_guards.h"
#include <math.h>

#define ITEM(a,i) ((V *)svrf_at((a),(i)))
enum { BUMP=1, MAG, MAGX, MAGY, PREC, GOLDEN, INPUT_STREAM, AUTO_VALUE };
static const char *const keys[]={"BUMP","MAG","MAGX","MAGY","PREC","GOLDEN","STDIN","AUTO",NULL};
static const char *const secondary_keys[]={"BUMP","MAG","MAGX","MAGY","PREC","GOLDEN","AUTO",NULL};
static const char *const bad="semantic.directive.invalid_value";

static size_t peek(Parser *p,Parser *v) {
    *v=*p;
    if (p->limit==p->window.end) v->limit=p->window.ceiling;
    return nonl(v,p->i);
}
static void take_name_end(Parser *p,const Parser *v,size_t end) { claim_token(p,v,end-1); p->i=end; }
static int key(const Parser *v,size_t i) {
    int k=measure_key(v,i,keys);
    return k && compact_field_end(v,i,1)==i+1 ? k : 0;
}
static int next_expression(const Parser *p,const Parser *v,size_t i) {
    if (infix_line(v,i)) return 1;
    if (i==p->i) return 0;
    size_t end=measure_atom_end(v,i);
    if (end==SIZE_MAX || end<=i || end>=v->limit) return 0;
    return (at(v,end,"?") || at(v,end,"&&") || at(v,end,"||") || has(v,end,F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS)) &&
           (v->t[end].a.byte!=v->t[end-1].b.byte || v->t[i].tag==T_NUM);
}
static size_t input_name_end(const Parser *v,size_t i,int path) {
    if (i>=v->limit || field_definition(v,i)) return SIZE_MAX;
    if (!part(v,i) && !at(v,i,"$") && !(path ? at(v,i,"/") || at(v,i,".") || at(v,i,"~") || at(v,i,"\\") ||
        at(v,i,"%") || at(v,i,"-") || at(v,i,"+") : at(v,i,"*"))) return SIZE_MAX;
    return v->t[i].tag==T_STR ? i+1 : compact_field_end(v,i,path);
}
static V *input_name(Parser *p,const Parser *v,size_t i,int path,int required) {
    size_t end=input_name_end(v,i,path);
    if (end==SIZE_MAX) return NULL;
    int quoted=v->t[i].tag==T_STR;
    if ((end==i+1 && v->t[i].tag==T_ID && field_starts_statement(v,i)) || next_expression(p,v,i)) {
        /* Wrapped numeric-leading names need a file option once the required path is complete. */
        int next=path ? key(v,end) : 0;
        int option=next>=BUMP && next<=GOLDEN;
        int compact=0;
        if (v->t[i].tag==T_NUM && end>i+1) {
            compact=option;
            for (size_t j=i+1;required && !compact && j<end;j++)
                compact=v->t[j].tag==T_ID || (!path && at(v,j,"*"));
        }
        if (!compact && !(option && i==p->i && v->t[i].tag==T_ID)) return NULL;
    }
    take_name_end(p,v,end);
    Span span=range(v,i,end);
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,span);
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(v,i) : svrf_source(p->d,span)));
    return name;
}
static int precision_tail(const Parser *p,const Parser *v,size_t i) {
    if (i>=v->limit || (i!=p->i && next_expression(p,v,i))) return 0;
    if (v->t[i].tag==T_NUM) return compact_field_end(v,i,1)==i+1;
    return at(v,i,"(") || ((at(v,i,"+") || at(v,i,"-")) && i+1<v->limit && v->t[i+1].tag==T_NUM);
}
static int file_option(const Parser *p,const Parser *v,size_t i,int secondary) {
    int k=key(v,i);
    if (!k || k==AUTO_VALUE || (secondary && k==INPUT_STREAM)) return 0;
    if (!next_expression(p,v,i)) return k;
    if (k>PREC || i+2>=v->limit || !(at(v,i+1,"+") || at(v,i+1,"-"))) return 0;
    if (v->t[i+2].tag!=T_NL && v->t[i+1].b.byte==v->t[i+2].a.byte)
        return v->t[i+2].tag==T_NUM || v->t[i+2].tag==T_ID || at(v,i+2,"(") || at(v,i+2,"$") ? k : 0;
    /* A second operand on the same row disambiguates a wrapped PREC with a split sign. */
    if (k!=PREC) return 0;
    size_t j=nonl(v,i+2);
    if (j>=v->limit || (v->t[j].tag!=T_NUM && !at(v,j,"("))) return 0;
    size_t end=measure_atom_end(v,j);
    return end<v->limit && !at(v,end,"+") && !at(v,end,"-") && precision_tail(p,v,end) ? k : 0;
}
static int unit_statement(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag!=T_ID || at(p,i+1,":") || at(p,i+1,"::")) return 0;
    if (i && p->t[i-1].tag==T_NL) return field_starts_statement(p,i);
    /* An inline single keyword can itself be the name of a scalar. */
    size_t end=i;
    return manual_at(p,i,&end) && end>i+1;
}
static V *unit_value(Parser *p,const char *const reserved[],const char *op,int required) {
    Parser v; size_t i=peek(p,&v),previous=p->recovery_stop;
    if (required && (unit_statement(&v,i) || field_definition(&v,i))) {
        p->window.ceiling=p->limit=v.limit;
        scalar_issue(p,i,lit("PREC requires a numeric value"));
    }
    /* Bound recovery for a dangling sign or a malformed numeric group. */
    if (i<v.limit && (v.t[i].tag==T_NUM || at(&v,i,"(") || at(&v,i,"+") || at(&v,i,"-")) &&
        !field_definition(&v,i) && (i==p->i || !infix_line(&v,i))) {
        size_t end=measure_scalar_end(&v,i,unit_statement);
        if (end==SIZE_MAX) {
            size_t j=at(&v,i,"+") || at(&v,i,"-") ? nonl(&v,i+1) : i;
            /* Dictionary directives have no simple-unit window of their own. */
            p->window.ceiling=p->limit=v.limit;
            scalar_issue(p,at(&v,j,"(") ? j : i,lit("Expected a numeric layout value"));
        }
        claim_token(p,&v,end-1);
        p->recovery_stop=end;
    }
    V *value=measure_arg(p,reserved,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,op,required ? "a numeric value" : NULL);
    p->recovery_stop=previous;
    return value;
}
void parse_layout_input(Parser *p,V *args,int kind) {
    if (layout_constant(kind)) {
        static const char *const no_fields[]={NULL};
        V *value=unit_value(p,no_fields,"LAYOUT",0);
        if (value) add(p->d,args,value);
        return;
    }
    Parser v;
    size_t i=peek(p,&v),first=0;
    if (kind==RC_SOURCE_PATH) {
        while (i<v.limit) {
            size_t end=input_name_end(&v,i,1);
            if (end==SIZE_MAX || (v.t[i].tag==T_ID && end==i+1 &&
                (field_starts_statement(&v,i) || (i!=p->i && infix_line(&v,i))))) break;
            take_name_end(p,&v,end);
            Span span=range(&v,i,end);
            V *name=v.t[i].tag==T_STR ? locate_scalar(p->d,quotedv(p->d,spelling(&v,i)),span) :
                                        located_str(p->d,svrf_source(p->d,span),span);
            add(p->d,args,name);
            i=peek(p,&v);
        }
        return;
    }
    if (top_cell_kind(kind)) {
        V *name=input_name(p,&v,i,0,kind!=RC_SOURCE_PRIMARY);
        if (name) add(p->d,args,name);
        if (is_node(name,N_TraceName)) p->d->semantic_features|=HAS_NAME_VARIABLES;
        measure_no_extra_field(p,kind==RC_SOURCE_PRIMARY ? "SOURCE PRIMARY" :
                                 kind==RC_LAYOUT_PRIMARY ? "LAYOUT PRIMARY" : "LAYOUT PRIMARY2");
        return;
    }
    V *current=NULL,*options=NULL;
    const char *const *reserved=kind==RC_LAYOUT_PATH2 ? secondary_keys : keys;
    while (i<v.limit) {
        int k=file_option(p,&v,i,kind==RC_LAYOUT_PATH2);
        if (k) {
            take_name_end(p,&v,i+1);
            V *vals=list(p->d); const char *label=keys[k-1];
            if (k!=INPUT_STREAM && k!=GOLDEN) {
                size_t j=peek(p,&v);
                if (k==MAG && key(&v,j)==AUTO_VALUE) { take_name_end(p,&v,j+1); label="MAG AUTO"; }
                else if (k==PREC) {
                    add(p->d,vals,unit_value(p,reserved,label,1));
                    j=peek(p,&v);
                    if (precision_tail(p,&v,j)) {
                        V *tail=unit_value(p,reserved,label,0);
                        if (tail) add(p->d,vals,tail);
                    }
                } else add(p->d,vals,measure_arg(p,reserved,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,label,"a numeric value"));
            }
            if (k==INPUT_STREAM) current=NULL;
            add(p->d,current ? options : args,measure_option(p,label,vals,i));
            if (current) ((Node *)current)->span=range(p,first,p->i);
        } else {
            V *name=input_name(p,&v,i,1,!svrf_count(args));
            if (!name) break;
            first=i; current=node(p->d,N_LayoutInputFile,range(p,i,p->i));
            field(current,"path",name); options=array_field(p->d,current,"options"); add(p->d,args,current);
        }
        i=peek(p,&v);
    }
}

static Str option(V *f) { return svrf_text(svrf_field(f,"kind")); }
static void error(Doc *d,V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}
static int file_role(Str k) {
    if (equals(k,"MAG AUTO")) return MAG;
    for (int j=BUMP;j<=INPUT_STREAM;j++) if (equals(k,keys[j-1])) return j;
    return 0;
}
static void values(Doc *d,V *f,int role,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(f,"arguments"); int ratio=role==PREC && svrf_count(args)==2;
    for (size_t j=0;j<svrf_count(args);j++) {
        V *v=ITEM(args,j); double x; visit(ctx,v);
        int known=ratio ? checked_finite_scalar(d,v,&x,lookup,ctx) : checked_scalar(d,v,&x,lookup,ctx);
        if (known && role!=BUMP && (x<=0 || (ratio && (x!=trunc(x) || !integral_operand(d,v,lookup,ctx)))))
            error(d,v,bad,ratio ? "Expected a positive integer precision ratio" : "Expected a positive layout factor");
    }
}
void validate_layout_input(Doc *d,V *n,int kind,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments"),*first=ITEM(args,0);
    if (kind==RC_SOURCE_PRIMARY) return;
    if (kind==RC_SOURCE_PATH) {
        if (!first) error(d,n,"semantic.directive.missing_argument","SOURCE PATH requires a filename");
        for (size_t i=0;i<svrf_count(args);i++) {
            V *arg=ITEM(args,i);
            if (svrf_typeof(arg)==SVRF_STRING && !svrf_text(arg).size) error(d,arg,bad,"Expected a nonempty source filename");
        }
        return;
    }
    if (!first) { error(d,n,"semantic.directive.missing_argument","Expected a layout input argument"); return; }
    if (is_node(first,N_Include)) return;
    if (layout_constant(kind)) {
        double x; size_t previous=d->nd;
        if ((!checked_scalar(d,first,&x,NULL,NULL) || x<=0 || x!=trunc(x) || !integral_literal(d,first)) && d->nd==previous)
            error(d,first,bad,"Expected a positive integer constant in database units");
        return;
    }
    if (top_cell_kind(kind)) {
        Str name=svrf_text(get(first,"name"));
        if (name.size && memchr(name.data,'*',name.size))
            error(d,first,"semantic.layout_input.wildcard","Enclose a top-cell wildcard in quotation marks");
        else if (is_node(first,N_StringLiteral) && !svrf_text(get(first,"value")).size)
            error(d,first,bad,"Expected a nonempty top-cell name");
        return;
    }
    int scalar=!is_node(first,N_GeometryOption),stream=0;
    unsigned axes=(1u<<MAGX)|(1u<<MAGY),seen=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *item=ITEM(args,i);
        if (kind==RC_LAYOUT_MAG) {
            if (!is_node(item,N_GeometryOption)) continue;
            Str k=option(item);
            unsigned bit=equals(k,"X") ? 1u : equals(k,"Y") ? 2u : equals(k,"PLACE") ? 4u : 8u;
            if ((seen&bit) || (scalar ? bit!=4u : bit==4u || (seen&8u) || (bit==8u && seen)))
                error(d,item,bad,"Repeated or incompatible layout magnification option");
            seen|=bit;
        } else {
            int stdin_arg=equals(option(item),"STDIN");
            if (stream || (i && stdin_arg)) error(d,item,"semantic.layout_input.stdin","STDIN must be the only layout path argument");
            else if (is_node(item,N_GeometryOption) && !stdin_arg)
                error(d,item,"semantic.layout_input.filename","A file option needs a preceding filename");
            stream|=stdin_arg;
            if (!is_node(item,N_LayoutInputFile)) continue;
            V *name=get(item,"path"),*opts=get(item,"options"); seen=0;
            if (is_node(name,N_StringLiteral) && !svrf_text(get(name,"value")).size) error(d,name,bad,"Expected a nonempty layout filename");
            for (size_t j=0;j<svrf_count(opts);j++) {
                V *f=ITEM(opts,j); int role=file_role(option(f)); unsigned bit=1u<<role;
                if ((seen&bit) || (role==MAG && (seen&axes)) || ((bit&axes) && (seen&(1u<<MAG))))
                    error(d,f,bad,"Repeated or incompatible option for this layout file");
                seen|=bit;
            }
        }
    }
    /* Validate numbers after option shapes, in the same source order as the fields. */
    for (size_t i=0;i<svrf_count(args);i++) {
        V *item=ITEM(args,i);
        if (is_node(item,N_LayoutInputFile)) {
            V *opts=get(item,"options");
            for (size_t j=0;j<svrf_count(opts);j++) {
                V *f=ITEM(opts,j); values(d,f,file_role(option(f)),lookup,visit,ctx);
            }
        } else if (is_node(item,N_GeometryOption)) values(d,item,file_role(option(item)),lookup,visit,ctx);
        else if (kind==RC_LAYOUT_MAG) {
            double x; visit(ctx,item);
            if (checked_scalar(d,item,&x,lookup,ctx) && x<=0) error(d,item,bad,"Expected a positive layout factor");
        }
    }
}
