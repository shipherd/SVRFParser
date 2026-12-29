#include "measurement_fields.h"
#include "transition_fields.h"
static const char *const words[]={
#define TR(k,s,r,m) #k,
#include "transition_fields.inc"
#undef TR
    NULL };
static const struct { const char *sig; int root,modern; } formats[]={{NULL,0,0},
#define TR(k,s,r,m) {s,r,m},
#include "transition_fields.inc"
#undef TR
};
static const char *const of[]={"OF",NULL},*const cell[]={"CELL",NULL};
int transition_kind(const V *f) {
    Str k=svrf_text(svrf_field(f,"kind")); if (!k.size) return K_NONE;
    if (equals(k,"INSIDE OF") || equals(k,"INSIDE OF LAYER") || equals(k,"INSIDE OF EXTENT")) return K_INSIDE;
    if (equals(k,"BY CELL")) return K_BY;
    for (int i=1;i<K_COUNT;i++) if (equals(k,words[i-1])) return i;
    return K_NONE;
}
int transition_layer_at(const V *f,size_t i) {
    Str k=svrf_text(svrf_field(f,"kind"));
    return (i<3 && equals(k,"VIAMSPACE")) || (!i && (equals(k,"VIAENC1") || equals(k,"VIAENC2") ||
            equals(k,"INNERVERTEXBELOW") || equals(k,"CORNERENCBELOW") || equals(k,"INSIDE OF LAYER")));
}
static int peek(Parser *p) {
    Parser v; size_t i=field_peek(p,&v); int k=measure_key(&v,i,words);
    if ((k==K_INSIDE || k==K_BY) && !measure_key(&v,nonl(&v,i+1),k==K_INSIDE ? of : cell)) return K_NONE;
    return k;
}
static size_t claim_head(Parser *p) {
    Parser v; size_t i=field_peek(p,&v); claim_token(p,&v,i); p->i=i+1; return i;
}
static V *clause(Parser *p,size_t i,const char *key,V *args) {
    V *v=node(p->d,N_TransitionClause,range(p,i,p->i));
    field(v,"kind",key ? strv(p->d,lit(key)) : NULL); field(v,"arguments",args); return v;
}
static void need(Parser *p,const char *key,const char *what) {
    measure_issue(p,join(p->d,join(p->d,lit(key),lit(" requires ")),lit(what)),SIZE_MAX);
}
static V *arg(Parser *p,const char *key,int layer,int optional) {
    return measure_arg(p,words,layer ? LAYER : SCALAR,50,MEASURE_KEEP_NEXT|(layer ? 0 : MEASURE_NUMERIC),
                       key,optional ? NULL : layer ? "a layer" : "a number");
}
static void fixed(Parser *p,V *args,const char *key,const char *sig) {
    while (*sig) {
        V *v=arg(p,key,*sig=='l',*sig=='o'); if (v) add(p->d,args,v);
        sig++;
    }
}
static V *read_clause(Parser *p,int k);
static int accept(Parser *p,V *args,int k) {
    if (peek(p)!=k) return 0;
    add(p->d,args,read_clause(p,k)); return 1;
}
static void rows(Parser *p,V *args,const char *key,int width,int forbidden) {
    for (int seen=0;;seen=1) {
        Parser v; size_t i=field_peek(p,&v);
        V *x=arg(p,key,0,seen); if (!x) return;
        V *row=list(p->d); add(p->d,row,x);
        for (int j=1;j<width;j++) add(p->d,row,arg(p,key,0,0));
        if (forbidden) accept(p,row,K_FSPACE);
        add(p->d,args,clause(p,i,NULL,row));
    }
}
static void directions(Parser *p,V *args,const char *key,int width) {
    int k=peek(p);
    if (k!=K_HORIZ && k!=K_VERT) { rows(p,args,key,width,width==3); return; }
    do {
        size_t i=claim_head(p); V *values=list(p->d);
        rows(p,values,words[k-1],width,width==3);
        add(p->d,args,clause(p,i,words[k-1],values)); k=peek(p);
    } while (k==K_HORIZ || k==K_VERT);
}
static void via_names(Parser *p,V *args) {
    for (;;) {
        Parser v; size_t i=field_peek(p,&v);
        if (!part(&v,i) || measure_key(&v,i,words) || field_definition(&v,i) ||
            measure_next_infix(p,"USEVIAS",NULL) || (i!=p->i && field_starts_statement(&v,i))) break;
        claim_token(p,&v,name_end(&v,i)-1); p->i=i;
        Str s=name(p,1); V *x=node(p->d,N_StringLiteral,range(p,i,p->i));
        field(x,"value",strv(p->d,s)); add(p->d,args,x);
    }
    if (!svrf_count(args)) need(p,"USEVIAS","a via specification name");
}
static V *read_clause(Parser *p,int k) {
    size_t i=claim_head(p); const char *key=words[k-1]; V *a=list(p->d); int c;
    if (formats[k].sig) fixed(p,a,key,formats[k].sig);
    else switch (k) {
    case K_USEVIAS: via_names(p,a); break;
    case K_SPACE1: case K_SPACE2:
        fixed(p,a,key,"n");
        while ((c=peek(p))==K_METALSPACE || c==K_ENDTOEND || c==K_ENDTOLINE || c==K_DENSELINEEND || c==K_EUCLIDIAN)
            add(p->d,a,read_clause(p,c));
        break;
    case K_SPACE3:
        c=peek(p);
        if (c!=K_RECT && c!=K_SQUARE && c!=K_EUCLIDIAN) fixed(p,a,key,"n");
        while ((c=peek(p))==K_RECT || c==K_SQUARE || c==K_EUCLIDIAN || c==K_DBLSPACE || c==K_VIASPACE) {
            if (c==K_EUCLIDIAN) {
                size_t j=claim_head(p); V *radius=list(p->d);
                fixed(p,radius,"EUCLIDIAN","n"); add(p->d,a,clause(p,j,"EUCLIDIAN",radius));
            } else add(p->d,a,read_clause(p,c));
        }
        break;
    case K_EUCLIDIAN: break;
    case K_METALSPACE: case K_SPECWIDTH1: case K_SPECWIDTH2: directions(p,a,key,k==K_METALSPACE ? 3 : 1); break;
    case K_VIASPACE: case K_ENDTOEND: case K_ENDTOLINE: rows(p,a,key,k==K_VIASPACE ? 2 : 3,0); break;
    case K_VIAENC1: case K_VIAENC2: case K_RANGE:
        fixed(p,a,key,k==K_RANGE ? "no" : "l");
        if (!accept(p,a,K_GOOD)) need(p,key,"GOOD");
        while (accept(p,a,K_GOOD)) {}
        break;
    case K_WIDTHENC1: case K_WIDTHENC2:
        if (!accept(p,a,K_RANGE)) need(p,key,"RANGE");
        while (accept(p,a,K_RANGE)) {}
        break;
    case K_ADJACENTEDGE1: case K_ADJACENTEDGE2: case K_ADJACENTEND1: case K_ADJACENTEND2: {
        fixed(p,a,key,"nn"); V *x=arg(p,key,0,1);
        if (x) { add(p->d,a,x); fixed(p,a,key,"n"); } break;
    }
    case K_INNERVERTEX1: case K_INNERVERTEX2: case K_INNERVERTEXBELOW:
        if (k==K_INNERVERTEXBELOW) fixed(p,a,key,"l");
        if (accept(p,a,K_PROJECT)) {
            if (!accept(p,a,K_IVCORNER)) need(p,key,"IVCORNER");
            if (!accept(p,a,K_IVENCL)) need(p,key,"IVENCL");
        } else fixed(p,a,key,"nnnn");
        break;
    case K_FORBIDDENPITCH1: case K_FORBIDDENPITCH2:
        if (!accept(p,a,K_SINGLE)) accept(p,a,K_DOUBLE);
        fixed(p,a,key,"nnn"); break;
    case K_MINENCAREA1: case K_MINENCAREA2:
        fixed(p,a,key,"n");
        if (!accept(p,a,K_MOVE) && !accept(p,a,K_FILL)) need(p,key,"FILL or MOVE");
        break;
    case K_DOUBLEVIAS:
        while ((c=peek(p))==K_LESSENC1 || c==K_LESSENC2 || c==K_NODUPLICATE) add(p->d,a,read_clause(p,c));
        break;
    case K_START:
        measure_bounds(p,a,words,key,MEASURE_NUMERIC|MEASURE_KEEP_NEXT);
        if (!svrf_count(a)) need(p,key,"a constraint");
        break;
    case K_RDB: {
        accept(p,a,K_ONLY); Parser v; size_t j=field_peek(p,&v);
        V *s=measure_key(&v,j,words) && compact_field_end(&v,j,1)==j+1 ? NULL : field_literal(p,NULL,1);
        if (!s) need(p,key,"a filename");
        V *x=node(p->d,N_StringLiteral,range(p,j,p->i)); field(x,"value",strv(p->d,svrf_text(s))); add(p->d,a,x);
        while ((c=peek(p))==K_MAXIMUM || c==K_NOEMPTY || c==K_WINDOW || c==K_INSIDE || c==K_BY) add(p->d,a,read_clause(p,c));
        break;
    }
    case K_MAXIMUM:
        if (!accept(p,a,K_ALL)) {
            measure_guard_count(p,words,"RDB MAXIMUM");
            fixed(p,a,key,"n");
        }
        break;
    case K_WINDOW: fixed(p,a,key,"no"); accept(p,a,K_STEP); break;
    case K_INSIDE:
        measure_require(p,"OF",key);
        if (field_take(p,"EXTENT")) key="INSIDE OF EXTENT";
        else if (field_take(p,"LAYER")) { key="INSIDE OF LAYER"; fixed(p,a,key,"l"); }
        else { key="INSIDE OF"; fixed(p,a,key,"nnnn"); }
        break;
    case K_BY: measure_require(p,"CELL",key); key="BY CELL"; accept(p,a,K_NOPSEUDO); break;
    default: need(p,key,"its owning clause"); break;
    }
    return clause(p,i,key,a);
}
void dfm_transition(Parser *p,V *op) {
    const char *name="DFM TRANSITION"; unsigned char seen[K_COUNT]={0}; int modern=0,k;
    for (int n=3;n;n--) {
        measure_resume_before_field(p,n,words); add(p->d,get(op,"operands"),arg(p,name,1,0));
    }
    while ((k=peek(p)) && formats[k].root) {
        seen[k]=1; V *f=read_clause(p,k); add(p->d,get(op,"modifiers"),f);
        modern|=formats[k].modern;
        if (k==K_SPACE1 || k==K_SPACE2 || k==K_SPACE3) {
            V *a=get(f,"arguments");
            for (size_t j=0;j<svrf_count(a);j++) if (is_node(svrf_at(a,j),N_TransitionClause)) modern=1;
        }
    }
    Parser v; size_t i=field_peek(p,&v);
    if (k && !(i!=p->i && field_starts_statement(&v,i))) need(p,words[k-1],"its owning clause");
    static const int required[]={K_SPACE1,K_SPACE2,K_SPACE3,K_USEVIAS,K_ENC1,K_ENC2,K_SIZE3};
    for (size_t j=0;j<sizeof(required)/sizeof(required[0]);j++) {
        k=required[j];
        if (!seen[k] && (j<3 || (modern ? j==3 : j>3))) {
            measure_next_infix(p,name,words[k-1]); need(p,name,words[k-1]);
        }
    }
    measure_no_extra_field(p,name);
    measure_resume(p);
}
