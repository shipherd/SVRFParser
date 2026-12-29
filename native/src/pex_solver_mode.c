#include "measurement_fields.h"
#include "typed_directives.h"
#include <string.h>

enum { NETS=1, EXCLUDE_NETS, LAYERS, LAYOUTNAMES, SOURCENAMES, TOPLEVEL, RECURSIVE, MEMS };
static const char *const keys[]={
    "NETS","EXCLUDE_NETS","LAYERS","LAYOUTNAMES","SOURCENAMES","TOPLEVEL","RECURSIVE","MEMS",NULL
};

int pex_solver_mode_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"FIELDSOLVER") && equals(svrf_text(svrf_at(words,2)),"MODE");
}

static size_t qualified_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) end+=2;
    return end;
}

static int statement_at(const Parser *p,size_t i) {
    if (field_definition(p,i)) return 1;
    if (i>=p->limit || p->t[i].tag!=T_ID) return 0;
    size_t sep=nonl(p,i+1),end;
    if (at(p,sep,":") || at(p,sep,"::")) return 0;
    if (at(p,i,"MASK")) return manual_at(p,i,&end)!=NULL;
    return field_starts_statement(p,i);
}

static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE")) return rectangle_postfix(p,op+1);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || statement_at(p,end);
    }
    return 0;
}

/* Count operands after the entire head, including multiword prefix operations. */
static int prefix_operation(const Parser *p,size_t op) {
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if (h && !strcmp(h->name,"NOT RECTANGLE")) return !rectangle_postfix(p,end);
    size_t left=nonl(p,h ? end : op+1);
    if (h && (h->kind==H_SELECTION || h->kind==H_WIDTH || h->kind==H_NEIGHBOR ||
              !strcmp(h->name,"NOT ANGLE"))) return !has(p,left,F_COMPARISON_SYMBOLS);
    if (!field_starts_statement(p,op)) return 0;
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i,int selector,int required) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    size_t op;
    int field=0;
    if (part(p,i)) {
        op=qualified_end(p,i);
        if (at(p,op,":") || at(p,op,"::")) return 0;
        if (statement_at(p,i)) return 1;
        int keyword=measure_key(p,i,keys);
        int name=selector==NETS ? tag==T_STR && op==i+1 : selector && tag!=T_NUM && !keyword;
        if (required && name) return 0;
        /* A keyword on a fresh line can itself be the operation's input. */
        field=name || (keyword && i && p->t[i-1].tag!=T_NL);
    } else if (at(p,i,"(")) op=measure_atom_end(p,i);
    else return tag==T_END || tag==T_AT || tag==T_PP || at(p,i,"}");
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    if (postfix(p,op)) return 1;
    if (at(p,i,"(")) return has(p,op,F_INFIX_BP) && !at(p,op,"BY");
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view) && (!field || !prefix_operation(p,op));
}

static void bad(Parser *p,size_t i,Str message) {
    size_t end=i;
    while (!boundary(p,end,0,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=qualified_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static int option(Parser *p,V *args,int first,int last) {
    size_t i=nonl(p,p->i);
    int key=measure_key(p,i,keys);
    if (key<first || key>last || boundary(p,i,0,0)) return 0;
    p->i=i+1;
    add(p->d,args,measure_option(p,keys[key-1],list(p->d),i));
    return key;
}

static V *name_field(Parser *p,size_t i,int selector) {
    Tag tag=p->t[i].tag;
    if ((tag!=T_ID && tag!=T_STR) || measure_key(p,i,keys))
        bad(p,i,join(p->d,lit("Expected a name after "),lit(keys[selector-1])));
    size_t end=qualified_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) bad(p,end,lit("Incomplete qualified name"));
    int quoted=tag==T_STR && end==i+1;
    if (selector==NETS && !quoted) bad(p,i,lit("Expected a quoted net name"));
    for (size_t j=i;j<end;j+=2) {
        Str text=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(text)) bad(p,j,lit("Unterminated name"));
        if (p->t[j].tag==T_ID && memchr(text.data,'?',text.size)) bad(p,j,lit("Quote wildcard names"));
    }
    p->i=end;
    if (quoted) return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str text=pack(p,i,end,0,0,0);
    if (selector==LAYERS) {
        V *name=spelled_str(p->d,pack(p,i,end,0,1,1),text,range(p,i,end),0);
        return measure_item(p,N_LayerRef,"name",name,i);
    }
    return measure_item(p,N_TraceName,"name",strv(p->d,text),i);
}

void parse_pex_solver_mode(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (i<p->limit && p->t[i].tag==T_NUM && (equals(raw(p,i),"200") || equals(raw(p,i),"600")) &&
        !field_definition(p,i)) {
        p->i=i+1;
        add(p->d,args,measure_item(p,N_NumberLiteral,"value",numv(p->d,raw(p,i)),i));
    } else if (measure_key(p,i,keys)==MEMS) {
        p->i=i+1;
        add(p->d,args,measure_option(p,"MEMS",list(p->d),i));
    } else bad(p,i,lit("Expected 200, 600 or MEMS in PEX FIELDSOLVER MODE"));
    int selector=option(p,args,NETS,LAYERS);
    if (selector) {
        if (selector!=LAYERS) {
            option(p,args,LAYOUTNAMES,SOURCENAMES);
            option(p,args,TOPLEVEL,RECURSIVE);
        }
        size_t first=svrf_count(args),selector_line=p->t[p->i-1].b.line;
        i=nonl(p,p->i);
        /* Only a first name on the selector's own row takes priority over infix syntax. */
        int required=i<p->limit && p->t[i].a.line==selector_line;
        while (!boundary(p,i,selector,required)) {
            add(p->d,args,name_field(p,i,selector));
            required=0;
            i=nonl(p,p->i);
        }
        if (svrf_count(args)==first)
            bad(p,i,join(p->d,lit("Expected a name after "),lit(keys[selector-1])));
    } else {
        i=nonl(p,p->i);
        if (!boundary(p,i,0,0)) bad(p,i,join(p->d,lit("Unexpected field after "),lit(command)));
    }
    p->window=outer;
}

void validate_pex_solver_mode(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=2;i<svrf_count(args);i++) {
        const V *field=svrf_at(args,i);
        if (is_node(field,N_StringLiteral) && !svrf_text(svrf_field(field,"value")).size)
            diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty name"),
                       SVRF_ERROR,svrf_node_span(field));
    }
}

typedef struct Net {
    struct Net *next;
    Str name;
    int scope;
    PPPath *owners[3];
} Net;

typedef struct {
    PPIndex *guards;
    PPPath *global,*exclude;
    Net **buckets;
    size_t capacity;
    unsigned modes;
} Settings;

static void visit(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_solver_mode_head(n)) return;
    Settings *s=ctx;
    const V *args=get(n,"arguments");
    size_t count=svrf_count(args);
    Str selector=svrf_text(svrf_field(svrf_at(args,1),"kind"));
    if (count==1 || equals(selector,"EXCLUDE_NETS")) {
        if (s->buckets) return;
        PPPath **owners=count==1 ? &s->global : &s->exclude;
        int level=pp_coverage(s->guards,*owners,region);
        if (level) result_config_note(d,n,"semantic.pex.duplicate_solver_mode",
                                      "Repeated fieldsolver mode setting",level==2);
        pp_remember(s->guards,owners,region);
        return;
    }
    if (!equals(selector,"NETS")) return;
    Str value=svrf_text(svrf_field(svrf_at(args,0),"value"));
    int mode=equals(value,"200") ? 0 : equals(value,"600") ? 1 : 2;
    if (!s->buckets) {
        s->capacity+=count-2;
        s->modes|=1u<<mode;
        return;
    }
    int scope=0;
    for (size_t i=2;i<count;i++) {
        V *field=(V *)svrf_at(args,i);
        if (is_node(field,N_GeometryOption)) {
            Str key=svrf_text(get(field,"kind"));
            if (equals(key,"SOURCENAMES")) scope|=1;
            if (equals(key,"RECURSIVE")) scope|=2;
            continue;
        }
        Str name=upper(d,svrf_text(get(field,"value")));
        if (!name.size) continue;
        Net **slot=s->buckets+str_hash(name)%s->capacity;
        Net *entry=*slot;
        while (entry && (entry->scope!=scope || !equal(entry->name,name))) entry=entry->next;
        if (!entry) {
            entry=alloc_mem(d,sizeof(*entry));
            *entry=(Net){.next=*slot,.name=name,.scope=scope};
            *slot=entry;
        }
        for (int m=0;m<3;m++) {
            if (m!=mode && pp_coverage(s->guards,entry->owners[m],region)) {
                result_config_note(d,field,"semantic.pex.solver_mode_conflict","Different modes for the same net",0);
                break;
            }
        }
        pp_remember(s->guards,&entry->owners[mode],region);
    }
}

void check_pex_solver_mode(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,visit,&s);
    /* Only build the net index when multiple accuracies are in use. */
    if (!(s.modes & (s.modes-1u))) return;
    s.buckets=alloc_array(d,s.capacity,sizeof(*s.buckets));
    memset(s.buckets,0,s.capacity*sizeof(*s.buckets));
    pp_visit_configuration(d,statements,guards,root,visit,&s);
}
