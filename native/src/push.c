#include "measurement_fields.h"

static const char *const words[]={"LIGHT","MEDIUM","LOCATE","NOHCELLS","PUSH",NULL};
enum { LIGHT=1,MEDIUM,LOCATE,NOHCELLS,PUSH };

static size_t field_end(const Parser *p,size_t i,int key) {
    if (key!=LOCATE) return i+1;
    size_t j=nonl(p,i+1);
    return measure_key(p,j,words) || field_definition(p,j) ? SIZE_MAX : measure_atom_end(p,j);
}
static int can_finish_left(const Parser *p,size_t primary) {
    size_t j=primary+1,i=nonl(p,j);
    static const char *const cell[]={"CELL",NULL};
    if (measure_key(p,i,cell)) return 0;
    for (;;) {
        int k=measure_key(p,i,words);
        if (!k || k==PUSH) break;
        j=field_end(p,i,k);
        if (j==SIZE_MAX) return 1;
        i=nonl(p,j);
    }
    if (i>=p->limit || field_definition(p,i)) return 1;
    Tag t=p->t[i].tag;
    return t==T_END || t==T_PP || t==T_AT || (t==T_SYM && !at(p,i,"(") && !at(p,i,"$")) ||
           (t==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
            (has(p,i,F_INFIX_BP) || (i!=j && field_starts_statement(p,i))));
}
size_t push_primary(const Parser *p,size_t i,int have_layer) {
    if (i>=p->n || p->t[i].tag!=T_ID) return SIZE_MAX;
    Parser view; operation_lookahead(p,&view);
    int k=measure_key(&view,i,words);
    if (!k) return SIZE_MAX;
    for (;;) {
        size_t end;
        if (k==PUSH) return !have_layer || can_finish_left(&view,i) ? i : SIZE_MAX;
        if (k) end=field_end(&view,i,k);
        else if (!have_layer && !field_definition(&view,i)) { end=measure_atom_end(&view,i); have_layer=1; }
        else return SIZE_MAX;
        if (end==SIZE_MAX) return SIZE_MAX;
        i=nonl(&view,end); k=measure_key(&view,i,words);
    }
}
static V *target(Parser *p) {
    Parser view; size_t i=field_peek(p,&view);
    if (!part(&view,i)) return measure_arg(p,words,LAYER,50,MEASURE_KEEP_NEXT,"PUSH LOCATE","a target layer");
    measure_next_infix(p,"PUSH LOCATE","a target layer");
    size_t end=name_end(&view,i);
    if (measure_key(&view,i,words) || field_definition(&view,i) ||
        (i!=p->i && view.t[i].tag==T_ID && end==i+1 && field_starts_statement(&view,i) &&
         part(&view,end) && !measure_key(&view,end,words) && !field_definition(&view,end) && !has(&view,end,F_INFIX_BP)))
        measure_issue(p,lit("PUSH LOCATE requires a target layer"),i);
    claim_token(p,&view,end-1); p->i=i;
    Tag tag=view.t[i].tag;
    Kind k=end==i+1 && tag==T_NUM ? N_NumberLiteral : end==i+1 && tag==T_STR ? N_StringLiteral : N_LayerRef;
    Str value=k==N_LayerRef ? name(p,0) : spelling(p,p->i++);
    V *v=node(p->d,k,range(p,i,p->i));
    field(v,k==N_LayerRef ? "name" : "value",k==N_NumberLiteral ? numv(p->d,value) : strv(p->d,value));
    return v;
}
V *hierarchy_push(Parser *p,size_t start,size_t primary,V *input) {
    Doc *d=p->d;
    V *fields=NULL;
    unsigned seen=0;
    for (;;) {
        Parser view; operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (i==primary) { claim_token(p,&view,i); p->i=i+1; continue; }
        int key=measure_key(&view,i,words);
        if (key && key!=PUSH && !(i>primary && input && i!=p->i && infix_line(&view,i))) {
            unsigned group=key<=MEDIUM ? 1u : key==LOCATE ? 2u : 4u;
            if (seen&group) measure_issue(p,join(d,lit("Repeated or conflicting PUSH option: "),lit(words[key-1])),i);
            seen|=group;
            claim_token(p,&view,i); p->i=i+1;
            if (!fields) fields=list(d);
            if (key==LOCATE) {
                V *args=list(d);
                add(d,args,target(p));
                add(d,fields,measure_option(p,"LOCATE",args,i));
            } else add(d,fields,located_str(d,lit(words[key-1]),range(p,i,p->i)));
        } else if (!input) {
            static const char *const options[]={"LIGHT","MEDIUM","LOCATE","NOHCELLS",NULL};
            measure_resume_before_field(p,1,words);
            input=measure_arg(p,options,LAYER,50,MEASURE_KEEP_NEXT,"PUSH","an input layer");
        } else break;
    }
    V *n=node(d,fields ? N_DRCOp : N_UnaryOp,range(p,start,p->i));
    field(n,"op",strv(d,lit("PUSH")));
    if (!fields) field(n,"operand",input);
    else {
        V *layers=list(d); add(d,layers,input); field(n,"operands",layers);
        field(n,"constraints",list(d)); field(n,"modifiers",fields);
    }
    measure_resume(p);
    return n;
}
