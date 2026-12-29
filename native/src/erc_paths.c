#include "layer_fields.h"
#include "typed_directives.h"

enum { ALSO=1, PATHCHK };
static const char *const devices[]={"BIPOLAR","CAPACITOR","DIODE",NULL};
static const char *const flags[]={"POWER","GROUND","LABELED",NULL};
enum { POLYGONS=1, NETS, BY, FLAT, PORTS, NOFLOAT, BREAK, EXCLUDE };
static const char *const options[]={"POLYGONS","NETS","BY","FLAT","PORTS","NOFLOAT","BREAK","EXCLUDE",NULL};
static const char *const by[]={"CELL","LAYER",NULL},*const ports[]={"ALSO",NULL};
static const char *const stop[]={"FILTERED",NULL},*const exclude[]={"SUPPLY","UNUSED",NULL};

int erc_paths_head(const V *n) {
    const V *words=svrf_field(n,"keywords");
    if (!equals(svrf_text(svrf_at(words,0)),"ERC")) return 0;
    Str second=svrf_text(svrf_at(words,1));
    if (svrf_count(words)==2 && equals(second,"PATHCHK")) return PATHCHK;
    if (svrf_count(words)==3 && equals(second,"PATH") && equals(svrf_text(svrf_at(words,2)),"ALSO")) return ALSO;
    return 0;
}

static int keyword(const Parser *p,size_t i,const char *const choices[]) {
    int key=measure_key(p,i,choices);
    if (!key) return 0;
    size_t end;
    if (at(p,i,"EXCLUDE") && manual_at(p,i,&end)) return 0;
    if (at(p,i,"LAYER")) {
        /* A complete layer declaration cannot finish an incomplete BY. */
        if (manual_at(p,i,&end) && end>i+1) return 0;
        size_t name=nonl(p,i+1);
        if (part(p,name) && !layer_field_boundary(p,name,0)) {
            size_t past=layer_field_end(p,name),member=nonl(p,past);
            if (at(p,member,"+") || at(p,member,"-")) {
                size_t number=nonl(p,member+1);
                if (number<p->limit && p->t[number].tag==T_NUM && !field_definition(p,number)) return 0;
            } else if (part(p,member)) {
                /* A local pair such as BY CELL is not a named layer alias. */
                int local=measure_key(p,name,options);
                if ((!local || p->t[member].tag==T_NUM) &&
                    !layer_field_boundary(p,member,member==past && !local)) return 0;
            }
        }
    }
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) return key;
    if (!field_starts_statement(p,i+1)) return 0;
    size_t right=measure_atom_end(p,nonl(p,i+2));
    return right<p->limit && can_expr(p,right) && !field_definition(p,right) &&
           !field_starts_statement(p,right) ? key : 0;
}

static int boundary(const Parser *p,size_t i) {
    return layer_field_boundary(p,i,0) && !(at(p,i,"EXCLUDE") && keyword(p,i,options)==EXCLUDE);
}

static void issue(Parser *p,size_t i,const char *message) {
    size_t end=i;
    for (;;) {
        size_t j;
        if (at(p,end,"BY") && keyword(p,end,options)==BY && keyword(p,j=nonl(p,end+1),by)==2)
            end=j+1;
        else if (boundary(p,end)) break;
        else if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=close<p->limit ? close+1 : end+1;
        } else if (at(p,end,"(")) {
            size_t past=measure_atom_end(p,end);
            end=past==SIZE_MAX ? end+1 : past;
        } else if (part(p,end)) end=layer_field_end(p,end);
        else end++;
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static V *primitive(Parser *p,size_t i,size_t join) {
    int neg=at(p,i,"!");
    size_t j=neg ? nonl(p,i+1) : i;
    int key=keyword(p,j,flags);
    if (!key) {
        if (boundary(p,j)) {
            if (!neg && join==SIZE_MAX) return NULL;
            j=neg ? i : join;
        }
        issue(p,j,"Expected POWER, GROUND or LABELED in ERC PATHCHK");
    }
    p->i=j+1;
    V *flag=measure_item(p,N_LayerRef,"name",strv(p->d,lit(flags[key-1])),j);
    if (!neg) return flag;
    V *n=measure_item(p,N_UnaryOp,"op",strv(p->d,lit("NOT")),i);
    field(n,"operand",flag);
    return n;
}

static V *condition(Parser *p,size_t i) {
    V *left=primitive(p,i,SIZE_MAX);
    if (!left) return NULL;
    size_t join=nonl(p,p->i);
    if (!at(p,join,"&&") && !at(p,join,"||")) return left;
    V *right=primitive(p,nonl(p,join+1),join);
    V *n=measure_item(p,N_BinaryOp,"op",strv(p->d,spelling(p,join)),i);
    field(n,"left",left);
    field(n,"right",right);
    return n;
}

static const char *option(Parser *p,size_t i,int key) {
    const char *const *tail;
    const char *message;
    switch (key) {
    case BY: tail=by; message="Expected CELL or LAYER after BY"; break;
    case PORTS: tail=ports; message="Expected ALSO after PORTS"; break;
    case BREAK: tail=stop; message="Expected FILTERED after BREAK"; break;
    case EXCLUDE: tail=exclude; message="Expected SUPPLY or UNUSED after EXCLUDE"; break;
    default: return options[key-1];
    }
    size_t j=nonl(p,i+1);
    int second=keyword(p,j,tail);
    if (!second) issue(p,boundary(p,j) ? i : j,message);
    p->i=j+1;
    if (key==BY) return second==1 ? "BY CELL" : "BY LAYER";
    if (key==EXCLUDE) return second==1 ? "EXCLUDE SUPPLY" : "EXCLUDE UNUSED";
    return key==PORTS ? "PORTS ALSO" : "BREAK FILTERED";
}

void parse_erc_paths(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    StatementWindow outer=p->window;
    p->window.ceiling=p->limit;
    p->window.claimed=p->i;
    V *args=get(n,"arguments");
    size_t i=nonl(p,p->i);
    if (kind==PATHCHK) {
        V *cond=condition(p,i);
        if (!cond) { p->window=outer; return; }
        add(p->d,args,cond);
        i=nonl(p,p->i);
    }
    int key;
    while ((key=keyword(p,i,kind==PATHCHK ? options : devices))!=0) {
        p->i=i+1;
        const char *name=kind==PATHCHK ? option(p,i,key) : devices[key-1];
        add(p->d,args,measure_option(p,name,list(p->d),i));
        i=nonl(p,p->i);
    }
    if (!boundary(p,i)) issue(p,i,kind==PATHCHK ? "Unexpected field in ERC PATHCHK" : "Unexpected field in ERC PATH ALSO");
    p->window=outer;
}

static int has_option(const V *args,const char *key) {
    for (size_t i=0;i<svrf_count(args);i++)
        if (equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),key)) return 1;
    return 0;
}

#define error_at(site,code,msg) diagnostic(d,"semantic.erc_paths." code,lit(msg),SVRF_ERROR,svrf_value_span(site))
void validate_erc_paths(Doc *d,V *n,int kind) {
    V *args=get(n,"arguments");
    if (!svrf_count(args)) {
        diagnostic(d,"semantic.directive.missing_argument",
                   lit(kind==PATHCHK ? "Expected an argument for ERC PATHCHK" : "Expected an argument for ERC PATH ALSO"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    if (kind==ALSO) return;
    const V *cond=svrf_at(args,0);
    int pair=is_node(cond,N_BinaryOp),positive=0,labeled=0;
    for (int j=0;j<=pair;j++) {
        const V *part=pair ? svrf_field(cond,j ? "right" : "left") : cond;
        const V *flag=is_node(part,N_UnaryOp) ? svrf_field(part,"operand") : part;
        if (equals(svrf_text(svrf_field(flag,"name")),"LABELED")) labeled=1;
        else if (flag==part) positive=1;
    }
    if (pair && labeled) error_at(cond,"condition","LABELED is a standalone condition");
    static const char *const order[]={"POLYGONS","NETS","BY LAYER","BY CELL","FLAT","PORTS ALSO","NOFLOAT",
                                      "BREAK FILTERED","EXCLUDE UNUSED","EXCLUDE SUPPLY",NULL};
    int nets_only=has_option(args,"NETS") && !has_option(args,"POLYGONS");
    int last=-1,cell_mode=0;
    unsigned seen=0;
    for (size_t i=1;i<svrf_count(args);i++) {
        const V *opt=svrf_at(args,i);
        Str key=svrf_text(svrf_field(opt,"kind"));
        int rank=0;
        while (order[rank] && !equals(key,order[rank])) rank++;
        if (!order[rank]) continue;
        unsigned bit=1u<<rank;
        int mode=equals(key,"BY CELL") || equals(key,"FLAT");
        if (seen&bit) error_at(opt,"option","Repeated ERC PATHCHK option");
        else if (mode && cell_mode) error_at(opt,"output","BY CELL and FLAT are mutually exclusive");
        else if (rank<last) error_at(opt,"order","Out-of-order ERC PATHCHK option");
        else if (nets_only && (mode || equals(key,"BY LAYER")))
            error_at(opt,"output","This option requires polygon output");
        else if (equals(key,"EXCLUDE SUPPLY") && !positive)
            error_at(opt,"flag_option","EXCLUDE SUPPLY requires a positive supply flag");
        if (rank>last) last=rank;
        cell_mode|=mode;
        seen|=bit;
    }
}

typedef struct {
    PPIndex *guards;
    PPProviders incompatible;
} Filters;

static void collect(Doc *d,V *n,PPRegion *r,int certain,void *ctx) {
    (void)d;
    if (!is_node(n,N_Directive) || lvs_device_head(n)!=LVS_UNUSED_OPTION) return;
    Filters *f=ctx;
    V *args=get(n,"arguments");
    if (has_option(args,"SOURCE") && !has_option(args,"LAYOUT")) return;
    if (has_option(args,"P") || has_option(args,"Q") || (has_option(args,"DEVICES") &&
        (has_option(args,"H") || has_option(args,"I") || has_option(args,"IH") || has_option(args,"O"))))
        pp_remember(f->guards,certain ? &f->incompatible.certain : &f->incompatible.possible,r);
}

static void check_unused(Doc *d,V *n,PPRegion *r,int certain,void *ctx) {
    if (!is_node(n,N_Directive) || erc_paths_head(n)!=PATHCHK) return;
    Filters *f=ctx;
    V *args=get(n,"arguments");
    for (size_t i=1;i<svrf_count(args);i++) {
        V *opt=(V *)svrf_at(args,i);
        if (!equals(svrf_text(get(opt,"kind")),"EXCLUDE UNUSED")) continue;
        int level=pp_coverage(f->guards,f->incompatible.certain,r);
        if (level || pp_reachable(f->incompatible.possible,r))
            result_config_note(d,opt,"semantic.erc_paths.unused_filter","Unsupported layout filter for EXCLUDE UNUSED",
                               certain && level==2);
        return;
    }
}

void check_erc_paths(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Filters f={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&f);
    if (f.incompatible.certain || f.incompatible.possible)
        pp_visit_configuration(d,statements,guards,root,check_unused,&f);
}
