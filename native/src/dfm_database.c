#include "measurement_fields.h"

static const char *const opts[]={"DIRECTORY","OVERWRITE","REVISIONS","ANNOTATE",NULL};
static const char *const selectors[]={"CONNECT","DEVICES","PINLOC","NOCONNECT","ORIGINAL","ANALYZE",
                                     "MEASURE","PROPERTY","DENSITY","ALL",NULL};
enum { DIRECTORY=1, OVERWRITE, REVISIONS, ANNOTATE };
enum { S_CONNECT=1, S_DEVICES, S_PINLOC, S_NOCONNECT, S_ALL=10 };

static int option(const Parser *p) {
    Parser v; size_t i=field_peek(p,&v);
    int key=measure_key(&v,i,opts);
    if (!key || (i!=p->i && infix_line(&v,i))) return 0;
    if (p->limit==p->window.end && v.limit<p->window.ceiling) v.limit=p->window.ceiling;
    return compact_field_end(&v,i,1)==i+1 ? key : 0;
}

static V *literal(Parser *p,Str s,size_t a,size_t b) {
    V *v=node(p->d,N_StringLiteral,range(p,a,b));
    field(v,"value",strv(p->d,s)); return v;
}

static V *selection(Parser *p,size_t a) {
    Doc *d=p->d; V *items=list(d);
    while (!field_take(p,"]")) {
        Parser v; size_t i=field_peek(p,&v);
        int key=measure_key(&v,i,selectors);
        if (!key) measure_issue(p,lit("Expected a DFM DATABASE selector or ]"),i);
        claim_token(p,&v,i); p->i=i+1;
        V *args=list(d);
        size_t j=field_peek(p,&v);
        if ((key==S_DEVICES || key==S_ALL) && field_take(p,"LAD"))
            add(d,args,measure_option(p,"LAD",list(d),j));
        add(d,items,measure_option(p,selectors[key-1],args,i));
    }
    V *v=node(d,N_DatabaseSelection,range(p,a,p->i)); field(v,"options",items); return v;
}

static void invalid_annotation(Parser *p,const Parser *v,size_t first,size_t where,const char *message) {
    size_t end=first;
    for (;;) {
        if (at(v,end,"]")) { end++; break; }
        if (end>=v->limit || v->t[end].tag==T_PP || v->t[end].tag==T_AT || at(v,end,"{") || at(v,end,"}") ||
            (end!=first && (field_definition(v,end) || (v->t[end-1].tag==T_NL && field_starts_statement(v,end))))) {
            if (v->t[first-1].tag==T_NL && field_definition(v,first)) end=first;
            break;
        }
        end++;
    }
    p->i=p->window.claimed=p->recovery_stop=end;
    syntax_at(p,where,lit(message));
}

V *annotation_field(Parser *p,size_t a) {
    Doc *d=p->d; Parser v;
    measure_require(p,"[","ANNOTATE");
    size_t i=field_peek(p,&v),end=i+1;
    /* A metadata name followed by '=' is a field here, not a layer assignment. */
    if (p->limit==p->window.end && v.limit<p->window.ceiling) v.limit=p->window.ceiling;
    Str name;
    if (i<v.limit && v.t[i].tag==T_STR) name=spelling(&v,i);
    else if (part(&v,i) || at(&v,i,"$") || at(&v,i,"/") || at(&v,i,".") || at(&v,i,"~") ||
             at(&v,i,"\\") || at(&v,i,"%") || at(&v,i,"*") || at(&v,i,"?")) {
        end=compact_field_end(&v,i,1); name=svrf_source(d,range(&v,i,end));
    } else { invalid_annotation(p,&v,i,i,"ANNOTATE requires a name"); return NULL; }
    size_t eq=nonl(&v,end);
    if (!at(&v,eq,"=")) invalid_annotation(p,&v,i,eq,"ANNOTATE requires =");
    size_t j=nonl(&v,eq+1);
    if (j>=v.limit || v.t[j].tag!=T_STR) invalid_annotation(p,&v,i,j,"ANNOTATE requires a quoted value");
    V *key=literal(&v,name,i,end),*value=literal(&v,spelling(&v,j),j,j+1);
    claim_token(p,&v,j); p->i=j+1;
    if (!field_take(p,"]")) invalid_annotation(p,&v,i,nonl(&v,p->i),"ANNOTATE requires ]");
    V *out=node(d,N_DatabaseAnnotation,range(p,a,p->i));
    field(out,"name",key); field(out,"value",value); return out;
}

void dfm_database(Parser *p,V *directive,size_t end) {
    Doc *d=p->d; Parser v; V *args=get(directive,"arguments");
    p->i=end;
    if (option(p)==DIRECTORY) { field_take(p,"DIRECTORY"); add(d,args,strv(d,lit("DIRECTORY"))); }
    size_t i=field_peek(p,&v);
    V *path=option(p) ? NULL : field_literal(p,NULL,1);
    if (!path) measure_issue(p,lit("DFM DATABASE requires an output directory"),i);
    add(d,args,literal(p,svrf_text(path),i,p->i));
    if (option(p)==OVERWRITE) {
        field_take(p,"OVERWRITE"); add(d,args,strv(d,lit("OVERWRITE")));
        if (option(p)==REVISIONS) { field_take(p,"REVISIONS"); add(d,args,strv(d,lit("REVISIONS"))); }
    }
    i=field_peek(p,&v);
    if (field_take(p,"[")) add(d,args,selection(p,i));
    while (option(p)==ANNOTATE) {
        i=field_peek(p,&v); field_take(p,"ANNOTATE"); add(d,args,annotation_field(p,i));
    }
    i=field_peek(p,&v);
    if (option(p) || at(&v,i,"[")) measure_issue(p,lit("Unexpected or misplaced DFM DATABASE option"),i);
}

void validate_database(Doc *d,V *directive) {
    V *args=get(directive,"arguments");
    for (size_t a=0;a<svrf_count(args);a++) {
        const V *group=svrf_at(args,a);
        if (!is_node(group,N_DatabaseSelection)) continue;
        unsigned seen=0;
        const V *items=svrf_field(group,"options");
        for (size_t i=0;i<svrf_count(items);i++) {
            const V *item=svrf_at(items,i); Str k=svrf_text(svrf_field(item,"kind"));
            int key=1; while (selectors[key-1] && !equals(k,selectors[key-1])) key++;
            unsigned flag=1u<<key,yes=(1u<<S_CONNECT)|(1u<<S_DEVICES)|(1u<<S_PINLOC),no=1u<<S_NOCONNECT;
            const char *msg=NULL;
            if (seen&flag) msg="Repeated DFM DATABASE selector";
            else if ((flag==no && (seen&yes)) || ((flag&yes) && (seen&no))) msg="Incompatible DFM DATABASE connectivity selectors";
            if (msg) diagnostic(d,"semantic.database.selector",lit(msg),SVRF_ERROR,svrf_value_span(item));
            seen|=flag;
        }
    }
}
