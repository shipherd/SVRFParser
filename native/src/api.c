#include "incremental.h"

int pathlike(Str s) { return s.size && !(s.data[0]=='<' && s.data[s.size-1]=='>'); }
svrf_status read_bytes(const char *path,char **out,size_t *len) {
    FILE *f=fopen(path,"rb");
    size_t n=0,cap=0;
    char *buf=NULL;
    svrf_status rc=SVRF_OK;
    if (!f) return SVRF_IO_ERROR;
    for (;;) {
        if (n==cap) {
            char *tmp;
            if (cap>(SIZE_MAX-1)/2) { rc=SVRF_NO_MEMORY; break; }
            cap=cap ? cap*2 : 8192; tmp=realloc(buf,cap+1);
            if (!tmp) { rc=SVRF_NO_MEMORY; break; }
            buf=tmp;
        }
        n+=fread(buf+n,1,cap-n,f);
        if (n<cap) { if (ferror(f)) rc=SVRF_IO_ERROR; break; }
    }
    fclose(f);
    if (rc!=SVRF_OK) { free(buf); return rc; }
    buf[n]=0; *out=buf; *len=n; return rc;
}
static void init_input(Doc *d,const svrf_options *options,int validating) {
    if (options) d->options=*options;
    if (!d->options.max_nesting) d->options.max_nesting=256;
    d->input=d->src; d->input_size=d->size; d->validating=validating;
}
static void finish_validation(Doc *d,const svrf_validation_options *val,const Doc *previous) {
    apply_policy(d,val);
    if (previous) {
        /* An approved edit preserves every node kind and operation name.
           These counts live in the shared seed, not in the previous result. */
        d->feature_counts=previous->feature_counts;
        d->matched_features=previous->matched_features;
        d->limited_tvf=previous->limited_tvf;
    } else if (d->snapshot) incremental_build_profile(d);
    else build_profile(d);
    d->valid=1;
    for (size_t i=0;i<d->nd;i++) if (d->diag[i].severity==SVRF_ERROR) { d->valid=0; break; }
}
static svrf_status run(Doc *d,const char *filename,const svrf_options *options,const svrf_validation_options *val) {
    Parser p={0};
    Temp *mem,*pairs=NULL;
    size_t bad,i;
    switch (setjmp(d->failure)) {
    case 0: break;
    case SVRF_NO_MEMORY: return SVRF_NO_MEMORY;
    case SVRF_LEX_ERROR:
        if (val && d->nd) d->diag[d->nd-1].code="validation.lexer_error";
        return SVRF_LEX_ERROR;
    case SVRF_LIMIT: return SVRF_LIMIT;
    default:
        if (val && d->nd) d->diag[d->nd-1].code="validation.parse_error";
        return SVRF_PARSE_ERROR;
    }
    if (filename) {
        size_t n=strlen(filename)+1;
        char *copy=alloc_mem(d,n); memcpy(copy,filename,n); d->filename=(Str){copy,n-1};
    } else d->filename=lit("<input>");
    if (val && val->companion_count) {
        if (!val->companion_paths) return SVRF_BAD_ARGUMENT;
        for (i=0;i<val->companion_count;i++) if (!val->companion_paths[i]) return SVRF_BAD_ARGUMENT;
    }
    init_input(d,options,val!=NULL);
    if (val && !val->skip_includes && (pathlike(d->filename) || val->run_directory || val->reader)) expand_source(d,val);
    if (val) {
        for (i=0;i<d->size && d->src[i] && strchr(" \t\r\n\v\f",d->src[i]);i++) {}
        if (i==d->size) {
            Span span={{0,0,1,1},{0,0,1,1}};
            input_error(d,"validation.empty_input",lit("File is empty or contains only whitespace"),span);
            return SVRF_OK;
        }
    }
    p.d=d; p.trace_pairs=&pairs; mem=lex(d,(Pos){0,0,1,1},d->size,0,&p.t,&p.n,&bad); p.limit=p.n-1;
    index_operation_sites(&p);
    d->root=program(&p);
    if (d->incremental) d->incremental=incremental_source(&p);
    release_tokens(&p,mem);
    if (val) { validate_tree(d); finish_validation(d,val,NULL); }
    return SVRF_OK;
}
static svrf_status new_buffer(const char *buf,size_t n,Doc **out) {
    Doc *d;
    if (!out) return SVRF_BAD_ARGUMENT;
    *out=NULL;
    if (!buf && n) return SVRF_BAD_ARGUMENT;
    if (n==SIZE_MAX) return SVRF_NO_MEMORY;
    d=calloc(1,sizeof(*d)); if (!d) return SVRF_NO_MEMORY;
    *out=d; d->src=malloc(n+1); if (!d->src) return SVRF_NO_MEMORY;
    if (n) memcpy(d->src,buf,n);
    d->src[n]=0; d->size=n;
    return SVRF_OK;
}
static svrf_status from_buffer(const char *buf,size_t n,const svrf_options *opts,const svrf_validation_options *val,Doc **out) {
    svrf_status rc=new_buffer(buf,n,out);
    return rc==SVRF_OK ? run(*out,val ? val->filename : NULL,opts,val) : rc;
}
static svrf_status from_file(const char *path,const svrf_options *opts,const svrf_validation_options *val,Doc **out) {
    svrf_status rc;
    Doc *d;
    if (!out) return SVRF_BAD_ARGUMENT;
    *out=NULL;
    if (!path) return SVRF_BAD_ARGUMENT;
    d=calloc(1,sizeof(*d)); if (!d) return SVRF_NO_MEMORY;
    *out=d; rc=read_bytes(path,&d->src,&d->size);
    if (rc==SVRF_OK) return run(d,path,opts,val);
    if (rc==SVRF_IO_ERROR) {
        Span span={0}; size_t n=strlen(path); char *copy;
        if (setjmp(d->failure)) return SVRF_NO_MEMORY;
        copy=alloc_mem(d,n+1); memcpy(copy,path,n+1); d->filename=(Str){copy,n};
        d->validating=val!=NULL;
        diagnostic(d,val ? "validation.read_error" : "parser.read_error",lit("Cannot read input file"),SVRF_ERROR,span);
    }
    return rc;
}
svrf_status svrf_parse(const char *buf,size_t n,const svrf_options *opts,Doc **out) {
    return from_buffer(buf,n,opts,NULL,out);
}
svrf_status svrf_parse_file(const char *path,const svrf_options *opts,Doc **out) { return from_file(path,opts,NULL,out); }
svrf_status svrf_validate(const char *buf,size_t n,const svrf_validation_options *opts,Doc **out) {
    svrf_validation_options def={0}; if (!opts) opts=&def; return from_buffer(buf,n,&opts->parser,opts,out);
}
svrf_status svrf_analyze(const char *buf,size_t n,const svrf_validation_options *opts,Doc **out) {
    svrf_validation_options def={0};
    if (!opts) opts=&def;
    svrf_status rc=new_buffer(buf,n,out);
    if (rc!=SVRF_OK) return rc;
    (*out)->analyze=1;
    return run(*out,opts->filename,&opts->parser,opts);
}
static size_t try_edit(Doc *d,const Doc *previous,const svrf_validation_options *val) {
    init_input(d,&val->parser,1);
    if (previous->options.strict!=d->options.strict || previous->options.max_nesting!=d->options.max_nesting)
        return 0;
    d->filename=lit("<input>");
    if (setjmp(d->failure)) return 0;
    size_t count=validate_rule_edit(d,previous);
    if (count) finish_validation(d,val,previous);
    return d->nd ? 0 : count;
}
svrf_status svrf_validate_incremental(const Doc *previous,const char *buf,size_t n,
                                     const svrf_options *opts,Doc **out,size_t *reused_rules) {
    svrf_validation_options val={0};
    if (reused_rules) *reused_rules=0;
    val.skip_includes=1;
    if (opts) val.parser=*opts;
    svrf_status rc=new_buffer(buf,n,out);
    if (rc!=SVRF_OK) return rc;
    if (previous && previous->incremental && previous->size==n) {
        size_t count=try_edit(*out,previous,&val);
        if (count) {
            (*out)->incremental=1;
            if (reused_rules) *reused_rules=count;
            return SVRF_OK;
        }
        /* Never publish speculative diagnostics, ASTs or partial validation state. */
        svrf_free(*out);
        rc=new_buffer(buf,n,out);
        if (rc!=SVRF_OK) return rc;
    }
    (*out)->incremental=1;
    rc=run(*out,NULL,opts,&val);
    if (rc!=SVRF_OK || !svrf_valid(*out) || (*out)->nd) (*out)->incremental=0;
    return rc;
}
svrf_status svrf_validate_file(const char *path,const svrf_validation_options *opts,Doc **out) {
    svrf_validation_options def={0}; if (!opts) opts=&def; return from_file(path,&opts->parser,opts,out);
}
