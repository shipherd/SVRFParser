#include "pp_guards.h"

typedef struct { PPPath *possible,*certain; } Owners;
typedef struct FileRow {
    struct FileRow *next; V *node; int known; PPPath possible,certain;
} FileRow;
typedef struct { Owners lefdef; FileRow *files; } Database;
typedef struct { Owners paths,cnet,prior_files; PPPath *reported_missing[2]; } SourceDatabase;
enum { SECOND_PATH,SECOND_PRIMARY,SECOND_SYSTEM,SECOND_COUNT };
struct LayoutConfiguration {
    Doc *d; PPIndex *guards; Database db[2]; Owners place,placement,multiples[2],secondary[SECOND_COUNT];
    SourceDatabase source;
    PPPath *seen[RC_SOURCE_PRIMARY-RC_LAYOUT_PATH+1],*reported[SECOND_COUNT][2];
};

LayoutConfiguration *layout_config_new(Doc *d,PPIndex *guards) {
    LayoutConfiguration *c=alloc_mem(d,sizeof(*c)); *c=(LayoutConfiguration){0};
    c->d=d; c->guards=guards; return c;
}
static int secondary_slot(int kind) {
    return kind==RC_LAYOUT_PATH2 ? SECOND_PATH : kind==RC_LAYOUT_PRIMARY2 ? SECOND_PRIMARY :
           kind==RC_LAYOUT_SYSTEM2 ? SECOND_SYSTEM : -1;
}
static void remember(LayoutConfiguration *c,Owners *o,PPRegion *r,int certain) {
    pp_remember(c->guards,&o->possible,r);
    if (certain) pp_remember(c->guards,&o->certain,r);
}
static int missing(LayoutConfiguration *c,Owners o,PPRegion *r,int certain) {
    if (pp_coverage(c->guards,o.certain,r)==2) return 0;
    return certain && !pp_coverage(c->guards,o.possible,r) ? 2 : 1;
}
static void conflict(LayoutConfiguration *c,Owners o,V *site,PPRegion *r,int certain,const char *code,const char *message) {
    if (pp_coverage(c->guards,o.possible,r))
        result_config_note(c->d,site,code,message,certain && pp_coverage(c->guards,o.certain,r)==2);
}
static Str source_format(const V *node) {
    const V *keys=svrf_field(node,"keywords"),*args=svrf_field(node,"arguments");
    size_t nk=svrf_count(keys);
    if (nk+svrf_count(args)!=3) return lit("");
    const V *v=nk==3 ? svrf_at(keys,2) : svrf_at(args,0);
    if (svrf_typeof(v)!=SVRF_STRING || ((const Atom *)v)->quoted) return lit("");
    Str s=svrf_text(v);
    return equals(s,"CNET") || equals(s,"SPICE") ? s : lit("");
}
void layout_config_collect(LayoutConfiguration *c,V *node,int kind,PPRegion *r,int certain) {
    V *args=get(node,"arguments"); int slot=secondary_slot(kind);
    if (kind==RC_SOURCE_PATH) remember(c,&c->source.paths,r,certain);
    if (kind==RC_SOURCE_SYSTEM && equals(source_format(node),"CNET")) remember(c,&c->source.cnet,r,certain);
    if (slot>=0) remember(c,c->secondary+slot,r,certain);
    if (layout_path_kind(kind)) {
        Database *db=c->db+(kind==RC_LAYOUT_PATH2);
        int file=0;
        for (size_t i=0;i<svrf_count(args) && !file;i++) file=is_node(svrf_at(args,i),N_LayoutInputFile);
        if (file || is_node(svrf_at(args,0),N_Include)) {
            FileRow *f=alloc_mem(c->d,sizeof(*f));
            *f=(FileRow){db->files,node,file && certain,{NULL,r},{NULL,r}}; db->files=f;
        }
    } else if (path_multiple(kind)) remember(c,c->multiples+(kind-RC_PATH_WIDTH_MULTIPLE),r,certain);
    else if (kind==RC_PLACEMENT_MULTIPLE) remember(c,&c->placement,r,certain);
    else if (kind==RC_LAYOUT_MAG) {
        for (size_t i=0;i<svrf_count(args);i++)
            if (equals(svrf_text(svrf_field(svrf_at(args,i),"kind")),"PLACE")) { remember(c,&c->place,r,certain); break; }
    } else if (layout_system_kind(kind)) {
        V *keys=get(node,"keywords");
        if (svrf_count(keys)+svrf_count(args)==3) {
            const V *fmt=svrf_count(keys)==3 ? svrf_at(keys,2) : svrf_at(args,0);
            if (svrf_typeof(fmt)==SVRF_STRING && !((const Atom *)fmt)->quoted && equals(svrf_text(fmt),"LEFDEF"))
                remember(c,&c->db[kind==RC_LAYOUT_SYSTEM2].lefdef,r,certain);
        }
    }
}
void layout_require_multiple(LayoutConfiguration *c,V *site,PPRegion *r,int certain) {
    Str name=svrf_text(svrf_field(site,"name")); int width=equals(name,"PATH_WIDTH_MULTIPLE");
    if (!width && !equals(name,"PATH_EXTENSION_MULTIPLE")) return;
    int level=missing(c,c->multiples[width ? 0 : 1],r,certain);
    if (level) result_config_note(c->d,site,"semantic.layout_exception.missing_multiple",
        width ? "PATH_WIDTH_MULTIPLE requires LAYOUT PATH WIDTH MULTIPLE" :
                "PATH_EXTENSION_MULTIPLE requires LAYOUT PATH EXTENSION MULTIPLE",level==2);
}
static void file_count(LayoutConfiguration *c,Database *db,V *node,V *args,PPRegion *r,int certain) {
    const V *first=svrf_at(args,0);
    if (!db->lefdef.possible || svrf_count(args)!=1 || !is_node(first,N_LayoutInputFile) ||
        !pp_coverage(c->guards,db->lefdef.possible,r)) return;
    /* The scratch links are rebuilt for this query; no per-pair arena allocations. */
    PPPath *possible=NULL,*known=NULL;
    for (FileRow *f=db->files;f;f=f->next) {
        PPRegion *arm=f->possible.region;
        if (f->node==node || !pp_compatible(arm,r)) continue;
        if (f->known) {
            if (pp_guaranteed(arm,r)) return;
            f->certain.next=known; known=&f->certain;
        }
        f->possible.next=possible; possible=&f->possible;
    }
    for (PPPath *fmt=db->lefdef.possible;fmt;fmt=fmt->next)
        if (pp_compatible(fmt->region,r) && pp_coverage_within(c->guards,known,r,fmt->region)<2) {
            result_config_note(c->d,(V *)svrf_field(first,"path"),"semantic.layout_input.lefdef_paths",
                "LEFDEF requires at least two input filenames for this database",
                certain && pp_coverage(c->guards,db->lefdef.certain,r)==2 && !possible);
            return;
        }
}
static void check_source_files(LayoutConfiguration *c,V *args,PPRegion *r,int certain) {
    SourceDatabase *s=&c->source;
    if (!s->cnet.possible) return;
    for (size_t i=0;i<svrf_count(args);i++) {
        V *name=(V *)svrf_at(args,i);
        if (svrf_typeof(name)!=SVRF_STRING || !svrf_text(name).size) continue;
        /* A prior filename and CNET must be reachable together, not just independently. */
        for (PPPath *fmt=s->cnet.possible;fmt;fmt=fmt->next) {
            if (pp_compatible(fmt->region,r) && pp_coverage_within(c->guards,s->prior_files.possible,r,fmt->region)) {
                int definite=certain && pp_coverage(c->guards,s->cnet.certain,r)==2 &&
                             pp_coverage(c->guards,s->prior_files.certain,r)==2;
                result_config_note(c->d,name,"semantic.source_input.cnet_paths","CNET accepts only one source database directory",definite);
                break;
            }
        }
        remember(c,&s->prior_files,r,certain);
    }
}
void layout_config_check(LayoutConfiguration *c,V *node,int kind,PPRegion *r,int certain) {
    static const char *const codes[]={"semantic.layout_input.missing_path2","semantic.layout_input.missing_primary2","semantic.layout_input.missing_system2"};
    static const char *const msgs[]={"Second layout requires LAYOUT PATH2","Second layout requires LAYOUT PRIMARY2","Second layout requires LAYOUT SYSTEM2"};
    int slot=secondary_slot(kind);
    if (kind==RC_SOURCE_PATH) { check_source_files(c,get(node,"arguments"),r,certain); return; }
    if (kind==RC_SOURCE_SYSTEM) {
        if (!source_format(node).size) return;
        int level=missing(c,c->source.paths,r,certain);
        if (level && pp_coverage(c->guards,c->source.reported_missing[level-1],r)!=2) {
            result_config_note(c->d,node,"semantic.source_input.missing_path","SOURCE SYSTEM requires SOURCE PATH",level==2);
            pp_remember(c->guards,&c->source.reported_missing[level-1],r);
        }
    }
    if (slot>=0 || kind==RC_LAYOUT_BUMP2) for (int i=0;i<SECOND_COUNT;i++) if (i!=slot) {
        int level=missing(c,c->secondary[i],r,certain);
        if (level && pp_coverage(c->guards,c->reported[i][level-1],r)!=2) {
            result_config_note(c->d,node,codes[i],msgs[i],level==2);
            pp_remember(c->guards,&c->reported[i][level-1],r);
        }
    }
    if (!layout_path_kind(kind)) {
        if (certain && kind!=RC_LAYOUT_PRIMARY2) {
            PPPath **seen=c->seen+(kind-RC_LAYOUT_PATH);
            int level=pp_coverage(c->guards,*seen,r);
            if (level) result_config_note(c->d,node,kind==RC_SOURCE_PRIMARY || kind==RC_SOURCE_SYSTEM ? "semantic.source_input.duplicate" :
                "semantic.layout_input.duplicate","This input setting can be specified only once",level==2);
            pp_remember(c->guards,seen,r);
        }
        if (kind==RC_LAYOUT_MAG) conflict(c,c->placement,node,r,certain,"semantic.layout_input.placement_magnification",
                                           "LAYOUT MAGNIFY cannot be used with LAYOUT PLACEMENT MULTIPLE");
        return;
    }
    Database *db=c->db+(kind==RC_LAYOUT_PATH2); V *args=get(node,"arguments");
    file_count(c,db,node,args,r,certain);
    for (size_t i=0;i<svrf_count(args);i++) {
        const V *opts=svrf_field(svrf_at(args,i),"options");
        for (size_t j=0;j<svrf_count(opts);j++) {
            V *f=(V *)svrf_at(opts,j); Str k=svrf_text(get(f,"kind"));
            int uniform=equals(k,"MAG") || equals(k,"MAG AUTO");
            if (!uniform && !equals(k,"MAGX") && !equals(k,"MAGY")) continue;
            conflict(c,db->lefdef,f,r,certain,"semantic.layout_input.lefdef","LEFDEF does not support per-file magnification");
            if (uniform) {
                conflict(c,c->place,f,r,certain,"semantic.layout_input.place","Per-file MAG is incompatible with LAYOUT MAGNIFY PLACE");
                conflict(c,c->placement,f,r,certain,"semantic.layout_input.placement_magnification",
                         "Per-file MAG cannot be used with LAYOUT PLACEMENT MULTIPLE");
            }
        }
    }
}
