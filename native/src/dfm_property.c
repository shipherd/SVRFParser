#include "measurement_fields.h"
#include "pp_guards.h"

static const char *const options[]={
    "INTERSECTING","OVERLAP","SINGULAR","EXACT","MULTI","NOMULTI","NOPUSH","REGION","FULLMATCH",
    "NODAL","UNMERGED","PRESERVE","NOPSEUDO","CORNER","CONNECTED","GLOBALXY","DBU",
    "SPLIT","ABUT","NOT","INSIDE","BY","ACCUMULATE","NOHIER","ALL","PRIMARY","ALSO","OF","ONLY","ABSOLUTE",NULL
};
enum { INTERSECT=1,OVER,SINGULAR,EXACT,MULTI,NOMULTI,NOPUSH,REGION,FULLMATCH,NODAL,UNMERGED,
       PRESERVE,NOPSEUDO,CORNER,CONNECTED,GLOBALXY,DBU,SPLIT,ABUT,NOT_CONN,INSIDE,BY,ACCUMULATE,NOHIER,
       LAST_OPTION=NOHIER,BY_NET,BY_CELL };

static size_t peek(const Parser *p,Parser *view) {
    operation_lookahead(p,view); return nonl(view,p->i);
}
static int option_at(const Parser *p,size_t i) {
    int k=measure_key(p,i,options);
    if (!k || k>LAST_OPTION) return 0;
    if (at(p,i,"NOT") || at(p,i,"INSIDE")) {
        size_t j=nonl(p,i+1);
        if (!at(p,j,at(p,i,"NOT") ? "CONNECTED" : "OF") || at(p,j+1,":") || at(p,j+1,"::") ||
            field_definition(p,j)) return 0;
    }
    return k;
}
static int flag(Parser *p,V *args,const char *key) {
    Parser view; size_t i=peek(p,&view);
    if (!at(&view,i,key) || at(&view,i+1,":") || at(&view,i+1,"::") || field_definition(&view,i)) return 0;
    claim_token(p,&view,i); p->i=i+1;
    add(p->d,args,measure_option(p,key,list(p->d),i)); return 1;
}
static V *option(Parser *p,size_t start,const char *key) {
    Parser look; V *args=list(p->d);
    p->i=start+1;
    if (!strcmp(key,"ABUT") || !strcmp(key,"NOT")) {
        int abut=!strcmp(key,"ABUT"); measure_require(p,abut ? "ALSO" : "CONNECTED",key);
        key=abut ? "ABUT ALSO" : "NOT CONNECTED";
    } else if (!strcmp(key,"SPLIT")) {
        if (!flag(p,args,"ALL")) flag(p,args,"PRIMARY");
    } else if (!strcmp(key,"INSIDE")) {
        measure_require(p,"OF",key); key="INSIDE OF";
        measure_window_coords(p,args,options);
    } else if (!strcmp(key,"ACCUMULATE")) {
        flag(p,args,"ONLY"); size_t i=peek(p,&look),j=nonl(&look,i+1);
        if (!at(&look,i,"BY") || field_definition(&look,i) || !at(&look,j,"NET") || field_definition(&look,j))
            measure_issue(p,lit("ACCUMULATE requires BY NET"),i);
    } else if (!strcmp(key,"BY")) {
        size_t i=peek(p,&look);
        if ((!at(&look,i,"NET") && !at(&look,i,"CELL")) || at(&look,i+1,":") || at(&look,i+1,"::") || field_definition(&look,i))
            measure_issue(p,lit("BY requires NET or CELL"),i);
        claim_token(p,&look,i); p->i=i+1; key=at(&look,i,"NET") ? "BY NET" : "BY CELL";
        flag(p,args,"ONLY"); flag(p,args,"NOHIER");
    }
    return measure_option(p,key,args,start);
}

PropertyMode property_mode(Str name) {
    if (name.size<12 || memcmp(name.data,"DFM PROPERTY",12)) return PROP_NONE;
    if (name.size==12) return PROP_BASE;
    Str tail=sub(name,12,name.size);
    return equals(tail," MERGE") ? PROP_MERGE : equals(tail," SINGLETON") ? PROP_SINGLETON :
           equals(tail," NET") ? PROP_NET : PROP_NONE;
}

void dfm_property(Parser *p,V *op,PropertyMode mode) {
    Parser view;
    Str opname=svrf_text(get(op,"op"));
    int merge=mode==PROP_MERGE,singleton=mode==PROP_SINGLETON,specific=mode!=PROP_BASE;
    const char *name=merge ? "DFM PROPERTY MERGE" : singleton ? "DFM PROPERTY SINGLETON" : "DFM PROPERTY NET";
    if (merge) p->d->semantic_features|=NEED_POLYGON_STATE;
    V *layers=get(op,"operands"),*fields=get(op,"modifiers");
    for (;;) {
        size_t i=peek(p,&view);
        if (option_at(&view,i) || field_definition(&view,i) || (specific && measure_key(&view,i,options)>LAST_OPTION) ||
            (!part(&view,i) && !at(&view,i,"(") && !at(&view,i,"$"))) break;
        if (svrf_count(layers)) {
            if (has(&view,i,F_INFIX_BP) && !at(&view,i+1,":") && !at(&view,i+1,"::")) break;
            if (i!=p->i) {
                if (infix_line(&view,i) || field_starts_statement(&view,i)) break;
                size_t end=name_end(&view,i);
                if (!specific && part(&view,i) && (end>=view.limit || view.t[end].tag==T_NL)) {
                    size_t next=nonl(&view,end);
                    if (!at(&view,next,"[") && !option_at(&view,next)) break;
                }
            }
        } else if (specific && i!=p->i && (field_starts_statement(&view,i) || infix_line(&view,i))) break;
        claim_token(p,&view,i); p->i=i; add(p->d,layers,expr(p,50,LAYER));
    }
    if (specific && !svrf_count(layers)) {
        measure_next_infix(p,name,merge ? "a primary layer" : "an input layer");
        measure_issue(p,join(p->d,opname,lit(merge ? " requires a primary layer" : " requires an input layer")),SIZE_MAX);
    }
    for (;;) {
        size_t i=peek(p,&view); int k=option_at(&view,i);
        if (!k || (specific && measure_next_infix(p,name,NULL))) break;
        if (mode==PROP_NET) measure_issue(p,lit("Unsupported DFM PROPERTY NET option"),i);
        if (singleton && k!=CORNER && k!=INSIDE && k!=GLOBALXY && k!=DBU)
            measure_issue(p,lit("Unsupported DFM PROPERTY SINGLETON option"),i);
        if (merge && k!=ABUT && k!=MULTI && k!=NOMULTI && k!=EXACT)
            measure_issue(p,lit("Unsupported DFM PROPERTY MERGE option"),i);
        claim_token(p,&view,i); add(p->d,fields,option(p,i,options[k-1]));
    }
    size_t i=peek(p,&view);
    while (at(&view,i,"[")) {
        claim_token(p,&view,i); p->i=i; add(p->d,fields,property_definition(p,options));
        i=peek(p,&view);
    }
    int next_op=specific && measure_next_infix(p,name,NULL);
    if (!next_op && (measure_key(&view,i,options)>LAST_OPTION || at(&view,i,"!") || has(&view,i,F_COMPARISON_SYMBOLS)))
        measure_issue(p,lit("Unexpected DFM property qualifier"),i);
    if (specific && !next_op && option_at(&view,i)) measure_issue(p,
        join(p->d,opname,lit(" does not allow this option after property definitions")),i);
    if (specific && svrf_count(fields)) measure_no_extra_field(p,name);
    measure_resume(p);
}

#define issue(n,k,msg) diagnostic(d,"semantic.property." k,lit(msg),SVRF_ERROR,svrf_value_span(n))
#define bit(k) (1u<<(k))
#define item(v,i) ((V *)svrf_at(v,i))
void validate_virtual_inputs(Doc *d,V *op,PropertyOrigin origin,void *ctx,PPIndex *guards,PPRegion *region) {
    V *layers=get(op,"operands"),*fields=get(op,"modifiers");
    PropertyMode mode=property_mode(svrf_text(get(op,"op")));
    int singleton=mode==PROP_SINGLETON;
    size_t first_secondary=singleton || mode==PROP_NET ? 0u : 1u,n=svrf_count(layers);
    typedef struct { LayerOperandKey key; PPRegion *region; int origin; } Input;
    Input *inputs=NULL;
    if (!svrf_count(fields)) return;
    PropertyStack work={0}; PropertyVisit t; begin_formula(d,&work,fields,region);
    while (next_formula_call(d,&work,guards,&t)) {
        V *v=t.value,*args=get(v,"args"),*x=item(args,0); size_t argc=svrf_count(args);
        Str name=svrf_text(get(v,"name")); int ni=equals(name,"NIPROPERTY");
        if (x && n && (ni || geometric_measurement(name))) {
            if (is_node(x,N_DfmLayerDerivation)) x=get(x,"layer");
            LayerOperandKey k=layer_operand_key(d,x);
            if (k.name.size && !inputs) {
                inputs=alloc_array(d,n,sizeof(*inputs));
                for (size_t j=0;j<n;j++) inputs[j]=(Input){layer_operand_key(d,item(layers,j)),NULL,0};
            }
            for (size_t j=n;k.name.size && j--;) {
                Input *in=inputs+j;
                if (k.number!=in->key.number || !equal(k.name,in->key.name)) continue;
                if (in->region!=t.region) { in->region=t.region; in->origin=origin(ctx,item(layers,j),t.region); }
                int o=in->origin;
                if (o && ni && !(o&ORIGIN_INDEXED) && (j>=first_secondary || mode==PROP_MERGE))
                    issue(x,"net_index","NIPROPERTY requires a net-indexed property layer");
                if (o && !ni && (o==ORIGIN_INDEXED || (!(o&ORIGIN_PHYSICAL) && j>=first_secondary)))
                    issue(x,"virtual_geometry","A virtual layer has no geometry to measure");
                break;
            }
        }
        if (singleton && ((equals(name,"NETPROPERTY") && argc==2) ||
            ((equals(name,"NETID") || equals(name,"GLOBALNETID")) && argc==1 && !equals(t.parent,"VNETID")) ||
            (equals(name,"PSNETID") && argc==1 && !equals(t.parent,"VSTRING")) ||
            ((equals(name,"SPROPERTY") || equals(name,"PSPROPERTY")) && argc==2 && !t.in_string)))
            issue(v,"ordinal","This function requires an ordinal on a secondary layer in this context");
    }
    temp_drop(d,work.mem);
}
static int field_kind(V *f) {
    if (!is_node(f,N_GeometryOption)) return 0;
    Str k=svrf_text(get(f,"kind"));
    if (equals(k,"BY NET")) return BY_NET;
    if (equals(k,"BY CELL")) return BY_CELL;
    if (equals(k,"ABUT ALSO")) return ABUT;
    if (equals(k,"NOT CONNECTED")) return NOT_CONN;
    if (equals(k,"INSIDE OF")) return INSIDE;
    for (int i=1;i<=LAST_OPTION;i++) if (equals(k,options[i-1])) return i;
    return 0;
}
static int has_formal(V *params,Str key) {
    for (size_t i=0;i<svrf_count(params);i++) if (equal(key,svrf_text(item(params,i)))) return 1;
    return 0;
}
typedef struct {
    V *params,*fields;
    PropertyStack work;
    LayerOperandKey *keys;
    size_t count;
    unsigned flags;
    int dynamic,merge,no_primary;
} Inputs;

static void check_formula(Doc *d,Inputs *p,size_t index,V *root,PPIndex *guards,PPRegion *region) {
    PropertyVisit t; begin_formula(d,&p->work,root,region);
    while (next_formula_call(d,&p->work,guards,&t)) {
        V *v=t.value;
        V *args=get(v,"args"),*x=item(args,0);
        size_t n=svrf_count(args);
        Str name=svrf_text(get(v,"name"));
        const PropertyFunction *fn=property_function(name);
        int secondary=equals(name,"NIPROPERTY");
        if (equals(name,"PSNETID") && (p->flags&bit(INSIDE)))
            issue(v,"window_function","PSNETID is incompatible with INSIDE OF");
        if (fn && fn->label_index>=0 && (fn->label_index==0 ? n!=1 : secondary ? n!=3 : n<2 || n>3))
            issue(v,"arity","Invalid number of property function arguments");
        if (fn && fn->label_index==0 && is_node(x,N_StringLiteral)) {
            Str label=svrf_text(get(x,"value"));
            int known=(svrf_count(p->params) && has_formal(p->params,upper(d,label))) ||
                (label.size && memchr(label.data,'$',label.size)!=NULL);
            for (size_t j=0;!known && j<index;j++) {
                V *f=item(p->fields,j);
                if (is_node(f,N_DfmPropertyDefinition) && equal(label,svrf_text(get(get(f,"name"),"value")))) known=1;
            }
            if (!known || equals(label,"-")) issue(x,"reference","Expected an earlier named property in this operation");
        }
        if (fn && fn->layer && x) {
            if (is_node(x,N_DfmLayerDerivation)) {
                if (p->flags&bit(NODAL)) issue(x,"derivation","NODAL does not support layer derivation indicators");
                x=get(x,"layer");
            }
            if (!p->dynamic) {
                LayerOperandKey k=layer_operand_key(d,x);
                if (k.name.size && !has_formal(p->params,k.name)) {
                    size_t j=secondary && !p->merge && !p->no_primary ? 1 : 0;
                    while (j<p->count && !(p->keys[j].number==k.number && equal(p->keys[j].name,k.name))) j++;
                    if (j>=p->count) issue(x,"input",secondary ? "Function requires a secondary input" : "Function layer is not an operation input");
                }
            }
        }
    }
}

void validate_property(Doc *d,V *op,V *macro,ScalarLookup number,GridLookup layer,void *ctx,PPIndex *guards,PPRegion *region) {
    V *ms=get(op,"modifiers"),*args=get(op,"operands");
    Inputs p={0}; p.params=get(macro,"params"); p.fields=ms; p.count=svrf_count(args);
    PropertyMode mode=property_mode(svrf_text(get(op,"op")));
    p.merge=mode==PROP_MERGE; p.no_primary=mode==PROP_SINGLETON || mode==PROP_NET;
    p.keys=p.count ? alloc_mem(d,p.count*sizeof(*p.keys)) : NULL;
    unsigned seen=0,modes=bit(OVER)|bit(INTERSECT)|bit(NODAL),multi=bit(MULTI)|bit(NOMULTI),conn=bit(CONNECTED)|bit(NOT_CONN);
    int only=0,split_primary=0;
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=item(ms,i),*first=item(get(f,"arguments"),0);
        int k=field_kind(f);
        p.flags|=bit(k);
        if ((k==BY_CELL || k==BY_NET) && equals(svrf_text(get(first,"kind")),"ONLY")) only=1;
        if (k==SPLIT && equals(svrf_text(get(first,"kind")),"PRIMARY")) split_primary++;
    }
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=item(ms,i); int k=field_kind(f); unsigned b=bit(k); const char *err=NULL;
        if (!k) continue;
        if ((seen&b) && k!=INSIDE) err="Repeated property option";
        else if (p.merge) {
            if ((b&multi) && (seen&multi)) err="Choose only one merge clustering mode";
        }
        else if (k==NOHIER) err="NOHIER requires BY NET or BY CELL";
        else if (((b&modes) && (seen&modes)) || ((b&multi) && (seen&multi)) || (k==REGION && (seen&(bit(EXACT)|bit(FULLMATCH)))) ||
                 ((b&(bit(EXACT)|bit(FULLMATCH))) && (seen&bit(REGION)))) err="Incompatible clustering options";
        else if ((b&(bit(ABUT)|bit(SINGULAR)|bit(EXACT)|bit(REGION)|bit(FULLMATCH))) && !(p.flags&bit(OVER))) err="This option requires OVERLAP";
        else if ((b&(multi|bit(NOPUSH))) && !(p.flags&(bit(OVER)|bit(NODAL)))) err="This option requires OVERLAP or NODAL";
        else if (k==SINGULAR && !(p.flags&bit(ABUT))) err="SINGULAR requires ABUT ALSO";
        else if ((b&conn) && (p.count<2 || (p.flags&bit(NODAL)) || (seen&conn))) err="Connectivity filters require multiple inputs and compatible clustering";
        else if (k==CORNER && p.count!=1) err="CORNER requires a single input";
        else if ((k==ACCUMULATE || k==PRESERVE) && only) err="This option requires object properties";
        if (err) issue(f,"option",err);
        seen|=b;
    }
    GridKind first=GRID_UNKNOWN;
    for (size_t i=0;i<p.count;i++) {
        V *x=item(args,i); p.keys[i]=layer_operand_key(d,x);
        if (!p.keys[i].name.size || has_formal(p.params,p.keys[i].name)) p.dynamic=1;
        GridKind g=layer(ctx,x);
        if (!g) continue;
        if ((p.merge && g!=GRID_POLYGON) || (!p.no_primary && p.count>1 && !(p.flags&(bit(NODAL)|bit(OVER))) && g!=GRID_POLYGON) ||
            ((p.flags&bit(NODAL)) && g==GRID_ERROR) || ((p.flags&bit(EXACT)) && first && g!=first))
            issue(x,"layer_kind","Input layer type is incompatible with the clustering mode");
        if (!i && g!=GRID_ERROR) for (int j=0;j<split_primary;j++) issue(x,"layer_kind","SPLIT PRIMARY requires an error edge cluster");
        if (!first) first=g;
    }
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *f=item(ms,i);
        if (!is_node(f,N_DfmPropertyDefinition)) continue;
        measure_interval(d,get(f,"constraints"),"semantic.property.interval",number,ctx);
        check_formula(d,&p,i,get(f,"expression"),guards,region);
    }
    if (p.work.mem) temp_drop(d,p.work.mem);
}
