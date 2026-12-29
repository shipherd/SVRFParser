#include "internal.h"

static int string_json(FILE *f,Str s) {
    size_t i=0,start=0;
    if (fputc('"',f)==EOF) return -1;
    while (i<s.size) {
        unsigned char c=(unsigned char)s.data[i];
        const char *esc=NULL;
        size_t w=1;
        if (c=='"') esc="\\\""; else if (c=='\\') esc="\\\\";
        else if (c=='\n') esc="\\n"; else if (c=='\r') esc="\\r"; else if (c=='\t') esc="\\t";
        else if (c>=128) {
            int valid;
            w=utf8_width((const unsigned char *)s.data+i,s.size-i,&valid);
            if (!valid) esc="\\ufffd";
        }
        if (esc || c<32) {
            if (i>start && fwrite(s.data+start,1,i-start,f)!=i-start) return -1;
            if (esc ? fputs(esc,f)<0 : fprintf(f,"\\u%04x",(unsigned)c)<0) return -1;
            start=i+w;
        }
        i+=w;
    }
    if (i>start && fwrite(s.data+start,1,i-start,f)!=i-start) return -1;
    return fputc('"',f)==EOF ? -1 : 0;
}
static int number_json(FILE *f,Str s) {
    size_t i=0,begin,end;
    if (i<s.size && s.data[i]=='-') { if (fputc('-',f)==EOF) return -1; i++; }
    begin=i; while (i<s.size && digit_((unsigned char)s.data[i])) i++;
    end=i;
    while (begin+1<end && s.data[begin]=='0') begin++;
    if (begin==end) { if (fputc('0',f)==EOF) return -1; }
    else if (fwrite(s.data+begin,1,end-begin,f)!=end-begin) return -1;
    if (i<s.size && s.data[i]=='.') {
        if (fputc('.',f)==EOF) return -1;
        i++;
        if ((i==s.size || !digit_((unsigned char)s.data[i])) && fputc('0',f)==EOF) return -1;
    }
    return fwrite(s.data+i,1,s.size-i,f)==s.size-i ? 0 : -1;
}
static int diagnostics_json(FILE *f,const Doc *d,int show_origins) {
    size_t i;
    if (!f || fputc('[',f)==EOF) return -1;
    for (i=0;i<svrf_diagnostic_count(d);i++) {
        const svrf_diagnostic *v=d->diag+i;
        Pos a=v->origin.span.begin,b=v->origin.span.end;
        if ((i && fputc(',',f)==EOF) || fputs("{\"code\":",f)<0 || string_json(f,lit(v->code)) ||
            fputs(",\"message\":",f)<0 || string_json(f,v->message) ||
            fprintf(f,",\"severity\":\"%s\",\"line\":%zu,\"col\":%zu,\"end_line\":%zu,\"end_col\":%zu,"
                      "\"start_offset\":%zu,\"end_offset\":%zu",
                      v->severity==SVRF_ERROR ? "error" : "warning",a.line,a.column,b.line,b.column,a.offset,b.offset)<0) return -1;
        if (v->symbol.size && (fputs(",\"symbol\":",f)<0 || string_json(f,v->symbol))) return -1;
        if (v->reference_context && (fputs(",\"reference_context\":",f)<0 || string_json(f,lit(v->reference_context)))) return -1;
        if (v->occurrences>1 && fprintf(f,",\"occurrence_count\":%zu",v->occurrences)<0) return -1;
        if (show_origins) {
            size_t j;
            if (fputs(",\"filename\":",f)<0 || string_json(f,v->origin.filename) || fputs(",\"include_stack\":[",f)<0) return -1;
            for (j=0;j<v->origin.include_depth;j++) if ((j && fputc(',',f)==EOF) || string_json(f,v->origin.include_stack[j])) return -1;
            if (fputc(']',f)==EOF) return -1;
        }
        if (fputc('}',f)==EOF) return -1;
    }
    return fputc(']',f)==EOF ? -1 : 0;
}
int svrf_write_diagnostics(FILE *f,const Doc *d) { return diagnostics_json(f,d,0); }
int svrf_write_diagnostics_with_origins(FILE *f,const Doc *d) { return diagnostics_json(f,d,1); }
typedef struct { const V *v; size_t index; } Frame;
static int write_span(FILE *f,Span s) {
    return fprintf(f,"{\"start_offset\":%zu,\"end_offset\":%zu,\"start_byte\":%zu,\"end_byte\":%zu,"
                     "\"line\":%zu,\"col\":%zu,\"end_line\":%zu,\"end_col\":%zu}",
                   s.begin.offset,s.end.offset,s.begin.byte,s.end.byte,s.begin.line,s.begin.column,s.end.line,s.end.column)<0;
}
static int connect_spans(FILE *f,const V *v) {
    const V *layers=svrf_field(v,"layers"),*via=svrf_field(v,"via_layer");
    if (fputs(",\"field_spans\":{\"layers\":[",f)<0) return -1;
    for (size_t i=0;i<svrf_count(layers);i++)
        if ((i && fputc(',',f)==EOF) || write_span(f,svrf_value_span(svrf_at(layers,i)))) return -1;
    if (fputs("],\"via_layer\":",f)<0 || (via ? write_span(f,svrf_value_span(via)) : fputs("null",f)<0)) return -1;
    return fputc('}',f)==EOF ? -1 : 0;
}
static int group_spans(FILE *f,const V *v) {
    const V *members=svrf_field(v,"members");
    if (fputs(",\"field_spans\":{\"name\":",f)<0 || write_span(f,svrf_value_span(svrf_field(v,"name"))) ||
        fputs(",\"members\":[",f)<0) return -1;
    for (size_t i=0;i<svrf_count(members);i++)
        if ((i && fputc(',',f)==EOF) || write_span(f,svrf_value_span(svrf_at(members,i)))) return -1;
    return fputs("]}",f)<0 ? -1 : 0;
}
static int ast_json(FILE *f,const V *v,int spans) {
    Frame *stack=NULL;
    size_t depth=0,cap=0;
    int result=-1;
    if (!f) return -1;
    for (;;) {
        svrf_type type=svrf_typeof(v);
        if (type==SVRF_NODE || type==SVRF_ARRAY) {
            if (type==SVRF_NODE) {
                if (fputs("{\"type\":",f)<0 || string_json(f,lit(svrf_node_kind(v)))) break;
                if (spans) {
                    if (fputs(",\"span\":",f)<0 || write_span(f,svrf_node_span(v)) ||
                        (is_node(v,N_Connect) && connect_spans(f,v)) || (is_node(v,N_Group) && group_spans(f,v))) break;
                }
            } else if (fputc('[',f)==EOF) break;
            if (depth==cap) {
                Frame *tmp;
                if (cap>SIZE_MAX/sizeof(*stack)/2) break;
                cap=cap ? cap*2 : 16; tmp=realloc(stack,cap*sizeof(*tmp));
                if (!tmp) break;
                stack=tmp;
            }
            stack[depth++]=(Frame){v,0};
        } else if (type==SVRF_STRING) { if (string_json(f,svrf_text(v))) break; }
        else if (type==SVRF_NUMBER) { if (number_json(f,svrf_text(v))) break; }
        else if (fputs(type==SVRF_NULL ? "null" : svrf_boolean(v) ? "true" : "false",f)<0) break;
        while (depth) {
            Frame *top=stack+depth-1;
            int obj=svrf_typeof(top->v)==SVRF_NODE;
            if (top->index<svrf_count(top->v)) {
                if ((obj || top->index) && fputc(',',f)==EOF) goto done;
                if (obj && (string_json(f,lit(svrf_field_name(top->v,top->index))) || fputc(':',f)==EOF)) goto done;
                v=svrf_at(top->v,top->index++);
                break;
            }
            if (fputc(obj ? '}' : ']',f)==EOF) goto done;
            depth--;
        }
        if (!depth) { result=0; break; }
    }
done:
    free(stack); return result;
}
int svrf_write_json(FILE *f,const V *v) { return ast_json(f,v,0); }
int svrf_write_json_with_spans(FILE *f,const V *v) { return ast_json(f,v,1); }
