#include "svrf.h"
#include "../src/pp_guards.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <stdio.h>
#include <string.h>

static int eq(const svrf_value *v,const char *s) {
    svrf_string t=svrf_text(v);
    return t.size==strlen(s) && !memcmp(t.data,s,t.size);
}
static const svrf_value *statement(const svrf_result *r,size_t i) {
    return svrf_at(svrf_field(svrf_root(r),"statements"),i);
}
static svrf_visit visit(void *ctx,const svrf_value *n) {
    size_t *calls=ctx; (*calls)++;
    return !strcmp(svrf_node_kind(n),"RuleCheckBlock") ? SVRF_SKIP_CHILDREN : SVRF_VISIT_CHILDREN;
}
static void policy_tests(void) {
    const char doc[]="R { COPY EXTERNAL\n COPY MISSING\n COPY MISSING\n}\n#ENCRYPT\n|\n#ENDCRYPT";
    const char spec[]="{\"rules\":[{\"file_globs\":[\"deck.1[3-6]?\"],\"external_symbols\":[\"eXTe\\u0072nal\"]}],"
                      "\"unused\":{\"meta\":[true,1e+2,null,\"\\ud83d\\udcd6\"]}}";
    const char cond[]="#IFDEF FLAG\nLAYER CAND 1\n#ENDIF\nR { COPY CAND\nCOPY CAND\n}";
    const char *bad[]={"{", "[]", "{\"rules\":[{},]}", "{\"external_symbols\":[\"\\ud800\"]}", "{\"unknown\":01}"};
    svrf_validation_options opts={0}; svrf_result *r; svrf_manifest *m; svrf_policy_counts p;
    size_t i,n=0;
    for (i=0;i<sizeof(bad)/sizeof(*bad);i++) assert(svrf_manifest_parse(bad[i],strlen(bad[i]),&m)==SVRF_BAD_ARGUMENT && !m);
    assert(svrf_manifest_parse(spec,sizeof(spec)-1,&m)==SVRF_OK);
    opts.practical=1; opts.filename="decks/deck.15a"; opts.manifest=m;
    assert(svrf_validate(doc,sizeof(doc)-1,&opts,&r)==SVRF_OK);
    p=svrf_policy(r);
    assert(p.raw_unresolved==3 && p.deduped_unresolved==2 && p.manifest_resolved==1 && p.remaining_unresolved==1);
    assert(eq(svrf_at(svrf_resolved_symbols(r),0),"EXTERNAL"));
    assert(svrf_diagnostic_count(r)==2 && svrf_valid(r));
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.reference.external_candidate"));
    assert(!strcmp(svrf_diagnostic_at(r,1)->code,"validation.encrypted_blocks.possible_hidden_definitions"));
    assert(svrf_profile_size(r)==2 && svrf_feature_count(r,"encrypted_block")==1 && svrf_feature_count(r,"rule_check")==1);
    assert(svrf_walk(svrf_root(r),visit,&n)==SVRF_OK && n==3); svrf_free(r);
    opts.filename="other"; assert(svrf_validate(doc,sizeof(doc)-1,&opts,&r)==SVRF_OK && svrf_policy(r).manifest_resolved==0); svrf_free(r);
    opts.filename="deck.15a"; opts.parser.strict=1;
    assert(svrf_validate(doc,sizeof(doc)-1,&opts,&r)==SVRF_OK && !svrf_valid(r));
    p=svrf_policy(r); assert(p.manifest_resolved==0 && p.remaining_unresolved==3); svrf_free(r);
    opts.parser.strict=0;
    assert(svrf_validate(cond,sizeof(cond)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    assert(svrf_diagnostic_at(r,0)->occurrences==2); svrf_free(r);
    svrf_manifest_free(m);
    assert(svrf_validate_file("",NULL,&r)==SVRF_IO_ERROR);
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"validation.read_error")); svrf_free(r);
    opts=(svrf_validation_options){0}; opts.filename="<virtual>";
    assert(svrf_validate("INCLUDE not-opened",18,&opts,&r)==SVRF_OK && !svrf_diagnostic_count(r)); svrf_free(r);
}
static void virtual_connections(void) {
    const char *src="VIRTUAL CONNECT NAME Rail:2 \"OPEN\" CELL LIST ListA\nLVS CELL LIST ListA \"Core*\"\nVIRTUAL CONNECT DEPTH ALL";
    svrf_result *r=NULL;
    assert(svrf_validate(src,strlen(src),NULL,&r)==SVRF_OK && !svrf_diagnostic_count(r));
    const svrf_value *a=svrf_field(statement(r,0),"arguments"),*f=svrf_at(a,2);
    assert(svrf_count(a)==3 && eq(svrf_field(svrf_at(a,0),"name"),"Rail:2"));
    assert(eq(svrf_field(svrf_at(a,1),"value"),"OPEN") && eq(svrf_field(f,"kind"),"CELL LIST"));
    assert(eq(svrf_field(svrf_at(svrf_field(f,"arguments"),0),"name"),"ListA"));
    assert(svrf_node_span(f).begin.byte==(size_t)(strstr(src,"CELL LIST")-src));
    svrf_free(r);
    src="VIRTUAL CONNECT NAME Rail OPEN PORTS ONLY";
    assert(svrf_validate(src,strlen(src),NULL,&r)==SVRF_OK && !svrf_valid(r));
    assert(svrf_diagnostic_count(r)==1 && !strcmp(svrf_diagnostic_at(r,0)->code,"semantic.virtual_connect.ports_only"));
    assert(svrf_diagnostic_at(r,0)->span.begin.byte==(size_t)(strstr(src,"PORTS ONLY")-src));
    svrf_free(r);
}
static void cell_filters(void) {
    const char src[]="LAYER M 1\nA = M NOT INSIDE CELL Base WITH PROPERTY Tag tag "
        "NOT INSIDE PLACEMENT Unit\n NOT WITH PLACEMENT PROPERTY prop AND M";
    const char bad[]="LAYER M 1\nA = INSIDE CELL M Base WITH PLACEMENT PROPERTY Key";
    svrf_result *r=NULL;
    assert(svrf_validate(src,strlen(src),NULL,&r)==SVRF_OK && svrf_valid(r));
    const svrf_value *op=svrf_field(statement(r,1),"expression");
    assert(eq(svrf_field(op,"op"),"AND"));
    const svrf_value *filters=svrf_field(svrf_field(op,"left"),"modifiers");
    assert(svrf_count(filters)==3);
    const svrf_value *args=svrf_field(svrf_at(filters,0),"arguments");
    assert(eq(svrf_field(svrf_at(args,0),"name"),"Tag") && eq(svrf_field(svrf_at(args,1),"name"),"tag"));
    const svrf_value *last=svrf_at(filters,2),*ref=svrf_at(svrf_field(last,"arguments"),0);
    assert(eq(svrf_field(last,"kind"),"NOT WITH PLACEMENT PROPERTY") && eq(svrf_field(ref,"name"),"prop"));
    assert(svrf_node_span(ref).begin.byte==(size_t)(strstr(src,"prop")-src)); svrf_free(r);
    assert(svrf_validate(bad,strlen(bad),NULL,&r)==SVRF_OK && !svrf_valid(r));
    assert(svrf_diagnostic_count(r)==1 && !strcmp(svrf_diagnostic_at(r,0)->code,"semantic.cell.filter_conflict"));
    svrf_free(r);
}
static void voltage_tests(void) {
    const char *src="LAYER W 1\nLAYER N 2\nR { DFM DV W < 1\nDVPARAMS N\nMinP -2 MaxP 3 SyncP > 5\nANNOTATE NETS\nCOPY W }";
    svrf_result *r=NULL;
    assert(svrf_validate(src,strlen(src),NULL,&r)==SVRF_OK && svrf_valid(r));
    const svrf_value *body=svrf_field(statement(r,2),"body"),*op=svrf_at(body,0),*ms=svrf_field(op,"modifiers"),*p=svrf_at(ms,0);
    assert(svrf_count(body)==2 && svrf_count(ms)==2 && !strcmp(svrf_node_kind(p),"VoltageParameters"));
    assert(eq(svrf_field(svrf_field(p,"net_layer"),"name"),"N") && eq(svrf_field(svrf_field(p,"min_property"),"value"),"MinP"));
    assert(eq(svrf_field(svrf_field(p,"max_default"),"value"),"3") && eq(svrf_field(svrf_at(ms,1),"kind"),"ANNOTATE NETS"));
    assert(svrf_node_span(p).begin.byte==(size_t)(strstr(src,"DVPARAMS")-src) && !svrf_diagnostic_count(r));
    svrf_free(r);
    src="LAYER W 1\nLAYER N 2\nR { DFM DV W < 1\n#IFDEF F\nDVPARAMS N lo 0 hi 1 s > 0\n"
        "#ELSE\nDVPARAMS N lo 0 hi 2 s == 1\n#ENDIF\nANNOTATE NETS\nCOPY W }";
    assert(svrf_validate(src,strlen(src),NULL,&r)==SVRF_OK && !svrf_diagnostic_count(r));
    body=svrf_field(statement(r,2),"body"); ms=svrf_field(svrf_at(body,0),"modifiers");
    const svrf_value *choice=svrf_at(ms,0);
    assert(svrf_count(body)==2 && svrf_count(ms)==2 && !strcmp(svrf_node_kind(choice),"IfDef"));
    for (size_t i=0;i<2;i++) {
        p=svrf_at(svrf_field(choice,i ? "else_body" : "then_body"),0);
        assert(!strcmp(svrf_node_kind(p),"VoltageParameters") && eq(svrf_field(svrf_field(p,"max_default"),"value"),i ? "2" : "1"));
    }
    svrf_free(r);
}
static void density_tests(void) {
    const char *src="LAYER METAL 1\nDENSITY METAL > 0 WINDOW 12 STEP 4 (-1) PRINT Mix.Txt RDB Case.Db";
    svrf_result *r=NULL;
    assert(svrf_validate(src,strlen(src),NULL,&r)==SVRF_OK && !svrf_valid(r));
    const svrf_value *ms=svrf_field(statement(r,1),"modifiers"),*step=svrf_at(ms,1);
    assert(!strcmp(svrf_node_kind(step),"DensityDimensions") && eq(svrf_field(step,"kind"),"STEP"));
    assert(svrf_count(svrf_field(step,"values"))==2 && eq(svrf_field(svrf_at(ms,2),"destination"),"Mix.Txt"));
    assert(eq(svrf_field(svrf_at(ms,3),"destination"),"Case.Db") && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.density.dimension") && d->origin.source.size==4 && !memcmp(d->origin.source.data,"(-1)",4));
    svrf_free(r);
}
typedef struct { size_t reads; int unexpected; } Recorder;
static const char protected_fragment[]="#DECRYPT\nIF (1) {\n#INCLUDE only_copy\n} ELSE { COPY X }\n#ENDCRYPT";
static svrf_status resolve(void *ctx,svrf_string path,svrf_string *bytes,svrf_string *identity) {
    static const char *const names[]={"mid","leaf","expr","again","cycle","defs","nested","names","only_copy","option",
                                      "equation","end-equation","cog-options","metric-options","macro-head","frag","align-options","guard-report","axis","selected","limits",
                                      "enclosure-rules"};
    static const char *const text[]={"INCLUDE leaf","// check\r\nINT M < LIMIT","(2 + 3) * 4",
        "INCLUDE leaf","INCLUDE cycle","LAYER EXTRA 2","INCLUDE names",
        "// \xce\xb2\r\n\"Missing A\" BY \"Missing Via\"\nTailName","COPY X","// \xce\xb2\r\nNOT CONNECTED",
        "Include = std::frexp(1,&Exp)\nInclude(Exp)\n#INCLUDE end-equation","Result = Include\n]",
        "EDGE COUNT 14\nRDB \"NotOpened.Out\"", "WIDTH1 > 3\nRDB ONLY MiXeD.Out STEP 2","DMACRO M X {",protected_fragment,
        "MAXLENGTH 8\r\nFILL_OUT (2 - 2)","// field\r\nRDB ONLY \"DoNotOpen.out\" MAXIMUM (3 - 3)","// movement\r\n(-Missing)",
        "// operand\r\n(Missing)","// restriction\r\nOUTSIDE OF MissingRegion\nSTEP (1 - 1)",
        "BAD 0 1 2 3\r\nGOOD 1 2 SQUARE 3 OPPOSITE EXTENDED (5 - 5) 4"};
    size_t i;
    Recorder *rec=ctx; rec->reads++;
    if (path.size==5 && !memcmp(path.data,"alias",5)) {
        *bytes=(svrf_string){"LAYER M 1",9};
        *identity=(svrf_string){"root.15a",8};
        return SVRF_OK;
    }
    if (path.size==5 && !memcmp(path.data,"first",5)) {
        *bytes=(svrf_string){"LAYER A 1",9};
        *identity=(svrf_string){"token",5};
        return SVRF_OK;
    }
    if (path.size==5 && !memcmp(path.data,"token",5)) {
        *bytes=(svrf_string){"LAYER B 2",9};
        *identity=(svrf_string){"other",5};
        return SVRF_OK;
    }
    for (i=0;i<sizeof(names)/sizeof(*names);i++) if (path.size==strlen(names[i])&&!memcmp(path.data,names[i],path.size)) {
        *bytes=(svrf_string){text[i],strlen(text[i])}; *identity=path; return SVRF_OK;
    }
    rec->unexpected++; return SVRF_IO_ERROR;
}
static void thickness_tests(void) {
    Recorder rec={0}; svrf_validation_options opts={0}; svrf_result *r=NULL;
    const char *text="LAYER Wire 1\nPEX THICKNESS Wire EQN [\nInclude = 1\nINCLUDE equation\nINCLUDE defs";
    opts.filename="parent"; opts.parser.strict=1; opts.reader=resolve; opts.reader_context=&rec;
    assert(svrf_validate(text,strlen(text),&opts,&r)==SVRF_OK && !svrf_diagnostic_count(r));
    assert(rec.reads==3 && !rec.unexpected && eq(svrf_field(statement(r,2),"name"),"EXTRA"));
    const svrf_value *n=statement(r,1),*body=svrf_field(n,"body");
    assert(!strcmp(svrf_node_kind(n),"PexThickness") && svrf_count(body)==4);
    const svrf_value *target=svrf_field(svrf_at(body,1),"target"),*call=svrf_field(svrf_at(body,1),"value");
    assert(eq(svrf_field(target,"name"),"Include") && eq(svrf_field(call,"name"),"std::frexp"));
    assert(eq(svrf_field(svrf_at(svrf_field(call,"args"),1),"op"),"&") && eq(svrf_field(svrf_at(body,2),"name"),"Include"));
    svrf_location loc=svrf_locate(r,svrf_value_span(target));
    assert(loc.include_depth==1 && loc.filename.size==8 && !memcmp(loc.filename.data,"equation",8));
    assert(loc.source.size==7 && !memcmp(loc.source.data,"Include",7));
    loc=svrf_locate(r,svrf_value_span(svrf_field(svrf_at(body,3),"target")));
    assert(loc.include_depth==2 && loc.source.size==6 && !memcmp(loc.source.data,"Result",6));
    svrf_free(r);
    text="LAYER Wire 1\nPEX THICKNESS Wire NOMINAL 2\nPEX THICKNESS Wire EQN ronly [ Result = width() ]";
    assert(svrf_validate(text,strlen(text),&opts,&r)==SVRF_OK && !svrf_valid(r) && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.pex.ronly_companion") && d->origin.source.size==5 && !memcmp(d->origin.source.data,"ronly",5));
    svrf_free(r);
}
static void shift_tests(void) {
    Recorder rec={0}; svrf_validation_options o={0}; svrf_result *r=NULL;
    const char *src="LAYER W 1\nR {\nSHIFT W BY 4\nINCLUDE axis\nCOPY W\n}";
    o.filename="parent"; o.parser.strict=1; o.reader=resolve; o.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,1),"body");
    const svrf_value *by=svrf_at(svrf_field(svrf_at(body,0),"modifiers"),0);
    const svrf_value *axes=svrf_field(by,"arguments");
    assert(svrf_count(body)==2 && svrf_count(axes)==2 && eq(svrf_field(svrf_at(body,1),"op"),"COPY"));
    assert(svrf_locate(r,svrf_value_span(svrf_at(axes,0))).include_depth==0);
    assert(svrf_locate(r,svrf_value_span(svrf_at(axes,1))).include_depth==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(svrf_diagnostic_count(r)==1 && !strcmp(d->code,"semantic.reference.scalar_undefined"));
    assert(d->origin.span.begin.line==2 && d->origin.source.size==7 && !memcmp(d->origin.source.data,"Missing",7));
    svrf_free(r);
}
static void edge_output_tests(void) {
    Recorder rec={0}; svrf_validation_options o={0}; svrf_result *r=NULL;
    const char *src="LAYER A 1\nR {\nENC A\nINCLUDE selected\n< 1\nCOPY A\n}";
    o.filename="parent"; o.parser.strict=1; o.reader=resolve; o.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,1),"body"),*args=svrf_field(svrf_at(body,0),"operands");
    const svrf_value *sel=svrf_at(args,1);
    assert(svrf_count(body)==2 && svrf_count(args)==2 && eq(svrf_field(svrf_at(body,1),"op"),"COPY"));
    assert(!strcmp(svrf_node_kind(sel),"EdgeDirectedLayer") && eq(svrf_field(sel,"mode"),"negative"));
    assert(svrf_locate(r,svrf_value_span(svrf_at(args,0))).include_depth==0);
    svrf_location loc=svrf_locate(r,svrf_value_span(sel));
    assert(loc.include_depth==1 && loc.source.size==9 && !memcmp(loc.source.data,"(Missing)",9));
    loc=svrf_locate(r,svrf_value_span(svrf_field(sel,"layer")));
    assert(loc.include_depth==1 && loc.span.begin.line==2 && loc.source.size==7 && !memcmp(loc.source.data,"Missing",7));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(svrf_diagnostic_count(r)==1 && d->origin.span.begin.column==2 && d->origin.source.size==7);
    svrf_free(r);
}
static void sizing_tests(void) {
    Recorder rec={0}; svrf_validation_options o={0}; svrf_result *r=NULL;
    const char *src="LAYER A 1\nCheck {\nSIZE A BY 2\nINCLUDE limits\nCOPY A\n}";
    o.filename="parent"; o.parser.strict=1; o.reader=resolve; o.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,1),"body"),*mods=svrf_field(svrf_at(body,0),"modifiers");
    const svrf_value *region=svrf_at(mods,1);
    assert(svrf_count(body)==2 && svrf_count(mods)==2 && eq(svrf_field(svrf_at(body,1),"op"),"COPY"));
    assert(!strcmp(svrf_node_kind(region),"SizeRestriction") && eq(svrf_field(region,"kind"),"OUTSIDE OF"));
    assert(svrf_locate(r,svrf_value_span(svrf_at(svrf_at(mods,0),1))).include_depth==0);
    svrf_location loc=svrf_locate(r,svrf_value_span(svrf_field(region,"layer")));
    assert(loc.include_depth==1 && loc.span.begin.line==2 && loc.source.size==13 && !memcmp(loc.source.data,"MissingRegion",13));
    loc=svrf_locate(r,svrf_value_span(svrf_field(region,"step")));
    assert(loc.include_depth==1 && loc.span.begin.line==3 && loc.source.size==7 && !memcmp(loc.source.data,"(1 - 1)",7));
    unsigned found=0;
    for (size_t i=0;i<svrf_diagnostic_count(r);i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        if (!strcmp(d->code,"semantic.size.step") && d->origin.span.begin.line==3) found|=1;
        if (d->origin.span.begin.line==2 && d->origin.source.size==13) found|=2;
    }
    assert(svrf_diagnostic_count(r)==2 && found==3); svrf_free(r);
}
static void measurement_table_tests(void) {
    Recorder rec={0}; svrf_validation_options o={0}; svrf_result *r=NULL;
    const char *src="LAYER W 1\nR { DFM MEASURE W SPACE < 2\nINCLUDE metric-options\nCOPY W }";
    o.filename="parent"; o.parser.strict=1; o.reader=resolve; o.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,1),"body"),*ms=svrf_field(svrf_at(body,0),"modifiers");
    const svrf_value *width=svrf_at(svrf_field(svrf_at(ms,0),"arguments"),1);
    const svrf_value *dest=svrf_at(svrf_field(svrf_at(ms,1),"arguments"),0);
    assert(svrf_count(body)==2 && eq(svrf_field(width,"kind"),"WIDTH1") && eq(svrf_field(dest,"value"),"MiXeD.Out"));
    svrf_location loc=svrf_locate(r,svrf_value_span(dest));
    assert(loc.include_depth==1 && loc.span.begin.line==2 && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.measure.window") && d->origin.source.size==6 && !memcmp(d->origin.source.data,"STEP 2",6));
    svrf_free(r);
    rec=(Recorder){0};
    src="LAYER W 1\nR {\nDFM MEASURE W WIDTH < 2\n#IFDEF OPT\nINCLUDE guard-report\n#ENDIF\nCOPY W\n}";
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    body=svrf_field(statement(r,1),"body"); ms=svrf_field(svrf_at(body,0),"modifiers");
    const svrf_value *report=svrf_at(svrf_field(svrf_at(ms,1),"then_body"),0);
    dest=svrf_at(svrf_field(report,"arguments"),0);
    assert(svrf_count(body)==2 && eq(svrf_field(dest,"value"),"DoNotOpen.out"));
    loc=svrf_locate(r,svrf_value_span(dest)); d=svrf_diagnostic_at(r,0);
    assert(loc.include_depth==1 && loc.span.begin.line==2 && svrf_diagnostic_count(r)==1);
    assert(!strcmp(d->code,"semantic.measure.maximum") && d->origin.source.size==7 && !memcmp(d->origin.source.data,"(3 - 3)",7));
    svrf_free(r);
}
static void geometry_measure_tests(void) {
    Recorder rec={0}; svrf_validation_options o={0}; svrf_result *r=NULL;
    const char *src="LAYER W 1\nR {\nNOT ANGLE W > 120 OBTUSE PATH_CENTERLINE ONLY TOLERANCE .5\n"
                    "DFM COG W ELLIPSEDEN > .5\nINCLUDE cog-options\nCOPY W\n}";
    o.filename="parent"; o.parser.strict=1; o.reader=resolve; o.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,1),"body"),*a=svrf_field(svrf_at(body,0),"operand");
    assert(svrf_count(body)==3 && eq(svrf_field(svrf_at(body,0),"op"),"NOT"));
    const svrf_value *angles=svrf_field(a,"modifiers"),*cog=svrf_at(body,1),*opts=svrf_field(cog,"modifiers");
    assert(svrf_count(angles)==3 && eq(svrf_field(svrf_at(angles,1),"kind"),"PATH_CENTERLINE ONLY"));
    assert(eq(svrf_field(svrf_at(svrf_field(cog,"constraints"),0),"kind"),"ELLIPSEDEN"));
    assert(svrf_count(opts)==2 && eq(svrf_field(svrf_at(opts,1),"kind"),"RDB"));
    const svrf_value *file=svrf_at(svrf_field(svrf_at(opts,1),"arguments"),0);
    assert(eq(svrf_field(file,"value"),"NotOpened.Out"));
    svrf_location f=svrf_locate(r,svrf_value_span(file)); assert(f.include_depth==1 && f.span.begin.line==2);
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.cog.edges") && d->origin.include_depth==1 &&
           d->origin.source.size==2 && !memcmp(d->origin.source.data,"14",2));
    svrf_free(r);
}
static void space_fill_tests(void) {
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    const char *src="LAYER A 1\nLAYER B 2\nDFM SPEC FILL Plan\nINSIDE OF LAYER A\n"
                    "INITIAL FILLREGION\nFILLSHAPE OUTPUT First \"shape\"\n"
                    "X = DFM FILL Plan First COLOR MiXeD COMPRESS \"prefix\"\n"
                    "Y = DFM SPACE A [B] < 2 BY EXT COUNT == 0 BY LAYER B GRID 1\n"
                    "Z = DFM SPACE A < 1 ALL COUNT >= 4";
    opts.parser.strict=1;
    assert(svrf_validate(src,strlen(src),&opts,&r)==SVRF_OK);
    const svrf_value *fill=svrf_field(statement(r,3),"expression"),*opts1=svrf_field(fill,"modifiers");
    assert(eq(svrf_field(fill,"op"),"DFM FILL") && svrf_count(svrf_field(fill,"operands"))==2);
    const svrf_value *color=svrf_at(opts1,0),*compress=svrf_at(opts1,1);
    assert(eq(svrf_field(color,"kind"),"COLOR") && eq(svrf_field(svrf_at(svrf_field(color,"arguments"),0),"name"),"MiXeD"));
    assert(eq(svrf_field(svrf_at(svrf_field(compress,"arguments"),0),"value"),"prefix"));
    const svrf_value *space=svrf_field(statement(r,4),"expression"),*opts2=svrf_field(space,"modifiers");
    const svrf_value *edge=svrf_at(svrf_field(space,"operands"),1);
    assert(!strcmp(svrf_node_kind(edge),"EdgeDirectedLayer") && eq(svrf_field(edge,"mode"),"positive"));
    svrf_location loc=svrf_locate(r,svrf_value_span(edge));
    assert(loc.source.size==3 && !memcmp(loc.source.data,"[B]",3));
    assert(svrf_count(svrf_field(space,"constraints"))==1 && svrf_count(opts2)==4);
    assert(eq(svrf_field(svrf_at(opts2,2),"kind"),"BY LAYER"));
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.dfm_space.upper_bound") && d->origin.source.size==4 &&
           !memcmp(d->origin.source.data,">= 4",4));
    svrf_free(r);
}
static void rectangle_enclosure_tests(void) {
    Recorder rec={0}; svrf_validation_options opts={0}; svrf_result *r=NULL;
    const char *src="LAYER Via 1\nLAYER Wire 2\nR { RECTANGLE ENCLOSURE Via Wire ABUT < 90\n"
                    "INCLUDE enclosure-rules\nCOPY Wire\n}";
    opts.filename="parent"; opts.parser.strict=1; opts.reader=resolve; opts.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&opts,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,2),"body"),*op=svrf_at(body,0);
    assert(svrf_count(body)==2 && eq(svrf_field(op,"op"),"RECTANGLE ENCLOSURE"));
    const svrf_value *fields=svrf_field(op,"modifiers"),*rule=svrf_at(fields,2);
    assert(svrf_count(fields)==3 && eq(svrf_field(svrf_at(fields,1),"kind"),"BAD"));
    assert(eq(svrf_field(rule,"kind"),"GOOD"));
    const svrf_value *sides=svrf_field(rule,"arguments"),*side=svrf_at(sides,2);
    assert(svrf_count(sides)==4 && !strcmp(svrf_node_kind(side),"EnclosureSide"));
    assert(eq(svrf_field(svrf_field(side,"metric"),"kind"),"OPPOSITE EXTENDED"));
    svrf_location loc=svrf_locate(r,svrf_value_span(side));
    const char *expected="3 OPPOSITE EXTENDED (5 - 5)";
    assert(loc.include_depth==1 && loc.span.begin.line==2 && loc.source.size==strlen(expected) &&
           !memcmp(loc.source.data,expected,loc.source.size));
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.rectangle_enclosure.extension") && d->origin.include_depth==1 &&
           d->origin.source.size==7 && !memcmp(d->origin.source.data,"(5 - 5)",7));
    svrf_free(r);
}
static void alignment_tests(void) {
    Recorder rec={0}; svrf_validation_options opts={0}; svrf_result *r=NULL;
    const char *src="LAYER W 1\nLAYER Ref 2\nR {\nDFM ALIGN W Ref HORIZONTAL EXTEND BY 3 INSIDE BY 1 OUTSIDE BY 2\n"
                    "INCLUDE align-options\nDFM ALIGN W Ref VERTICAL INSIDE BY 2 EXTEND BY 1 OUTSIDE BY 0 OR W\n}";
    opts.filename="parent"; opts.parser.strict=1; opts.reader=resolve; opts.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&opts,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *body=svrf_field(statement(r,2),"body"),*a=svrf_at(body,0);
    const svrf_value *args=svrf_field(a,"operands"),*ms=svrf_field(a,"modifiers");
    assert(svrf_count(body)==2 && svrf_count(args)==2 && eq(svrf_field(svrf_at(args,1),"name"),"REF"));
    assert(svrf_count(ms)==6 && eq(svrf_field(svrf_at(ms,0),"kind"),"HORIZONTAL"));
    assert(eq(svrf_field(svrf_at(ms,5),"kind"),"FILL_OUT") && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.align.zero_distance") && d->origin.include_depth==1 && d->origin.span.begin.line==2 &&
           d->origin.filename.size==13 && !memcmp(d->origin.filename.data,"align-options",13) &&
           d->origin.source.size==7 && !memcmp(d->origin.source.data,"(2 - 2)",7));
    const char *expected="DFM ALIGN W Ref VERTICAL INSIDE BY 2 EXTEND BY 1 OUTSIDE BY 0";
    svrf_location loc=svrf_locate(r,svrf_value_span(svrf_field(svrf_at(body,1),"left")));
    assert(!loc.include_depth && loc.source.size==strlen(expected) && !memcmp(loc.source.data,expected,loc.source.size));
    svrf_free(r);
}
static void source_ranges(void) {
    Recorder rec={0}; svrf_validation_options opts={0}; svrf_result *r=NULL;
    svrf_span span; svrf_location loc; const svrf_value *v,*layers; const svrf_diagnostic *d;
    const char *text="// \xce\xb1\r\nLAYER U 1\r\nCONNECT U\r\nINCLUDE nested\r\nLAYER Next 4\r\n";
    const char *names[]={"U","\"Missing A\"","TailName","\"Missing Via\""};
    opts.reader=resolve; opts.reader_context=&rec; opts.filename="parent"; opts.parser.strict=1;
    assert(svrf_validate(text,strlen(text),&opts,&r)==SVRF_OK && !svrf_valid(r));
    v=statement(r,1); layers=svrf_field(v,"layers");
    assert(svrf_count(layers)==3 && svrf_diagnostic_count(r)==3);
    for (size_t i=0;i<4;i++) {
        const svrf_value *atom=i<3 ? svrf_at(layers,i) : svrf_field(v,"via_layer");
        assert(svrf_typeof(atom)==SVRF_STRING && !svrf_node_span(atom).begin.line);
        loc=svrf_locate(r,svrf_value_span(atom));
        assert(loc.source.size==strlen(names[i]) && !memcmp(loc.source.data,names[i],loc.source.size));
        assert(loc.include_depth==(i ? 2u : 0u));
        if (i) {
            d=svrf_diagnostic_at(r,i-1);
            assert(d->origin.span.begin.byte==loc.span.begin.byte && d->origin.span.end.byte==loc.span.end.byte);
            assert(loc.filename.size==5 && !memcmp(loc.filename.data,"names",5));
            assert(loc.span.begin.byte==loc.span.begin.offset+1);
        }
    }
    assert(!svrf_value_span(svrf_field(v,"soft")).begin.line && !svrf_value_span(NULL).begin.line);
    loc=svrf_locate(r,svrf_value_span(v));
    assert(loc.source.size==strlen("CONNECT U\r\n") && !memcmp(loc.source.data,"CONNECT U\r\n",loc.source.size));
    svrf_free(r);

    text="LAYER M 1\r\nLAYER N 2\r\nX = N AND M CONNECTED\r\nINCLUDE option\r\n";
    assert(svrf_validate(text,strlen(text),&opts,&r)==SVRF_OK && !svrf_valid(r));
    v=svrf_field(statement(r,2),"expression");
    layers=svrf_field(v,"operands");
    assert(svrf_count(layers)==2 && eq(svrf_field(svrf_at(layers,0),"name"),"N"));
    assert(eq(svrf_field(svrf_at(layers,1),"name"),"M"));
    v=svrf_at(svrf_field(v,"modifiers"),1);
    assert(eq(v,"NOT CONNECTED"));
    loc=svrf_locate(r,svrf_value_span(v));
    assert(loc.include_depth==1 && loc.filename.size==6 && !memcmp(loc.filename.data,"option",6));
    assert(loc.span.begin.line==2 && loc.span.begin.byte==loc.span.begin.offset+1);
    assert(loc.source.size==13 && !memcmp(loc.source.data,"NOT CONNECTED",13));
    assert(svrf_diagnostic_count(r)==1);
    d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.boolean.mode_conflict"));
    assert(d->origin.include_depth==1 && d->origin.span.begin.byte==loc.span.begin.byte && d->origin.span.end.byte==loc.span.end.byte);
    svrf_free(r);

    text="INCLUDE only_copy\r\n// \xce\xb1\r\n";
    assert(svrf_validate(text,strlen(text),&opts,&r)==SVRF_OK);
    d=svrf_diagnostic_at(r,svrf_diagnostic_count(r)-1);
    assert(!strcmp(d->code,"validation.no_svrf_constructs") && !d->origin.include_depth);
    assert(d->origin.source.size==strlen(text) && !memcmp(d->origin.source.data,text,strlen(text)));
    assert(d->origin.span.begin.offset==0 && d->origin.span.end.offset==strlen(text)-1);
    assert(d->span.end.byte!=d->origin.span.end.byte && d->origin.span.end.line==3);
    svrf_free(r);
    text="// \xce\xb1\r\n\r\n COPY U \n// end";
    assert(svrf_parse(text,strlen(text),NULL,&r)==SVRF_OK);
    span=svrf_value_span(svrf_root(r));
    assert(span.begin.byte==strlen("// \xce\xb1\r\n\r\n ") && span.end.byte-span.begin.byte==6);
    assert(span.begin.line==3 && span.begin.column==2 && span.end.column==8);
    svrf_free(r);
    assert(svrf_parse("// x\n\n",6,NULL,&r)==SVRF_OK);
    span=svrf_value_span(svrf_root(r));
    assert(!span.begin.offset && !span.end.offset && span.begin.line==1 && span.end.column==1);
    svrf_free(r);
}
static void soft_networks(void) {
    const char *base="LAYER A 1\nLAYER B 2\nLAYER C 3\nLAYER V 4\nCONNECT A\n";
    const char *rows[]={"SCONNECT A B\nSCONNECT B C\nSCONNECT A C",
        "SCONNECT A B BY V\nSCONNECT B C BY V","SCONNECT A B\nSCONNECT A C BY B",
        "#IFDEF F\nSCONNECT A B BY V\n#ENDIF\n#IFNDEF F\nSCONNECT A V BY B\n#ENDIF",
        "#IFDEF F\nSCONNECT A B BY V\n#ENDIF\n#IFDEF G\nSCONNECT A V\n#ENDIF",
        "#IFDEF F\nCONNECT C\n#ENDIF\n#IFDEF G\n#IFDEF F\nSCONNECT C B\n#ENDIF\n#ENDIF",
        "#IFDEF G\n#IFDEF F\nCONNECT C\n#ENDIF\n#ENDIF\n#IFNDEF F\nSCONNECT C B\n#ENDIF"};
    const char *codes[]={"semantic.connect.chain_priority","semantic.connect.contact_priority","semantic.connect.lower_role",
        NULL,"semantic.connect.conditional_lower_role",NULL,"semantic.connect.upper_unconnected"};
    for (size_t i=0;i<sizeof(rows)/sizeof(rows[0]);i++) for (int strict=0;strict<2;strict++) {
        svrf_validation_options o={0}; svrf_result *r=NULL; char src[256];
        int n=snprintf(src,sizeof(src),"%s%s",base,rows[i]); assert(n>=0 && (size_t)n<sizeof(src));
        o.parser.strict=strict; o.skip_includes=1;
        assert(svrf_validate(src,(size_t)n,&o,&r)==SVRF_OK);
        assert(svrf_diagnostic_count(r)==(codes[i] ? 1u : 0u));
        if (codes[i]) {
            const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
            assert(!strcmp(codes[i],d->code) && d->origin.source.size==1);
            assert(d->severity==(i==4 && !strict ? SVRF_WARNING : SVRF_ERROR));
        }
        svrf_free(r);
    }
}
static void priority_aliases(void) {
    const char *base="LAYER U 1\nLAYER M 2\nLAYER L 3\nLAYER V 4\nLAYER W 5\nCONNECT U\n"
                     "#IFDEF F\nLAYER Alias ViaName\nLAYER ViaName V\n#ELSE\nLAYER Alias W\n#ENDIF\nSCONNECT U M BY V\n";
    const char *uses[]={"#IFDEF F\nSCONNECT M L BY \"Alias\"\n#ENDIF", "SCONNECT M L BY \"Alias\"",
                        "#IFNDEF F\nSCONNECT M L BY \"Alias\"\n#ENDIF"};
    for (size_t i=0;i<3;i++) for (int strict=0;strict<2;strict++) {
        char src[320]; svrf_validation_options o={0}; svrf_result *r=NULL;
        int n=snprintf(src,sizeof(src),"%s%s",base,uses[i]); assert(n>=0 && (size_t)n<sizeof(src));
        o.parser.strict=strict; o.skip_includes=1;
        assert(svrf_validate(src,(size_t)n,&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==(i<2 ? 1u : 0u));
        if (i<2) {
            const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
            assert(!strcmp(d->code,i ? "semantic.connect.conditional_contact_priority" : "semantic.connect.contact_priority"));
            assert(d->severity==(i && !strict ? SVRF_WARNING : SVRF_ERROR));
            assert(d->origin.span.begin.byte==(size_t)(strstr(src,"\"Alias\"")-src));
            assert(d->origin.source.size==7 && !memcmp(d->origin.source.data,"\"Alias\"",7));
        }
        svrf_free(r);
    }
}
static void copy_identity(void) {
    const char *exprs[]={"V COPY", "First COPY", "COPY Choice"};
    const char *src0="LAYER U 1\nLAYER M 2\nLAYER L 3\nLAYER V 4\nLAYER W 5\nCONNECT U\n"
                     "#IFDEF F\nLAYER Choice V\n#ELSE\nLAYER Choice W\n#ENDIF\nFirst = COPY V\n";
    for (size_t i=0;i<3;i++) {
        char text[320]; svrf_result *r=NULL;
        int n=snprintf(text,sizeof(text),"%sSecond = %s\nSCONNECT U M BY First\nSCONNECT M L BY Second",src0,exprs[i]);
        assert(n>0 && (size_t)n<sizeof(text) && svrf_validate(text,(size_t)n,NULL,&r)==SVRF_OK);
        assert(svrf_diagnostic_count(r)==(i==1 ? 0u : 1u));
        if (i!=1) {
            const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
            assert(!strcmp(d->code,i ? "semantic.connect.conditional_contact_priority" : "semantic.connect.contact_priority"));
            assert(d->severity==(i ? SVRF_WARNING : SVRF_ERROR));
            assert(d->span.end.byte==(size_t)n && d->origin.source.size==6 && !memcmp(d->origin.source.data,"Second",6));
        }
        svrf_free(r);
    }
}
static void named_directives(void) {
    const char *src="PUSH CELL SourceCase\n 0012\nEXPAND CELL TEXT \"Block*\" primary lvs_supply\n"
                    "SVRF PROPERTY TagCase super prop 0 -1.5 2 \"Mixed Value\"\nEXPAND CELL Bad*";
    svrf_validation_options o={0}; svrf_result *r=NULL; o.skip_includes=1; o.parser.strict=1;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.directive.invalid_value"));
    const svrf_value *push=statement(r,0),*expand=statement(r,1),*property=statement(r,2);
    assert(!strcmp(svrf_node_kind(push),"Directive") && !strcmp(svrf_node_kind(expand),"Directive"));
    const svrf_value *a=svrf_field(push,"arguments"),*b=svrf_field(expand,"arguments"),*c=svrf_field(property,"arguments");
    assert(svrf_count(a)==2 && eq(svrf_at(a,0),"SourceCase") && eq(svrf_at(a,1),"0012"));
    assert(svrf_count(b)==3 && eq(svrf_at(b,1),"PRIMARY") && eq(svrf_at(b,2),"LVS_SUPPLY"));
    assert(svrf_count(c)==7 && eq(svrf_at(c,0),"TagCase") && eq(svrf_at(c,1),"SUPER") && eq(svrf_at(c,2),"prop"));
    assert(svrf_typeof(svrf_at(c,4))==SVRF_NUMBER && eq(svrf_at(c,6),"Mixed Value"));
    svrf_free(r);
}
static void guarded_symbols(void) {
    const char *src[]={
        "#IFDEF F\nLAYER WIRE 17\n#ENDIF\n#IFDEF G\n#IFDEF F\nR { COPY WIRE }\n#ENDIF\n#ENDIF",
        "#IFDEF F\nLAYER WIRE 17\n#ENDIF\n#IFNDEF F\nR { COPY WIRE }\n#ENDIF",
        "#IFDEF F\nVARIABLE STEP 2\n#ENDIF\n#IFDEF F\nVARIABLE SIZEVAL STEP\n#ENDIF",
        "#IFDEF F\nVARIABLE SIZEVAL STEP\n#ENDIF\n#IFDEF F\nVARIABLE STEP 2\n#ENDIF",
        "#IFDEF $mixName\nLAYER WIRE 17\n#ENDIF\n#UNDEFINE $mixName\n#IFNDEF $mixName\nCOPY WIRE\n#ENDIF",
        "#IFDEF $mixName\nLAYER WIRE 17\n#ENDIF\n#UNDEFINE $MIXNAME\n#IFNDEF $mixName\nCOPY WIRE\n#ENDIF",
        "#IFDEF F\nLAYER WIRE 17\n#ENDIF\n#IFDEF G\n#UNDEFINE F\n#ELSE\n#IFDEF F\nCOPY WIRE\n#ENDIF\n#ENDIF"};
    const char *codes[]={NULL,"semantic.reference.unavailable_branch",NULL,"semantic.variable.before_definition",
                         "semantic.reference.conditional","semantic.reference.unavailable_branch",NULL};
    for (size_t i=0;i<sizeof(src)/sizeof(src[0]);i++) {
        svrf_validation_options o={0}; svrf_result *r=NULL;
        o.parser.strict=1; o.skip_includes=1;
        assert(svrf_validate(src[i],strlen(src[i]),&o,&r)==SVRF_OK);
        assert(svrf_diagnostic_count(r)==(codes[i] ? 1u : 0u));
        if (codes[i]) {
            const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
            assert(!strcmp(d->code,codes[i]) && d->severity==SVRF_ERROR && d->origin.source.size==4);
        }
        svrf_free(r);
    }
}
typedef struct { V *value; PPRegion *owner; int certain; } ConfigStep;
typedef struct { const ConfigStep *next; V *rows; PPIndex *reenter; } ConfigCheck;
static void config_step(Doc *d,V *v,PPRegion *owner,int certain,void *ctx) {
    ConfigCheck *check=ctx;
    assert(check->next->value==v && check->next->owner==owner && check->next->certain==certain);
    if (check->reenter) {
        ConfigCheck nested={.next=check->next};
        pp_visit_configuration(d,check->rows,check->reenter,pp_root(check->reenter),config_step,&nested);
        assert(!nested.next->value);
        check->reenter=NULL;
    }
    check->next++;
}
static void configuration_runs(void) {
    Doc *d=calloc(1,sizeof(*d));
    assert(d);
    if (setjmp(d->failure)) abort();
    V *rows=list(d),*head=strv(d,lit("head")),*tail=strv(d,lit("tail"));
    V *guard=node(d,N_IfDef,(Span){0}),*expr=node(d,N_IfExpr,(Span){0});
    V *opaque=node(d,N_TvfScript,(Span){0});
    field(guard,"name",strv(d,lit("F")));
    add(d,rows,head); add(d,rows,tail); add(d,rows,guard); add(d,rows,tail);
    V *body=array_field(d,guard,"then_body");
    for (int i=0;i<8;i++) {
        V *wrapper=node(d,i%2 ? N_TvfScript : N_EncryptedBlock,(Span){0});
        field(wrapper,"parse_status",strv(d,lit(i%2 ? "literal" : "plaintext")));
        add(d,body,wrapper);
        body=array_field(d,wrapper,"body");
    }
    add(d,body,expr); add(d,body,tail);
    add(d,array_field(d,expr,"then_body"),head);
    V *arms=array_field(d,expr,"elseifs");
    for (int i=0;i<3;i++) {
        V *pair=list(d),*branch=list(d);
        add(d,pair,boolv(0)); add(d,pair,branch); add(d,arms,pair);
        add(d,branch,i==1 ? head : tail);
    }
    add(d,array_field(d,expr,"else_body"),tail);
    field(opaque,"parse_status",strv(d,lit("partial")));
    add(d,array_field(d,opaque,"body"),head);
    add(d,array_field(d,guard,"else_body"),opaque);
    PPIndex *index=pp_build(d,rows);
    PPRegion *root=pp_root(index),*yes=pp_source_arm(index,root,guard,1),*no=pp_source_arm(index,root,guard,0);
    assert(yes && no && yes!=no);
    const ConfigStep expected[]={{head,root,1},{tail,root,1},{head,yes,0},{tail,yes,0},{head,yes,0},
                                 {tail,yes,0},{tail,yes,0},{tail,yes,1},{opaque,no,1},{tail,root,1},{0}};
    Mark scratch=arena_mark(d);
    ConfigCheck check={expected,rows,index};
    pp_visit_configuration(d,rows,index,root,config_step,&check);
    assert(!check.next->value);
    arena_reset(d,scratch);
    memset(alloc_mem(d,4096),0,4096);

    const ConfigStep alternate[]={{head,no,1},{tail,no,1},{opaque,no,1},{tail,no,1},{0}};
    check=(ConfigCheck){.next=alternate};
    pp_visit_configuration(d,rows,index,no,config_step,&check);
    assert(!check.next->value);
    const ConfigStep subset[]={{opaque,root,1},{0}};
    check=(ConfigCheck){.next=subset};
    pp_visit_configuration(d,get(guard,"else_body"),index,root,config_step,&check);
    assert(!check.next->value);
    Mark before=arena_mark(d);
    check=(ConfigCheck){.next=expected};
    pp_visit_configuration(d,rows,index,root,config_step,&check);
    Mark after=arena_mark(d);
    assert(!check.next->value && before.page==after.page && before.used==after.used);
    svrf_free(d);
}
static void incremental_modes(void) {
    const char *base="LAYER A 1\nLAYER B 2\nCONNECT A\nDRC INCREMENTAL CONNECT YES\n";
    const struct { const char *src,*site,*code; } cases[]={
        {"SCONNECT A B\nLAYOUT SYSTEM GDSII","SCONNECT A B","semantic.connect.incremental_conflict"},
        {"#IFDEF F\nLAYOUT SYSTEM SPICE\n#ELSE\nLAYOUT SYSTEM OASIS\n#ENDIF\nLABEL ORDER A",
         "LABEL ORDER A","semantic.connect.incremental_conditional"},
        {"LAYOUT SYSTEM CNET\nLABEL ORDER A",NULL,NULL}
    };
    for (size_t i=0;i<sizeof(cases)/sizeof(cases[0]);i++) for (int strict=0;strict<2;strict++) {
        char src[256]; svrf_validation_options o={0}; svrf_result *r=NULL;
        int n=snprintf(src,sizeof(src),"%s%s",base,cases[i].src); assert(n>=0 && (size_t)n<sizeof(src));
        o.parser.strict=strict; o.skip_includes=1;
        assert(svrf_validate(src,(size_t)n,&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==(cases[i].code ? 1u : 0u));
        if (cases[i].code) {
            const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
            assert(!strcmp(d->code,cases[i].code) && d->severity==(i==1 && !strict ? SVRF_WARNING : SVRF_ERROR));
            assert(d->origin.source.size==strlen(cases[i].site) && !memcmp(d->origin.source.data,cases[i].site,d->origin.source.size));
        }
        svrf_free(r);
    }
    {
        const char *src="LAYOUT SYSTEM GDSII\nLAYER A 1\nLAYER Lib::Wire 2\nCONNECT A Lib::Wire\n"
                        "LABEL\nORDER A\n Lib::Wire\nDISCONNECT";
        svrf_result *r=NULL; svrf_validation_options o={0}; o.skip_includes=1;
        assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
        const svrf_value *args=svrf_field(statement(r,4),"arguments");
        assert(svrf_count(args)==2 && eq(svrf_at(args,1),"LIB::WIRE"));
        const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
        assert(!strcmp(d->code,"semantic.connect.disconnect_inactive") && d->severity==SVRF_WARNING);
        svrf_free(r);
    }
}
static void label_orders(void) {
    const char *src="LAYER \"017\" 2\nLAYER VIA1 3\nCONNECT 0007 8 BY VIA1\nLABEL ORDER 007 \"017\" 8 VIA1";
    svrf_validation_options o={0}; svrf_result *r=NULL; o.skip_includes=1;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *args=svrf_field(statement(r,3),"arguments"),*number=svrf_at(args,0);
    assert(svrf_typeof(number)==SVRF_NUMBER && svrf_value_span(number).end.byte-svrf_value_span(number).begin.byte==3);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.connect.label_not_connected") && d->origin.source.size==5);
    assert(!memcmp(d->origin.source.data,"\"017\"",5)); svrf_free(r);
    src="#IFDEF F\nLAYER X 1\n#ELSE\nLAYER X 2\n#ENDIF\n#IFDEF F\nCONNECT 2\n#ELSE\nCONNECT 1\n#ENDIF\nLABEL ORDER X";
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.connect.label_not_connected") && d->severity==SVRF_ERROR); svrf_free(r);
}
static void original_sets(void) {
    const char *src="LAYER X 1 2\nLAYER Y 2 3\nCONNECT 8 9 BY X Y\nATTACH\n 9\n 002";
    svrf_validation_options o={0}; svrf_result *r; o.skip_includes=1;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK);
    const svrf_value *a=statement(r,3);
    assert(!strcmp(svrf_node_kind(a),"Attach") && eq(svrf_field(a,"net"),"002"));
    assert(svrf_value_span(svrf_field(a,"net")).begin.byte==(size_t)(strstr(src,"002")-src));
    size_t overlap=0,member=0,target=0;
    for (size_t i=0;i<svrf_diagnostic_count(r);i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        if (!strcmp(d->code,"semantic.connect.set_overlap")) { overlap++; assert(d->origin.source.size==1 && *d->origin.source.data=='Y'); }
        if (!strcmp(d->code,"semantic.connect.set_member")) { member++; assert(d->origin.source.size==3); }
        if (!strcmp(d->code,"semantic.attach.target_not_connected")) { target++; assert(d->origin.source.size==3); }
    }
    assert(overlap==1 && member==1 && target==1); svrf_free(r);
    src="#IFDEF FLAG\nLAYER X 2 3\n#ELSE\nLAYER X 4 5\n#ENDIF\nCONNECT 2 X";
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.connect.conditional_set_member")); svrf_free(r);
}
static void layer_derivations(void) {
    const char *src="LAYER M 1\nLAYER N 2\nCONNECT M N BY Routed\n"
                    "ROUTED = COPY Edges\nEdges = EXT M < 1\n NOT\n CONNECTED\nATTACH Routed N";
    svrf_validation_options o={0}; svrf_result *r=NULL; o.skip_includes=1;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    const svrf_value *x=svrf_field(statement(r,4),"expression"),*ms=svrf_field(x,"modifiers");
    assert(svrf_count(svrf_field(x,"operands"))==1 && svrf_count(ms)==2);
    assert(eq(svrf_at(ms,0),"NOT") && eq(svrf_at(ms,1),"CONNECTED"));
    size_t errors=0;
    for (size_t i=0;i<2;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        if (!strcmp(d->code,"semantic.connect.dependent_layer")) { errors|=1; assert(d->origin.span.begin.line==3); }
        if (!strcmp(d->code,"semantic.attach.derived_source")) { errors|=2; assert(d->origin.span.begin.line==8); }
        assert(d->severity==SVRF_ERROR && d->origin.source.size==6 && !memcmp(d->origin.source.data,"Routed",6));
    }
    assert(errors==3); svrf_free(r);
    src="LAYER M 1\n#IFDEF F\nX = NET M vdd\n#ELSE\nX = COPY M\n#ENDIF\n"
        "#IFDEF F\nDRC INCREMENTAL CONNECT YES\n#ENDIF\nCONNECT X";
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && svrf_valid(r) && !svrf_diagnostic_count(r)); svrf_free(r);
}
static void protected_context(void) {
    const char *src="DMACRO M X {\n#DECRYPT\nIF (1) {\n#INCLUDE only_copy\n} ELSE { COPY X }\n#ENDCRYPT\n}\n"
                    "R {\n#ENCRYPT\nNoise\n#INCLUDE unread\n#ENDCRYPT\n}";
    Recorder rec={0}; svrf_validation_options o={0}; svrf_result *r=NULL;
    o.parser.strict=1; o.filename="root"; o.reader=resolve; o.reader_context=&rec;
    assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==1 && !rec.unexpected);
    const svrf_value *plain=svrf_at(svrf_field(statement(r,0),"body"),0),*arm=svrf_at(svrf_field(plain,"body"),0);
    const svrf_value *op=svrf_at(svrf_field(arm,"then_body"),0),*opaque=svrf_at(svrf_field(statement(r,1),"body"),0);
    assert(eq(svrf_field(plain,"parse_status"),"plaintext") && !strcmp(svrf_node_kind(arm),"IfExpr"));
    assert(eq(svrf_field(op,"op"),"COPY") && eq(svrf_field(svrf_field(op,"operand"),"name"),"X"));
    svrf_location loc=svrf_locate(r,svrf_node_span(op));
    assert(loc.include_depth==1 && loc.filename.size==9 && !memcmp(loc.filename.data,"only_copy",9));
    assert(eq(svrf_field(opaque,"parse_status"),"opaque") && !svrf_count(svrf_field(opaque,"body")));
    svrf_free(r);
    for (int first=0;first<2;first++) {
        src=first ? "INCLUDE macro-head\nINCLUDE frag\n}\nINCLUDE frag\n" : "INCLUDE frag\nINCLUDE macro-head\nINCLUDE frag\n}\n";
        rec=(Recorder){0};
        assert(svrf_validate(src,strlen(src),&o,&r)==SVRF_OK && rec.reads==3 && !rec.unexpected);
        opaque=statement(r,first ? 1 : 0); plain=svrf_at(svrf_field(statement(r,first ? 0 : 1),"body"),0);
        assert(eq(svrf_field(opaque,"parse_status"),"opaque") && eq(svrf_field(plain,"parse_status"),"plaintext"));
        svrf_string raw=svrf_source(r,svrf_node_span(opaque));
        assert(raw.size>=sizeof(protected_fragment)-1 && !memcmp(raw.data,protected_fragment,sizeof(protected_fragment)-1));
        arm=svrf_at(svrf_field(plain,"body"),0); op=svrf_at(svrf_field(arm,"then_body"),0);
        loc=svrf_locate(r,svrf_node_span(op));
        assert(eq(svrf_field(op,"op"),"COPY") && loc.include_depth==2 && loc.filename.size==9 &&
               !memcmp(loc.filename.data,"only_copy",9) && loc.include_stack[1].size==4);
        svrf_free(r);
    }
}
static void includes(void) {
    Recorder rec={0};
    svrf_validation_options v={0};
    svrf_result *r;
    const char *src="VARIABLE LIMIT (\r\nINCLUDE expr\r\n)\nLAYER M 1\nR {\nINCLUDE mid\nINCLUDE again\n}\n"
                    "#DECRYPT\r\nINCLUDE defs\r\n#ENDCRYPT\n";
    svrf_location loc; const svrf_value *rule,*op; const svrf_diagnostic *diag;
    size_t i;
    v.reader=resolve; v.reader_context=&rec; v.filename="root.15a"; v.parser.strict=1;
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK);
    assert(svrf_valid(r) && svrf_diagnostic_count(r)==0);
    assert(rec.reads==5 && rec.unexpected==0);
    assert(svrf_input(r).size==strlen(src));
    rule=statement(r,2); assert(svrf_count(svrf_field(rule,"body"))==2);
    for (i=0;i<2;i++) {
        op=svrf_at(svrf_field(rule,"body"),i);
        loc=svrf_locate(r,svrf_node_span(op));
        assert(loc.span.begin.line==2 && loc.span.begin.column==1 && loc.span.begin.offset==10);
        assert(loc.include_depth==2 && loc.include_stack[1].size==(i ? 5u : 3u));
        assert(loc.filename.size==4 && !memcmp(loc.filename.data,"leaf",4));
        assert(loc.source.size==13 && !memcmp(loc.source.data,"INT M < LIMIT",13));
    }
    assert(eq(svrf_field(statement(r,3),"content"),"INCLUDE defs"));
    assert(eq(svrf_field(svrf_at(svrf_field(statement(r,3),"body"),0),"name"),"EXTRA")); svrf_free(r);
    src="/*\nINCLUDE missing\n*/\n// INCLUDE ignored\nLAYER M 1\n";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && !svrf_valid(r));
    diag=svrf_diagnostic_at(r,0); assert(!strcmp(diag->code,"validation.include.missing_file") && diag->origin.span.begin.line==2); svrf_free(r);
    v.ignore_commented_includes=1; assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && svrf_valid(r)); svrf_free(r);
    src="INCLUDE cycle\nLAYER M 1";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && !svrf_valid(r));
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"validation.include.cycle")); svrf_free(r);
    src="LAYER M 1\nINCLUDE alias\n";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    diag=svrf_diagnostic_at(r,0);
    assert(!strcmp(diag->code,"validation.include.cycle") && diag->origin.include_depth==0);
    assert(diag->origin.span.begin.line==2 && diag->origin.span.end.line==3); svrf_free(r);
    /* The identity of "first" is also an unrelated request path. */
    for (int reverse=0;reverse<2;reverse++) {
        src=reverse ? "INCLUDE token\nINCLUDE first\n" : "INCLUDE first\nINCLUDE token\n";
        rec=(Recorder){0};
        assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && svrf_valid(r));
        assert(rec.reads==2 && !rec.unexpected);
        for (i=0;i<2;i++) {
            int first=i==(size_t)reverse;
            op=statement(r,i);
            assert(eq(svrf_field(op,"name"),first ? "A" : "B"));
            loc=svrf_locate(r,svrf_node_span(op));
            assert(loc.filename.size==5 && !memcmp(loc.filename.data,first ? "token" : "other",5));
        }
        svrf_free(r);
    }
    {
        const char invalid[]="LAYER M 1\nINCLUDE \"${BAD\0NAME}\"\n";
        rec.reads=0;
        assert(svrf_validate(invalid,sizeof(invalid)-1,&v,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
        assert(!strcmp(svrf_diagnostic_at(r,0)->code,"validation.include.invalid_path") && rec.reads==0);
        svrf_free(r);
    }
    src="#ENCRYPT\n|\nINCLUDE missing\n#ENDCRYPT\nVARIABLE NAMES\nINCLUDE cell-list\n";
    rec.reads=0;
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && rec.reads==0); svrf_free(r);
    src="#ENCRYPT\nLAYER M 1\n|\nINCLUDE missing\n#ENDCRYPT\n";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_PARSE_ERROR && rec.reads==0); svrf_free(r);
    src="#ENCRYPT\nabc@!xyz\nINCLUDE missing\n#ENDCRYPT\nLAYER M 1";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && rec.reads==0);
    assert(eq(svrf_field(statement(r,0),"parse_status"),"opaque")); svrf_free(r);
    src="#PRAGMA ENV SVRF_SYNTHETIC_TEST_INCLUDE defs\nINCLUDE $SVRF_SYNTHETIC_TEST_INCLUDE\n";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && svrf_valid(r));
    assert(eq(svrf_field(statement(r,1),"name"),"EXTRA")); svrf_free(r);
    src="LAYER DRC:1 2\nINCLUDE:FLAG { DRC:1 NOT INTERACT DRC:1 }";
    rec.reads=0;
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && svrf_valid(r) && !rec.reads);
    assert(eq(svrf_field(statement(r,1),"name"),"INCLUDE:FLAG"));
    assert(eq(svrf_field(svrf_at(svrf_field(statement(r,1),"body"),0),"op"),"NOT INTERACT")); svrf_free(r);
}
static void tvf_include_boundaries(void) {
    Recorder rec={0}; svrf_validation_options v={0}; svrf_result *r=NULL;
    const svrf_value *body; const svrf_diagnostic *d; svrf_location loc;
    const char *src="#!tvf\r\ntvf::VERBATIM {INCLUDE \"defs\"}; tvf::VERBATIM {LAYER Next 3}";
    v.reader=resolve; v.reader_context=&rec; v.filename="parent"; v.parser.strict=1;
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && !svrf_diagnostic_count(r));
    assert(rec.reads==1 && !rec.unexpected);
    assert(svrf_input(r).size==strlen(src) && !memcmp(svrf_input(r).data,src,strlen(src)));
    assert(eq(svrf_field(statement(r,0),"content"),
              "#!tvf\r\ntvf::VERBATIM {LAYER EXTRA 2\n}; tvf::VERBATIM {LAYER Next 3}"));
    body=svrf_field(statement(r,0),"body");
    assert(svrf_count(body)==2 && eq(svrf_field(svrf_at(body,0),"name"),"EXTRA"));
    loc=svrf_locate(r,svrf_node_span(svrf_at(body,0)));
    assert(loc.include_depth==1 && loc.filename.size==4 && !memcmp(loc.filename.data,"defs",4));
    assert(loc.include_stack[0].size==6 && !memcmp(loc.include_stack[0].data,"parent",6));
    assert(!loc.span.begin.byte && loc.source.size==13 && !memcmp(loc.source.data,"LAYER EXTRA 2",13));
    loc=svrf_locate(r,svrf_node_span(svrf_at(body,1)));
    assert(!loc.include_depth && loc.span.begin.byte==(size_t)(strstr(src,"LAYER Next")-src));
    assert(loc.span.begin.line==2 && loc.source.size==12 && !memcmp(loc.source.data,"LAYER Next 3",12));
    svrf_free(r);

    rec=(Recorder){0};
    src="#!tvf\ntvf::VERBATIM {TVF}; tvf::VERBATIM {FUNCTION F [/*}; # */]\r\n"
        "tvf::VERBATIM {\nINCLUDE hidden\n*/]}; tvf::VERBATIM {#INCLUDE defs}";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && svrf_valid(r));
    assert(svrf_diagnostic_count(r)==1);
    d=svrf_diagnostic_at(r,0);
    assert(d->severity==SVRF_WARNING && !strcmp(d->code,"validation.support.limited_feature"));
    assert(d->origin.span.begin.byte==(size_t)(strstr(src,"TVF}")-src));
    assert(rec.reads==1 && !rec.unexpected);
    body=svrf_field(statement(r,0),"body");
    assert(svrf_count(body)==2 && eq(svrf_field(svrf_at(body,1),"name"),"EXTRA"));
    assert(eq(svrf_at(svrf_field(svrf_at(body,0),"arguments"),1),"[/*\n\nINCLUDE hidden\n*/]"));
    svrf_free(r);

    rec=(Recorder){0};
    src="#!tvf\r\ntvf::VERBATIM {INCLUDE defs}; # \xce\xb2\r\n"
        "::tvf::VERBATIM {  INCLUDE}; tvf::VERBATIM {LAYER Next 3}";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && !svrf_valid(r));
    assert(rec.reads==1 && !rec.unexpected && svrf_diagnostic_count(r)==1);
    d=svrf_diagnostic_at(r,0); loc=d->origin;
    assert(!strcmp(d->code,"validation.include.invalid_syntax") && !loc.include_depth);
    assert(loc.filename.size==6 && !memcmp(loc.filename.data,"parent",6));
    assert(loc.span.begin.byte==(size_t)(strstr(src,"INCLUDE}")-src) && loc.span.begin.offset+1==loc.span.begin.byte);
    assert(loc.span.begin.line==3 && loc.span.begin.column==20 && loc.span.end.byte==loc.span.begin.byte+7);
    assert(loc.source.size==7 && !memcmp(loc.source.data,"INCLUDE",7));
    assert(eq(svrf_field(statement(r,0),"content"),"#!tvf\r\ntvf::VERBATIM {LAYER EXTRA 2\n}; # \xce\xb2\r\n"
              "::tvf::VERBATIM {}; tvf::VERBATIM {LAYER Next 3}"));
    svrf_free(r);

    rec=(Recorder){0}; v.parser.strict=0;
    src="#!tvf\ntvf::VERBATIM {INCLUDE defs}; set x 1\ntvf::VERBATIM {\nINCLUDE hidden\n}";
    assert(svrf_validate(src,strlen(src),&v,&r)==SVRF_OK && !svrf_valid(r));
    assert(rec.reads==1 && !rec.unexpected && svrf_diagnostic_count(r)==2);
    assert(eq(svrf_field(statement(r,0),"parse_status"),"partial"));
    assert(eq(svrf_field(statement(r,0),"content"),
              "#!tvf\ntvf::VERBATIM {LAYER EXTRA 2\n}; set x 1\ntvf::VERBATIM {\nINCLUDE hidden\n}"));
    d=svrf_diagnostic_at(r,0);
    if (!strcmp(d->code,"semantic.tvf.incomplete")) d=svrf_diagnostic_at(r,1);
    else assert(!strcmp(svrf_diagnostic_at(r,1)->code,"semantic.tvf.incomplete"));
    assert(!strcmp(d->code,"parser.tvf.opaque_tcl"));
    loc=d->origin;
    assert(!loc.include_depth && loc.span.begin.byte==(size_t)(strstr(src,"set x")-src));
    assert(loc.span.begin.line==2 && loc.source.size==1 && loc.source.data[0]=='s');
    assert(d->span.begin.line==3 && d->span.begin.byte!=loc.span.begin.byte);
    svrf_free(r);
}
static void measure_and_size_fields(void) {
    const char src[]="LAYER W 1\nRESOLUTION 250\nOut=DFM SIZE W BY \"MiXeD\" STEP 0 BEVEL 2 ALLOW 45\n"
        "A=SIZE W BY .0005\nB=AREA W < ABS(1,2)\nC=W WITH WIDTH < (1 < 2)\n"
        "D=W NOT WITH NEIGHBOR == 2 SPACE < UnknownFn(1)\nF=DFM SIZE W BY 3 STEP 0";
    const char *codes[]={"semantic.size.precision","semantic.numeric.arity","semantic.numeric.expression",
                         "semantic.numeric.function","semantic.dfm_size.property"};
    const char *sites[]={".0005","ABS(1,2)","(1 < 2)","UnknownFn(1)","3"};
    svrf_result *r=NULL; svrf_validation_options opts={0}; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==5);
    for (size_t i=0;i<5;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        assert(!strcmp(d->code,codes[i]) && d->origin.source.size==strlen(sites[i]) &&
               !memcmp(d->origin.source.data,sites[i],strlen(sites[i])));
    }
    const svrf_value *mods=svrf_field(svrf_field(statement(r,2),"expression"),"modifiers"),
        *name=svrf_at(svrf_field(svrf_at(mods,0),"arguments"),0);
    assert(!strcmp(svrf_node_kind(name),"DfmSizeName") && eq(svrf_field(name,"name"),"MiXeD"));
    assert(svrf_value_span(name).begin.byte==(size_t)(strstr(src,"\"MiXeD\"")-src));
    svrf_free(r);
}
static void transform_fields(void) {
    const char src[]="LAYER W 1\nEdgeA=ANGLE W == 0\nRot=ROTATE EdgeA BY -440\n"
        "One=SNAP W 6 -2\nTwo=SNAP W 6 (-2)\n"
        "Moved=DFM SHIFT EDGE [Rot] INSIDE BY \"Shift Amount\" ENDSONLY 2 \"UseEnd\"\n"
        "Box=EXTENTS W CENTERS ABS(1,2)\n";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    const char *const codes[]={"semantic.drc.geometry_value","semantic.numeric.arity"},*const sites[]={"(-2)","ABS(1,2)"};
    for (size_t i=0;i<2;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        assert(!strcmp(d->code,codes[i]) && d->origin.source.size==strlen(sites[i]) &&
               !memcmp(d->origin.source.data,sites[i],d->origin.source.size));
    }
    const svrf_value *one=svrf_field(svrf_field(statement(r,3),"expression"),"operands"),
        *two=svrf_field(svrf_field(statement(r,4),"expression"),"operands"),
        *move=svrf_field(statement(r,5),"expression"),*mods=svrf_field(move,"modifiers"),
        *prop=svrf_at(svrf_field(svrf_at(mods,0),"arguments"),0);
    assert(svrf_count(one)==2 && eq(svrf_field(svrf_at(one,1),"op"),"-") && svrf_count(two)==3);
    assert(!strcmp(svrf_node_kind(svrf_at(svrf_field(move,"operands"),0)),"EdgeDirectedLayer"));
    assert(!strcmp(svrf_node_kind(prop),"DfmPropertyLabel") && eq(svrf_field(prop,"name"),"Shift Amount"));
    assert(svrf_value_span(prop).begin.byte==(size_t)(strstr(src,"\"Shift Amount\"")-src));
    assert(eq(svrf_field(svrf_at(svrf_field(svrf_at(mods,1),"arguments"),1),"name"),"UseEnd"));
    svrf_free(r);
}
static void layout_extent_fields(void) {
    const char src[]="LAYER A 1\nLAYER B 2\nE=ANGLE A == 0\n"
        "O=EXTENT (A OR B) AND A\nD=EXTENT DRAWN ORIGINAL IGNORE B 22\n"
        "C=EXTENT CELL Mix-Leaf \"Pin*\" MAPPED OCCUPIED OVER .5 RING 1 WINDOW PRESERVE\n"
        "Bad=EXTENT DRAWN IGNORE E\n";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *err=svrf_diagnostic_at(r,0);
    assert(!strcmp(err->code,"semantic.extent_drawn.original_layer") && err->origin.source.size==1 && err->origin.source.data[0]=='E');
    const svrf_value *outer=svrf_field(statement(r,3),"expression"),*inner=svrf_field(outer,"left");
    assert(eq(svrf_field(outer,"op"),"AND") && eq(svrf_field(inner,"op"),"EXTENT"));
    assert(eq(svrf_field(svrf_at(svrf_field(inner,"operands"),0),"op"),"OR"));
    const svrf_value *drawn=svrf_field(statement(r,4),"expression"),*fs=svrf_field(drawn,"modifiers");
    assert(!svrf_count(svrf_field(drawn,"operands")) && svrf_count(fs)==2 && eq(svrf_field(svrf_at(fs,0),"kind"),"ORIGINAL"));
    const svrf_value *ignore=svrf_at(fs,1),*values=svrf_field(ignore,"arguments");
    assert(eq(svrf_field(ignore,"kind"),"IGNORE") && svrf_count(values)==2 && eq(svrf_field(svrf_at(values,0),"name"),"B"));
    assert(svrf_value_span(ignore).begin.byte==(size_t)(strstr(src,"IGNORE B")-src));
    const svrf_value *cell=svrf_field(statement(r,5),"expression"),*names=svrf_field(cell,"operands"),*mods=svrf_field(cell,"modifiers");
    assert(svrf_count(names)==2 && eq(svrf_field(svrf_at(names,0),"name"),"Mix-Leaf") && eq(svrf_field(svrf_at(names,1),"value"),"Pin*"));
    assert(svrf_count(mods)==4 && eq(svrf_field(svrf_at(mods,0),"kind"),"MAPPED OCCUPIED"));
    assert(eq(svrf_field(svrf_at(mods,3),"kind"),"WINDOW PRESERVE"));
    svrf_free(r);
}
static void layout_list_fields(void) {
    const char src[]="PEX PRESERVE CELL LIST bank\nLAYOUT CELL LIST Bank LeafMix \"Pin*\" TEXTED\n"
                     "LAYER Wire 1\nLAYOUT CELL LIST Metals BY LAYER Wire\nX=EXTENT CELL LIST bank\n";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.extent_cell.unknown_cell_list") && issue->origin.source.size==4);
    const svrf_value *args=svrf_field(statement(r,1),"arguments"),*leaf=svrf_at(args,1);
    assert(svrf_count(svrf_field(statement(r,1),"keywords"))==3 && svrf_count(args)==4);
    assert(eq(svrf_field(leaf,"name"),"LeafMix") && eq(svrf_field(svrf_at(args,2),"value"),"Pin*"));
    assert(svrf_value_span(leaf).begin.byte==(size_t)(strstr(src,"LeafMix")-src));
    assert(eq(svrf_field(svrf_at(args,3),"kind"),"TEXTED"));
    const svrf_value *by=svrf_at(svrf_field(statement(r,3),"arguments"),1);
    assert(eq(svrf_field(by,"kind"),"BY LAYER") && eq(svrf_field(svrf_at(svrf_field(by,"arguments"),0),"name"),"WIRE"));
    svrf_free(r);
}
static void cell_window_fields(void) {
    const char src[]="LAYER Wire 1\nLAYOUT WINDEL CELL MiXeD HIER PRESERVE \"Met*\" Wire\r\n"
        "BY LAYER Wire PRIMARY HALO 1\nLAYOUT WINDOW CELL LIST bank\nLAYOUT CELL LIST Bank Leaf";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.window_cell.unknown_cell_list") && issue->origin.source.size==4);
    const svrf_value *args=svrf_field(statement(r,1),"arguments"),*hier=svrf_at(args,1),*by=svrf_at(args,2);
    assert(svrf_count(args)==4 && eq(svrf_field(svrf_at(args,0),"name"),"MiXeD"));
    const svrf_value *keep=svrf_at(svrf_field(hier,"arguments"),0),*layers=svrf_field(keep,"arguments");
    assert(eq(svrf_field(keep,"kind"),"PRESERVE") && eq(svrf_field(svrf_at(layers,0),"value"),"Met*"));
    assert(eq(svrf_field(svrf_at(svrf_field(by,"arguments"),1),"kind"),"PRIMARY"));
    assert(svrf_value_span(by).begin.byte==(size_t)(strstr(src,"BY LAYER")-src));
    svrf_free(r);
}
static void stamp_and_edge_direction(void) {
    const char src[]="LAYER A 1\nLAYER B 2\nR { STAMP A BY B\r\nABUT ALSO }\n"
        "E=DFM DIRECTION A RIGHT EXTEND BY \"MiX\" INPLACE\nX=STAMP E BY B";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.stamp.layer_kind") && issue->origin.source.size==1 && *issue->origin.source.data=='E');
    const svrf_value *wrapped=svrf_at(svrf_field(statement(r,2),"body"),0),*op=svrf_field(wrapped,"expr");
    const svrf_value *flag=svrf_at(svrf_field(wrapped,"modifiers"),0),*direction=svrf_field(statement(r,3),"expression");
    assert(eq(svrf_field(op,"op"),"STAMP") && eq(svrf_field(svrf_field(op,"right"),"name"),"B"));
    assert(eq(svrf_field(flag,"kind"),"ABUT ALSO") && svrf_value_span(flag).begin.byte==(size_t)(strstr(src,"ABUT")-src));
    const svrf_value *mods=svrf_field(direction,"modifiers"),*ext=svrf_at(mods,1),*prop=svrf_at(svrf_field(ext,"arguments"),0);
    assert(svrf_count(svrf_field(direction,"operands"))==1 && eq(svrf_field(svrf_at(mods,0),"kind"),"RIGHT"));
    assert(eq(svrf_field(ext,"kind"),"EXTEND BY") && !strcmp(svrf_node_kind(prop),"DfmPropertyLabel") && eq(svrf_field(prop,"name"),"MiX"));
    svrf_free(r);
}
static void copy_conversions(void) {
    const char deck[]="LAYER Wire 1\nE=EXTERNAL Wire < 2\nA=DFM COPY E EDGE\n"
        "B=DFM COPY A CLUSTER\nC=DFM COPY B TIE CENTER\n"
        "Bad=DFM COPY Wire EDGE\nUnknown=COPY Bad\nWrong=COPY B";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(deck,sizeof(deck)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    unsigned seen=0;
    for (size_t i=0;i<2;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        if (!strcmp(d->code,"semantic.dfm_copy.layer_kind")) {
            assert(d->span.begin.byte==(size_t)(strstr(deck,"Wire EDGE")-deck) && d->span.end.byte==d->span.begin.byte+4);
            seen|=1;
        } else {
            assert(!strcmp(d->code,"semantic.copy.layer_kind") && d->span.begin.byte==sizeof(deck)-2);
            seen|=2;
        }
    }
    assert(seen==3); svrf_free(r);
    const char implicit[]="LAYER W 1\nDist=EXTERNAL (ANGLE W == 45) < 2\nGood=DFM COPY Dist TIE\n"
        "Bad=ENC < 2 [W]\n(COPY W)";
    assert(svrf_validate(implicit,sizeof(implicit)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *dim=svrf_field(statement(r,1),"expression"),*in=svrf_at(svrf_field(dim,"operands"),0);
    assert(!strcmp(svrf_node_kind(in),"ConstrainedExpr") && eq(svrf_field(svrf_field(in,"expr"),"op"),"ANGLE"));
    assert(svrf_value_span(in).begin.byte==(size_t)(strchr(implicit,'(')-implicit));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.dimensional.implicit_edge_input") && d->span.begin.byte==(size_t)(strstr(implicit,"(COPY W)")-implicit));
    const svrf_value *edge=svrf_at(svrf_field(svrf_field(statement(r,3),"expression"),"operands"),0);
    assert(eq(svrf_field(edge,"mode"),"positive") && svrf_value_span(edge).begin.byte==(size_t)(strchr(implicit,'[')-implicit));
    svrf_free(r);
    const char kept[]="LAYER Track 1\nLAYOUT PATH LAYER SKEW PATH ONLY \"Tr*\"\n"
        "Alias=COPY Track\nBad=SIZE Alias BY 1\nFlat=DFM COPY Alias REGION\nGood=SIZE Flat BY 1";
    assert(svrf_validate(kept,sizeof(kept)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *decl=statement(r,1),*fields=svrf_field(decl,"arguments");
    assert(svrf_count(svrf_field(decl,"keywords"))==3 && svrf_count(fields)==2);
    assert(eq(svrf_field(svrf_at(fields,0),"kind"),"SKEW PATH ONLY") && eq(svrf_field(svrf_at(fields,1),"value"),"Tr*"));
    assert(svrf_value_span(svrf_at(fields,1)).begin.byte==(size_t)(strstr(kept,"\"Tr*\"")-kept));
    d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.size.preserving_input") && d->span.begin.byte==(size_t)(strstr(kept,"Alias BY")-kept));
    svrf_free(r);
    const char settings[]="LAYER Track 1\n#IFDEF M\nLAYOUT PATH LAYER Track\n#ELSE\nLAYOUT MULTIGON LAYER Track\n#ENDIF\n"
        "LAYOUT WINDOW CLIP NO\nSNAP OFFGRID YES";
    opts.parser.strict=0;
    assert(svrf_validate(settings,sizeof(settings)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.preservation.setting_conflict") && d->severity==SVRF_ERROR);
    assert(d->span.begin.byte==(size_t)(strstr(settings,"SNAP OFFGRID YES")-settings) && d->span.end.byte==sizeof(settings)-1);
    svrf_free(r);
}

static void result_controls(void) {
    const char src[]="LAYER Track 1\nLAYOUT PATH LAYER Track\n"
        "LAYOUT INPUT EXCEPTION SEVERITY PATH_ACUTE 5\n"
        "LAYOUT INPUT EXCEPTION SEVERITY POLYGON_ACUTE 0 RDB \"label\"\nLAYOUT INPUT EXCEPTION RDB reports/MiX\n"
        "DRC CHECK MAP MAGX \"MAGY\" TEXTTAG MAGX AREF MAGY 2 4\nDRC CHECK MAP R Other MAGY 1";
    svrf_result *r=NULL; svrf_validation_options opts={0}; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    const char *sites[]={"LAYOUT INPUT EXCEPTION SEVERITY PATH_ACUTE","DRC CHECK MAP R Other"};
    for (size_t i=0;i<2;i++) {
        const svrf_diagnostic *diag=svrf_diagnostic_at(r,i);
        assert(!strcmp(diag->code,"semantic.preservation.setting_conflict"));
        assert(diag->span.begin.byte==(size_t)(strstr(src,sites[i])-src));
    }
    const svrf_value *args=svrf_field(statement(r,4),"arguments");
    assert(eq(svrf_field(svrf_at(args,0),"value"),"reports/MiX"));
    args=svrf_field(statement(r,5),"arguments");
    assert(eq(svrf_field(svrf_at(args,0),"value"),"MAGX") && eq(svrf_field(svrf_at(args,2),"kind"),"TEXTTAG"));
    svrf_free(r);
    const char files[]="DRC CHECK MAP A Reports/MiX MAG (1 + 1)\nDRC CHECK MAP B \"Reports/MiX\" MAG 3\n"
        "DRC CHECK MAP C Shared PREC 2\nDRC RESULTS DATABASE Shared GDS2 APPEND \"End\"";
    assert(svrf_validate(files,sizeof(files)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.check_map.magnification_conflict"));
    assert(!strcmp(svrf_diagnostic_at(r,1)->code,"semantic.check_map.global_override"));
    args=svrf_field(statement(r,3),"arguments");
    assert(eq(svrf_field(svrf_at(args,0),"value"),"Shared"));
    svrf_free(r);
    const char routes[]="#IFDEF Mode\nDRC RESULTS DATABASE First OASIS\n#ELSE\nDRC RESULTS DATABASE Other GDS\n#ENDIF\n"
        "DRC CHECK MAP A\nDRC CHECK MAP a First\nDRC CHECK MAP B OASIS Sink\nDRC CHECK MAP C GDS Sink";
    opts.parser.strict=0;
    assert(svrf_validate(routes,sizeof(routes)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    const svrf_diagnostic *a=svrf_diagnostic_at(r,0),*b=svrf_diagnostic_at(r,1);
    assert(!strcmp(a->code,"semantic.check_map.duplicate_mapping") && a->severity==SVRF_WARNING);
    assert(!strcmp(b->code,"semantic.check_map.format_conflict") && b->severity==SVRF_ERROR);
    svrf_free(r);
    const char policy[]="DRC MAXIMUM RESULTS ESTIMATE 5\nDRC MAXIMUM VERTEX ALL\n"
        "DRC CHECK MAP Sig First APPEND Tag\nDRC CHECK MAP sig Second MAXIMUM RESULTS 6\n"
        "DRC CHECK MAP Other First";
    assert(svrf_validate(policy,sizeof(policy)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    args=svrf_field(statement(r,0),"arguments");
    assert(eq(svrf_field(svrf_at(args,0),"kind"),"ESTIMATE"));
    assert(!strcmp(svrf_node_kind(svrf_at(args,1)),"NumberLiteral"));
    assert(eq(svrf_field(svrf_at(svrf_field(statement(r,1),"arguments"),0),"kind"),"ALL"));
    a=svrf_diagnostic_at(r,0); b=svrf_diagnostic_at(r,1);
    assert(!strcmp(a->code,"semantic.check_map.maximum_results") &&
           a->span.begin.byte==(size_t)(strstr(policy,"MAXIMUM RESULTS 6")-policy));
    assert(!strcmp(b->code,"semantic.check_map.append_conflict") &&
           b->span.begin.byte==(size_t)(strstr(policy,"Other")-policy));
    svrf_free(r);
    const char lists[]="LAYER Wire 1\nERC SELECT CHECK ABORT LVS SVDB ONLY Sig.3:0.75V__1.1V\n"
        "DRC UNSELECT CHECK IF EMPTY Wire Sig.3:0.75V__1.1V\nDRC CHECK MAP A X AUTOREF Low\nDRC CHECK MAP B X AUTOREF High\n"
        "DRC CHECK MAP C One AREF Tile 2 3\nDRC CHECK MAP D Two AREF Tile 3 2";
    assert(svrf_validate(lists,sizeof(lists)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    args=svrf_field(statement(r,1),"arguments");
    assert(svrf_count(args)==3 && eq(svrf_field(svrf_at(args,0),"kind"),"ABORT LVS"));
    assert(eq(svrf_field(svrf_at(args,1),"kind"),"SVDB ONLY") && eq(svrf_field(svrf_at(args,2),"value"),"Sig.3:0.75V__1.1V"));
    assert(svrf_node_span(svrf_at(args,2)).begin.byte==(size_t)(strstr(lists,"Sig.3")-lists));
    args=svrf_field(statement(r,2),"arguments");
    assert(!strcmp(svrf_node_kind(svrf_at(args,0)),"LayerRef") && eq(svrf_field(svrf_at(args,0),"name"),"WIRE"));
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.check_map.autoref_prefix"));
    assert(!strcmp(svrf_diagnostic_at(r,1)->code,"semantic.check_map.aref_definition"));
    svrf_free(r);
    const char ring[]="DRC CHECK MAP R GDS Out AREF Tile 2 3 SUBSTITUTE 0 0 2 2 0 2 2 0";
    assert(svrf_validate(ring,sizeof(ring)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.check_map.substitute_polygon"));
    assert(svrf_diagnostic_at(r,0)->span.begin.byte==(size_t)(strstr(ring,"SUBSTITUTE")-ring));
    svrf_free(r);

    const char choice[]="#IFDEF Available\nDFM DEFAULTS RDB GDS FILE g\nDFM DEFAULTS RDB OASIS FILE o\n"
        "LAYER Maybe 2\n#ENDIF\nR {\n#IFDEF Mode\nDFM RDB GDS DEFAULT\n#ELSE\nDFM RDB OASIS DEFAULT\n"
        "#ENDIF\nMaybe 3 0\n}";
    const char *sites_rdb[]={strstr(choice,"GDS DEFAULT")+4,strstr(choice,"OASIS DEFAULT")+6,strstr(choice,"Maybe 3")};
    assert(svrf_validate(choice,sizeof(choice)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==3);
    for (size_t i=0;i<3;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        assert(!strcmp(d->code,i<2 ? "semantic.rdb.conditional_destination" : "semantic.reference.conditional"));
        assert(d->span.begin.byte==(size_t)(sites_rdb[i]-choice) && d->span.end.byte==d->span.begin.byte+(i<2 ? 7 : 5));
    }
    svrf_free(r);
}

static void erc_outputs(void) {
    const char src[]="ERC RESULTS DATABASE dest/Mixed.12 ASCII TOP\n#IFDEF On\nERC MAXIMUM RESULTS ALL\n#ENDIF\n"
        "ERC MAXIMUM RESULTS (3 + 1)\nERC MAXIMUM VERTEX 3\nDRC CELL NAME YES CELL SPACE XFORM ALL\n"
        "ERC SUMMARY REPORT logs/Mixed APPEND HIER\nLVS EXECUTE ERC YES\nLVS EXECUTE ERC NO";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==3);
    const svrf_value *args=svrf_field(statement(r,0),"arguments"),*file=svrf_at(args,0);
    assert(eq(svrf_field(file,"value"),"dest/Mixed.12") && svrf_node_span(file).begin.byte==(size_t)(strstr(src,"dest/")-src));
    assert(eq(svrf_field(svrf_at(args,1),"kind"),"ASCII") && eq(svrf_field(svrf_at(args,2),"kind"),"TOP"));
    args=svrf_field(statement(r,4),"arguments");
    assert(svrf_count(args)==4 && eq(svrf_field(svrf_at(args,1),"kind"),"CELL SPACE"));
    const char *sites[]={"VERTEX 3","ERC MAXIMUM RESULTS (","LVS EXECUTE ERC NO"};
    for (size_t i=0;i<3;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        assert(!strcmp(d->code,i ? "semantic.results.duplicate" : "semantic.directive.invalid_value"));
        assert(d->severity==(i==1 ? SVRF_WARNING : SVRF_ERROR));
        assert(d->span.begin.byte==(size_t)(strstr(src,sites[i])-src)+(i ? 0 : 7));
    }
    svrf_free(r);
    const char op_limits[]="DRC MAXIMUM RESULTS NAR (2 + 3)\nLVS PATHCHK MAXIMUM RESULTS 0";
    assert(svrf_validate(op_limits,sizeof(op_limits)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    assert(svrf_count(svrf_field(statement(r,0),"keywords"))==4 && svrf_count(svrf_field(statement(r,1),"keywords"))==4);
    assert(!strcmp(svrf_node_kind(svrf_at(svrf_field(statement(r,0),"arguments"),0)),"BinaryOp"));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.directive.invalid_value") && d->span.begin.byte==sizeof(op_limits)-2);
    svrf_free(r);
    const char reports[]="DFM SUMMARY REPORT Dir/Kept.4 APPEND HIER\n"
        "LVS REPORT MAXIMUM/Kept\nLVS REPORT MAXIMUM 1\nPERC REPORT MAXIMUM ALL\n"
        "PERC REPORT PLACEMENT LIST MAXIMUM (2 + 3)\nPERC REPORT MAXIMUM 0";
    assert(svrf_validate(reports,sizeof(reports)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==2);
    args=svrf_field(statement(r,0),"arguments");
    assert(eq(svrf_field(svrf_at(args,0),"value"),"Dir/Kept.4") && eq(svrf_field(svrf_at(args,1),"kind"),"APPEND"));
    assert(eq(svrf_at(svrf_field(statement(r,1),"arguments"),0),"MAXIMUM/Kept"));
    assert(svrf_count(svrf_field(statement(r,4),"keywords"))==5);
    assert(!strcmp(svrf_node_kind(svrf_at(svrf_field(statement(r,4),"arguments"),0)),"BinaryOp"));
    assert(!strcmp(svrf_diagnostic_at(r,0)->code,"semantic.directive.invalid_value"));
    assert(svrf_diagnostic_at(r,0)->span.begin.byte==sizeof(reports)-2);
    assert(!strcmp(svrf_diagnostic_at(r,1)->code,"semantic.results.duplicate"));
    svrf_free(r);
}

static void map_and_pin_report_fields(void) {
    const char src[]="LAYER\r\nMAP >=1.5 <8 TEXTTYPE ==3\n7\n2:End { COPY 1 }\n"
        "MASK SVDB DIRECTORY XDB\n#IFDEF F\nQUERY\n#ELSE\nSI\n#ENDIF\n"
        "LVS REPORT PINSWAPPED ORIGINAL SUBTYPE Mx(\"Case\") R0\n";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *map=statement(r,0),*bounds=svrf_field(map,"gds_num");
    assert(!strcmp(svrf_node_kind(map),"LayerMap") && svrf_count(bounds)==2);
    assert(eq(svrf_field(svrf_field(svrf_at(bounds,0),"value"),"value"),"1.5") &&
           eq(svrf_field(svrf_at(bounds,1),"op"),"<") && eq(svrf_field(map,"internal_num"),"7"));
    assert(!svrf_field(map,"target_texttype") && eq(svrf_field(statement(r,1),"name"),"2:END"));
    const svrf_value *db=svrf_field(statement(r,2),"arguments"),*branch=svrf_at(db,1);
    assert(eq(svrf_field(svrf_at(db,0),"value"),"XDB") && !strcmp(svrf_node_kind(branch),"IfDef"));
    assert(eq(svrf_field(svrf_at(svrf_field(branch,"then_body"),0),"kind"),"QUERY"));
    const svrf_value *args=svrf_field(statement(r,3),"arguments"),*device=svrf_at(args,1);
    assert(svrf_count(args)==3 && !strcmp(svrf_node_kind(device),"DeviceSelector"));
    assert(eq(svrf_field(svrf_field(device,"component_type"),"name"),"Mx") &&
           eq(svrf_field(svrf_field(device,"component_subtype"),"value"),"Case") &&
           !svrf_field(svrf_at(args,2),"component_subtype"));
    svrf_span span=svrf_node_span(device);
    assert(span.begin.byte==(size_t)(strstr(src,"Mx(")-src) && span.end.byte-span.begin.byte==strlen("Mx(\"Case\")"));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(svrf_diagnostic_count(r)==1 && !strcmp(d->code,"semantic.pinswapped.missing_svdb"));
    assert(d->severity==SVRF_WARNING && d->span.begin.byte==(size_t)(strstr(src,"ORIGINAL SUBTYPE")-src));
    svrf_free(r);
}

static void layout_inputs(void) {
    const char src[]="LAYOUT PATH Base.15a PREC 2 3 \"STDIN\" MAG AUTO\r\n"
        "LAYOUT PRIMARY MiX\n#IFDEF P\nLAYOUT MAGNIFY 2 PLACE\n#ENDIF";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *args=svrf_field(statement(r,0),"arguments"),*a=svrf_at(args,0),*b=svrf_at(args,1);
    assert(svrf_count(args)==2 && !strcmp(svrf_node_kind(a),"LayoutInputFile"));
    assert(eq(svrf_field(svrf_field(a,"path"),"name"),"Base.15a") && eq(svrf_field(svrf_field(b,"path"),"value"),"STDIN"));
    const svrf_value *prec=svrf_at(svrf_field(a,"options"),0),*ratio=svrf_field(prec,"arguments");
    assert(eq(svrf_field(prec,"kind"),"PREC") && eq(svrf_field(svrf_at(ratio,0),"value"),"2") &&
           eq(svrf_field(svrf_at(ratio,1),"value"),"3"));
    assert(eq(svrf_field(svrf_at(svrf_field(statement(r,1),"arguments"),0),"name"),"MiX"));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.layout_input.place") && d->severity==SVRF_WARNING);
    assert(d->span.begin.byte==(size_t)(strstr(src,"MAG AUTO")-src) && d->span.end.byte-d->span.begin.byte==8);
    svrf_free(r);
}

static void path_multiples(void) {
    const char src[]="LAYOUT INPUT EXCEPTION SEVERITY PATH_WIDTH_MULTIPLE 4\r\n"
        "LAYOUT INPUT EXCEPTION SEVERITY PATH_EXTENSION_MULTIPLE 0\n"
        "LAYOUT PATH WIDTH MULTIPLE (4 / 2)\nLAYOUT PATH WIDTH MULTIPLE .5";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==3);
    const svrf_value *v=svrf_at(svrf_field(statement(r,2),"arguments"),0);
    const char *expr=strstr(src,"(4 / 2)");
    assert(!strcmp(svrf_node_kind(v),"BinaryOp") && eq(svrf_field(v,"op"),"/"));
    assert(svrf_value_span(v).begin.byte==(size_t)(expr-src) && svrf_value_span(v).end.byte==(size_t)(expr-src)+7);
    const char *codes[]={"semantic.layout_exception.missing_multiple","semantic.layout_input.duplicate","semantic.directive.invalid_value"};
    const char *sites[]={"PATH_EXTENSION_MULTIPLE","LAYOUT PATH WIDTH MULTIPLE .5",".5"};
    unsigned seen=0;
    for (size_t i=0;i<3;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        size_t j=0; while (j<3 && strcmp(d->code,codes[j])) j++;
        assert(j<3 && d->severity==SVRF_ERROR && d->span.begin.byte==(size_t)(strstr(src,sites[j])-src));
        assert(d->span.end.byte-d->span.begin.byte==strlen(sites[j]));
        seen|=1u<<j;
    }
    assert(seen==7u);
    svrf_free(r);
}

static void dual_layout(void) {
    const char src[]="LAYOUT SYSTEM LEFDEF\nLAYOUT PATH Tech Design\n"
        "LAYOUT SYSTEM2 OA \"22.60\"\r\nLAYOUT PRIMARY2 \"*Core\"\n"
        "LAYOUT PATH2 StdIn MAGX 2 \"MiX.15a\" MAG AUTO\nLAYOUT BUMP2 40\n"
        "#IFDEF Grid\nLAYOUT PLACEMENT MULTIPLE (8 / 2)\n#ENDIF\n";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *files=svrf_field(statement(r,4),"arguments"),*a=svrf_at(files,0),*b=svrf_at(files,1);
    assert(svrf_count(files)==2 && !strcmp(svrf_node_kind(a),"LayoutInputFile") && !strcmp(svrf_node_kind(b),"LayoutInputFile"));
    assert(eq(svrf_field(svrf_field(a,"path"),"name"),"StdIn") && eq(svrf_field(svrf_field(b,"path"),"value"),"MiX.15a"));
    assert(eq(svrf_field(svrf_at(svrf_field(a,"options"),0),"kind"),"MAGX") &&
           eq(svrf_field(svrf_at(svrf_field(b,"options"),0),"kind"),"MAG AUTO"));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.layout_input.placement_magnification") && d->severity==SVRF_WARNING &&
           d->span.begin.byte==(size_t)(strstr(src,"MAG AUTO")-src) && d->span.end.byte-d->span.begin.byte==8);
    svrf_free(r);
}

static void source_database_paths(void) {
    const char src[]="#IFDEF Mode\r\nSOURCE SYSTEM CNET\r\n#ELSE\r\nSOURCE SYSTEM SPICE\r\n#ENDIF\r\n"
                     "SOURCE PATH ${DbRoot}/First\r\n  \"Second Dir\"";
    const char *spellings[]={"${DbRoot}/First","\"Second Dir\""};
    svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,NULL,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *args=svrf_field(statement(r,1),"arguments");
    assert(svrf_count(args)==2 && eq(svrf_at(args,0),spellings[0]) && eq(svrf_at(args,1),"Second Dir"));
    for (size_t i=0;i<2;i++) {
        svrf_span s=svrf_value_span(svrf_at(args,i));
        assert(s.begin.byte==(size_t)(strstr(src,spellings[i])-src) && s.end.byte-s.begin.byte==strlen(spellings[i]));
    }
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.source_input.cnet_paths") && d->severity==SVRF_WARNING &&
           d->span.begin.byte==svrf_value_span(svrf_at(args,1)).begin.byte);
    svrf_free(r);
}

static void top_cell_names(void) {
    const char src[]="#IFDEF F\r\nVARIABLE Pick \"Two Words\"\r\n#ENDIF\r\n"
                     "LAYOUT PRIMARY pIcK\r\nSOURCE PRIMARY pIcK";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *site=svrf_at(svrf_field(statement(r,2),"arguments"),0);
    assert(!strcmp(svrf_node_kind(site),"TraceName") && eq(svrf_field(site,"name"),"pIcK"));
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    size_t at=(size_t)(strstr(src,"pIcK")-src);
    assert(!strcmp(d->code,"semantic.input.top_cell_variable") && d->severity==SVRF_WARNING &&
           d->span.begin.byte==at && d->span.end.byte==at+4 && svrf_value_span(site).begin.byte>at);
    svrf_free(r);
    assert(svrf_validate("SOURCE PRIMARY",14,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==0);
    assert(svrf_count(svrf_field(statement(r,0),"arguments"))==0);
    svrf_free(r);
}

static void original_layers_and_warning_limits(void) {
    const char src[]="LAYER Mixed 7\r\nLAYER Set \"Mixed\" -2\nLAYER Other Undefined\n"
        "LVS REPORT WARNINGS OPENS ALL 0 CELL LIST Cells\nLAYOUT CELL LIST cells \"*\"";
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==3);
    const svrf_value *members=svrf_field(statement(r,1),"numbers"),*args=svrf_field(statement(r,3),"arguments");
    const svrf_value *group=svrf_at(args,0),*list=svrf_at(args,1);
    assert(svrf_count(members)==2 && eq(svrf_at(members,0),"Mixed") && eq(svrf_at(members,1),"-2"));
    assert(!strcmp(svrf_node_kind(group),"ReportWarningLimit") && eq(svrf_field(group,"warning_type"),"OPENS"));
    assert(eq(svrf_field(svrf_field(group,"maximum"),"kind"),"ALL") &&
           eq(svrf_field(svrf_field(group,"max_labels"),"value"),"0"));
    assert(eq(svrf_field(list,"kind"),"CELL LIST") && svrf_node_span(group).end.byte==(size_t)(strstr(src," CELL LIST")-src));
    const char *codes[]={"semantic.layer.number","semantic.layer.member","semantic.directive.invalid_value"};
    const char *sites[]={"-2","Undefined","0"};
    for (size_t i=0;i<3;i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        size_t pos=(size_t)(strstr(src,sites[i])-src);
        assert(!strcmp(d->code,codes[i]) && d->severity==SVRF_ERROR);
        assert(d->span.begin.byte==pos && d->span.end.byte==pos+strlen(sites[i]));
    }
    svrf_free(r);
}

static void drawn_checks(void) {
    const char deck[]="R { drawn\r\nacute }\nE=DRAWN SKEW\nGood=DFM COPY (DRAWN SKEW) EDGE\nBad=COPY E";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(deck,sizeof(deck)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_value *op=svrf_at(svrf_field(statement(r,0),"body"),0);
    assert(eq(svrf_field(op,"op"),"DRAWN ACUTE") && !svrf_count(svrf_field(op,"operands")));
    assert(!svrf_count(svrf_field(op,"constraints")) && !svrf_count(svrf_field(op,"modifiers")));
    assert(svrf_value_span(op).begin.byte==4 && svrf_value_span(op).end.byte==16);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.copy.layer_kind") && d->span.begin.byte==sizeof(deck)-2);
    svrf_free(r);
    const char wrapped[]="#DECRYPT\ndrawn\nacute\n#ENDCRYPT\n#ENCRYPT\nDRAWN SKEW\nUnrelated\n#ENDCRYPT";
    assert(svrf_parse(wrapped,sizeof(wrapped)-1,&opts.parser,&r)==SVRF_OK);
    const svrf_value *plain=statement(r,0),*opaque=statement(r,1);
    assert(eq(svrf_field(plain,"parse_status"),"plaintext") && svrf_count(svrf_field(plain,"body"))==1);
    op=svrf_at(svrf_field(plain,"body"),0);
    assert(eq(svrf_field(op,"op"),"DRAWN ACUTE") && svrf_value_span(op).begin.byte==9);
    assert(eq(svrf_field(opaque,"parse_status"),"opaque") && !svrf_count(svrf_field(opaque,"body")));
    svrf_free(r);
}

static void device_layer_annotations(void) {
    const char src[]="LAYER Metal 1\nP=DFM PROPERTY Metal [ K = AREA(Metal) ]\n"
        "D=DEVICE LAYER MN(Core) ANNOTATE P\n[PROPERTY X\nX=DFM_NUM_VAL(P,K)] EXCLUDE UNUSED\n"
        "LVS ANNOTATE DEVICES D\nCopyOfD=COPY D\nCONNECT Metal CopyOfD";
    svrf_validation_options opts={0};
    svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.device_layer.extraction_input"));
    assert(issue->span.begin.byte==sizeof(src)-1-strlen("CopyOfD"));
    const svrf_value *op=svrf_field(statement(r,2),"expression"),*ms=svrf_field(op,"modifiers");
    assert(svrf_count(ms)==5 && eq(svrf_at(ms,0),"MN(Core)") && eq(svrf_at(ms,4),"EXCLUDE UNUSED"));
    assert(eq(svrf_field(svrf_at(ms,2),"name"),"P"));
    assert(svrf_count(svrf_field(svrf_at(ms,3),"body"))==1);
    assert(svrf_value_span(svrf_at(ms,3)).begin.byte==(size_t)(strstr(src,"[PROPERTY X")-src));
    svrf_free(r);
}

static void lvs_devices(void) {
    const char src[]="LVS DEVICE TYPE RESISTOR Part\n[POS=Plus NEG=Minus] LAYOUT\n"
        "LVS FILTER COMPONENTS Part(X) Other PROPERTY Width(W) >= 3 < 5 SHORT P N SOURCE\n"
        "LVS FILTER UNUSED OPTION AB PROPERTY W < 7 DEVICES MN\n"
        "LVS MAP DEVICE MN(a) MN(b) LAYOUT\nLVS MAP DEVICE MN(a) MN(c) SOURCE\n"
        "LVS MAP DEVICE MN(A) MN(d)";
    svrf_validation_options opts={0};
    svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.lvs_device.duplicate_map"));
    assert(issue->span.begin.byte==(size_t)(strstr(src,"MN(A)")-src));
    const svrf_value *args=svrf_field(statement(r,0),"arguments");
    const svrf_value *pins=svrf_field(svrf_at(args,2),"items");
    assert(svrf_count(pins)==2 && eq(svrf_field(svrf_field(svrf_at(pins,1),"user_pin"),"name"),"Minus"));
    args=svrf_field(statement(r,1),"arguments");
    const svrf_value *prop=svrf_at(svrf_field(svrf_at(args,1),"arguments"),0);
    assert(eq(svrf_field(svrf_field(prop,"parameter"),"name"),"W"));
    assert(svrf_count(svrf_field(prop,"constraints"))==2);
    assert(eq(svrf_field(svrf_at(args,2),"kind"),"SHORT"));
    svrf_free(r);
}

static void lvs_reduction(void) {
    const char src[]="LVS REDUCE M(core) SERIES S D YES [ TOLERANCE W 0 EFFECTIVE W W = SUM(W) ]\n"
        "LVS REDUCE R SERIES POS P NO";
    svrf_validation_options opts={0};
    svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.reduce.duplicate_pin"));
    assert(issue->span.begin.byte==(size_t)(strstr(src,"P NO")-src));
    const svrf_value *directive=statement(r,0),*block=svrf_field(directive,"property_block");
    const svrf_value *test=svrf_at(svrf_field(svrf_at(svrf_field(block,"controls"),0),"arguments"),0);
    assert(eq(svrf_field(svrf_field(test,"property_name"),"name"),"W"));
    assert(svrf_value_span(test).begin.byte==(size_t)(strstr(src,"W 0")-src));
    assert(svrf_count(svrf_field(block,"body"))==1);
    assert(eq(svrf_at(svrf_field(directive,"arguments"),3),"[ TOLERANCE W 0 EFFECTIVE W W = SUM(W) ]"));
    svrf_free(r);
}

static void text_controls(void) {
    const char src[]="LAYER Labels 1 2\nDRC MAP TEXT LAYER Labels IGNORE 7 8\n"
        "PORT LAYER MERGED POLYGON 3\nVARIABLE Levels 2\nPORT DEPTH (Levels-3)";
    svrf_validation_options opts={0};
    svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.text_depth.range"));
    assert(issue->span.begin.byte==(size_t)(strstr(src,"(Levels-3)")-src));
    const svrf_value *args=svrf_field(statement(r,1),"arguments"),*ignored=svrf_at(args,1);
    assert(svrf_count(args)==2 && eq(svrf_field(ignored,"kind"),"IGNORE"));
    assert(svrf_count(svrf_field(ignored,"arguments"))==2);
    assert(svrf_value_span(ignored).begin.byte==(size_t)(strstr(src,"IGNORE")-src));
    svrf_free(r);

    /* Probing original layers with no definitions must not retain scratch memory. */
    char rows[8192]; size_t used=0;
    for (int i=0;i<200;i++) {
        int n=snprintf(rows+used,sizeof(rows)-used,"TEXT LAYER Missing%d\n",i);
        assert(n>0 && (size_t)n<sizeof(rows)-used);
        used+=(size_t)n;
    }
    assert(svrf_validate(rows,used,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==200);
    for (size_t i=0;i<200;i++)
        assert(!strcmp(svrf_diagnostic_at(r,i)->code,"semantic.reference.undefined"));
    svrf_free(r);
}

static void net_property_windows(void) {
    const char deck[]="LAYER Wire 1\nLAYER Via 2\nLAYOUT WINDOW LAYER Wire 2\nLAYOUT WINDEL LAYER \"Via\"\n"
        "Index=DFM PROPERTY NET Wire Via [MiX=\n#IFDEF Mode\nCOUNT(Wire)\n#ELSE\nCOUNT(Via)\n#ENDIF\n] > 1 ABSOLUTE .25\n"
        "Result=DFM PROPERTY Wire Index NODAL [q=NIPROPERTY(Index,MiX,1)]";
    svrf_validation_options options={0}; svrf_result *r; options.parser.strict=1;
    assert(svrf_validate(deck,sizeof(deck)-1,&options,&r)==SVRF_OK && svrf_valid(r));
    const svrf_value *w=statement(r,2),*z=statement(r,3),*op=svrf_field(statement(r,4),"expression");
    assert(eq(svrf_at(svrf_field(w,"keywords"),1),"WINDOW") && eq(svrf_at(svrf_field(z,"keywords"),1),"WINDEL"));
    assert(!strcmp(svrf_node_kind(svrf_at(svrf_field(w,"arguments"),1)),"NumberLiteral"));
    assert(!strcmp(svrf_node_kind(svrf_at(svrf_field(z,"arguments"),0)),"StringLiteral"));
    const svrf_value *f=svrf_at(svrf_field(op,"modifiers"),0),*c=svrf_field(f,"expression");
    assert(eq(svrf_field(op,"op"),"DFM PROPERTY NET") && svrf_count(svrf_field(op,"operands"))==2);
    assert(eq(svrf_field(svrf_field(f,"name"),"value"),"MiX") && svrf_boolean(svrf_field(f,"absolute")));
    assert(!strcmp(svrf_node_kind(c),"DfmFormulaChoice") && eq(svrf_field(c,"name"),"MODE"));
    assert(svrf_count(svrf_field(c,"then_body"))==1 && svrf_count(svrf_field(c,"else_body"))==1);
    assert(svrf_value_span(c).begin.byte==(size_t)(strstr(deck,"#IFDEF")-deck));
    svrf_free(r);
}

static void fill_and_singleton(void) {
    const char src[]="LAYER Wire 1\nF=RECTANGLES 2 3 1 OFFSET 0 4 INSIDE OF LAYER Wire MAINTAIN SPACING\n"
        "V=DFM PROPERTY SINGLETON F INSIDE OF (-1) 0 3 4 DBU [Pr=COUNT(F)]\n"
        "R { DFM PROPERTY Wire V OVERLAP [bad=AREA(V)] }";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.property.virtual_geometry") && issue->origin.source.size==1);
    const svrf_value *fill=svrf_field(statement(r,1),"expression"),*mods=svrf_field(fill,"modifiers");
    assert(svrf_count(svrf_field(fill,"operands"))==3 && svrf_count(mods)==3);
    assert(eq(svrf_field(svrf_at(mods,0),"kind"),"OFFSET") && svrf_count(svrf_field(svrf_at(mods,0),"arguments"))==2);
    assert(eq(svrf_field(svrf_at(mods,1),"kind"),"INSIDE OF LAYER") && eq(svrf_field(svrf_at(mods,2),"kind"),"MAINTAIN SPACING"));
    mods=svrf_field(svrf_field(statement(r,2),"expression"),"modifiers");
    const svrf_value *win=svrf_at(mods,0),*def=svrf_at(mods,2);
    assert(svrf_count(svrf_field(win,"arguments"))==4 && svrf_value_span(win).begin.byte==(size_t)(strstr(src,"INSIDE OF (")-src));
    assert(eq(svrf_field(svrf_field(def,"name"),"value"),"Pr"));
    svrf_free(r);
}
static void scale_fields(void) {
    const char src[]="PRECISION 1000\nLAYER W 1\nE=ANGLE W == 0\nVARIABLE Factor .01\n"
        "O=EXPAND TEXT ? W BY\n3*Factor CASE SENSITIVE\n"
        "M=MAGNIFY W BY .0005\nD=DEANGLE W .0005 SKEW ORTHOGONAL ONLY\n"
        "X=DFM EXPAND EDGE E OUTSIDE BY \"SideName\" OFFSET -1 UNMERGED\n";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.deangle.precision") &&
           issue->origin.source.size==5 && !memcmp(issue->origin.source.data,".0005",5));
    const svrf_value *text=svrf_field(statement(r,4),"expression"),*args=svrf_field(text,"operands"),
        *by=svrf_at(svrf_field(text,"modifiers"),0),*product=svrf_at(by,1),
        *mods=svrf_field(svrf_field(statement(r,7),"expression"),"modifiers"),
        *prop=svrf_at(svrf_field(svrf_at(mods,0),"arguments"),0);
    assert(svrf_count(args)==2 && eq(svrf_field(svrf_at(args,0),"value"),"?") && eq(svrf_field(svrf_at(args,1),"name"),"W"));
    assert(eq(svrf_at(by,0),"BY") && eq(svrf_field(product,"op"),"*") && eq(svrf_field(svrf_field(product,"right"),"name"),"FACTOR"));
    assert(svrf_value_span(product).begin.byte==(size_t)(strstr(src,"3*Factor")-src));
    assert(svrf_count(mods)==3 && eq(svrf_field(svrf_at(mods,2),"kind"),"UNMERGED"));
    assert(!strcmp(svrf_node_kind(prop),"DfmPropertyLabel") && eq(svrf_field(prop,"name"),"SideName"));
    assert(svrf_value_span(prop).begin.byte==(size_t)(strstr(src,"\"SideName\"")-src));
    svrf_free(r);
}
static void wrap_and_read(void) {
    const char src[]="Out = DFM WRAP A 2 2D L WIDTH 1 RECTLENGTH MAX ANCHORSPACE 1 STEP 2 BLOCK 0 block\n"
                     "Data = DFM READ 9\nPROPERTY VSTRING 7 \"Case ID\"\nPROPERTY NUMBER BareName";
    svrf_result *r; svrf_options strict={1,0};
    assert(svrf_parse(src,sizeof(src)-1,&strict,&r)==SVRF_OK);
    const svrf_value *wrap=svrf_field(statement(r,0),"expression"),*mods=svrf_field(wrap,"modifiers");
    assert(eq(svrf_field(wrap,"op"),"DFM WRAP") && svrf_count(svrf_field(wrap,"operands"))==2 && svrf_count(mods)==6);
    const svrf_value *axis=svrf_at(svrf_field(svrf_at(mods,0),"arguments"),0),*block=svrf_at(mods,5);
    assert(eq(svrf_field(axis,"kind"),"LONG") && svrf_value_span(axis).end.byte-svrf_value_span(axis).begin.byte==1);
    assert(eq(svrf_field(svrf_at(svrf_field(block,"arguments"),1),"name"),"BLOCK"));
    const svrf_value *read=svrf_field(statement(r,1),"expression"),*props=svrf_field(read,"modifiers");
    const svrf_value *p=svrf_field(svrf_at(props,0),"arguments"),*q=svrf_field(svrf_at(props,1),"arguments");
    assert(eq(svrf_field(read,"op"),"DFM READ") && svrf_count(props)==2 && svrf_count(p)==3 && svrf_count(q)==2);
    assert(eq(svrf_field(svrf_at(p,0),"kind"),"VSTRING") && eq(svrf_field(svrf_at(p,1),"value"),"7"));
    assert(eq(svrf_field(svrf_at(p,2),"value"),"Case ID") && eq(svrf_field(svrf_at(q,1),"value"),"BareName"));
    svrf_free(r);
}

static void directional_sizing(void) {
    const char src[]="LAYER Wire 3\r\nX=(Grow Wire tOp BY 2)\r\nSHRINK lEft BY 1\r\n"
                     "Y=GROW Wire rIGHT BY -1 seQuential\r\nZ=SHRINK Wire TOP BY -2";
    svrf_validation_options opts={0};
    svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *outer=svrf_field(statement(r,1),"expression");
    const svrf_value *inner=svrf_at(svrf_field(outer,"operands"),0);
    const svrf_value *free_order=svrf_field(statement(r,2),"expression");
    assert(eq(svrf_field(outer,"op"),"SHRINK") && eq(svrf_field(inner,"op"),"GROW"));
    const svrf_value *sites[]={svrf_at(svrf_field(inner,"modifiers"),0),svrf_at(svrf_field(outer,"modifiers"),0),
                               svrf_at(svrf_field(free_order,"modifiers"),2)};
    const char *spelling[]={"tOp","lEft","seQuential"};
    for (size_t i=0;i<3;i++) {
        svrf_string s=svrf_source(r,svrf_value_span(sites[i]));
        assert(s.size==strlen(spelling[i]) && !memcmp(s.data,spelling[i],s.size));
    }
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.directional_size.distance") &&
           d->origin.source.size==2 && !memcmp(d->origin.source.data,"-2",2));
    svrf_free(r);
}

static void extent_fields(void) {
    const char src[]="LAYER Wire 3\r\nVARIABLE Step .1\r\nX=sQuaRes Wire EXTENTS\r\n"
                     "Y=EXTENTS Wire cEnTeRs (Step+1)\r\nZ=Wire INSIDE OF\r\nLAYER Missing EXTENTS";
    const char *modes[]={"SQUARES","CENTERS","INSIDE OF LAYER"};
    const char *raw[]={"sQuaRes","cEnTeRs (Step+1)","INSIDE OF\r\nLAYER Missing"};
    svrf_validation_options opts={0}; svrf_result *r=NULL;
    opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    for (size_t i=0;i<3;i++) {
        const svrf_value *op=svrf_field(statement(r,i+2),"expression"),*ms=svrf_field(op,"modifiers");
        const svrf_value *f=svrf_at(ms,0),*args=svrf_field(f,"arguments");
        assert(eq(svrf_field(op,"op"),"EXTENTS") && svrf_count(svrf_field(op,"operands"))==1);
        assert(svrf_count(ms)==1 && eq(svrf_field(f,"kind"),modes[i]) && svrf_count(args)==(size_t)(i!=0));
        svrf_string s=svrf_source(r,svrf_value_span(f));
        assert(s.size==strlen(raw[i]) && !memcmp(s.data,raw[i],s.size));
        if (i) {
            const char *expected=i==1 ? "(Step+1)" : "Missing";
            s=svrf_source(r,svrf_value_span(svrf_at(args,0)));
            assert(s.size==strlen(expected) && !memcmp(s.data,expected,s.size));
        }
    }
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.reference.undefined") && d->origin.source.size==7 &&
           !memcmp(d->origin.source.data,"Missing",7));
    svrf_free(r);
    {
        const char merged[]="LAYER Wire 3\nBox=EXTENTS Wire SQUARES\nM=DFM PROPERTY MERGE Box";
        assert(svrf_validate(merged,sizeof(merged)-1,&opts,&r)==SVRF_OK);
        assert(svrf_diagnostic_count(r)==1);
        d=svrf_diagnostic_at(r,0);
        assert(!strcmp(d->code,"semantic.property.unmerged") && d->origin.source.size==3 &&
               !memcmp(d->origin.source.data,"Box",3));
        svrf_free(r);
    }
}

static void width_fields(void) {
    const char src[]="LAYER Wire 2\r\nVARIABLE Lo 3\r\nX=Wire nOt WiTh\r\nWiDtH <= 5 > Lo\r\n"
                     "Ed=ANGLE Wire == 0\r\nY=WITH WIDTH Ed < 3";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *op=svrf_field(statement(r,2),"expression"),*cs=svrf_field(op,"constraints");
    assert(eq(svrf_field(op,"op"),"NOT WITH WIDTH") && svrf_count(svrf_field(op,"operands"))==1);
    assert(svrf_count(cs)==2 && !svrf_count(svrf_field(op,"modifiers")));
    const char *raw[]={"Wire nOt WiTh\r\nWiDtH <= 5 > Lo","Wire","<= 5","> Lo","Lo"};
    const svrf_value *fields[]={op,svrf_at(svrf_field(op,"operands"),0),svrf_at(cs,0),svrf_at(cs,1),
                                svrf_field(svrf_at(cs,1),"value")};
    for (size_t i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
        svrf_string s=svrf_source(r,svrf_value_span(fields[i]));
        assert(s.size==strlen(raw[i]) && !memcmp(s.data,raw[i],s.size));
    }
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.width.layer_kind") && d->origin.source.size==2 &&
           !memcmp(d->origin.source.data,"Ed",2));
    svrf_free(r);
}

static void neighbor_fields(void) {
    const char src[]="LAYER Wire 2\r\nLAYER Mask 3\r\nVARIABLE Dim 1\r\n"
                     "X=Wire wItH NeIgHbOr Mask >= 2 sPaCe <= Dim CeNtErS TiE OCTAGONAL\r\nONLY\r\n"
                     "Y=NOT WITH NEIGHBOR X == 0 SPACE < 4";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *op=svrf_field(statement(r,3),"expression"),*ms=svrf_field(op,"modifiers");
    const svrf_value *space=svrf_at(ms,0),*centers=svrf_at(ms,1),*args=svrf_field(centers,"arguments");
    assert(eq(svrf_field(op,"op"),"WITH NEIGHBOR") && eq(svrf_field(space,"kind"),"SPACE"));
    assert(eq(svrf_field(centers,"kind"),"CENTERS") && eq(svrf_field(svrf_at(args,0),"kind"),"TIE"));
    const char *raw[]={"Mask",">= 2","sPaCe <= Dim","<= Dim","TiE","OCTAGONAL\r\nONLY"};
    const svrf_value *fields[]={svrf_at(svrf_field(op,"operands"),1),svrf_at(svrf_field(op,"constraints"),0),
                                space,svrf_at(svrf_field(space,"arguments"),0),svrf_at(args,0),svrf_at(args,1)};
    for (size_t i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
        svrf_string s=svrf_source(r,svrf_value_span(fields[i]));
        assert(s.size==strlen(raw[i]) && !memcmp(s.data,raw[i],s.size));
    }
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.neighbor.layer_kind") && d->origin.source.size==1 && d->origin.source.data[0]=='X');
    svrf_free(r);
}

static void polygon_fields(void) {
    const char src[]="LAYER Wire 2\r\nVARIABLE Lo 1\r\nX=nOt ArEa Wire < 4 >= Lo\r\n"
                     "Y=Wire HoLeS SiNgUlAr\r\nAlSo PrEcIsE\r\nZ=NOT DONUT Wire == .5";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *op=svrf_field(statement(r,2),"expression"),*cs=svrf_field(op,"constraints");
    const svrf_value *holes=svrf_field(statement(r,3),"expression"),*ms=svrf_field(holes,"modifiers");
    const svrf_value *flag=svrf_at(ms,0),*args=svrf_field(flag,"arguments"),*child=svrf_at(args,0);
    assert(eq(svrf_field(op,"op"),"NOT AREA") && svrf_count(cs)==2 && svrf_count(svrf_field(op,"operands"))==1);
    assert(eq(svrf_field(holes,"op"),"HOLES") && svrf_count(ms)==1 && !svrf_count(svrf_field(holes,"constraints")));
    assert(eq(svrf_field(flag,"kind"),"SINGULAR ALSO") && svrf_count(args)==1 && eq(svrf_field(child,"kind"),"PRECISE"));
    const char *raw[]={"nOt ArEa Wire < 4 >= Lo","Wire","< 4",">= Lo","Lo","SiNgUlAr\r\nAlSo PrEcIsE","PrEcIsE"};
    const svrf_value *fields[]={op,svrf_at(svrf_field(op,"operands"),0),svrf_at(cs,0),svrf_at(cs,1),
                                svrf_field(svrf_at(cs,1),"value"),flag,child};
    for (size_t i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
        svrf_string s=svrf_source(r,svrf_value_span(fields[i]));
        assert(s.size==strlen(raw[i]) && !memcmp(s.data,raw[i],s.size));
    }
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.polygon_selection.count") && d->origin.source.size==5 &&
           !memcmp(d->origin.source.data,"== .5",5));
    svrf_free(r);
}

static void vertex_and_perimeter(void) {
    const char src[]="LAYER Wire 2\r\nVARIABLE Limit 6\r\n"
                     "V=vErTeX <= Limit\r\nWire\r\nP=pErIm (COPY Wire) > .125\r\nBad=VERTEX V == .5";
    svrf_validation_options opts={0}; svrf_result *r=NULL; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *v=svrf_field(statement(r,2),"expression"),*p=svrf_field(statement(r,3),"expression");
    const svrf_value *vc=svrf_at(svrf_field(v,"constraints"),0),*pc=svrf_at(svrf_field(p,"constraints"),0);
    assert(eq(svrf_field(v,"op"),"VERTEX") && eq(svrf_field(p,"op"),"PERIMETER"));
    assert(svrf_count(svrf_field(v,"operands"))==1 && svrf_count(svrf_field(p,"operands"))==1);
    assert(svrf_count(svrf_field(v,"constraints"))==1 && svrf_count(svrf_field(p,"constraints"))==1);
    const char *raw[]={"vErTeX <= Limit\r\nWire","Wire","<= Limit","Limit","pErIm (COPY Wire) > .125","(COPY Wire)","> .125"};
    const svrf_value *fields[]={v,svrf_at(svrf_field(v,"operands"),0),vc,svrf_field(vc,"value"),
                                p,svrf_at(svrf_field(p,"operands"),0),pc};
    for (size_t i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
        svrf_string text=svrf_source(r,svrf_value_span(fields[i]));
        assert(text.size==strlen(raw[i]) && !memcmp(text.data,raw[i],text.size));
    }
    assert(svrf_diagnostic_count(r)==1);
    const svrf_diagnostic *d=svrf_diagnostic_at(r,0);
    assert(!strcmp(d->code,"semantic.polygon_selection.count") && d->origin.source.size==5 &&
           !memcmp(d->origin.source.data,"== .5",5));
    svrf_free(r);
}

static void length_fields(void) {
    const char src[]="LAYER Wire 1\r\nP=COPY Wire\r\nE=ANGLE Wire == 0\r\n"
        "Good=E pAtH LeNgTh <= .5 AnGuLaR\r\nToLeRaNcE > 1 <= 17\r\n"
        "Invert=NOT PATH LENGTH P < 3\r\nBad=PATH LENGTH P < 4\r\n"
        "Short=Wire NOT LENGTH < .25\r\nLong=LENGTH 1 >= 2\r\n"
        "DRC TOLERANCE LENGTH (180 + 1)\r\nDRC TOLERANCE WITH EDGE 181\r\n";
    svrf_result *r=NULL; svrf_validation_options opts={0}; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    const svrf_value *op=svrf_field(statement(r,3),"expression"), *ms=svrf_field(op,"modifiers");
    const svrf_value *f=svrf_at(ms,0), *angles=svrf_field(f,"arguments");
    const svrf_value *fields[]={svrf_at(svrf_field(op,"operands"),0),svrf_at(svrf_field(op,"constraints"),0),f,svrf_at(angles,0),svrf_at(angles,1)};
    const char *raw[]={"E","<= .5","AnGuLaR\r\nToLeRaNcE > 1 <= 17","> 1","<= 17"};
    assert(eq(svrf_field(op,"op"),"PATH LENGTH") && eq(svrf_field(f,"kind"),"ANGULAR TOLERANCE"));
    assert(svrf_count(ms)==1 && svrf_count(angles)==2 && svrf_count(svrf_field(op,"operands"))==1 && svrf_count(svrf_field(op,"constraints"))==1);
    assert(eq(svrf_field(svrf_field(statement(r,4),"expression"),"op"),"NOT PATH LENGTH"));
    for (size_t i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
        svrf_string text=svrf_source(r,svrf_value_span(fields[i]));
        assert(text.size==strlen(raw[i]) && !memcmp(text.data,raw[i],text.size));
    }
    const svrf_value *neg=svrf_field(statement(r,6),"expression"),*pos=svrf_field(statement(r,7),"expression");
    assert(eq(svrf_field(neg,"op"),"NOT LENGTH") && eq(svrf_field(pos,"op"),"LENGTH"));
    const svrf_value *c=svrf_at(svrf_field(neg,"constraints"),0);
    svrf_string bound=svrf_source(r,svrf_value_span(c));
    assert(bound.size==5 && !memcmp(bound.data,"< .25",5));
    const svrf_value *angle=svrf_at(svrf_field(statement(r,8),"arguments"),0);
    assert(svrf_count(svrf_field(statement(r,8),"keywords"))==3 && !strcmp(svrf_node_kind(angle),"BinaryOp"));
    assert(svrf_diagnostic_count(r)==2);
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.path_length.layer_kind") && issue->origin.source.size==1 && issue->origin.source.data[0]=='P');
    issue=svrf_diagnostic_at(r,1);
    assert(!strcmp(issue->code,"semantic.drc_tolerance.angle") && issue->origin.source.size==9 &&
           !memcmp(issue->origin.source.data,"(180 + 1)",9));
    svrf_free(r);
}

static void numeric_fields(void) {
    const char src[]="VARIABLE Base 179\r\nVARIABLE Limit MAX(Base,181)\r\n"
        "DRC TOLERANCE LENGTH Limit\r\nDRC TOLERANCE WITH EDGE (~(-2) - !0)\r\n"
        "DRC TOLERANCE WITH EDGE (!(-2) - ~0)\r\nDRC TOLERANCE LENGTH (2 * 3 ^ 2)\r\n"
        "DRC TOLERANCE LENGTH ABS(1,2)\r\nDRC TOLERANCE LENGTH (2 + BadCall(1))\r\n"
        "VARIABLE Text \"Base\"\r\nDRC TOLERANCE LENGTH Text\r\n"
        "DMACRO Mac Base {\r\nVARIABLE Local Base\r\nDRC TOLERANCE LENGTH Local\r\n}\r\n"
        "VARIABLE Unused MIN(1)";
    const char *codes[]={"semantic.drc_tolerance.angle","semantic.drc_tolerance.distance",
                         "semantic.numeric.arity","semantic.numeric.function","semantic.numeric.arity"};
    const char *sites[]={"Limit","(!(-2) - ~0)","ABS(1,2)","BadCall(1)","MIN(1)"};
    svrf_result *r=NULL; svrf_validation_options opts={0}; opts.parser.strict=1;
    assert(svrf_validate(src,sizeof(src)-1,&opts,&r)==SVRF_OK);
    assert(svrf_diagnostic_count(r)==sizeof(codes)/sizeof(*codes));
    for (size_t i=0;i<sizeof(codes)/sizeof(*codes);i++) {
        const svrf_diagnostic *d=svrf_diagnostic_at(r,i);
        assert(!strcmp(d->code,codes[i]) && d->origin.source.size==strlen(sites[i]) &&
               !memcmp(d->origin.source.data,sites[i],strlen(sites[i])));
    }
    svrf_free(r);
    const char bad[]="DRC TOLERANCE LENGTH MIN(1 2)\r\nKeep { COPY W }";
    assert(svrf_parse(bad,sizeof(bad)-1,NULL,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    assert(eq(svrf_field(statement(r,1),"name"),"KEEP"));
    const svrf_diagnostic *issue=svrf_diagnostic_at(r,0);
    assert(issue->origin.source.size==1 && issue->origin.source.data[0]=='2');
    svrf_free(r);
    const char tiny[]="LAYER W 1\nA=LENGTH W < 1e-999\nB=LENGTH W < (1e-300 * 1e-300)\n"
        "C=LENGTH W < (1e-100 ^ 10)\nD=LENGTH W < EXP(-10000)\nE=LENGTH W < (1e-300 / 1e300)\nF=LENGTH W < 0e-999";
    assert(svrf_validate(tiny,sizeof(tiny)-1,&opts,&r)==SVRF_OK && svrf_diagnostic_count(r)==1);
    issue=svrf_diagnostic_at(r,0);
    assert(!strcmp(issue->code,"semantic.edge_length.length") && issue->origin.source.size==8 &&
           !memcmp(issue->origin.source.data,"< 0e-999",8));
    svrf_free(r);
}

int main(void) {
    svrf_result *r=NULL;
    svrf_options strict={1,0};
    char buf[]="// \xe2\x98\x83\r\ncheck.2.1:0.2V__1.250V {\r@ test ^Ref\rINT A < .2\r}\n";
    const svrf_value *rule,*op,*cs;
    svrf_span s;
    svrf_string source;
    const char *wrappers="#DECRYPT\r\n\r\nlayer a 1\r\n\r\n  #ENDCRYPT\r#ENCRYPT\n|!%%/\n#ENDCRYPT";
    assert(svrf_parse(buf,strlen(buf),&strict,&r)==SVRF_OK);
    memset(buf,0,sizeof(buf));
    assert(svrf_diagnostic_count(r)==0);
    rule=statement(r,0); assert(!strcmp(svrf_node_kind(rule),"RuleCheckBlock"));
    assert(eq(svrf_field(rule,"name"),"CHECK.2.1:0.2V__1.250V"));
    s=svrf_node_span(rule); assert(s.begin.byte==8 && s.begin.offset==6 && s.begin.line==2 && s.begin.column==1);
    source=svrf_source(r,s); assert(source.size>20 && source.data[0]=='c' && source.data[source.size-1]=='}');
    assert(eq(svrf_field(svrf_at(svrf_at(svrf_field(rule,"comments"),0),1),"name"),"Ref"));
    op=svrf_at(svrf_field(rule,"body"),0); assert(eq(svrf_field(op,"op"),"INT"));
    cs=svrf_at(svrf_field(op,"constraints"),0); assert(eq(svrf_field(svrf_field(cs,"value"),"value"),".2"));
    svrf_free(r);
    assert(svrf_parse(wrappers,strlen(wrappers),NULL,&r)==SVRF_OK);
    assert(eq(svrf_field(statement(r,0),"content"),"\r\nlayer a 1\r\n"));
    assert(eq(svrf_field(statement(r,0),"parse_status"),"plaintext"));
    assert(svrf_node_span(svrf_at(svrf_field(statement(r,0),"body"),0)).begin.line==3);
    assert(eq(svrf_field(statement(r,1),"parse_status"),"opaque")); svrf_free(r);
    assert(svrf_parse("|",1,NULL,&r)==SVRF_LEX_ERROR); assert(svrf_diagnostic_count(r)==1); svrf_free(r);
    assert(svrf_parse("x = (2",6,&strict,&r)==SVRF_PARSE_ERROR); svrf_free(r);
    assert(svrf_parse("x = (2",6,NULL,&r)==SVRF_OK); assert(svrf_diagnostic_count(r)==1); svrf_free(r);
    assert(svrf_parse(NULL,0,NULL,&r)==SVRF_OK); assert(svrf_count(svrf_field(svrf_root(r),"statements"))==0); svrf_free(r);
    assert(svrf_parse(NULL,1,NULL,&r)==SVRF_BAD_ARGUMENT && r==NULL); svrf_free(NULL);
    { const char link[]="SCONNECT A B LINK \"vdd\" ABUT ALSO";
      assert(svrf_parse(link,sizeof(link)-1,NULL,&r)==SVRF_OK);
      assert(eq(svrf_field(statement(r,0),"link_name"),"vdd"));
      assert(svrf_boolean(svrf_field(statement(r,0),"abut_also"))); svrf_free(r); }
    { const char grouped[]="LVS REDUCE PARALLEL MOS YES [TOLERANCE STRING  \"?MiX[2]?\"\n EFFECTIVE W W=SUM(W)]";
      assert(svrf_parse(grouped,sizeof(grouped)-1,&strict,&r)==SVRF_OK);
      assert(eq(svrf_at(svrf_field(statement(r,0),"arguments"),1),strchr(grouped,'['))); svrf_free(r); }
    { const char bad[]="LVS FILTER [PERP  \"?MiX[2]?\"\n PERP]";
      assert(svrf_parse(bad,sizeof(bad)-1,&strict,&r)==SVRF_PARSE_ERROR); svrf_free(r); }
    { const char control[]="PEX XACT CONTROL [\nEXTRACT_CONTROL { NET: \"?MiX[2]?\" MODEL: R }\n]";
      assert(svrf_parse(control,sizeof(control)-1,&strict,&r)==SVRF_OK);
      const svrf_value *body=svrf_at(svrf_field(statement(r,0),"arguments"),0);
      assert(eq(svrf_field(body,"text"),strchr(control,'[')));
      assert(svrf_node_span(body).begin.byte==(size_t)(strchr(control,'[')-control)); svrf_free(r); }
    { const char script[]="#!tvf\r\ntvf::VERBATIM {PEX XACT CONTROL [}; # wrapper\r\n"
          "tvf::VERBATIM {}; tvf::VERBATIM {NETLIST_CONTROL { MODEL: RC NET: \"M[2]\" MODEL: Cg }]}";
      const char logical[]="[\n\nNETLIST_CONTROL { MODEL: RC NET: \"M[2]\" MODEL: Cg }]";
      const char *opening=strchr(script,'['),*closing=strrchr(script,']');
      assert(svrf_parse(script,sizeof(script)-1,&strict,&r)==SVRF_OK);
      const svrf_value *directive=svrf_at(svrf_field(statement(r,0),"body"),0);
      const svrf_value *body=svrf_at(svrf_field(directive,"arguments"),0);
      svrf_string physical=svrf_source(r,svrf_node_span(body));
      assert(eq(svrf_field(body,"text"),logical));
      assert(physical.size==(size_t)(closing+1-opening) && !memcmp(physical.data,opening,physical.size));
      svrf_free(r); }
    includes();
    tvf_include_boundaries();
    directional_sizing();
    extent_fields();
    width_fields();
    neighbor_fields();
    polygon_fields();
    length_fields();
    numeric_fields();
    result_controls();
    erc_outputs();
    original_layers_and_warning_limits();
    layout_inputs();
    path_multiples();
    dual_layout();
    top_cell_names();
    source_database_paths();
    map_and_pin_report_fields();
    vertex_and_perimeter();
    wrap_and_read();
    measure_and_size_fields();
    transform_fields();
    scale_fields();
    layout_extent_fields();
    cell_window_fields();
    stamp_and_edge_direction();
    fill_and_singleton();
    text_controls();
    lvs_reduction();
    lvs_devices();
    device_layer_annotations();
    net_property_windows();
    drawn_checks();
    copy_conversions();
    layout_list_fields();
    { const char src[]="Out = PUSH Medium (A OR B) LOCATE \"Medium\" NoHcells\nTail = A";
      assert(svrf_parse(src,sizeof(src)-1,&strict,&r)==SVRF_OK);
      const svrf_value *push=svrf_field(statement(r,0),"expression"),*mods=svrf_field(push,"modifiers");
      const svrf_value *loc=svrf_at(mods,1),*target=svrf_at(svrf_field(loc,"arguments"),0);
      assert(eq(svrf_field(push,"op"),"PUSH") && svrf_count(mods)==3);
      assert(eq(svrf_at(mods,0),"MEDIUM") && eq(svrf_at(mods,2),"NOHCELLS"));
      assert(eq(svrf_field(loc,"kind"),"LOCATE") && !strcmp(svrf_node_kind(target),"StringLiteral"));
      assert(eq(svrf_field(target,"value"),"Medium"));
      const char *sites[]={"Medium (","LOCATE \"Medium\"","NoHcells"};
      size_t sizes[]={6,strlen(sites[1]),8};
      for (size_t i=0;i<3;i++) {
          svrf_span span=svrf_value_span(svrf_at(mods,i));
          assert(span.begin.byte==(size_t)(strstr(src,sites[i])-src) && span.end.byte-span.begin.byte==sizes[i]);
      }
      svrf_free(r); }
    { const char pitch[]="T = DFM\nPITCH Wire\nMask\nMINWIDTH 1.25 MINSPACE 2\nVERTICAL";
      assert(svrf_parse(pitch,sizeof(pitch)-1,&strict,&r)==SVRF_OK);
      const svrf_value *measurement=svrf_field(statement(r,0),"expression"),*inputs=svrf_field(measurement,"operands");
      const svrf_value *options=svrf_field(measurement,"modifiers"),*width=svrf_at(options,0);
      assert(eq(svrf_field(measurement,"op"),"DFM PITCH") && svrf_count(inputs)==2 && svrf_count(options)==3);
      assert(eq(svrf_field(svrf_at(inputs,1),"name"),"MASK") && eq(svrf_field(width,"kind"),"MINWIDTH"));
      assert(eq(svrf_field(svrf_at(svrf_field(width,"arguments"),0),"value"),"1.25"));
      assert(eq(svrf_field(svrf_at(options,2),"kind"),"VERTICAL"));
      svrf_span ws=svrf_node_span(width);
      assert(ws.begin.byte==(size_t)(strstr(pitch,"MINWIDTH")-pitch) && ws.end.byte-ws.begin.byte==strlen("MINWIDTH 1.25"));
      svrf_free(r); }
    protected_context();
    source_ranges();
    soft_networks();
    priority_aliases();
    copy_identity();
    density_tests();
    voltage_tests();
    thickness_tests();
    geometry_measure_tests();
    rectangle_enclosure_tests();
    space_fill_tests();
    alignment_tests();
    shift_tests();
    edge_output_tests();
    sizing_tests();
    measurement_table_tests();
    cell_filters();
    named_directives();
    virtual_connections();
    incremental_modes();
    label_orders();
    original_sets();
    layer_derivations();
    guarded_symbols();
    configuration_runs();
    policy_tests();
    { const char mixed[]="R {\nTMP = EXTENT\nM NOT INTERACT OTHER\n}\n"
          "A = SIZE M BY GRID*2\nLAYER UP 1\nLAYER MAP 3 DATATYPE 0 2\nSOURCE SYSTEM SPICE\nPRECISION 1000\n"
          "B = DFM COPY\n  (EXT M < LIM)\n  (INT M < LIM)\n  OTHER\nLAYER LAST 4";
      const svrf_value *stmts,*copy;
      assert(svrf_parse(mixed,sizeof(mixed)-1,&strict,&r)==SVRF_OK);
      stmts=svrf_field(svrf_root(r),"statements"); assert(svrf_count(stmts)==8);
      assert(svrf_count(svrf_field(statement(r,0),"body"))==2);
      assert(!strcmp(svrf_node_kind(statement(r,2)),"LayerDef") && !strcmp(svrf_node_kind(statement(r,3)),"LayerMap"));
      assert(svrf_count(svrf_field(statement(r,4),"keywords"))==3 && eq(svrf_at(svrf_field(statement(r,5),"keywords"),0),"PRECISION"));
      copy=svrf_field(statement(r,6),"expression");
      assert(eq(svrf_field(copy,"op"),"DFM COPY") && svrf_count(svrf_field(copy,"operands"))==3); svrf_free(r); }
    { const char dev[]="DEVICE PART SEED PIN(G) <AUX>\n  [PROPERTY VAL\n VAL = 1\n]\n";
      assert(svrf_parse(dev,sizeof(dev)-1,&strict,&r)==SVRF_OK && svrf_diagnostic_count(r)==0);
      assert(svrf_count(svrf_field(svrf_root(r),"statements"))==1);
      const svrf_value *device=statement(r,0),*program=svrf_field(device,"property_specification");
      assert(!strcmp(svrf_node_kind(device),"Device") && program && !strcmp(svrf_node_kind(program),"PropertyBlock"));
      assert(eq(svrf_at(svrf_field(device,"aux_layers"),0),"AUX"));
      assert(eq(svrf_at(svrf_field(program,"properties"),0),"VAL"));
      assert(svrf_count(svrf_field(program,"body"))==1);
      assert(svrf_node_span(program).begin.byte==(size_t)(strchr(dev,'[')-dev));
      assert(svrf_node_span(program).end.byte==(size_t)(strchr(dev,']')-dev)+1);
      svrf_free(r); }
    { const char ruletext[]="R {\n A = EXT M < 1 ABUT == 1 REGION EXTENTS\n"
          " B = DFM PROPERTY BASE\n [ VAL = AREA(BASE) ]\n M NOT INSIDE EDGE N\n"
          " C = DFM PROPERTY BASE\n [ AREA_VAL = AREA(BASE) ] > 0\n (M AND AUX) NOT INSIDE EDGE N\n}";
      const svrf_value *body,*mods;
      assert(svrf_parse(ruletext,sizeof(ruletext)-1,&strict,&r)==SVRF_OK);
      body=svrf_field(statement(r,0),"body"); assert(svrf_count(body)==5);
      mods=svrf_field(svrf_field(svrf_at(body,0),"expression"),"modifiers");
      assert(eq(svrf_at(mods,svrf_count(mods)-1),"REGION EXTENTS"));
      assert(eq(svrf_field(svrf_at(body,2),"op"),"NOT INSIDE EDGE"));
      assert(eq(svrf_field(svrf_at(body,4),"op"),"NOT INSIDE EDGE")); svrf_free(r); }
    { const char clauses[]="R {\nA = DFM DV M < 2\n  DVPARAMS BASE P 0 Q 1 SYNC > 0\n"
          "DENSITY M < 1 WINDOW 4 STEP 2\n RDB out.txt\n"
          "A NOT INSIDE M\n NOT RECTANGLE A ORTHOGONAL ONLY\n"
          "D = DFM COPY A M\n  D AND M\nDFM SPACE M < 1 BY INT\nDFM SPACE M < 2 BY INT\n}";
      const svrf_value *body;
      assert(svrf_parse(clauses,sizeof(clauses)-1,&strict,&r)==SVRF_OK);
      body=svrf_field(statement(r,0),"body");
      assert(svrf_count(body)==8);
      assert(eq(svrf_field(svrf_field(svrf_at(body,0),"expression"),"op"),"DFM DV"));
      assert(eq(svrf_field(svrf_at(body,1),"op"),"DENSITY") && eq(svrf_field(svrf_at(body,5),"op"),"AND"));
      svrf_free(r); }
    { const char choice[]="VARIABLE V COND ? NS:POS : NS::NEG\n"
          "X = DFM PROPERTY M [ P = (COUNT(M) == 1)\n ? FOO(1)\n : BAR(2) ] > 0";
      const svrf_value *v,*arms,*property_op;
      assert(svrf_parse(choice,sizeof(choice)-1,&strict,&r)==SVRF_OK && svrf_diagnostic_count(r)==0);
      v=svrf_at(svrf_field(statement(r,0),"values"),0); assert(eq(svrf_field(v,"op"),"?:"));
      arms=svrf_field(v,"right"); assert(eq(svrf_field(svrf_field(arms,"left"),"name"),"NS:POS"));
      assert(eq(svrf_field(svrf_field(arms,"right"),"name"),"NS::NEG"));
      property_op=svrf_field(statement(r,1),"expression"); v=svrf_at(svrf_field(property_op,"modifiers"),0);
      assert(!strcmp(svrf_node_kind(v),"DfmPropertyDefinition"));
      assert(eq(svrf_field(svrf_field(v,"name"),"value"),"P"));
      assert(eq(svrf_field(svrf_field(v,"expression"),"op"),"?:"));
      assert(eq(svrf_field(svrf_at(svrf_field(v,"constraints"),0),"op"),">")); svrf_free(r); }
    { const char choices[]="X = FLAG ? NS:NAME ? A : B : C\nY = FLAG ? A:B ? C:D\nZ = FLAG ? A ? B:C:D";
      const svrf_value *arms,*nested;
      assert(svrf_parse(choices,sizeof(choices)-1,&strict,&r)==SVRF_OK);
      arms=svrf_field(svrf_field(statement(r,0),"expression"),"right");
      nested=svrf_field(arms,"left"); assert(eq(svrf_field(svrf_field(nested,"left"),"name"),"NS:NAME"));
      assert(eq(svrf_field(svrf_field(arms,"right"),"name"),"C"));
      arms=svrf_field(svrf_field(statement(r,1),"expression"),"right");
      assert(eq(svrf_field(svrf_field(arms,"left"),"name"),"A") && eq(svrf_field(svrf_field(arms,"right"),"op"),"?:"));
      arms=svrf_field(svrf_field(statement(r,2),"expression"),"right");
      assert(eq(svrf_field(svrf_field(arms,"left"),"op"),"?:") && eq(svrf_field(svrf_field(arms,"right"),"name"),"D")); svrf_free(r); }
    { const char embedded[]="DMACRO ARGS X Y { COPY X }\nLAYER M 1\nLAYER N 2\n"
          "R {\n A = DFM DV OVERRIDE\n   CMACRO ARGS M N\n"
          " B = OR\n    (COPY M)\n    (COPY N)\n (M AND N) NOT INTERACT A\n}";
      const svrf_value *body,*override,*call,*combined;
      assert(svrf_validate(embedded,sizeof(embedded)-1,NULL,&r)==SVRF_OK && svrf_valid(r));
      body=svrf_field(statement(r,3),"body"); assert(svrf_count(body)==3);
      override=svrf_field(svrf_at(body,0),"expression"); assert(eq(svrf_field(override,"op"),"DFM DV OVERRIDE"));
      call=svrf_at(svrf_field(override,"operands"),0);
      assert(!strcmp(svrf_node_kind(call),"MacroCall") && eq(svrf_field(call,"name"),"ARGS") && svrf_count(svrf_field(call,"arguments"))==2);
      combined=svrf_field(svrf_at(body,1),"expression"); assert(eq(svrf_field(combined,"op"),"OR"));
      assert(eq(svrf_field(svrf_field(combined,"right"),"op"),"COPY"));
      assert(eq(svrf_field(svrf_at(body,2),"op"),"NOT INTERACT")); svrf_free(r); }
    { const char sample[]="PERC SUMMARY REPORT\n$ReportRoot/3.Log\nLAYOUT TEXT FILE 'Case Name'\n";
      const char *spellings[]={"$ReportRoot/3.Log","'Case Name'"},*values[]={"$ReportRoot/3.Log","Case Name"};
      assert(svrf_parse(sample,sizeof(sample)-1,&strict,&r)==SVRF_OK);
      for (size_t i=0;i<2;i++) {
          const svrf_value *args=svrf_field(statement(r,i),"arguments"),*arg=svrf_at(args,0);
          svrf_span site=svrf_value_span(arg);
          assert(svrf_count(args)==1 && eq(arg,values[i]));
          assert(site.begin.byte==(size_t)(strstr(sample,spellings[i])-sample));
          assert(site.end.byte-site.begin.byte==strlen(spellings[i]));
      }
      svrf_free(r); }
    puts("Native API tests passed."); return 0;
}
