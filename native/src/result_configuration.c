#include "configuration_macros.h"

typedef struct { V *node; PPRegion *region; int kind,certain; } Row;
enum { TRACE_ROW=-1, CASE_ROW=-2 };
typedef struct { PPIndex *guards; PPPath *databases,*possible,*svdb,*possible_svdb; LayoutConfiguration *layout;
                 Row *rows; size_t n,cap,slots,maps,virtuals,lists,members,traces; int trace_programs,skip_connections; } Controls;
typedef struct Seen { struct Seen *next; Str name; int kind; PPPath *paths; } Seen;

static void collect(Doc *d,V *node,PPRegion *r,int certain,void *ctx) {
    Controls *c=ctx;
    if (c->skip_connections && projected_control(node)) return;
    int kind;
    if (is_node(node,N_TraceProperty)) kind=TRACE_ROW;
    else if (is_node(node,N_Directive)) {
        kind=result_control(node);
        if (!kind && trace_case_flags(node)) kind=CASE_ROW;
    } else return;
    int scope=result_count_scope(kind);
    if (!kind || kind==RC_DRC_REPORT || kind==RC_ERC_REPORT || kind==RC_DFM_REPORT || scope==COUNT_OPERATION || scope==COUNT_REPORT ||
        kind==RC_VC_REPORT || kind==RC_VC_BOX_NAME) return;
    if (layout_control(kind)) layout_config_collect(c->layout,node,kind,r,certain);
    if (kind==RC_SVDB || kind==RC_PINS) {
        const V *args=get(node,"arguments"),*first=svrf_at(args,0);
        if (kind==RC_SVDB) {
            if (!svrf_text(svrf_field(first,"value")).size) return;
            PPFieldFrame fields={NULL,(V *)args,1,r},*stack=&fields; PPRegion *arm; V *f;
            while ((f=pp_next_field(c->guards,&stack,&arm))) {
                Str key=svrf_text(get(f,"kind"));
                if (equals(key,"CCI") || equals(key,"QUERY") || equals(key,"XDB")) {
                    pp_remember(c->guards,&c->possible_svdb,arm);
                    if (certain) pp_remember(c->guards,&c->svdb,arm);
                }
            }
            return;
        }
        if (!is_node(first,N_GeometryOption)) return;
    }
    if (kind==RC_DATABASE) {
        pp_remember(c->guards,&c->possible,r);
        if (certain) pp_remember(c->guards,&c->databases,r);
        return;
    }
    if (c->n==c->cap) {
        size_t cap=doubled(d,c->cap,sizeof(Row)); Row *rows=alloc_array(d,cap,sizeof(*rows));
        if (c->n) memcpy(rows,c->rows,c->n*sizeof(*rows));
        c->rows=rows; c->cap=cap;
    }
    c->rows[c->n++]=(Row){node,r,kind,certain};
    if (kind==TRACE_ROW) {
        c->traces++;
        if (!c->trace_programs)
            c->trace_programs=equals(svrf_text(svrf_field(svrf_at(get(node,"args"),0),"kind")),"COMPUTATION");
    }
    if (kind==RC_MAP || kind==RC_OUTPUT) c->slots++;
    if (kind==RC_MAP) c->maps++;
    if (kind>=RC_VC_NAME && kind<=RC_VC_BOX_COLON) c->virtuals++;
    if (kind==RC_LVS_CELL_LIST) { c->lists++; c->members+=svrf_count(get(node,"arguments")); }
}
void result_config_note(Doc *d,V *site,const char *code,const char *message,int definite) {
    diagnostic(d,code,lit(message),definite || d->options.strict ? SVRF_ERROR : SVRF_WARNING,svrf_value_span(site));
}
static void check_rows(Doc *d,Controls c,V *statements,PPRegion *root,OutputNumber number,void *ctx) {
    PPIndex *guards=c.guards;
    if (!c.n) return;
    VirtualConfiguration *vc=c.virtuals ? virtual_config_new(d,guards,c.lists,c.members) : NULL;
    TraceConfiguration *tr=c.traces ? trace_config_new(d,guards,c.traces,c.trace_programs) : NULL;
    if (vc || tr) for (size_t i=0;i<c.n;i++) {
        Row row=c.rows[i];
        if (row.kind==RC_VC_DEPTH || row.kind==RC_LVS_CELL_LIST)
            virtual_config_collect(vc,row.node,row.kind,row.region,row.certain);
        if (tr && row.kind==CASE_ROW) trace_config_case(tr,trace_case_flags(row.node),row.region,row.certain);
    }
    ResultFiles *files=c.maps ? result_files_new(d,guards,c.slots,number,ctx) : NULL;
    if (files) {
        for (size_t i=0;i<c.n;i++) if (c.rows[i].certain && (c.rows[i].kind==RC_OUTPUT || c.rows[i].kind==RC_MAP))
            result_file_watch(files,c.rows[i].node,c.rows[i].kind==RC_MAP);
        if (result_watches_labels(files)) pp_visit_configuration(d,statements,guards,root,result_file_variable,files);
        for (size_t i=0;i<c.n;i++) if (c.rows[i].certain) {
            Row row=c.rows[i];
            if (row.kind==RC_OUTPUT) result_file_global(files,row.node,row.region);
            else if (result_count_scope(row.kind)==COUNT_DRC_MAP) result_file_limit(files,row.node,row.region,row.kind);
        }
    }
    Seen *seen=NULL; PPPath *directions=NULL,*arrays=NULL;
    PPPath *warning_scopes[3]={NULL,NULL,NULL};
    for (size_t i=0;i<c.n;i++) {
        Row e=c.rows[i];
        if (e.kind==CASE_ROW) continue;
        if (e.kind==TRACE_ROW) { trace_config_check(tr,e.node,vc,e.region,e.certain); continue; }
        V *args=get(e.node,"arguments");
        if (e.kind>=RC_VC_NAME && e.kind<=RC_VC_BOX_COLON) {
            virtual_config_check(vc,e.node,e.kind,e.region,e.certain); continue;
        }
        if (layout_control(e.kind)) { layout_config_check(c.layout,e.node,e.kind,e.region,e.certain); continue; }
        if (e.kind==RC_PINS) {
            if (pp_coverage(guards,c.svdb,e.region)<2) result_config_note(d,(V *)svrf_at(args,0),
                "semantic.pinswapped.missing_svdb","ORIGINAL SUBTYPE requires MASK SVDB DIRECTORY with CCI, QUERY or XDB",
                e.certain && !pp_coverage(guards,c.possible_svdb,e.region));
            continue;
        }
        if (e.kind==RC_SEVERITY) {
            layout_require_multiple(c.layout,(V *)svrf_at(args,0),e.region,e.certain);
            if (svrf_count(args)>2 && pp_coverage(guards,c.databases,e.region)<2)
                result_config_note(d,(V *)svrf_at(args,2),"semantic.layout_exception.missing_rdb","An RDB output needs an active global exception database",
                     e.certain && !pp_coverage(guards,c.possible,e.region));
        }
        if (!e.certain) continue;
        if (e.kind==RC_WARNINGS) {
            int slot=report_warning_toggle(args),level=pp_coverage(guards,warning_scopes[slot],e.region);
            if (level) result_config_note(d,e.node,"semantic.results.duplicate","Overlapping LVS warning report settings",level==2);
            for (int j=0;j<3;j++) if (!slot || !j || j==slot) pp_remember(guards,warning_scopes+j,e.region);
            continue;
        }
        if (e.kind!=RC_MAP) {
            Str name=e.kind==RC_SEVERITY ? svrf_text(svrf_field(svrf_at(args,0),"name")) : lit("");
            Seen *s=seen; while (s && (s->kind!=e.kind || !equal(s->name,name))) s=s->next;
            if (!s) { s=alloc_mem(d,sizeof(*s)); *s=(Seen){seen,name,e.kind,NULL}; seen=s; }
            int level=pp_coverage(guards,s->paths,e.region);
            if (level) result_config_note(d,e.node,e.kind==RC_SEVERITY ? "semantic.layout_exception.duplicate" : "semantic.results.duplicate",
                            "This configuration can be specified only once",level==2);
            pp_remember(guards,&s->paths,e.region);
        } else result_file_map(files,e.node,e.region);
        PPPath **own,*other;
        if (e.kind==RC_GLOBAL && directional_control(args)) { own=&directions; other=arrays; }
        else if (e.kind==RC_MAP) {
            int array=0,override=0;
            for (size_t j=1;j<svrf_count(args);j++) {
                Str key=svrf_text(svrf_field(svrf_at(args,j),"kind"));
                array|=equals(key,"AREF") || equals(key,"AUTOREF");
                override|=equals(key,"MAG") || equals(key,"MAGX") || equals(key,"MAGY");
            }
            if (!array || override) continue;
            own=&arrays; other=directions;
        } else continue;
        int level=pp_coverage(guards,other,e.region);
        if (level) result_config_note(d,e.node,"semantic.results.array_magnification","An array output cannot inherit directional magnification",level==2);
        pp_remember(guards,own,e.region);
    }
}

static void collect_instance(Doc *d,V *node,PPRegion *r,int certain,int instance,void *context) {
    if (instance) {
        if (is_node(node,N_TraceProperty)) validate_trace(d,node);
        else {
            int kind=result_control(node);
            if (virtual_fields(kind)) validate_virtual_connect(d,node,kind);
        }
    }
    collect(d,node,r,certain,context);
}

void check_result_configuration(Doc *d,V *statements,PPIndex *guards,PPRegion *root,OutputNumber number,void *ctx) {
    MacroProjection *p=macro_projection(d,statements);
    Controls c={.guards=guards,.layout=layout_config_new(d,guards),.skip_connections=p!=NULL};
    pp_visit_configuration(d,statements,guards,root,collect,&c);
    check_rows(d,c,statements,root,number,ctx);
    if (p) {
        Controls connections={.guards=macro_guards(p)};
        macro_events(p,collect_instance,&connections);
        check_rows(d,connections,statements,pp_root(connections.guards),number,ctx);
    }
}
