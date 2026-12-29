#include "measurement_fields.h"
#include "typed_directives.h"

static const char *const directions[]={"HORIZONTAL","VERTICAL","REFERENCE",NULL};

int pex_bias_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==4 && equals(svrf_text(svrf_at(words,0)),"PEX") &&
           equals(svrf_text(svrf_at(words,1)),"BIAS") &&
           equals(svrf_text(svrf_at(words,2)),"PREFERRED") &&
           equals(svrf_text(svrf_at(words,3)),"DIRECTION");
}

static size_t local_name_end(const Parser *p,size_t i) {
    size_t end=i+1;
    while ((at(p,end,":") || at(p,end,"::")) && part(p,end+1)) {
        if (p->t[end-1].b.byte==p->t[end].a.byte && p->t[end].b.byte!=p->t[end+1].a.byte) break;
        end+=2;
    }
    return end;
}

static int boundary(const Parser *p,size_t i,int target) {
    if (i>=p->limit) return 1;
    Tag tag=p->t[i].tag;
    if (tag==T_END || tag==T_PP || tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && p->t[end].tag==T_ID && has(p,end,F_INFIX_BP) && !at(p,end,"BY") &&
               !at(p,end+1,":") && !at(p,end+1,"::") && !field_definition(p,end);
    }
    if (!part(p,i)) return 0;
    size_t end=local_name_end(p,i);
    if (at(p,end,":") || at(p,end,"::")) return 0;
    if (field_definition(p,i) || (tag==T_ID && end==i+1 && field_starts_statement(p,i))) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return 0;
    /* Only the target can be immediately followed by a complete prefix operation. */
    if (!target || !field_starts_statement(p,end)) return 1;
    size_t right=measure_atom_end(p,nonl(p,end+1));
    return right>=p->limit || !can_expr(p,right) || field_definition(p,right) || field_starts_statement(p,right);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end,0)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
            else if (end==i) {
                p->i=i;
                reject_bracket_field(p,lit("A calibrated name"));
            }
        } else if (part(p,end)) end=local_name_end(p,end)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *calibrated_name(Parser *p,int target) {
    size_t i=nonl(p,p->i);
    size_t end=i<p->limit && (p->t[i].tag==T_ID || p->t[i].tag==T_STR) ? local_name_end(p,i) : i;
    if (end!=i && (at(p,end,":") || at(p,end,"::")))
        issue(p,end,"Incomplete qualified name in PEX BIAS PREFERRED DIRECTION");
    if (end==i || measure_key(p,i,directions) || boundary(p,i,target))
        issue(p,i,target ? "Expected a calibrated target name in PEX BIAS PREFERRED DIRECTION" :
                           "Expected a calibrated reference name in PEX BIAS PREFERRED DIRECTION");
    for (size_t j=i;j<end;j+=2) {
        Str word=raw(p,j);
        if (p->t[j].tag==T_STR && !closed_quoted_field(word)) issue(p,j,"Unterminated calibrated name");
        if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size)) issue(p,j,"Quote wildcard names");
    }
    p->i=end;
    if (p->t[i].tag==T_STR && end==i+1)
        return measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,i)),i);
    return measure_item(p,N_TraceName,"name",strv(p->d,pack(p,i,end,0,0,0)),i);
}

void parse_pex_bias(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    size_t i=nonl(p,p->i);
    int direction=measure_key(p,i,directions);
    if (!direction || boundary(p,i,0))
        issue(p,i,"Expected HORIZONTAL, VERTICAL or REFERENCE in PEX BIAS PREFERRED DIRECTION");
    p->i=i+1;
    V *args=get(n,"arguments"),*values=list(p->d);
    if (at(p,i,"REFERENCE")) add(p->d,values,calibrated_name(p,0));
    add(p->d,args,measure_option(p,directions[direction-1],values,i));
    add(p->d,args,calibrated_name(p,1));
    i=nonl(p,p->i);
    if (!boundary(p,i,0)) issue(p,i,"Unexpected field after PEX BIAS PREFERRED DIRECTION");
    p->window=outer;
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_StringLiteral) ? "value" : "name"));
}

static void validate_name(Doc *d,const V *arg) {
    if (arg && !name_text(arg).size)
        diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty calibrated name"),
                   SVRF_ERROR,svrf_node_span(arg));
}

void validate_pex_bias(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    validate_name(d,svrf_at(svrf_field(svrf_at(args,0),"arguments"),0));
    validate_name(d,svrf_at(args,1));
}

typedef struct Target {
    struct Target *next;
    Str name;
    PPPath *owners;
} Target;

typedef struct {
    PPIndex *guards;
    Target **buckets;
    size_t capacity;
} Settings;

static void check_target(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !pex_bias_head(n)) return;
    Settings *s=ctx;
    V *target=(V *)svrf_at(get(n,"arguments"),1);
    Str name=upper(d,name_text(target));
    if (!name.size) return;
    Target **slot=s->buckets+str_hash(name)%s->capacity;
    Target *entry=*slot;
    while (entry && !equal(entry->name,name)) entry=entry->next;
    if (!entry) {
        entry=alloc_mem(d,sizeof(*entry));
        *entry=(Target){.next=*slot,.name=name};
        *slot=entry;
    }
    int level=pp_coverage(s->guards,entry->owners,region);
    if (level) result_config_note(d,target,"semantic.pex.duplicate_bias_direction",
                                  "Repeated bias direction for calibrated layer",level==2);
    pp_remember(s->guards,&entry->owners,region);
}

void check_pex_bias(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings settings={.guards=guards,.capacity=svrf_count(statements)+64};
    settings.buckets=alloc_array(d,settings.capacity,sizeof(*settings.buckets));
    memset(settings.buckets,0,settings.capacity*sizeof(*settings.buckets));
    pp_visit_configuration(d,statements,guards,root,check_target,&settings);
}
