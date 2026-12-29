#include "measurement_fields.h"
#include "typed_directives.h"
#include <math.h>
#include <string.h>

enum { TOMAX=1, NOEMPTY, WINDOW, STEP, BACKUP, INSIDE, MERGED, MAGNITUDE, GRADIENT,
       ABSOLUTE, RELATIVE, CORNER, ALL, BY };
static const char *const keys[]={
    "TOMAX","NOEMPTY","WINDOW","STEP","BACKUP","INSIDE","MERGED","MAGNITUDE","GRADIENT",
    "ABSOLUTE","RELATIVE","CORNER","ALL","BY",NULL
};

int dfm_spec_optimizer_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"DFM") &&
           equals(svrf_text(svrf_at(words,1)),"SPEC") && equals(svrf_text(svrf_at(words,2)),"FILL") &&
           equals(svrf_text(svrf_at(words,3)),"OPTIMIZER");
}

static int inside(const Parser *p,size_t i) {
    static const char *const of[]={"OF",NULL};
    return measure_key(p,i,keys)==INSIDE && measure_key(p,nonl(p,i+1),of);
}

static int infix(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) && !inside(p,name_end(p,i));
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    if (k==INSIDE && !inside(p,i)) return 0;
    return k && !infix(p,i) ? k : 0;
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !inside(p,end) && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    Tag tag=p->t[i].tag;
    return tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
           infix(p,i) || (tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static void issue(Parser *p,size_t i,Str message) {
    size_t end=i;
    for (;;) {
        if (inside(p,end)) {
            static const char *const layer[]={"LAYER",NULL};
            size_t j=nonl(p,nonl(p,end+1)+1);
            if (measure_key(p,j,layer)) {
                end=nonl(p,j+1);
                continue;
            }
        }
        if (boundary(p,end)) break;
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    /* A dangling qualifier must not prefix the next row's definition. */
    if (part(p,end)) {
        size_t tail=end+1;
        while ((at(p,tail,":") || at(p,tail,"::")) && part(p,tail+1)) tail+=2;
        if ((at(p,tail,":") || at(p,tail,"::")) && tail+1<p->limit && p->t[tail+1].tag==T_NL) {
            if (i==end) i=tail;
            end=nonl(p,tail+1);
        }
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static V *read_name(Parser *p,size_t i,int optimizer) {
    if (!part(p,i) || (optimizer && p->t[i].tag==T_NUM) ||
        (p->t[i].tag==T_STR && !spelling(p,i).size) || key(p,i) || boundary(p,i))
        issue(p,i,lit(optimizer ? "Expected an optimizer name" : "Expected an analysis layer"));
    p->i=i+1;
    if (p->t[i].tag==T_STR && !at(p,i+1,":") && !at(p,i+1,"::"))
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    if (p->t[i].tag==T_NUM)
        return measure_item(p,N_NumberLiteral,"value",numv(p->d,raw(p,i)),i);
    p->i=i;
    Str id=name(p,optimizer);
    if (optimizer) return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,p->i,0,0,0)),i);
    V *value=spelled_str(p->d,id,pack(p,i,p->i,0,0,0),range(p,i,p->i),0);
    return measure_item(p,N_LayerRef,"name",value,i);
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

static V *formula(Parser *p,size_t start) {
    size_t i=nonl(p,start+1);
    if (i>=p->limit || at(p,i,"]") || at(p,i,"}") || p->t[i].tag==T_END || field_definition(p,i) ||
        (p->t[i].tag==T_PP && !property_control(p,i)) ||
        (boundary(p,i) && closing_bracket(p,start)>=p->limit && !at(p,i+1,"(")))
        issue(p,i,lit("Expected a fill optimizer expression"));
    p->i=i;
    V *items=list(p->d);
    V *value=expr(p,0,PROPERTY_VALUE);
    add(p->d,items,value);
    if (!field_take(p,"]")) issue(p,nonl(p,p->i),lit("Expected ] after fill optimizer expression"));
    for (size_t j=i;j<p->i;j++) if (p->t[j].tag==T_STR) {
        if (svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
        break;
    }
    return measure_item(p,N_BracketExpr,"items",items,start);
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static V *number(Parser *p,const char *label,int optional) {
    size_t i=nonl(p,p->i);
    size_t end=measure_scalar_end(p,i,reserved);
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) {
        if (optional) return NULL;
        issue(p,i,join(p->d,lit(label),lit(" requires a numeric value")));
    }
    return measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,label,optional ? NULL : "a numeric value");
}

static V *bound(Parser *p,size_t i,const char *label) {
    p->i=i+1;
    V *x=number(p,label,0);
    V *value=measure_item(p,N_Constraint,"op",strv(p->d,spelling(p,i)),i);
    field(value,"value",x);
    return value;
}

static V *option(Parser *p,size_t start,int k) {
    p->i=start+1;
    Doc *d=p->d;
    const char *label=keys[k-1];
    V *args=list(d);
    if (k==NOEMPTY || k==WINDOW || k==STEP) {
        add(d,args,number(p,label,0));
        V *second=number(p,label,1);
        if (second) add(d,args,second);
    } else if (k==INSIDE) {
        if (!field_take(p,"OF")) issue(p,nonl(p,p->i),lit("Expected OF"));
        if (!field_take(p,"LAYER")) issue(p,nonl(p,p->i),lit("Expected LAYER"));
        label="INSIDE OF LAYER";
        size_t i=nonl(p,p->i);
        if (key(p,i)==BY) {
            p->i=i+1;
            if (!field_take(p,"POLYGON")) issue(p,nonl(p,p->i),lit("Expected POLYGON after BY"));
            label="INSIDE OF LAYER BY POLYGON";
        }
        add(d,args,read_name(p,nonl(p,p->i),0));
    } else if (k==MERGED) {
        size_t i=nonl(p,p->i);
        if (key(p,i)==ALL) {
            p->i=i+1;
            label="MERGED ALL";
        } else {
            while (i<p->limit && p->t[i].tag==T_STR && !boundary(p,i)) {
                Str id=spelling(p,i);
                if (!id.size) issue(p,i,lit("Expected a nonempty fill shape name"));
                p->i=i+1;
                add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,id),i));
                i=nonl(p,p->i);
            }
            if (!svrf_count(args)) issue(p,i,lit("MERGED requires ALL or quoted shape names"));
        }
    } else if (k==MAGNITUDE || k==GRADIENT) {
        size_t i=nonl(p,p->i);
        if (at(p,i,"[")) add(d,args,formula(p,i));
        else if (at(p,i,"<")) add(d,args,bound(p,i,label));
        else issue(p,i,join(d,lit(label),lit(" requires < or a bracketed expression")));
        i=nonl(p,p->i);
        int mode=key(p,i);
        if (mode==ABSOLUTE || mode==RELATIVE) {
            p->i=i+1;
            add(d,args,measure_option(p,keys[mode-1],list(d),i));
        }
        i=nonl(p,p->i);
        if (k==GRADIENT && key(p,i)==CORNER) {
            p->i=i+1;
            add(d,args,measure_option(p,"CORNER",list(d),i));
        }
    }
    return measure_option(p,label,args,start);
}

void parse_dfm_spec_optimizer(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    add(d,args,read_name(p,nonl(p,p->i),1));
    size_t i=nonl(p,p->i);
    while (part(p,i)) {
        add(d,args,read_name(p,i,0));
        i=nonl(p,p->i);
    }
    if (svrf_count(args)==1 || !at(p,i,"["))
        issue(p,i,lit("Expected analysis layers and a bracketed optimizer expression"));
    add(d,args,formula(p,i));
    i=nonl(p,p->i);
    if (at(p,i,"[")) {
        add(d,args,formula(p,i));
        i=nonl(p,p->i);
        if (at(p,i,"[")) add(d,args,formula(p,i));
    } else {
        int lower=at(p,i,">") || at(p,i,">=");
        if (lower || at(p,i,"<") || at(p,i,"<=")) {
            add(d,args,bound(p,i,command));
            i=nonl(p,p->i);
            if (lower && (at(p,i,"<") || at(p,i,"<="))) add(d,args,bound(p,i,command));
        }
    }
    int previous=0,window=0;
    for (;;) {
        i=nonl(p,p->i);
        int k=key(p,i);
        if (!k || k>GRADIENT) break;
        if (k<=previous || (k==NOEMPTY && previous!=TOMAX) || ((k==STEP || k==BACKUP) && !window))
            issue(p,i,lit("Misplaced fill optimizer option"));
        add(d,args,option(p,i,k));
        previous=k;
        if (k==WINDOW) window=1;
    }
    if (!boundary(p,i)) issue(p,i,lit("Unexpected fill optimizer field"));
    p->window=outer;
}

#define error_at(site,code,message) \
    diagnostic(d,"semantic.dfm_optimizer." code,lit(message),SVRF_ERROR,svrf_value_span(site))
#define ITEM(list,index) ((V *)svrf_at(list,index))

typedef struct {
    Doc *doc;
    LayerOperandKey *inputs;
    size_t capacity;
    int dynamic,primary,found;
} Formula;

/* Empty keys denote inputs which can only be resolved after expansion. */
static LayerOperandKey *input_slot(Formula *f,LayerOperandKey ref) {
    size_t i=str_hash(ref.name)%f->capacity;
    while (f->inputs[i].name.size &&
           (f->inputs[i].number!=ref.number || !equal(f->inputs[i].name,ref.name)))
        i=(i+1)%f->capacity;
    return &f->inputs[i];
}

static svrf_visit check_ref(void *ctx,const V *x) {
    Formula *f=ctx;
    Doc *d=f->doc;
    if (is_node(x,N_LayerRef) && equals(svrf_text(svrf_field(x,"name")),"_FILL_")) {
        f->found=1;
        if (!f->primary) error_at(x,"fill","_FILL_ is not an optimizer limit input");
    } else if (is_node(x,N_FuncCall)) {
        Str id=svrf_text(svrf_field(x,"name"));
        const PropertyFunction *fn=property_function(id);
        if (f->primary && equals(id,"PROPERTY"))
            error_at(x,"property","PROPERTY is not available in the optimization expression");
        if (equals(id,"ANGLE")) error_at(x,"measurement","ANGLE is not an optimizer measurement");
        if (fn && fn->layer && !f->dynamic) {
            const V *layer=svrf_at(svrf_field(x,"args"),0);
            if (layer) {
                LayerOperandKey ref=layer_operand_key(d,layer);
                if (ref.name.size && !equals(ref.name,"_FILL_") && !input_slot(f,ref)->name.size)
                    error_at(layer,"input","Expected a declared analysis layer");
            }
        }
    }
    return SVRF_VISIT_CHILDREN;
}

static void check_formula(Formula *f,V *site,int primary) {
    Doc *d=f->doc;
    f->primary=primary;
    f->found=0;
    if (svrf_walk(site,check_ref,f)==SVRF_NO_MEMORY) longjmp(d->failure,SVRF_NO_MEMORY);
    if (primary && !f->found) error_at(site,"fill","Optimizer expression requires _FILL_");
}

static int option_key(V *x) {
    Str k=svrf_text(get(x,"kind"));
    if (equals(k,"INSIDE OF LAYER") || equals(k,"INSIDE OF LAYER BY POLYGON")) return INSIDE;
    for (int j=1;j<=GRADIENT;j++) if (equals(k,keys[j-1])) return j;
    return 0;
}

void validate_dfm_spec_optimizer(Doc *d,V *n,int kind) {
    (void)kind;
    V *args=get(n,"arguments"),*primary=NULL,*first=NULL,*tomax=NULL,*grid=NULL;
    size_t limits=0;
    int variation=0;
    Formula f={.doc=d,.capacity=2*svrf_count(args)+1};
    f.inputs=alloc_array(d,f.capacity,sizeof(*f.inputs));
    memset(f.inputs,0,f.capacity*sizeof(*f.inputs));
    for (size_t i=1;i<svrf_count(args);i++) {
        V *x=ITEM(args,i);
        if (is_node(x,N_GeometryOption)) {
            int k=option_key(x);
            if (k==TOMAX) tomax=x;
            if (!grid && (k==WINDOW || k==INSIDE)) grid=x;
            if (k==MAGNITUDE || k==GRADIENT) {
                variation=1;
                V *value=ITEM(get(x,"arguments"),0);
                if (is_node(value,N_BracketExpr)) check_formula(&f,value,0);
            }
        } else if (primary) {
            if (!limits++) first=x;
            if (is_node(x,N_BracketExpr)) check_formula(&f,x,0);
        } else if (is_node(x,N_BracketExpr)) {
            primary=x;
            check_formula(&f,x,1);
        } else {
            LayerOperandKey ref=layer_operand_key(d,x);
            if (!ref.name.size) f.dynamic=1;
            else {
                LayerOperandKey *slot=input_slot(&f,ref);
                if (slot->name.size) error_at(x,"input","Repeated analysis layer");
                *slot=ref;
            }
        }
    }
    if (!limits && !variation)
        error_at(primary,"goal","Expected an optimization limit, MAGNITUDE or GRADIENT");
    if (tomax && (!limits || variation))
        error_at(tomax,"goal","TOMAX requires an optimization limit without MAGNITUDE or GRADIENT");
    if (limits==1 && is_node(first,N_Constraint)) {
        Str op=svrf_text(get(first,"op"));
        if ((equals(op,"<") || equals(op,"<="))!=!!tomax)
            error_at(first,"goal","A single upper bound requires TOMAX; a single lower bound excludes it");
    }
    if (limits==2 && grid && !tomax)
        error_at(grid,"goal","A windowed optimization range requires TOMAX");
}

static double limit_value(Doc *d,V *x,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    double value;
    if (is_node(x,N_BracketExpr))
        return known_scalar_using(d,ITEM(get(x,"items"),0),&value,lookup,ctx) ? value : NAN;
    V *expr_value=get(x,"value");
    visit(ctx,expr_value);
    return checked_scalar(d,expr_value,&value,lookup,ctx) ? value : NAN;
}

void validate_dfm_spec_optimizer_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    double window[2]={NAN,NAN},low=NAN,width=NAN,magnitude=NAN;
    int primary=0,limits=0;
    for (size_t i=1;i<svrf_count(args);i++) {
        V *x=ITEM(args,i);
        if (!primary) {
            primary=is_node(x,N_BracketExpr);
            continue;
        }
        if (!is_node(x,N_GeometryOption)) {
            double value=limit_value(d,x,lookup,visit,ctx);
            if (!limits++) low=value;
            else {
                width=value-low;
                if (width<0) error_at(x,"interval","Reversed optimization interval");
            }
            continue;
        }
        int k=option_key(x);
        V *values=get(x,"arguments"),*site=ITEM(values,0);
        if (k==NOEMPTY || k==WINDOW || k==STEP) {
            double dims[2]={NAN,NAN};
            size_t count=svrf_count(values);
            for (size_t j=0;j<count;j++) {
                V *value=ITEM(values,j);
                visit(ctx,value);
                double dim;
                if (checked_scalar(d,value,&dim,lookup,ctx)) {
                    dims[j]=dim;
                    if (dim<=0) error_at(value,"dimension","Expected a positive optimizer dimension");
                }
            }
            if (count==1) dims[1]=dims[0];
            if (k==WINDOW) {
                window[0]=dims[0];
                window[1]=dims[1];
            } else if (k==STEP) {
                for (size_t j=0;j<2;j++) if (window[j]>0 && dims[j]>0) {
                    double ratio=window[j]/dims[j],nearest=round(ratio);
                    if (ratio<1 || !isfinite(ratio) || fabs(ratio-nearest)>1e-9*fmax(ratio,nearest)) {
                        error_at(ITEM(values,count==1 ? 0 : j),"step","WINDOW must be a multiple of STEP");
                        break;
                    }
                }
            }
        } else if (k==MAGNITUDE) {
            magnitude=limit_value(d,site,lookup,visit,ctx);
            if (magnitude<=0 || (width>=0 && magnitude>=width))
                error_at(site,"magnitude","Expected a positive magnitude smaller than the optimization range");
        } else if (k==GRADIENT) {
            double gradient=limit_value(d,site,lookup,visit,ctx);
            if (gradient>=magnitude) error_at(site,"gradient","GRADIENT must be smaller than MAGNITUDE");
        }
    }
}
