#include "measurement_fields.h"
#include "pp_guards.h"
#include <math.h>

#define ITEM(a,i) ((V *)svrf_at((a),(i)))
static const char *const rdb_key[]={"RDB",NULL},*const db_keys[]={"BY","TOP","CELL","EXIT","MAG",NULL};
static const char *const axes[]={"X","Y","PLACE",NULL},*const layout_axes[]={"X","Y","PLACE","AUTO",NULL};
static const char *const formats[]={"GDS","GDSII","OASIS","ASCII","GDS2",NULL};
static const char *const map_keys[]={"GDS","GDSII","OASIS","ASCII","GDS2","TEXTTAG","PREFIX","APPEND","LAYERNAME","MAXIMUM",
    "USER","PSEUDO","TOP","COMBINE","PROPERTIES","PREC","INDEX","MAG","MAGX","MAGY","AREF","AUTOREF","SUBSTITUTE",NULL};
enum { MAP_TEXTTAG=6, MAP_PREFIX, MAP_APPEND, MAP_LAYERNAME, MAP_MAXIMUM, MAP_USER, MAP_PSEUDO,
       MAP_TOP, MAP_COMBINE, MAP_PROPERTIES, MAP_PREC, MAP_INDEX, MAP_MAG, MAP_MAGX, MAP_MAGY,
       MAP_AREF, MAP_AUTOREF, MAP_SUBSTITUTE };

typedef struct { const char *name; const char *const *words; size_t length; int minimum,scope,estimate; } CountLimit;
static const CountLimit counts[]={
#define COUNT(id,name,length,minimum,scope,estimate,...) {name,(const char *const[]){__VA_ARGS__},length,minimum,scope,estimate},
#include "result_count_limits.inc"
#undef COUNT
};
static const CountLimit *count_spec(int kind) {
    return kind>RC_COUNT_BEGIN && kind<RC_COUNT_END ? counts+(kind-RC_COUNT_BEGIN-1) : NULL;
}
int result_count_scope(int kind) {
    const CountLimit *spec=count_spec(kind);
    return spec ? spec->scope : COUNT_NONE;
}
static int count_head(const V *keys,size_t size) {
    for (size_t i=0;i<sizeof(counts)/sizeof(*counts);i++) {
        if (size!=counts[i].length) continue;
        size_t j=0;
        while (j<size && equals(svrf_text(svrf_at(keys,j)),counts[i].words[j])) j++;
        if (j==size) return RC_COUNT_BEGIN+1+(int)i;
    }
    return 0;
}
int result_control_name(const char *name) {
    if (virtual_typed_name(name)) return 1;
    if (strstr(name,"MAXIMUM"))
        for (size_t i=0;i<sizeof(counts)/sizeof(*counts);i++) if (!strcmp(name,counts[i].name)) return 1;
    return !strcmp(name,"LVS REPORT PINSWAPPED") || !strcmp(name,"MASK SVDB DIRECTORY") ||
           !strcmp(name,"LAYOUT MAGNIFY") || !strcmp(name,"LAYOUT PATH") || !strcmp(name,"LAYOUT PRIMARY") ||
           !strcmp(name,"LAYOUT PATH WIDTH MULTIPLE") || !strcmp(name,"LAYOUT PATH EXTENSION MULTIPLE") ||
           !strcmp(name,"LAYOUT PLACEMENT MULTIPLE") || !strcmp(name,"LAYOUT BUMP2") ||
           !strcmp(name,"LAYOUT PATH2") || !strcmp(name,"LAYOUT PRIMARY2") || !strcmp(name,"SOURCE PRIMARY") || !strcmp(name,"SOURCE PATH") ||
           !strcmp(name,"LVS REPORT WARNINGS") || !strcmp(name,"LAYOUT INPUT EXCEPTION SEVERITY") || !strcmp(name,"LAYOUT INPUT EXCEPTION RDB") ||
           !strcmp(name,"DRC MAGNIFY RESULTS") || !strcmp(name,"DRC CHECK MAP") ||
           !strcmp(name,"DRC RESULTS DATABASE") || !strcmp(name,"DRC RESULTS DATABASE LIBNAME") ||
           !strcmp(name,"ERC RESULTS DATABASE") || !strcmp(name,"DFM SUMMARY REPORT") ||
           !strcmp(name,"DRC CELL NAME") || !strcmp(name,"ERC CELL NAME") || !strcmp(name,"DRC SUMMARY REPORT") || !strcmp(name,"ERC SUMMARY REPORT");
}
int result_control(const V *n) {
    const V *k=svrf_field(n,"keywords"); size_t size=svrf_count(k);
    if (size<2) return 0;
    Str a=svrf_text(svrf_at(k,0)),b=svrf_text(svrf_at(k,1)),c=svrf_text(svrf_at(k,2));
    if (equals(a,"LAYOUT")) {
        if (equals(b,"SYSTEM")) return RC_LAYOUT_SYSTEM;
        if (equals(b,"SYSTEM2")) return RC_LAYOUT_SYSTEM2;
        if (size==3 && equals(b,"PLACEMENT") && equals(c,"MULTIPLE")) return RC_PLACEMENT_MULTIPLE;
        if (size==4 && equals(b,"PATH") && equals(svrf_text(svrf_at(k,3)),"MULTIPLE"))
            return equals(c,"WIDTH") ? RC_PATH_WIDTH_MULTIPLE : equals(c,"EXTENSION") ? RC_PATH_EXTENSION_MULTIPLE : 0;
        if (size==2) return equals(b,"PATH") ? RC_LAYOUT_PATH : equals(b,"PRIMARY") ? RC_LAYOUT_PRIMARY :
            equals(b,"MAGNIFY") ? RC_LAYOUT_MAG : equals(b,"PATH2") ? RC_LAYOUT_PATH2 :
            equals(b,"PRIMARY2") ? RC_LAYOUT_PRIMARY2 : equals(b,"BUMP2") ? RC_LAYOUT_BUMP2 : 0;
    }
    if (equals(a,"SOURCE")) {
        if (equals(b,"SYSTEM")) return RC_SOURCE_SYSTEM;
        if (size==2) return equals(b,"PRIMARY") ? RC_SOURCE_PRIMARY : equals(b,"PATH") ? RC_SOURCE_PATH : 0;
    }
    if (size<3) return 0;
    if (equals(a,"VIRTUAL") && equals(b,"CONNECT")) {
        if (equals(c,"DEPTH")) return RC_VC_DEPTH;
        if (equals(c,"BOX") && equals(svrf_text(svrf_at(k,3)),"COLON")) return RC_VC_BOX_COLON;
        if (size==4 && equals(c,"BOX") && equals(svrf_text(svrf_at(k,3)),"NAME")) return RC_VC_BOX_NAME;
        if (size==3 && equals(c,"NAME")) return RC_VC_NAME;
        if (size==3 && equals(c,"REPORT")) return RC_VC_REPORT;
    }
    if (size==3 && equals(a,"LVS") && equals(b,"CELL") && equals(c,"LIST")) return RC_LVS_CELL_LIST;
    for (size_t i=1;i<size;i++) if (equals(svrf_text(svrf_at(k,i)),"MAXIMUM")) return count_head(k,size);
    if (size!=3 && size!=4) return 0;
    if (size==3 && equals(a,"LVS") && equals(b,"REPORT") && equals(c,"PINSWAPPED")) return RC_PINS;
    if (size==3 && equals(a,"MASK") && equals(b,"SVDB") && equals(c,"DIRECTORY")) return RC_SVDB;
    if (size==3 && equals(a,"LVS") && equals(b,"REPORT") && equals(c,"WARNINGS")) return RC_WARNINGS;
    if (size==3 && equals(a,"DFM") && equals(b,"SUMMARY") && equals(c,"REPORT")) return RC_DFM_REPORT;
    if (size==3 && (equals(a,"DRC") || equals(a,"ERC"))) {
        if (equals(b,"CELL") && equals(c,"NAME")) return equals(a,"DRC") ? RC_DRC_CELLS : RC_ERC_CELLS;
        if (equals(b,"SUMMARY") && equals(c,"REPORT")) return equals(a,"DRC") ? RC_DRC_REPORT : RC_ERC_REPORT;
    }
    if (size==3 && equals(a,"ERC")) {
        return equals(b,"RESULTS") && equals(c,"DATABASE") ? RC_ERC_OUTPUT : 0;
    }
    if (size==3 && equals(a,"LVS") && equals(b,"EXECUTE") && equals(c,"ERC")) return RC_EXECUTE_ERC;
    if (equals(a,"DRC") && equals(b,"RESULTS") && equals(c,"DATABASE"))
        return size==3 ? RC_OUTPUT : equals(svrf_text(svrf_at(k,3)),"LIBNAME") ? RC_LIBNAME : 0;
    if (size==3 && equals(a,"DRC")) return equals(b,"MAGNIFY") && equals(c,"RESULTS") ? RC_GLOBAL :
        equals(b,"CHECK") && equals(c,"MAP") ? RC_MAP : 0;
    if (size==4 && equals(a,"LAYOUT") && equals(b,"INPUT") && equals(c,"EXCEPTION")) {
        Str last=svrf_text(svrf_at(k,3));
        return equals(last,"SEVERITY") ? RC_SEVERITY : equals(last,"RDB") ? RC_DATABASE : 0;
    }
    return 0;
}
static int take_key(Parser *p,const char *const keys[],size_t *at_index) {
    Parser v; size_t i=field_peek(p,&v); int k=measure_key(&v,i,keys);
    if (k) { claim_token(p,&v,i); p->i=i+1; if (at_index) *at_index=i; }
    return k;
}
static V *number(Parser *p,const char *const keys[],const char *op,const char *label) {
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,op,label);
}
static V *literal_field(Parser *p,int path,const char *required) {
    Parser v; size_t i=field_peek(p,&v); V *s=field_literal(p,NULL,path);
    if (!s) { if (required) measure_issue(p,lit(required),i); return NULL; }
    V *f=node(p->d,N_StringLiteral,range(p,i,p->i)); field(f,"value",strv(p->d,svrf_text(s))); return f;
}
static int literal_slot(Parser *p,const char *const keys[]) {
    Parser v; size_t i=field_peek(p,&v);
    return i<v.limit && (!keys || !measure_key(&v,i,keys)) && !field_starts_statement(&v,i) && !infix_line(&v,i);
}
static int compact_path(const Parser *p,size_t i) {
    if (i+1>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_NUM) || p->t[i].b.byte!=p->t[i+1].a.byte) return 0;
    return at(p,i+1,"/") || at(p,i+1,"\\") || (p->t[i].tag==T_NUM && (p->t[i+1].tag==T_ID || at(p,i+1,".")));
}
int take_result_destination(Parser *p,V *args,int path,int (*following_option)(const Parser *,size_t)) {
    Parser view; size_t i=field_peek(p,&view);
    if (!compact_path(&view,i) && !literal_slot(p,NULL) && !(following_option && i<view.limit &&
        !field_starts_statement(&view,i) && following_option(&view,i+1))) return 0;
    V *dest=literal_field(p,path,NULL);
    if (dest) add(p->d,args,dest);
    return dest!=NULL;
}
static void parse_output(Parser *p,V *args,int library,const char *op) {
    static const char *const options[]={"GDS","GDS2","GDSII","OASIS","ASCII","USER","PSEUDO","TOP","COMBINE",
        "INDEX","NOVIEW","PREFIX","APPEND","CBLOCK","NOCBLOCK","STRICT","NOSTRICT","AUTOMAP","SNAPREDUCE",
        "BEST_SPEED","BEST_COMPRESSION",NULL};
    if (!take_result_destination(p,args,!library,NULL)) return;
    size_t i; int k;
    while (!library && (k=take_key(p,options,&i))) {
        const char *key=options[k-1]; V *values=list(p->d);
        if (!strcmp(key,"PREFIX") || !strcmp(key,"APPEND"))
            add(p->d,values,literal_field(p,0,!strcmp(key,"PREFIX") ? "PREFIX requires a string" : "APPEND requires a string"));
        else if (!strcmp(key,"INDEX") && field_take(p,"NOVIEW")) key="INDEX NOVIEW";
        else if (!strcmp(key,"CBLOCK")) {
            if (field_take(p,"BEST_SPEED")) key="CBLOCK BEST_SPEED";
            else if (field_take(p,"BEST_COMPRESSION")) key="CBLOCK BEST_COMPRESSION";
        } else if (!strcmp(key,"USER") && field_take(p,"MERGED")) key="USER MERGED";
        add(p->d,args,measure_option(p,key,values,i));
    }
    measure_no_extra_field(p,op);
}
static void parse_severity(Parser *p,V *args,const char *op) {
    Doc *d=p->d; Parser v; size_t i=field_peek(p,&v);
    if (i>=v.limit || v.t[i].tag!=T_ID || field_definition(&v,i) || (i!=p->i && field_starts_statement(&v,i)))
        measure_issue(p,lit("Expected an exception name"),i);
    Str name=spelling(&v,i); claim_token(p,&v,i); p->i=i+1;
    if (equals(name,"MAGNIFICATION") && field_take(p,"AUTO")) name=lit("MAGNIFICATION AUTO");
    V *id=node(d,N_LayerRef,range(p,i,p->i)); field(id,"name",strv(d,name)); add(d,args,id);
    add(d,args,number(p,rdb_key,op,"a severity level"));
    if (take_key(p,rdb_key,&i)) {
        V *values=list(d),*label=literal_slot(p,NULL) ? literal_field(p,0,NULL) : NULL;
        if (label) add(d,values,label);
        add(d,args,measure_option(p,"RDB",values,i));
    }
}
static void parse_database(Parser *p,V *args,const char *op) {
    static const char *const by[]={"CELL","LAYER","EXCEPTION",NULL};
    static const char *const modes[]={"BY CELL","BY LAYER","BY EXCEPTION"};
    Doc *d=p->d; size_t i; int k;
    add(d,args,literal_field(p,1,"Expected an exception database filename"));
    while ((k=take_key(p,db_keys,&i))) {
        const char *key=db_keys[k-1]; V *values=list(d);
        if (k==1) {
            int mode=take_key(p,by,NULL);
            if (!mode) { measure_issue(p,lit("BY requires CELL, LAYER or EXCEPTION"),SIZE_MAX); return; }
            key=modes[mode-1];
        } else if (k==5) add(d,values,number(p,db_keys,op,"a magnification"));
        else { measure_require(p,k==4 ? "NONEMPTY" : "SPACE",key); key=k==4 ? "EXIT NONEMPTY" : k==2 ? "TOP SPACE" : "CELL SPACE"; }
        add(d,args,measure_option(p,key,values,i));
    }
}
static void parse_map(Parser *p,V *args,const char *op) {
    static const char *const limits[]={"RESULTS","VERTICES","PITCH",NULL};
    static const char *const limited[]={"MAXIMUM RESULTS","MAXIMUM VERTICES","MAXIMUM PITCH"};
    static const char *const labels[]={"TEXTTAG requires a name","PREFIX requires a name","APPEND requires a name","LAYERNAME requires a name"};
    Doc *d=p->d; Parser v; size_t i; int k;
    add(d,args,literal_field(p,0,"Expected a rule or group name"));
    i=field_peek(p,&v);
    int fmt=compact_path(&v,i) ? 0 : take_key(p,formats,&i);
    if (fmt) add(d,args,measure_option(p,formats[fmt-1],list(d),i));
    if (fmt!=4) for (int j=0;j<2;j++) {
        i=field_peek(p,&v);
        if (i>=v.limit || compact_path(&v,i) || (v.t[i].tag!=T_NUM && !at(&v,i,"(") && !at(&v,i,"+") && !at(&v,i,"-"))) break;
        add(d,args,number(p,map_keys,op,"a layer number or datatype"));
    }
    i=field_peek(p,&v);
    if (compact_path(&v,i) || literal_slot(p,map_keys)) { V *filename=literal_field(p,1,NULL); if (filename) add(d,args,filename); }
    while ((k=take_key(p,map_keys,&i))) {
        const char *key=map_keys[k-1]; V *values=list(d);
        if (k>=MAP_TEXTTAG && k<=MAP_LAYERNAME) add(d,values,literal_field(p,0,labels[k-MAP_TEXTTAG]));
        else if (k==MAP_MAXIMUM) {
            int m=take_key(p,limits,NULL);
            if (!m) { measure_issue(p,lit("MAXIMUM requires RESULTS, VERTICES or PITCH"),SIZE_MAX); return; }
            key=limited[m-1];
            if (m!=3 && field_take(p,"ALL")) key=m==1 ? "MAXIMUM RESULTS ALL" : "MAXIMUM VERTICES ALL";
            else add(d,values,number(p,map_keys,op,"a maximum"));
        } else if (k==MAP_PREC || (k>=MAP_MAG && k<=MAP_MAGY)) add(d,values,number(p,map_keys,op,"a positive factor"));
        else if (k==MAP_AREF) {
            add(d,values,literal_field(p,0,"AREF requires a cell name"));
            add(d,values,number(p,map_keys,op,"an array width")); add(d,values,number(p,map_keys,op,"an array length"));
            V *count=number(p,map_keys,op,NULL); if (count) add(d,values,count);
        } else if (k==MAP_AUTOREF && literal_slot(p,map_keys)) { V *prefix=literal_field(p,0,NULL); if (prefix) add(d,values,prefix); }
        else if (k==MAP_SUBSTITUTE) {
            V *coord; while ((coord=measure_arg(p,map_keys,SCALAR,50,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,op,NULL))) add(d,values,coord);
            if (svrf_count(values)<4 || svrf_count(values)%2) measure_issue(p,lit("SUBSTITUTE requires at least two coordinate pairs"),i);
        } else if (k==MAP_USER && field_take(p,"MERGED")) key="USER MERGED";
        else if (k==MAP_PSEUDO && field_take(p,"SNAPREDUCE")) key="PSEUDO SNAPREDUCE";
        else if (k==MAP_INDEX && field_take(p,"NOVIEW")) key="INDEX NOVIEW";
        add(d,args,measure_option(p,key,values,i));
    }
}
static int report_kind(int kind) { return kind==RC_DRC_REPORT || kind==RC_ERC_REPORT || kind==RC_DFM_REPORT; }
static int cell_kind(int kind) { return kind==RC_DRC_CELLS || kind==RC_ERC_CELLS; }
void parse_result_control(Parser *p,V *n,int kind,const char *op) {
    Doc *d=p->d; V *args=get(n,"arguments"); d->semantic_features|=HAS_RESULT_CONTROLS;
    if (virtual_fields(kind)) { parse_virtual_connect(p,args,kind); return; }
    if (layout_path_kind(kind) || top_cell_kind(kind) || kind==RC_SOURCE_PATH) { parse_layout_input(p,args,kind); return; }
    if (kind==RC_PINS || kind==RC_SVDB) { parse_pin_report(p,args,kind); return; }
    if (kind==RC_WARNINGS) { parse_report_warnings(p,n); return; }
    if (kind==RC_OUTPUT || kind==RC_LIBNAME || kind==RC_ERC_OUTPUT) { parse_output(p,args,kind==RC_LIBNAME,op); return; }
    if (layout_constant(kind)) {
        parse_layout_input(p,args,kind);
    } else if (count_spec(kind)) {
        static const char *const flags[]={"ESTIMATE","ALL",NULL};
        for (;;) {
            size_t i; int k=take_key(p,flags,&i);
            if (k) add(d,args,measure_option(p,flags[k-1],list(d),i));
            else { V *f=number(p,flags,op,NULL); if (!f) break; add(d,args,f); }
        }
    } else if (report_kind(kind) || cell_kind(kind)) {
        static const char *const reports[]={"REPLACE","APPEND","HIER","EXECUTED",NULL};
        static const char *const cells[]={"YES","NO","CELL","SPACE","XFORM","ALL",NULL};
        int report=report_kind(kind),k; size_t i;
        if (report && !take_result_destination(p,args,1,NULL)) return;
        const char *const *keys=report ? reports : cells;
        while ((k=take_key(p,keys,&i))) {
            const char *key=keys[k-1];
            if (!strcmp(key,"CELL") && field_take(p,"SPACE")) key="CELL SPACE";
            add(d,args,measure_option(p,key,list(d),i));
        }
    } else if (kind==RC_SEVERITY) parse_severity(p,args,op);
    else if (kind==RC_DATABASE) parse_database(p,args,op);
    else if (kind==RC_MAP) parse_map(p,args,op);
    else {
        const char *const *keys=kind==RC_LAYOUT_MAG ? layout_axes : axes;
        Parser v; size_t i=field_peek(p,&v); int k=measure_key(&v,i,keys);
        if (!k || k==3) add(d,args,number(p,keys,op,"a magnification"));
        while ((k=take_key(p,keys,&i))) {
            V *values=list(d);
            if (k<=2) add(d,values,number(p,keys,op,"a magnification"));
            add(d,args,measure_option(p,keys[k-1],values,i));
        }
    }
    measure_no_extra_field(p,op);
}

typedef struct { const char *name; int last; unsigned rdb,blocked,reserved; } Domain;
static const Domain domains[]={
#include "layout_exception_levels.inc"
};
static const Domain *domain(Str id) {
    size_t lo=0,hi=sizeof domains/sizeof *domains;
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2,n=strlen(domains[mid].name);
        int cmp=memcmp(id.data,domains[mid].name,id.size<n ? id.size : n);
        if (!cmp) cmp=(id.size>n)-(id.size<n);
        if (!cmp) return &domains[mid];
        if (cmp>0) lo=mid+1; else hi=mid;
    }
    return NULL;
}
int path_exception(Str id) { const Domain *row=domain(id); return row && row->blocked; }
static Str option(const V *f) { return svrf_text(svrf_field(f,"kind")); }
V *result_limit_field(V *args,int kind) {
    const CountLimit *spec=count_spec(kind);
    size_t i=(spec && spec->estimate && equals(option(ITEM(args,0)),"ESTIMATE")) ? 1u : 0u;
    V *f=ITEM(args,i);
    return svrf_count(args)==i+1 && (!is_node(f,N_GeometryOption) || equals(option(f),"ALL")) ? f : NULL;
}
static int has_option(const V *args,const char *key) {
    for (size_t i=0;i<svrf_count(args);i++) if (equals(option(svrf_at(args,i)),key)) return 1;
    return 0;
}
int directional_control(const V *args) {
    return has_option(args,"X") || has_option(args,"Y") || has_option(args,"MAGX") || has_option(args,"MAGY");
}
static void invalid(Doc *d,V *f,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(f));
}
static int role(Str key) {
    static const char *const unique[]={"X","Y","PLACE","TEXTTAG","PREFIX","APPEND","LAYERNAME","PROPERTIES",
        "PREC","MAG","MAGX","MAGY","AUTOREF","INDEX","MAXIMUM RESULTS","MAXIMUM VERTICES",NULL};
    for (int i=0;unique[i];i++) if (equals(key,unique[i])) return i+1;
    if (equals(key,"INDEX NOVIEW")) return 14;
    if (equals(key,"MAXIMUM RESULTS ALL")) return 15;
    if (equals(key,"MAXIMUM VERTICES ALL")) return 16;
    if (equals(key,"ASCII") || equals(key,"GDS") || equals(key,"GDSII") || equals(key,"GDS2") || equals(key,"OASIS")) return 17;
    if (equals(key,"USER") || equals(key,"USER MERGED") || equals(key,"PSEUDO") ||
        equals(key,"PSEUDO SNAPREDUCE") || equals(key,"TOP") || equals(key,"COMBINE")) return 18;
    return 0;
}
static void validate_output(Doc *d,V *n,V *args,V *first,int kind) {
    int library=kind==RC_LIBNAME;
    if (!first) {
        invalid(d,n,library ? "semantic.directive.argument_shape" : "semantic.directive.missing_argument",
                library ? "Expected a library name" : "Expected a results database filename"); return;
    }
    if (is_node(first,N_Include)) return;
    const char *bad="semantic.directive.invalid_value"; Str dest=svrf_text(get(first,"value"));
    if (!dest.size) invalid(d,first,bad,"Expected a nonempty library name or output filename");
    if (library) return;
    if (kind==RC_ERC_OUTPUT) {
        int last=0;
        for (size_t i=1;i<svrf_count(args);i++) {
            V *f=ITEM(args,i); Str k=option(f);
            int position=equals(k,"ASCII") ? 1 : equals(k,"TOP") || equals(k,"PSEUDO") ? 2 : 0;
            if (position<=last) { invalid(d,f,bad,"Expected optional ASCII followed by either PSEUDO or TOP"); return; }
            last=position;
        }
        return;
    }
    enum { FORMAT,MODE,INDEX,COMPRESSION,STRICTNESS,PREFIX,APPEND,AUTOMAP,SNAPREDUCE };
    unsigned seen=0; int oasis=0,ascii=1,compressed=0,strict=0;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *f=ITEM(args,i); Str k=option(f); int r=role(k),id;
        if (r==17) { id=FORMAT; oasis=equals(k,"OASIS"); ascii=equals(k,"ASCII"); }
        else if (r==18) id=MODE;
        else if (r==14) id=INDEX;
        else if (equals(k,"PREFIX")) id=PREFIX;
        else if (equals(k,"APPEND")) id=APPEND;
        else if (equals(k,"AUTOMAP")) id=AUTOMAP;
        else if (equals(k,"SNAPREDUCE")) id=SNAPREDUCE;
        else if (equals(k,"STRICT") || equals(k,"NOSTRICT")) { id=STRICTNESS; strict=equals(k,"STRICT"); }
        else if (equals(k,"NOCBLOCK") || equals(k,"CBLOCK") || equals(k,"CBLOCK BEST_SPEED") || equals(k,"CBLOCK BEST_COMPRESSION")) {
            id=COMPRESSION; compressed=!equals(k,"NOCBLOCK");
        } else id=-1;
        if (id<0 || (seen&(1u<<id))) { invalid(d,f,bad,"Unexpected or repeated results database option"); return; }
        seen|=1u<<id;
    }
    int pipe=dest.size>=5 && equals(upper(d,sub(dest,0,5)),"PIPE ");
    if ((!oasis && (seen&((1u<<INDEX)|(1u<<COMPRESSION)|(1u<<STRICTNESS)))) ||
        (ascii && (pipe || (seen&((1u<<PREFIX)|(1u<<APPEND))))) || (pipe && oasis && (compressed || strict)))
        invalid(d,n,bad,"Incompatible results database format and options");
}
void validate_result_control(Doc *d,V *n,int kind,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx,
                             PreservedLayers *preservation,PPRegion *region) {
    V *args=get(n,"arguments"),*first=ITEM(args,0);
    if (report_kind(kind) || cell_kind(kind)) {
        int report=report_kind(kind),enabled=equals(option(first),"YES"),last=0;
        const char *bad="semantic.directive.invalid_value";
        if (!first) { invalid(d,n,"semantic.directive.missing_argument",report ? "Expected a report filename" : "Expected YES or NO"); return; }
        if (report) {
            if (is_node(first,N_Include)) return;
            if (!svrf_text(get(first,"value")).size) invalid(d,first,bad,"Expected a nonempty report filename");
        } else if (!enabled && !equals(option(first),"NO")) { invalid(d,first,bad,"Expected YES or NO before cell signature options"); return; }
        for (size_t i=1;i<svrf_count(args);i++) {
            V *f=ITEM(args,i); Str k=option(f); int pos=0;
            if (report) {
                if (equals(k,"APPEND") || equals(k,"REPLACE")) pos=1;
                else if (equals(k,"HIER")) pos=2;
                else if (kind==RC_DRC_REPORT && equals(k,"EXECUTED")) pos=3;
            } else if (enabled) pos=equals(k,"CELL SPACE") ? 1 : equals(k,"XFORM") ? 2 : equals(k,"ALL") ? 3 : 0;
            if (pos<=last) { invalid(d,f,bad,"Unexpected, repeated or out-of-order output option"); return; }
            last=pos;
        }
        return;
    }
    if (kind==RC_OUTPUT || kind==RC_LIBNAME || kind==RC_ERC_OUTPUT) { validate_output(d,n,args,first,kind); return; }
    const CountLimit *spec=count_spec(kind);
    if (spec) {
        V *f=result_limit_field(args,kind); double x;
        if (!f) invalid(d,n,first ? "semantic.directive.argument_shape" : "semantic.directive.missing_argument",
                        "Expected one maximum count or ALL");
        else if (!is_node(f,N_GeometryOption)) {
            visit(ctx,f);
            if (checked_finite_scalar(d,f,&x,lookup,ctx) &&
                (trunc(x)!=x || x<spec->minimum || !integral_operand(d,f,lookup,ctx)))
                invalid(d,f,"semantic.directive.invalid_value","Invalid maximum count");
        }
        return;
    }
    if (kind==RC_SEVERITY) {
        const Domain *row=domain(svrf_text(get(first,"name"))); V *v=ITEM(args,1),*rdb=ITEM(args,2); double x=0;
        if (!row) invalid(d,first,"semantic.layout_exception.unknown_name","Unknown input exception name");
        visit(ctx,v); int known=checked_scalar(d,v,&x,lookup,ctx);
        if (known && (trunc(x)!=x || x<0 || !integral_operand(d,v,lookup,ctx) ||
                      (row && (x>row->last || (row->reserved & (1u<<(unsigned)x))))))
            invalid(d,v,"semantic.layout_exception.level","Severity must be an integer in the range for this exception");
        else if (row) {
            unsigned bit=known ? 1u<<(unsigned)x : 0u;
            if (rdb && (!row->rdb || (known && !(row->rdb&bit))))
                invalid(d,rdb,"semantic.layout_exception.rdb_level","This exception and severity cannot write to an RDB");
            if (row->blocked&bit) block_path_setting(preservation,n,region);
        }
        return;
    }
    unsigned seen=0;
    if (kind==RC_DATABASE) {
        if (!svrf_text(get(first,"value")).size) invalid(d,first,"semantic.layout_exception.filename","Expected a nonempty exception database filename");
        for (size_t i=1;i<svrf_count(args);i++) {
            V *f=ITEM(args,i); Str key=option(f); unsigned bit=equals(key,"MAG") ? 1u : equals(key,"EXIT NONEMPTY") ? 2u :
                equals(key,"TOP SPACE") || equals(key,"CELL SPACE") ? 4u : 8u;
            if (seen&bit) invalid(d,f,"semantic.layout_exception.option","Repeated or conflicting exception database option");
            seen|=bit;
            if (bit==1u) {
                V *v=ITEM(get(f,"arguments"),0); double x; visit(ctx,v);
                if (checked_scalar(d,v,&x,lookup,ctx) && x<=0) invalid(d,v,"semantic.layout_exception.magnification","Database magnification must be positive");
            }
        }
        return;
    }
    const char *bad="semantic.directive.invalid_value";
    int array=0,pitch=0,substitutes=0,filename=0,gds=has_option(args,"GDS") || has_option(args,"GDSII") || has_option(args,"GDS2");
    int aref=has_option(args,"AREF"),auto_ref=has_option(args,"AUTOREF");
    Str fmt={0}; V *dest=NULL;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *f=ITEM(args,i);
        if (is_node(f,N_StringLiteral)) dest=f;
        Str key=option(f); if (!fmt.size && role(key)==17) fmt=key;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=ITEM(args,i);
        if (!is_node(f,N_GeometryOption)) { if (i && is_node(f,N_StringLiteral)) filename=1; continue; }
        Str key=option(f); int code=role(key); unsigned bit=code ? 1u<<code : 0u;
        if (seen&bit) invalid(d,f,bad,"Repeated or conflicting results option");
        seen|=bit;
        int sub=equals(key,"SUBSTITUTE") || equals(key,"MAXIMUM PITCH");
        if (equals(key,"AREF")) { pitch=0; substitutes=0; }
        else if (array && equals(key,"MAXIMUM PITCH")) {
            if (pitch || substitutes) invalid(d,f,"semantic.check_map.pitch_order","One maximum pitch may precede the substitute polygons of an AREF");
            pitch=1;
        } else if (equals(key,"SUBSTITUTE")) substitutes=1;
        if (sub && !array) invalid(d,f,bad,"Array geometry options require a preceding AREF");
        if ((equals(fmt,"ASCII") && (equals(key,"PREFIX") || equals(key,"APPEND") || equals(key,"TEXTTAG") || equals(key,"PROPERTIES"))) ||
            (fmt.size && !equals(fmt,"OASIS") && equals(key,"PSEUDO SNAPREDUCE")))
            invalid(d,f,"semantic.check_map.option_format","This map option is incompatible with the output format");
        if (equals(key,"PROPERTIES") && (aref || auto_ref))
            invalid(d,f,"semantic.check_map.properties_array","Array output cannot be combined with PROPERTIES");
        if (equals(key,"AUTOREF") && !svrf_count(get(f,"arguments")) && i+1<svrf_count(args))
            invalid(d,f,"semantic.check_map.autoref_position","AUTOREF without a prefix must be last");
        array=sub || equals(key,"AREF");
    }
    int dir=directional_control(args),mag=has_option(args,"MAG");
    if (dir && (kind==RC_GLOBAL ? has_option(args,"PLACE") || !is_node(first,N_GeometryOption) : mag || aref || auto_ref))
        invalid(d,n,bad,"Directional magnification conflicts with this results option");
    if (kind==RC_MAP) {
        if (dest && equals(fmt,"ASCII")) {
            Str path=svrf_text(get(dest,"value"));
            if (path.size>=5 && equals(upper(d,sub(path,0,5)),"PIPE "))
                invalid(d,dest,"semantic.check_map.option_format","A pipe cannot receive ASCII map output");
        }
        if (!filename && (mag || dir || has_option(args,"PREC")))
            invalid(d,n,"semantic.check_map.filename","Per-map precision and magnification require an explicit filename");
        if (auto_ref && (aref || has_option(args,"ASCII") || has_option(args,"OASIS")))
            invalid(d,n,bad,"AUTOREF requires GDS output and cannot be combined with AREF");
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        V *f=ITEM(args,i); int opt=is_node(f,N_GeometryOption); V *values=opt ? get(f,"arguments") : NULL;
        Str key=opt ? option(f) : lit(kind==RC_GLOBAL ? "MAG" : "LAYER");
        for (size_t j=0;j<(opt ? svrf_count(values) : 1);j++) {
            V *v=opt ? ITEM(values,j) : f; if (is_node(v,N_StringLiteral)) continue;
            int array_count=equals(key,"AREF") && j==3;
            int maximum=equals(key,"MAXIMUM RESULTS") || equals(key,"MAXIMUM VERTICES");
            int integer=array_count || maximum || equals(key,"LAYER");
            double x;
            visit(ctx,v);
            if (integer ? !checked_finite_scalar(d,v,&x,lookup,ctx) : !checked_scalar(d,v,&x,lookup,ctx)) continue;
            int fractional=integer && (trunc(x)!=x || !integral_operand(d,v,lookup,ctx));
            if ((equals(key,"X") || equals(key,"Y") || equals(key,"MAG") || equals(key,"MAGX") ||
                 equals(key,"MAGY") || equals(key,"PREC") || (equals(key,"AREF") && j!=3)) && x<=0)
                invalid(d,v,bad,"Expected a positive dimension or results factor");
            else if (array_count && (fractional || x<=0)) invalid(d,v,bad,"Expected a positive integer array count");
            else if (maximum && (fractional || x<(equals(key,"MAXIMUM VERTICES") ? 4 : 0)))
                invalid(d,v,bad,"Invalid results or vertex count");
            else if (equals(key,"LAYER") && (fractional || x<0 || x>(gds ? 65535.0 : 4294967295.0)))
                invalid(d,v,bad,"Invalid output layer or datatype");
        }
    }
}
