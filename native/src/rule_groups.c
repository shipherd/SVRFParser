#include "internal.h"

int closed_quoted_field(Str r) {
    if (r.size<2 || r.data[r.size-1]!=r.data[0]) return 0;
    size_t last=r.size-1,k=last;
    while (k && r.data[k-1]=='\\') k--;
    return (last-k)%2==0;
}

/* GROUP strings may end at EOL. Keep their source spans, but give the
   formatter and regex delimiter check an explicitly closed spelling. */
static Str group_spelling(Parser *p,Span span,size_t last) {
    Str field_text=svrf_source(p->d,span);
    if (p->t[last].tag!=T_STR) return field_text;
    Str tail=raw(p,last);
    if (closed_quoted_field(tail)) return field_text;
    size_t i=tail.size;
    while (i && tail.data[i-1]=='\\') i--;
    if ((tail.size-i)%2) field_text=join(p->d,field_text,lit("\\"));
    return join(p->d,field_text,sub(tail,0,1));
}

V *rule_group(Parser *p,size_t start) {
    Doc *d=p->d; V *group=node(d,N_Group,range(p,start,start+1)),*members=list(d);
    int first=1; size_t i;
    field(group,"members",members);
    while ((i=nonl(p,p->i))<p->limit) {
        size_t end=group_field_end(p,i);
        if (end==i) break;
        Span span=range(p,i,end);
        V *value=spelled_str(d,pack(p,i,end,0,1,1),group_spelling(p,span,end-1),span,p->t[i].tag==T_STR && i+1==end);
        if (first) field(group,"name",value); else add(d,members,value);
        p->i=end; first=0;
    }
    if (first) { p->recovery_stop=p->limit; syntax_at(p,start,lit("GROUP requires a name")); }
    return group;
}

static int numeric_field(Str raw) {
    const unsigned char *s=(const unsigned char *)raw.data;
    size_t n=raw.size,i=n && (s[0]=='+' || s[0]=='-'),start=i;
    while (i<n && digit_(s[i])) i++;
    int digits=i>start;
    if (i<n && s[i]=='.') {
        start=++i;
        while (i<n && digit_(s[i])) i++;
        if (i>start) digits=1;
    }
    if (!digits) return 0;
    if (i<n && (s[i]=='E' || s[i]=='e')) {
        i++;
        if (i<n && (s[i]=='+' || s[i]=='-')) i++;
        start=i;
        while (i<n && digit_(s[i])) i++;
        if (i==start) return 0;
    }
    return i==n;
}

static int needs_quotes(const V *v) {
    /* Only standalone conflicts count, not every word in a multiword command. */
    static const char *const conflicts[]={
        "AND","BY","INSIDE","NET","OUT","OUTSIDE","TOUCH","XOR","IN","ORNET",
        "ABUT","ACUTE","ANGLED","COIN","COINCIDENT","CONNECTED","CORNER","DIRECT","ENCLOSURE",
        "EXTERNAL","INTERNAL","INTERSECTING","NOTCH","OBTUSE","OPPOSITE","OVERLAP","PARA","PARALLEL",
        "PERP","PERPENDICULAR","PROJ","PROJECTING","REGION","SINGULAR","SPACE","SQUARE",
        "ATTACH","CONNECT","DEV","DEVICE","DISCONNECT","GROUP","INCLUDE","LAYER","SCONNECT","TRACE","VARIABLE",
        "DRC","ERC","LAYOUT","LVS","PERC","PEX","SOURCE","SVRF","TVF","UNIT","VIRTUAL",
        "CAPACITANCE","DBCLASSIFY","DEANGLE","EXCLUDE","EXTEND","FLAG","FLATTEN","FRACTURE","FRINGE",
        "HCELL","INDUCTANCE","LABEL","LITHO","MAGNIFY","MASK","MEASURE","OFFGRID","OPCBIAS","OPCLINEEND",
        "OPCSBAR","PARASITIC","PINS","POLYGON","PORT","PORTS","PRECISION","RESISTANCE","RESOLUTION",
        "ROTATE","SBAR","SNAP","SRAF_FILL","STEP","TEXT","TITLE","TOPEX"
    };
    if (((const Atom *)v)->quoted) return 0;
    Str spelling=((const SpelledAtom *)v)->spelling;
    if (!spelling.size || !alpha_((unsigned char)spelling.data[0])) return numeric_field(spelling);
    const Word *word=lookup(spelling);
    if (word && (word->flags&F_EXPR_STARTER) && raw_word_is(spelling,word->text)) return 1;
    for (size_t i=0;i<sizeof(conflicts)/sizeof(*conflicts);i++)
        if (raw_word_is(spelling,conflicts[i])) return 1;
    return 0;
}

/* Decide only literal prefixes, without evaluating arbitrary regular expressions. */
static Str group_prefix(const V *field) {
    Str text=svrf_text(field);
    if (!((const Atom *)field)->quoted || text.size<4 || text.data[0]!='/') return lit("");
    size_t i=text.data[1]=='^' ? 2 : 1, end=text.size;
    if (text.data[end-1]=='$') end--;
    if (end<=i+2 || memcmp(text.data+end-2,".*",2)) return lit("");
    for (size_t j=i;j<end-2;j++) {
        char c=text.data[j];
        if (!(c=='_' || (c>='A' && c<='Z') || (c>='a' && c<='z') || (c>='0' && c<='9'))) return lit("");
    }
    return sub(text,i,end-2);
}

static int possible_rule_name(Str name,Str folded) {
    /* The original case of a rule name may be unavailable. */
    for (size_t i=0;i+folded.size<=name.size;i++) {
        size_t j=0;
        for (;j<folded.size;j++) {
            char c=name.data[i+j];
            if (c>='a' && c<='z') c=(char)(c-'a'+'A');
            if (c!=folded.data[j]) break;
        }
        if (j==folded.size) return 1;
    }
    return 0;
}

void check_group_targets(Doc *d,V *statements) {
    size_t n=svrf_count(statements),groups=0;
    for (size_t i=0;i<n;i++) {
        const V *node=svrf_at(statements,i);
        if (is_node(node,N_IfDef) || is_node(node,N_Include) || is_node(node,N_DMacro) ||
            is_node(node,N_MacroCall) || is_node(node,N_EncryptedBlock) || is_node(node,N_TvfScript)) return;
        if (is_node(node,N_Group)) groups++;
    }
    if (groups<2) return;
    for (size_t i=0;i<n;i++) {
        const V *group=svrf_at(statements,i);
        if (!is_node(group,N_Group)) continue;
        const V *members=svrf_field(group,"members");
        for (size_t j=0;j<svrf_count(members);j++) {
            const V *field=svrf_at(members,j);
            Str prefix=group_prefix(field);
            if (!prefix.size) continue;
            int target=0,possible=0;
            Str folded=upper(d,prefix);
            for (size_t k=0;k<n && !possible;k++) {
                const V *other=svrf_at(statements,k);
                if (other==group) continue;
                if (is_node(other,N_Group)) {
                    const V *name=svrf_field(other,"name");
                    Str raw=((const Atom *)name)->quoted ? svrf_text(name) : ((const SpelledAtom *)name)->spelling;
                    if (raw.size>=prefix.size && !memcmp(raw.data,prefix.data,prefix.size)) target=1;
                } else if (is_node(other,N_RuleCheckBlock)) {
                    possible=possible_rule_name(svrf_text(svrf_field(other,"name")),folded);
                }
            }
            if (target && !possible)
                diagnostic(d,"semantic.group.pattern_target",lit("A pattern cannot select another group"),
                           SVRF_ERROR,svrf_value_span(field));
        }
    }
}

void validate_group_fields(Doc *d,V *group,int regex_mode) {
    V *members=get(group,"members"),*name=get(group,"name");
    if (!svrf_text(name).size)
        diagnostic(d,"semantic.group.name",lit("Expected a nonempty group name"),SVRF_ERROR,svrf_value_span(name));
    else if (needs_quotes(name))
        diagnostic(d,"semantic.group.name",lit("Quote a numeric or reserved group name"),SVRF_ERROR,svrf_value_span(name));
    if (!svrf_count(members))
        diagnostic(d,"semantic.group.empty",lit("Group has no members"),SVRF_ERROR,svrf_value_span(group));
    for (size_t i=0;i<svrf_count(members);i++) {
        const V *v=svrf_at(members,i); Str s=svrf_text(v);
        if (!s.size) {
            diagnostic(d,"semantic.group.member",lit("Expected a nonempty group member"),SVRF_ERROR,svrf_value_span(v));
            continue;
        }
        if (needs_quotes(v)) {
            diagnostic(d,"semantic.group.member",lit("Quote a numeric or reserved group member"),SVRF_ERROR,svrf_value_span(v));
            continue;
        }
        if (!regex_mode) continue;
        const char *code=NULL,*message=NULL;
        if (s.size>=2 && s.data[0]=='!' && s.data[1]=='/') {
            code="semantic.group.regex_negation"; message="Negation is not supported for GROUP regular expressions";
        } else if (s.data[0]=='/') {
            if (!((const Atom *)v)->quoted) {
                code="semantic.group.regex_quoted"; message="A GROUP regular expression must be quoted";
            } else {
                Str spelling=((const SpelledAtom *)v)->spelling;
                Str body=sub(spelling,1,spelling.size-1);
                size_t end=body.size;
                while (end && strchr("gimsuxy",body.data[end-1])) end--;
                if (end>1 && body.data[end-1]=='/') {
                    size_t j=end-1;
                    while (j && body.data[j-1]=='\\') j--;
                    if ((end-1-j)%2==0) {
                        code="semantic.group.regex_delimiter"; message="Omit the trailing regex delimiter and flags";
                    }
                }
            }
        }
        if (code) diagnostic(d,code,lit(message),regex_mode==2 || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(v));
    }
}
