#include "layer_fields.h"
#include "typed_directives.h"

static int check_set(Str source);

int drc_recon_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    size_t count=svrf_count(words);
    if ((count!=4 && count!=6) || !equals(svrf_text(svrf_at(words,0)),"DRC") ||
        !equals(svrf_text(svrf_at(words,1)),"RECON") || !equals(svrf_text(svrf_at(words,3)),"CHECK")) return 0;
    Str action=svrf_text(svrf_at(words,2));
    if (!equals(action,"ADD") && !equals(action,"REMOVE")) return 0;
    if (count==4) return SELECT_NAMES;
    return equals(svrf_text(svrf_at(words,4)),"BY") && equals(svrf_text(svrf_at(words,5)),"LAYER") ?
           SELECT_LAYERS : 0;
}

static size_t field_end(const Parser *p,size_t i) {
    /* Scan the qualified base before a compact pattern, as for check ordering. */
    size_t base=part(p,i) ? layer_field_end(p,i) : i+1;
    size_t end=group_field_end(p,base-1);
    if (end==i) return at(p,i,"{") || layer_field_boundary(p,i,1) ? SIZE_MAX : i;
    if (at(p,end-1,":") || at(p,end-1,"::")) return end;
    int boundary=end==base ? layer_field_boundary(p,i,1) : field_definition(p,i);
    return boundary ? SIZE_MAX : end;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i,tail;
    while ((tail=field_end(p,end))!=SIZE_MAX) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) tail=close+1;
        } else if (at(p,end,"(")) {
            size_t stop=measure_atom_end(p,end);
            if (stop!=SIZE_MAX) tail=stop;
        }
        end=nonl(p,tail>end ? tail : end+1);
    }
    p->window.ceiling=p->limit;
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

void parse_drc_recon(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    Doc *d=p->d;
    V *args=get(n,"arguments");
    size_t by=nonl(p,p->i);
    if (kind==SELECT_NAMES && at(p,by,"BY")) {
        size_t i=nonl(p,by+1);
        if (at(p,i,"LAYER") && (at(p,i+1,":") || at(p,i+1,"::")) &&
            p->t[i].b.byte!=p->t[i+1].a.byte && !field_definition(p,i))
            issue(p,i+1,"Unexpected qualifier after BY LAYER");
    }
    for (;;) {
        size_t i=nonl(p,p->i),end=field_end(p,i);
        if (end==SIZE_MAX) return;
        size_t j=i;
        while (j<end && at(p,j,".")) j++;
        if (j==end) issue(p,i,"Expected a RECON selection name");
        if (at(p,end-1,":") || at(p,end-1,"::"))
            issue(p,end-1,"Incomplete qualified RECON name");
        for (;j<end;j++)
            if (p->t[j].tag==T_STR && !closed_quoted_field(raw(p,j)))
                issue(p,j,"Unterminated quoted selection name");
        int layer=kind==SELECT_LAYERS && !(p->t[i].tag==T_STR && end==i+1);
        int sign=(at(p,i,"-") || at(p,i,"+")) && end==i+2 && p->t[i+1].tag==T_NUM;
        if (layer && (sign || (end==i+1 && p->t[i].tag==T_NUM))) {
            p->i=i+(size_t)sign;
            V *value=scalar(p);
            if (sign && at(p,i,"-")) value=numv(d,join(d,lit("-"),svrf_text(value)));
            add(d,args,measure_item(p,N_NumberLiteral,"value",value,i));
        } else {
            p->i=end;
            Str text=pack(p,i,end,0,1,layer);
            Span span=range(p,i,end);
            /* Quoting a predefined set turns it into an ordinary check name. */
            V *value;
            if (layer) value=spelled_str(d,text,pack(p,i,end,0,0,0),span,0);
            else if (kind==SELECT_NAMES && check_set(svrf_source(d,span))) value=spelled_str(d,text,text,span,0);
            else value=strv(d,text);
            add(d,args,measure_item(p,layer ? N_LayerRef : N_StringLiteral,layer ? "name" : "value",value,i));
        }
    }
}

void validate_drc_recon(Doc *d,V *n,int kind) {
    /* BY LAYER uses validate_selection with the scope's selection_original callback. */
    if (kind==SELECT_NAMES) validate_selection(d,n,kind,NULL,NULL);
}

typedef struct CheckName {
    struct CheckName *next;
    Str name;
    PPPath *selected,*unselected;
} CheckName;

typedef struct Use {
    struct Use *next;
    V *args;
    PPRegion *region;
} Use;

typedef struct {
    PPIndex *guards;
    PPPath *limits;
    CheckName **table;
    size_t size;
    Use *uses;
    int open;
} Selection;

static int exact(Str name) {
    for (size_t i=0;i<name.size;i++) if (strchr("*?$/",name.data[i])) return 0;
    return name.size!=0;
}

static int check_set(Str source) {
    static const char *const sets[]={"RECON_DEFAULT","RECON_DENSITY","RECON_OFFGRID","RECON_CONNECT",
                                     "RECON_DV","RECON_MP","RECON_PM",NULL};
    for (size_t i=0;sets[i];i++) if (raw_word_is(source,sets[i])) return 1;
    return 0;
}

static CheckName *lookup_name(Doc *d,Selection *s,Str name,int create) {
    Str key=upper(d,name);
    CheckName **slot=s->table+str_hash(key)%s->size;
    for (CheckName *item=*slot;item;item=item->next) if (equal(item->name,key)) return item;
    if (!create) return NULL;
    CheckName *item=alloc_mem(d,sizeof(*item));
    *item=(CheckName){.next=*slot,.name=key};
    *slot=item;
    return item;
}

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    Selection *s=ctx;
    if (s->open) return;
    if (is_node(n,N_Group) || is_node(n,N_Include) || is_node(n,N_MacroCall) ||
        is_node(n,N_EncryptedBlock) || is_node(n,N_TvfScript)) {
        s->open=1;
        return;
    }
    if (!is_node(n,N_Directive)) return;
    V *args=get(n,"arguments"),*words=get(n,"keywords");
    if (drc_recon_head(n)==SELECT_NAMES && certain && s->table) {
        Use *use=alloc_mem(d,sizeof(*use));
        *use=(Use){s->uses,args,region};
        s->uses=use;
        return;
    }
    if (!equals(svrf_text(svrf_at(words,0)),"DRC")) return;
    int kind=selection_head(n),select=equals(svrf_text(svrf_at(words,1)),"SELECT");
    if (kind==SELECT_LAYERS && select) s->open=1;
    if (kind!=SELECT_NAMES) return;
    if (!certain || !svrf_count(args)) { s->open=1; return; }
    if (!s->table) { s->size+=svrf_count(args); return; }
    if (select) pp_remember(s->guards,&s->limits,region);
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *arg=svrf_at(args,i);
        Str name=svrf_text(svrf_field(arg,"value")),source=svrf_source(d,svrf_node_span(arg));
        /* An ordinary selector split at a qualifier cannot prove exclusion. */
        if (!exact(name) || (source.size && (source.data[0]==':' || source.data[source.size-1]==':'))) {
            s->open=1;
            return;
        }
        CheckName *item=lookup_name(d,s,name,1);
        pp_remember(s->guards,select ? &item->selected : &item->unselected,region);
    }
}

void check_drc_recon(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Selection s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&s);
    if (s.open || !s.size) return;
    s.table=alloc_array(d,s.size,sizeof(*s.table));
    memset(s.table,0,s.size*sizeof(*s.table));
    pp_visit_configuration(d,statements,guards,root,collect,&s);
    if (s.open) return;
    for (Use *use=s.uses;use;use=use->next) {
        for (size_t i=0;i<svrf_count(use->args);i++) {
            V *arg=(V *)svrf_at(use->args,i);
            Str name=svrf_text(get(arg,"value"));
            /* Quoted and qualified names are not predefined check sets. */
            if (!exact(name) || check_set(svrf_source(d,svrf_node_span(arg)))) continue;
            CheckName *item=lookup_name(d,&s,name,0);
            int level=pp_coverage_excluding(guards,s.limits,item ? item->selected : NULL,use->region);
            int excluded=item ? pp_coverage(guards,item->unselected,use->region) : 0;
            if (level || excluded)
                result_config_note(d,arg,"semantic.drc_recon.not_selected","RECON requires a selected DRC check",
                                   level==2 || excluded==2);
        }
    }
}
