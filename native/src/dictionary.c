#include "typed_directives.h"
#include "measurement_fields.h"

static const ManualCommand trie[]={
#include "dictionary.inc"
};
static const ManualCommand recovery[]={
#include "recovery_heads.inc"
};
enum { GUARD_SUFFIX=1, GUARD_PATH=2, GUARD_PREFIX=4, GUARD_REQUIRED=8, GUARD_READER=16 };
static const unsigned char guards[sizeof(trie)/sizeof(*trie)]={
#include "command_guards.inc"
};
#include "expression_heads.inc"
#include "single_settings.inc"

#include "scalar_clauses.inc"
static int compare(Str s,const char *word,size_t n);
const char *drawn_check(Str op) {
    static const char *const names[]={
#include "drawn_checks.inc"
    };
    if (op.size<6 || memcmp(op.data,"DRAWN ",6)) return NULL;
    for (size_t i=0;i<sizeof(names)/sizeof(*names);i++)
        if (equals(op,names[i])) return names[i];
    return NULL;
}

ConnectivityDependency connectivity_dependency(Str op) {
    static const struct { const char *op; ConnectivityDependency kind; } kinds[]={
#include "connectivity_ops.inc"
    };
    size_t lo=0,hi=sizeof(kinds)/sizeof(*kinds);
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2; int cmp=compare(op,kinds[mid].op,strlen(kinds[mid].op));
        if (!cmp) return kinds[mid].kind;
        if (cmp<0) hi=mid; else lo=mid+1;
    }
    return CD_NONE;
}
const ScalarGrammar *scalar_grammar(Str name) {
    for (size_t i=0;i<sizeof(scalar_grammars)/sizeof(*scalar_grammars);i++)
        if (equals(name,scalar_grammars[i].name)) return scalar_grammars+i;
    return NULL;
}

static int compare(Str s,const char *word,size_t n) {
    size_t i;
    for (i=0;i<s.size && i<n;i++) {
        unsigned char c=(unsigned char)s.data[i];
        if (c>='a' && c<='z') c=(unsigned char)(c-'a'+'A');
        if (c!=(unsigned char)word[i]) return (int)c-(unsigned char)word[i];
    }
    return s.size<n ? -1 : s.size!=n;
}
static const ManualCommand *step_in(const ManualCommand *table,const ManualCommand *m,Str word) {
    size_t lo=m->first,hi=lo+m->count;
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2;
        int c=compare(word,table[mid].word,strlen(table[mid].word));
        if (!c) return table+mid;
        if (c<0) hi=mid; else lo=mid+1;
    }
    return NULL;
}
static const ManualCommand *step(const ManualCommand *m,Str word) {
    return step_in(trie,m,word);
}
static const OperationSpec operation_specs[]={
#include "operations.inc"
};
typedef struct { const char *word; unsigned first,count; const OperationSpec *spec; } OperationHead;
static const OperationHead operation_heads[]={
#include "operation_heads.inc"
};
const OperationSpec *operation_at(const Parser *p,size_t a,size_t *end) {
    const OperationHead *branch=operation_heads;
    const OperationSpec *found=NULL;
    size_t i=a,stop=a+1;
    while (branch->count) {
        i=nonl(p,i);
        if (i>=p->limit) break;
        const Token *t=p->t+i;
        /* Match at(): aliases use the canonical word, unknowns use raw ASCII. */
        if (t->tag!=T_ID && t->tag!=T_SYM && t->tag!=T_PP) break;
        Str text=t->word ? (Str){0} : raw(p,i);
        size_t lo=branch->first,hi=lo+branch->count;
        branch=NULL;
        while (lo<hi) {
            size_t mid=lo+(hi-lo)/2;
            const char *key=operation_heads[mid].word;
            int cmp=t->word ? strcmp(t->word->text,key) : compare(text,key,strlen(key));
            if (!cmp) { branch=operation_heads+mid; break; }
            if (cmp<0) hi=mid; else lo=mid+1;
        }
        if (!branch) break;
        i++;
        if (branch->spec) { found=branch->spec; stop=i; }
    }
    *end=stop;
    return found;
}
/* An exact command index, not the longest prefix accepted by manual_at. */
size_t manual_head_index(const V *keywords) {
    const ManualCommand *m=trie;
    for (size_t i=0;i<svrf_count(keywords);i++) {
        m=step(m,svrf_text(svrf_at(keywords,i)));
        if (!m) return 0;
    }
    return (size_t)(m-trie);
}
const ExprHead *expression_head(const Parser *p,size_t i,size_t *end) {
    const ExprHead *branch=expr_trie,*found=NULL;
    size_t prev=i;
    *end=i;
    if (i>=p->limit || !p->t[i].word) return NULL;
    while (branch->count && i<p->limit && p->t[i].tag==T_ID) {
        Str word=p->t[i].word ? lit(p->t[i].word->text) : raw(p,i);
        size_t lo=branch->first,hi=lo+branch->count;
        branch=NULL;
        while (lo<hi) {
            size_t mid=lo+(hi-lo)/2;
            int c=compare(word,expr_trie[mid].word,strlen(expr_trie[mid].word));
            if (!c) { branch=expr_trie+mid; break; }
            if (c<0) hi=mid; else lo=mid+1;
        }
        if (!branch || (i>prev && (at(p,nonl(p,name_end(p,i)),"=")||rule_brace(p,i)!=SIZE_MAX))) break;
        if (branch->name) { found=branch; *end=i+1; }
        prev=i+1; i=nonl(p,prev);
    }
    return found;
}
size_t dfm_control_suffix(const Parser *p,size_t i) {
    const ManualCommand *m=step(trie,lit("DFM"));
    for (i=nonl(p,i);m && i<p->limit && p->t[i].tag==T_ID;i=nonl(p,i+1)) {
        const ManualCommand *next=p->t[i].word ? step(m,lit(p->t[i].word->text)) : NULL;
        m=next ? next : step(m,raw(p,i));
        if (m && m->name) return (guards[m-trie] & GUARD_SUFFIX) ? i : SIZE_MAX;
    }
    return SIZE_MAX;
}
int directive_infix(const Parser *p,size_t i,int plain) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER","ANGLE",NULL};
    Parser view=*p;
    view.i=i;
    if (next_layer_infix(&view)) return 1;
    if (!part(p,i)) return 0;
    size_t op=name_end(p,i);
    if ((!plain && op==i+1) || !measure_key(p,op,measures)) return 0;
    size_t comparison=nonl(p,op+1);
    if (!has(p,comparison,F_COMPARISON_SYMBOLS)) return 0;
    size_t rhs=nonl(p,comparison+1);
    return can_expr(p,rhs) && !field_definition(p,rhs);
}
static int prefix_boundary(const Parser *p,size_t end) {
    if (end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_NL || p->t[end].tag==T_PP ||
        p->t[end].tag==T_AT || at(p,end,"}") || field_definition(p,end) ||
        (at(p,end,"(") && infix_line(p,end))) return 1;
    if (directive_infix(p,end,0)) return 1;
    size_t sep=nonl(p,end+1);
    if (p->t[end].tag==T_ID && (at(p,sep,":") || at(p,sep,"::") || compact_field_end(p,end,1)>end+1)) return 0;
    return field_starts_statement(p,end);
}
int ends_command_prefix(const Parser *p,size_t end) {
    if (prefix_boundary(p,end)) return 1;
    /* A group can also be the input of MERGE or COPY. Resolve those heads first. */
    if (!at(p,end,"(") || measure_atom_end(p,end)==SIZE_MAX) return 0;
    size_t i=end;
    while (at(p,i,"(")) i=nonl(p,i+1);
    return directive_infix(p,i,1) || ((has(p,i,PREFIX_FLAGS) || at(p,i,"WITH") || at(p,i,"NOT")) &&
        (part(p,i+1) || at(p,i+1,"(")));
}
const ManualCommand *incomplete_at(const Parser *p,size_t i,size_t *end) {
    const ManualCommand *m=recovery,*found=NULL,*alternative=NULL;
    size_t previous=0,tail=0;
    for (;m->count && i<p->limit && p->t[i].tag==T_ID;i=nonl(p,i+1)) {
        const ManualCommand *next=p->t[i].word ? step_in(recovery,m,lit(p->t[i].word->text)) : NULL;
        m=next ? next : step_in(recovery,m,raw(p,i));
        if (!m || field_definition(p,i)) break;
        if (found && !alternative && manual_at(p,i,&tail)) {
            if (found->route!=M_PREFIX) break;
            alternative=found;
            previous=*end;
        }
        size_t sep=nonl(p,i+1);
        if (at(p,sep,":") || at(p,sep,"::")) {
            /* Keep the shorter prefix only for a qualified operation input. */
            return found && found->route==M_PREFIX && prefix_boundary(p,i) ? found : NULL;
        }
        if (m->name) { found=m; *end=i+1; }
    }
    /* A singular spelling with two names is not a typed probe/pad pair. */
    if (found && !strcmp(found->name,"PERC LDL PROBE PAD") && *end==i && i+2<p->limit && at(p,i,"LAYER") &&
        p->t[i+1].tag==T_ID && p->t[i+2].tag==T_ID && !prefix_boundary(p,i+1) && !prefix_boundary(p,i+2))
        return NULL;
    if (alternative && !field_definition(p,nonl(p,*end)) && (tail>*end || !prefix_boundary(p,*end))) {
        *end=previous;
        return alternative;
    }
    return found;
}
static int qualified_suffix(const Parser *p,size_t sep) {
    size_t k=nonl(p,sep+1);
    if (!part(p,k)) return 0;
    if (p->t[sep].b.byte==p->t[k].a.byte || p->t[k].tag!=T_ID || field_definition(p,k)) return 1;
    return !step(trie,spelling(p,k));
}
const ManualCommand *manual_at(const Parser *p,size_t i,size_t *end) {
    const ManualCommand *m=trie,*result=NULL;
    while (i<p->limit && p->t[i].tag==T_ID && m->count) {
        const ManualCommand *next=p->t[i].word ? step(m,lit(p->t[i].word->text)) : NULL;
        m=next ? next : step(m,raw(p,i));
        if (!m) break;
        size_t j=nonl(p,i+1);
        if (m->name) {
            unsigned guard=guards[m-trie];
            if ((guard & GUARD_SUFFIX) && (at(p,j,"=") || at(p,j,"{") ||
                ((at(p,j,":") || at(p,j,"::")) && (!(guard & GUARD_REQUIRED) || qualified_suffix(p,j))) ||
                ((guard & GUARD_PATH) && (at(p,i+1,"/") || at(p,i+1,"\\") || at(p,i+1,"-") || at(p,i+1,"*")) &&
                 p->t[i].b.byte==p->t[i+1].a.byte))) break;
            result=m; *end=i+1;
        }
        int file_prefix=result && (result->route==M_FILENAME || !strcmp(result->name,"PEX REPORT") ||
                                   (m==result && !strcmp(result->name,"PEX NETLIST")));
        if (result && j<p->limit && p->t[j].tag==T_ID &&
            (file_prefix || (guards[result-trie] & GUARD_PREFIX))) {
            size_t k=nonl(p,j+1);
            if (at(p,k,"=") || at(p,k,"{") || at(p,k,":") || at(p,k,"::")) break;
            if (file_prefix && m==result && k==j+1 && compact_field_end(p,j,1)>k) break;
        }
        if (j>i+1 && (at(p,j+1,"=")||at(p,j+1,"{") ||
            ((at(p,j+1,":") || at(p,j+1,"::")) && field_definition(p,j)))) {
            const ManualCommand *tail=step(m,spelling(p,j));
            if (!tail || !(guards[tail-trie]&GUARD_READER)) break;
        }
        i=j;
    }
    return result;
}
const ManualCommand *selector_command_at(const Parser *p,size_t i,size_t *end) {
    const ManualCommand *hit=manual_at(p,i,end);
    if (hit) {
        /* LAYOUT can be a mode before TEXT DEPTH, not the start of LAYOUT TEXT. */
        size_t stop;
        const ManualCommand *tail=manual_at(p,nonl(p,i+1),&stop);
        if (tail && stop>*end && tail->route!=M_NONE && tail->route!=M_OPERATION) return NULL;
    }
    return hit;
}
static Str item(const V *keys,const V *args,size_t i) {
    size_t nk=svrf_count(keys);
    const V *v=i<nk ? svrf_at(keys,i) : svrf_at(args,i-nk);
    return svrf_typeof(v)==SVRF_STRING && !((const Atom *)v)->quoted ? svrf_text(v) : (Str){0};
}
enum { EXACT=1, PREFIX=2, LENGTH=4 };
static int forms(const ManualCommand *m,const V *keys,const V *args,size_t skip,Str next) {
    const char *s=m->forms;
    int result=0;
    size_t actual=svrf_count(keys)+svrf_count(args)-skip,n=actual+(next.size!=0);
    if (!s) return 0;
    for (;;) {
        size_t j=0; int good=1;
        while (*s && *s!=';') {
            const char *word=s;
            while (*s && *s!=';' && *s!=' ') s++;
            if (j<n && compare(j==actual ? next : item(keys,args,skip+j),word,(size_t)(s-word))) good=0;
            j++; if (*s==' ') s++;
        }
        if (j==n) result|=LENGTH;
        if (good && j>=n) result|=PREFIX;
        if (good && j==n) return result|EXACT;
        if (!*s) return result;
        s++;
    }
}
int manual_option(const ManualCommand *m,const V *args,Str next) {
    return (forms(m,NULL,args,0,next)&PREFIX)!=0;
}
typedef struct { const char *group; size_t n; const char *words[3]; } DefaultOption;
static const DefaultOption default_options[]={
#include "defaults.inc"
};
static Str default_word(const V *args,size_t i,Str next,int quoted) {
    return i==svrf_count(args) ? (quoted ? (Str){0} : next) : item(NULL,args,i);
}
static int match_defaults(const V *args,Str next,int quoted,int partial,int *target,int *change) {
    size_t n=svrf_count(args)+(partial!=0),start=1,i,k,j;
    const char *group;
    unsigned char good[4]={0},setting[4]={0};
    Str first=default_word(args,0,next,quoted);
    if (equals(first,"RDB")) {
        Str second=n>1 ? default_word(args,1,next,quoted) : (Str){0};
        if (equals(second,"GDS") || equals(second,"OASIS")) {
            group="LAYOUT"; start=2; if (target) *target=equals(second,"GDS") ? 1 : 2;
        }
        else group="RDB";
    } else if (equals(first,"FILL")) group="FILL";
    else if (equals(first,"DV")) group="DV";
    else return 0;
    if (n==start) return partial;
    good[n%4]=1;
    for (i=n;i-- > start;) {
        good[i%4]=0;
        for (k=0;k<sizeof(default_options)/sizeof(*default_options);k++) {
            const DefaultOption *o=default_options+k;
            if (strcmp(group,o->group) || (i+o->n>n ? !partial : !good[(i+o->n)%4])) continue;
            for (j=0;j<o->n && i+j<n;j++)
                if (*o->words[j]!='*' && !equals(default_word(args,i+j,next,quoted),o->words[j])) break;
            if (j==o->n || i+j==n) {
                good[i%4]=1;
                if (change && equals(first,"RDB")) {
                    setting[i%4]=setting[(i+o->n)%4];
                    if (!setting[i%4]) {
                        if (!strcmp(o->words[0],"NOFILE")) setting[i%4]=RDB_NO_FILE;
                        else if (!strcmp(o->words[0],"FILE"))
                            setting[i%4]=start==1 && equals(default_word(args,i+1,next,quoted),"NULL") ? RDB_NULL : RDB_FILE;
                    }
                }
                break;
            }
        }
    }
    if (change) *change=setting[start%4];
    return good[start%4];
}
int defaults_match(const V *args,Str next,int quoted,int partial) {
    return match_defaults(args,next,quoted,partial,NULL,NULL);
}
int defaults_file_change(const V *args,int *target) {
    int change=0; *target=0;
    return match_defaults(args,(Str){0},0,0,target,&change) ? change : 0;
}
static int version_id(Str s) {
    /* vYYYY.D_build.patch: the last two components have arbitrary digit counts. */
    if (s.size<11 || s.data[0]!='v') return 0;
    const char separators[]="._.";
    size_t i=1;
    for (size_t part=0;part<4;part++) {
        size_t start=i;
        while (i<s.size && s.data[i]>='0' && s.data[i]<='9') i++;
        if (i==start || (!part && i-start!=4) || (part==1 && i-start!=1)) return 0;
        if (part<3 && (i==s.size || s.data[i++]!=separators[part])) return 0;
    }
    return i==s.size;
}

static int valid_quoted_operand(const char *name,const V *arg) {
    if (svrf_typeof(arg)!=SVRF_STRING || !((const Atom *)arg)->quoted) return 0;
    Str s=svrf_text(arg);
    if (!strcmp(name,"SVRF VERSION")) return version_id(s);
    if (!strcmp(name,"SVRF MESSAGE") || !strcmp(name,"SVRF ERROR")) return 1;
    for (size_t i=0;i<s.size;i++)
        if (!strchr(" \t\r\n\v\f",s.data[i])) return 1;
    return 0;
}

static const ManualCommand *node_command(const V *keys,const V *args,size_t *end) {
    size_t i,n=svrf_count(keys)+svrf_count(args);
    const ManualCommand *m=trie,*last=NULL;
    for (i=0;i<n && m->count;i++) {
        m=step(m,item(keys,args,i)); if (!m) break;
        if (m->name) { last=m; *end=i+1; }
    }
    return last;
}

int manual_validate(Doc *d,V *v) {
    const V *keys=get(v,"keywords"),*args=get(v,"arguments");
    size_t n=svrf_count(keys)+svrf_count(args),end=0,before=d->nd;
    const ManualCommand *last=node_command(keys,args,&end);
    if (last && end>svrf_count(keys) && end<n && (equals(item(keys,args,end),":") || equals(item(keys,args,end),"::")))
        return 0;
    if (!last) {
        const ManualCommand *m=recovery;
        for (size_t i=0;m && i<svrf_count(keys);i++)
            m=step_in(recovery,m,svrf_text(svrf_at(keys,i)));
        if (m && m->name && (!svrf_count(args) || !strcmp(m->name,"LVS NETLIST") || !strcmp(m->name,"UNIT") ||
                             (m->route!=M_PREFIX && strcmp(m->name,"LVS SPICE"))))
            diagnostic(d,m->min_args && !svrf_count(args) ? "semantic.directive.missing_argument" :
                       "semantic.directive.invalid_value",join(d,lit("Incomplete or invalid command: "),lit(m->name)),
                       SVRF_ERROR,svrf_node_span(v));
        return 0;
    }
    if (n-end<last->min_args) {
        diagnostic(d,"semantic.directive.missing_argument",join(d,lit("Missing arguments for "),lit(last->name)),
                   SVRF_ERROR,svrf_node_span(v));
    } else if (last->route==M_QUOTED) {
        if (n-end!=1)
            diagnostic(d,"semantic.directive.argument_shape",lit("Expected exactly one quoted string"),
                       SVRF_ERROR,svrf_node_span(v));
        else {
            const V *arg=svrf_at(args,svrf_count(args)-1);
            if (!valid_quoted_operand(last->name,arg))
                diagnostic(d,"semantic.directive.invalid_value",!strcmp(last->name,"SVRF VERSION") ?
                           lit("Expected a quoted version like v2020.1_2.3") :
                           join(d,lit("Expected a quoted string for "),lit(last->name)),
                           SVRF_ERROR,svrf_value_span(arg));
        }
    } else if (last->route==M_FILENAME) {
        if (n-end!=1)
            diagnostic(d,"semantic.directive.argument_shape",lit("Expected exactly one filename"),SVRF_ERROR,svrf_node_span(v));
        else {
            const V *arg=svrf_at(args,svrf_count(args)-1);
            if (svrf_typeof(arg)!=SVRF_STRING || !svrf_text(arg).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty filename"),SVRF_ERROR,svrf_value_span(arg));
        }
    } else if (!strcmp(last->name,"DFM DEFAULTS") && !defaults_match(args,(Str){0},0,0)) {
        diagnostic(d,"semantic.directive.invalid_value",lit("Invalid options for DFM DEFAULTS"),SVRF_ERROR,svrf_node_span(v));
    } else if (last->forms) {
        int ok=forms(last,keys,args,end,(Str){0});
        if (!(ok&EXACT)) diagnostic(d,end==n ? "semantic.directive.missing_argument" :
                    ok&LENGTH ? "semantic.directive.invalid_value" : "semantic.directive.argument_shape",
                    join(d,lit("Invalid arguments for "),lit(last->name)),SVRF_ERROR,svrf_node_span(v));
    }
    return (setting_ids[last-trie] || !strcmp(last->name,"TITLE")) && before==d->nd;
}

typedef struct {
    PPIndex *guards;
    ReadPrecision read;
    void *ctx;
    PPPath *seen[SINGLE_SETTING_COUNT+PREC_RESULTS+1];
} SingleSettings;

static void check_setting(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive)) return;
    const V *keys=get(n,"keywords"),*args=get(n,"arguments");
    size_t end=0;
    const ManualCommand *cmd=node_command(keys,args,&end);
    if (!cmd) return;
    SingleSettings *settings=ctx;
    size_t id=setting_ids[cmd-trie];
    int precision=precision_head(keys);
    /* An invalid declaration must not suppress the first valid setting. */
    if (precision) {
        if (settings->read(settings->ctx,n,region)==0) return;
        id=SINGLE_SETTING_COUNT+(size_t)precision;
    } else if (!strcmp(cmd->name,"TITLE")) {
        if (svrf_count(args)!=1) return;
        id=SINGLE_SETTING_COUNT+PREC_RESULTS+1;
    } else if (!id) return;
    else if (cmd->route==M_FILENAME) {
        if (svrf_count(keys)+svrf_count(args)!=end+1 || !svrf_text(svrf_at(args,0)).size) return;
    } else if (!(forms(cmd,keys,args,end,(Str){0})&EXACT)) return;
    PPPath **seen=&settings->seen[id-1];
    int level=pp_coverage(settings->guards,*seen,region);
    if (level)
        diagnostic(d,precision==PREC_RESULTS ? "semantic.results.duplicate" : "semantic.directive.duplicate",
                   join(d,lit(cmd->name),lit(" may be specified only once")),
                   level==2 || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_node_span(n));
    pp_remember(settings->guards,seen,region);
}

void check_single_settings(Doc *d,V *statements,PPIndex *index,PPRegion *root,ReadPrecision read,void *ctx) {
    SingleSettings settings={index,read,ctx,{NULL}};
    pp_visit_configuration(d,statements,index,root,check_setting,&settings);
}
