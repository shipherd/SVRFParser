#include "internal.h"

#define issue(d,n,k,msg) diagnostic(d,"semantic.lvs_device." k,lit(msg),SVRF_ERROR,svrf_value_span(n))

static Str name_text(const V *atom) {
    return svrf_text(svrf_field(atom,is_node(atom,N_StringLiteral) ? "value" : "name"));
}

static int index_of(Str key,const char *const words[]) {
    for (int i=0;words[i];i++) if (equals(key,words[i])) return i;
    return -1;
}

static void validate_type(Doc *d,const V *args) {
    static const char *const mos[]={
        "MOS","NMOS","PMOS","ENH","ENHANCEMENT","DEPL","DEPLETION",
        "LDDMOS","LDDNMOS","LDDPMOS","LDDENH","LDDENHANCEMENT","LDDDEPL","LDDDEPLETION",NULL
    };
    static const char *const mos_pins[]={"S","G","D","B",NULL};
    static const char *const bipolar_pins[]={"C","B","E","S",NULL};
    static const char *const pair_pins[]={"POS","NEG",NULL};
    const V *builtin=svrf_at(args,0);
    Str type=upper(d,name_text(builtin));
    const char *const *pins;
    if (index_of(type,mos)>=0) pins=mos_pins;
    else if (equals(type,"BIPOLAR")) pins=bipolar_pins;
    else if (equals(type,"CAPACITOR") || equals(type,"DIODE") || equals(type,"RESISTOR")) pins=pair_pins;
    else {
        issue(d,builtin,"builtin_type","Unknown built-in device type");
        return;
    }

    const V *block=NULL;
    for (size_t i=2;i<svrf_count(args);i++) {
        if (is_node(svrf_at(args,i),N_BracketExpr)) {
            block=svrf_at(args,i);
            break;
        }
    }
    if (!block) return;
    const V *items=svrf_field(block,"items");
    /* Required pins come first. An empty slot means the pin wasn't mapped. */
    int required=pins==pair_pins ? 2 : 3;
    Str users[4]={0};
    for (size_t i=0;i<svrf_count(items);i++) {
        const V *item=svrf_at(items,i);
        const V *pin=svrf_field(item,"builtin_pin"),*user=svrf_field(item,"user_pin");
        int k=index_of(upper(d,name_text(pin)),pins);
        if (k<0) {
            issue(d,pin,"unknown_pin","Invalid pin for this built-in type");
            return;
        }
        if (users[k].size) {
            issue(d,pin,"duplicate_pin","Repeated pin in device mapping");
            return;
        }
        Str key=upper(d,name_text(user));
        for (int j=0;pins[j];j++) {
            if (equal(users[j],key)) {
                issue(d,user,"duplicate_pin","Repeated pin in device mapping");
                return;
            }
        }
        users[k]=key;
    }
    for (int k=0;k<required;k++) {
        if (!users[k].size) {
            issue(d,block,"missing_pin","Missing required built-in pin mapping");
            return;
        }
    }
}

Str lvs_component_family(Str type) {
    static const char *const mos[]={"M","MN","MP","ME","MD","LDD","LDDN","LDDP","LDDE","LDDD",NULL};
    static const char *const other[]={"J","L","D","C","R","Q","V",NULL};
    if (index_of(type,mos)>=0) return lit("M");
    return index_of(type,other)>=0 ? type : lit("");
}

static void validate_map(Doc *d,const V *old,const V *target,int types,int subtypes) {
    const V *left=svrf_field(old,"component_subtype"),*right=svrf_field(target,"component_subtype");
    if (!left && !right) {
        issue(d,target,"missing_subtype","Specify at least one device subtype");
        return;
    }
    const V *from=svrf_field(old,"component_type"),*to=svrf_field(target,"component_type");
    Str a=name_text(from),b=name_text(to),x=upper(d,a),y=upper(d,b);
    Str family=lvs_component_family(x);
    if (!equal(family,lvs_component_family(y))) {
        issue(d,to,"incompatible_types","Incompatible device component types");
        return;
    }
    int same_type=types && !family.size ? equal(a,b) : equal(x,y);
    if (!same_type || !left || !right) return;
    a=name_text(left);
    b=name_text(right);
    if (subtypes ? equal(a,b) : equal(upper(d,a),upper(d,b)))
        issue(d,target,"identical_map","Device mapping must change the type or subtype");
}

void validate_device_types(Doc *d,V *n,int kind,int types,int subtypes) {
    const V *args=svrf_field(n,"arguments");
    if (kind==LVS_DEVICE_TYPE) validate_type(d,args);
    else if (kind==LVS_MAP_DEVICE) validate_map(d,svrf_at(args,0),svrf_at(args,1),types,subtypes);
}
