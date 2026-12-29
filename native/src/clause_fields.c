#include "internal.h"

int field_definition(const Parser *p,size_t i) {
    if (!part(p,i)) return 0;
    size_t tail=nonl(p,name_end(p,i));
    if (at(p,tail,"=") || rule_brace(p,i)!=SIZE_MAX) return 1;
    /* A unit may stop at the brace of the next named rule. Recognize it
       without extending the expression window or consuming the rule name. */
    return tail==p->limit && tail==p->window.end && tail<p->window.ceiling &&
           p->t[tail].tag==T_SYM && equals(raw(p,tail),"{");
}
size_t field_peek(const Parser *p,Parser *view) {
    statement_lookahead(p,view); return nonl(view,p->i);
}
int field_take(Parser *p,const char *word) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (!at(&view,i,word) || (view.t[i].tag==T_ID && field_definition(&view,i))) return 0;
    claim_token(p,&view,i); p->i=i+1; return 1;
}
void field_fail(Parser *p,Str message,size_t at_index) {
    Parser view;
    size_t i=field_peek(p,&view);
    size_t end=i;
    while (end<view.limit && view.t[end].tag!=T_PP && view.t[end].tag!=T_AT && !at(&view,end,"}") &&
           !field_definition(&view,end) && !(end && view.t[end-1].tag==T_NL && (starts_line(&view,end)||op_start(&view,end)))) end++;
    p->recovery_stop=end;
    syntax_at(p,at_index==SIZE_MAX ? i : at_index,message);
}
int field_starts_statement(const Parser *p,size_t i) {
    size_t end=i;
    return starts_line(p,i) || op_start(p,i) || manual_at(p,i,&end);
}
V *field_literal(Parser *p,const char *stop,int path) {
    Doc *d=p->d;
    Parser view;
    size_t i=field_peek(p,&view);
    int path_start=at(&view,i,"$")||at(&view,i,"/")||at(&view,i,".")||at(&view,i,"%")||at(&view,i,"~")||at(&view,i,"\\");
    if (!(part(&view,i) || (path && path_start)) || field_definition(&view,i)) return NULL;
    /* A braced environment name inside a filename is not a rule block. */
    if (p->limit==p->window.end && p->window.ceiling>view.limit) view.limit=p->window.ceiling;
    size_t end=view.t[i].tag==T_STR ? i+1 : compact_field_end(&view,i,path);
    if (view.t[i].tag==T_ID && end==i+1 &&
        ((stop && at(&view,i,stop)) || (i!=p->i && field_starts_statement(&view,i)))) return NULL;
    V *value=view.t[i].tag==T_STR ? quotedv(d,spelling(&view,i)) : strv(d,svrf_source(d,range(&view,i,end)));
    claim_token(p,&view,end-1); p->i=end;
    return value;
}
