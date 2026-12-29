#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { GLOBAL_NETS=1, GROUND_LAYER, MOSFET_PROPERTY, VIA_DEVICE };
static const char shape[]="semantic.directive.argument_shape";

int pex_netlist_pairs_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"PEX") || !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    Str third=svrf_text(svrf_at(words,2));
    if (svrf_count(words)==3 && equals(third,"GROUNDLAYER")) return GROUND_LAYER;
    if (svrf_count(words)!=4) return 0;
    Str last=svrf_text(svrf_at(words,3));
    if (equals(third,"GLOBAL") && equals(last,"NETS")) return GLOBAL_NETS;
    if (equals(third,"MOSFET") && equals(last,"PROPERTY")) return MOSFET_PROPERTY;
    if (equals(third,"VIA") && equals(last,"DEVICE")) return VIA_DEVICE;
    return 0;
}

static size_t qualifier(const Parser *p,size_t i) {
    /* Like EXTRACT, netlist names can wrap before a qualifier, never between it and its component. */
    size_t sep=nonl(p,i+1);
    return at(p,sep,":") || at(p,sep,"::") ? sep : SIZE_MAX;
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t sep;
    while ((sep=qualifier(p,i))!=SIZE_MAX) {
        if (!part(p,sep+1)) return sep;
        if (p->t[i].b.byte==p->t[sep].a.byte && p->t[sep].b.byte!=p->t[sep+1].a.byte) return sep;
        i=sep+1;
    }
    return i+1;
}

static int statement_at(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID || qualifier(p,i)!=SIZE_MAX) return 0;
    size_t end;
    if (at(p,i,"MASK")) return manual_at(p,i,&end)!=NULL;
    return field_starts_statement(p,i);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte) return 0;
    size_t arg=nonl(p,op+1);
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || statement_at(p,end);
    }
    return 0;
}

/* A complete prefix operation needs no input from the open net list. */
static int prefix_operation(const Parser *p,size_t op,size_t left) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    size_t end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    size_t op;
    if (part(p,i)) {
        op=local_name_end(p,i);
        if (at(p,op,":") || at(p,op,"::")) return 0;
        if (statement_at(p,i)) return 1;
    } else if (at(p,i,"(")) op=measure_atom_end(p,i);
    else return p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}");
    if (op>=p->limit || p->t[op].tag!=T_ID || qualifier(p,op)!=SIZE_MAX || field_definition(p,op)) return 0;
    if (postfix(p,op)) return 1;
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if (at(p,i,"(")) return has(p,op,F_INFIX_BP) && !at(p,op,"BY");
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return rectangle_postfix(p,end);
    size_t left=nonl(p,h ? end : op+1);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"NOT ANGLE"))) return has(p,left,F_COMPARISON_SYMBOLS);
    return !prefix_operation(p,op,left);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *pair_field(Parser *p,size_t i,int kind,int layer) {
    Doc *d=p->d;
    int number=p->t[i].tag==T_NUM;
    if (layer && (number || at(p,i,"+") || at(p,i,"-"))) {
        size_t j=number ? i : nonl(p,i+1);
        if (j>=p->limit || p->t[j].tag!=T_NUM || (j!=i && boundary(p,j)))
            issue(p,i,"Expected an original layer number");
        Str digits=raw(p,j);
        if (at(p,i,"-")) digits=join(d,lit("-"),digits);
        p->i=j+1;
        return measure_item(p,N_NumberLiteral,"value",numv(d,digits),i);
    }

    /* Numeric net names keep their spelling, including any qualifiers. */
    if (!part(p,i) || (number && kind!=GLOBAL_NETS && kind!=GROUND_LAYER))
        issue(p,i,"Expected a netlist name");
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,"Incomplete qualified name");
    for (size_t j=i;j<end;j++) {
        Tag tag=p->t[j].tag;
        if (tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,"Unterminated name");
        if (tag==T_ID && memchr(raw(p,j).data,'?',raw(p,j).size)) issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
    Str source=pack(p,i,end,0,0,0);
    if (!layer) return measure_item(p,N_TraceName,"name",strv(d,source),i);
    Str name=pack(p,i,end,0,1,1);
    V *value=equal(name,source) ? strv(d,name) : spelled_str(d,name,source,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

void parse_pex_netlist_pairs(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i;
    while (!boundary(p,i=nonl(p,p->i))) {
        int layer=(kind==GROUND_LAYER || kind==VIA_DEVICE) && svrf_count(args)%2==0;
        add(p->d,args,pair_field(p,i,kind,layer));
    }
    p->window=outer;
}

void validate_pex_netlist_pairs(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    if (!count)
        result_config_note(d,n,"semantic.directive.missing_argument","Expected a netlist argument",1);
    else if (count%2 && (kind==GROUND_LAYER || kind==VIA_DEVICE))
        result_config_note(d,n,shape,"Expected a name for each LVS layer",1);
    else if (count%2 && kind==MOSFET_PROPERTY)
        result_config_note(d,(V *)svrf_at(args,count-1),shape,"Unpaired MOSFET property",0);
    /* Named LVS layers, like those in PEX MAP, may be supplied externally. */
    for (size_t i=0;i<count;i++) {
        V *arg=(V *)svrf_at(args,i);
        if (is_node(arg,N_NumberLiteral) && original_layer_number(d,arg)<0)
            result_config_note(d,arg,"semantic.pex.layer_number","Original layer number must be an integer from 0 to 1048575",1);
        if (is_node(arg,N_StringLiteral) && !svrf_text(get(arg,"value")).size)
            result_config_note(d,arg,"semantic.directive.invalid_value","Expected a nonempty name",1);
    }
}

typedef struct Binding {
    struct Binding *next;
    Str key,value;
    int kind,number;
    PPRegion *region;
} Binding;

typedef struct {
    PPIndex *guards;
    PPPath *outputs,*via_formats,*layout,*other;
    Binding **buckets;
    size_t capacity;
} Config;

/* Only TraceName retains component quotes. Decode once, before folding case. */
static Str trace_components(Doc *d,Str text) {
    if (!memchr(text.data,'"',text.size) && !memchr(text.data,'\'',text.size)) return text;
    char *buf=alloc_mem(d,text.size);
    size_t n=0,i=0;
    while (i<text.size) {
        char ch=text.data[i++];
        if (ch!='"' && ch!='\'') {
            buf[n++]=ch;
            continue;
        }
        size_t start=i-1;
        while (i<text.size) {
            char c=text.data[i++];
            if (c==ch) break;
            if (c=='\\' && i<text.size) i++;
        }
        Str part=decoded(d,sub(text,start,i));
        memcpy(buf+n,part.data,part.size);
        n+=part.size;
    }
    return (Str){buf,n};
}

static Str name_key(Doc *d,const V *arg) {
    Str text=svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
    if (is_node(arg,N_TraceName)) text=trace_components(d,text);
    return upper(d,text);
}

static Binding **bucket(Config *c,Str key,int number) {
    return c->buckets+(number<0 ? str_hash(key) : (size_t)number)%c->capacity;
}

static void bind_pair(Doc *d,Config *c,PPRegion *region,int kind,Str key,int number,Str target,V *site) {
    Binding **slot=bucket(c,key,number);
    PPPath *conflicts=NULL;
    for (Binding *b=*slot;b;b=b->next) {
        if (b->kind!=kind || b->number!=number || !equal(b->key,key)) continue;
        if (!equal(b->value,target)) pp_remember(c->guards,&conflicts,b->region);
    }
    int level=pp_coverage(c->guards,conflicts,region);
    if (level && kind==MOSFET_PROPERTY)
        result_config_note(d,site,"semantic.pex.property_pair","MOSFET property already has a different partner",0);
    else if (level)
        result_config_note(d,site,"semantic.pex.netlist_map_conflict","Conflicting mappings for one LVS layer",level==2);
    Binding *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Binding){*slot,key,target,kind,number,region};
    *slot=entry;
}

static void pairs(Doc *d,Config *c,PPRegion *region,int kind,V *args) {
    for (size_t i=0;i+1<svrf_count(args);i+=2) {
        V *first=(V *)svrf_at(args,i),*second=(V *)svrf_at(args,i+1);
        int number=-1;
        Str key=lit(""),target=name_key(d,second);
        if (!target.size) continue;
        if (is_node(first,N_NumberLiteral)) {
            number=original_layer_number(d,first);
            if (number<0) continue;
        } else {
            key=name_key(d,first);
            if (!key.size) continue;
        }
        if (kind==MOSFET_PROPERTY) {
            if (equal(key,target)) {
                result_config_note(d,second,"semantic.pex.property_pair","A property cannot swap with itself",0);
                continue;
            }
            bind_pair(d,c,region,kind,target,-1,key,second);
        }
        bind_pair(d,c,region,kind,key,number,target,first);
    }
}

/* Index exact exclusions by name, wildcard exclusions by their fixed hierarchy. */
enum { EXACT=VIA_DEVICE+1, RECURSIVE, PATTERN, RECURSIVE_PATTERN };

static size_t leaf_start(Str net) {
    size_t i=net.size;
    while (i && net.data[i-1]!='/') i--;
    return i;
}

static void exclude(Doc *d,Config *c,PPRegion *region,V *args) {
    int recursive=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) {
            recursive|=equals(svrf_text(svrf_field(arg,"kind")),"RECURSIVE");
            continue;
        }
        Str net=name_key(d,arg);
        size_t start=leaf_start(net);
        if (!net.size || (recursive && start) || memchr(net.data,'?',start)) continue;
        int pattern=memchr(net.data,'?',net.size)!=NULL;
        Str key=pattern ? sub(net,0,start) : net;
        int kind=pattern ? (recursive ? RECURSIVE_PATTERN : PATTERN) : (recursive ? RECURSIVE : EXACT);
        Binding **slot=bucket(c,key,-1);
        Binding *entry=alloc_mem(d,sizeof(*entry));
        *entry=(Binding){*slot,key,sub(net,start,net.size),kind,-1,region};
        *slot=entry;
    }
}

static void lookup_exclusions(Config *c,PPPath **matches,int kind,Str key,Str leaf) {
    for (Binding *b=*bucket(c,key,-1);b;b=b->next) {
        if (b->kind!=kind || !equal(b->key,key)) continue;
        if (kind==EXACT || kind==RECURSIVE || matches_name(b->value,leaf,'?'))
            pp_remember(c->guards,matches,b->region);
    }
}

static void check_global(Doc *d,Config *c,PPRegion *region,V *arg) {
    Str net=name_key(d,arg);
    if (!net.size) return;
    size_t start=leaf_start(net);
    Str leaf=sub(net,start,net.size);
    PPPath *matches=NULL;
    lookup_exclusions(c,&matches,EXACT,net,leaf);
    lookup_exclusions(c,&matches,RECURSIVE,leaf,leaf);
    lookup_exclusions(c,&matches,PATTERN,sub(net,0,start),leaf);
    lookup_exclusions(c,&matches,RECURSIVE_PATTERN,lit(""),leaf);
    int level=pp_coverage(c->guards,matches,region);
    if (level<2) result_config_note(d,arg,"semantic.pex.global_exclude",
                                   "Global net must be selected by PEX EXTRACT EXCLUDE",!level);
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(n,N_Directive)) return;
    Config *c=ctx;
    V *args=get(n,"arguments");
    if (pex_netlist_pairs_head(n) || pex_net_selectors_head(n)==2) c->capacity+=svrf_count(args);
    if (!svrf_count(args)) return;
    const V *words=svrf_field(n,"keywords");
    if (!(svrf_count(words)==2 && pex_netlist_head(n)) &&
        !(pex_netlist_comments_head(n) && equals(svrf_text(svrf_at(words,2)),"SIMPLE"))) return;
    size_t fmt=is_node(svrf_at(args,0),N_GeometryOption) ? 2 : 1;
    Str format=svrf_text(svrf_field(svrf_at(args,fmt),"kind"));
    pp_remember(c->guards,&c->outputs,region);
    if (equals(format,"DSPF") || equals(format,"HSPICE") || equals(format,"SPECTRE") || equals(format,"ELDO"))
        pp_remember(c->guards,&c->via_formats,region);
    for (size_t i=fmt+1;i<svrf_count(args);i++) {
        Str mode=svrf_text(svrf_field(svrf_at(args,i),"kind"));
        if (equals(mode,"LAYOUTNAMES") || equals(mode,"LAYOUT")) pp_remember(c->guards,&c->layout,region);
        if (equals(mode,"SOURCENAMES") || equals(mode,"SOURCE") || equals(mode,"SOURCEBASED") || equals(mode,"SCHEMATICONLY"))
            pp_remember(c->guards,&c->other,region);
    }
}

static void index_pairs(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    Config *c=ctx;
    V *args=get(n,"arguments");
    int kind=pex_netlist_pairs_head(n);
    if (kind && kind!=GLOBAL_NETS) pairs(d,c,region,kind,args);
    else if (pex_net_selectors_head(n)==2) exclude(d,c,region,args);
}

static void check(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    Config *c=ctx;
    int kind=pex_netlist_pairs_head(n);
    V *args=get(n,"arguments");
    if (kind==GLOBAL_NETS) {
        for (size_t i=0;i<svrf_count(args);i++) check_global(d,c,region,(V *)svrf_at(args,i));
    } else if (kind==VIA_DEVICE && svrf_count(args)>=2) {
        int level=pp_coverage_excluding(c->guards,c->outputs,c->via_formats,region);
        if (level) result_config_note(d,n,"semantic.pex.via_device_format",
                                     "Netlist format does not support via devices",level==2);
    } else if (kind==MOSFET_PROPERTY && svrf_count(args)>=2) {
        int level=pp_coverage_excluding(c->guards,c->layout,c->other,region);
        if (level) result_config_note(d,n,"semantic.pex.mosfet_names",
                                     "MOSFET property swaps conflict with LAYOUTNAMES",level==2);
    }
}

void check_pex_netlist_pairs(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    static const char *const defaults[][2]={{"AD","AS"},{"PD","PS"},{"NRD","NRS"},{"RDC","RSC"}};
    Config c={.guards=guards,.capacity=16};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    c.buckets=alloc_array(d,c.capacity,sizeof(*c.buckets));
    memset(c.buckets,0,c.capacity*sizeof(*c.buckets));
    for (size_t i=0;i<sizeof(defaults)/sizeof(*defaults);i++) {
        Str drain=lit(defaults[i][0]),source=lit(defaults[i][1]);
        bind_pair(d,&c,root,MOSFET_PROPERTY,drain,-1,source,NULL);
        bind_pair(d,&c,root,MOSFET_PROPERTY,source,-1,drain,NULL);
    }
    pp_visit_configuration(d,statements,guards,root,index_pairs,&c);
    pp_visit_configuration(d,statements,guards,root,check,&c);
}
