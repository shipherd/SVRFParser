#include "measurement_fields.h"

enum { POWERNAME=1, GROUNDNAME, LABELNAME, BREAKNAME, PRINT, PORTS, NOFLOAT, BREAK, EXCLUDE };
static const char *const options[]={"POWERNAME","GROUNDNAME","LABELNAME","BREAKNAME","PRINT","PORTS","NOFLOAT","BREAK","EXCLUDE",NULL};
static const char *const flags[]={"POWER","GROUND","LABELED",NULL};
static const char *const prints[]={"NETS","POLYGONS",NULL},*const output[]={"BY","FLAT",NULL};
static const char *const by_types[]={"CELL","LAYER",NULL},*const excludes[]={"SUPPLY","UNUSED",NULL};

static size_t look(const Parser *p,Parser *view) {
    operation_lookahead(p,view);
    return nonl(view,p->i);
}
static int peek(const Parser *p,Parser *view,size_t *i,const char *const words[]) {
    *i=look(p,view);
    return *i!=p->i && infix_line(view,*i) ? 0 : measure_key(view,*i,words);
}
static int choice(Parser *p,const char *const words[],const char *message) {
    Parser view; size_t i; int k=peek(p,&view,&i,words);
    if (!k) measure_issue(p,lit(message),i);
    claim_token(p,&view,i); p->i=i+1; return k;
}
static V *primitive(Parser *p,int required) {
    Parser v; size_t i=look(p,&v);
    if (at(&v,i,"(")) { claim_token(p,&v,i); p->i=i; return expr(p,90,SCALAR); }
    int neg=at(&v,i,"!") || (at(&v,i,"NOT") && !field_definition(&v,i) && !at(&v,i+1,":") && !at(&v,i+1,"::"));
    size_t j=neg ? nonl(&v,i+1) : i;
    if (j>=v.limit || v.t[j].tag!=T_ID || field_definition(&v,j) || measure_key(&v,j,options) ||
        (!measure_key(&v,j,flags) && j!=p->i && field_starts_statement(&v,j))) {
        if (neg || required) measure_issue(p,lit("Expected a PATHCHK condition"),j);
        return NULL;
    }
    claim_token(p,&v,j); p->i=j+1;
    V *flag=node(p->d,N_LayerRef,range(p,j,p->i));
    field(flag,"name",strv(p->d,spelling(p,j)));
    if (!neg) return flag;
    V *n=node(p->d,N_UnaryOp,range(p,i,p->i));
    field(n,"op",strv(p->d,lit("NOT"))); field(n,"operand",flag); return n;
}
static V *net_name(Parser *p,int grouped) {
    Parser v; size_t i=look(p,&v);
    if (!(part(&v,i) || at(&v,i,"?") || at(&v,i,"%") || at(&v,i,"$")) || field_definition(&v,i)) return NULL;
    size_t end=v.t[i].tag==T_STR ? i+1 : compact_field_end(&v,i,1);
    if (!grouped && ((end==i+1 && v.t[i].tag==T_ID && (measure_key(&v,i,options) ||
            field_starts_statement(&v,i) || has(&v,i,F_INFIX_BP))) ||
            (i!=p->i && (has(&v,end,F_INFIX_BP) || at(&v,end,"NOT") || at(&v,end,"NET"))))) return NULL;
    claim_token(p,&v,end-1); p->i=end;
    V *n=node(p->d,N_StringLiteral,range(p,i,end));
    field(n,"value",strv(p->d,v.t[i].tag==T_STR ? spelling(&v,i) : svrf_source(p->d,range(&v,i,end)))); return n;
}
static void names(Parser *p,V *args,int key) {
    for (;;) {
        Parser view; size_t i=look(p,&view);
        V *val=net_name(p,0);
        if (!val) break;
        if (key==BREAKNAME && field_take(p,"(")) {
            V *nets=list(p->d),*next;
            while ((next=net_name(p,1))!=NULL) add(p->d,nets,next);
            if (!svrf_count(nets) || !field_take(p,")")) measure_issue(p,lit("Expected a nonempty parenthesized list of break nets"),SIZE_MAX);
            V *cell=node(p->d,N_PathBreakCell,range(p,i,p->i));
            field(cell,"cell",val); field(cell,"nets",nets); val=cell;
        }
        add(p->d,args,val);
    }
    if (!svrf_count(args)) measure_issue(p,join(p->d,lit(options[key-1]),lit(" requires a net name")),SIZE_MAX);
}
void path_check(Parser *p,V *op) {
    Doc *d=p->d; Parser view; size_t start=look(p,&view);
    V *args=get(op,"operands"),*ms=get(op,"modifiers"),*cond=primitive(p,0);
    if (cond) {
        size_t i=look(p,&view);
        if (at(&view,i,"&&") || at(&view,i,"||")) {
            claim_token(p,&view,i); p->i=i+1;
            V *right=primitive(p,1),*b=node(d,N_BinaryOp,range(p,start,p->i));
            field(b,"op",strv(d,spelling(p,i))); field(b,"left",cond); field(b,"right",right); cond=b;
            i=look(p,&view);
            if (at(&view,i,"&&") || at(&view,i,"||")) measure_issue(p,lit("PATHCHK combines at most two primitive conditions"),i);
        }
        add(d,args,cond); i=look(p,&view);
        if (i==p->i || !infix_line(&view,i)) {
            V *layer=measure_arg(p,options,LAYER,50,0,"PATHCHK",NULL);
            if (layer) add(d,args,layer);
        }
    }
    for (;;) {
        size_t i,end; int key=peek(p,&view,&i,options);
        if (!key || (key==EXCLUDE && manual_at(&view,i,&end))) break;
        claim_token(p,&view,i); p->i=i+1;
        const char *kind=options[key-1]; V *values=list(d);
        if (key<=BREAKNAME) names(p,values,key);
        else if (key==PRINT) {
            kind=choice(p,prints,"PRINT requires NETS or POLYGONS")==1 ? "PRINT NETS" : "PRINT POLYGONS";
            size_t j=look(p,&view);
            V *file=measure_key(&view,j,options) || measure_key(&view,j,output) ? NULL : field_literal(p,NULL,1);
            if (!file || !svrf_text(file).size) measure_issue(p,join(d,lit(kind),lit(" requires a filename")),j);
            V *dest=node(d,N_StringLiteral,range(p,j,p->i)); field(dest,"value",strv(d,svrf_text(file))); add(d,values,dest);
            int mode;
            while ((mode=peek(p,&view,&j,output))!=0) {
                claim_token(p,&view,j); p->i=j+1;
                const char *how=mode==2 ? "FLAT" : choice(p,by_types,"BY requires CELL or LAYER")==1 ? "BY CELL" : "BY LAYER";
                add(d,values,measure_option(p,how,list(d),j));
            }
        } else if (key==EXCLUDE) kind=choice(p,excludes,"EXCLUDE requires SUPPLY or UNUSED")==1 ? "EXCLUDE SUPPLY" : "EXCLUDE UNUSED";
        else if (key==PORTS || key==BREAK) {
            measure_require(p,key==PORTS ? "ALSO" : "FILTERED",kind); kind=key==PORTS ? "PORTS ALSO" : "BREAK FILTERED";
        }
        add(d,ms,measure_option(p,kind,values,i));
    }
    measure_resume(p);
}

static int formal(const V *macro,Str name) {
    const V *params=svrf_field(macro,"params");
    for (size_t i=0;i<svrf_count(params);i++) if (equal(name,svrf_text(svrf_at(params,i)))) return 1;
    return 0;
}
#define issue(v,code,msg) diagnostic(d,"semantic.pathchk." code,lit(msg),SVRF_ERROR,svrf_value_span(v))
void validate_path_check(Doc *d,V *op,V *macro) {
    V *args=get(op,"operands"),*cond=(V *)svrf_at(args,0),*ms=get(op,"modifiers");
    int pair=is_node(cond,N_BinaryOp) && (equals(svrf_text(get(cond,"op")),"&&") || equals(svrf_text(get(cond,"op")),"||"));
    unsigned used=0,positive=0; int unknown=0;
    for (int j=0;cond && j<=pair;j++) {
        V *part=pair ? get(cond,j ? "right" : "left") : cond;
        int neg=is_node(part,N_UnaryOp) && equals(svrf_text(get(part,"op")),"NOT");
        V *flag=neg ? get(part,"operand") : part; Str id=svrf_text(get(flag,"name")); int k=0;
        while (k<3 && !(is_node(flag,N_LayerRef) && equals(id,flags[k]))) k++;
        if (k<3) { used|=1u<<k; if (!neg) positive|=1u<<k; }
        else { if (!is_node(flag,N_LayerRef) || !formal(macro,id)) issue(part,"condition","Expected POWER, GROUND or LABELED"); unknown=1; }
    }
    if (pair && (used&4u)) issue(cond,"condition","LABELED is a standalone condition");
    static const char *const kinds[]={"POWERNAME","GROUNDNAME","LABELNAME","BREAKNAME","PRINT NETS","PRINT POLYGONS",
        "EXCLUDE SUPPLY","EXCLUDE UNUSED","BREAK FILTERED","PORTS ALSO","NOFLOAT",NULL};
    unsigned seen=0;
    for (size_t j=0;j<svrf_count(ms);j++) {
        V *f=(V *)svrf_at(ms,j),*vs=get(f,"arguments"); Str kind=svrf_text(get(f,"kind")); int k=0;
        while (kinds[k] && !equals(kind,kinds[k])) k++;
        if (!kinds[k]) continue;
        if (seen&(1u<<k)) issue(f,"option","Repeated PATHCHK option");
        if (k>=4 && (seen&7u)) issue(f,"order","Name overrides must be trailing options");
        seen|=1u<<k;
        if (cond && !unknown && ((k<3 && !(used&(1u<<k))) || (k==6 && !(positive&3u))))
            issue(f,"flag_option","Option does not apply to this condition");
        if (k==4 || k==5) {
            unsigned prior=0;
            for (size_t q=1;q<svrf_count(vs);q++) {
                V *flag=(V *)svrf_at(vs,q); Str kind2=svrf_text(get(flag,"kind"));
                unsigned bit=equals(kind2,"FLAT") ? 1u : equals(kind2,"BY CELL") ? 2u : 4u;
                if (k!=5 || (prior&bit) || (bit==1u && (prior&2u)) || (bit==2u && (prior&1u)))
                    issue(flag,"print","Invalid or conflicting polygon reporting option");
                prior|=bit;
            }
        } else if (k==3) for (size_t q=0;q<svrf_count(vs);q++) {
            V *cell=get((V *)svrf_at(vs,q),"cell"); Str name=svrf_text(get(cell,"value"));
            if (name.size && memchr(name.data,'?',name.size)) issue(cell,"cell","A break cell name cannot contain a wildcard");
        }
    }
}
