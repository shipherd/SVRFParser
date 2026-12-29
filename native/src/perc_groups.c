#include "layer_fields.h"
#include "pp_guards.h"
#include "typed_directives.h"

enum { GROUP_NAMES=1, REPORT_OPTIONS };
static const char *const reserved[]={
    "ALL","PARALLEL","SELECTTYPE","INFO","PATTERN","UNWAIVABLE",
    "INIT","REDUCTION","XFORM","INJECTION","SELECT",NULL
};
static const char *const flags[]={
    "ALL_NET_TYPE","BX","MIN_MAX_VOLTAGE_ONLY","NO_DEVICE_PIN","NO_NET_TYPE",
    "NO_NET_VOLTAGE","PREFER_NETS_FILTER","PRINT_TVF_WARNING","SHORT_NETS_FILTER",
    "SKIP_PASSED_CELL","SKIP_RESULT_PROPERTY","SKIP_WAIVED_RESULT","TRACK_RESULT_SUBTITLE",NULL
};

int perc_groups_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(keys,0)),"PERC")) return 0;
    Str second=svrf_text(svrf_at(keys,1));
    if (svrf_count(keys)==2 && equals(second,"GROUP")) return GROUP_NAMES;
    if (svrf_count(keys)==3 && equals(second,"REPORT") &&
        equals(svrf_text(svrf_at(keys,2)),"OPTION")) return REPORT_OPTIONS;
    return 0;
}

static int qualified(const Parser *p,size_t i) {
    size_t j=nonl(p,i+1);
    return at(p,j,":") || at(p,j,"::");
}

static int postfix(const Parser *p,size_t op) {
    if (op>=p->limit || p->t[op].tag!=T_ID || qualified(p,op) || field_definition(p,op)) return 0;
    size_t j=nonl(p,op+1);
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,j,by);
    if (at(p,op,"COPY")) return !can_expr(p,j) || field_definition(p,j);
    if (at(p,op,"NET") && j<p->limit && p->t[j].tag==T_STR)
        return layer_field_boundary(p,nonl(p,j+1),1);
    if (at(p,op,"WITH") && measure_key(p,j,width)) j=nonl(p,j+1);
    else if (!has(p,op,F_MEASUREMENT_OPS) && !at(p,op,"AND")) return 0;
    return has(p,j,F_COMPARISON_SYMBOLS);
}

/* A complete prefix operation owns its inputs, not the preceding procedure. */
static int prefix_operation(const Parser *p,size_t op) {
    if (op>=p->limit || !field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!has(p,right,F_MODIFIER_STARTERS) && !field_starts_statement(p,right)));
}

static int boundary(const Parser *p,size_t i,int group) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}") ||
        field_definition(p,i)) return 1;
    if (p->t[i].tag==T_ID && !qualified(p,i) && field_starts_statement(p,i)) return 1;
    Parser view=*p;
    view.i=i;
    if (!group) return next_layer_infix(&view);
    size_t end=measure_atom_end(p,i);
    if (end==SIZE_MAX) return 0;
    if (at(p,i,"(") && layer_field_boundary(p,i,0)) return 1;
    return postfix(p,end) || (next_layer_infix(&view) && !prefix_operation(p,end));
}

static void bad_field(Parser *p,size_t i,Str message,int group) {
    Parser view;
    statement_lookahead(p,&view);
    size_t end=i;
    while (end<view.limit && view.t[end].tag!=T_NL && !boundary(&view,end,group)) {
        if (at(&view,end,"[")) {
            size_t close=closing_bracket(&view,end);
            if (close<view.limit && view.t[close].a.line==view.t[end].a.line) end=close;
        } else if (group && at(&view,end,"(")) {
            size_t stop=measure_atom_end(&view,end);
            if (stop!=SIZE_MAX && view.t[stop-1].a.line==view.t[end].a.line) end=stop-1;
        } else if (group && part(&view,end)) {
            while ((at(&view,end+1,":") || at(&view,end+1,"::")) && part(&view,end+2)) end+=2;
        }
        end++;
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}

static void check_group_name(Parser *p,const Parser *view,size_t i) {
    /* Check before definition lookahead can join a dangling scope to the next row. */
    for (;;) {
        if (view->t[i].tag==T_STR && !closed_quoted_field(raw(view,i)))
            bad_field(p,i,lit("Unterminated PERC name"),1);
        size_t sep=nonl(view,i+1);
        if (!at(view,sep,":") && !at(view,sep,"::")) return;
        size_t next=nonl(view,sep+1);
        if (!part(view,next) ||
            ((next!=sep+1 || (view->t[i].b.byte==view->t[sep].a.byte &&
                              view->t[sep].b.byte!=view->t[next].a.byte)) && boundary(view,next,1)))
            bad_field(p,sep,lit("Expected a qualified PERC name"),1);
        i=next;
    }
}

static int wildcard(const Parser *p,size_t i) {
    return at(p,i,"*") || at(p,i,"?");
}

static V *perc_name(Parser *p,Parser *view,size_t i,int procedure) {
    size_t end=part(view,i) ? name_end(view,i) : i+1;
    if (qualified(view,end-1)) bad_field(p,i,lit("Expected a qualified PERC name"),0);
    if (end>i+1 && view->t[end-2].tag==T_NL && field_starts_statement(view,end-1)) {
        size_t sep=end-2;
        while (view->t[sep].tag==T_NL) sep--;
        bad_field(p,sep,lit("Expected a qualified PERC name"),0);
    }
    /* The lexer can split an unquoted wildcard from its procedure. */
    if (procedure && view->t[i].tag!=T_STR) {
        while (end<view->limit && view->t[end].a.byte==view->t[end-1].b.byte) {
            Str prev=raw(view,end-1);
            if (!wildcard(view,end) && !(prev.size && strchr("*?",prev.data[prev.size-1]) &&
                (view->t[end].tag==T_ID || view->t[end].tag==T_NUM))) break;
            end++;
        }
    }
    int quoted=0;
    for (size_t j=i;j<end;j++) if (view->t[j].tag==T_STR) quoted=1;
    claim_token(p,view,end-1);
    p->i=end;
    V *arg=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(p,i,end));
    field(arg,quoted ? "value" : "name",strv(p->d,pack(p,i,end,0,1,0)));
    return arg;
}

void parse_perc_groups(Parser *p,V *n,int kind,const char *command) {
    V *args=get(n,"arguments");
    Parser view;
    size_t i;
    int group=kind==GROUP_NAMES;
    for (;;) {
        i=field_peek(p,&view);
        if (group && part(&view,i)) check_group_name(p,&view,i);
        if (boundary(&view,i,group)) break;
        int key=kind==REPORT_OPTIONS && !qualified(&view,i) ? measure_key(&view,i,flags) : 0;
        int procedure=kind==GROUP_NAMES && svrf_count(args);
        if (key) {
            claim_token(p,&view,i);
            p->i=i+1;
            add(p->d,args,measure_option(p,flags[key-1],list(p->d),i));
        } else if ((part(&view,i) && !(kind==REPORT_OPTIONS && view.t[i].tag==T_NUM)) ||
                   (procedure && wildcard(&view,i))) {
            add(p->d,args,perc_name(p,&view,i,procedure));
        } else bad_field(p,i,join(p->d,lit("Unexpected field in "),lit(command)),group);
    }
}

static void invalid(Doc *d,const V *site,const char *message) {
    diagnostic(d,"semantic.directive.invalid_value",lit(message),SVRF_ERROR,svrf_value_span(site));
}

static Str name_text(const V *arg) {
    return svrf_text(svrf_field(arg,is_node(arg,N_TraceName) ? "name" : "value"));
}

static const char *name_issue(Str s,int procedure) {
    if (!s.size || (procedure && (memchr(s.data,'*',s.size) || memchr(s.data,'?',s.size))))
        return "Expected a nonempty literal PERC name";
    if (!procedure)
        for (int i=0;reserved[i];i++) if (raw_word_is(s,reserved[i])) return "Reserved PERC group name";
    return NULL;
}

/* Adjacent entries are opposing settings for one report section. */
static int setting(const V *arg) {
    static const char *const pairs[]={"ALL_NET_TYPE","NO_NET_TYPE","MIN_MAX_VOLTAGE_ONLY","NO_NET_VOLTAGE"};
    if (!is_node(arg,N_GeometryOption)) return -1;
    Str key=svrf_text(svrf_field(arg,"kind"));
    for (int i=0;i<4;i++) if (equals(key,pairs[i])) return i;
    return -1;
}

static void conflict(Doc *d,const V *arg) {
    diagnostic(d,"semantic.directive.invalid_value",lit("Conflicting PERC report options"),
               d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(arg));
}

void validate_perc_groups(Doc *d,V *n,int kind) {
    const V *args=svrf_field(n,"arguments");
    size_t count=svrf_count(args);
    if (count<(kind==REPORT_OPTIONS ? 1u : 2u)) {
        const char *msg=kind==REPORT_OPTIONS ? "Expected a PERC report option" :
                                              "Expected a PERC group name and a procedure";
        diagnostic(d,"semantic.directive.missing_argument",lit(msg),SVRF_ERROR,svrf_node_span(n));
        return;
    }
    int seen[4]={0};
    Str group={0};
    for (size_t i=0;i<count;i++) {
        const V *arg=svrf_at(args,i);
        if (kind==REPORT_OPTIONS) {
            if (!is_node(arg,N_GeometryOption)) invalid(d,arg,"Unknown PERC report option");
            int key=setting(arg);
            if (key<0) continue;
            if (!seen[key] && seen[key^1]) conflict(d,arg);
            seen[key]=1;
        } else {
            Str s=name_text(arg);
            const char *message=name_issue(s,i!=0);
            if (message) invalid(d,arg,message);
            else if (!i) group=s;
            else if (equal(s,group)) invalid(d,arg,"PERC group and procedure names must differ");
        }
    }
}

typedef struct GroupRow {
    struct GroupRow *next;
    const V *args;
    PPRegion *region;
} GroupRow;

typedef struct LoadRow {
    struct LoadRow *next;
    V *node;
    PPRegion *region;
} LoadRow;

typedef struct {
    PPIndex *guards;
    PPPath *options[4];
    GroupRow *first,*last;
    LoadRow *loads,*last_load;
    size_t fields;
} PercState;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    (void)certain;
    PercState *state=ctx;
    if (is_node(n,N_PercLoad)) {
        LoadRow *row=alloc_mem(d,sizeof(*row));
        *row=(LoadRow){.node=n,.region=region};
        if (state->last_load) state->last_load->next=row;
        else state->loads=row;
        state->last_load=row;
        return;
    }
    if (!is_node(n,N_Directive)) return;
    int kind=perc_groups_head(n);
    if (!kind) return;
    const V *args=svrf_field(n,"arguments");
    if (kind==REPORT_OPTIONS) {
        const V *local[4]={0};
        for (size_t i=0;i<svrf_count(args);i++) {
            const V *arg=svrf_at(args,i);
            int key=setting(arg);
            if (key>=0 && !local[key]) local[key]=arg;
        }
        for (int key=0;key<4;key++) {
            if (!local[key]) continue;
            /* Only paths where this flag is new can acquire a conflict. */
            if (!local[key^1] && pp_coverage_excluding(state->guards,state->options[key^1],
                                                      state->options[key],region))
                conflict(d,local[key]);
            pp_remember(state->guards,&state->options[key],region);
        }
    } else if (svrf_count(args)>=2) {
        GroupRow *row=alloc_mem(d,sizeof(*row));
        *row=(GroupRow){.args=args,.region=region};
        if (state->last) state->last->next=row;
        else state->first=row;
        state->last=row;
        state->fields+=svrf_count(args);
    }
}

typedef struct NameEntry {
    struct NameEntry *next;
    Str name;
    PPPath *groups,*procedures;
} NameEntry;

typedef struct Procedure {
    struct Procedure *next;
    Str name;
    PPRegion *region;
    int direct;
} Procedure;

typedef struct {
    Procedure **buckets;
    size_t count;
    int any;
} Selection;

static int selected_on(PPIndex *guards,Selection *s,Str name,PPRegion *owner,int direct) {
    PPPath *matches=NULL;
    for (Procedure *p=s->buckets[str_hash(name)%s->count];p;p=p->next)
        if ((!direct || p->direct) && equal(name,p->name)) pp_remember(guards,&matches,p->region);
    return pp_coverage(guards,matches,owner);
}

static void select_name(Doc *d,Selection *s,Str name,PPRegion *region,int direct) {
    Procedure **slot=s->buckets+str_hash(name)%s->count;
    Procedure *entry=alloc_mem(d,sizeof(*entry));
    *entry=(Procedure){*slot,name,region,direct};
    *slot=entry;
    s->any=1;
}

static void check_selection(Doc *d,PercState *state,LoadRow *load) {
    PPIndex *guards=state->guards;
    PPFieldFrame first={NULL,get(load->node,"body"),0,load->region},*stack=&first;
    PPPath *selectors=NULL,*typed=NULL,*info=NULL;
    PPRegion *owner;
    V *item;
    int patterns=0;
    Selection selected={.count=svrf_count(first.items)+32};
    selected.buckets=alloc_array(d,selected.count,sizeof(*selected.buckets));
    memset(selected.buckets,0,selected.count*sizeof(*selected.buckets));
    while ((item=pp_next_field(guards,&stack,&owner))) {
        if (is_node(item,N_Directive)) {
            V *words=get(item,"keywords");
            Str key=svrf_text(svrf_at(words,0));
            if (equals(key,"SELECT")) pp_remember(guards,&selectors,owner);
            else if (equals(key,"PATTERN")) patterns=1;
            else if (equals(key,"SELECTTYPE")) {
                Str mode=svrf_text(svrf_at(words,1));
                pp_remember(guards,&typed,owner);
                if (equals(mode,"INFO")) pp_remember(guards,&info,owner);
                else if (!equals(mode,"UNWAIVABLE")) invalid(d,item,"Expected INFO or UNWAIVABLE");
            }
            continue;
        }
        int group=is_node(item,N_PercGroup);
        if (!group && !is_node(item,N_StringLiteral)) continue;
        V *items=group ? get(item,"items") : NULL;
        size_t count=group ? svrf_count(items) : 1;
        if (!count) {
            result_config_note(d,item,"semantic.directive.missing_argument","Expected a PERC procedure in parentheses",1);
            return;
        }
        for (size_t i=0;i<count;i++) {
            V *site=group ? (V *)svrf_at(items,i) : item;
            Str name=name_text(site);
            if (!name.size) { invalid(d,site,"Expected a nonempty PERC procedure"); return; }
            int checking=pp_reachable(typed,owner);
            if (checking) {
                if (!selected.any || pp_coverage(guards,info,owner)!=2) continue;
            } else {
                if (pp_coverage(guards,selectors,owner)!=2) continue;
                /* Overlapping groups are legal. Direct selectors must be unique. */
                int level=selected_on(guards,&selected,name,owner,1);
                if (level) result_config_note(d,site,"semantic.perc.duplicate_selection",
                    "Procedure already selected in this PERC LOAD",level==2);
                select_name(d,&selected,name,owner,1);
            }
            int membership=2,expanded=0;
            for (GroupRow *row=state->first;row;row=row->next) {
                if (!equal(name,name_text(svrf_at(row->args,0)))) continue;
                PPRegion *active=pp_intersect(guards,owner,row->region);
                if (!active) continue;
                expanded=1;
                for (size_t j=1;j<svrf_count(row->args);j++) {
                    Str member=name_text(svrf_at(row->args,j));
                    if (checking) {
                        int level=selected_on(guards,&selected,member,active,0);
                        if (level<membership) membership=level;
                    } else select_name(d,&selected,member,active,0);
                }
            }
            if (checking && !expanded) membership=selected_on(guards,&selected,name,owner,0);
            if (membership<2) result_config_note(d,site,"semantic.perc.unselected_procedure",
                                                "INFO requires a selected procedure",!membership);
        }
    }
    if (!patterns && !selected.any)
        result_config_note(d,load->node,"semantic.directive.missing_argument","Expected SELECT and a PERC procedure",1);
}

void check_perc_groups(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    PercState state={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&state);
    for (LoadRow *load=state.loads;load;load=load->next) check_selection(d,&state,load);
    if (state.first==state.last) return;
    NameEntry **buckets=alloc_array(d,state.fields,sizeof(*buckets));
    memset(buckets,0,state.fields*sizeof(*buckets));
    for (GroupRow *row=state.first;row;row=row->next) {
        Str group=name_text(svrf_at(row->args,0));
        for (size_t i=0;i<svrf_count(row->args);i++) {
            const V *arg=svrf_at(row->args,i);
            Str s=name_text(arg);
            if (name_issue(s,i!=0) || (i && equal(s,group))) continue;
            NameEntry **bucket=buckets+str_hash(s)%state.fields;
            NameEntry *entry=*bucket;
            while (entry && !equal(entry->name,s)) entry=entry->next;
            if (!entry) {
                entry=alloc_mem(d,sizeof(*entry));
                *entry=(NameEntry){.next=*bucket,.name=s};
                *bucket=entry;
            }
            if (!i && pp_reachable(entry->groups,row->region)) invalid(d,arg,"Duplicate PERC group name");
            else if (pp_reachable(i ? entry->groups : entry->procedures,row->region))
                invalid(d,arg,"PERC group and procedure names must differ");
            pp_remember(guards,i ? &entry->procedures : &entry->groups,row->region);
        }
    }
}
