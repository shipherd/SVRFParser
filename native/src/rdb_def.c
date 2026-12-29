#include "internal.h"

typedef enum {
    D_MAP, D_FLAGS, D_CHOICE, D_NAMES, D_COMPONENTS, D_SPACING, D_AREA, D_FIX,
    D_LITERAL, D_NETS, D_NUMBER, D_STACK, D_WIRING, D_SHAPES
} DefShape;
typedef struct { const char *key; DefShape shape; const char *choices; } DefOption;
#include "rdb_def_options.inc"

static int contains(const char *words,Str key) {
    while (*words) {
        size_t n=strcspn(words," ");
        if (key.size==n && !memcmp(key.data,words,n)) return 1;
        words+=n; if (*words) words++;
    }
    return 0;
}
static const DefOption *option(const Parser *p,size_t i) {
    if (i<p->limit && p->t[i].tag==T_ID)
        for (size_t k=0;k<sizeof(def_options)/sizeof(*def_options);k++)
            if (at(p,i,def_options[k].key)) return def_options+k;
    return NULL;
}
static int reserved(const Parser *p,size_t i) {
    return i<p->limit && p->t[i].tag==T_ID &&
        (option(p,i) || contains(component_tail,spelling(p,i)) || at(p,i,"VIAPREFIX"));
}
static int boundary(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"}") || at(p,i,"]") || at(p,i,")") || field_definition(p,i) ||
        (p->t[i].tag==T_ID && field_starts_statement(p,i));
}
static Str word(Parser *p,const char *words,int required) {
    Parser v; size_t i=field_peek(p,&v);
    if (i<v.limit && v.t[i].tag==T_ID && contains(words,spelling(&v,i)) && !field_definition(&v,i)) {
        claim_token(p,&v,i); p->i=i+1; return spelling(&v,i);
    }
    if (required) field_fail(p,lit("Expected a DEF option value"),i);
    return (Str){0};
}
static V *atom(Parser *p,Kind kind,const char *key,V *val,size_t i) {
    V *n=node(p->d,kind,range(p,i,p->i)); field(n,key,val); return n;
}
static V *finish(Parser *p,V *n,size_t start) {
    ((Node *)n)->span=range(p,start,p->i); return n;
}
static V *name_field(Parser *p,int layer,int required) {
    Parser v; size_t i=field_peek(p,&v);
    int bare=i<v.limit && v.t[i].tag==T_ID && compact_field_end(&v,i,1)==i+1;
    if (!(bare && reserved(&v,i)) && !field_definition(&v,i)) {
        if (i<v.limit && v.t[i].tag==T_STR) {
            Str s=raw(&v,i);
            if (!spelling(&v,i).size || s.size<2 || s.data[0]!=s.data[s.size-1])
                field_fail(p,lit("Expected a nonempty quoted DEF field"),i);
        }
        if (layer && part(&v,i) && !boundary(&v,i)) {
            if (v.t[i].tag==T_STR) {
                Str id=spelling(&v,i);
                claim_token(p,&v,i); p->i=i+1; return atom(p,N_StringLiteral,"value",strv(p->d,id),i);
            }
            claim_token(p,&v,name_end(&v,i)-1); p->i=i;
            Str id=name(p,0); return atom(p,N_LayerRef,"name",strv(p->d,id),i);
        } else if (!layer && (required || !bare || !(starts_line(&v,i) || op_start(&v,i)))) {
            if (i!=p->i && bare && !starts_line(&v,i) && !op_start(&v,i)) { claim_token(p,&v,i); p->i=i; }
            V *val=field_literal(p,NULL,1); Str s=svrf_text(val);
            if (s.size) return atom(p,N_StringLiteral,"value",strv(p->d,s),i);
        }
    }
    if (required) field_fail(p,lit(layer ? "Expected a DEF input layer" : "Expected a DEF literal field"),i);
    return NULL;
}
static int scalar_start(const Parser *v,size_t i) {
    return i<v->limit && (v->t[i].tag==T_NUM || at(v,i,"+") || at(v,i,"-") ||
            (v->t[i].tag==T_ID && !reserved(v,i) && !boundary(v,i)));
}
static V *number(Parser *p,int star) {
    Parser v; size_t i=field_peek(p,&v),j=i;
    if (star && field_take(p,"*")) return atom(p,N_OperationClause,"text",strv(p->d,lit("*")),i);
    if (at(&v,i,"-") || at(&v,i,"+")) j=nonl(&v,i+1);
    if (j<v.limit && v.t[j].tag==T_NUM) {
        Str n=raw(&v,j);
        if (at(&v,i,"-")) n=join(p->d,lit("-"),n);
        claim_token(p,&v,j); p->i=j+1; return atom(p,N_NumberLiteral,"value",numv(p->d,n),i);
    }
    if (i<v.limit && v.t[i].tag==T_ID && !reserved(&v,i) && !boundary(&v,i)) return name_field(p,1,1);
    field_fail(p,lit("Expected a DEF numeric field"),i); return NULL;
}
static V *digits(Parser *p) {
    Parser v; size_t i=field_peek(p,&v);
    if (i>=v.limit || v.t[i].tag!=T_NUM) field_fail(p,lit("Expected decimal mask digits"),i);
    Str s=raw(&v,i);
    for (size_t j=0;j<s.size;j++) if (!digit_((unsigned char)s.data[j]))
        field_fail(p,lit("Expected decimal mask digits"),i);
    claim_token(p,&v,i); p->i=i+1; return atom(p,N_OperationClause,"text",strv(p->d,s),i);
}
static V *layer_map(Parser *p,size_t a) {
    Doc *d=p->d; V *out=name_field(p,0,1),*mask=NULL;
    Parser v; size_t i=field_peek(p,&v);
    Str obj=word(p,"NET FILL FILLOPC BLOCKAGE",1);
    if (field_take(p,":")) {
        Str role=word(p,"ROUTING VIA_BOT VIA_CUT VIA_TOP",0);
        if (role.size) {
            obj=join(d,join(d,obj,lit(":")),role);
            if (field_take(p,":")) mask=digits(p);
        } else mask=digits(p);
    }
    if (!contains(objects,obj)) field_fail(p,lit("Invalid DEF layer-map object type"),i);
    V *layer=name_field(p,1,1),*n=atom(p,N_RdbDefLayerMap,"output",out,a);
    field(n,"object_type",strv(d,obj)); field(n,"mask",mask); field(n,"layer",layer); return n;
}
static V *new_clause(Parser *p,Str key,size_t i) {
    V *n=node(p->d,N_DfmClause,range(p,i,p->i)); array_field(p->d,n,"arguments");
    add(p->d,array_field(p->d,n,"keywords"),strv(p->d,key)); return n;
}
static V *clause(Parser *p,const DefOption *o,size_t a) {
    if (o->shape==D_MAP) return layer_map(p,a);
    Doc *d=p->d; Parser v; size_t i; Str w={0},choice={0};
    V *n=new_clause(p,lit(o->key),a),*keys=get(n,"keywords"),*args=get(n,"arguments"),*value;
    if (o->shape==D_CHOICE || o->shape==D_FIX || o->shape==D_NETS) {
        choice=word(p,o->choices,1); add(d,keys,strv(d,choice));
    }
    switch (o->shape) {
    case D_LITERAL: add(d,args,name_field(p,0,1)); break;
    case D_NUMBER: add(d,args,number(p,0)); break;
    case D_SPACING: add(d,args,name_field(p,0,1)); add(d,args,number(p,0)); break;
    case D_FIX:
        i=field_peek(p,&v);
        if (equals(choice,"FIX") && scalar_start(&v,i)) { add(d,args,number(p,0)); add(d,args,number(p,0)); }
        break;
    case D_FLAGS: case D_NETS: case D_SHAPES: {
        const char *set=o->shape==D_FLAGS ? o->choices : o->shape==D_NETS ? net_types : shapes;
        if (o->shape==D_SHAPES) { add(d,keys,strv(d,word(p,"SHAPE",1))); add(d,keys,strv(d,word(p,set,1))); }
        while ((w=word(p,set,0)).size) add(d,keys,strv(d,w));
        break;
    }
    case D_AREA:
        if ((w=word(p,o->choices,0)).size) { add(d,keys,strv(d,w)); break; }
        for (;;) {
            i=field_peek(p,&v);
            if (!field_take(p,"(")) break;
            V *x=number(p,1),*y=number(p,1);
            if (!field_take(p,")")) field_fail(p,lit("Expected ) after DEF coordinate pair"),SIZE_MAX);
            V *point=atom(p,N_RdbDefPoint,"x",x,i); field(point,"y",y); add(d,args,point);
        }
        if (svrf_count(args)<2) field_fail(p,lit("Expected at least two DEF coordinate pairs"),SIZE_MAX);
        break;
    case D_STACK:
        for (int j=0;j<3;j++) add(d,args,name_field(p,0,1));
        i=field_peek(p,&v);
        if ((w=word(p,"VIAPREFIX",0)).size) {
            V *tail=new_clause(p,w,i); add(d,get(tail,"arguments"),name_field(p,0,1));
            add(d,args,finish(p,tail,i));
        }
        break;
    case D_NAMES: case D_COMPONENTS: {
        int comp=o->shape==D_COMPONENTS;
        if (comp) {
            if ((w=word(p,orientation,0)).size) add(d,keys,strv(d,w));
            if ((w=word(p,placement,0)).size) add(d,keys,strv(d,w));
        }
        add(d,args,name_field(p,comp,1));
        while ((value=name_field(p,comp,0))!=NULL) add(d,args,value);
        while (comp) {
            i=field_peek(p,&v);
            if (!(w=word(p,component_tail,0)).size) break;
            V *tail=new_clause(p,w,i);
            add(d,get(tail,"arguments"),equals(w,"MASKSHIFT") ? digits(p) : name_field(p,0,1));
            add(d,args,finish(p,tail,i));
        }
        break;
    }
    case D_WIRING:
        for (;;) {
            i=field_peek(p,&v);
            if (!(w=word(p,wiring,!svrf_count(args))).size) break;
            V *tail=new_clause(p,w,i);
            if (equals(w,"SHIELD")) {
                size_t j=field_peek(p,&v);
                if (j>=v.limit || v.t[j].tag!=T_STR) field_fail(p,lit("Expected a quoted shield net name"),j);
                add(d,get(tail,"arguments"),name_field(p,0,1));
            }
            add(d,args,finish(p,tail,i));
        }
        break;
    default: break;
    }
    return finish(p,n,a);
}
V *rdb_def(Parser *p,size_t start) {
    Doc *d=p->d; Parser v; size_t limit=p->limit;
    int previous=p->in_def; p->in_def=1;
    if (p->limit==p->window.end && p->window.ceiling>p->limit) p->limit=p->window.ceiling;
    V *op=node(d,N_DRCOp,range(p,start,p->i)),*args=array_field(d,op,"operands"),*ms=array_field(d,op,"modifiers");
    array_field(d,op,"constraints"); field(op,"op",strv(d,lit("DFM RDB DEF")));
    size_t i=field_peek(p,&v);
    V *filename=name_field(p,0,1),*dest=atom(p,N_RdbDestination,"value",get(filename,"value"),i);
    field(dest,"kind",strv(d,lit("FILE"))); add(d,ms,dest);
    V *layer=name_field(p,1,1);
    do { add(d,args,layer); } while ((layer=name_field(p,1,0))!=NULL);
    for (;;) {
        i=field_peek(p,&v);
        const DefOption *o=option(&v,i);
        if (!o || field_definition(&v,i)) {
            int orphan=reserved(&v,i) && !infix_line(&v,i);
            if ((i==p->i || orphan) && !boundary(&v,i))
                field_fail(p,lit("Unexpected field in DFM RDB DEF"),i);
            break;
        }
        claim_token(p,&v,i); p->i=i+1; add(d,ms,clause(p,o,i));
    }
    p->in_def=previous; p->limit=p->i>limit ? p->i : limit; return finish(p,op,start);
}
static int recovery_statement(const Parser *p,size_t i) {
    /* A wrapped NET object or an infix-only LEF name is not a new statement. */
    if (at(p,i,"NET") && at(p,nonl(p,i+1),":")) return 0;
    if (has(p,i,F_INFIX_BP) && !has(p,i,PREFIX_FLAGS)) return 0;
    return field_starts_statement(p,i);
}
size_t rdb_def_recovery_end(const Parser *p,size_t i) {
    size_t first=nonl(p,i);
    for (;i<p->limit;i++) {
        if (at(p,i,"$")) { i=compact_field_end(p,i,1)-1; continue; }
        if (p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
            (p->t[i].tag==T_ID && !reserved(p,i) && (i==first || (i && p->t[i-1].tag==T_NL)) &&
             recovery_statement(p,i))) break;
    }
    return i;
}
