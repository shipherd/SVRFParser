#include "internal.h"

typedef enum { CF_NAMES, CF_LAYERS, CF_LITERAL, CF_TEXT, CF_SCALAR, CF_FLAG } FilterMode;
typedef struct { const char *head; FilterMode mode; const char *words[5]; } Filter;
static const Filter filters[]={
#include "cell_filters.inc"
};

static const Filter *clause(const Parser *p,size_t i,size_t *end) {
    if (i>=p->limit || p->t[i].tag!=T_ID || (!has(p,i,F_CELL_MODIFIER) && !at(p,i,"INSIDE"))) return NULL;
    for (size_t k=0;k<sizeof(filters)/sizeof(*filters);k++) {
        const Filter *f=filters+k;
        size_t j=i,w=0;
        while (f->words[w] && at(p,j,f->words[w])) {
            w++;
            if (!f->words[w]) { *end=j+1; return f; }
            j=nonl(p,j+1);
        }
    }
    return NULL;
}

Context cell_argument_context(Str head,size_t index) {
    for (size_t k=0;k<sizeof(filters)/sizeof(*filters);k++) if (equals(head,filters[k].head)) {
        FilterMode m=filters[k].mode;
        if (m==CF_LAYERS || (m==CF_TEXT && !index && strstr(filters[k].head," TEXT_LAYER"))) return LAYER;
        if (m==CF_SCALAR) return SCALAR;
        break;
    }
    return MODIFIER;
}

static int definition(const Parser *p,size_t i) {
    return part(p,i) && (at(p,nonl(p,name_end(p,i)),"=") || rule_brace(p,i)!=SIZE_MAX);
}

static V *argument(Parser *p,FilterMode mode,int required) {
    Parser look; operation_lookahead(p,&look);
    size_t i=nonl(&look,p->i),end,unused;
    int next_clause=0;
    if (i>=look.limit || definition(&look,i) || clause(&look,i,&end)) return NULL;
    if (i!=p->i && part(&look,i)) {
        end=name_end(&look,i);
        next_clause=clause(&look,end,&unused)!=NULL;
        if (!required && !next_clause && (has(&look,end,F_INFIX_BP|PREFIX_FLAGS)||at(&look,end,"NOT")||at(&look,end,"NET")))
            return NULL;
    }
    if (look.t[i].tag==T_ID) {
        if (has(&look,i,F_INFIX_BP) || at(&look,i,"NOT") || op_start(&look,i) ||
            (i!=p->i && starts_line(&look,i) && !(required && next_clause))) return NULL;
    } else if (!part(&look,i) && !(mode==CF_TEXT && at(&look,i,"?")) &&
               !(mode==CF_SCALAR && (at(&look,i,"(")||at(&look,i,"[")||at(&look,i,"+")||
                                    at(&look,i,"-")||at(&look,i,"$")))) return NULL;
    claim_token(p,&look,i); p->i=i;
    if (mode==CF_SCALAR) return expr(p,50,SCALAR);
    if (mode==CF_TEXT) return filter_name(p,1);
    if (p->t[i].tag==T_NUM && mode!=CF_LAYERS) {
        Str s=name(p,1); V *v=node(p->d,N_LayerRef,range(p,i,p->i));
        field(v,"name",strv(p->d,s)); return v;
    }
    return filter_name(p,0);
}

void parse_cell_filters(Parser *p,V *operation,V *left,size_t start) {
    Doc *d=p->d;
    V *args=get(operation,"operands"),*modifiers=get(operation,"modifiers"),*v;
    Parser look;
    size_t i,end;
    if (!left) {
        operation_lookahead(p,&look); i=nonl(&look,p->i);
        if (can_expr(&look,i) && !clause(&look,i,&end) && !definition(&look,i) && !(i!=p->i && starts_line(&look,i))) {
            claim_token(p,&look,i); p->i=i; left=expr(p,50,LAYER);
        }
    }
    if (left) {
        add(d,args,left);
        while ((v=argument(p,CF_NAMES,0))!=NULL) add(d,args,v);
    }
    for (;;) {
        operation_lookahead(p,&look); i=nonl(&look,p->i);
        const Filter *f=clause(&look,i,&end);
        if (!f) {
            if (i==p->i && i==p->limit && !definition(&look,i) && (has(&look,i,F_INFIX_BP)||at(&look,i,"NOT")||
                at(&look,i,"WITH")||at(&look,i,"NET"))) claim_token(p,&look,i);
            break;
        }
        if (definition(&look,end-1)) break;
        claim_token(p,&look,end-1); p->i=end;
        if (f->mode==CF_FLAG) { add(d,modifiers,strv(d,lit(f->head))); continue; }
        V *filter=node(d,N_CellFilter,range(p,i,end));
        field(filter,"kind",strv(d,lit(f->head)));
        V *values=array_field(d,filter,"arguments");
        for (;;) {
            int layer=f->mode==CF_TEXT && strstr(f->head," TEXT_LAYER") && !svrf_count(values);
            v=argument(p,layer ? CF_LAYERS : f->mode,!svrf_count(values)||f->mode==CF_TEXT);
            if (!v) {
                if (!svrf_count(values) || f->mode==CF_TEXT)
                    syntax_at(p,end-1,join(d,lit("Expected an argument for "),lit(f->head)));
                break;
            }
            add(d,values,v);
            if (!layer && f->mode!=CF_NAMES && f->mode!=CF_LAYERS) break;
        }
        ((Node *)filter)->span=range(p,i,p->i);
        add(d,modifiers,filter);
    }
    ((Node *)operation)->span=range(p,start,p->i);
}
