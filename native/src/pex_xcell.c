#include "directive_scalars.h"
#include "typed_directives.h"
#include <string.h>

enum {
    K_LIST=1, K_CONTEXT, K_PCDEF, K_PRIMITIVE, K_IDEAL, K_NOBLOCK, K_FILL, K_MARKER,
    K_INTRINSIC, K_CONLY, K_DEVICELAYER, K_GDS, K_MAP, K_BUSDELIM, K_DX, K_DY
};
static const char *const keys[]={
    "LIST","CONTEXT","PCDEF","PRIMITIVE","IDEAL","NOBLOCK","FILL","MARKER",
    "INTRINSIC","CONLY","DEVICELAYER","GDS","MAP","BUSDELIM","DX","DY",NULL
};

int pex_xcell_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if (count<2 || !equals(svrf_text(svrf_at(words,0)),"PEX") ||
        !equals(svrf_text(svrf_at(words,1)),"XCELL")) return 0;
    if (count==2) return 1;
    return count==3 && equals(svrf_text(svrf_at(words,2)),"PRECEDENCE") ? 2 : 0;
}

static size_t local_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i) {
    /* A rejected bracket field or dangling qualifier still belongs to XCELL. */
    if (at(p,i,"[")) return 0;
    if (part(p,i) && (at(p,i+1,":") || at(p,i+1,"::"))) {
        size_t end=local_end(p,i);
        if (at(p,end,":") || at(p,end,"::")) return 0;
    }
    if (scalar_boundary(p,i,1)) return 1;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || at(p,op+1,":") || at(p,op+1,"::") ||
        field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,op,"SIZE")) {
        static const char *const by[]={"BY",NULL};
        return measure_key(p,arg,by);
    }
    if ((at(p,op,"ANGLE") || at(p,op,"AND")) && has(p,arg,F_COMPARISON_SYMBOLS)) return 1;
    /* Count operands after a complete negated head. A prefix on the right
       is not itself an operand. */
    if (!has(p,op,F_INFIX_BP) || at(p,op,"BY") || !has(p,arg,PREFIX_FLAGS) ||
        at(p,arg+1,":") || at(p,arg+1,"::") || field_definition(p,arg)) return 0;
    size_t end;
    const ExprHead *h=expression_head(p,op,&end);
    if (!h || h->kind!=H_NEGATIVE) return !h;
    size_t right=measure_atom_end(p,nonl(p,end));
    return right!=SIZE_MAX && (!can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right));
}

static size_t recovery_end(const Parser *p,size_t end) {
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (at(p,end,"(")) {
            /* Do not recover at a definition inside a rejected field. */
            size_t after=measure_atom_end(p,end);
            if (after!=SIZE_MAX) end=after-1;
        } else if (part(p,end)) end=local_end(p,end)-1;
        end=nonl(p,end+1);
    }
    return end;
}

static void issue(Parser *p,size_t i,Str message) {
    p->window.claimed=p->recovery_stop=recovery_end(p,i);
    syntax_at(p,i,message);
}

enum XcellNameKind { XCELL_NAME, XCELL_PATTERN, XCELL_SEED };

static V *name_field(Parser *p,size_t i,enum XcellNameKind kind) {
    int layer=kind==XCELL_SEED;
    if (!part(p,i) || (layer && p->t[i].tag==T_NUM) || measure_key(p,i,keys) || boundary(p,i))
        issue(p,i,lit(layer ? "Expected a device layer" : "Expected a cell name"));
    size_t end=kind==XCELL_PATTERN ? i+2 : local_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) issue(p,end,lit("Incomplete qualified name"));
    for (size_t j=i;j<end;j+=2)
        if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j))) issue(p,j,lit("Unterminated name"));
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    Str text=pack(p,i,end,0,0,0);
    if (!layer) return measure_item(p,N_TraceName,"name",strv(p->d,text),i);
    V *id=spelled_str(p->d,pack(p,i,end,0,1,1),text,range(p,i,end),0);
    return measure_item(p,N_LayerRef,"name",id,i);
}

static V *path_field(Parser *p,size_t i,int k) {
    /* A keyword can also be the first component of a compact hierarchy path. */
    if ((i<p->limit && p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") &&
         compact_field_end(p,i,1)>i+1) ||
        (!measure_key(p,i,keys) && !boundary(p,i))) {
        V *value=field_literal(p,NULL,1);
        int quoted=p->t[i].tag==T_STR;
        if (value && (!quoted || closed_quoted_field(raw(p,i))))
            return measure_item(p,quoted ? N_StringLiteral : N_TraceName,quoted ? "value" : "name",value,i);
    }
    issue(p,i,join(p->d,lit("Expected a path after "),lit(keys[k-1])));
    return NULL;
}

static int reserved(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_STR || measure_key(p,i,keys) || boundary(p,i);
}

static svrf_visit preserve_name(void *ctx,const V *v) {
    if (is_node(v,N_LayerRef)) {
        Str id=svrf_text(svrf_field(v,"name"));
        Span span=svrf_node_span(v);
        if (memchr(id.data,':',id.size))
            field((V *)v,"name",spelled_str(ctx,id,svrf_source(ctx,span),span,0));
    }
    return SVRF_VISIT_CHILDREN;
}

static V *translation(Parser *p,size_t i,int k) {
    size_t end=measure_scalar_end(p,i,reserved);
    /* Check wrapped arithmetic before the expression parser claims the next row. */
    while (end<p->limit && p->t[end].tag==T_NL) {
        size_t op=nonl(p,end);
        if (!has(p,op,F_ARITHMETIC_BP) || at(p,op,"&&") || at(p,op,"||")) break;
        end=measure_scalar_end(p,nonl(p,op+1),reserved);
    }
    if (end==SIZE_MAX) issue(p,i,lit("Expected a numeric translation"));
    int quoted=0;
    for (size_t j=i+1;j<end;j++) {
        if (at(p,j,":") || at(p,j,"::")) {
            size_t next=nonl(p,j+1);
            if (next<p->limit && p->t[j].b.byte!=p->t[next].a.byte && boundary(p,next))
                issue(p,j,lit("Incomplete qualified name"));
        }
        if ((p->t[j].tag==T_ID || p->t[j].tag==T_STR) && !at(p,j-1,":") && !at(p,j-1,"::") &&
            reserved(p,j))
            issue(p,i,lit("Expected a numeric translation"));
        if (p->t[j].tag==T_STR) {
            if (!closed_quoted_field(raw(p,j))) issue(p,j,lit("Unterminated name"));
            quoted=1;
        }
    }
    size_t previous=p->recovery_stop;
    p->window.claimed=p->recovery_stop=recovery_end(p,end);
    V *value=measure_arg(p,keys,SCALAR,35,MEASURE_NUMERIC,keys[k-1],"a numeric translation");
    p->recovery_stop=previous;
    if (quoted && svrf_walk(value,preserve_name,p->d)==SVRF_NO_MEMORY) longjmp(p->d->failure,SVRF_NO_MEMORY);
    return value;
}

static int peek_key(const Parser *p) {
    size_t i=nonl(p,p->i);
    int k=measure_key(p,i,keys);
    return k && !boundary(p,i) ? k : 0;
}

static V *option(Parser *p,int k) {
    size_t i=nonl(p,p->i);
    if (peek_key(p)!=k) issue(p,i,join(p->d,lit("Expected "),lit(keys[k-1])));
    p->i=i+1;
    size_t j=nonl(p,p->i);
    V *values=list(p->d);
    if (k==K_LIST) {
        add(p->d,values,name_field(p,j,XCELL_NAME));
        while (!boundary(p,j=nonl(p,p->i)) && !measure_key(p,j,keys))
            add(p->d,values,name_field(p,j,XCELL_NAME));
    } else if (k==K_DEVICELAYER) {
        add(p->d,values,name_field(p,j,XCELL_SEED));
    } else if (k==K_CONTEXT || k==K_GDS || k==K_MAP) {
        add(p->d,values,path_field(p,j,k));
    } else if (k==K_BUSDELIM) {
        if (j>=p->limit || p->t[j].tag!=T_STR || !closed_quoted_field(raw(p,j)) || boundary(p,j))
            issue(p,j,lit("Expected a quoted bus delimiter"));
        p->i=j+1;
        add(p->d,values,measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,j)),j));
    } else if (k==K_DX || k==K_DY) {
        add(p->d,values,translation(p,j,k));
    }
    return measure_option(p,keys[k-1],values,i);
}

void parse_pex_xcell(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    if (kind==2) {
        static const char *const choices[]={"STATEMENT","FILE",NULL};
        static const char *const best[]={"BEST",NULL};
        size_t i=nonl(p,p->i);
        int choice=measure_key(p,i,choices);
        if (!choice || boundary(p,i)) issue(p,i,lit("Expected STATEMENT or FILE in PEX XCELL PRECEDENCE"));
        p->i=i+1;
        add(p->d,args,measure_option(p,choices[choice-1],list(p->d),i));
        i=nonl(p,p->i);
        if (measure_key(p,i,best) && !boundary(p,i)) {
            p->i=i+1;
            add(p->d,args,measure_option(p,"BEST",list(p->d),i));
            i=nonl(p,p->i);
        }
        if (!boundary(p,i)) issue(p,i,lit("Unexpected field after PEX XCELL PRECEDENCE"));
        p->window=outer;
        return;
    }
    /* The precedence example uses an unquoted trailing star only with these modes. */
    size_t first=nonl(p,p->i);
    int listed=peek_key(p)==K_LIST;
    int pattern=!listed && first<p->limit && p->t[first].tag==T_ID && at(p,first+1,"*") &&
                p->t[first].b.byte==p->t[first+1].a.byte && !memchr(raw(p,first).data,'?',raw(p,first).size);
    add(p->d,args,listed ? option(p,K_LIST) : name_field(p,first,pattern ? XCELL_PATTERN : XCELL_NAME));
    int mode=peek_key(p);
    int layout=mode==K_FILL || mode==K_MARKER;
    if (pattern) {
        if ((mode!=K_IDEAL && mode!=K_PRIMITIVE && mode!=K_PCDEF) ||
            p->t[first+1].b.byte==p->t[nonl(p,p->i)].a.byte)
            issue(p,first+1,lit("Expected a separate XCELL mode after wildcard"));
        add(p->d,args,option(p,mode));
        if (mode==K_PRIMITIVE) add(p->d,args,option(p,K_IDEAL));
        else if (mode==K_PCDEF && peek_key(p)==K_INTRINSIC) add(p->d,args,option(p,K_INTRINSIC));
    } else if ((mode>=K_CONTEXT && mode<=K_NOBLOCK) || (layout && !listed)) {
        add(p->d,args,option(p,mode));
        if (mode==K_PCDEF) {
            /* The seed layer may precede or follow the flags. */
            unsigned remaining=(1u<<K_INTRINSIC)|(1u<<K_IDEAL)|(1u<<K_CONLY)|(1u<<K_DEVICELAYER);
            int key;
            while (remaining&(1u<<(key=peek_key(p)))) {
                add(p->d,args,option(p,key));
                remaining&=~(1u<<key);
            }
        } else if (mode==K_PRIMITIVE || layout) {
            int gds=layout || peek_key(p)==K_GDS;
            if (gds) add(p->d,args,option(p,K_GDS));
            if (peek_key(p)==K_MAP) add(p->d,args,option(p,K_MAP));
            if (mode==K_PRIMITIVE) {
                if (gds && !listed && peek_key(p)==K_BUSDELIM) add(p->d,args,option(p,K_BUSDELIM));
            } else if (peek_key(p)==K_DX) {
                add(p->d,args,option(p,K_DX));
                add(p->d,args,option(p,K_DY));
            }
        }
    }
    size_t i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,lit("Unexpected field in PEX XCELL"));
    p->window=outer;
}

static Str operand(const V *value) {
    return svrf_text(svrf_field(value,is_node(value,N_StringLiteral) ? "value" : "name"));
}

static int two_chars(Str text) {
    size_t i=0;
    for (int n=0;n<2;n++) {
        if (i>=text.size) return 0;
        int valid;
        i+=utf8_width((const unsigned char *)text.data+i,text.size-i,&valid);
        if (!valid) return 0;
    }
    return i==text.size;
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

void validate_pex_xcell(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        if (!is_node(arg,N_GeometryOption)) {
            if (!operand(arg).size) invalid(d,arg,"Expected a nonempty XCELL operand");
            continue;
        }
        Str key=svrf_text(svrf_field(arg,"kind"));
        if (equals(key,"DX") || equals(key,"DY")) continue;
        const V *values=svrf_field(arg,"arguments");
        for (size_t j=0;j<svrf_count(values);j++) {
            const V *value=svrf_at(values,j);
            Str text=operand(value);
            if (!text.size) invalid(d,value,"Expected a nonempty XCELL operand");
            else if (equals(key,"BUSDELIM") && !two_chars(text))
                invalid(d,value,"BUSDELIM requires two characters");
            else if ((equals(key,"GDS") || equals(key,"MAP")) && is_node(value,N_TraceName) &&
                     memchr(text.data,'/',text.size))
                invalid(d,value,"Quote filenames containing '/'");
        }
    }
}

void validate_pex_xcell_scalars(Doc *d,V *n,ScalarLookup lookup,void (*visit)(void *,V *),void *ctx) {
    V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *option=svrf_at(args,i);
        Str key=svrf_text(svrf_field(option,"kind"));
        if (equals(key,"DX") || equals(key,"DY")) {
            V *value=(V *)svrf_at(svrf_field(option,"arguments"),0);
            double offset;
            visit(ctx,value);
            checked_finite_scalar(d,value,&offset,lookup,ctx);
        }
    }
}

typedef struct MapOwner {
    struct MapOwner *next;
    PPPath path;
    Str name;
} MapOwner;

typedef struct {
    PPIndex *guards;
    MapOwner *owners;
    PPPath *available,*precedence;
    int checking,needs_map;
} Imports;

static void record_map(Doc *d,Imports *imports,PPRegion *region,V *site) {
    Str name=operand(site);
    if (!name.size) return;
    /* Only differing filenames can conflict. Reuse one path per guard region. */
    PPPath *others=NULL;
    MapOwner *here=NULL;
    for (MapOwner *owner=imports->owners;owner;owner=owner->next) {
        if (owner->path.region==region) here=owner;
        if (!equal(owner->name,name)) {
            owner->path.next=others;
            others=&owner->path;
        }
    }
    int level=pp_coverage(imports->guards,others,region);
    if (level) result_config_note(d,site,"semantic.pex.xcell_map","Conflicting XCELL map files",level==2);
    if (!here) {
        here=alloc_mem(d,sizeof(*here));
        *here=(MapOwner){.next=imports->owners,.path={.region=region},.name=name};
        imports->owners=here;
        pp_remember(imports->guards,&imports->available,region);
    } else if (!equal(here->name,name)) {
        here->name=(Str){0};
    }
}

static void visit_import(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_xcell_head(n)) return;
    Imports *imports=ctx;
    V *args=get(n,"arguments"),*need=NULL;
    if (pex_xcell_head(n)==2) {
        if (!imports->checking) {
            int level=pp_coverage(imports->guards,imports->precedence,region);
            if (level) result_config_note(d,(V *)svrf_at(args,0),"semantic.pex.duplicate_xcell_precedence",
                                          "Repeated PEX XCELL PRECEDENCE",level==2);
            pp_remember(imports->guards,&imports->precedence,region);
        }
        return;
    }
    for (size_t i=1;i<svrf_count(args);i++) {
        V *option=(V *)svrf_at(args,i);
        Str key=svrf_text(get(option,"kind"));
        if (equals(key,"FILL") || equals(key,"MARKER") || equals(key,"BUSDELIM")) need=option;
        else if (equals(key,"MAP")) {
            if (!imports->checking) record_map(d,imports,region,(V *)svrf_at(get(option,"arguments"),0));
            return;
        }
    }
    if (!need) return;
    if (!imports->checking) {
        imports->needs_map=1;
        return;
    }
    int level=pp_coverage(imports->guards,imports->available,region);
    if (level<2) result_config_note(d,need,"semantic.directive.missing_argument","Expected an XCELL map file",!level);
}

void check_pex_xcell(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    /* Layout imports can share a MAP, including one specified later. */
    Imports imports={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,visit_import,&imports);
    if (imports.needs_map) {
        imports.checking=1;
        pp_visit_configuration(d,statements,guards,root,visit_import,&imports);
    }
}
