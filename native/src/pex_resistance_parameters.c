#include "layer_fields.h"
#include "typed_directives.h"
#include <string.h>

enum {
    K_TC1=1, K_TC2, K_MAXLENGTH, K_MAXAREA, K_MAXRATIO, K_BULKRESISTANCE, K_BULKMINWIDTH,
    K_ALLANGLE, K_SLOTTED, K_RSH, K_TRIM_VIAS
};
static const char *const keys[]={
    "TC1","TC2","MAXLENGTH","MAXAREA","MAXRATIO","BULKRESISTANCE","BULKMINWIDTH",
    "ALLANGLE","SLOTTED","RSH","TRIM_VIAS",NULL
};
static const char *const modes[]={"YES","NO","MERGE",NULL};

int pex_resistance_parameters_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"RESISTANCE") &&
           equals(svrf_text(svrf_at(words,2)),"PARAMETERS");
}

static int prefix_operation(const Parser *p,size_t op,size_t left) {
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    size_t end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

/* An option word can be a layer, but a complete prefix operation needs no
   input from the end of the parameter list. Arithmetic symbols are not heads. */
static int operation_input(const Parser *p,size_t i) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (!part(p,i) && !at(p,i,"(")) return 0;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if ((has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) && has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
    if (at(p,op,"WITH") && measure_key(p,arg,width) && has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS)) return 1;
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t next=nonl(p,arg+1);
        return next>=p->limit || p->t[next].tag==T_END || p->t[next].tag==T_PP || p->t[next].tag==T_AT ||
               at(p,next,"}") || field_definition(p,next) || field_starts_statement(p,next);
    }
    if (at(p,op,"BY") || !(has(p,op,F_INFIX_BP) || at(p,op,"NOT") || at(p,op,"WITH"))) return 0;
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if ((h && h->kind==H_PRIMARY) || (!h && at(p,op,"WITH"))) return 0;
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return rectangle_postfix(p,end);
    if (h) arg=nonl(p,end);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"NOT ANGLE"))) return has(p,arg,F_COMPARISON_SYMBOLS);
    return !prefix_operation(p,op,arg);
}

static int trim_mode(const Parser *p,size_t i) {
    int mode=measure_key(p,i,modes);
    return mode && !operation_input(p,i) ? mode : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
           operation_input(p,i) || (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static size_t recovery_end(const Parser *p,size_t end) {
    /* Include bad wrapped fields, not the following assignment or rule. */
    while (end<p->limit) {
        int name=part(p,end);
        size_t tail=name ? layer_field_end(p,end) : end+1;
        if (name && (at(p,tail,":") || at(p,tail,"::"))) tail++;
        else if (boundary(p,end)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) tail=close+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) tail=stop;
        } else if (measure_key(p,end,keys)==K_TRIM_VIAS) {
            /* MERGE can also start an operation. */
            size_t mode=nonl(p,end+1);
            if (trim_mode(p,mode)) tail=mode+1;
        }
        end=nonl(p,tail);
    }
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,i);
    syntax_at(p,i,message);
}

static size_t checked_end(Parser *p,size_t i) {
    size_t end=layer_field_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Expected a qualified name"));
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,lit("Unterminated name"));
    return end;
}

static V *name_field(Parser *p,size_t i,size_t end) {
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str id=pack(p,i,end,0,1,1);
    V *value=spelled_str(p->d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",value,i);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *scalar_field(Parser *p,const char *key) {
    size_t i=nonl(p,p->i);
    size_t name_end_index=i<p->limit && p->t[i].tag==T_ID ? checked_end(p,i) : i+1;
    /* A qualified variable is not a call when a separate grouped input follows. */
    size_t end=name_end_index>i+1 && at(p,name_end_index,"(") &&
        p->t[name_end_index-1].b.byte!=p->t[name_end_index].a.byte
        ? name_end_index : measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
    if (end==name_end_index && end>i+1) return name_field(p,i,end);
    /* Parentheses may disappear when printing. Check grouped operands too. */
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        quoted|=p->t[j].tag==T_STR;
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") && !at(p,j-1,"::")) {
            checked_end(p,j);
            if (reserved(p,j)) issue(p,i,join(p->d,lit(key),lit(" requires a numeric value")));
        }
    }
    /* A malformed group still owns the rest of this option list. */
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=recovery_end(p,nonl(p,end));
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,key,"a numeric value");
    p->recovery_stop=previous;
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static V *option(Parser *p,int k) {
    size_t i=nonl(p,p->i);
    const char *word=keys[k-1];
    if (measure_key(p,i,keys)!=k || operation_input(p,i))
        issue(p,i,join(p->d,lit("Expected "),lit(word)));
    p->i=i+1;
    V *values=list(p->d);
    if (k==K_TRIM_VIAS) {
        size_t j=nonl(p,p->i);
        int mode=trim_mode(p,j);
        if (!mode) issue(p,j,lit("Expected YES, NO or MERGE after TRIM_VIAS"));
        p->i=j+1;
        add(p->d,values,measure_option(p,modes[mode-1],list(p->d),j));
    } else if (k!=K_ALLANGLE && k!=K_SLOTTED)
        add(p->d,values,scalar_field(p,word));
    return measure_option(p,word,values,i);
}

void parse_pex_resistance_parameters(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    while (svrf_count(args)<2 && i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR) &&
           !measure_key(p,i,keys)) {
        size_t end=checked_end(p,i);
        if (boundary(p,i)) break;
        add(p->d,args,name_field(p,i,end));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) {
        if (!svrf_count(args)) issue(p,i,lit("Expected a resistance layer"));
        int k=measure_key(p,i,keys);
        if (k==K_RSH || k==K_TRIM_VIAS) {
            if (svrf_count(args)!=2) issue(p,i,join(p->d,lit("Expected two layers for "),lit(keys[k-1])));
            add(p->d,args,option(p,k));
            if (k==K_RSH) {
                add(p->d,args,option(p,K_MAXLENGTH));
                add(p->d,args,option(p,K_MAXAREA));
            }
        } else {
            unsigned seen=0;
            while (k && k<K_RSH && !(seen&(1u<<k)) && !operation_input(p,i)) {
                add(p->d,args,option(p,k));
                seen|=1u<<k;
                i=nonl(p,p->i);
                k=measure_key(p,i,keys);
            }
        }
        i=nonl(p,p->i);
        if (!boundary(p,i)) issue(p,i,join(p->d,lit("Unexpected field in "),lit(command)));
    }
    p->window=outer;
}

static void check_value(Doc *d,Str key,V *value,ScalarLookup lookup,void *ctx) {
    double x;
    if (!checked_scalar(d,value,&x,lookup,ctx) || equals(key,"TC1") || equals(key,"TC2")) return;
    Str message;
    if (equals(key,"MAXRATIO") && x<1) message=lit("MAXRATIO must be at least 1");
    else if (x<0) message=join(d,key,lit(" must be nonnegative"));
    else return;
    diagnostic(d,"semantic.directive.invalid_value",message,SVRF_ERROR,svrf_value_span(value));
}

void validate_pex_resistance_parameters(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a resistance layer"),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    size_t layers=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) {
            layers++;
            if (is_node(arg,N_StringLiteral) && !svrf_text(svrf_field(arg,"value")).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty layer name"),
                           SVRF_ERROR,svrf_value_span(arg));
            continue;
        }
        Str key=svrf_text(svrf_field(arg,"kind"));
        if ((equals(key,"MAXAREA") && layers!=2) || (equals(key,"MAXRATIO") && layers!=1))
            diagnostic(d,"semantic.directive.argument_shape",join(d,lit("Wrong layer count for "),key),
                       SVRF_ERROR,svrf_value_span(arg));
        V *value=(V *)svrf_at(svrf_field(arg,"arguments"),0);
        if (is_node(value,N_NumberLiteral)) check_value(d,key,value,NULL,NULL);
    }
}

void validate_pex_resistance_parameters_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) continue;
        V *value=(V *)svrf_at(svrf_field(arg,"arguments"),0);
        if (!value || is_node(value,N_GeometryOption)) continue;
        visit(ctx,value);
        if (!is_node(value,N_NumberLiteral)) check_value(d,svrf_text(svrf_field(arg,"kind")),value,lookup,ctx);
    }
}

typedef struct Sheet {
    struct Sheet *next;
    Str id;
    PPPath *paths;
} Sheet;
typedef struct { PPIndex *guards; Sheet **buckets; size_t capacity; } Models;

static int separator(const V *arg) {
    return svrf_typeof(arg)==SVRF_STRING && !((const Atom *)arg)->quoted &&
           (equals(svrf_text(arg),":") || equals(svrf_text(arg),"::"));
}

/* Generic resistance commands store the components of a qualified name separately. */
static Str sheet_layer(Doc *d,const V *args) {
    size_t end=1;
    Str id=svrf_text(svrf_at(args,0));
    if (svrf_typeof(svrf_at(args,0))!=SVRF_STRING) return (Str){0};
    size_t size=id.size;
    while (end+1<svrf_count(args) && separator(svrf_at(args,end)) &&
           (svrf_typeof(svrf_at(args,end+1))==SVRF_STRING || svrf_typeof(svrf_at(args,end+1))==SVRF_NUMBER)) {
        size+=svrf_text(svrf_at(args,end)).size+svrf_text(svrf_at(args,end+1)).size;
        end+=2;
    }
    if (end==1) return upper(d,id);
    char *buf=alloc_mem(d,size);
    size=0;
    for (size_t i=0;i<end;i++) {
        Str part_text=svrf_text(svrf_at(args,i));
        memcpy(buf+size,part_text.data,part_text.size);
        size+=part_text.size;
    }
    return upper(d,(Str){buf,size});
}

static void collect_sheet(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    const V *words=get(n,"keywords");
    if (svrf_count(words)!=2 || !equals(svrf_text(svrf_at(words,0)),"RESISTANCE")) return;
    Str kind=svrf_text(svrf_at(words,1));
    if (!equals(kind,"SHEET") && !equals(kind,"RHO")) return;
    Str id=sheet_layer(d,get(n,"arguments"));
    if (!id.size) return;
    Models *models=ctx;
    Sheet **slot=&models->buckets[str_hash(id)%models->capacity];
    while (*slot && !equal((*slot)->id,id)) slot=&(*slot)->next;
    if (!*slot) {
        *slot=alloc_mem(d,sizeof(**slot));
        **slot=(Sheet){.id=id};
    }
    pp_remember(models->guards,&(*slot)->paths,region);
}

static void check_bulk(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_resistance_parameters_head(n)) return;
    V *args=get(n,"arguments");
    size_t count=svrf_count(args),i=0;
    while (i<count && !equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),"BULKRESISTANCE")) i++;
    if (i==count) return;
    Models *models=ctx;
    for (size_t j=0;j<i;j++) {
        V *layer=(V *)svrf_at(args,j);
        if (is_node(layer,N_GeometryOption)) break;
        Str id=upper(d,svrf_text(get(layer,is_node(layer,N_StringLiteral) ? "value" : "name")));
        Sheet *s=models->buckets[str_hash(id)%models->capacity];
        while (s && !equal(s->id,id)) s=s->next;
        if (!s) continue;
        int level=pp_coverage(models->guards,s->paths,region);
        if (level) result_config_note(d,layer,"semantic.pex.bulk_resistance",
                                      "BULKRESISTANCE conflicts with a layer resistance model",level==2);
    }
}

void check_pex_resistance_parameters(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Models models={.guards=guards,.capacity=svrf_count(statements)+64};
    models.buckets=alloc_array(d,models.capacity,sizeof(*models.buckets));
    memset(models.buckets,0,models.capacity*sizeof(*models.buckets));
    pp_visit_configuration(d,statements,guards,root,collect_sheet,&models);
    pp_visit_configuration(d,statements,guards,root,check_bulk,&models);
}
