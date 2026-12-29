#include "measurement_fields.h"

static const char *const words[]={"BOTTOM","LEFT","RIGHT","TOP","SEQUENTIAL","GROW","SHRINK",NULL};
enum { SEQUENTIAL=5,GROW,SHRINK };
static const char *const reserved[]={"BY","SEQUENTIAL","GROW","SHRINK",NULL};
static const char *const by_word[]={"BY",NULL};

static size_t direction_by(const Parser *p,size_t i,int key) {
    if (!key || key>=SEQUENTIAL) return SIZE_MAX;
    size_t by=nonl(p,i+1);
    return measure_key(p,by,by_word) ? by : SIZE_MAX;
}
static int reserved_scalar(const Parser *p,size_t i) {
    return measure_key(p,i,reserved) || direction_by(p,i,measure_key(p,i,words))!=SIZE_MAX;
}
static size_t field_end(const Parser *p,size_t i,int key) {
    if (key==SEQUENTIAL) return i+1;
    size_t by=direction_by(p,i,key);
    return by==SIZE_MAX ? SIZE_MAX : measure_scalar_end(p,nonl(p,by+1),reserved_scalar);
}
static int complete_row(const Parser *p,size_t start) {
    /* A complete row with its own layer is not a continuation of the preceding operation. */
    if ((!part(p,start) && !at(p,start,"(") && !at(p,start,"$")) ||
        at(p,start+1,"=") || at(p,start+1,"{")) return 0;
    int op=0,layer=0,direction=0,sequential=0;
    for (size_t i=start;;) {
        if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_NL || p->t[i].tag==T_PP ||
            p->t[i].tag==T_AT || at(p,i,"}") || at(p,i,")"))
            return op && layer && direction && (!sequential || op==GROW);
        int k=measure_key(p,i,words);
        size_t end;
        if (k>=GROW && !op) { op=k; end=i+1; }
        else if (k==SEQUENTIAL && !sequential) { sequential=1; end=i+1; }
        else if (direction_by(p,i,k)!=SIZE_MAX) { direction=1; end=field_end(p,i,k); }
        else if (!layer && !measure_key(p,i,reserved) && !field_definition(p,i)) {
            layer=1; end=measure_atom_end(p,i);
        } else return 0;
        if (end==SIZE_MAX || p->t[end-1].a.line!=p->t[start].a.line) return 0;
        i=end;
    }
}
static int tail_has_input(const Parser *p,size_t primary) {
    size_t end=primary+1,i; int k;
    for (;;) {
        i=nonl(p,end); k=measure_key(p,i,words);
        if (i!=end && complete_row(p,i)) return 0;
        size_t after=field_end(p,i,k);
        if (after==SIZE_MAX) break;
        end=after;
    }
    return (part(p,i) || at(p,i,"(") || at(p,i,"$")) &&
           !(k>=GROW || field_definition(p,i) || (p->t[i].tag==T_ID && !at(p,i+1,":") &&
             !at(p,i+1,"::") && has(p,i,F_INFIX_BP)) ||
             (i!=end && (field_starts_statement(p,i) || infix_line(p,i))));
}
size_t directional_size_primary(const Parser *p,size_t i,int have_layer) {
    Parser view; operation_lookahead(p,&view);
    int k=measure_key(&view,i,words);
    if (!k || (k<GROW && field_end(&view,i,k)==SIZE_MAX)) return SIZE_MAX;
    while (k<GROW) {
        size_t end=field_end(&view,i,k);
        if (end==SIZE_MAX) {
            if (have_layer || measure_key(&view,i,reserved) || direction_by(&view,i,k)!=SIZE_MAX ||
                field_definition(&view,i)) return SIZE_MAX;
            end=measure_atom_end(&view,i);
            if (end==SIZE_MAX) return end;
            have_layer=1;
        }
        i=nonl(&view,end); k=measure_key(&view,i,words);
    }
    return have_layer && tail_has_input(&view,i) ? SIZE_MAX : i;
}
static int later_direction(const Parser *p,size_t primary) {
    size_t i=nonl(p,primary+1);
    int input=0;
    for (;;) {
        int k=measure_key(p,i,words);
        size_t end;
        if (direction_by(p,i,k)!=SIZE_MAX) return 1;
        if (k==SEQUENTIAL) end=i+1;
        else if (!input && !measure_key(p,i,reserved) && !field_definition(p,i)) {
            end=measure_atom_end(p,i);
            if (end==SIZE_MAX) return 0;
            input=1;
        } else return 0;
        i=nonl(p,end);
    }
}
static size_t following_owner(const Parser *p,size_t start,size_t *checked) {
    /* A complete prefix on its own line takes precedence. Otherwise
       reserve a direction needed by a following primary with none of its own. */
    size_t i=start,row=SIZE_MAX,last=SIZE_MAX,seq=SIZE_MAX,cut=SIZE_MAX;
    int layer=0,k;
    while ((k=measure_key(p,i,words))<GROW) {
        if (i && p->t[i-1].tag==T_NL && complete_row(p,i)) {
            *checked=i==start ? i+1 : i;
            return i==start ? i : SIZE_MAX;
        }
        size_t end=field_end(p,i,k);
        if (end!=SIZE_MAX) {
            if (i && p->t[i-1].tag==T_NL) row=i;
            if (k==SEQUENTIAL) seq=i; else last=i;
        } else if (!layer && !measure_key(p,i,reserved) && direction_by(p,i,k)==SIZE_MAX && !field_definition(p,i)) {
            end=measure_atom_end(p,i);
            if (end==SIZE_MAX) { *checked=i+1; return SIZE_MAX; }
            layer=1;
        } else { *checked=i+1; return SIZE_MAX; }
        i=nonl(p,end);
    }
    *checked=i+1;
    if (layer && tail_has_input(p,i)) return SIZE_MAX;
    if (row!=SIZE_MAX && p->t[row].a.line==p->t[i].a.line) cut=row;
    else if (last!=SIZE_MAX && !later_direction(p,i)) cut=row<=last ? row : start;
    if (cut!=SIZE_MAX && seq!=SIZE_MAX && cut<=seq && k==SHRINK) { *checked=seq+1; return SIZE_MAX; }
    return cut;
}
V *directional_size(Parser *p,size_t start,size_t primary,V *input) {
    Doc *d=p->d;
    const char *op=p->t[primary].word->text;
    V *mods=list(d);
    int have_direction=0,sequential=0;
    size_t cut=SIZE_MAX,checked=0;
    for (;;) {
        Parser view; operation_lookahead(p,&view);
        size_t i=nonl(&view,p->i);
        if (i==primary) { claim_token(p,&view,i); p->i=i+1; continue; }
        int k=measure_key(&view,i,words);
        size_t by=direction_by(&view,i,k);
        const char *missing=!input ? "an input layer" : !have_direction ? "a directional BY clause" : NULL;
        if (i>primary && !missing && (by!=SIZE_MAX || k==SEQUENTIAL)) {
            if (i>=checked) cut=following_owner(&view,i,&checked);
            if (i==cut) break;
        }
        if (i>primary && by==SIZE_MAX && measure_next_infix(p,op,missing)) break;
        if (by!=SIZE_MAX) {
            claim_token(p,&view,by); p->i=by+1;
            size_t j=nonl(&view,p->i);
            if (direction_by(&view,j,measure_key(&view,j,words))!=SIZE_MAX)
                measure_issue(p,join(d,lit(op),lit(" requires a distance")),j);
            V *v=measure_arg(p,reserved,SCALAR,35,MEASURE_KEEP_NEXT,op,"a distance");
            add(d,mods,located_str(d,lit(words[k-1]),range(p,i,i+1)));
            add(d,mods,pair(d,strv(d,lit("BY")),v)); have_direction=1;
        } else if (k==SEQUENTIAL) {
            if (strcmp(op,"GROW") || sequential) measure_issue(p,lit("SEQUENTIAL is allowed once on GROW only"),i);
            claim_token(p,&view,i); p->i=i+1;
            add(d,mods,located_str(d,lit("SEQUENTIAL"),range(p,i,i+1))); sequential=1;
        } else if (measure_key(&view,i,by_word)) {
            measure_issue(p,join(d,lit(op),lit(" requires a direction before BY")),i);
        } else if (!input) {
            measure_resume_before_field(p,1,words);
            input=measure_arg(p,reserved,LAYER,35,MEASURE_KEEP_NEXT,op,"an input layer");
        } else if (missing) {
            measure_issue(p,join(d,join(d,lit(op),lit(" requires ")),lit(missing)),i);
        } else if (k && k<SEQUENTIAL && i==p->i) {
            measure_issue(p,join(d,lit(op),lit(" direction requires BY")),i);
        } else break;
    }
    V *n=node(d,N_DRCOp,range(p,start,p->i)),*args=list(d);
    add(d,args,input); field(n,"op",strv(d,lit(op))); field(n,"operands",args);
    field(n,"constraints",list(d)); field(n,"modifiers",mods);
    measure_resume(p); return n;
}
