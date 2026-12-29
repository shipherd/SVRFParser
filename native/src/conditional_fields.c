#include "conditional_fields.h"

size_t choice_peek(Parser *p,Parser *view) {
    operation_lookahead(p,view);
    size_t i=nonl(view,p->i);
    if (i==view->limit && i==p->window.end && i<p->window.ceiling && p->t[i].tag==T_PP)
        view->limit=p->window.ceiling;
    return i;
}
typedef struct Frame { struct Frame *parent; V *header,*body,*otherwise; size_t start; } Frame;
static int read_member(Parser *p,size_t i,FieldReader read,void *ctx,FieldOwner owns_error,
                       V **out,svrf_diagnostic *fault) {
    Parser saved=*p;
    size_t nd=p->d->nd;
    Handler h; p->handler=&h; p->recovery_stop=0;
    if (setjmp(h.jump)==0) {
        *out=read(p,i,ctx);
        p->handler=saved.handler; p->recovery_stop=saved.recovery_stop;
        return *out!=NULL;
    }
    size_t stop=p->recovery_stop;
    *p=saved;
    if (stop<=i || stop>p->limit || p->d->nd<=nd || !owns_error(p,i)) return 0;
    if (!fault->code) *fault=p->d->diag[p->d->nd-1];
    p->d->nd=nd; p->i=stop; *out=NULL; return 1;
}
static V *choice_body(Parser *p,FieldReader read,void *ctx,FieldOwner owns_error,svrf_diagnostic *fault) {
    Frame *stack=NULL;
    int owned=0;
    for (;;) {
        size_t i=nonl(p,p->i);
        if (i>=p->limit) return NULL;
        p->i=i;
        if (condition_open(p,i)) {
            p->i++;
            V *n=pp_named_header(p,i,line_end(p,p->i),0);
            if (stack) add(p->d,stack->body,n);
            Frame *f=alloc_mem(p->d,sizeof(*f));
            *f=(Frame){stack,n,array_field(p->d,n,"then_body"),array_field(p->d,n,"else_body"),i};
            stack=f;
        } else if (at(p,i,"#ELSE") || at(p,i,"#ENDIF")) {
            p->i=line_end(p,i+1);
            if (at(p,i,"#ELSE")) {
                if (stack->body==stack->otherwise) return NULL;
                stack->body=stack->otherwise;
            } else {
                V *n=stack->header;
                ((Node *)n)->span=range(p,stack->start,p->i);
                stack=stack->parent;
                if (!stack) return owned ? n : NULL;
            }
        } else {
            V *m;
            if (owns_error) {
                if (!read_member(p,i,read,ctx,owns_error,&m,fault)) return NULL;
            } else if ((m=read(p,i,ctx))==NULL) return NULL;
            if (m) add(p->d,stack->body,m);
            owned=1;
        }
    }
}
V *field_choice(Parser *p,const Parser *view,size_t start,FieldReader read,void *ctx,FieldOwner owns_error) {
    /* Leave a mixed or ordinary statement block entirely to the enclosing grammar. */
    Parser trial=*view;
    Handler h;
    Mark mark=arena_mark(p->d);
    size_t nd=p->d->nd;
    trial.handler=&h; trial.probe=1; trial.i=start;
    if (setjmp(h.jump)==0) {
        svrf_diagnostic fault={0};
        V *n=choice_body(&trial,read,ctx,owns_error,&fault);
        if (n && p->d->nd==nd) {
            claim_token(p,view,trial.i-1); p->i=trial.i;
            if (fault.code) { p->recovery_stop=p->i; syntax_span(p,fault.span,fault.message); }
            return n;
        }
    }
    p->d->nd=nd; arena_reset(p->d,mark); return NULL;
}
