#include "internal.h"
#include <ctype.h>

typedef enum { RB_FLAG, RB_NODAL, RB_MAXIMUM, RB_LITERAL, RB_ANNOTATION, RB_AFFIX, RB_OPTIONAL } RdbShape;
typedef struct { const char *key,*modes; RdbShape shape; const char *tail; unsigned slot; } RdbOption;
static const RdbOption options[]={
#include "rdb_options.inc"
};

static const RdbOption *option(const Parser *p,size_t i) {
    if (i<p->limit && p->t[i].tag==T_ID) for (size_t n=0;n<sizeof(options)/sizeof(*options);n++)
        if (at(p,i,options[n].key)) return field_definition(p,i) ? NULL : options+n;
    return NULL;
}
int rdb_null_option(Str key) {
    for (size_t i=0;i<sizeof(options)/sizeof(*options);i++)
        if (equals(key,options[i].key)) return strchr(options[i].modes,'N')!=NULL;
    return 0;
}
static V *atom(Parser *p,Kind k,const char *key,V *v,size_t i) {
    V *n=node(p->d,k,range(p,i,p->i)); field(n,key,v); return n;
}
static void require(Parser *p,const char *word) {
    if (!field_take(p,word)) field_fail(p,join(p->d,join(p->d,lit("Expected "),lit(word)),lit(" in DFM RDB")),SIZE_MAX);
}
static V *layer_field(Parser *p,int required) {
    Parser v;
    size_t i=field_peek(p,&v);
    int grouped=at(&v,i,"(");
    if ((!grouped && !part(&v,i)) || field_definition(&v,i) || option(&v,i) || at(&v,i,"NULL") || at(&v,i,"CSG") ||
        (i<v.limit && v.t[i].tag==T_ID && field_starts_statement(&v,i)) ||
        (i!=p->i && !required && (starts_line(&v,i)||op_start(&v,i)||infix_line(&v,i)))) {
        if (required) field_fail(p,lit("Expected an input layer in DFM RDB"),SIZE_MAX);
        return NULL;
    }
    claim_token(p,&v,grouped ? i : name_end(&v,i)-1); p->i=i;
    if (grouped) return expr(p,50,LAYER);
    if (p->t[i].tag==T_STR) {
        p->i++; return atom(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    }
    Str id=name(p,0);
    return atom(p,N_LayerRef,"name",strv(p->d,id),i);
}
static V *text_field(Parser *p,int optional) {
    Parser v; size_t i=field_peek(p,&v);
    V *s=option(&v,i) && compact_field_end(&v,i,1)==i+1 ? NULL : field_literal(p,NULL,1);
    if (!s) {
        if (!optional) field_fail(p,lit("Expected a literal field in DFM RDB"),SIZE_MAX);
        return NULL;
    }
    return atom(p,N_StringLiteral,"value",strv(p->d,svrf_text(s)),i);
}
static V *destination(Parser *p,int binary) {
    Doc *d=p->d; Parser v;
    size_t i=field_peek(p,&v);
    const char *kind=binary ? "DEFAULT" : "NULL";
    V *value=NULL;
    int bare=i<v.limit && v.t[i].tag==T_ID && compact_field_end(&v,i,1)==i+1;
    if (!bare || !field_take(p,kind)) {
        V *s=bare && option(&v,i) ? NULL : field_literal(p,NULL,1);
        if (!s && !binary) {
            Pos pos=p->t[p->i-1].b;
            V *out=node(d,N_RdbDestination,(Span){pos,pos});
            field(out,"kind",strv(d,lit("INHERITED"))); return out;
        }
        Str text=svrf_text(s);
        if (!text.size) field_fail(p,lit("Expected an output filename in DFM RDB"),i);
        kind="FILE"; value=strv(d,text);
        if (binary && v.t[i].tag==T_STR) {
            size_t a=0,b;
            while (a<text.size && isspace((unsigned char)text.data[a])) a++;
            for (b=a;b<text.size && !isspace((unsigned char)text.data[b]);b++) {}
            if (b-a==4 && equals(upper(d,sub(text,a,b)),"PIPE")) {
                while (b<text.size && isspace((unsigned char)text.data[b])) b++;
                if (b==text.size) field_fail(p,lit("Expected a command in a quoted PIPE destination"),i);
                kind="PIPE";
            }
        }
    }
    V *n=atom(p,N_RdbDestination,"kind",strv(d,lit(kind)),i); field(n,"value",value); return n;
}
static V *annotation(Parser *p) {
    Doc *d=p->d; Parser v; size_t a=field_peek(p,&v);
    require(p,"[");
    size_t i=field_peek(p,&v);
    if (!part(&v,i)) field_fail(p,lit("Expected an annotation name in DFM RDB"),SIZE_MAX);
    size_t eq=nonl(&v,i+1),val=at(&v,eq,"=") ? nonl(&v,eq+1) : eq;
    if (field_definition(&v,i) && (val>=v.limit || v.t[val].tag!=T_STR))
        field_fail(p,lit("Expected a quoted annotation value in DFM RDB"),val);
    claim_token(p,&v,i); p->i=i+1;
    V *id=atom(p,N_StringLiteral,"value",strv(d,v.t[i].tag==T_STR ? spelling(&v,i) : raw(&v,i)),i);
    require(p,"=");
    V *sep=atom(p,N_OperationClause,"text",strv(d,lit("=")),eq);
    val=field_peek(p,&v);
    if (val>=v.limit || v.t[val].tag!=T_STR) field_fail(p,lit("Expected a quoted annotation value in DFM RDB"),SIZE_MAX);
    claim_token(p,&v,val); p->i=val+1;
    V *value=atom(p,N_StringLiteral,"value",strv(d,spelling(p,val)),val);
    require(p,"]");
    V *n=node(d,N_BracketExpr,range(p,a,p->i)),*items=array_field(d,n,"items");
    add(d,items,id); add(d,items,sep); add(d,items,value); return n;
}
static V *clause(Parser *p,const RdbOption *o,char mode) {
    Doc *d=p->d; Parser v; size_t a=p->i++;
    V *n=node(d,N_DfmClause,range(p,a,p->i)),*keys=array_field(d,n,"keywords"),*args=array_field(d,n,"arguments");
    add(d,keys,strv(d,lit(o->key)));
    if (*o->tail) { require(p,o->tail); add(d,keys,strv(d,lit(o->tail))); }
    size_t i=field_peek(p,&v);
    if (o->shape==RB_NODAL) {
        if ((at(&v,i,"ALL") && !at(&v,nonl(&v,i+1),"CELLS") && field_take(p,"ALL")) || field_take(p,"OTHER"))
            add(d,keys,strv(d,spelling(p,p->i-1)));
    } else if (o->shape==RB_MAXIMUM) {
        if (field_take(p,"ALL") || (mode=='F' && field_take(p,"NULL"))) add(d,keys,strv(d,spelling(p,p->i-1)));
        else {
            if (!can_expr(&v,i) || v.t[i].tag==T_STR || field_definition(&v,i) || option(&v,i) || at(&v,i,"NULL") ||
                (i!=p->i && field_starts_statement(&v,i))) field_fail(p,lit("Expected a maximum count in DFM RDB"),SIZE_MAX);
            claim_token(p,&v,i); p->i=i; add(d,args,expr(p,35,SCALAR));
        }
    } else if (o->shape==RB_ANNOTATION) add(d,args,annotation(p));
    else if (o->shape==RB_LITERAL || o->shape==RB_AFFIX || o->shape==RB_OPTIONAL) {
        V *s=text_field(p,o->shape==RB_OPTIONAL);
        if (s) add(d,args,s);
        i=field_peek(p,&v);
        if (o->shape==RB_AFFIX && field_take(p,"FILLONLY"))
            add(d,args,atom(p,N_OperationClause,"text",strv(d,lit("FILLONLY")),i));
    }
    ((Node *)n)->span=range(p,a,p->i); return n;
}
static V *mapping(Parser *p,V *layer,size_t start) {
    Doc *d=p->d; Parser v;
    V *n=atom(p,N_RdbLayerMapping,"layer",layer,start);
    for (int j=0;j<2;j++) {
        size_t i=field_peek(p,&v);
        int sign=(at(&v,i,"-")||at(&v,i,"+")) && i+1<v.limit && v.t[i+1].tag==T_NUM;
        if (i>=v.limit || (v.t[i].tag!=T_NUM && !sign) || field_definition(&v,i)) break;
        size_t end=i+(size_t)sign;
        claim_token(p,&v,end); p->i=end+1;
        Str value=raw(p,end);
        if (sign && at(&v,i,"-")) value=join(d,lit("-"),value);
        field(n,j ? "datatype" : "number",atom(p,N_NumberLiteral,"value",numv(d,value),i));
    }
    ((Node *)n)->span=range(p,start,p->i); return n;
}
V *rdb_row(Parser *p,size_t start) {
    V *layer=layer_field(p,1);
    return mapping(p,layer,start);
}
int rdb_choice_at(const Parser *p,size_t start) {
    size_t i=start;
    for (int j=0;j<2;j++) {
        i=nonl(p,line_end(p,i));
        if (!at(p,i,"DFM") || !at(p,i=nonl(p,i+1),"RDB")) return 0;
        i=nonl(p,i+1);
        if (!at(p,i,"GDS") && !at(p,i,"OASIS")) return 0;
        i=nonl(p,i+1);
        if (!part(p,i) && !at(p,i,"$") && !at(p,i,"/") && !at(p,i,".") &&
            !at(p,i,"~") && !at(p,i,"\\") && !at(p,i,"%")) return 0;
        i=nonl(p,p->t[i].tag==T_STR ? i+1 : compact_field_end(p,i,1));
        if (!at(p,i,j ? "#ENDIF" : "#ELSE")) return 0;
    }
    return 1;
}
V *rdb_header(Parser *p,size_t start) {
    Doc *d=p->d;
    require(p,"DFM"); require(p,"RDB");
    if (!field_take(p,"GDS") && !field_take(p,"OASIS")) field_fail(p,lit("Expected a binary layout format"),SIZE_MAX);
    Str format=spelling(p,p->i-1);
    V *dest=destination(p,1),*header=atom(p,N_RdbLayoutHeader,"format",strv(d,format),start);
    field(header,"destination",dest); return header;
}
static size_t conditional_rows_end(const Parser *v,size_t i,int required) {
    size_t depth=0; int found=0,mapped=0;
    while (i<v->limit) {
        if (v->t[i].tag==T_PP) {
            if (condition_open(v,i)) depth++;
            else if (at(v,i,"#ENDIF")) {
                if (!--depth) return found && (mapped || required) ? line_end(v,i) : 0;
            } else if (!at(v,i,"#ELSE")) return 0;
            i=nonl(v,line_end(v,i)); continue;
        }
        if ((v->t[i].tag!=T_ID && v->t[i].tag!=T_STR) || field_definition(v,i) || option(v,i) || field_starts_statement(v,i)) return 0;
        i=name_end(v,i); int n=0;
        while (n<2 && i<v->limit && v->t[i].tag==T_NUM) { i++; n++; }
        if (i>=v->limit || v->t[i].tag!=T_NL) return 0;
        found=1; mapped|=n!=0; i=nonl(v,i);
    }
    return 0;
}
static V *tail(Parser *p,size_t start,Str op,char mode,V *layers,V *dest) {
    Doc *d=p->d; Parser v; unsigned seen=0;
    int binary=mode=='B';
    V *n=node(d,N_DRCOp,range(p,start,p->i)),*ms=array_field(d,n,"modifiers");
    array_field(d,n,"constraints"); field(n,"operands",layers); add(d,ms,dest);
    for (;;) {
        size_t i=field_peek(p,&v);
        if (binary && svrf_count(ms)==1 && condition_open(&v,i)) {
            size_t end=conditional_rows_end(&v,i,!svrf_count(layers));
            if (end) {
                claim_token(p,&v,end-1); p->i=i;
                V *rows=preprocessor(p,RDB_ROWS); ((Node *)rows)->span=range(p,i,p->i);
                add(d,layers,rows); continue;
            }
        }
        const RdbOption *opt=option(&v,i);
        if (at(&v,i,"CSG") && !field_definition(&v,i)) field_fail(p,lit("CSG must immediately follow a filename in DFM RDB"),SIZE_MAX);
        if (opt) {
            if (!strchr(opt->modes,mode)) field_fail(p,join(d,join(d,lit("Unexpected "),lit(opt->key)),lit(" in this DFM RDB form")),SIZE_MAX);
            if (seen&opt->slot) field_fail(p,lit("Conflicting or duplicate DFM RDB option"),SIZE_MAX);
            seen|=opt->slot; claim_token(p,&v,i); p->i=i; add(d,ms,clause(p,opt,mode));
        } else if (svrf_count(ms)==1) {
            V *layer=layer_field(p,binary && !svrf_count(layers));
            if (!layer) break;
            add(d,layers,binary ? mapping(p,layer,i) : layer);
        } else break;
    }
    if (binary && !svrf_count(layers)) field_fail(p,lit("Expected an input layer in DFM RDB"),SIZE_MAX);
    field(n,"op",strv(d,op)); ((Node *)n)->span=range(p,start,p->i); return n;
}
V *rdb_choice(Parser *p,size_t start) {
    V *selector=preprocessor(p,RDB_HEADER); ((Node *)selector)->span=range(p,start,p->i);
    V *choice=atom(p,N_RdbLayoutChoice,"selector",selector,start);
    return tail(p,start,lit("DFM RDB"),'B',list(p->d),choice);
}
V *rdb_parse(Parser *p,size_t start) {
    Doc *d=p->d;
    if (field_take(p,"ASCII")) return rdb_ascii(p,start);
    if (field_take(p,"DEF")) return rdb_def(p,start);
    int binary=field_take(p,"GDS") || field_take(p,"OASIS");
    Str op=lit("DFM RDB");
    V *layers=list(d);
    if (binary) op=join(d,lit("DFM RDB "),spelling(p,p->i-1));
    else add(d,layers,layer_field(p,1));
    V *dest=destination(p,binary);
    char mode=binary ? 'B' : equals(svrf_text(get(dest,"kind")),"NULL") ? 'N' : 'F';
    if (mode=='F' && field_take(p,"CSG")) { mode='C'; op=lit("DFM RDB CSG"); }
    return tail(p,start,op,mode,layers,dest);
}

static V *ascii_spec(Parser *p) {
    Doc *d=p->d; Parser v;
    size_t start=field_peek(p,&v),i;
    V *n=node(d,N_RdbAsciiSpec,range(p,start,start)),*priority=array_field(d,n,"priority");
    V *layers=array_field(d,n,"layers");
    if (field_take(p,"PRIORITY")) {
        const char *first,*second;
        if (field_take(p,"CELLS")) { first="CELLS"; second="LAYERS"; }
        else if (field_take(p,"LAYERS")) { first="LAYERS"; second="CELLS"; }
        else { field_fail(p,lit("Expected CELLS LAYERS or LAYERS CELLS in PRIORITY"),SIZE_MAX); return NULL; }
        require(p,second); add(d,priority,strv(d,lit(first))); add(d,priority,strv(d,lit(second)));
    }
    field(n,"dbu",boolv(field_take(p,"DBU"))); require(p,"FORMAT");
    int file=field_take(p,"FILE");
    i=field_peek(p,&v);
    Str text=i<v.limit ? raw(&v,i) : (Str){0};
    if (file) {
        if (i>=v.limit || v.t[i].tag!=T_STR || text.size<2 || text.data[0]!=text.data[text.size-1] || !spelling(&v,i).size)
            field_fail(p,lit("Expected a quoted ASCII format filename"),i);
        text=spelling(&v,i);
    } else if (i>=v.limit || v.t[i].tag!=T_FORMAT_TEXT || !ascii_opening_line(text))
        field_fail(p,lit("Expected an inline format with [ at the end of its line"),i);
    claim_token(p,&v,i); p->i=i+1;
    V *tmpl=atom(p,N_RdbAsciiTemplate,"kind",strv(d,lit(file ? "FILE" : "INLINE")),i);
    field(tmpl,"value",strv(d,text)); field(n,"template",tmpl);
    for (;;) {
        i=field_peek(p,&v);
        if (at(&v,i,";")) {
            if (!strchr(" \t\f\r\n",d->src[v.t[i].a.byte-1]))
                field_fail(p,lit("Expected whitespace before ASCII output semicolon"),i);
            claim_token(p,&v,i); p->i=i+1; break;
        }
        if (at(&v,i,"END")||at(&v,i,"FORMAT")||at(&v,i,"DBU")||at(&v,i,"PRIORITY"))
            field_fail(p,lit("Expected a semicolon after an ASCII output specification"),i);
        add(d,layers,layer_field(p,1));
    }
    ((Node *)n)->span=range(p,start,p->i); return n;
}
V *rdb_ascii(Parser *p,size_t start) {
    Doc *d=p->d; Parser v; unsigned seen=0;
    size_t previous=p->ascii_start,limit=p->limit;
    p->ascii_start=p->i;
    /* OUTPUT is a required field here, even when the generic statement window stops before it. */
    if (p->limit==p->window.end && p->window.ceiling>p->limit) p->limit=p->window.ceiling;
    V *n=node(d,N_DRCOp,range(p,start,p->i)),*ms=array_field(d,n,"modifiers"),*specs=array_field(d,n,"operands");
    field(n,"op",strv(d,lit("DFM RDB ASCII"))); array_field(d,n,"constraints");
    require(p,"OUTPUT"); require(p,"FILE");
    size_t i=field_peek(p,&v);
    V *file=field_literal(p,"FORMAT",1); Str text=svrf_text(file);
    if (!text.size || (v.t[i].tag==T_ID && p->i==i+1 && (at(&v,i,"HIGHPREC")||at(&v,i,"TOP"))))
        field_fail(p,lit("Expected an ASCII output filename"),i);
    V *dest=atom(p,N_RdbDestination,"kind",strv(d,lit("FILE")),i); field(dest,"value",strv(d,text)); add(d,ms,dest);
    for (;;) {
        i=field_peek(p,&v);
        unsigned flag=field_take(p,"HIGHPREC") ? 1u : field_take(p,"TOP") ? 2u : 0u;
        if (!flag) break;
        if (seen&flag) field_fail(p,lit("Duplicate ASCII output option"),i);
        seen|=flag;
        V *m=node(d,N_DfmClause,range(p,i,p->i)); array_field(d,m,"arguments");
        add(d,array_field(d,m,"keywords"),strv(d,spelling(p,i))); add(d,ms,m);
    }
    require(p,"FORMAT"); require(p,"SPECS");
    while (!field_take(p,"END")) add(d,specs,ascii_spec(p));
    if (!svrf_count(specs)) field_fail(p,lit("Expected an ASCII output specification"),p->i-1);
    require(p,"FORMAT"); require(p,"SPECS");
    p->ascii_start=previous; p->limit=p->i>limit ? p->i : limit;
    ((Node *)n)->span=range(p,start,p->i); return n;
}
size_t rdb_ascii_recovery_end(const Parser *p,size_t i) {
    for (;i<p->limit;i++) {
        size_t k;
        if (at(p,i,"END") && at(p,k=nonl(p,i+1),"FORMAT") && at(p,k=nonl(p,k+1),"SPECS"))
            return nonl(p,k+1);
        if (at(p,i,"$")) { i=compact_field_end(p,i,1)-1; continue; }
        if (p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}") || field_definition(p,i) ||
            (i && p->t[i].tag==T_ID && p->t[i-1].tag==T_NL && op_start(p,i))) break;
    }
    return i;
}
