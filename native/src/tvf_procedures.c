#include "pp_guards.h"

/* Only closed, zero-argument literal procedures are statically decidable.
   Any dynamic command leaves the entire declaration opaque. */
typedef struct TvfProc {
    struct TvfProc *next;
    Str name;
    PPPath *paths;
} TvfProc;

static int take_literal(Str *s,const char *prefix) {
    size_t n=strlen(prefix);
    if (s->size<n || memcmp(s->data,prefix,n)) return 0;
    *s=sub(*s,n,s->size);
    return 1;
}

static int skip(Str *s,const char *chars) {
    size_t i=0;
    while (i<s->size && s->data[i] && strchr(chars,s->data[i])) i++;
    *s=sub(*s,i,s->size);
    return i!=0;
}

static Str trim(Str s) {
    const char *ws=" \t\r\n\f\v";
    skip(&s,ws);
    while (s.size && s.data[s.size-1] && strchr(ws,s.data[s.size-1])) s.size--;
    return s;
}

static int word(Str *s,int value) {
    size_t i=0;
    while (i<s->size) {
        char c=s->data[i];
        if (!((c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9') ||
              c=='_' || c=='.' || c=='-' || (value && c=='+'))) break;
        i++;
    }
    *s=sub(*s,i,s->size);
    return i!=0;
}

static int literal_return(Str *s) {
    if (!take_literal(s,"{")) return 0;
    size_t end=0;
    while (end<s->size && s->data[end]!='}') end++;
    if (end==s->size) return 0;
    Str cmd=trim(sub(*s,0,end));
    *s=sub(*s,end+1,s->size);
    if (!cmd.size) return 1;
    if (!take_literal(&cmd,"return")) return 0;
    return !cmd.size || (skip(&cmd," \t") && word(&cmd,1) && !cmd.size);
}

static int scan(Str body,Doc *d,PPIndex *guards,TvfLibrary *lib,PPRegion *region) {
    if (body.size<2 || body.data[0]!='[' || body.data[body.size-1]!=']') return 0;
    Str s=trim(sub(body,1,body.size-1));
    if (!take_literal(&s,"/*") || s.size<2 || memcmp(s.data+s.size-2,"*/",2)) return 0;
    s.size-=2;
    if (memchr(s.data,'\\',s.size)) return 0;
    int any=0;
    while (s.size) {
        skip(&s," \t\r\n\f\v;");
        if (!s.size) break;
        if (take_literal(&s,"#")) {
            size_t i=0;
            while (i<s.size && s.data[i]!='\r' && s.data[i]!='\n') i++;
            s=sub(s,i,s.size);
            continue;
        }
        if (!take_literal(&s,"proc") || !skip(&s," \t")) return 0;
        take_literal(&s,"::");
        Str name=s;
        do { if (!word(&s,0)) return 0; } while (take_literal(&s,"::"));
        name.size-=s.size;
        if (!skip(&s," \t") || !take_literal(&s,"{")) return 0;
        skip(&s," \t\r\n\f\v");
        if (!take_literal(&s,"}") || !skip(&s," \t") || !literal_return(&s)) return 0;
        skip(&s," \t");
        if (s.size && s.data[0]!=';' && s.data[0]!='\r' && s.data[0]!='\n') return 0;
        any=1;
        if (lib) {
            TvfProc *entry=lib->names;
            while (entry && !equal(entry->name,name)) entry=entry->next;
            if (!entry) {
                entry=alloc_mem(d,sizeof(*entry));
                *entry=(TvfProc){.name=name,.next=lib->names};
                lib->names=entry;
            }
            pp_remember(guards,&entry->paths,region);
        }
    }
    return any;
}

int tvf_literal_library(const V *directive) {
    const V *words=svrf_field(directive,"keywords"),*args=svrf_field(directive,"arguments");
    size_t n=svrf_count(args);
    return n>=2 && svrf_count(words)==2 && equals(svrf_text(svrf_at(words,1)),"FUNCTION") &&
           scan(svrf_text(svrf_at(args,n-1)),NULL,NULL,NULL,NULL);
}

void tvf_declare(Doc *d,PPIndex *guards,TvfLibrary *lib,Str body,PPRegion *region,int certain) {
    if (!certain || !scan(body,d,guards,lib,region)) pp_remember(guards,&lib->opaque,region);
}

void tvf_check_proc(Doc *d,PPIndex *guards,const TvfLibrary *lib,V *site,PPRegion *region,int certain) {
    Str name=svrf_text(svrf_field(site,is_node(site,N_TraceName) ? "name" : "value"));
    if (!name.size || pp_reachable(lib->opaque,region)) return;
    take_literal(&name,"::");
    TvfProc *entry=lib->names;
    while (entry && !equal(entry->name,name)) entry=entry->next;
    int level=entry ? pp_coverage(guards,entry->paths,region) : 0;
    if (level<2)
        result_config_note(d,site,"semantic.tvf.undefined_procedure","Procedure not defined in TVF FUNCTION",
                           certain && !level);
}
