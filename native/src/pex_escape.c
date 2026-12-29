#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { ESCAPE_CHARS=1, CHARACTER_MAP };
enum { END_FIELD=-1, OPERAND, K_OFF, K_NONE, K_REMOVE };
static const char *const keys[]={"OFF","NONE","REMOVE",NULL};

int pex_escape_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=4 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    Str a=svrf_text(svrf_at(words,2)),b=svrf_text(svrf_at(words,3));
    if (equals(a,"ESCAPE") && equals(b,"CHARACTERS")) return ESCAPE_CHARS;
    if (equals(a,"CHARACTER") && equals(b,"MAP")) return CHARACTER_MAP;
    return 0;
}

static int field_at(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT ||
        at(p,i,"{") || at(p,i,"}") || field_definition(p,i)) return END_FIELD;
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return END_FIELD;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        if (end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end+1,":") &&
            !at(p,end+1,"::") && !field_definition(p,end)) return END_FIELD;
    }
    if (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::")) {
        int key=measure_key(p,i,keys);
        if (key && compact_field_end(p,i,1)==i+1) return key;
        if (field_starts_statement(p,i)) return END_FIELD;
    }
    return OPERAND;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (field_at(p,end)!=END_FIELD) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end=nonl(p,end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static Str character_text(Parser *p,size_t i,Str s) {
    if (s.size<2 || s.data[s.size-1]!=s.data[0]) issue(p,i,"Unterminated character list");
    if (!memchr(s.data,'\\',s.size)) return sub(s,1,s.size-1);
    /* Unlike ordinary strings, a backslash before punctuation is data. */
    char *out=alloc_mem(p->d,s.size);
    size_t n=0;
    for (size_t j=1;j<s.size-1;j++) {
        char c=s.data[j];
        if (c=='\\') {
            if (++j==s.size-1) issue(p,i,"Unterminated character list");
            c=s.data[j];
            if (c=='n') c='\n';
            else if (c=='r') c='\r';
            else if (c=='t') c='\t';
            else if (c=='\r') {
                c='\n';
                if (s.data[j+1]=='\n') j++;
            } else if (c!='\n' && c!='\\' && c!='"' && c!='\'') out[n++]='\\';
        }
        out[n++]=c;
    }
    return (Str){out,n};
}

static V *characters(Parser *p,size_t i,int mapping) {
    if (p->t[i].tag!=T_STR || (mapping && raw(p,i).data[0]!='"'))
        issue(p,i,mapping ? "Expected a double-quoted character list" : "Expected a quoted character list or OFF");
    Str value=character_text(p,i,raw(p,i));
    p->i=i+1;
    return measure_item(p,N_StringLiteral,"value",strv(p->d,value),i);
}

void parse_pex_escape(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    V *args=get(n,"arguments");
    int mapping=kind==CHARACTER_MAP;
    size_t i=nonl(p,p->i);
    int key=field_at(p,i);
    if (key==END_FIELD) return;
    if (key==(mapping ? K_NONE : K_OFF)) {
        p->i=i+1;
        add(p->d,args,measure_option(p,keys[key-1],list(p->d),i));
        key=field_at(p,i=nonl(p,p->i));
    } else {
        if (!mapping || key!=K_REMOVE) {
            add(p->d,args,characters(p,i,mapping));
            key=field_at(p,i=nonl(p,p->i));
        }
        if (mapping && key==K_REMOVE) {
            size_t j=nonl(p,i+1);
            if (field_at(p,j)==END_FIELD) issue(p,j,"Expected a character list after REMOVE");
            V *fields=list(p->d);
            add(p->d,fields,characters(p,j,1));
            add(p->d,args,measure_option(p,"REMOVE",fields,i));
            key=field_at(p,i=nonl(p,p->i));
        }
    }
    if (key!=END_FIELD) issue(p,i,"Unexpected field after PEX netlist character list");
}

void validate_pex_escape(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    if (!svrf_count(args))
        diagnostic(d,"semantic.directive.missing_argument",lit("Expected a character list or switch"),
                   SVRF_ERROR,svrf_node_span(n));
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) arg=svrf_at(svrf_field(arg,"arguments"),0);
        if (!arg) continue;
        Str value=svrf_text(svrf_field(arg,"value"));
        size_t j=0;
        if (kind==CHARACTER_MAP) while (j<value.size && value.data[j]==' ') j++;
        if (j==value.size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty character list"),
                       SVRF_ERROR,svrf_value_span(arg));
    }
}
