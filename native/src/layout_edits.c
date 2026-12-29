#include "measurement_fields.h"

enum { BY_LAYER=1, TO_LAYER, CELL_LIST, DATABASE, RULES };
static const char *const options[]={"BY","TO","CELL","DATABASE","RULES",NULL};

int layout_edit_head(const V *n) {
    const V *kw=svrf_field(n,"keywords");
    if (svrf_count(kw)!=3 || !equals(svrf_text(svrf_at(kw,0)),"LAYOUT")) return 0;
    Str mode=svrf_text(svrf_at(kw,1)),kind=svrf_text(svrf_at(kw,2));
    if (equals(mode,"RENAME")) {
        if (equals(kind,"TEXT")) return EDIT_RENAME_TEXT;
        if (equals(kind,"CELL")) return EDIT_RENAME_CELL;
    } else if (equals(mode,"IGNORE")) {
        if (equals(kind,"TEXT")) return EDIT_IGNORE_TEXT;
        if (equals(kind,"LAYER")) return EDIT_IGNORE_LAYER;
    }
    return 0;
}

static size_t char_size(Str text,size_t i) {
    int valid;
    size_t width=utf8_width((const unsigned char *)text.data+i,text.size-i,&valid);
    return valid ? width : 1;
}
static int space_char(char c) { return c==' ' || (c>='\t' && c<='\r'); }

static V *text_edit(Parser *p) {
    Doc *d=p->d;
    Parser view;
    size_t i=field_peek(p,&view),cuts[3],count=0;
    if (i>=view.limit || field_definition(&view,i)) return NULL;
    int quoted=view.t[i].tag==T_STR;
    if (quoted && !closed_quoted_field(raw(&view,i))) measure_issue(p,lit("Unterminated layout text edit"),i);
    if (!quoted && (view.t[i].tag!=T_ID || field_starts_statement(&view,i))) return NULL;
    Str value=quoted ? spelling(&view,i) : raw(&view,i);
    size_t width=value.size ? char_size(value,0) : 0;
    /* Count the delimiter in the decoded string, never inside a regex engine. */
    for (size_t j=0;j<value.size;j+=char_size(value,j)) {
        if (value.size-j>=width && !memcmp(value.data,value.data+j,width)) {
            if (count==3) { count++; break; }
            cuts[count++]=j;
        }
    }
    if (count!=3 || space_char(value.data[0])) {
        if (!quoted) return NULL;
        measure_issue(p,lit("Expected three matching delimiters in a layout text edit"),i);
    }
    if (cuts[1]==width) measure_issue(p,lit("Expected a nonempty layout text search expression"),i);
    claim_token(p,&view,i); p->i=i+1;
    V *edit=node(d,N_LayoutTextEdit,range(p,i,p->i));
    field(edit,"delimiter",strv(d,sub(value,0,width)));
    field(edit,"search",strv(d,sub(value,width,cuts[1])));
    field(edit,"replacement",strv(d,sub(value,cuts[1]+width,cuts[2])));
    field(edit,"flags",strv(d,sub(value,cuts[2]+width,value.size)));
    return edit;
}

int valid_text_flags(Str flags) {
    unsigned seen=0;
    for (size_t i=0;i<flags.size;) {
        char c=flags.data[i++];
        unsigned group;
        if (digit_((unsigned char)c)) {
            int positive=c!='0';
            while (i<flags.size && digit_((unsigned char)flags.data[i])) positive|=flags.data[i++]!='0';
            if (!positive) return 0;
            group=1;
        } else if (c=='g') group=1;
        else if (c=='e' || c=='b') group=2;
        else if (c=='i' || c=='m') group=4;
        else if (c=='M') {
            if (i==flags.size || space_char(flags.data[i])) return 0;
            i+=char_size(flags,i); group=8;
        } else return 0;
        if (seen&group) return 0;
        seen|=group;
    }
    return 1;
}

static void text_fields(Parser *p,V *args,int rename) {
    Doc *d=p->d;
    Parser view;
    V *edit;
    if (rename) while ((edit=text_edit(p))) add(d,args,edit);
    int moves=0,cells=0,previous=0;
    size_t count=svrf_count(args);
    for (;;) {
        size_t i=field_peek(p,&view);
        int k=measure_key(&view,i,options);
        if (!k) break;
        claim_token(p,&view,i); p->i=i+1;
        const char *key=options[k-1];
        V *items=list(d);
        if (k==CELL_LIST || k==BY_LAYER || k==TO_LAYER) {
            if (k==TO_LAYER && (!rename || previous!=BY_LAYER))
                measure_issue(p,lit("TO requires BY LAYER in LAYOUT RENAME TEXT"),i);
            if (k==CELL_LIST) {
                if (!field_take(p,"LIST")) measure_issue(p,lit("Expected LIST after CELL"),SIZE_MAX);
                key="CELL LIST"; cells=1;
            } else if (k==BY_LAYER) {
                if (!field_take(p,"LAYER")) measure_issue(p,lit("Expected LAYER after BY"),SIZE_MAX);
                key="BY LAYER";
            } else moves=1;
            size_t j=field_peek(p,&view);
            V *value;
            if (k!=CELL_LIST && j<view.limit && view.t[j].tag==T_NUM && !field_definition(&view,j)) {
                claim_token(p,&view,j); p->i=j+1;
                value=measure_item(p,N_NumberLiteral,"value",numv(d,raw(&view,j)),j);
            } else value=cell_field(p,options,k==CELL_LIST ? CELL_LIST_NAME : CELL_LAYER_NAME);
            if (!value) measure_issue(p,lit(k==CELL_LIST ? "Expected a cell list name" : "Expected a layout text layer"),j);
            add(d,items,value);
        }
        add(d,args,measure_option(p,key,items,i)); previous=k;
    }
    if (rename && !count && !moves)
        measure_issue(p,lit("LAYOUT RENAME TEXT requires a substitution or BY LAYER with TO"),SIZE_MAX);
    if (!rename && !cells) measure_issue(p,lit("LAYOUT IGNORE TEXT requires CELL LIST"),SIZE_MAX);
}

void parse_layout_edit(Parser *p,V *n,int kind) {
    static const char *const inverse[]={"INVERSE",NULL};
    static const char *const labels[]={NULL,"LAYOUT RENAME TEXT","LAYOUT IGNORE TEXT","LAYOUT IGNORE LAYER","LAYOUT RENAME CELL"};
    Doc *d=p->d;
    Parser view;
    V *args=get(n,"arguments");
    if (kind==EDIT_IGNORE_LAYER) {
        size_t i=field_peek(p,&view);
        if (field_take(p,"INVERSE")) add(d,args,measure_option(p,"INVERSE",list(d),i));
        size_t first=svrf_count(args);
        V *layer;
        for (;;) {
            i=field_peek(p,&view);
            layer=cell_field(p,inverse,CELL_LAYER_NAME);
            if (!layer) break;
            if (view.t[i].tag==T_NUM && p->i==i+1)
                layer=measure_item(p,N_NumberLiteral,"value",numv(d,raw(&view,i)),i);
            add(d,args,layer);
        }
        if (svrf_count(args)==first) measure_issue(p,lit("LAYOUT IGNORE LAYER requires a layer name"),SIZE_MAX);
    } else if (kind==EDIT_RENAME_CELL) {
        for (int k=0;k<3;k++) {
            size_t i=field_peek(p,&view);
            if (k==2 && i<view.limit && view.t[i].tag==T_ID && field_starts_statement(&view,i) &&
                compact_field_end(&view,i,1)==i+1) break;
            V *value=field_literal(p,NULL,k==2);
            if (!value) {
                if (k==2) break;
                measure_issue(p,lit("LAYOUT RENAME CELL requires two cell names"),i);
            }
            add(d,args,measure_item(p,N_StringLiteral,"value",value,i));
        }
    } else text_fields(p,args,kind==EDIT_RENAME_TEXT);
    measure_no_extra_field(p,labels[kind]);
}
