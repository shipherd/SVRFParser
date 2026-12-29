#include "layer_fields.h"

static const char *const options[]={"BY","TEXTED","LVS_BOX_BLACK","LVS_BOX_REGULAR",NULL};

int cell_list_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    size_t count=svrf_count(keys);
    if (count!=3 && count!=4) return 0;
    int layout=equals(svrf_text(svrf_at(keys,0)),"LAYOUT");
    if (!layout && !equals(svrf_text(svrf_at(keys,0)),"PEX")) return 0;
    if (!equals(svrf_text(svrf_at(keys,count-2)),"CELL") || !equals(svrf_text(svrf_at(keys,count-1)),"LIST")) return 0;
    if (count==3) return layout ? CELL_LIST_DECLARE : 0;
    return equals(svrf_text(svrf_at(keys,1)),"PRESERVE") ? (layout ? CELL_LIST_PRESERVE : CELL_LIST_PEX) : 0;
}

Str cell_list_value(const V *n) {
    return svrf_text(svrf_field(n,is_node(n,N_LayerRef) ? "name" : "value"));
}

int valid_cell_list_name(Str s) {
    if (!s.size) return 0;
    for (size_t i=0;i<s.size;i++) {
        unsigned char c=(unsigned char)s.data[i];
        if (!((c>='a' && c<='z') || (c>='A' && c<='Z') || (i && (digit_(c) || c=='_')))) return 0;
    }
    return 1;
}

Str cell_regex_suffix(Str s) {
    size_t last=s.size,first=SIZE_MAX;
    char special=0;
    for (size_t i=s.size && s.data[0]=='!' ? 2u : 1u;i<s.size;i++) {
        char c=s.data[i];
        if (c=='\\') { if (i+1<s.size) i++; }
        else if (special) {
            if (c==special && i+1<s.size && s.data[i+1]==']') { special=0; i++; }
        } else if (first!=SIZE_MAX) {
            if (c=='[' && i+1<s.size && s.data[i+1] && strchr(":=.",s.data[i+1])) special=s.data[++i];
            else if (c==']' && i>first) first=SIZE_MAX;
        } else if (c=='[') first=i+1+(i+1<s.size && s.data[i+1]=='^');
        else if (c=='/') last=i;
    }
    return last==s.size ? lit("") : sub(s,last+1,s.size);
}

V *cell_field(Parser *p,const char *const keys[],int role) {
    Parser v; size_t i=field_peek(p,&v);
    int k=measure_key(&v,i,keys);
    if (i>=v.limit || field_definition(&v,i) || (k && role!=CELL_LIST_NAME) ||
        !(part(&v,i) || at(&v,i,"!") || at(&v,i,"$") || at(&v,i,"*") || at(&v,i,"/") || at(&v,i,"&"))) return NULL;
    int quoted=v.t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(&v,i,0);
    size_t sep=nonl(&v,i+1);
    if (role==CELL_LAYER_NAME && v.t[i].tag==T_ID && (at(&v,sep,":") || at(&v,sep,"::"))) {
        size_t tail=name_end(&v,i); claim_token(p,&v,tail-1); p->i=i;
        Str id=name(p,0); V *x=node(p->d,N_LayerRef,range(p,i,p->i)); field(x,"name",strv(p->d,id)); return x;
    }
    if (v.t[i].tag==T_ID && end==i+1 && !(k && role==CELL_LIST_NAME) &&
        (field_starts_statement(&v,i) || (i!=p->i && infix_line(&v,i)))) return NULL;
    p->i=i;
    if (!quoted) for (size_t j=i;j<end;j++) {
        if (at(&v,j,"*") || at(&v,j,"/") || at(&v,j,"&") || (at(&v,j,"!") && end==i+1)) {
            const char *message=role==CELL_LAYER_NAME ? "Layer patterns must be quoted" :
                                "Cell wildcards, regexes and list references must be quoted";
            if (keys==options) layer_field_issue(p,i,message);
            measure_issue(p,lit(message),i);
        }
    }
    claim_token(p,&v,end-1); p->i=end;
    Str val=quoted ? spelling(&v,i) : svrf_source(p->d,range(&v,i,end));
    V *x=node(p->d,quoted ? N_StringLiteral : N_LayerRef,range(&v,i,end));
    field(x,quoted ? "value" : "name",strv(p->d,role==CELL_LAYER_NAME && !quoted ? upper(p->d,val) : val)); return x;
}

static int boundary(const Parser *p,size_t i) {
    /* A complete prefix operation can follow the last field. An infix
       operation or a postfix measurement needs its own left operand. */
    if (layer_field_boundary(p,i,1)) return 1;
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::")) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,options)==1;
    if (at(p,op,"WITH") && at(p,arg,"WIDTH") && !field_definition(p,arg))
        return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        return end>=p->limit || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
               at(p,end,"}") || field_definition(p,end) || field_starts_statement(p,end);
    }
    return 0;
}

static V *list_field(Parser *p,size_t i,int role) {
    if (p->t[i].tag==T_STR && !closed_quoted_field(raw(p,i)))
        layer_field_issue(p,i,"Unterminated cell list field");
    /* Ownership is already resolved, including a wrapped name before BY LAYER. */
    p->i=i;
    V *value=cell_field(p,options,role);
    if (!value) layer_field_issue(p,i,role==CELL_LIST_NAME ? "Expected a literal cell list name" : "Expected a cell pattern");
    return value;
}

static V *list_layer(Parser *p,size_t i) {
    if (at(p,i,"$") && i+1<p->limit && p->t[i+1].tag==T_ID && p->t[i].b.byte==p->t[i+1].a.byte)
        return cell_field(p,options,CELL_LAYER_NAME);
    if (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR)
        layer_field_issue(p,i,"Expected a layer name in BY LAYER");
    return layer_field_operand(p,i,0);
}

void parse_cell_list(Parser *p,V *n,int kind) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    V *args=get(n,"arguments");
    int selected=0,filtered=0;
    if (boundary(p,i)) layer_field_issue(p,i,"Expected a literal cell list name");
    add(d,args,list_field(p,i,CELL_LIST_NAME));
    while (!boundary(p,i=nonl(p,p->i))) {
        int k=measure_key(p,i,options);
        if (k==1 && kind==CELL_LIST_DECLARE) {
            if (selected || filtered) measure_issue(p,lit("BY LAYER cannot be combined with cell patterns or filters"),i);
            p->i=i+1;
            if (!field_take(p,"LAYER")) measure_issue(p,lit("Expected LAYER after BY"),SIZE_MAX);
            V *layers=list(d);
            size_t j;
            while (!boundary(p,j=nonl(p,p->i)) && !measure_key(p,j,options))
                add(d,layers,list_layer(p,j));
            if (!svrf_count(layers)) layer_field_issue(p,j,"BY LAYER requires a layer name");
            add(d,args,measure_option(p,"BY LAYER",layers,i)); selected=1;
        } else if (k>1 && kind==CELL_LIST_DECLARE) {
            if (!selected) measure_issue(p,lit("LAYOUT CELL LIST requires a pattern or BY LAYER"),i);
            p->i=i+1;
            add(d,args,measure_option(p,options[k-1],list(d),i)); filtered=1;
        } else {
            if (kind!=CELL_LIST_DECLARE || filtered) layer_field_issue(p,i,"Unexpected extra cell list field");
            add(d,args,list_field(p,i,CELL_PATTERN)); selected=1;
        }
    }
    if (kind==CELL_LIST_DECLARE && !selected) layer_field_issue(p,i,"LAYOUT CELL LIST requires a pattern or BY LAYER");
}

Str cell_list_pattern(Doc *d,V *arg,int first) {
    Str value=cell_list_value(arg); Span sp=svrf_value_span(arg);
    if (!value.size || equals(value,"!")) {
        diagnostic(d,"semantic.cell_list.pattern",lit("Expected a nonempty cell pattern"),SVRF_ERROR,sp); return lit("");
    }
    if (value.data[0]=='!') {
        if (first) diagnostic(d,"semantic.cell_list.first_exclusive",lit("The first cell pattern must be inclusive"),SVRF_ERROR,sp);
        value=sub(value,1,value.size);
    }
    if (value.data[0]=='&') {
        Str ref=sub(value,1,value.size);
        if (valid_cell_list_name(ref)) return ref;
        diagnostic(d,"semantic.cell_list.list_reference",lit("Invalid referenced cell list name"),SVRF_ERROR,sp);
    } else if (value.data[0]=='/') {
        Str flags=cell_regex_suffix(value); unsigned seen=0;
        for (size_t i=0;i<flags.size;i++) {
            unsigned bit=flags.data[i]=='e' ? 1u : flags.data[i]=='b' ? 2u : flags.data[i]=='i' ? 4u : flags.data[i]=='m' ? 8u : 0;
            if (!bit || (seen&bit) || ((seen|bit)&3u)==3u || ((seen|bit)&12u)==12u) {
                diagnostic(d,"semantic.cell_list.regex_flags",lit("Invalid or incompatible cell pattern regex flags"),SVRF_ERROR,sp); break;
            }
            seen|=bit;
        }
    }
    return lit("");
}
