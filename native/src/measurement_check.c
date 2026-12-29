#include "pp_guards.h"

static V *item(V *v,size_t i) { return (V *)svrf_at(v,i); }
static Str key(V *v) { return svrf_text(get(v,"kind")); }
static void issue(Doc *d,V *v,const char *code,const char *msg,int warn) {
    diagnostic(d,code,lit(msg),warn && !d->options.strict ? SVRF_WARNING : SVRF_ERROR,svrf_value_span(v));
}
static int conditional(V *items) {
    for (size_t i=0;i<svrf_count(items);i++)
        if (is_node(item(items,i),N_IfDef) || is_node(item(items,i),N_IfDefExp)) return 1;
    return 0;
}
typedef struct Group { struct Group *next; Str key; PPPath *sites; } Group;
static Str group_key(V *v) {
    Str k=key(v); size_t n=0;
    while (n<k.size && k.data[n]!=' ') n++;
    k=sub(k,0,n); return equals(k,"SQUARE") || equals(k,"OPPOSITE") ? lit("metric") : k;
}
static void duplicate(Doc *d,PPIndex *guards,Group **groups,V *field,PPRegion *r,const char *code) {
    Str k=group_key(field); Group *g=*groups;
    while (g && !equal(g->key,k)) g=g->next;
    if (!g) { g=alloc_mem(d,sizeof(*g)); *g=(Group){*groups,k,NULL}; *groups=g; }
    if (pp_reachable(g->sites,r)) issue(d,field,code,"Repeated option on a reachable branch",0);
    pp_remember(guards,&g->sites,r);
}
static void check_row(Doc *d,PPIndex *guards,PPRegion *region,V *row,int td) {
    V *args=get(row,"arguments"),*f; PPRegion *r; Group *seen=NULL;
    PPFieldFrame root={NULL,args,0,region},*stack=&root;
    int choices=conditional(args),space=equals(key(row),"SPACE");
    while ((f=pp_next_field(guards,&stack,&r))!=NULL) {
        if (!is_node(f,N_GeometryOption)) continue;
        Str k=key(f);
        if (choices) duplicate(d,guards,&seen,f,r,"semantic.measure.row_duplicate");
        if (!space && (equals(k,"WIDTH1") || equals(k,"WIDTH2")))
            issue(d,f,"semantic.measure.row_option","Width qualifiers require a SPACE row",0);
        if (equals(k,"EXCLUDE SHIELDED")) {
            if (!td || !space) issue(d,f,"semantic.measure.row_option","EXCLUDE SHIELDED requires a TDDRC SPACE row",0);
            V *val=item(get(f,"arguments"),0); double x;
            if (val && known_scalar(d,val,&x) && (!is_integer(x)||x>4))
                issue(d,val,"semantic.measure.shield","Shielding level must be an integer from zero to four",0);
        }
    }
}
static void check_report(Doc *d,PPIndex *guards,PPRegion *region,V *report) {
    V *args=get(report,"arguments"),*f; PPRegion *r;
    PPFieldFrame root={NULL,args,1,region},*stack=&root;
    Group *seen=NULL; PPPath *windows=NULL,*grids=NULL;
    int choices=conditional(args),window=0,grid=0;
    while ((f=pp_next_field(guards,&stack,&r))!=NULL) {
        Str k=group_key(f);
        if (equals(k,"WINDOW")) { window=1; if (choices) pp_remember(guards,&windows,r); }
        if (equals(k,"WINDOW") || equals(k,"STEP") || equals(k,"INSIDE")) {
            grid=1; if (choices) pp_remember(guards,&grids,r);
        }
    }
    root.i=1; stack=&root;
    while ((f=pp_next_field(guards,&stack,&r))!=NULL) {
        Str k=key(f);
        if (choices) duplicate(d,guards,&seen,f,r,"semantic.measure.report_option");
        if (equals(k,"MAXIMUM")) {
            V *val=item(get(f,"arguments"),0); double x;
            if (known_scalar(d,val,&x) && (x<=0 || !is_integer(x)))
                issue(d,val,"semantic.measure.maximum","RDB MAXIMUM must be ALL or a positive integer",0);
        } else if (equals(k,"STEP")) {
            int level=choices ? pp_coverage(guards,windows,r) : window ? 2 : 0;
            if (!level) issue(d,f,"semantic.measure.window","RDB STEP requires WINDOW",0);
            else if (level==1) issue(d,f,"semantic.measure.conditional_window","RDB STEP has WINDOW on only some branches",1);
        } else if (equals(group_key(f),"BY") && (choices ? pp_reachable(grids,r) : grid))
            issue(d,f,"semantic.measure.partition","BY CELL cannot be combined with WINDOW or INSIDE OF",0);
    }
}
void validate_grow(Doc *d,V *op,ScalarLookup number,GridLookup layer,void *ctx) {
    V *input=item(get(op,"operands"),0),*ms=get(op,"modifiers");
    GridKind k=layer(ctx,input);
    if (k==GRID_EDGE || k==GRID_ERROR) issue(d,input,"semantic.grow.layer_kind","DFM GROW requires a polygon layer",0);
    for (size_t i=0;i<svrf_count(ms);i++) {
        V *m=item(ms,i),*val=item(get(m,"arguments"),0); double x;
        if (is_node(val,N_StringLiteral)) {
            if (!svrf_text(get(val,"value")).size)
                issue(d,val,"semantic.grow.property","Expected a nonempty growth property name",0);
        } else if (equals(key(m),"ITERATIONS")) {
            if (checked_finite_scalar(d,val,&x,number,ctx) &&
                (x<=0 || !is_integer(x) || !integral_operand(d,val,number,ctx)))
                issue(d,val,"semantic.grow.iterations","ITERATIONS must be a positive integer",0);
        } else checked_scalar(d,val,&x,number,ctx);
    }
}
void validate_measurement(Doc *d,V *op,PPIndex *guards,PPRegion *query) {
    if (!query) return;
    V *ms=get(op,"modifiers"),*layer=item(get(op,"operands"),0),*m;
    Str name=svrf_text(get(op,"op")); int td=equals(name,"TDDRC"),choices=conditional(ms);
    PPFieldFrame root={NULL,ms,0,query},*stack=&root;
    PPPath *rows=NULL,*reports=NULL; PPRegion *region;
    while ((m=pp_next_field(guards,&stack,&region))!=NULL) {
        Str k=key(m);
        if (equals(k,"REGION") && is_node(layer,N_BracketExpr))
            issue(d,m,"semantic.measure.region","REGION and bracketed edge output are mutually exclusive",0);
        else if (equals(k,"SPACE") || equals(k,"WIDTH")) {
            if (choices) {
                pp_remember(guards,&rows,region);
                if (pp_reachable(reports,region)) issue(d,m,"semantic.measure.row_order","Measurement rows must precede the RDB",0);
            }
            check_row(d,guards,region,m,td);
        } else if (equals(k,"RDB") || equals(k,"RDB ONLY")) {
            if (choices) {
                if (td) issue(d,m,"semantic.measure.report","TDDRC does not accept a measurement RDB",0);
                else if (pp_reachable(reports,region))
                    issue(d,m,"semantic.measure.report_count","Only one measurement RDB is allowed per branch",0);
                pp_remember(guards,&reports,region);
            }
            check_report(d,guards,region,m);
        }
    }
    if (choices) {
        int level=pp_coverage(guards,rows,query);
        if (!level) issue(d,op,"semantic.measure.rows","No reachable SPACE or WIDTH row",0);
        else if (level==1) issue(d,op,"semantic.measure.conditional_rows","A measurement row is present on only some branches",1);
    }
}
