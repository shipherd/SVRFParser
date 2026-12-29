#include "typed_directives.h"

typedef struct {
    PPIndex *guards;
    PPProviders compare,layout,source;
    PPPath *seen;
    size_t paths;
} Patterns;

static int pattern_path(V *n) {
    const V *words=get(n,"keywords"),*args=get(n,"arguments");
    if (svrf_count(words)!=3 || !equals(svrf_text(svrf_at(words,0)),"PERC") ||
        !equals(svrf_text(svrf_at(words,1)),"PATTERN") || !equals(svrf_text(svrf_at(words,2)),"PATH") ||
        svrf_count(args)!=1) return 0;
    /* The dictionary reports bad filenames. Only valid declarations supply a path. */
    const V *file=svrf_at(args,0);
    return svrf_typeof(file)==SVRF_STRING && svrf_text(file).size;
}

static int sensitive(const V *args) {
    static const char *const fields[]={"NAMES","TYPES","SUBTYPES","VALUES"};
    size_t count=svrf_count(args),i=0;
    Str first=svrf_text(svrf_at(args,0));
    if (equals(first,"YES")) return count==1;
    if (!equals(first,"NAMES") && !equals(first,"TYPES")) return 0;
    /* Ignore invalid or out-of-order comparison selectors. */
    for (size_t j=0;j<sizeof(fields)/sizeof(*fields) && i<count;j++)
        if (equals(svrf_text(svrf_at(args,i)),fields[j])) i++;
    return i==count;
}

typedef struct { PPPath path; V *site; } LoadPattern;

static void check_load(Doc *d,V *load,PPIndex *guards,PPRegion *region) {
    PPFieldFrame first={NULL,get(load,"body"),0,region},*stack=&first;
    PPPath *patterns=NULL,**tail=&patterns,*selected=NULL,*names=NULL;
    PPRegion *owner;
    V *item;
    while ((item=pp_next_field(guards,&stack,&owner))) {
        /* Selector names can spell keywords. Only clause nodes introduce fields. */
        Str key=is_node(item,N_Directive) ? svrf_text(svrf_at(get(item,"keywords"),0)) : (Str){0};
        int level;
        if (equals(key,"SELECT")) {
            pp_remember(guards,&selected,owner);
        } else if (equals(key,"PATTERN")) {
            V *file=(V *)svrf_at(get(item,"arguments"),0);
            if ((level=pp_coverage(guards,selected,owner))!=0)
                result_config_note(d,item,"semantic.directive.argument_shape","PATTERN must precede SELECT",level==2);
            else if ((level=pp_coverage(guards,patterns,owner))!=0)
                result_config_note(d,item,"semantic.directive.duplicate","Only one PATTERN is allowed per PERC LOAD",level==2);
            else if (!file)
                result_config_note(d,item,"semantic.directive.missing_argument","Expected a pattern filename",1);
            else if (!svrf_text(get(file,"value")).size)
                result_config_note(d,file,"semantic.directive.invalid_value","Expected a nonempty pattern filename",1);
            else {
                LoadPattern *entry=alloc_mem(d,sizeof(*entry));
                *entry=(LoadPattern){.path={.region=owner},.site=item};
                *tail=&entry->path;
                tail=&entry->path.next;
            }
        } else if (patterns && (level=pp_coverage_excluding(guards,patterns,selected,owner))!=0) {
            result_config_note(d,item,"semantic.directive.argument_shape","Expected SELECT after the pattern filename",level==2);
            return;
        } else if (patterns && equals(key,"SELECTTYPE")) {
            level=pp_coverage_excluding(guards,patterns,names,owner);
            if (level) {
                result_config_note(d,item,"semantic.directive.missing_argument","Expected a procedure before SELECTTYPE",level==2);
                return;
            }
        } else if (patterns && (is_node(item,N_PercGroup) ||
                                (is_node(item,N_StringLiteral) && svrf_text(get(item,"value")).size))) {
            pp_remember(guards,&names,owner);
        }
    }
    for (PPPath *path=patterns;path;path=path->next) {
        int level=pp_coverage(guards,names,path->region);
        if (level!=2) result_config_note(d,((LoadPattern *)path)->site,"semantic.directive.missing_argument",
                                         "Expected SELECT with a procedure after PATTERN",!level);
    }
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Patterns *c=ctx;
    if (is_node(n,N_PercLoad)) {
        check_load(d,n,c->guards,region);
        return;
    }
    if (!is_node(n,N_Directive)) return;
    PPProviders *control;
    if (pattern_path(n)) {
        c->paths++;
        return;
    }
    if (lvs_compare_case_head(n)) {
        if (!sensitive(get(n,"arguments"))) return;
        control=&c->compare;
    } else {
        if (svrf_count(get(n,"arguments"))) return;
        unsigned flags=trace_case_flags(n);
        if (flags&(1u<<TRACE_LAYOUT_CASE)) control=&c->layout;
        else if (flags&(1u<<TRACE_SOURCE_CASE)) control=&c->source;
        else return;
    }
    pp_remember(c->guards,&control->possible,region);
    if (certain) pp_remember(c->guards,&control->certain,region);
}

static int both_inputs_possible(Patterns *c,PPRegion *region) {
    for (PPPath *p=c->layout.possible;p;p=p->next)
        if (pp_compatible(p->region,region) &&
            pp_coverage_within(c->guards,c->source.possible,region,p->region)) return 1;
    return 0;
}

static void check_path(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || !pattern_path(n)) return;
    Patterns *c=ctx;
    if (certain) {
        int level=pp_coverage(c->guards,c->seen,region);
        if (level) result_config_note(d,n,"semantic.directive.duplicate",
                                      "PERC PATTERN PATH may be specified only once",level==2);
        pp_remember(c->guards,&c->seen,region);
    }
    if (!pp_coverage_excluding(c->guards,c->compare.possible,c->layout.certain,region) &&
        !pp_coverage_excluding(c->guards,c->compare.possible,c->source.certain,region)) return;
    int definite=certain && pp_coverage(c->guards,c->compare.certain,region)==2 && !both_inputs_possible(c,region);
    result_config_note(d,n,"semantic.perc.pattern_case_required",
                       "Case-sensitive PERC pattern matching requires LAYOUT CASE YES and SOURCE CASE YES",definite);
}

void check_perc_pattern(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Patterns c={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    if (c.paths>1 || (c.paths && c.compare.possible))
        pp_visit_configuration(d,statements,guards,root,check_path,&c);
}
