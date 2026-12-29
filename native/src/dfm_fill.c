#include "measurement_fields.h"
#include <math.h>
#include <string.h>

static const char *const words[]={"COLOR","HLAYER","VERSION","COMPRESS","TEXTTAG","ENVELOPE","BLOCKOUT",NULL};
enum { COLOR=1,HLAYER,VERSION,COMPRESS,TEXTTAG,ENVELOPE,BLOCKOUT };
static const char *const modes[]={"EXACT","BOUNDARY",NULL};

static V *fill_name(Parser *p,const char *label,int variable) {
    Parser view; Doc *d=p->d;
    if (measure_next_infix(p,"DFM FILL",label)) return NULL;
    size_t i=field_peek(p,&view);
    if (variable && i<view.limit && view.t[i].tag==T_NUM && !field_definition(&view,i))
        measure_issue(p,lit("COMPRESS requires a quoted prefix or string variable"),i);
    if (!part(&view,i) || field_definition(&view,i) || measure_key(&view,i,words) ||
        ((!label || i!=p->i) && view.t[i].tag==T_ID && !at(&view,i+1,":") && !at(&view,i+1,"::") &&
         (field_starts_statement(&view,i) || has(&view,i,F_INFIX_BP)))) {
        if (label) measure_issue(p,join(d,lit("DFM FILL requires "),lit(label)),i);
        return NULL;
    }
    int quoted=view.t[i].tag==T_STR;
    claim_token(p,&view,i); p->i=i;
    Str text;
    if (quoted) { text=spelling(&view,i); p->i++; }
    else text=name(p,!variable);
    V *value=node(d,quoted ? N_StringLiteral : variable ? N_LayerRef : N_TraceName,range(p,i,p->i));
    field(value,quoted ? "value" : "name",strv(d,text));
    return value;
}

static int fill_key(const Parser *p,size_t i) {
    return measure_key(p,i,words);
}

/* An incomplete sign must not turn the next directive into a scalar name. */
static void guard_version(Parser *p) {
    Parser view; operation_lookahead(p,&view);
    size_t start=nonl(&view,p->i),i=start;
    while (at(&view,i,"+") || at(&view,i,"-")) i=nonl(&view,i+1);
    if (i!=start && measure_key(&view,i,words))
        measure_issue(p,lit("VERSION requires a numeric value"),i);
    if (!field_definition(&view,i)) {
        if (i>=view.limit || view.t[i].tag!=T_ID || at(&view,i+1,":") || at(&view,i+1,"::") ||
            !field_starts_statement(&view,i)) return;
        /* A command word such as PRECISION may also start a scalar expression. */
        size_t end=measure_scalar_end(&view,i,fill_key);
        if (end!=SIZE_MAX && fill_key(&view,nonl(&view,end))) {
            claim_token(p,&view,i);
            return;
        }
    }
    p->window.claimed=p->recovery_stop=i;
    syntax_at(p,start,lit("VERSION requires a numeric value"));
}

void dfm_fill(Parser *p,V *op) {
    Doc *d=p->d;
    V *names=get(op,"operands"),*fields=get(op,"modifiers"),*value;
    add(d,names,fill_name(p,"a fill specification",0));
    while ((value=fill_name(p,NULL,0))!=NULL) add(d,names,value);
    int last=0;
    for (;;) {
        Parser view;
        size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,words);
        if (!k) break;
        const char *key=words[k-1];
        if (k<=last) measure_issue(p,join(d,lit("Repeated or misplaced DFM FILL "),lit(key)),i);
        last=k;
        claim_token(p,&view,i); p->i=i+1;
        V *args=list(d);
        if (k==COLOR || k==TEXTTAG) {
            add(d,args,fill_name(p,k==COLOR ? "a mask name" : "tag text",0));
        } else if (k==COMPRESS) {
            value=fill_name(p,NULL,1);
            if (value) add(d,args,value);
        } else if (k==BLOCKOUT) {
            d->semantic_features|=NEED_SELECTION_LAYER_KIND;
            add(d,args,measure_arg(p,words,LAYER,50,MEASURE_KEEP_NEXT,key,"a polygon layer"));
        } else if (k==VERSION || k==ENVELOPE) {
            if (k==VERSION) guard_version(p);
            size_t j=field_peek(p,&view);
            int mode=k==ENVELOPE ? measure_key(&view,j,modes) : 0;
            if (mode) {
                claim_token(p,&view,j); p->i=j+1;
                key=mode==1 ? "ENVELOPE EXACT" : "ENVELOPE BOUNDARY";
            } else add(d,args,measure_arg(p,words,SCALAR,35,MEASURE_NUMERIC|MEASURE_KEEP_NEXT,key,"a numeric value"));
        }
        add(d,fields,measure_option(p,key,args,i));
    }
    measure_resume(p);
    measure_no_extra_field(p,"DFM FILL");
}

#define ITEM(v,i) ((V *)svrf_at(v,i))
#define issue(n,k,msg) diagnostic(d,"semantic.dfm_fill." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static Str label_text(V *v) {
    return svrf_text(get(v,is_node(v,N_StringLiteral) ? "value" : "name"));
}

static int primitive(Str key) {
    return equals(key,"FILLSTACK") || equals(key,"FILLSHAPE") || equals(key,"STRIPE") ||
           equals(key,"RECTFILL") || equals(key,"POLYFILL") || equals(key,"STRETCHFILL");
}

static int flag(V *arg,const char *name) {
    return is_node(arg,N_LayerRef) && equals(label_text(arg),name);
}

typedef struct { V *site; double size; } Dimension;

static int dimensions(Doc *d,V *clause,ScalarLookup lookup,void *ctx,Dimension dims[2]) {
    V *args=get(clause,"arguments");
    size_t count=0;
    while (count<svrf_count(args) && !flag(ITEM(args,count),"BACKUP") && !flag(ITEM(args,count),"WRAP"))
        count++;
    if (!count || count>2) {
        diagnostic(d,"semantic.directive.argument_shape",lit("Expected one or two dimensions"),SVRF_ERROR,
                   svrf_value_span(count ? ITEM(args,2) : clause));
        return 0;
    }
    for (size_t i=0;i<count;i++) {
        V *arg=ITEM(args,i);
        double size;
        if (!known_scalar_using(d,arg,&size,lookup,ctx)) size=0;
        else if (size<=0) {
            issue(arg,"dimension","Expected a positive window dimension");
            size=0;
        }
        dims[i]=(Dimension){arg,size};
    }
    if (count==1) dims[1]=dims[0];
    return 1;
}

void validate_fill_windows(Doc *d,V *spec,ScalarLookup lookup,void *ctx) {
    V *body=get(spec,"body");
    for (size_t i=0;i<svrf_count(body);i++) {
        V *clause=ITEM(body,i);
        if (!is_node(clause,N_DfmClause)) continue;
        Str key=svrf_text(ITEM(get(clause,"keywords"),0));
        int regular=equals(key,"WINDOW");
        if (!regular && !equals(key,"GWINDOW")) continue;
        Dimension window[2],offsets[2];
        int valid=dimensions(d,clause,lookup,ctx,window);
        /* STEP in a fill primitive does not belong to the window. */
        V *step=ITEM(body,i+1);
        if (!is_node(step,N_DfmClause) || !equals(svrf_text(ITEM(get(step,"keywords"),0)),"STEP")) continue;
        if (!dimensions(d,step,lookup,ctx,offsets) || !valid) continue;
        for (size_t j=0;j<2;j++) {
            double size=window[j].size,pitch=offsets[j].size;
            if (!size || !pitch) continue;
            double ratio=size/pitch;
            if (size<pitch || (regular && (!isfinite(ratio) ||
                fabs(ratio-round(ratio))>1e-15*fmax(ratio,round(ratio))))) {
                issue(offsets[j].site,"step","STEP is incompatible with the window dimension");
                break;
            }
        }
    }
}

/* OUTPUT [number] [VIA] [UNBOUNDED] name shape [name shape ...] */
static size_t output_start(V *args,int stack,V **literal) {
    V *v=ITEM(args,0);
    while (stack && is_node(v,N_UnaryOp)) {
        Str op=svrf_text(get(v,"op"));
        if (!equals(op,"+") && !equals(op,"-")) break;
        v=get(v,"operand");
    }
    size_t j=is_node(v,N_NumberLiteral) ? 1 : 0;
    if (literal) *literal=j ? v : NULL;
    if (stack && flag(ITEM(args,j),"VIA")) j++;
    if (flag(ITEM(args,j),"UNBOUNDED")) j++;
    return j;
}

/* Two positive integers that round to the same double are equal only if
   their significant digits match. Different scales would differ by >=10x. */
static Str output_digits(Doc *d,V *literal) {
    Str raw=svrf_text(get(literal,"value"));
    char *digits=alloc_mem(d,raw.size);
    size_t n=0;
    for (size_t i=0;i<raw.size;i++) {
        char c=raw.data[i];
        if (c=='e' || c=='E') break;
        if (c>='0' && c<='9' && (n || c!='0')) digits[n++]=c;
    }
    while (n && digits[n-1]=='0') n--;
    return (Str){digits,n};
}

/* The operation's macro need not own the specification. Follow only the
   statement ranges containing the declaration, including conditional arms. */
static V *declaration_params(Doc *d,V *spec) {
    if (!(d->semantic_features&HAS_MACRO_DEFS)) return NULL;
    size_t pos=svrf_node_span(spec).begin.byte;
    V *body=get(d->root,"statements"),*params=NULL;
    while (svrf_count(body)) {
        size_t lo=0,hi=svrf_count(body);
        while (lo<hi) {
            size_t mid=lo+(hi-lo)/2;
            if (svrf_node_span(ITEM(body,mid)).end.byte<=pos) lo=mid+1;
            else hi=mid;
        }
        V *owner=ITEM(body,lo);
        if (!owner || owner==spec || svrf_node_span(owner).begin.byte>pos) break;
        if (is_node(owner,N_DMacro)) params=get(owner,"params");
        if (is_control(owner)) {
            body=get(owner,"then_body");
            if (!svrf_count(body) || svrf_node_span(ITEM(body,svrf_count(body)-1)).end.byte<=pos)
                body=get(owner,"else_body");
        } else body=get(owner,"body");
    }
    return params;
}

static int dynamic_name(V *site,V *params) {
    Str text=label_text(site);
    if (text.size && memchr(text.data,'$',text.size)) return 1;
    if (is_node(site,N_LayerRef)) {
        for (size_t i=0;i<svrf_count(params);i++)
            if (equal(text,svrf_text(ITEM(params,i)))) return 1;
    }
    return 0;
}

static int known_output(V *label,V *params) {
    return (is_node(label,N_LayerRef) || is_node(label,N_StringLiteral)) && !dynamic_name(label,params);
}

/* Distinguish unnamed geometry from a bare header awaiting continuation. */
static int has_geometry(Str key,V *args,size_t start) {
    size_t n=svrf_count(args);
    if (equals(key,"FILLSHAPE")) return start && n>start;
    if (!start && is_node(ITEM(args,0),N_StringLiteral)) start++;
    size_t minimum=equals(key,"RECTFILL") ? 4 : equals(key,"POLYFILL") ? 6 :
                   equals(key,"STRETCHFILL") ? 7 : equals(key,"STRIPE") ? 1 : 0;
    return minimum && n>=start+minimum;
}

static void check_groups(Doc *d,V *group,int stack,size_t count,int bounded) {
    if (stack) {
        if (!count || count>56) issue(group,"stack_count","FILLSTACK requires 1 to 56 OUTPUT groups");
        else if (!bounded) issue(group,"stack_unbounded","FILLSTACK needs a bounded output");
    } else if (count && !bounded) issue(group,"unbounded","A fill pattern needs a bounded output");
}

void validate_fill_stacks(Doc *d,V *spec,void (*shape)(void *,V *),void *ctx) {
    V *body=get(spec,"body"),*group=NULL,*params=declaration_params(d,spec);
    Str pattern={0};
    size_t count=0,used=0;
    struct { double value; Str digits; } numbers[56];
    int stack=0,bounded=0;
    for (size_t i=0;i<svrf_count(body);i++) {
        V *cl=ITEM(body,i),*keys=get(cl,"keywords");
        if (!is_node(cl,N_DfmClause) || !svrf_count(keys)) {
            group=NULL;
            continue;
        }
        Str key=svrf_text(ITEM(keys,0));
        if (primitive(key)) {
            if (group) check_groups(d,group,stack,count,bounded);
            group=cl;
            pattern=key;
            stack=equals(key,"FILLSTACK");
            count=used=0;
            bounded=has_geometry(key,get(cl,"arguments"),0);
            continue;
        }
        if (!group || !equals(key,"OUTPUT")) continue;
        V *args=get(cl,"arguments"),*num=ITEM(args,0),*literal;
        size_t j=output_start(args,stack,&literal),n=svrf_count(args);
        count++;
        if (!j || !flag(ITEM(args,j-1),"UNBOUNDED")) bounded=1;
        if (!stack) {
            if (!has_geometry(pattern,args,j+1) || !known_output(ITEM(args,j),params)) group=NULL;
            continue;
        }
        if (literal) {
            double value;
            if (!known_scalar(d,num,&value) || value<=0 || !is_integer(value) || !integral_literal(d,num))
                issue(num,"stack_number","Expected a positive integer output number");
            else {
                Str digits=output_digits(d,literal);
                size_t k=0;
                while (k<used && (numbers[k].value!=value || !equal(numbers[k].digits,digits))) k++;
                if (k<used) issue(num,"stack_number","Repeated output number in FILLSTACK");
                else if (used<56) {
                    numbers[used].value=value;
                    numbers[used++].digits=digits;
                }
            }
        } else if (svrf_count(get(group,"arguments")))
            issue(cl,"stack_number","A named FILLSTACK requires numbered outputs");
        if (j>=n || (n-j)%2) {
            issue(cl,"stack_pair","Expected output and shape pairs in FILLSTACK");
            continue;
        }
        for (j++;j<n;j+=2) {
            V *site=ITEM(args,j);
            if (is_node(site,N_LayerRef) && dynamic_name(site,params)) continue;
            if (!is_node(site,N_StringLiteral))
                issue(site,"stack_pair","Expected a quoted fill shape name");
            else shape(ctx,site);
        }
    }
    if (group) check_groups(d,group,stack,count,bounded);
}

/* Only a single, statically enumerable definition can rule out a name. */
void validate_fill_outputs(Doc *d,V *op,V *spec,V *params) {
    V *names=get(op,"operands"),*body=get(spec,"body");
    size_t count=svrf_count(names);
    if (count<=1 && !svrf_count(get(op,"modifiers"))) return;
    int stack=0,has_stack=0,closed=1,complete=0;
    Str pattern={0};
    V *outputs=list(d),*formals=declaration_params(d,spec);
    for (size_t i=0;i<svrf_count(body);i++) {
        V *cl=ITEM(body,i);
        V *keys=get(cl,"keywords"),*args=get(cl,"arguments");
        if (!is_node(cl,N_DfmClause) || !svrf_count(keys)) { closed=stack=0; continue; }
        Str key=svrf_text(ITEM(keys,0));
        if (primitive(key)) {
            if (pattern.size && !complete) closed=0;
            pattern=key;
            complete=has_geometry(key,args,0);
            stack=equals(key,"FILLSTACK");
            has_stack|=stack;
        }
        if (!closed || !equals(key,"OUTPUT")) continue;
        size_t j=output_start(args,stack,NULL),n=svrf_count(args);
        if (!pattern.size || j>=n || (stack && (n-j)%2) || (!stack && !has_geometry(pattern,args,j+1))) {
            closed=0;
            continue;
        }
        complete=1;
        for (;j<n;j+=2) {
            V *out=ITEM(args,j);
            if (!known_output(out,formals)) { closed=0; break; }
            add(d,outputs,strv(d,upper(d,label_text(out))));
            if (!stack) break;
        }
    }
    if (has_stack) {
        V *fields=get(op,"modifiers");
        for (size_t i=0;i<svrf_count(fields);i++) {
            V *f=ITEM(fields,i);
            Str key=svrf_text(get(f,"kind"));
            if (equals(key,"TEXTTAG") || equals(key,"BLOCKOUT"))
                issue(f,"stack_option","Option excludes FILLSTACK");
        }
    }
    if (!closed || !complete) return;
    for (size_t i=1;i<count;i++) {
        V *item=ITEM(names,i); Str wanted=upper(d,label_text(item));
        if (wanted.size && memchr(wanted.data,'$',wanted.size)) continue;
        size_t j=0;
        while (j<svrf_count(params) && !equal(svrf_text(ITEM(params,j)),wanted)) j++;
        if (j<svrf_count(params)) continue;
        j=0;
        while (j<svrf_count(outputs) && !equal(svrf_text(ITEM(outputs,j)),wanted)) j++;
        if (j==svrf_count(outputs)) issue(item,"output","No such output in the fill specification");
    }
}

void validate_dfm_fill(Doc *d,V *op,ScalarLookup numeric,GridLookup layer,void *ctx) {
    V *names=get(op,"operands"),*fields=get(op,"modifiers");
    size_t count=svrf_count(names)-1;
    int compress=0,color=0;
    for (size_t i=0;i<svrf_count(names);i++)
        if (!label_text(ITEM(names,i)).size) issue(ITEM(names,i),"name","Expected a nonempty fill name");
    for (size_t i=0;i<svrf_count(fields);i++) {
        Str key=svrf_text(get(ITEM(fields,i),"kind"));
        if (equals(key,"COMPRESS")) compress=1;
        if (equals(key,"COLOR")) color=1;
    }
    for (size_t i=0;i<svrf_count(fields);i++) {
        V *f=ITEM(fields,i),*x=ITEM(get(f,"arguments"),0);
        Str k=svrf_text(get(f,"kind"));
        int single=equals(k,"HLAYER") || equals(k,"TEXTTAG"),version=equals(k,"VERSION");
        if ((single || version) && !compress)
            diagnostic(d,"semantic.dfm_fill.compress",join(d,k,lit(" requires COMPRESS")),SVRF_ERROR,svrf_value_span(f));
        if (single && count)
            diagnostic(d,"semantic.dfm_fill.outputs",join(d,k,lit(" excludes output names")),SVRF_ERROR,svrf_value_span(f));
        if (compress && (equals(k,"ENVELOPE") || equals(k,"ENVELOPE EXACT") || equals(k,"ENVELOPE BOUNDARY")))
            issue(f,"envelope","ENVELOPE excludes COMPRESS");
        if (version) {
            double val;
            if (checked_finite_scalar(d,x,&val,numeric,ctx) &&
                (val<=0 || !is_integer(val) || !integral_operand(d,x,numeric,ctx)))
                issue(x,"version","VERSION requires a positive integer");
        } else if (equals(k,"ENVELOPE")) {
            double val;
            checked_scalar(d,x,&val,numeric,ctx);
        }
        if (equals(k,"BLOCKOUT")) {
            if (count!=1 || color) issue(f,"blockout","BLOCKOUT requires one output and excludes COLOR");
            GridKind type=layer(ctx,x);
            if (type==GRID_EDGE || type==GRID_ERROR) issue(x,"layer_kind","BLOCKOUT requires a polygon layer");
        }
    }
}
