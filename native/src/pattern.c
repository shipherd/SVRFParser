#include "internal.h"

typedef enum { PM_NONE, PM_MARKER_NAME, PM_OPTIONAL_LAYER, PM_MARKER_LAYER, PM_MAP_NAME,
               PM_LAYERS, PM_PROPERTIES, PM_TRAITS, PM_STRINGS, PM_SCALE } PatternShape;
#include "pattern_options.inc"

int pattern_option_at(const Parser *p,size_t i) {
    if (i<p->limit && p->t[i].tag==T_ID) for (size_t j=0;j<sizeof(options)/sizeof(*options);j++)
        if (at(p,i,options[j].key)) return field_definition(p,i) ? PM_NONE : options[j].shape;
    return PM_NONE;
}
int pattern_macro_option(const Parser *p,size_t i) {
    PatternShape shape=(PatternShape)pattern_option_at(p,i);
    if (!shape) return 0;
    size_t j=nonl(p,i+1);
    if (shape==PM_LAYERS || shape==PM_TRAITS || shape==PM_STRINGS || shape==PM_PROPERTIES)
        return at(p,j,"[") || (shape==PM_PROPERTIES && (at(p,j,"ALL")||at(p,j,"NONE")));
    if (shape==PM_MARKER_NAME) return j<p->limit && p->t[j].tag==T_STR;
    if (shape==PM_MARKER_LAYER) return at(p,j,"(");
    if (has(p,j,F_INFIX_BP) && !at(p,j,"BY")) return 0;
    return shape==PM_OPTIONAL_LAYER || (can_expr(p,j) && !field_definition(p,j));
}
int pattern_marker_parens(Str key) {
    for (size_t j=0;j<sizeof(options)/sizeof(*options);j++)
        if ((options[j].shape==PM_OPTIONAL_LAYER || options[j].shape==PM_MARKER_LAYER) && equals(key,options[j].key)) return 1;
    return 0;
}
static void fail(Parser *p,Str message) { field_fail(p,message,SIZE_MAX); }
static void require(Parser *p,const char *word) {
    if (!field_take(p,word)) fail(p,join(p->d,join(p->d,lit("Expected "),lit(word)),lit(" in pattern match")));
}
static V *atom(Parser *p,Kind kind,const char *field_name,V *value,size_t i) {
    V *n=node(p->d,kind,range(p,i,p->i)); field(n,field_name,value); return n;
}
static V *pattern_name(Parser *p,int quoted) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (i>=view.limit || field_definition(&view,i) || (view.t[i].tag!=T_STR && (quoted || view.t[i].tag!=T_NUM)))
        fail(p,lit(quoted ? "Expected a quoted name" : "Expected a quoted or numeric pattern layer"));
    claim_token(p,&view,i); p->i=i+1;
    return atom(p,N_StringLiteral,"value",strv(p->d,p->t[i].tag==T_STR ? spelling(p,i) : raw(p,i)),i);
}
static V *map_name(Parser *p) {
    Parser view;
    size_t i=field_peek(p,&view);
    if (i>=view.limit || (view.t[i].tag!=T_ID && view.t[i].tag!=T_STR) || field_definition(&view,i))
        fail(p,lit("Expected a pattern layer map name"));
    claim_token(p,&view,i); p->i=i;
    Str id=name(p,0);
    return atom(p,N_StringLiteral,"value",strv(p->d,id),i);
}
static V *clause(Parser *p,size_t i,Str key) {
    V *v=node(p->d,N_DfmClause,range(p,i,p->i));
    add(p->d,array_field(p->d,v,"keywords"),strv(p->d,key));
    array_field(p->d,v,"arguments"); return v;
}
V *pattern_map(Parser *p,size_t start,size_t head_end) {
    Doc *d=p->d;
    Parser view;
    p->i=head_end;
    V *n=node(d,N_DfmSpec,range(p,start,p->i)),*name_node=map_name(p);
    field(n,"kind",strv(d,lit("PATTERN MATCH"))); field(n,"variant",strv(d,lit("LAYER_MAP")));
    field(n,"name",get(name_node,"value")); array_field(d,n,"arguments");
    size_t a=field_peek(p,&view);
    require(p,"MAP");
    V *map=clause(p,a,lit("MAP"));
    size_t bracket=field_peek(p,&view);
    require(p,"[");
    V *group=node(d,N_BracketExpr,range(p,bracket,p->i)),*items=array_field(d,group,"items");
    while (!field_take(p,"]")) {
        size_t row=field_peek(p,&view);
        V *pattern=pattern_name(p,0),*layout=NULL;
        if (field_take(p,"(")) {
            size_t i=field_peek(p,&view);
            if (!part(&view,i) || field_definition(&view,i)) fail(p,lit("Expected a layout layer in pattern map"));
            claim_token(p,&view,i); p->i=i;
            if (p->t[i].tag==T_ID) {
                Str id=name(p,0); layout=atom(p,N_LayerRef,"name",strv(d,id),i);
            } else {
                p->i++;
                layout=p->t[i].tag==T_NUM ? atom(p,N_NumberLiteral,"value",numv(d,raw(p,i)),i)
                                          : atom(p,N_StringLiteral,"value",strv(d,spelling(p,i)),i);
            }
            require(p,")");
        }
        V *entry=node(d,N_PatternMapEntry,range(p,row,p->i));
        field(entry,"pattern",pattern); field(entry,"layout",layout); add(d,items,entry);
    }
    if (!svrf_count(items)) field_fail(p,lit("Pattern layer map requires at least one entry"),p->i-1);
    ((Node *)group)->span=range(p,bracket,p->i); ((Node *)map)->span=range(p,a,p->i);
    add(d,get(map,"arguments"),group); add(d,array_field(d,n,"body"),map);
    ((Node *)n)->span=range(p,start,p->i); return n;
}
V *pattern_clause(Parser *p) {
    Doc *d=p->d;
    Parser view;
    size_t a=p->i;
    PatternShape shape=(PatternShape)pattern_option_at(p,a);
    p->i++;
    V *v=clause(p,a,shape==PM_SCALE ? lit("MAGNIFICATION") : spelling(p,a)),*args=get(v,"arguments");
    if (shape==PM_MARKER_NAME) add(d,args,pattern_name(p,1));
    else if (shape==PM_MARKER_LAYER || shape==PM_OPTIONAL_LAYER) {
        size_t j=field_peek(p,&view),k=nonl(&view,j+1);
        int grouped=at(&view,j,"(");
        if (grouped && shape==PM_OPTIONAL_LAYER && j!=p->i)
            grouped=k<view.limit && (view.t[k].tag==T_STR || view.t[k].tag==T_NUM) && at(&view,nonl(&view,k+1),")");
        if (grouped) { claim_token(p,&view,j); p->i=j+1; add(d,args,pattern_name(p,0)); require(p,")"); }
        else if (shape==PM_MARKER_LAYER) fail(p,lit("Expected ( in pattern match"));
    } else if (shape==PM_MAP_NAME) add(d,args,map_name(p));
    else if (shape==PM_SCALE) {
        size_t j=field_peek(p,&view);
        if (!can_expr(&view,j) || view.t[j].tag==T_STR || field_definition(&view,j) || pattern_option_at(&view,j) ||
            (j!=p->i && starts_line(&view,j))) fail(p,lit("Expected a magnification value"));
        claim_token(p,&view,j); p->i=j; add(d,args,expr(p,35,SCALAR));
    } else if (shape==PM_PROPERTIES && (field_take(p,"ALL") || field_take(p,"NONE")))
        add(d,get(v,"keywords"),strv(d,spelling(p,p->i-1)));
    else {
        size_t j=field_peek(p,&view);
        require(p,"[");
        V *group=node(d,N_BracketExpr,range(p,j,p->i)),*items=array_field(d,group,"items");
        while (!field_take(p,"]")) {
            if (shape==PM_TRAITS) {
                size_t k=field_peek(p,&view),n=0;
                while (n<sizeof(traits)/sizeof(*traits) && !at(&view,k,traits[n])) n++;
                if (n==sizeof(traits)/sizeof(*traits) || field_definition(&view,k)) fail(p,lit("Expected a pattern match trait"));
                claim_token(p,&view,k); p->i=k+1;
                add(d,items,atom(p,N_OperationClause,"text",strv(d,spelling(p,k)),k));
            } else add(d,items,pattern_name(p,shape!=PM_LAYERS));
        }
        if (!svrf_count(items)) field_fail(p,lit("Pattern option list cannot be empty"),p->i-1);
        ((Node *)group)->span=range(p,j,p->i); add(d,args,group);
    }
    ((Node *)v)->span=range(p,a,p->i); return v;
}
V *pattern_match(Parser *p,size_t start) {
    Doc *d=p->d;
    Parser view;
    unsigned seen=0;
    require(p,"UNMERGED");
    size_t i=field_peek(p,&view);
    int macro=at(&view,i,"CMACRO")||at(&view,i,"FMACRO");
    if (!can_expr(&view,i) || field_definition(&view,i) || pattern_option_at(&view,i) ||
        (!macro && i!=p->i && starts_line(&view,i))) fail(p,lit("Expected a pattern library layer"));
    claim_token(p,&view,i); p->i=i;
    V *layer=macro ? macro_invocation_until(p,1,pattern_option_at) : expr(p,50,LAYER);
    V *op=node(d,N_DRCOp,range(p,start,p->i)),*ms=array_field(d,op,"modifiers");
    field(op,"op",strv(d,lit("DFM PATTERN MATCH"))); array_field(d,op,"constraints");
    add(d,array_field(d,op,"operands"),layer);
    for (;;) {
        size_t j=field_peek(p,&view);
        int shape=pattern_option_at(&view,j);
        if (!shape) break;
        unsigned bit=1u<<(shape==PM_OPTIONAL_LAYER || shape==PM_MARKER_LAYER ? PM_MARKER_NAME : shape);
        if (seen&bit) fail(p,lit("Duplicate pattern match option"));
        seen|=bit; claim_token(p,&view,j); p->i=j;
        add(d,ms,pattern_clause(p));
    }
    if (!macro && !(seen&(1u<<PM_MARKER_NAME))) fail(p,lit("Expected a pattern output marker"));
    ((Node *)op)->span=range(p,start,p->i); return op;
}
void pattern_report_args(Parser *p,V *directive,size_t head_end) {
    Doc *d=p->d;
    Parser view;
    V *args=get(directive,"arguments");
    p->i=head_end;
    size_t i=field_peek(p,&view);
    if (field_take(p,"FIXED_PROP_VALUES")) field_fail(p,lit("Expected a count layer before FIXED_PROP_VALUES"),i);
    if (!part(&view,i) || field_definition(&view,i) || (view.t[i].tag==T_ID && i!=head_end && field_starts_statement(&view,i))) return;
    claim_token(p,&view,name_end(&view,i)-1); p->i=i;
    Str id=name(p,0);
    add(d,args,p->t[i].tag==T_STR ? quotedv(d,id) : strv(d,id));
    V *filename=field_literal(p,"FIXED_PROP_VALUES",1);
    if (!filename) {
        size_t j=field_peek(p,&view);
        if (field_take(p,"FIXED_PROP_VALUES")) field_fail(p,lit("Expected a filename before FIXED_PROP_VALUES"),j);
        return;
    }
    add(d,args,filename);
    if (field_take(p,"FIXED_PROP_VALUES")) {
        add(d,args,strv(d,lit("FIXED_PROP_VALUES")));
        size_t j=field_peek(p,&view);
        if (field_take(p,"FIXED_PROP_VALUES")) field_fail(p,lit("Duplicate pattern report option"),j);
    }
}
V *pattern_import(Parser *p,size_t start) {
    Doc *d=p->d;
    Parser view;
    size_t a=field_peek(p,&view);
    if (!field_take(p,"PMDB") && !field_take(p,"EMBEDDED")) fail(p,lit("Expected PMDB or EMBEDDED in pattern import"));
    V *source=clause(p,a,spelling(p,a));
    size_t i=field_peek(p,&view);
    V *value=field_literal(p,"INVALID_PATTERNS",at(p,a,"PMDB"));
    if (!svrf_text(value).size) field_fail(p,lit("Expected a pattern library source"),i);
    add(d,get(source,"arguments"),atom(p,N_StringLiteral,"value",strv(d,svrf_text(value)),i));
    ((Node *)source)->span=range(p,a,p->i);
    V *op=node(d,N_DRCOp,range(p,start,p->i)),*ms=array_field(d,op,"modifiers");
    field(op,"op",strv(d,lit("DFM PATTERN IMPORT"))); array_field(d,op,"operands"); array_field(d,op,"constraints");
    add(d,ms,source);
    size_t j=field_peek(p,&view);
    if (field_take(p,"INVALID_PATTERNS")) {
        if (!field_take(p,"ERROR") && !field_take(p,"WARNING")) fail(p,lit("Expected ERROR or WARNING in pattern import"));
        V *policy=clause(p,j,lit("INVALID_PATTERNS"));
        add(d,get(policy,"keywords"),strv(d,spelling(p,p->i-1))); add(d,ms,policy);
        size_t k=field_peek(p,&view);
        if (at(&view,k,"INVALID_PATTERNS") && !field_definition(&view,k)) fail(p,lit("Duplicate pattern import option"));
    }
    ((Node *)op)->span=range(p,start,p->i); return op;
}
