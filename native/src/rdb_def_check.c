#include "def_validation.h"
#include <ctype.h>
#include <math.h>

static V *item(const V *v,size_t i) { return (V *)svrf_at(v,i); }
static Str val(V *v) { return svrf_text(get(v,"value")); }
static Str head(V *v) { return svrf_text(item(get(v,"keywords"),0)); }
static int dynamic(Str s) { return s.size && memchr(s.data,'$',s.size)!=NULL; }
static Str layer_name(Doc *d,V *v) { return upper(d,is_node(v,N_LayerRef) ? svrf_text(get(v,"name")) : val(v)); }
static void issue(Doc *d,V *where,const char *code,const char *message,int error) {
    diagnostic(d,code,lit(message),error || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(where));
}
#define ERR(where,code,msg) issue(d,where,"semantic.rdb.def_" code,msg,1)
#define WARN(where,code,msg) issue(d,where,"semantic.rdb.def_" code,msg,0)

/* Length-prefixed keys keep literal filenames, layer names and ordered lists unambiguous. */
Str rdb_tuple(Doc *d,const Str *parts,size_t n) {
    size_t size=0;
    for (size_t i=0;i<n;i++) {
        if (size>SIZE_MAX-sizeof(size_t) || parts[i].size>SIZE_MAX-size-sizeof(size_t)) longjmp(d->failure,SVRF_NO_MEMORY);
        size+=sizeof(size_t)+parts[i].size;
    }
    char *out=alloc_mem(d,size),*p=out;
    for (size_t i=0;i<n;i++) {
        memcpy(p,&parts[i].size,sizeof(size_t)); p+=sizeof(size_t);
        if (parts[i].size) { memcpy(p,parts[i].data,parts[i].size); p+=parts[i].size; }
    }
    return (Str){out,size};
}
static V *setting(DefCheck *ctx,const char *key) { return def_slot(ctx,"option:",lit(key),NULL); }
static int mode(DefCheck *ctx,const char *key,const char *expected,int fallback) {
    V *v=setting(ctx,key);
    return v ? equals(svrf_text(item(get(v,"keywords"),1)),expected) : fallback;
}
static int precision(double n) {
    const int allowed[]={100,200,400,800,1000,2000,4000,8000,10000,20000};
    for (size_t i=0;i<sizeof(allowed)/sizeof(*allowed);i++) if (n==allowed[i]) return 1;
    return 0;
}
static int precision_value(DefCheck *ctx,Doc *d,V *field,double *out) {
    return is_node(field,N_LayerRef) ? def_prior_scalar(ctx,field,out)>0 : def_number(d,field,out);
}
static void input(DefCheck *ctx,Doc *d,V *v) {
    if (!def_slot(ctx,"input:",layer_name(d,v),NULL))
        ERR(v,"input","The layer is not listed among this DEF operation's input layers");
    def_value(ctx,v,0);
}
static void component(DefCheck *ctx,Doc *d,V *clause,size_t masks) {
    size_t members=0; unsigned seen=0; V *args=get(clause,"arguments");
    Str pair[2]={{0}};
    for (size_t i=0;i<svrf_count(args);i++) {
        V *v=item(args,i);
        if (!is_node(v,N_DfmClause)) {
            Str id=layer_name(d,v);
            if (members<2) pair[members]=id;
            input(ctx,d,v); members++;
            if (def_slot(ctx,"component:",id,v))
                ERR(v,"component_layer","A DEF component layer cannot be reused");
        } else {
            Str key=head(v); unsigned bit=equals(key,"MASKSHIFT") ? 1u : equals(key,"CELLNAME") ? 2u : 4u;
            if (seen&bit) ERR(v,"duplicate_option","Conflicting or duplicate DEF option");
            seen|=bit;
            if (bit==1u) {
                V *mask=item(get(v,"arguments"),0); Str s=svrf_text(get(mask,"text")); size_t j=0;
                while (j<s.size && s.data[j]<='5') j++;
                if (s.size>masks || j<s.size)
                    ERR(mask,"maskshift","MASKSHIFT needs digits from 0 to 5 within the component mask layer count");
            }
        }
    }
    if (members!=2) ERR(clause,"component_count","COMPONENTS requires one compressed layer and one hierarchy layer");
    else if (!equal(pair[0],pair[1]) && def_slot(ctx,"mapped-input:",pair[0],NULL) && def_slot(ctx,"mapped-input:",pair[1],NULL))
        ERR(clause,"hierarchy_map","LAYERMAP cannot include both component layers; the hierarchy layer must be omitted");
}
static int invalid_prefix(Str s) {
    for (size_t j=0;j<s.size;) {
        const unsigned char *p=(const unsigned char *)s.data+j;
        int valid=0; size_t width=utf8_width(p,s.size-j,&valid);
        if (!valid || !width) return 1;
        unsigned cp=width==1 ? *p : *p & (0x7fu>>(unsigned)width);
        for (size_t k=1;k<width;k++) cp=(cp<<6)|(p[k]&63u);
        if ((cp<128 && (isspace((unsigned char)cp) || (cp>=28 && cp<=31) || strchr("-[]/#*%\\\",",(int)cp))) ||
            cp==0x85 || cp==0xa0 || cp==0x1680 || (cp>=0x2000 && cp<=0x200a) ||
            cp==0x2028 || cp==0x2029 || cp==0x202f || cp==0x205f || cp==0x3000) return 1;
        j+=width;
    }
    return 0;
}
static void via(DefCheck *ctx,Doc *d,V *clause,int stack) {
    V *args=get(clause,"arguments"),*prefix=item(args,0);
    Str triplet={0}; int fixed=1;
    if (stack) {
        Str parts[3]; const char *groups[]={"NET:","FILL:","FILLOPC:"},*roles[]={"VIA_BOT","VIA_CUT","VIA_TOP"};
        for (size_t k=0;k<3;k++) { parts[k]=val(item(args,k)); if (dynamic(parts[k])) fixed=0; }
        if (fixed) {
            int complete=0;
            for (size_t j=0;j<3 && !complete;j++) {
                complete=1;
                for (size_t k=0;k<3;k++) {
                    Str row[]={parts[k],join(d,lit(groups[j]),lit(roles[k]))};
                    if (!def_slot(ctx,"map:",rdb_tuple(d,row,2),NULL)) { complete=0; break; }
                }
            }
            if (!complete) WARN(clause,"via_map","The DEF via stack has no complete set of mapped via layers");
            triplet=rdb_tuple(d,parts,3);
        }
        prefix=item(get(item(args,3),"arguments"),0);
    }
    if (!prefix) return;
    Str s=val(prefix);
    if (dynamic(s) || def_variable(ctx,s)) return;
    if (invalid_prefix(s)) ERR(prefix,"via_prefix","Invalid character in a DEF via prefix");
    if (stack) {
        V *global=setting(ctx,"VIANAMEPREFIX");
        if (global && equal(val(item(get(global,"arguments"),0)),s))
            ERR(prefix,"via_prefix","VIAPREFIX and VIANAMEPREFIX must differ");
        if (fixed) {
            def_setting(ctx,"stack:",triplet,s,prefix,"semantic.rdb.def_via_prefix","The same DEF via stack has conflicting prefixes");
            def_setting(ctx,"prefix:",s,triplet,prefix,"semantic.rdb.def_via_prefix","Different DEF via stacks use the same prefix");
        }
    }
}
void validate_rdb_def(DefCheck *ctx,Doc *d,V *op,V *layers,V *ms) {
    Str dest=val(item(ms,0)); int fixed=!dynamic(dest) && !def_variable(ctx,dest),maps=0,nets=0;
    for (size_t i=0;i<svrf_count(layers);i++) {
        V *v=item(layers,i); Str id=layer_name(d,v);
        if (!def_slot(ctx,"input:",id,v) && fixed) {
            Str pair[]={dest,id};
            def_setting(ctx,"input:",rdb_tuple(d,pair,2),(Str){0},v,"semantic.rdb.def_shared_input",
                        "An earlier DEF operation uses this input layer for the same file");
        }
    }
    for (size_t i=1;i<svrf_count(ms);i++) {
        V *m=item(ms,i);
        if (is_node(m,N_RdbDefLayerMap)) {
            Str obj=svrf_text(get(m,"object_type")),pair[]={val(get(m,"output")),obj};
            def_slot(ctx,"map:",rdb_tuple(d,pair,2),m); maps=1;
            def_slot(ctx,"mapped-input:",layer_name(d,get(m,"layer")),m);
            if (memchr(obj.data,':',obj.size)) nets=1;
        } else {
            Str key=head(m);
            if (equals(key,"NETMODE")) {
                WARN(m,"example_spelling","NETMODE occurs in a reference example; the documented keyword is NEWNETMODE");
                key=lit("NEWNETMODE");
            } else if (equals(key,"INCOMPLETEVIAMODE")) key=lit("VIAAUTOFIX");
            if (def_slot(ctx,"option:",key,m) && !equals(key,"COMPONENTS") && !equals(key,"ARRAYVIASPACING") && !equals(key,"VIASTACK"))
                ERR(m,"duplicate_option","Conflicting or duplicate DEF option");
        }
    }
    if (!maps) ERR(op,"missing_map","DEF output requires at least one LAYERMAP");
    else if (nets && !setting(ctx,"NETPROPERTYNAME")) ERR(op,"net_property","Net or via backannotation requires NETPROPERTYNAME");
    V *mask=setting(ctx,"COMPONENTMASKSHIFT"),*mask_args=get(mask,"arguments");
    size_t masks=svrf_count(mask_args);
    if (masks && fixed) {
        Str *parts=alloc_array(d,masks,sizeof(*parts)); int known=1;
        for (size_t i=0;i<masks;i++) { parts[i]=val(item(mask_args,i)); if (dynamic(parts[i])) known=0; }
        if (known) def_setting(ctx,"masks:",dest,rdb_tuple(d,parts,masks),mask,"semantic.rdb.def_mask_layers",
                               "The component mask layer list differs for the same DEF file");
    }
    for (size_t i=1;i<svrf_count(ms);i++) {
        V *m=item(ms,i);
        if (is_node(m,N_RdbDefLayerMap)) { input(ctx,d,get(m,"layer")); continue; }
        Str key=head(m); V *args=get(m,"arguments"),*a=item(args,0),*b=item(args,1); double x;
        if (equals(key,"COMPONENTS")) component(ctx,d,m,masks);
        else if (equals(key,"ARRAYVIASPACING")) {
            def_value(ctx,b,1);
            if (!mode(ctx,"DETECTARRAYVIAS","YES",0)) ERR(m,"option_conflict","ARRAYVIASPACING requires DETECTARRAYVIAS YES");
            if (def_slot(ctx,"spacing:",val(a),a)) ERR(a,"spacing_layer","Only one array spacing is allowed per LEF/DEF layer");
            if (def_number(d,b,&x) && x<0) ERR(b,"spacing","Array via spacing must be nonnegative");
        } else if (equals(key,"SPECIALNETATTRIBUTES") && !mode(ctx,"NEWNETMODE","SPECIALNETS",0))
            ERR(m,"option_conflict","SPECIALNETATTRIBUTES requires NEWNETMODE SPECIALNETS");
        else if (equals(key,"OUTPUTLEF") && mode(ctx,"VIAMODE","DEF",1))
            ERR(m,"option_conflict","OUTPUTLEF cannot be used with VIAMODE DEF");
        else if (equals(key,"OUTPUTLEFPRECISION") || equals(key,"OUTPUTDEFPRECISION")) {
            def_value(ctx,a,1);
            if (!precision_value(ctx,d,a,&x)) continue;
            if (!isfinite(x) || x<1 || !is_integer(x) || !integral_operand(d,a,def_prior_scalar,ctx) ||
                (equals(key,"OUTPUTLEFPRECISION") && !precision(x)))
                ERR(a,"precision","Invalid output precision for this DEF operation");
            else if (equals(key,"OUTPUTDEFPRECISION") && mode(ctx,"DEFMODE","ENH",1) && mode(ctx,"VIAMODE","NEWLEF",0)) {
                V *lef=item(get(setting(ctx,"OUTPUTLEFPRECISION"),"arguments"),0); double y;
                if (precision_value(ctx,d,lef,&y) && precision(y) && integral_operand(d,lef,def_prior_scalar,ctx) &&
                    (!precision(x) || (int)y%(int)x))
                    ERR(a,"precision","DEF and LEF output precisions are incompatible");
            }
        } else if (equals(key,"VIANAMEPREFIX")||equals(key,"VIASTACK")) via(ctx,d,m,equals(key,"VIASTACK"));
        else if (equals(key,"VIAAUTOFIX")||equals(key,"INCOMPLETEVIAMODE")) {
            for (size_t j=0;j<svrf_count(args);j++) def_value(ctx,item(args,j),1);
        } else if (equals(key,"DIEAREA")) {
            for (size_t j=0;j<svrf_count(args);j++) {
                V *pt=item(args,j),*xv=get(pt,"x"),*yv=get(pt,"y");
                if (!is_node(xv,N_OperationClause)) def_value(ctx,xv,1);
                if (!is_node(yv,N_OperationClause)) def_value(ctx,yv,1);
            }
        }
    }
}
