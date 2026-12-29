#include "svrf.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#if defined(_MSC_VER) || defined(__MINGW32__)
#include <fcntl.h>
#include <io.h>
#endif

static int binary_stream(FILE *stream) {
#if defined(_MSC_VER) || defined(__MINGW32__)
    int fd=_fileno(stream);
    return fd>=0 && _setmode(fd,_O_BINARY)!=-1;
#else
    (void)stream;
    return 1;
#endif
}

typedef enum { AST, SUMMARY, RULES, FORMAT, DIAGNOSTICS, STATEMENTS, PROFILE } Output;
typedef struct { size_t rules,opaque,plaintext,partial; } Stats;
static int str_eq(svrf_string s,const char *t) { return s.size==strlen(t) && !memcmp(s.data,t,s.size); }
typedef struct { FILE *out; Output mode; Stats *stats; int failed; } Inspection;
static svrf_visit inspect_node(void *ctx,const svrf_value *v) {
    Inspection *c=ctx;
    const char *kind=svrf_node_kind(v);
    if (!strcmp(kind,"RuleCheckBlock")) {
        c->stats->rules++;
        if (c->mode==RULES) {
            svrf_string s=svrf_text(svrf_field(v,"name"));
            if (fwrite(s.data,1,s.size,c->out)!=s.size || fputc('\n',c->out)==EOF) { c->failed=1; return SVRF_STOP; }
        }
    } else if (!strcmp(kind,"EncryptedBlock")) {
        svrf_string s=svrf_text(svrf_field(v,"parse_status"));
        if (str_eq(s,"opaque")) c->stats->opaque++; else if (str_eq(s,"plaintext")) c->stats->plaintext++; else c->stats->partial++;
    }
    return SVRF_VISIT_CHILDREN;
}
typedef struct { svrf_validation_options options; int validate,origins,spans,fail_on_warnings,binary_format; FILE *out; } Config;
static svrf_status input(Config *config,svrf_result **out) {
    char *buf=NULL;
    size_t n=0,cap=0;
    svrf_status rc;
    if (!binary_stream(stdin)) return SVRF_IO_ERROR;
    do {
        char *tmp;
        size_t read;
        if (cap>SIZE_MAX/2) { free(buf); return SVRF_NO_MEMORY; }
        cap=cap ? cap*2 : 8192; tmp=realloc(buf,cap);
        if (!tmp) { free(buf); return SVRF_NO_MEMORY; }
        buf=tmp; read=fread(buf+n,1,cap-n,stdin); n+=read;
    } while (n==cap);
    rc=ferror(stdin) ? SVRF_IO_ERROR : config->validate ? svrf_validate(buf,n,&config->options,out) : svrf_parse(buf,n,&config->options.parser,out);
    free(buf); return rc;
}
static int process(const char *path,Output mode,Config *config) {
    svrf_result *r=NULL;
    if (mode==FORMAT && config->out==stdout && !config->binary_format) {
        if (fflush(stdout) || !binary_stream(stdout)) { fputs("Cannot set formatted output to binary mode\n",stderr); return 1; }
        config->binary_format=1;
    }
    svrf_status status=!strcmp(path,"-") ? input(config,&r) : config->validate ? svrf_validate_file(path,&config->options,&r) :
                       svrf_parse_file(path,&config->options.parser,&r);
    size_t count=svrf_diagnostic_count(r);
    Stats stats={0};
    Inspection scan={config->out,mode,&stats,0};
    FILE *out=config->out;
    int rc=status==SVRF_OK ? 0 : 1;
    int (*write_tree)(FILE *,const svrf_value *)=config->spans ? svrf_write_json_with_spans : svrf_write_json;
    if (mode==AST && !rc) rc=write_tree(out,svrf_root(r)) || fputc('\n',out)==EOF;
    else if (mode==PROFILE) { if (svrf_write_profile(out,r) || fputc('\n',out)==EOF) rc=1; }
    else if (mode==STATEMENTS && !rc) {
        const svrf_value *items=svrf_field(svrf_root(r),"statements"); size_t i;
        for (i=0;i<svrf_count(items);i++) if (write_tree(out,svrf_at(items,i))||fputc('\n',out)==EOF) { rc=1; break; }
    }
    else if (mode==FORMAT && !rc) {
        const svrf_value *items=svrf_field(svrf_root(r),"statements");
        int script=svrf_count(items)==1 && !strcmp(svrf_node_kind(svrf_at(items,0)),"TvfScript");
        rc=svrf_write_svrf(out,svrf_root(r)) || (!script && fputc('\n',out)==EOF);
    }
    else if (mode==DIAGNOSTICS) {
        if ((config->origins ? svrf_write_diagnostics_with_origins(out,r) : svrf_write_diagnostics(out,r)) || fputc('\n',out)==EOF) rc=1;
    }
    else if ((mode==SUMMARY || mode==RULES) && !rc) rc=svrf_walk(svrf_root(r),inspect_node,&scan)!=SVRF_OK || scan.failed;
    if (mode==SUMMARY) {
        fprintf(out,"{\"status\":%d,\"diagnostics\":%zu,\"rules\":%zu,\"opaque\":%zu,\"plaintext\":%zu,\"partial\":%zu",
                (int)status,count,stats.rules,stats.opaque,stats.plaintext,stats.partial);
        if (config->validate) {
            svrf_policy_counts p=svrf_policy(r);
            fprintf(out,",\"valid\":%s,\"raw_unresolved\":%zu,\"deduped_unresolved\":%zu,\"manifest_resolved\":%zu,\"remaining_unresolved\":%zu",
                    svrf_valid(r) ? "true" : "false",p.raw_unresolved,p.deduped_unresolved,p.manifest_resolved,p.remaining_unresolved);
        }
        fputs("}\n",out);
    }
    if (status!=SVRF_OK && mode!=SUMMARY) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
        if (d) fprintf(stderr,"%s at %zu:%zu\n",d->code,d->span.begin.line,d->span.begin.column);
        else fprintf(stderr,"Parser status: %d\n",(int)status);
    }
    if (config->validate && !svrf_valid(r)) rc=1;
    if (config->fail_on_warnings && count) rc=1;
    svrf_free(r); return rc;
}
static int paths(const char *path,Output mode,Config *opts) {
    FILE *f=!strcmp(path,"-") ? stdin : fopen(path,"rb");
    char *buf=NULL;
    size_t n=0,cap=0;
    int rc=0,ch;
    if (!f) return 2;
    do {
        ch=fgetc(f);
        if (ch=='\n'||ch==EOF) {
            if (n && buf[n-1]=='\r') n--;
            if (n) { buf[n]=0; if (!strcmp(buf,"-")) rc=2; else rc|=process(buf,mode,opts); }
            n=0;
        } else {
            if (!ch) { rc=2; break; }
            if (n+1>=cap) {
                char *tmp;
                if (cap>SIZE_MAX/2) { rc=2; break; }
                cap=cap ? cap*2 : 128; tmp=realloc(buf,cap);
                if (!tmp) { rc=2; break; } buf=tmp;
            }
            buf[n++]=(char)ch;
        }
    } while (ch!=EOF);
    if (ferror(f)) rc=2;
    if (f!=stdin) fclose(f);
    free(buf); return rc;
}
static void usage(FILE *out) {
    fputs("Usage: svrfparse [options] FILE... | --files-from LIST\n"
          "Outputs: --ast (default), --statements, --rules, --summary, --format, --diagnostics, --profile\n"
          "Parsing: --strict, --fail-on-warnings, --spans (AST), --origins (diagnostics), --output NEWFILE\n"
          "Validation: --validate, --practical, --manifest JSON, --companion FILE,\n"
          "            --run-directory DIR, --no-includes, --ignore-commented-includes, --no-classify-external\n"
          "Use - for stdin; -- ends option processing. Filenames need no special extension.\n",out);
}
int main(int argc,char **argv) {
    Config opts={0};
    Output mode=AST;
    int i,rc=0,seen=0,options=1;
    const char **companions=NULL;
    svrf_manifest *manifest=NULL;
    opts.out=stdout;
    if (argc==2 && !strcmp(argv[1],"--help")) { usage(stdout); return 0; }
    for (i=1;i<argc;i++) {
        if (options && !strcmp(argv[i],"--")) { options=0; continue; }
        if (options && !strcmp(argv[i],"--strict")) opts.options.parser.strict=1;
        else if (options && !strcmp(argv[i],"--fail-on-warnings")) opts.fail_on_warnings=1;
        else if (options && !strcmp(argv[i],"--validate")) opts.validate=1;
        else if (options && !strcmp(argv[i],"--profile")) { opts.validate=1; mode=PROFILE; }
        else if (options && !strcmp(argv[i],"--practical")) { opts.validate=1; opts.options.practical=1; }
        else if (options && !strcmp(argv[i],"--no-classify-external")) opts.options.keep_unclassified=1;
        else if (options && !strcmp(argv[i],"--manifest") && i+1<argc) {
            if (manifest || svrf_manifest_read(argv[++i],&manifest)!=SVRF_OK) {
                fputs("Cannot read symbol manifest or invalid manifest JSON\n",stderr); rc=2; break;
            }
            opts.validate=1; opts.options.manifest=manifest;
        }
        else if (options && !strcmp(argv[i],"--companion") && i+1<argc) {
            if (!companions) companions=calloc((size_t)argc,sizeof(*companions));
            if (!companions) { rc=2; break; }
            companions[opts.options.companion_count++]=argv[++i]; opts.options.companion_paths=companions;
            opts.validate=1;
        }
        else if (options && !strcmp(argv[i],"--no-includes")) opts.options.skip_includes=1;
        else if (options && !strcmp(argv[i],"--origins")) opts.origins=1;
        else if (options && !strcmp(argv[i],"--spans")) opts.spans=1;
        else if (options && !strcmp(argv[i],"--ignore-commented-includes")) opts.options.ignore_commented_includes=1;
        else if (options && !strcmp(argv[i],"--run-directory") && i+1<argc) opts.options.run_directory=argv[++i];
        else if (options && !strcmp(argv[i],"--output") && i+1<argc) {
            if (seen || opts.out!=stdout) { fputs("--output must appear once, before inputs\n",stderr); rc=2; break; }
            opts.out=fopen(argv[++i],"wbx");
            if (!opts.out) { fputs("Cannot create output file (it must not already exist)\n",stderr); rc=2; break; }
        }
        else if (options && !strcmp(argv[i],"--summary")) mode=SUMMARY;
        else if (options && !strcmp(argv[i],"--rules")) mode=RULES;
        else if (options && !strcmp(argv[i],"--ast")) mode=AST;
        else if (options && !strcmp(argv[i],"--statements")) mode=STATEMENTS;
        else if (options && !strcmp(argv[i],"--format")) mode=FORMAT;
        else if (options && !strcmp(argv[i],"--diagnostics")) mode=DIAGNOSTICS;
        else if (options && !strcmp(argv[i],"--files-from") && i+1<argc) { rc|=paths(argv[++i],mode,&opts); seen=1; }
        else if (options && argv[i][0]=='-' && argv[i][1]) { fprintf(stderr,"Unknown or incomplete option: %s\n",argv[i]); rc=2; break; }
        else { rc|=process(argv[i],mode,&opts); seen=1; }
    }
    if (!seen && !rc) { usage(stderr); rc=2; }
    if (opts.out && opts.out!=stdout) { if (fclose(opts.out)!=0) rc=1; }
    else if (fflush(stdout)!=0) rc=1;
    free(companions); svrf_manifest_free(manifest); return rc;
}
