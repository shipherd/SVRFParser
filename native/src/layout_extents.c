#include "measurement_fields.h"

enum { LIST=1, ORIGINAL, MAPPED, OCCUPIED, OVER, UNDER, RING, WITH, MATCH, GOLDEN, WINDOW, PRESERVE };
static const char *const cell[]={"LIST","ORIGINAL","MAPPED","OCCUPIED","OVER","UNDER","RING",
                                  "WITH","MATCH","GOLDEN","WINDOW","PRESERVE",NULL};
static const char *const drawn[]={"ORIGINAL","IGNORE",NULL}, *const none[]={NULL}, *const match_word[]={"MATCH",NULL};
enum { SIGNED=1, GROUPED=2, PREFIX=4 };

int layout_extent_kind(Str op) {
    if (op.size<6 || memcmp(op.data,"EXTENT",6)) return 0;
    return equals(op,"EXTENT") ? 1 : equals(op,"EXTENT DRAWN") ? 2 : equals(op,"EXTENT CELL") ? 3 : 0;
}
static int key_at(const Parser *v,size_t i,const char *const keys[]) {
    int k=measure_key(v,i,keys);
    if (keys==cell && k==WITH && !measure_key(v,nonl(v,i+1),match_word)) return 0;
    return k;
}
static size_t peek(Parser *p,Parser *v) {
    operation_lookahead(p,v); return nonl(v,p->i);
}
static int candidate(Parser *p,const Parser *v,size_t i,const char *const keys[],int flags) {
    if (i>=v->limit || field_definition(v,i) || key_at(v,i,keys) ||
        !(part(v,i) || at(v,i,"$") || ((flags&GROUPED) && at(v,i,"(")) ||
          ((flags&SIGNED) && (at(v,i,"+") || at(v,i,"-"))))) return 0;
    if (v->t[i].tag==T_ID && !at(v,i+1,":") && !at(v,i+1,"::") &&
        (at(v,i,"BY") || ((!(flags&PREFIX) || i!=p->i) &&
         (field_starts_statement(v,i) || has(v,i,F_INFIX_BP|PREFIX_FLAGS) || at(v,i,"WITH"))))) return 0;
    if (i!=p->i && infix_line(v,i)) {
        size_t end=measure_atom_end(v,i);
        return end!=SIZE_MAX && key_at(v,nonl(v,end),keys);
    }
    return 1;
}
static V *layer(Parser *p,const Parser *v,size_t i) {
    claim_token(p,v,i); p->i=i;
    return expr(p,50,at(p,i,"+") || at(p,i,"-") ? SCALAR : LAYER);
}
void original_layer_list(Parser *p,V *args,const char *const keys[],int (*stop)(const Parser *)) {
    Parser view; size_t i=peek(p,&view);
    while (candidate(p,&view,i,keys,SIGNED|GROUPED) && !(stop && stop(p))) {
        add(p->d,args,layer(p,&view,i)); i=peek(p,&view);
    }
}
static V *cell_name(Parser *p,const Parser *v,size_t i,int list_name) {
    claim_token(p,v,i); p->i=i;
    if (p->t[i].tag==T_STR) return filter_name(p,0);
    size_t end=compact_field_end(v,i,0);
    Str val=svrf_source(p->d,range(v,i,end));
    if (!list_name) {
        for (size_t j=i;j<end;j++) if (at(v,j,"*") || at(v,j,"/"))
            measure_issue(p,lit("EXTENT CELL wildcard and regex patterns must be quoted"),j);
        if (equals(val,"$")) measure_issue(p,lit("EXTENT CELL requires a string variable name after $"),i);
    }
    claim_token(p,v,end-1); p->i=end;
    V *x=node(p->d,N_LayerRef,range(p,i,end)); field(x,"name",strv(p->d,val)); return x;
}
static void consume(Parser *p,const Parser *v,size_t i) { claim_token(p,v,i); p->i=i+1; }
static void drawn_extent(Parser *p,V *args,V *fields) {
    Parser v; Doc *d=p->d; size_t i=peek(p,&v);
    if (key_at(&v,i,drawn)==1) {
        consume(p,&v,i); add(d,fields,measure_option(p,"ORIGINAL",list(d),i));
    } else {
        original_layer_list(p,args,drawn,NULL);
    }
    i=peek(p,&v);
    if (key_at(&v,i,drawn)==2) {
        consume(p,&v,i); V *ignored=list(d);
        original_layer_list(p,ignored,drawn,NULL);
        if (!svrf_count(ignored)) measure_issue(p,lit("EXTENT DRAWN IGNORE requires an original layer"),peek(p,&v));
        add(d,fields,measure_option(p,"IGNORE",ignored,i));
    }
    i=peek(p,&v);
    if (key_at(&v,i,drawn)) measure_issue(p,lit("Unexpected or repeated option in EXTENT DRAWN"),i);
}
static void cell_extent(Parser *p,V *names,V *fields) {
    Doc *d=p->d; Parser v; size_t i=peek(p,&v); unsigned seen=0;
    if (key_at(&v,i,cell)==LIST) {
        consume(p,&v,i); size_t j=peek(p,&v);
        if (at(&v,j,"$") || !candidate(p,&v,j,cell,0)) measure_issue(p,lit("EXTENT CELL LIST requires a literal cell list name"),j);
        V *args=list(d); add(d,args,cell_name(p,&v,j,1)); add(d,fields,measure_option(p,"LIST",args,i));
    } else {
        while (candidate(p,&v,i,cell,0)) { add(d,names,cell_name(p,&v,i,0)); i=peek(p,&v); }
        if (!svrf_count(names)) measure_issue(p,lit("EXTENT CELL requires a cell name or LIST"),i);
    }
    i=peek(p,&v);
    if (i==p->i && (at(&v,i,"*") || at(&v,i,"/") || at(&v,i,"!")))
        measure_issue(p,lit("EXTENT CELL wildcard and regex patterns must be quoted"),i);
    for (;;) {
        int k=key_at(&v,i,cell);
        if (!k) break;
        const char *key=cell[k-1];
        if (k==LIST || k==OCCUPIED || k==MATCH || k==GOLDEN || k==PRESERVE || (seen&(1u<<k)))
            measure_issue(p,join(d,join(d,lit("Unexpected or repeated "),lit(key)),lit(" in EXTENT CELL")),i);
        seen|=1u<<k; consume(p,&v,i); V *args=list(d);
        if (k==OVER || k==UNDER || k==RING)
            add(d,args,measure_arg(p,cell,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,key,"a distance"));
        else if (k==ORIGINAL || k==MAPPED) {
            if (field_take(p,"OCCUPIED")) key=k==ORIGINAL ? "ORIGINAL OCCUPIED" : "MAPPED OCCUPIED";
        } else if (k==WITH) {
            measure_require(p,"MATCH",key); key=field_take(p,"GOLDEN") ? "WITH MATCH GOLDEN" : "WITH MATCH";
        } else if (k==WINDOW) {
            measure_require(p,"PRESERVE",key); key="WINDOW PRESERVE";
        }
        add(d,fields,measure_option(p,key,args,i)); i=peek(p,&v);
    }
}
void layout_extent(Parser *p,V *n) {
    V *args=get(n,"operands"),*fields=get(n,"modifiers");
    int kind=layout_extent_kind(svrf_text(get(n,"op")));
    if (kind==2) drawn_extent(p,args,fields);
    else if (kind==3) cell_extent(p,args,fields);
    else {
        Parser v; size_t i=peek(p,&v);
        if (candidate(p,&v,i,none,SIGNED|GROUPED|PREFIX)) add(p->d,args,layer(p,&v,i));
    }
    measure_resume(p);
}
static int regex_flags(Str s) {
    Str flags=cell_regex_suffix(s);
    for (size_t i=0;i<flags.size;i++) if (!flags.data[i] || !strchr("ebim",flags.data[i])) return 0;
    return flags.size!=0;
}
void validate_extent_cell(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    V *mods=get(n,"modifiers"),*names=get(n,"operands");
    int mode=0,side=0,dist=0,match=0;
    for (size_t i=0;i<svrf_count(mods);i++) {
        const V *f=svrf_at(mods,i); Str key=svrf_text(svrf_field(f,"kind"));
        int m=equals(key,"ORIGINAL") || equals(key,"ORIGINAL OCCUPIED") || equals(key,"MAPPED") || equals(key,"MAPPED OCCUPIED");
        int s=equals(key,"OVER") || equals(key,"UNDER"),size=s || equals(key,"RING");
        int w=equals(key,"WITH MATCH") || equals(key,"WITH MATCH GOLDEN");
        if ((m && mode) || (s && side) || (w && dist) || (size && match))
            diagnostic(d,"semantic.extent_cell.conflict",lit("Incompatible EXTENT CELL options"),SVRF_ERROR,svrf_value_span(f));
        mode|=m; side|=s; dist|=size; match|=w;
        if (size) {
            V *x=(V *)svrf_at(svrf_field(f,"arguments"),0); double value;
            if (checked_scalar(d,x,&value,lookup,ctx) && value<=0)
                diagnostic(d,"semantic.extent_cell.distance",lit("Extent cell distance must be positive"),SVRF_ERROR,svrf_value_span(x));
        }
    }
    for (size_t i=0;i<svrf_count(names);i++) {
        const V *x=svrf_at(names,i);
        if (is_node(x,N_StringLiteral)) {
            Str val=svrf_text(svrf_field(x,"value"));
            if (!val.size) diagnostic(d,"semantic.extent_cell.name",lit("Expected a nonempty cell name"),SVRF_ERROR,svrf_value_span(x));
            else if (val.data[0]=='/' || (val.size>1 && val.data[0]=='!' && val.data[1]=='/')) {
                if (match) diagnostic(d,"semantic.extent_cell.match_pattern",lit("WITH MATCH does not accept cell name regexes"),SVRF_ERROR,svrf_value_span(x));
                else if (regex_flags(val)) diagnostic(d,"semantic.extent_cell.regex_flags",lit("EXTENT CELL does not accept regex flags"),SVRF_ERROR,svrf_value_span(x));
            }
        }
    }
}
