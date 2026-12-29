#include "measurement_fields.h"

static const char *const keys[]={"TEMPLATE","ANNOTATE","EXCLUDE","UNUSED","PROPERTY",NULL};
enum { TEMPLATE_KEY=1, ANNOTATE_KEY, EXCLUDE_KEY, UNUSED_KEY, PROPERTY_KEY };

int device_layer_head(const V *n) {
    const V *k=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(k,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(k,1)),third=svrf_text(svrf_at(k,2));
    if (equals(second,"ANNOTATE") && equals(third,"DEVICES")) return DL_ANNOTATE;
    if (equals(second,"PUSH") && equals(third,"DEVICES")) return DL_PUSH;
    if (equals(second,"LARGE") && equals(third,"DEVICE") &&
        equals(svrf_text(svrf_at(k,3)),"LAYER")) return DL_LARGE;
    return 0;
}

static int option_key(const Parser *p,size_t i) {
    int key=measure_key(p,i,keys);
    size_t end=i;
    /* EXCLUDE CELL starts a directive, not the EXCLUDE UNUSED option. */
    return key && manual_at(p,i,&end) ? 0 : key;
}

static void bad_field(Parser *p,Str message,size_t i) {
    size_t end=i;
    while (end<p->limit && p->t[end].tag!=T_END && p->t[end].tag!=T_NL &&
           p->t[end].tag!=T_PP && p->t[end].tag!=T_AT && !at(p,end,"{") &&
           !at(p,end,"}") && !field_definition(p,end)) {
        if (!option_key(p,end) && field_starts_statement(p,end)) break;
        if (at(p,end,"(") && at(p,end+2,")") &&
            (p->t[end+1].tag==T_ID || p->t[end+1].tag==T_STR)) {
            end+=2;
        } else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        }
        end++;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static void finish_fields(Parser *p,const char *op) {
    size_t i=p->i;
    if (i>=p->limit || field_definition(p,i)) return;
    if (p->t[i].tag==T_NUM || p->t[i].tag==T_STR || at(p,i,"(") || at(p,i,"$") || at(p,i,"[") ||
        (p->t[i].tag==T_ID && !has(p,i,F_INFIX_BP) && !field_starts_statement(p,i) && !infix_line(p,i)))
        bad_field(p,join(p->d,lit("Unexpected extra value after "),lit(op)),i);
}

enum NameRole { LAYER_NAME, SELECTOR_NAME, MODEL_NAME };

static int name_at(const Parser *p,size_t i,enum NameRole role) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) || !spelling(p,i).size ||
        field_definition(p,i)) return 0;
    if (p->t[i].tag==T_STR || at(p,i+1,":") || at(p,i+1,"::")) return 1;
    size_t end=i;
    if (role==MODEL_NAME && at(p,nonl(p,i+1),")")) return 1;
    if (role==SELECTOR_NAME && i==p->i && !manual_at(p,i,&end)) return 1;
    return !field_starts_statement(p,i) && !has(p,i,F_INFIX_BP);
}

static V *layer(Parser *p,size_t i) {
    int quoted=p->t[i].tag==T_STR;
    p->i=i;
    Str id=quoted ? spelling(p,p->i++) : name(p,0);
    V *ref=node(p->d,quoted ? N_StringLiteral : N_LayerRef,range(p,i,p->i));
    field(ref,quoted ? "value" : "name",strv(p->d,id));
    return ref;
}

static V *push_option(Parser *p) {
    static const char *const modes[]={"YES","NO","LDE",NULL};
    size_t i=nonl(p,p->i);
    int separate=field_take(p,"SEPARATE");
    if (separate && !field_take(p,"PROPERTIES"))
        bad_field(p,lit("SEPARATE requires PROPERTIES"),nonl(p,p->i));
    size_t j=nonl(p,p->i);
    int mode=measure_key(p,j,modes);
    if (!mode || (separate && mode==3))
        bad_field(p,lit("Expected a switch in LVS PUSH DEVICES"),j);
    p->i=j+1;
    const char *value=modes[mode-1];
    if (separate) {
        value=mode==1 ? "SEPARATE PROPERTIES YES" : "SEPARATE PROPERTIES NO";
        /* Observed compatibility extension to the documented YES form. */
        if (mode==1 && field_take(p,"AGF")) value="SEPARATE PROPERTIES YES AGF";
    } else if (mode==1 && field_take(p,"LDE")) value="YES LDE";
    finish_fields(p,"LVS PUSH DEVICES");
    return measure_option(p,value,list(p->d),i);
}

void parse_device_layer_directive(Parser *p,V *n,int kind,const char *op) {
    V *args=get(n,"arguments");
    if (kind==DL_PUSH) { add(p->d,args,push_option(p)); return; }
    size_t i;
    while (name_at(p,i=nonl(p,p->i),LAYER_NAME) && !next_layer_infix(p)) {
        add(p->d,args,layer(p,i));
        if (kind==DL_ANNOTATE) break;
    }
    if (!svrf_count(args)) bad_field(p,join(p->d,lit(op),lit(" requires a layer name")),i);
    finish_fields(p,op);
}

static Str selector(Parser *p,size_t i) {
    Str text=raw(p,i);
    p->i=i+1;
    if (field_take(p,"(")) {
        size_t j=nonl(p,p->i);
        if (!name_at(p,j,MODEL_NAME)) bad_field(p,lit("Expected a model in DEVICE LAYER"),j);
        Doc *d=p->d;
        text=join(d,join(d,text,lit("(")),join(d,raw(p,j),lit(")")));
        p->i=j+1;
        if (!field_take(p,")")) bad_field(p,lit("Expected ')' after DEVICE LAYER model"),nonl(p,p->i));
    }
    return text;
}

static void bracket_error(Parser *p,size_t start,size_t close) {
    int missing=close>=p->limit;
    size_t end=missing ? start+1 : close+1;
    if (missing) while (end<p->limit && p->t[end].tag!=T_NL && p->t[end].tag!=T_PP &&
                        p->t[end].tag!=T_AT && !at(p,end,"}")) end++;
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,start,lit(missing ? "Unclosed DEVICE LAYER annotation program" : "Unexpected option in DEVICE LAYER"));
}

static V *annotation(Parser *p,size_t start) {
    size_t close=closing_bracket(p,start);
    if (close>=p->limit) bracket_error(p,start,close);
    Parser view=*p;
    view.i=start;
    view.limit=close+1;
    /* An invalid property header must not expose the inner assignments. */
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=p->i=close+1;
    V *block=device_specification(&view,1);
    if (view.i!=close+1) measure_issue(&view,lit("Expected ']' after DEVICE LAYER program"),view.i);
    p->window=view.window;
    p->recovery_stop=view.recovery_stop;
    return block;
}

static void fields(Parser *p,V *ms) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    int templ=measure_key(p,i,keys)==TEMPLATE_KEY;
    if (templ) {
        p->i=i+1;
        add(d,ms,located_str(d,lit("TEMPLATE"),range(p,i,p->i)));
        i=nonl(p,p->i);
    }
    if (option_key(p,i) || !name_at(p,i,SELECTOR_NAME)) {
        if (templ || option_key(p,i) || at(p,i,"(") ||
            (i<p->limit && (p->t[i].tag==T_NUM || p->t[i].tag==T_STR)))
            bad_field(p,lit("Expected a selector in DEVICE LAYER"),i);
        return;
    }
    Str id=selector(p,i);
    add(d,ms,located_str(d,id,range(p,i,p->i)));
    i=nonl(p,p->i);
    if (measure_key(p,i,keys)==ANNOTATE_KEY) {
        p->i=i+1;
        add(d,ms,located_str(d,lit("ANNOTATE"),range(p,i,p->i)));
        while (!measure_key(p,i=nonl(p,p->i),keys) && name_at(p,i,LAYER_NAME)) {
            if (i!=p->i && next_layer_infix(p)) break;
            add(d,ms,layer(p,i));
        }
        if (at(p,i,"[")) {
            add(d,ms,annotation(p,i));
            i=nonl(p,p->i);
        }
    }
    if (option_key(p,i)==EXCLUDE_KEY) {
        p->i=i+1;
        if (!field_take(p,"UNUSED")) bad_field(p,lit("EXCLUDE requires UNUSED"),nonl(p,p->i));
        add(d,ms,located_str(d,lit("EXCLUDE UNUSED"),range(p,i,p->i)));
        i=nonl(p,p->i);
    }
    if (measure_key(p,i,keys)==PROPERTY_KEY) {
        p->i=i+1;
        add(d,ms,located_str(d,lit("PROPERTY"),range(p,i,p->i)));
        i=nonl(p,p->i);
    }
    if (at(p,i,"[")) bracket_error(p,i,closing_bracket(p,i));
    if (option_key(p,i))
        bad_field(p,lit("Unexpected option in DEVICE LAYER"),i);
    finish_fields(p,"DEVICE LAYER");
}

void parse_device_layer(Parser *p,V *ms) {
    p->d->semantic_features|=HAS_DEVICE_LAYER;
    size_t limit=p->limit;
    if (limit==p->window.end && limit<p->window.ceiling) p->limit=p->window.ceiling;
    fields(p,ms);
    if (p->i>limit) {
        Parser view=*p;
        p->limit=limit;
        claim_token(p,&view,p->i-1);
    } else p->limit=limit;
    measure_resume(p);
}
