#include "measurement_fields.h"
#include "typed_directives.h"

enum {
    K_YES=1, K_NO, K_BY, K_CELL, K_HCELL, K_LAYER, K_ALSO, K_CONTACTS, K_UNMERGED,
    K_ACCUMULATE, K_PRIMARY, K_ALL, K_FLAT, K_NAME
};
static const char *const keys[]={
    "YES","NO","BY","CELL","HCELL","LAYER","ALSO","CONTACTS","UNMERGED",
    "ACCUMULATE","PRIMARY","ALL","FLAT","NAME",NULL
};

int lvs_isolate_shorts_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    return svrf_count(words)==3 && equals(svrf_text(svrf_at(words,0)),"LVS") &&
           equals(svrf_text(svrf_at(words,1)),"ISOLATE") && equals(svrf_text(svrf_at(words,2)),"SHORTS");
}

static int infix_at(const Parser *p,size_t i) {
    Parser view=*p;
    view.i=i;
    return next_layer_infix(&view);
}

static int boundary(const Parser *p,size_t i) {
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}"))
        return 1;
    if (at(p,i,"(")) {
        size_t end=measure_atom_end(p,i);
        return end<p->limit && has(p,end,F_INFIX_BP) && !at(p,end,"BY") && !at(p,end+1,":") &&
               !at(p,end+1,"::") && !field_definition(p,end);
    }
    return field_definition(p,i) || infix_at(p,i) ||
           (p->t[i].tag==T_ID && !at(p,i+1,":") && !at(p,i+1,"::") && field_starts_statement(p,i));
}

static int key(const Parser *p,size_t i) {
    int k=measure_key(p,i,keys);
    return k && !infix_at(p,i) ? k : 0;
}

static int grouping(const Parser *p,size_t i) {
    int k=key(p,i);
    if (k==K_CELL) return k;
    if (k!=K_HCELL && k!=K_LAYER) return 0;
    /* A declaration or mapping after a dangling BY belongs to the next statement. */
    size_t j=nonl(p,i+1);
    if (!part(p,j) || p->t[j].tag==T_NUM) return k;
    size_t end=nonl(p,name_end(p,j));
    if (k==K_LAYER) {
        static const char *const commands[]={"MAP","DIRECTORY","RESOLUTION",NULL};
        int command=measure_key(p,j,commands);
        if (command==3 && part(p,end) && p->t[end].tag!=T_NUM) return 0;
        if (boundary(p,j)) return k;
        if (command==1 || command==2 || (end<p->limit && p->t[end].tag==T_NUM && !boundary(p,end))) return 0;
    } else if (!measure_key(p,j,keys) && !boundary(p,j) && part(p,end) && p->t[end].tag!=T_NUM && !boundary(p,end)) {
        return 0;
    }
    return k;
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    while (!boundary(p,end)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            if (close<p->limit) end=close;
        } else if (measure_key(p,end,keys)==K_BY) {
            size_t target=nonl(p,end+1);
            if (grouping(p,target)) end=target;
        } else if (part(p,end) || at(p,end,"?")) end=compact_field_end(p,end,0)-1;
        end=nonl(p,end+1);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static void flag(Parser *p,V *args,const char *kind,size_t start,size_t end) {
    p->i=end;
    add(p->d,args,measure_option(p,kind,list(p->d),start));
}

static size_t output_options(Parser *p,V *args) {
    unsigned seen=0;
    for (;;) {
        size_t i=nonl(p,p->i),end=i+1;
        int k=key(p,i),slot=k;
        const char *kind;
        if (k==K_BY) {
            size_t j=nonl(p,end);
            int group=grouping(p,j);
            if (!group) issue(p,j,"Expected CELL, HCELL or LAYER after BY");
            slot=group==K_LAYER ? K_LAYER : K_CELL;
            end=j+1;
            j=nonl(p,end);
            int also=key(p,j)==K_ALSO;
            if (also) end=j+1;
            if (group==K_LAYER) kind=also ? "BY LAYER ALSO" : "BY LAYER";
            else if (group==K_HCELL) kind=also ? "BY HCELL ALSO" : "BY HCELL";
            else kind=also ? "BY CELL ALSO" : "BY CELL";
        } else if (k==K_NO) {
            size_t j=nonl(p,end);
            if (key(p,j)!=K_CONTACTS) issue(p,j,"Expected CONTACTS after NO");
            kind="NO CONTACTS";
            end=j+1;
        } else if (k==K_UNMERGED || k==K_ACCUMULATE) kind=keys[k-1];
        else return i;
        if (seen & (1u<<slot)) issue(p,i,"Repeated or conflicting short isolation option");
        seen|=1u<<slot;
        flag(p,args,kind,i,end);
    }
}

static V *text_filter(Parser *p,size_t i) {
    int negated=at(p,i,"!");
    size_t j=negated ? nonl(p,i+1) : i;
    if (key(p,j)!=K_NAME) issue(p,j,"Expected NAME in short isolation filter");
    p->i=j+1;
    V *names=list(p->d);
    j=nonl(p,p->i);
    for (;;) {
        /* A keyword at the start of a compact hierarchical name is literal. */
        int path=at(p,j+1,"/") && p->t[j].tag==T_ID && p->t[j].b.byte==p->t[j+1].a.byte;
        if (!path && (boundary(p,j) || measure_key(p,j,keys))) break;
        if (p->t[j].tag==T_STR) {
            p->i=j+1;
            add(p->d,names,measure_item(p,N_StringLiteral,"value",strv(p->d,spelling(p,j)),j));
        } else if (part(p,j) || at(p,j,"?")) {
            size_t end=compact_field_end(p,j,0);
            if (at(p,end-1,":") || at(p,end-1,"::") || at(p,end-1,"/"))
                issue(p,end-1,"Incomplete text name");
            for (size_t t=j;t<end;t++)
                if (at(p,t,"*") || at(p,t,"+") || at(p,t,"~"))
                    issue(p,j,"Quote special characters in a text name");
            p->i=end;
            add(p->d,names,measure_item(p,N_TraceName,"name",strv(p->d,pack(p,j,end,0,0,0)),j));
        } else issue(p,j,"Expected a text name");
        j=nonl(p,p->i);
    }
    if (!svrf_count(names)) issue(p,j,"Expected a text name after NAME");
    return measure_option(p,negated ? "!NAME" : "NAME",names,i);
}

void parse_lvs_isolate_shorts(Parser *p,V *n,int kind,const char *command) {
    (void)kind;
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    int mode=key(p,i);
    if (mode!=K_YES && mode!=K_NO) issue(p,i,"Expected YES or NO in LVS ISOLATE SHORTS");
    flag(p,args,keys[mode-1],i,i+1);
    if (mode==K_YES) {
        i=output_options(p,args);
        int k=key(p,i);
        if (k==K_FLAT) flag(p,args,"FLAT",i,i+1);
        else if (k==K_CELL) {
            size_t j=nonl(p,i+1);
            int scope=key(p,j);
            if (scope!=K_PRIMARY && scope!=K_ALL) issue(p,j,"Expected PRIMARY or ALL after CELL");
            flag(p,args,scope==K_PRIMARY ? "CELL PRIMARY" : "CELL ALL",i,j+1);
            i=nonl(p,p->i);
            if (at(p,i,"&&") || at(p,i,"||")) {
                flag(p,args,at(p,i,"&&") ? "&&" : "||",i,i+1);
                add(p->d,args,text_filter(p,nonl(p,p->i)));
            }
        }
    }
    i=nonl(p,p->i);
    if (!boundary(p,i)) issue(p,i,"Unexpected field after LVS ISOLATE SHORTS");
    p->window=outer;
}

void validate_lvs_isolate_shorts(Doc *d,V *n,int kind) {
    (void)kind;
    const V *args=get(n,"arguments");
    int accumulate=0;
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *option=svrf_at(args,i),*names=svrf_field(option,"arguments");
        Str key_name=svrf_text(svrf_field(option,"kind"));
        if (equals(key_name,"ACCUMULATE")) accumulate=1;
        if (accumulate && equals(key_name,"FLAT"))
            diagnostic(d,"semantic.directive.argument_shape",lit("FLAT conflicts with ACCUMULATE"),
                       SVRF_ERROR,svrf_value_span(option));
        for (size_t j=0;j<svrf_count(names);j++) {
            const V *name=svrf_at(names,j);
            if (is_node(name,N_StringLiteral) && !svrf_text(svrf_field(name,"value")).size)
                diagnostic(d,"semantic.directive.invalid_value",lit("Expected a nonempty text name"),
                           SVRF_ERROR,svrf_value_span(name));
        }
    }
}

typedef struct {
    PPIndex *guards;
    PPPath *seen,*nongeometric,*other;
} Settings;

static void collect(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!is_node(n,N_Directive)) return;
    Settings *s=ctx;
    if (result_control(n)==RC_LAYOUT_SYSTEM) {
        int netlist=certain && layout_system_setting(NULL,n)==LF_NON_DRC;
        pp_remember(s->guards,netlist ? &s->nongeometric : &s->other,region);
    } else if (certain && lvs_isolate_shorts_head(n)) {
        int level=pp_coverage(s->guards,s->seen,region);
        if (level) result_config_note(d,n,"semantic.lvs_isolate_shorts.duplicate","Repeated LVS ISOLATE SHORTS",level==2);
        pp_remember(s->guards,&s->seen,region);
    }
}

static void check_layout(Doc *d,V *n,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(n,N_Directive) || !lvs_isolate_shorts_head(n)) return;
    V *mode=(V *)svrf_at(get(n,"arguments"),0);
    if (!equals(svrf_text(get(mode,"kind")),"YES")) return;
    Settings *s=ctx;
    int level=pp_coverage_excluding(s->guards,s->nongeometric,s->other,region);
    if (level) result_config_note(d,mode,"semantic.lvs_isolate_shorts.layout",
                                  "Short isolation requires a geometric layout",level==2);
}

void check_lvs_isolate_shorts(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Settings s={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&s);
    if (s.nongeometric) pp_visit_configuration(d,statements,guards,root,check_layout,&s);
}
