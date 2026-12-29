#include "measurement_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { HEADER_COMMENT=1, SIMPLE_OUTPUT };
enum { K_CALIBREVIEW=1, K_DSPF, K_ELDO, K_HSPICE, K_SPECTRE, K_LAYOUTNAMES, K_SOURCENAMES,
       K_SEPARATOR, K_LOCATION, K_DBU, K_RCNAMED };
static const char *const keys[]={
    "CALIBREVIEW","DSPF","ELDO","HSPICE","SPECTRE","LAYOUTNAMES","SOURCENAMES",
    "SEPARATOR","LOCATION","DBU","RCNAMED",NULL
};

int pex_netlist_comments_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"NETLIST")) return 0;
    Str last=svrf_text(svrf_at(words,2));
    return equals(last,"COMMENT") ? HEADER_COMMENT : equals(last,"SIMPLE") ? SIMPLE_OUTPUT : 0;
}

static int infix(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit) return 1;
    Tag t=p->t[i].tag;
    return t==T_END || t==T_PP || t==T_AT || at(p,i,"}") || field_definition(p,i) ||
           infix(p,i) || (t==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

/* As for SELECT FILE, a quoted field can precede a complete prefix operation
   or be the first input of an infix/postfix operation. */
static int comment_boundary(const Parser *p,size_t i,int value) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (field_definition(p,i)) return 1;
    if (p->t[i].tag==T_ID && compact_field_end(p,i,1)==i+1 && field_starts_statement(p,i)) return 1;
    if (!value && at(p,i,"$") && i+1<p->limit && p->t[i].b.byte==p->t[i+1].a.byte) i++;
    if (!part(p,i)) return 0;
    size_t op=name_end(p,i),end;
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    const ExprHead *head=expression_head(p,op,&end);
    if (!head) end=op+1;
    size_t arg=nonl(p,end);
    static const char *const by[]={"BY",NULL};
    static const char *const holes[]={"INNER","EMPTY","SINGULAR",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"RECTANGLE") || (at(p,op,"NOT") && head && at(p,nonl(p,op+1),"RECTANGLE")))
        return rectangle_postfix(p,end);
    if (at(p,op,"HOLES") && measure_key(p,arg,holes)) return 1;
    int copy=at(p,end-1,"COPY");
    if (copy || at(p,end-1,"DONUT") || at(p,end-1,"HOLES")) {
        if (!value && arg<p->limit && p->t[arg].tag==T_ID && !at(p,arg+1,":") && !at(p,arg+1,"::") &&
            (has(p,arg,F_INFIX_BP) || (!copy && field_starts_statement(p,arg)))) return 1;
        return !can_expr(p,arg) || field_definition(p,arg) ||
               (arg>end && (starts_line(p,arg) || op_start(p,arg)));
    }
    if (head && head->kind==H_NEIGHBOR && !value) return 1;
    if ((head && (head->kind==H_SELECTION || head->kind==H_WIDTH || head->kind==H_NEIGHBOR)) ||
        at(p,end-1,"ANGLE")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_NET_NAMES || head->kind==H_TEXT)) {
        static const char *const fields[]={"PRIMARY","DEPTH","CASE","UNIQUE","INSIDE",NULL};
        size_t after=measure_atom_end(p,arg);
        if (!value || after==SIZE_MAX) return 1;
        size_t name=nonl(p,after);
        if (at(p,name,"?")) return 0;
        return !part(p,name) || field_definition(p,name) || field_starts_statement(p,name) ||
               (name!=after && infix_line(p,name)) || (head->kind==H_TEXT && measure_key(p,name,fields));
    }
    if (at(p,op,"AND")) {
        if (has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
        if (value && has(p,measure_atom_end(p,arg),F_COMPARISON_SYMBOLS)) return 0;
    }
    if (!infix(p,i) && !((at(p,op,"NET") || at(p,op,"WITH")) && head && head->kind!=H_PRIMARY)) return 0;
    if (!value || !field_starts_statement(p,op)) return 1;
    /* Count both inputs after the full operator, including multiword heads. */
    size_t right=measure_atom_end(p,arg);
    return right>=p->limit || measure_atom_end(p,right)==SIZE_MAX ||
           (has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) ||
           field_definition(p,right) || field_starts_statement(p,right);
}

static int statement_boundary(const Parser *p,size_t i,int kind) {
    return kind==HEADER_COMMENT ? comment_boundary(p,i,0) : boundary(p,i);
}

static void bad_field(Parser *p,size_t i,Str message,int kind) {
    if (at(p,i,"[")) {
        p->i=i;
        reject_bracket_field(p,lit("PEX NETLIST"));
    }
    /* Consume the malformed field, but not a statement sharing its row. */
    size_t end=i;
    while (end<p->limit && p->t[end].tag!=T_NL && !statement_boundary(p,end,kind)) end++;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static void bad(Parser *p,size_t i,Str message) {
    bad_field(p,i,message,SIMPLE_OUTPUT);
}

static int key(const Parser *p,size_t i,const char *const words[]) {
    int k=measure_key(p,i,words);
    return k && compact_field_end(p,i,1)==i+1 && !infix(p,i) ? k : 0;
}

static V *quoted(Parser *p) {
    size_t i=nonl(p,p->i);
    if (i>=p->limit || p->t[i].tag!=T_STR || comment_boundary(p,i,1)) return NULL;
    if (!closed_quoted_field(raw(p,i)))
        bad_field(p,i,lit("Unterminated PEX NETLIST COMMENT string"),HEADER_COMMENT);
    p->i=i+1;
    V *n=node(p->d,N_StringLiteral,range(p,i,p->i));
    field(n,"value",strv(p->d,spelling(p,i)));
    return n;
}

static void comment(Parser *p,V *args) {
    static const char *const file[]={"FILE",NULL};
    V *text=quoted(p);
    if (text) add(p->d,args,text);
    size_t i=nonl(p,p->i);
    if (key(p,i,file) && !comment_boundary(p,i,0)) {
        p->i=i+1;
        V *files=list(p->d),*item;
        while ((item=quoted(p))) add(p->d,files,item);
        if (!svrf_count(files)) bad_field(p,nonl(p,p->i),lit("Expected a quoted filename after FILE"),HEADER_COMMENT);
        add(p->d,args,measure_option(p,"FILE",files,i));
    } else if (!text) bad_field(p,i,lit("Expected a quoted comment or FILE"),HEADER_COMMENT);
}

static V *literal_name(Parser *p,const char *label) {
    size_t i=nonl(p,p->i);
    int symbol=at(p,i,"$") || at(p,i,"/") || at(p,i,".") || at(p,i,"~") ||
               at(p,i,"\\") || at(p,i,"%") || at(p,i,"-") || at(p,i,"+");
    if ((!part(p,i) && !symbol) || field_definition(p,i) || infix(p,i))
        bad(p,i,lit(label));
    int string=p->t[i].tag==T_STR;
    size_t end=string ? i+1 : compact_field_end(p,i,1);
    if (end==i+1 && (key(p,i,keys) || boundary(p,i))) bad(p,i,lit(label));
    p->i=end;
    Span span=range(p,i,end);
    V *n=node(p->d,string ? N_StringLiteral : N_TraceName,span);
    field(n,string ? "value" : "name",strv(p->d,string ? spelling(p,i) : svrf_source(p->d,span)));
    return n;
}

static V *scale_field(Parser *p) {
    /* Negative scalars are grouped by the geometry option printer. */
    int grouped=field_take(p,"(");
    size_t i=nonl(p,p->i),j=at(p,i,"-") || at(p,i,"+") ? nonl(p,i+1) : i;
    V *value;
    if (j<p->limit && p->t[j].tag==T_NUM && !boundary(p,j)) {
        p->i=j+1;
        value=node(p->d,N_NumberLiteral,range(p,i,p->i));
        Str digits=raw(p,j);
        field(value,"value",numv(p->d,at(p,i,"-") ? join(p->d,lit("-"),digits) : digits));
    } else if (!grouped && i<p->limit && p->t[i].tag==T_ID && !boundary(p,i)) {
        p->i=i;
        Str id=name(p,0);
        value=node(p->d,N_LayerRef,range(p,i,p->i));
        field(value,"name",strv(p->d,id));
    } else {
        bad(p,i,lit("Expected a netlist scale or naming choice"));
        return NULL;
    }
    if (grouped && !field_take(p,")")) bad(p,nonl(p,p->i),lit("Expected ')' after the netlist scale"));
    return value;
}

static int option(Parser *p,V *args,int first,int last) {
    size_t i=nonl(p,p->i);
    int k=key(p,i,keys);
    if (k<first || k>last) return 0;
    const char *word=keys[k-1];
    p->i=i+1;
    V *fields=list(p->d);
    size_t j=nonl(p,p->i);
    if (k<=K_SPECTRE && !key(p,j,keys)) add(p->d,fields,scale_field(p));
    else if (k==K_SEPARATOR) add(p->d,fields,literal_name(p,"Expected a separator name"));
    else if (k==K_LOCATION && key(p,j,keys)==K_DBU) {
        p->i=j+1;
        word="LOCATION DBU";
    }
    add(p->d,args,measure_option(p,word,fields,i));
    return 1;
}

void parse_pex_netlist_comments(Parser *p,V *n,int kind,const char *command) {
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    V *args=get(n,"arguments");
    if (kind==HEADER_COMMENT) comment(p,args);
    else {
        add(p->d,args,literal_name(p,"Expected a netlist filename"));
        if (!option(p,args,K_CALIBREVIEW,K_SPECTRE))
            bad(p,nonl(p,p->i),lit("Expected a simple netlist format"));
        if (!option(p,args,K_LAYOUTNAMES,K_SOURCENAMES))
            bad(p,nonl(p,p->i),lit("Expected LAYOUTNAMES or SOURCENAMES"));
        option(p,args,K_SEPARATOR,K_SEPARATOR);
        option(p,args,K_LOCATION,K_LOCATION);
        option(p,args,K_RCNAMED,K_RCNAMED);
    }
    size_t i=nonl(p,p->i);
    if (!statement_boundary(p,i,kind))
        bad_field(p,i,join(p->d,lit("Unexpected field after "),lit(command)),kind);
    p->window=outer;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static void check_string(Doc *d,const V *value) {
    if (is_node(value,N_StringLiteral) && !svrf_text(svrf_field(value,"value")).size)
        invalid(d,value,"Expected a nonempty string");
}

static void check_scale(Doc *d,V *scale,ScalarLookup lookup,void *ctx) {
    double x;
    if (checked_scalar(d,scale,&x,lookup,ctx) && x<=0)
        invalid(d,scale,"Expected a positive netlist scale");
}

void validate_pex_netlist_comments_scalars(Doc *d,V *n,ScalarLookup lookup,void *ctx) {
    if (pex_netlist_comments_head(n)!=SIMPLE_OUTPUT) return;
    const V *fmt=svrf_at(svrf_field(n,"arguments"),1);
    V *scale=(V *)svrf_at(svrf_field(fmt,"arguments"),0);
    if (is_node(scale,N_LayerRef)) check_scale(d,scale,lookup,ctx);
}

void validate_pex_netlist_comments(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (is_node(arg,N_GeometryOption)) {
            const V *fields=svrf_field(arg,"arguments");
            for (size_t j=0;j<svrf_count(fields);j++) check_string(d,svrf_at(fields,j));
        } else check_string(d,arg);
    }
    if (kind==HEADER_COMMENT) return;
    const V *fmt=svrf_at(args,1);
    Str format=svrf_text(svrf_field(fmt,"kind"));
    V *scale=(V *)svrf_at(svrf_field(fmt,"arguments"),0);
    if (is_node(scale,N_NumberLiteral)) check_scale(d,scale,NULL,NULL);
    for (size_t i=3;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        Str label=svrf_text(svrf_field(opt,"kind"));
        if (equals(label,"LOCATION DBU") && !equals(format,"DSPF"))
            invalid(d,opt,"LOCATION DBU requires DSPF");
        if (equals(label,"RCNAMED") && !equals(format,"HSPICE"))
            invalid(d,opt,"RCNAMED requires HSPICE");
    }
}

typedef struct { PPIndex *guards; PPPath *seen; } CommentPolicy;

static void check_comment(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || pex_netlist_comments_head(n)!=HEADER_COMMENT) return;
    CommentPolicy *policy=ctx;
    int level=pp_coverage(policy->guards,policy->seen,region);
    if (level) result_config_note(d,n,"semantic.pex_netlist.duplicate_comment",
                                  "PEX NETLIST COMMENT may appear only once",level==2);
    pp_remember(policy->guards,&policy->seen,region);
}

void check_pex_netlist_comments(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    CommentPolicy policy={guards,NULL};
    pp_visit_configuration(d,statements,guards,root,check_comment,&policy);
}
