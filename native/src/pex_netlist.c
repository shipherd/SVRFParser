#include "measurement_fields.h"
#include <math.h>

enum { OUTPUT_REQUEST=1, VIA_MODEL };
enum { HSP=1, DSP=2, SPE=4, SPEC=8, ELD=16, CAL=32, SPI=64, COMMON=HSP|DSP|SPE|SPEC|ELD|CAL };
static const char *const formats[]={"HSPICE","DSPF","SPEF","SPECTRE","ELDO","CALIBREVIEW","SPICE",NULL};
static const char *const models[]={"LUMPED","DISTRIBUTED",NULL};
static const char *const stack_keys[]={"CELL","CALIBRATED","FILE","CORNER","SUBNODE","FLIP",NULL};
static const char *const suffixes[]={"CALIBRATED","DBU","VIRTUALCONNECT","LEADINGX","MINIMUM","RMINWIDTH","YES","NO",NULL};

/* Keep the token table and the per-format masks in the same order. */
#define NETLIST_OPTIONS(X) \
    X(LAYOUTNAMES,COMMON|SPI) X(SOURCENAMES,COMMON|SPI) X(SCHEMATICONLY,COMMON|SPI) X(SOURCEBASED,COMMON|SPI) \
    X(PRIMETIME,DSP|SPE) X(MPOWER,DSP|CAL) X(TOTEM,DSP) X(QUICKCAP,SPI) \
    X(BUSDELIM,DSP|SPE) X(CLAYER,COMMON) X(CLOCATION,COMMON) X(COORDSCALE,COMMON) \
    X(FLATTENXCELLS,HSP|DSP) X(GROUND,COMMON) X(ICELLMAP,CAL) X(LAYERMAP,DSP) \
    X(LISTPROBES,HSP|SPEC|ELD) X(LOCATION,COMMON) X(MAPNAMES,SPE) X(MLAYER,COMMON) \
    X(MULTITXTPORT,DSP) X(MULTIVALUES,SPE) X(NETNAME,DSP) X(NODELOCATION,SPE) \
    X(NOINSTANCESECTION,DSP) X(NOINSTANCEX,HSP|DSP|SPE|SPEC|CAL) X(NOTOPSUBCKT,DSP) \
    X(PINDELIM,SPE|CAL) X(PINNAMESEP,HSP) X(PRUNE,HSP|DSP|ELD) X(RACTUAL,COMMON) \
    X(RAREA,HSP|DSP|SPE) X(RCNAMED,HSP|DSP|ELD) X(RLAYER,COMMON) X(RLENGTH,COMMON) \
    X(RLOCATION,COMMON) X(RSCALE,COMMON) X(RSHEET,COMMON) X(RSHEETSI,COMMON) \
    X(RTHICKNESS,COMMON) X(RVIACOUNT,HSP|DSP|SPE|SPEC|ELD) X(RWIDTH,COMMON) \
    X(SEPARATOR,COMMON) X(SINGLEFILE,HSP|SPEC|ELD) X(STRINGQUOTES,COMMON) X(TCOEFF,HSP|DSP|SPEC|ELD|CAL)
#define AS_KEY(k,m) K_##k,
enum { K_NONE, NETLIST_OPTIONS(AS_KEY) K_LAYOUT, K_SOURCE, K_MASK, K_COUNT };
#undef AS_KEY
#define AS_NAME(k,m) #k,
static const char *const keys[]={NETLIST_OPTIONS(AS_NAME) NULL};
static const char *const model_keys[]={NETLIST_OPTIONS(AS_NAME) "LAYOUT","SOURCE","MASK",NULL};
#undef AS_NAME
#define AS_MASK(k,m) m,
static const unsigned allowed[]={0, NETLIST_OPTIONS(AS_MASK) COMMON|SPI,COMMON|SPI,COMMON|SPI};
#undef AS_MASK
#undef NETLIST_OPTIONS

int pex_netlist_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") || !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    if (svrf_count(words)==3 && equals(svrf_text(svrf_at(words,2)),"3DIC")) return VIA_MODEL;
    if (svrf_count(words)!=2) return 0;
    /* A legacy subcommand can have the short head and a scalar argument list. */
    const V *first=svrf_at(svrf_field(n,"arguments"),0);
    return !first || is_node(first,N_TraceName) || is_node(first,N_StringLiteral) ||
           is_node(first,N_GeometryOption) ? OUTPUT_REQUEST : 0;
}

static int key_at(const Parser *p,size_t i,const char *const words[]) {
    int k=measure_key(p,i,words);
    return k && compact_field_end(p,i,1)==i+1 ? k : 0;
}

static int reserved(const Parser *p,size_t i,const char *const words[]) {
    return key_at(p,i,words) || ((words==keys || words==model_keys) &&
                                 (key_at(p,i,formats) || key_at(p,i,suffixes)));
}

/* Does the following operation need this token as its left input? */
enum { CLOSED_SLOT, OPEN_SLOT, OPTIONAL_NAME_SLOT };
static int layer_input(const Parser *p,size_t i,int value_slot) {
    if (!infix_line(p,i)) return 0;
    if (at(p,i,"(")) return 1;
    size_t op=name_end(p,i),end;
    if (at(p,op+1,":") || at(p,op+1,"::") || field_definition(p,op) || compact_field_end(p,op,1)!=op+1)
        return 0;
    const ExprHead *head=expression_head(p,op,&end);
    if (!head) end=op+1;
    size_t word=end-1,arg=nonl(p,end);
    static const char *const by[]={"BY",NULL};
    static const char *const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (at(p,word,"SIZE")) return measure_key(p,arg,by);
    if (at(p,word,"RECTANGLE")) return rectangle_postfix(p,end);
    if (at(p,word,"HOLES") && measure_key(p,arg,holes)) return 1;
    if (at(p,word,"COPY") || at(p,word,"DONUT") || at(p,word,"HOLES"))
        return !can_expr(p,arg) || field_definition(p,arg) || (arg>end && field_starts_statement(p,arg));
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH || head->kind==H_NEIGHBOR)) ||
        at(p,word,"ANGLE")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,word,"AND") && has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
    if (value_slot==OPTIONAL_NAME_SLOT && at(p,word,"AND") && reserved(p,arg,keys)) return 0;
    Parser view=*p;
    view.i=i;
    int name_filter=head && (head->kind==H_NET_NAMES || head->kind==H_TEXT);
    if (!name_filter && !next_layer_infix(&view)) return 0;
    /* Only an open value slot can take a name before a complete prefix
       operation. Otherwise a multi-input Boolean operation owns all inputs. */
    if (!name_filter && !value_slot) return 1;
    size_t right=measure_atom_end(p,arg);
    if (right==SIZE_MAX) return 1;
    if (name_filter) {
        static const char *const fields[]={"PRIMARY","DEPTH","CASE","UNIQUE","INSIDE",NULL};
        size_t name=nonl(p,right);
        if (at(p,name,"?")) return 0;
        return !part(p,name) || field_definition(p,name) || field_starts_statement(p,name) ||
               (name!=right && infix_line(p,name)) || (head->kind==H_TEXT && measure_key(p,name,fields));
    }
    if (at(p,word,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 0;
    return measure_atom_end(p,right)==SIZE_MAX ||
           (has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) ||
           field_definition(p,right) || field_starts_statement(p,right);
}

static void missing(Parser *p,size_t i,Str message) {
    if (i<p->limit && (field_starts_statement(p,i) || layer_input(p,i,CLOSED_SLOT))) {
        if (p->window.claimed<p->i) p->window.claimed=p->i;
        p->recovery_stop=i;
        syntax_at(p,i,message);
    }
    measure_issue(p,message,i);
}

static V *name_field(Parser *p,const char *const words[],const char *label,int optional,int quoted) {
    size_t i=nonl(p,p->i);
    int string=i<p->limit && p->t[i].tag==T_STR;
    int slot=optional ? OPTIONAL_NAME_SLOT : OPEN_SLOT;
    int blocked=reserved(p,i,words) || (quoted && !string) || layer_input(p,i,slot) ||
        (i<p->limit && p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1 && field_starts_statement(p,i));
    V *value=blocked ? NULL : field_literal(p,NULL,1);
    if (!value) {
        if (optional) return NULL;
        missing(p,i,join(p->d,lit(label),lit(quoted ? " requires a quoted value" : " requires a name")));
    }
    if (string && !closed_quoted_field(raw(p,i))) {
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=p->i;
        syntax_at(p,i,lit("Unterminated quoted netlist value"));
    }
    V *n=node(p->d,string ? N_StringLiteral : N_TraceName,range(p,i,p->i));
    field(n,string ? "value" : "name",value);
    return n;
}

static V *scale_field(Parser *p,const char *label,const char *const words[],int optional) {
    size_t i=nonl(p,p->i),j=at(p,i,"+") || at(p,i,"-") ? nonl(p,i+1) : i;
    if (j<p->limit && p->t[j].tag==T_NUM && !field_definition(p,j) && !layer_input(p,i,OPEN_SLOT)) {
        p->i=j+1;
        V *n=node(p->d,N_NumberLiteral,range(p,i,p->i));
        field(n,"value",numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),raw(p,j)) : raw(p,j)));
        return n;
    }
    if (i<p->limit && p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1 &&
        !reserved(p,i,words) && !field_starts_statement(p,i))
        return name_field(p,words,label,optional,0);
    if (!optional) missing(p,i,join(p->d,lit(label),lit(" requires a number or variable")));
    return NULL;
}

static const char *qualified(Parser *p,int k) {
    static const struct { int key; const char *suffix,*kind; } forms[]={
        {K_TOTEM,"CALIBRATED","TOTEM CALIBRATED"},
        {K_LAYERMAP,"CALIBRATED","LAYERMAP CALIBRATED"},
        {K_LOCATION,"DBU","LOCATION DBU"},
        {K_MULTITXTPORT,"VIRTUALCONNECT","MULTITXTPORT VIRTUALCONNECT"},
        {K_NOINSTANCEX,"LEADINGX","NOINSTANCEX LEADINGX"},
        {K_RWIDTH,"MINIMUM","RWIDTH MINIMUM"},
        {K_RWIDTH,"RMINWIDTH","RWIDTH RMINWIDTH"},
        {K_STRINGQUOTES,"YES","STRINGQUOTES YES"},
        {K_STRINGQUOTES,"NO","STRINGQUOTES NO"}
    };
    size_t i=nonl(p,p->i);
    if (key_at(p,i,suffixes) && (k==K_STRINGQUOTES || !layer_input(p,i,CLOSED_SLOT))) {
        for (size_t j=0;j<sizeof(forms)/sizeof(forms[0]);j++) {
            if (forms[j].key==k && at(p,i,forms[j].suffix)) {
                p->i=i+1;
                return forms[j].kind;
            }
        }
    }
    if (k==K_STRINGQUOTES) missing(p,i,lit("STRINGQUOTES requires YES or NO"));
    return keys[k-1];
}

static int legacy_command(const Parser *p,size_t i,int k,int named) {
    size_t end;
    /* Only an open naming slot can take LAYOUT before TEXT LAYER, TEXT DEPTH, etc. */
    if (k!=K_MASK) return (named ? manual_at(p,i,&end) : selector_command_at(p,i,&end))!=NULL;
    /* MASK Svdb can precede a definition or qualified operand named DIRECTORY. */
    if (!manual_at(p,i,&end)) return 0;
    size_t next=nonl(p,end);
    return !field_definition(p,end-1) && !at(p,next,":") && !at(p,next,"::");
}

static void output_request(Parser *p,V *args,const char *command) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    if (p->t[i].tag==T_END) return;
    int model=key_at(p,i,models);
    const char *const *words=model ? model_keys : keys;
    if (model) {
        p->i=i+1;
        add(d,args,measure_option(p,models[model-1],list(d),i));
    }
    add(d,args,name_field(p,formats,command,0,0));
    i=nonl(p,p->i);
    int fmt=key_at(p,i,formats);
    if (!fmt) missing(p,i,lit("Expected a netlist format"));
    p->i=i+1;
    V *fields=list(d),*scale=scale_field(p,formats[fmt-1],words,1);
    if (scale) add(d,fields,scale);
    add(d,args,measure_option(p,formats[fmt-1],fields,i));
    int k,named=0;
    while ((k=key_at(p,i=nonl(p,p->i),words))) {
        if (named && layer_input(p,i,CLOSED_SLOT)) break;
        if (k>=K_LAYOUT && legacy_command(p,i,k,named)) break;
        if (k<=K_SOURCEBASED || k==K_LAYOUT || k==K_SOURCE) named=1;
        const char *word=words[k-1];
        int quoted=k==K_BUSDELIM || k==K_PINDELIM || k==K_PINNAMESEP;
        p->i=i+1;
        fields=list(d);
        if (k==K_SOURCENAMES || k==K_SCHEMATICONLY || k==K_MASK) {
            V *name=name_field(p,words,word,1,0);
            if (name) add(d,fields,name);
        } else if (quoted || k==K_GROUND || k==K_SEPARATOR) {
            add(d,fields,name_field(p,words,word,0,quoted));
        } else if (k==K_RSCALE || k==K_COORDSCALE) {
            add(d,fields,scale_field(p,word,words,0));
        } else if (k<K_LAYOUT) word=qualified(p,k);
        add(d,args,measure_option(p,word,fields,i));
    }
}

static void via_model(Parser *p,V *args,const char *command) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    int selector=key_at(p,i,stack_keys);
    if (selector==1 || selector==2) {
        const char *word=stack_keys[selector-1];
        p->i=i+1;
        V *fields=list(d);
        add(d,fields,name_field(p,stack_keys,word,0,0));
        add(d,args,measure_option(p,word,fields,i));
    } else add(d,args,name_field(p,stack_keys,command,0,0));
    for (int k=2;stack_keys[k];k++) {
        i=nonl(p,p->i);
        if (key_at(p,i,stack_keys)!=k+1 || (k!=2 && layer_input(p,i,CLOSED_SLOT))) {
            if (k==2) missing(p,i,lit("PEX NETLIST 3DIC requires FILE"));
            continue;
        }
        p->i=i+1;
        V *fields=list(d);
        if (k!=5) add(d,fields,name_field(p,stack_keys,stack_keys[k],0,0));
        add(d,args,measure_option(p,stack_keys[k],fields,i));
    }
}

void parse_pex_netlist(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    if (kind==VIA_MODEL) via_model(p,args,command);
    else output_request(p,args,command);
    size_t i=nonl(p,p->i);
    if (at(p,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit(command));
    }
    if (layer_input(p,i,CLOSED_SLOT)) return;
    if (reserved(p,i,kind==VIA_MODEL ? stack_keys : keys) || at(p,i,",") || has(p,i,F_COMPARISON_SYMBOLS))
        measure_issue(p,join(p->d,lit("Unexpected option in "),lit(command)),i);
    if (i<p->limit && (p->t[i].tag==T_STR || p->t[i].tag==T_NUM) && !field_definition(p,i)) {
        p->window.ceiling=p->limit;
        p->window.claimed=p->recovery_stop=i+1;
        syntax_at(p,i,join(p->d,lit("Unexpected extra value after "),lit(command)));
    }
    measure_no_extra_field(p,command);
}

static void issue(Doc *d,const V *n,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(n));
}

static int valid_pin_separator(Str s,int k,unsigned fmt) {
    if (!s.size) return 1; /* Already diagnosed as an empty name. */
    if (k==K_PINDELIM) return equals(s,":") || equals(s,".") || (fmt==CAL && equals(s,"_"));
    int valid;
    return utf8_width((const unsigned char *)s.data,s.size,&valid)==s.size && valid;
}

void validate_pex_netlist(Doc *d,V *n,int kind) {
    const char *invalid="semantic.directive.invalid_value",*shape="semantic.directive.argument_shape";
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        issue(d,n,"semantic.directive.missing_argument","Expected a netlist request");
        return;
    }
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        const V *value=is_node(arg,N_GeometryOption) ? svrf_at(svrf_field(arg,"arguments"),0) : arg;
        if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
            issue(d,value,invalid,"Expected a nonempty name");
    }
    if (kind==VIA_MODEL) return;
    int model=is_node(svrf_at(args,0),N_GeometryOption);
    const char *const *words=model ? model_keys : keys;
    size_t format_index=model ? 2 : 1;
    const V *format=svrf_at(args,format_index),*first_option=NULL;
    Str name=svrf_text(svrf_field(format,"kind"));
    unsigned fmt=0;
    for (int f=0;formats[f];f++) if (equals(name,formats[f])) fmt=1u<<f;
    const V *scale=svrf_at(svrf_field(format,"arguments"),0);
    if (scale) {
        double x;
        if (fmt==SPE) issue(d,scale,shape,"SPEF does not take a scale");
        else if (is_node(scale,N_NumberLiteral) && (!numeric(d,scale,&x) || !isfinite(x) || x<=0))
            issue(d,scale,invalid,"Expected a positive netlist scale");
    }
    svrf_severity warning=d->options.strict ? SVRF_ERROR : SVRF_WARNING;
    int seen[K_COUNT]={0},mode=0,variant=0,dbu=0,width_qualified=0;
    for (size_t i=format_index+1;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        Str label=svrf_text(svrf_field(opt,"kind"));
        size_t end=0;
        while (end<label.size && label.data[end]!=' ') end++;
        Str base=sub(label,0,end);
        int k=1;
        while (words[k-1] && !equals(base,words[k-1])) k++;
        if (!words[k-1]) continue;
        int naming=k<=K_SOURCEBASED || k==K_LAYOUT || k==K_SOURCE;
        int variant_key=k>=K_PRIMETIME && k<=K_QUICKCAP;
        if (seen[k] || (naming && mode) || (variant_key && variant)) {
            issue(d,opt,shape,"Repeated or conflicting netlist option");
            continue;
        }
        seen[k]=1;
        if (naming) {
            mode=k;
            if (first_option) issue(d,opt,shape,"Expected naming choice before netlist options");
        } else if (variant_key) variant=k;
        else if (!first_option) first_option=opt;
        int location_dbu=equals(label,"LOCATION DBU");
        if (!(allowed[k]&fmt) || (location_dbu && fmt!=DSP) ||
            (equals(label,"NOINSTANCEX LEADINGX") && fmt!=DSP && fmt!=CAL)) {
            diagnostic(d,invalid,join(d,lit("Unsupported option for "),name),SVRF_ERROR,svrf_value_span(opt));
            continue;
        }
        const V *value=svrf_at(svrf_field(opt,"arguments"),0);
        if ((k==K_PINDELIM || k==K_PINNAMESEP) && !valid_pin_separator(svrf_text(svrf_field(value,"value")),k,fmt))
            diagnostic(d,invalid,join(d,lit("Invalid pin separator for "),name),SVRF_ERROR,svrf_value_span(value));
        if ((k==K_RSCALE || k==K_COORDSCALE) && is_node(value,N_NumberLiteral)) {
            double x;
            if (!numeric(d,value,&x) || !isfinite(x)) issue(d,value,invalid,"Expected a finite scale");
        }
        if (k==K_LOCATION && (mode==K_SCHEMATICONLY || mode==K_SOURCEBASED))
            issue(d,opt,shape,"LOCATION conflicts with the naming choice");
        if ((k==mode || k==variant) && variant==K_MPOWER && (allowed[K_MPOWER]&fmt) &&
            (mode==K_LAYOUTNAMES || mode==K_SOURCEBASED))
            diagnostic(d,shape,lit("MPOWER is disabled by the naming choice"),warning,svrf_value_span(opt));
        if ((k==K_TOTEM || k==K_LAYERMAP) && seen[K_TOTEM] && seen[K_LAYERMAP])
            diagnostic(d,shape,lit("TOTEM conflicts with LAYERMAP"),warning,svrf_value_span(opt));
        if (k==K_RWIDTH) width_qualified=end<label.size;
        if ((k==K_RACTUAL || k==K_RWIDTH) && seen[K_RACTUAL] && width_qualified)
            diagnostic(d,shape,lit("RACTUAL overrides the RWIDTH qualifier"),warning,svrf_value_span(opt));
        if ((location_dbu && seen[K_COORDSCALE]) || (k==K_COORDSCALE && dbu))
            issue(d,opt,shape,"LOCATION DBU conflicts with COORDSCALE");
        if (location_dbu) dbu=1;
    }
    if (!mode) issue(d,first_option ? first_option : format,shape,"Expected a netlist naming choice");
}
