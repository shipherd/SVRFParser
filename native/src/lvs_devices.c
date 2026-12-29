#include "measurement_fields.h"

static const char *const no_keys[]={NULL};
static const char *const side_keys[]={"LAYOUT","SOURCE",NULL};
static const char *const filter_keys[]={"COMPONENTS","PROPERTY","OPEN","SHORT","LAYOUT","SOURCE",NULL};
static const char *const unused_keys[]={"DEVICES","PROPERTY","LAYOUT","SOURCE",NULL};
static const char *const flags[]={
    "AB","AC","AD","AE","AF","AG","AH","AI","AJ","AK","B","C","D","E","EG",
    "F","FF","FG","FY","G","GF","GG","GY","H","I","IH","INV","J","K","KF",
    "L","M","MG","N","NP","O","P","Q","RB","RC","RD","RE","RF","RG","S",
    "T","U","V","YB","YC","ZB","ZC","ZD","ZE",NULL
};
enum { COMPONENTS_KEY=1, PROPERTY_KEY, OPEN_KEY, SHORT_KEY };
enum { DEVICES_KEY=1, UNUSED_PROPERTY_KEY };

int lvs_device_head(const V *n) {
    const V *k=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(k,0)),"LVS")) return 0;
    Str second=svrf_text(svrf_at(k,1)),third=svrf_text(svrf_at(k,2));
    size_t count=svrf_count(k);
    if (count==3 && equals(second,"DEVICE") && equals(third,"TYPE")) return LVS_DEVICE_TYPE;
    if (count==3 && equals(second,"MAP") && equals(third,"DEVICE")) return LVS_MAP_DEVICE;
    if (equals(second,"FILTER")) {
        if (count==2) return LVS_FILTER;
        if (count==4 && equals(third,"UNUSED") && equals(svrf_text(svrf_at(k,3)),"OPTION"))
            return LVS_UNUSED_OPTION;
    }
    return 0;
}

static int option_key(const Parser *p,size_t i,const char *const keys[]) {
    int key=measure_key(p,i,keys);
    size_t end=i;
    /* LAYOUT and SOURCE can also start independent commands. */
    if (key && (at(p,i,"LAYOUT") || at(p,i,"SOURCE")) && manual_at(p,i,&end)) return 0;
    return key;
}

static int sides(Parser *p,V *args) {
    size_t start=svrf_count(args);
    for (int k=0;side_keys[k];k++) {
        size_t i=nonl(p,p->i);
        if (option_key(p,i,side_keys)!=k+1) continue;
        p->i=i+1;
        add(p->d,args,measure_option(p,side_keys[k],list(p->d),i));
    }
    return svrf_count(args)!=start;
}

static int pin_fence(const Parser *p,size_t i) {
    return i>=p->limit || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"{") || at(p,i,"}");
}

static int pin_name_at(const Parser *p,size_t i) {
    return i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR);
}

static size_t unfinished_pins(const Parser *p,size_t opening) {
    static const char *const pins[]={"B","C","D","E","G","N","P","S","POS","NEG",NULL};
    size_t row=opening,end=opening+1,i;
    while (row && p->t[row-1].tag!=T_NL) row--;
    while (!pin_fence(p,i=nonl(p,end))) {
        if (option_key(p,i,side_keys)) {
            end=i+1;
            continue;
        }
        size_t eq=nonl(p,i+1);
        if (!pin_name_at(p,i) || !(at(p,eq,"=") || at(p,eq,"=="))) {
            if (i!=end || field_starts_statement(p,i)) break;
            end=i+1;
            continue;
        }
        /* A lone name=value at statement indentation might be a layer
           alias. Pin spellings are recovery hints, not grammar restrictions. */
        size_t rhs=nonl(p,eq+1);
        int more=pin_name_at(p,rhs+1) && at(p,rhs+2,"=");
        if (!more && i!=end && p->t[i].a.column<=p->t[row].a.column) {
            Str s=spelling(p,i);
            int k=0;
            while (pins[k] && !raw_word_is(s,pins[k])) k++;
            if (!pins[k]) break;
        }
        if (!more && (op_start(p,rhs) || infix_line(p,rhs))) break;
        if (!part(p,rhs) || field_definition(p,rhs) || (rhs!=eq+1 && field_starts_statement(p,rhs)))
            end=eq+1;
        else end=rhs+1;
    }
    return end;
}

static size_t pin_recovery_end(const Parser *p,size_t opening) {
    size_t end=opening;
    for (;;) {
        size_t i=nonl(p,end);
        if (option_key(p,i,side_keys)) end=i+1;
        else if (at(p,i,"[")) {
            size_t close=closing_bracket(p,i);
            if (close>=p->limit) return unfinished_pins(p,i);
            for (size_t j=i+1;j<close;j++) if (pin_fence(p,j)) return j;
            end=close+1;
        } else return end;
    }
}

static size_t pin_opening(const Parser *p,size_t i) {
    /* Header errors can precede the bracket. Stop at independent statements. */
    while (part(p,i) || at(p,i,"(") || at(p,i,")")) {
        if (field_starts_statement(p,i) && !option_key(p,i,side_keys)) return SIZE_MAX;
        i=nonl(p,i+1);
    }
    return at(p,i,"[") ? i : SIZE_MAX;
}

static void claim_pins(Parser *p,size_t opening) {
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=pin_recovery_end(p,opening);
}

static void bad_field(Parser *p,Str message,size_t i) {
    size_t opening=pin_opening(p,i);
    if (opening==SIZE_MAX) {
        measure_issue(p,message,i);
        return;
    }
    claim_pins(p,opening);
    syntax_at(p,i,message);
}

static int available(const Parser *p,size_t i,const char *const reserved[],int required) {
    if (i>=p->limit || (p->t[i].tag!=T_ID && p->t[i].tag!=T_STR) ||
        (p->t[i].tag==T_STR && !spelling(p,i).size)) return 0;
    /* Inside the pin list, name=value pairs are fields, not definitions. */
    if (!reserved) return 1;
    if (field_definition(p,i)) return 0;
    if (p->t[i].tag==T_STR) return 1;
    for (int k=0;reserved[k];k++) if (at(p,i,reserved[k])) return 0;
    if (required) {
        if (i==p->i) return 1;
        size_t after=nonl(p,i+1);
        if (at(p,after,")") || at(p,after,"[") || option_key(p,after,reserved)) return 1;
    }
    return !field_starts_statement(p,i) && !next_field_infix(p,reserved);
}

static V *identifier(Parser *p,const char *label,const char *const reserved[]) {
    size_t i=nonl(p,p->i);
    if (!available(p,i,reserved,1)) bad_field(p,join(p->d,lit("Expected "),lit(label)),i);
    int id=p->t[i].tag==T_ID;
    p->i=i+1;
    V *n=node(p->d,id ? N_TraceName : N_StringLiteral,range(p,i,p->i));
    field(n,id ? "name" : "value",strv(p->d,id ? raw(p,i) : spelling(p,i)));
    return n;
}

static V *parameter(Parser *p,const char *label) {
    if (!field_take(p,"(")) return NULL;
    V *n=identifier(p,label,no_keys);
    if (!field_take(p,")")) bad_field(p,join(p->d,lit("Expected ')' after "),lit(label)),nonl(p,p->i));
    return n;
}

static V *selector(Parser *p,const char *const reserved[]) {
    size_t i=nonl(p,p->i);
    V *type=identifier(p,"a device component type",reserved),*subtype=parameter(p,"a component subtype");
    V *n=node(p->d,N_DeviceSelector,range(p,i,p->i));
    field(n,"component_type",type); field(n,"component_subtype",subtype);
    return n;
}

static V *selectors(Parser *p,size_t i,const char *kind,const char *const reserved[]) {
    V *items=list(p->d);
    p->i=i+1;
    do { add(p->d,items,selector(p,reserved)); }
    while (available(p,nonl(p,p->i),reserved,0));
    return measure_option(p,kind,items,i);
}

static V *pin_map(Parser *p,size_t opening) {
    size_t close=closing_bracket(p,opening);
    if (close>=p->limit) bad_field(p,lit("Unclosed LVS DEVICE TYPE pin mapping"),opening);
    Doc *d=p->d;
    V *n=node(d,N_BracketExpr,range(p,opening,close+1)),*items=array_field(d,n,"items");
    /* Keep recovery past every inner assignment even if the first mapping fails. */
    Parser view=*p;
    view.i=opening+1;
    view.limit=close;
    claim_pins(p,opening);
    size_t i;
    while ((i=nonl(&view,view.i))<close) {
        V *builtin=identifier(&view,"a built-in pin name",NULL);
        if (!field_take(&view,"=")) measure_issue(&view,lit("Expected '=' in pin mapping"),nonl(&view,view.i));
        V *user=identifier(&view,"a user pin name",NULL);
        V *pairing=node(d,N_DevicePinMapping,range(&view,i,view.i));
        field(pairing,"builtin_pin",builtin); field(pairing,"user_pin",user);
        add(d,items,pairing);
    }
    if (svrf_count(items)<2) measure_issue(&view,lit("Expected at least two pin mappings"),close);
    p->i=close+1;
    p->window=view.window;
    p->recovery_stop=view.recovery_stop;
    return n;
}

static void device_type(Parser *p,V *args) {
    size_t i=nonl(p,p->i);
    if (i>=p->limit || p->t[i].tag!=T_ID) bad_field(p,lit("Expected a built-in device type"),i);
    add(p->d,args,identifier(p,"a built-in device type",side_keys));
    do { add(p->d,args,identifier(p,"a user device type",side_keys)); }
    while (available(p,i=nonl(p,p->i),side_keys,0));
    if (at(p,i,"[")) add(p->d,args,pin_map(p,i));
}

static V *comparison(Parser *p,size_t i,int numeric) {
    Doc *d=p->d;
    p->i=i+1;
    size_t j=nonl(p,p->i),k=at(p,j,"+") || at(p,j,"-") ? nonl(p,j+1) : j;
    V *value;
    if (k<p->limit && p->t[k].tag==T_NUM) {
        value=node(d,N_NumberLiteral,range(p,j,k+1));
        field(value,"value",numv(d,at(p,j,"-") ? join(d,lit("-"),raw(p,k)) : raw(p,k)));
    } else {
        if (numeric || !available(p,j,filter_keys,1))
            bad_field(p,lit("Expected a filter comparison value"),j);
        int quoted=p->t[j].tag==T_STR;
        value=node(d,quoted ? N_StringLiteral : N_LayerRef,range(p,j,k+1));
        field(value,quoted ? "value" : "name",strv(d,spelling(p,j)));
    }
    p->i=k+1;
    V *n=node(d,N_Constraint,range(p,i,p->i));
    field(n,"op",strv(d,raw(p,i))); field(n,"value",value);
    return n;
}

static V *filter_property(Parser *p,int unused) {
    Doc *d=p->d;
    size_t start=nonl(p,p->i),i;
    V *prop=identifier(p,"a filter property",unused ? unused_keys : filter_keys);
    V *param=unused ? NULL : parameter(p,"a SPICE parameter");
    V *bounds=list(d);
    while (has(p,i=nonl(p,p->i),F_COMPARISON_SYMBOLS)) {
        if (svrf_count(bounds)>=(unused ? 1u : 2u))
            measure_issue(p,lit("Unexpected extra filter constraint"),i);
        add(d,bounds,comparison(p,i,unused));
    }
    if (unused && !svrf_count(bounds)) bad_field(p,lit("Expected a property comparison"),i);
    V *n=node(d,N_FilterProperty,range(p,start,p->i));
    field(n,"property_name",prop); field(n,"parameter",param); field(n,"constraints",bounds);
    return n;
}

static void filter(Parser *p,V *args) {
    Doc *d=p->d;
    size_t i=nonl(p,p->i);
    if (measure_key(p,i,filter_keys)==COMPONENTS_KEY) {
        add(d,args,selectors(p,i,"COMPONENTS",filter_keys));
        i=nonl(p,p->i);
        if (measure_key(p,i,filter_keys)==PROPERTY_KEY) {
            V *props=list(d);
            p->i=i+1;
            add(d,props,filter_property(p,0));
            add(d,args,measure_option(p,"PROPERTY",props,i));
        }
    } else {
        add(d,args,selector(p,filter_keys));
        if (available(p,nonl(p,p->i),filter_keys,0)) add(d,args,filter_property(p,0));
    }
    int before=sides(p,args);
    i=nonl(p,p->i);
    int action=measure_key(p,i,filter_keys);
    if (action==OPEN_KEY) {
        p->i=i+1;
        add(d,args,measure_option(p,"OPEN",list(d),i));
    } else if (action==SHORT_KEY) {
        do {
            V *pins=list(d);
            p->i=i+1;
            while (available(p,nonl(p,p->i),filter_keys,0)) add(d,pins,identifier(p,"a pin",filter_keys));
            add(d,args,measure_option(p,"SHORT",pins,i));
            i=nonl(p,p->i);
        } while (measure_key(p,i,filter_keys)==SHORT_KEY);
    } else bad_field(p,lit("Expected OPEN or SHORT in LVS FILTER"),i);
    if (!before) sides(p,args);
}

static void unused_options(Parser *p,V *args) {
    Doc *d=p->d;
    size_t i;
    int key;
    const char *flag=NULL;
    while ((key=measure_key(p,i=nonl(p,p->i),flags))) {
        p->i=i+1;
        flag=flags[key-1];
        add(d,args,measure_option(p,flag,list(d),i));
    }
    if (!flag) bad_field(p,lit("Expected a filter option"),i);
    if (measure_key(p,i,unused_keys)==UNUSED_PROPERTY_KEY) {
        if (svrf_count(args)!=1 || (strcmp(flag,"AB") && strcmp(flag,"AG")))
            measure_issue(p,lit("PROPERTY requires a single AB or AG option"),i);
        p->i=i+1;
        V *props=list(d);
        do { add(d,props,filter_property(p,1)); }
        while (available(p,nonl(p,p->i),unused_keys,0));
        add(d,args,measure_option(p,"PROPERTY",props,i));
    }
    sides(p,args);
    i=nonl(p,p->i);
    if (measure_key(p,i,unused_keys)==DEVICES_KEY) add(d,args,selectors(p,i,"DEVICES",unused_keys));
}

void parse_lvs_devices(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    const char *const *reserved=side_keys;
    if (kind==LVS_FILTER) {
        filter(p,args);
        reserved=filter_keys;
    } else if (kind==LVS_UNUSED_OPTION) {
        unused_options(p,args);
        reserved=unused_keys;
    } else {
        if (kind==LVS_MAP_DEVICE) {
            add(p->d,args,selector(p,side_keys));
            add(p->d,args,selector(p,side_keys));
        } else device_type(p,args);
        sides(p,args);
    }
    size_t i=nonl(p,p->i);
    if (option_key(p,i,reserved) || at(p,i,"[") || has(p,i,F_COMPARISON_SYMBOLS))
        bad_field(p,join(p->d,lit("Unexpected option in "),lit(command)),i);
    size_t opening=kind==LVS_DEVICE_TYPE && i==p->i ? pin_opening(p,i) : SIZE_MAX;
    if (opening!=SIZE_MAX) {
        Parser view=*p;
        claim_pins(p,opening);
        measure_no_extra_field(&view,command);
        p->window=view.window;
        p->recovery_stop=view.recovery_stop;
    } else measure_no_extra_field(p,command);
}
