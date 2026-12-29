#include "internal.h"

typedef struct { size_t end,shift; } LiteralSpan;
typedef struct Source {
    struct Source *next;
    Str path,id,text,view;
    LiteralSpan *literals;
    size_t literal_count;
    Pos *checkpoints;
    size_t checkpoints_n;
} Source;
typedef struct Frame {
    struct Frame *parent;
    Source *source;
    Str *stack;
    size_t depth,scan,cursor,literal,ascii_depth,eq_open,extract_include;
    size_t embedded_arg,comment_arg,comment_equation_depth;
    Temp *plain_offsets;
    size_t plain_count,plain_cursor,plain_base;
    int block,commented,quote;
} Frame;
typedef struct { size_t out,len,start; Frame *frame; int synthetic; } Fragment;
struct Sources { Fragment *map; size_t n,cap; Source *files; };
typedef struct Env { struct Env *next; Str key,val; } Env;
typedef struct Branch { struct Branch *next; Env *original,*other; } Branch;
typedef struct {
    Doc *d;
    const svrf_validation_options *opts;
    Sources *sources;
    Source *files;
    Temp *buffer;
    size_t len,cap,equation_depth;
    Env *env;
    Branch *branch;
} Expand;

static int space(char c) { return c==' '||c=='\t'||c=='\f'; }
static int nl(char c) { return c=='\n'||c=='\r'; }
static int ci(Str s,const char *word) {
    size_t i,n=strlen(word);
    if (s.size!=n) return 0;
    for (i=0;i<n;i++) {
        char c=s.data[i]; if (c>='a' && c<='z') c=(char)(c-32);
        if (c!=word[i]) return 0;
    }
    return 1;
}
static Str zcopy(Doc *d,Str s) {
    char *v;
    if (s.size==SIZE_MAX) longjmp(d->failure,SVRF_NO_MEMORY);
    v=alloc_mem(d,s.size+1); if (s.size) memcpy(v,s.data,s.size); v[s.size]=0;
    return (Str){v,s.size};
}
static size_t endline(Str s,size_t i) { while (i<s.size && !nl(s.data[i])) i++; return i; }
static size_t after_nl(Str s,size_t i) {
    if (i==s.size) return i;
    return i+1+(s.data[i]=='\r' && i+1<s.size && s.data[i+1]=='\n');
}
static Str headword(Str s,size_t *i,size_t end) {
    size_t start=*i;
    if (*i<end && s.data[*i]=='#') (*i)++;
    while (*i<end && (alpha_((unsigned char)s.data[*i])||digit_((unsigned char)s.data[*i]))) (*i)++;
    return sub(s,start,*i);
}
static size_t indent(Str s,size_t i,size_t end) {
    while (i<end && space(s.data[i])) i++;
    return i;
}
static int possible(Str s,int pragma) {
    size_t i=0;
    while (i<s.size) {
        size_t j=indent(s,i,s.size); Str head=headword(s,&j,s.size);
        if (ci(head,"INCLUDE")||ci(head,"#INCLUDE")||(pragma && ci(head,"#PRAGMA"))) return 1;
        i=after_nl(s,endline(s,j));
    }
    return 0;
}
static int possible_root(Str s) {
    if (!tvf_script(s)) return possible(s,0);
    size_t cursor=0,begin,end;
    while (tvf_next(s,&cursor,&begin,&end)==TVF_LITERAL)
        if (possible(sub(s,begin,end),0)) return 1;
    return 0;
}
static void step(Str s,Pos *p,size_t end) {
    unsigned char c=(unsigned char)s.data[p->byte]; int valid;
    if (c=='\r' || c=='\n') {
        if (c=='\r' && p->byte+1<end && s.data[p->byte+1]=='\n') { p->byte++; p->offset++; }
        p->byte++; p->offset++; p->line++; p->column=1;
    } else {
        p->byte+=c<128 ? 1 : utf8_width((const unsigned char *)s.data+p->byte,end-p->byte,&valid);
        p->offset++; p->column++;
    }
}
/* Only the static prefix contributes to lookahead. Keep one logical newline
   per join and the original bytes for replacements, diagnostics and output. */
static void literal_view(Doc *d,Source *s) {
    size_t cursor=0,begin,end,size=0;
    while (tvf_next(s->text,&cursor,&begin,&end)==TVF_LITERAL) {
        s->literal_count++;
        size+=end-begin+1; /* Each separator fits inside the omitted Tcl wrapper. */
    }
    if (!size) { s->view=(Str){"",0}; return; }
    char *view=alloc_mem(d,size);
    s->literals=alloc_array(d,s->literal_count,sizeof(*s->literals));
    cursor=0;
    size_t at=0;
    for (size_t i=0;i<s->literal_count;i++) {
        tvf_next(s->text,&cursor,&begin,&end);
        size_t len=end-begin;
        s->literals[i]=(LiteralSpan){at+len,begin-at};
        memcpy(view+at,s->text.data+begin,len);
        at+=len;
        view[at++]='\n';
    }
    view[at-1]=0;
    s->view=(Str){view,at-1};
}
static LiteralSpan literal_at(Frame *f,size_t offset) {
    Source *s=f->source;
    if (!s->literals) return (LiteralSpan){s->text.size,0};
    /* Events are visited in order, independently for each inclusion. */
    while (f->literal+1<s->literal_count && offset>s->literals[f->literal].end) f->literal++;
    return s->literals[f->literal];
}
static Source *source(Expand *x,Str path,Str id,Str bytes) {
    Pos p={0,0,1,1};
    Source *s=alloc_mem(x->d,sizeof(*s));
    *s=(Source){0}; s->next=x->files; x->sources->files=x->files=s;
    s->path=path; s->id=id; s->text=bytes;
    if (tvf_script(bytes)) literal_view(x->d,s);
    else s->view=bytes;
    s->checkpoints=alloc_array(x->d,bytes.size/4096+2,sizeof(Pos));
    s->checkpoints[0]=p; s->checkpoints_n=1;
    while (p.byte<bytes.size) {
        step(bytes,&p,bytes.size);
        if (p.byte-s->checkpoints[s->checkpoints_n-1].byte>=4096) s->checkpoints[s->checkpoints_n++]=p;
    }
    return s;
}
static Pos position(const Source *s,size_t b) {
    size_t lo=0,hi=s->checkpoints_n;
    Pos p;
    while (hi-lo>1) {
        size_t m=lo+(hi-lo)/2;
        if (s->checkpoints[m].byte<=b) lo=m; else hi=m;
    }
    p=s->checkpoints[lo];
    while (p.byte<b) step(s->text,&p,b);
    return p;
}
static svrf_location original(Frame *f,size_t a,size_t b) {
    svrf_location loc;
    if (b<a) b=a;
    loc.filename=f->source->id; loc.source=sub(f->source->text,a,b);
    loc.span=(Span){position(f->source,a),position(f->source,b)};
    loc.include_stack=f->stack; loc.include_depth=f->depth; return loc;
}
static Fragment *fragment(const Sources *s,size_t pos) {
    size_t lo=0,hi=s->n;
    while (hi-lo>1) { size_t m=lo+(hi-lo)/2; if (s->map[m].out<=pos) lo=m; else hi=m; }
    return s->map+lo;
}
svrf_location svrf_locate(const Doc *d,Span span) {
    svrf_location loc={0};
    Fragment *a,*b;
    size_t first,last;
    if (!d) return loc;
    loc.filename=d->filename; loc.span=span; loc.source=svrf_source(d,span);
    if (!d->sources || !d->sources->n || span.end.byte>d->size || span.begin.byte>span.end.byte) return loc;
    a=fragment(d->sources,span.begin.byte);
    b=fragment(d->sources,span.end.byte-(span.end.byte>span.begin.byte));
    first=a->start+(a->synthetic ? 0 : span.begin.byte-a->out);
    last=a->frame==b->frame ? b->start+(b->synthetic ? 0 : span.end.byte-b->out) : a->start+(a->synthetic ? 0 : a->len);
    return original(a->frame,first,last);
}
/* Invert literal_view for a physical byte boundary inside a braced literal. */
static size_t literal_offset(const Source *s,size_t byte) {
    size_t lo=0,hi=s->literal_count;
    while (lo<hi) {
        size_t m=lo+(hi-lo)/2;
        LiteralSpan part=s->literals[m];
        if (part.end+part.shift<byte) lo=m+1; else hi=m;
    }
    if (lo==s->literal_count || byte<s->literals[lo].shift) return SIZE_MAX;
    size_t offset=byte-s->literals[lo].shift;
    return lo && offset<=s->literals[lo-1].end ? SIZE_MAX : offset;
}
Str protected_source(const Doc *d,Span span) {
    svrf_location loc=svrf_locate(d,span);
    if (!d->njoin || !loc.source.size || !d->sources || !d->sources->n) return loc.source;
    const Source *s=fragment(d->sources,span.begin.byte)->frame->source;
    if (!s->literals) return loc.source;
    /* Preserve INCLUDE spelling, but omit Tcl between the original literals. */
    size_t begin=literal_offset(s,loc.span.begin.byte),end=literal_offset(s,loc.span.end.byte);
    return begin<=end && end<=s->view.size ? sub(s->view,begin,end) : loc.source;
}
static void append(Expand *x,Frame *f,size_t start,size_t end,int synthetic) {
    size_t count=synthetic ? 1 : end-start;
    Sources *s=x->sources;
    if (!count) return;
    if (x->len>=SIZE_MAX-count) longjmp(x->d->failure,SVRF_NO_MEMORY);
    if (x->len+count+1>x->cap) {
        size_t cap=doubled(x->d,x->cap,1);
        if (cap<x->len+count+1) cap=x->len+count+1;
        temp_resize(x->d,x->buffer,cap); x->cap=cap;
    }
    if (s->n==s->cap) {
        size_t cap=doubled(x->d,s->cap,sizeof(Fragment));
        Fragment *m=alloc_array(x->d,cap,sizeof(*m));
        if (s->n) memcpy(m,s->map,s->n*sizeof(*m));
        s->map=m; s->cap=cap;
    }
    s->map[s->n++]=(Fragment){x->len,count,start,f,synthetic};
    memcpy((char *)x->buffer->data+x->len,synthetic ? "\n" : f->source->text.data+start,count); x->len+=count;
}
static Frame *frame(Expand *x,Frame *parent,Source *s,int commented) {
    Frame *f=alloc_mem(x->d,sizeof(*f));
    memset(f,0,sizeof(*f)); f->parent=parent; f->source=s; f->commented=commented; f->eq_open=SIZE_MAX;
    f->extract_include=f->embedded_arg=f->comment_arg=SIZE_MAX;
    if (parent) {
        f->depth=parent->depth+1;
        f->stack=alloc_array(x->d,f->depth,sizeof(Str));
        if (parent->depth) memcpy(f->stack,parent->stack,parent->depth*sizeof(Str));
        f->stack[f->depth-1]=parent->source->id;
    }
    return f;
}
static void issue(Expand *x,Frame *f,size_t a,size_t b,const char *code,const char *msg) {
    svrf_location loc=original(f,a,b);
    diagnostic(x->d,code,lit(msg),SVRF_ERROR,loc.span); x->d->diag[x->d->nd-1].origin=loc;
}
static Env *binding(Env *env,Str name) {
    for (;env;env=env->next) if (equal(env->key,name)) return env;
    return NULL;
}
static Env *bind(Doc *d,Env *tail,Str name,Str val) {
    Env *e=alloc_mem(d,sizeof(*e)); e->next=tail; e->key=name; e->val=val; return e;
}
static int comment_at(Str s,size_t i) {
    return i+1<s.size && s.data[i]=='/' && (s.data[i+1]=='/' || s.data[i+1]=='*');
}
/* Include and pragma arguments use a line slice; a directive head may span lines. */
static size_t skip_gap(Str s,size_t i) {
    for (;;) {
        while (i<s.size && (space(s.data[i]) || nl(s.data[i]))) i++;
        if (!comment_at(s,i)) return i;
        if (s.data[i+1]=='/') i=endline(s,i);
        else {
            size_t k=i+2;
            while (k+1<s.size && !(s.data[k]=='*' && s.data[k+1]=='/')) k++;
            if (k+1>=s.size) return i;
            i=k+2;
        }
    }
}
/* postprocess_bounds only recognizes a complete shell command. */
static int postprocess_open(Str s,size_t i) {
    if (!ci(headword(s,&i,s.size),"PEX")) return 0;
    i=skip_gap(s,i);
    if (!ci(headword(s,&i,s.size),"NETLIST")) return 0;
    i=skip_gap(s,i);
    if (!ci(headword(s,&i,s.size),"POSTPROCESS")) return 0;
    i=skip_gap(s,i);
    return i<s.size && s.data[i]=='[';
}
static int argument(Doc *d,Str s,size_t *idx,Str *value) {
    size_t i=skip_gap(s,*idx),a=i;
    char q;
    if (i==s.size) { *idx=i; return 0; }
    q=s.data[i];
    if (q=='"' || q=='\'') {
        i++;
        while (i<s.size) {
            char c=s.data[i++];
            if (c==q) { *idx=i; *value=decoded(d,sub(s,a,i)); return 1; }
            if (c=='\\' && i<s.size) i++;
        }
        return -1;
    }
    while (i<s.size && !space(s.data[i]) && !nl(s.data[i]) && s.data[i]!='\v' && !comment_at(s,i)) i++;
    if (i==a) return -1;
    *idx=i; *value=sub(s,a,i); return 1;
}
static const char *include_env(Doc *d,Str name) {
    const char *value=getenv(zcopy(d,name).data);
#if defined(__MSYS__) || defined(__CYGWIN__)
    /* Windows launchers can uppercase keys before handing them to the POSIX runtime. */
    if (!value) {
        Str key=upper(d,name);
        if (!equal(key,name)) value=getenv(zcopy(d,key).data);
    }
#endif
    return value;
}
static void observe(Expand *x,Str head,Str args) {
    if (ci(head,"#IFDEF")||ci(head,"#IFDEF_EXP")||ci(head,"#IFNDEF")) {
        Branch *b=alloc_mem(x->d,sizeof(*b)); b->next=x->branch; b->other=x->env; b->original=x->env; x->branch=b;
    } else if (ci(head,"#ELSE") && x->branch) { x->branch->other=x->env; x->env=x->branch->original; }
    else if (ci(head,"#ENDIF") && x->branch) {
        Env *e,*merged=NULL;
        for (e=x->env;e;e=e->next) if (binding(x->env,e->key)==e) {
            Env *other=binding(x->branch->other,e->key);
            if (other && equal(other->val,e->val)) merged=bind(x->d,merged,e->key,e->val);
        }
        x->env=merged; x->branch=x->branch->next;
    } else if (ci(head,"#PRAGMA")) {
        Str kind,name,val,extra; size_t i=0; const char *actual;
        if (argument(x->d,args,&i,&kind)!=1 || (!ci(kind,"ENV")&&!ci(kind,"DEFENV")) ||
            argument(x->d,args,&i,&name)!=1 || argument(x->d,args,&i,&val)!=1 || argument(x->d,args,&i,&extra)!=0 ||
            memchr(name.data,0,name.size) || memchr(val.data,'$',val.size)) return;
        actual=include_env(x->d,name);
        if (!actual || (!*actual && ci(kind,"DEFENV"))) x->env=bind(x->d,x->env,name,val);
    }
}
static Str substitute(Expand *x,Str path) {
    size_t i=0,begin=0;
    Str result=lit("");
    while (i<path.size) {
        size_t first,j; Str name,val; Env *e; const char *env;
        if (path.data[i]!='$') { i++; continue; }
        result=join(x->d,result,sub(path,begin,i)); i++;
        if (i<path.size && path.data[i]=='{') {
            first=++i; while (i<path.size && path.data[i]!='}') i++;
            if (i==path.size) return path;
            j=i++;
        } else {
            first=i; while (i<path.size && (alpha_((unsigned char)path.data[i])||digit_((unsigned char)path.data[i]))) i++;
            j=i;
        }
        if (j==first) return path;
        name=sub(path,first,j); e=binding(x->env,name);
        if (e) val=e->val;
        else { env=include_env(x->d,name); if (!env) return path; val=lit(env); }
        result=join(x->d,result,val); begin=i;
    }
    return join(x->d,result,sub(path,begin,path.size));
}
static int sep(char c) {
#if defined(_WIN32) || defined(__MSYS__) || defined(__CYGWIN__)
    return c=='/'||c=='\\';
#else
    return c=='/';
#endif
}
static int absolute(Str path) {
    return path.size && (sep(path.data[0]) || (path.size>2 && path.data[1]==':' && sep(path.data[2])));
}
static Str normalized(Doc *d,Str path) {
    size_t i=0,n=0,depth=0,base;
    char *s=alloc_mem(d,path.size+2);
    size_t *positions=alloc_array(d,path.size/2+2,sizeof(size_t));
    int rooted=absolute(path);
    if (path.size>=2 && path.data[1]==':') { s[n++]=path.data[i++]; s[n++]=path.data[i++]; }
    if (i<path.size && sep(path.data[i])) {
        s[n++]='/'; i++;
        if (i==1 && i<path.size && sep(path.data[i])) { s[n++]='/'; i++; }
    }
    base=n;
    while (i<path.size) {
        size_t a;
        while (i<path.size && sep(path.data[i])) i++;
        a=i; while (i<path.size && !sep(path.data[i])) i++;
        if (a==i || (i-a==1 && path.data[a]=='.')) continue;
        if (i-a==2 && path.data[a]=='.' && path.data[a+1]=='.') {
            if (depth) { n=positions[--depth]; continue; }
            if (rooted) continue;
        } else positions[depth++]=n;
        if (n>base && s[n-1]!='/') s[n++]='/';
        memcpy(s+n,path.data+a,i-a); n+=i-a;
    }
    if (!n) s[n++]='.';
    s[n]=0; return (Str){s,n};
}
Str normalized_path(Doc *d,Str path) { return normalized(d,path); }
int is_document(const Doc *d,Str id) {
    Source *s;
    for (s=d->sources ? d->sources->files : NULL;s;s=s->next) if (same_file(s->id,id)) return 1;
    return 0;
}
int same_file(Str a,Str b) {
#ifdef _WIN32
    size_t i;
    if (a.size!=b.size) return 0;
    for (i=0;i<a.size;i++) {
        char x=a.data[i],y=b.data[i];
        if (x>='a'&&x<='z') x=(char)(x-32);
        if (y>='a'&&y<='z') y=(char)(y-32);
        if (x!=y) return 0;
    }
    return 1;
#else
    return equal(a,b);
#endif
}
static int bare_path(Str path) {
    size_t opening=SIZE_MAX;
    for (size_t i=0;i<path.size;i++) {
        char c=path.data[i];
        if (c=='"' || c=='\'' || (c=='/' && opening!=SIZE_MAX)) return 0;
        if (c=='{') {
            if (opening!=SIZE_MAX || !i || path.data[i-1]!='$') return 0;
            opening=i;
        } else if (c=='}') {
            if (opening==SIZE_MAX || i==opening+1) return 0;
            opening=SIZE_MAX;
        }
    }
    return opening==SIZE_MAX;
}
static Frame *include_at(Expand *x,Frame *f,Str args,size_t a,size_t b,int commented) {
    Doc *d=x->d; Str path,extra,bytes,id; size_t start=skip_gap(args,0),i=start; Source *s; Frame *ancestor;
    if (argument(d,args,&i,&path)!=1 || !path.size || argument(d,args,&i,&extra)!=0 ||
        (args.data[start]!='"' && args.data[start]!='\'' && !bare_path(path))) {
        issue(x,f,a,b,"validation.include.invalid_syntax","INCLUDE requires one filename"); return f;
    }
    /* Check both sides of substitution: getenv takes a NUL-terminated key,
       and a pragma default can itself contain a NUL. */
    if (!memchr(path.data,0,path.size)) path=substitute(x,path);
    if (memchr(path.data,0,path.size)) { issue(x,f,a,b,"validation.include.invalid_path","Invalid include path"); return f; }
    if (memchr(path.data,'$',path.size)) { issue(x,f,a,b,"validation.include.unresolved_variable","Unresolved include path variable"); return f; }
    if (!absolute(path) && x->opts->run_directory) path=join(d,join(d,lit(x->opts->run_directory),lit("/")),path);
    id=path=normalized(d,path);
    /* A reader identity may spell a different request path. Only compare
       identities once the reader has resolved the requested path. */
    int (*same)(Str,Str)=x->opts->reader ? equal : same_file;
    for (s=x->files;s && !same(s->path,path);s=s->next) {}
    if (!s) {
        svrf_status rc;
        if (x->opts->reader) {
            id=path; bytes=lit("");
            rc=x->opts->reader(x->opts->reader_context,path,&bytes,&id);
            if (rc==SVRF_OK && ((!bytes.data && bytes.size)||(!id.data && id.size))) rc=SVRF_BAD_ARGUMENT;
            if (rc==SVRF_OK) {
                id=id.size ? zcopy(d,id) : path;
                for (s=x->files;s && !same(s->id,id);s=s->next) {}
                if (!s) s=source(x,path,id,zcopy(d,bytes));
            }
        } else {
            char *buf=NULL; size_t size=0; Temp *owned=temp_new(d);
            rc=read_bytes(path.data,&buf,&size); owned->data=buf;
            if (rc==SVRF_OK) s=source(x,path,id,(Str){buf,size});
        }
        if (rc==SVRF_NO_MEMORY) longjmp(d->failure,SVRF_NO_MEMORY);
        if (rc!=SVRF_OK) { issue(x,f,a,b,"validation.include.missing_file","Cannot read included file"); return f; }
    }
    for (ancestor=f;ancestor;ancestor=ancestor->parent) if (same(ancestor->source->id,s->id)) {
        issue(x,f,a,b,"validation.include.cycle","Include cycle detected"); return f;
    }
    return frame(x,f,s,commented);
}
static void embedded_argument(Doc *d,Frame *f,Str s,size_t i) {
    Str head=headword(s,&i,s.size),second;
    if (ci(head,"VARIABLE")) {
        if (argument(d,s,&i,&second)!=1) return;
    } else if (ci(head,"DRC")) {
        Str third;
        i=skip_gap(s,i); second=headword(s,&i,s.size);
        i=skip_gap(s,i); third=headword(s,&i,s.size);
        if (!((ci(second,"RESULTS") && ci(third,"DATABASE")) ||
              (ci(second,"SUMMARY") && ci(third,"REPORT")))) return;
    } else if (ci(head,"LAYOUT") || ci(head,"SOURCE")) {
        i=skip_gap(s,i); second=headword(s,&i,s.size);
        if (!ci(second,"PATH") && !ci(second,"PRIMARY") &&
            !(ci(head,"LAYOUT") && (ci(second,"PATH2") || ci(second,"PRIMARY2")))) return;
    } else return;
    if (f->block) f->comment_arg=skip_gap(s,i);
    else f->embedded_arg=skip_gap(s,i);
}
static svrf_visit collect_plain(void *ctx,const V *v) {
    Frame *f=ctx;
    if (!is_node(v,N_EncryptedBlock)) return SVRF_VISIT_CHILDREN;
    if (equals(svrf_text(svrf_field(v,"parse_status")),"plaintext")) {
        if (f->plain_offsets->data) ((size_t *)f->plain_offsets->data)[f->plain_count]=svrf_node_span(v).begin.byte;
        f->plain_count++;
    }
    return SVRF_SKIP_CHILDREN;
}
static int compare_offset(const void *left,const void *right) {
    size_t a=*(const size_t *)left,b=*(const size_t *)right;
    return a>b ? 1 : a<b ? -1 : 0;
}
static int separator(Frame *f) {
    Str s=f->source->text;
    return f->parent && (!s.size || !nl(s.data[s.size-1]));
}
static int plain_in_parent(Expand *x,Frame *f,size_t offset) {
    if (!f->plain_offsets || f->cursor!=f->plain_cursor) {
        /* This exact occurrence, with earlier includes already expanded.
           The proof parse has no reader; a guessed macro scope cannot open files. */
        svrf_result *r=NULL;
        if (f->plain_offsets) temp_drop(x->d,f->plain_offsets);
        f->plain_offsets=temp_new(x->d); f->plain_count=0;
        f->plain_cursor=f->cursor; f->plain_base=x->len;
        size_t size=x->len;
        for (Frame *g=f;g;g=g->parent) {
            size_t n=g->source->text.size-g->cursor;
            if (n>=SIZE_MAX-size) longjmp(x->d->failure,SVRF_NO_MEMORY);
            size+=n+(size_t)separator(g);
        }
        Temp *buf=temp_new(x->d); temp_resize(x->d,buf,size ? size : 1);
        char *text=buf->data;
        if (x->len) memcpy(text,x->buffer->data,x->len);
        size_t at=x->len;
        for (Frame *g=f;g;g=g->parent) {
            Str s=g->source->text; size_t n=s.size-g->cursor;
            if (n) memcpy(text+at,s.data+g->cursor,n);
            at+=n; if (separator(g)) text[at++]='\n';
        }
        svrf_options opt=x->opts->parser; opt.strict=0;
        svrf_status rc=svrf_parse(text,size,&opt,&r);
        if (rc==SVRF_OK) rc=svrf_walk(svrf_root(r),collect_plain,f);
        if (rc==SVRF_OK && f->plain_count) {
            f->plain_offsets->data=f->plain_count<=SIZE_MAX/sizeof(size_t) ? malloc(f->plain_count*sizeof(size_t)) : NULL;
            if (!f->plain_offsets->data) rc=SVRF_NO_MEMORY;
            else {
                f->plain_count=0;
                rc=svrf_walk(svrf_root(r),collect_plain,f);
                qsort(f->plain_offsets->data,f->plain_count,sizeof(size_t),compare_offset);
            }
        }
        svrf_free(r); temp_drop(x->d,buf);
        if (rc==SVRF_NO_MEMORY) longjmp(x->d->failure,rc);
    }
    size_t key=f->plain_base+(offset-f->plain_cursor);
    return f->plain_count && bsearch(&key,f->plain_offsets->data,f->plain_count,sizeof(size_t),compare_offset)!=NULL;
}
static int plain(Expand *x,Frame *f,size_t offset,size_t start,size_t close) {
    Str payload=sub(f->source->view,start,close);
    svrf_result *r=NULL;
    svrf_status rc;
    int found=0;
    if (!possible(payload,1)) return 0;
    rc=svrf_parse(payload.data,payload.size,NULL,&r);
    if (rc==SVRF_OK && !svrf_diagnostic_count(r)) {
        unsigned flags=protected_evidence(svrf_field(svrf_root(r),"statements"));
        found=(flags&(PAY_DECK|PAY_UNKNOWN))==PAY_DECK;
    }
    svrf_free(r); if (rc==SVRF_NO_MEMORY) longjmp(x->d->failure,rc);
    if (found) return 1;
    LiteralSpan span=literal_at(f,offset);
    /* A parent parse of the opening literal alone cannot prove a split payload. */
    return close<=span.end && plain_in_parent(x,f,offset+span.shift);
}
void expand_source(Doc *d,const svrf_validation_options *opts) {
    Expand x={0};
    Frame *f; Str root={d->src,d->size};
    if (!possible_root(root)) return;
    x.d=d; x.opts=opts; x.sources=alloc_mem(d,sizeof(*x.sources)); memset(x.sources,0,sizeof(*x.sources)); x.buffer=temp_new(d);
    Str entry=normalized(d,d->filename);
    f=frame(&x,NULL,source(&x,entry,entry,root),0);
    while (f) {
        Str s=f->source->view;
        size_t a=f->scan,b,j,k,h;
        size_t *equation_depth=f->commented ? &f->comment_equation_depth : &x.equation_depth;
        Str head;
        if (a==s.size) {
            size_t end=f->source->text.size;
            append(&x,f,f->cursor,end,0);
            if (separator(f)) append(&x,f,end,end,1);
            if (f->plain_offsets) { temp_drop(d,f->plain_offsets); f->plain_offsets=NULL; }
            f=f->parent; continue;
        }
        b=endline(s,a); f->scan=after_nl(s,b); h=j=indent(s,a,b); head=headword(s,&j,b);
        size_t arg=indent(s,j,b);
        int eq_local=!f->block && *equation_depth && ci(head,"INCLUDE") && arg<b &&
                     (s.data[arg]=='=' || s.data[arg]=='(');
        if (!eq_local && !f->quote && (j==b || s.data[j]!=':') && (ci(head,"INCLUDE")||ci(head,"#INCLUDE")) && (!f->block || !opts->ignore_commented_includes) &&
            h!=f->extract_include && (h!=(f->block ? f->comment_arg : f->embedded_arg)||ci(head,"#INCLUDE"))) {
            LiteralSpan span=literal_at(f,a);
            append(&x,f,f->cursor,a+span.shift,0);
            f->cursor=(f->scan<span.end ? f->scan : span.end)+span.shift;
            f=include_at(&x,f,sub(s,j,b),h+span.shift,f->cursor,f->block||f->commented); continue;
        }
        if (!f->quote && !f->block && !f->commented && head.size && head.data[0]=='#') observe(&x,head,sub(s,j,b));
        size_t first=h;
        for (k=h;k<b;) {
            char c=s.data[k++];
            if (k-1==first && !f->quote && !*equation_depth &&
                (c=='D'||c=='d'||c=='L'||c=='l'||c=='S'||c=='s'||c=='V'||c=='v'))
                embedded_argument(d,f,s,first);
            if (f->block) {
                if (c=='*' && k<b && s.data[k]=='/') { f->block=0; k++; first=indent(s,k,b); }
                continue;
            }
            if (f->quote) {
                if (c=='\\') { if (k==b) { k++; break; } k++; }
                else if (c==f->quote) f->quote=0;
                continue;
            }
            if (c=='@'||(c=='/'&&k<b&&s.data[k]=='/')) break;
            if (c=='/'&&k<b&&s.data[k]=='*') { f->block=1; k++; continue; }
            if (c=='"'||c=='\'') { f->quote=c; continue; }
            if (c=='[' && (*equation_depth || f->eq_open==k-1)) (*equation_depth)++;
            else if (c==']' && *equation_depth) (*equation_depth)--;
            else if (!*equation_depth && (c=='P'||c=='p') &&
                     (k<2 || !(alpha_((unsigned char)s.data[k-2])||digit_((unsigned char)s.data[k-2])||s.data[k-2]=='.'||s.data[k-2]==':'))) {
                const unsigned char *data=(const unsigned char *)s.data;
                size_t open=thickness_opening(data,k-1,s.size),end;
                f->extract_include=extract_include_offset(data,k-1,s.size);
                if (open!=SIZE_MAX) f->eq_open=open;
                else if (postprocess_bounds(data,k-1,s.size,&open,&end)) {
                    k=end; b=endline(s,k); f->scan=after_nl(s,b); continue;
                } else if (f->source->literals && postprocess_open(s,k-1)) {
                    f->scan=s.size; break;
                }
            }
            if ((f->ascii_depth && (c=='{'||c=='}')) ||
                ((c=='D'||c=='d'||(f->ascii_depth && (c=='E'||c=='e'||c=='F'||c=='f'))) &&
                 (k<2 || !(alpha_((unsigned char)s.data[k-2])||digit_((unsigned char)s.data[k-2])||s.data[k-2]=='.')))) {
                size_t open,end;
                if (ascii_marker((const unsigned char *)s.data,k-1,s.size,&f->ascii_depth,&open,&end)) {
                    if (end==SIZE_MAX) { f->scan=s.size; break; }
                    k=end; b=endline(s,k); f->scan=after_nl(s,b); continue;
                }
            }
            if ((c=='t'||c=='T'||c=='l'||c=='L') &&
                (k==1 || !(alpha_((unsigned char)s.data[k-2])||digit_((unsigned char)s.data[k-2])))) {
                size_t open,end=SIZE_MAX;
                const unsigned char *data=(const unsigned char *)s.data;
                int body=0;
                if (c=='t'||c=='T') body=tvf_bounds(data,k-1,s.size,&open,&end);
                else if (k==1 || (data[k-2]!='.' && data[k-2]!=':'))
                    body=litho_bounds(data,k-1,s.size,&open,&end);
                if (body) {
                    if (end==SIZE_MAX) { f->scan=s.size; break; }
                    k=end; b=endline(s,k); f->scan=after_nl(s,b); continue;
                }
            }
            if (c=='#') {
                size_t n=k-1; Str word=headword(s,&n,b);
                if (ci(word,"#ENCRYPT")||ci(word,"#DECRYPT")) {
                    size_t close=closing_crypt((const unsigned char *)s.data,n,s.size);
                    if (f->source->literals && close==s.size) { f->scan=s.size; break; }
                    if (!plain(&x,f,k-1,n,close)) { f->scan=after_nl(s,endline(s,close)); break; }
                }
            }
        }
        if (k<=b) f->quote=0;
    }
    if (!x.buffer->data) temp_resize(d,x.buffer,1);
    d->src=x.buffer->data; d->size=x.len; d->src[d->size]=0; x.buffer->data=NULL; temp_drop(d,x.buffer);
    d->sources=x.sources;
}
