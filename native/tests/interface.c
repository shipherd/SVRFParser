#include "svrf.h"
#include <string.h>

#define CHECK(test) do { if (!(test)) return __LINE__; } while (0)

static int check_abi(void) {
    size_t sizes[]={sizeof(svrf_options),sizeof(svrf_validation_options),
                    sizeof(svrf_diagnostic),sizeof(svrf_location)};
    CHECK(svrf_abi_compatible(SVRF_ABI_VERSION,sizes[0],sizes[1],sizes[2],sizes[3]));
    CHECK(!svrf_abi_compatible(0,sizes[0],sizes[1],sizes[2],sizes[3]));
    for (size_t i=0;i<4;i++) {
        sizes[i]++;
        CHECK(!svrf_abi_compatible(SVRF_ABI_VERSION,sizes[0],sizes[1],sizes[2],sizes[3]));
        sizes[i]--;
    }

#define SHAPE(t) sizeof(svrf_##t),_Alignof(svrf_##t)
#define FIELD(t,f) offsetof(svrf_##t,f)
    size_t layout[]={
        SVRF_ABI_VERSION,sizeof(size_t),sizeof(void *),sizeof(int),sizeof(svrf_status),
        sizeof(svrf_type),sizeof(svrf_severity),sizeof(svrf_visit),sizeof(svrf_include_reader),
        SHAPE(options),FIELD(options,strict),FIELD(options,max_nesting),
        SHAPE(validation_options),
        FIELD(validation_options,parser),FIELD(validation_options,run_directory),
        FIELD(validation_options,filename),FIELD(validation_options,skip_includes),
        FIELD(validation_options,ignore_commented_includes),FIELD(validation_options,reader),
        FIELD(validation_options,reader_context),FIELD(validation_options,practical),
        FIELD(validation_options,keep_unclassified),FIELD(validation_options,manifest),
        FIELD(validation_options,companion_paths),FIELD(validation_options,companion_count),
        SHAPE(diagnostic),FIELD(diagnostic,code),FIELD(diagnostic,message),
        FIELD(diagnostic,severity),FIELD(diagnostic,span),FIELD(diagnostic,origin),
        FIELD(diagnostic,symbol),FIELD(diagnostic,reference_context),FIELD(diagnostic,occurrences),
        SHAPE(location),FIELD(location,filename),FIELD(location,source),FIELD(location,span),
        FIELD(location,include_stack),FIELD(location,include_depth),
        SHAPE(span),FIELD(span,begin),FIELD(span,end),
        SHAPE(string),FIELD(string,data),FIELD(string,size),
        SHAPE(position),FIELD(position,byte),FIELD(position,offset),
        FIELD(position,line),FIELD(position,column),
        SHAPE(nodes),FIELD(nodes,items),FIELD(nodes,size),
        SHAPE(symbol),FIELD(symbol,name),FIELD(symbol,kind),FIELD(symbol,declaration),
        FIELD(symbol,scope),FIELD(symbol,conditional),
        SHAPE(reference),FIELD(reference,name),FIELD(reference,role),FIELD(reference,status),
        FIELD(reference,site),FIELD(reference,owner),FIELD(reference,targets),FIELD(reference,target_count),
        FIELD(reference,conditional),
        SHAPE(analysis),FIELD(analysis,symbols),FIELD(analysis,symbol_count),
        FIELD(analysis,references),FIELD(analysis,reference_count)
    };
#undef FIELD
#undef SHAPE
    size_t count=sizeof(layout)/sizeof(*layout);
    CHECK(count==85 && svrf_abi_layout(layout,count)==1);
    CHECK(!svrf_abi_layout(NULL,count));
    CHECK(!svrf_abi_layout(NULL,0));
    CHECK(!svrf_abi_layout(layout,0));
    CHECK(!svrf_abi_layout(layout,62));
    CHECK(!svrf_abi_layout(layout,count-1));
    CHECK(!svrf_abi_layout(layout,count+1));
    CHECK(!svrf_abi_layout(layout,SIZE_MAX));
    for (size_t i=0;i<count;i++) {
        layout[i]^=1;
        CHECK(!svrf_abi_layout(layout,count));
        layout[i]^=1;
    }
    CHECK(svrf_abi_layout(layout,count)==1);
    return 0;
}

static int check_bindings(void) {
    static const char source[]="LAYER M 1\nX = COPY M\nR { COPY X }\n";
    svrf_result *doc=NULL;
    CHECK(!svrf_semantics(NULL));
    CHECK(svrf_validate(source,sizeof(source)-1,NULL,&doc)==SVRF_OK && !svrf_semantics(doc));
    svrf_free(doc);
    CHECK(svrf_analyze(source,sizeof(source)-1,NULL,&doc)==SVRF_OK && svrf_valid(doc));
    const svrf_analysis *a=svrf_semantics(doc);
    CHECK(a && a->symbol_count==3 && a->reference_count==2);
    for (size_t i=0;i<2;i++) {
        const svrf_reference *ref=a->references+i;
        CHECK(ref->target_count==1 && ref->targets[0]==i);
        CHECK(!strcmp(ref->status,"bound") && ref->owner==a->symbols[i+1].declaration);
        CHECK(svrf_locate(doc,svrf_value_span(ref->site)).span.begin.line==i+2);
    }
    svrf_free(doc);
    static const char conditional[]="#IFDEF FeatureQ\nLAYER MetalQ 1\n#else\nLAYER MetalQ 2\n#endif\n"
        "Q { COPY MetalQ }\nOtherQ { COPY MissingQ }";
    CHECK(svrf_analyze(conditional,sizeof(conditional)-1,NULL,&doc)==SVRF_OK);
    a=svrf_semantics(doc);
    CHECK(a && a->reference_count==2 && a->references[0].target_count==2);
    CHECK(!strcmp(a->references[1].status,"unresolved") && !a->references[1].target_count);
    svrf_free(doc);
    svrf_validation_options opt={.parser={.strict=1}};
    CHECK(svrf_analyze("Y = (",5,&opt,&doc)==SVRF_PARSE_ERROR);
    CHECK(!svrf_semantics(doc));
    svrf_free(doc);
    char many[4096]="LAYER FeedQ 1\n";
    size_t used=strlen(many);
    for (size_t i=0;i<150;i++) {
        int n=snprintf(many+used,sizeof(many)-used,"R%zu { COPY FeedQ }\n",i);
        CHECK(n>0 && (size_t)n<sizeof(many)-used);
        used+=(size_t)n;
    }
    CHECK(svrf_analyze(many,used,NULL,&doc)==SVRF_OK && svrf_valid(doc));
    a=svrf_semantics(doc);
    CHECK(a && a->symbol_count==151 && a->reference_count==150);
    for (size_t i=0;i<a->reference_count;i++) {
        CHECK(a->references[i].target_count==1 && !a->references[i].targets[0]);
        CHECK(a->references[i].owner==a->symbols[i+1].declaration);
    }
    svrf_free(doc);
    return 0;
}

int main(void) {
    static const char source[]="LAYER A 1\nR { COPY A }\nS { COPY A }\n";
    svrf_result *doc=NULL;
    svrf_index *index=NULL;
    svrf_nodes slice={0};
    int failure=check_abi();
    if (failure) return failure;
    failure=check_bindings();
    if (failure) return failure;
    CHECK(svrf_index_create(NULL,&index)==SVRF_BAD_ARGUMENT && !index);
    CHECK(svrf_validate(source,sizeof(source)-1,NULL,&doc)==SVRF_OK && svrf_valid(doc));
    CHECK(svrf_index_create(doc,&index)==SVRF_OK);
    CHECK(svrf_index_get(index,"RuleCheckBlock",&slice) && slice.size==2);
    const svrf_value *first=slice.items[0];
    CHECK(first==svrf_at(svrf_field(svrf_root(doc),"statements"),1));
    CHECK(svrf_index_get(index,"ErrorNode",&slice) && !slice.size);
    CHECK(!svrf_index_get(index,"invalid",&slice) && !slice.items);
    svrf_index_free(index);
    CHECK(!strcmp(svrf_node_kind(first),"RuleCheckBlock"));
    svrf_free(doc);
    static const char mixed[]="// \xC3\xA9\r\nX = A NOT\r\nOUTSIDE B NOT\nINSIDE C\nY = NOT\nOUTSIDE A B";
    CHECK(svrf_split_keywords(NULL,NULL,0)==0);
    CHECK(svrf_parse(mixed,sizeof(mixed)-1,NULL,&doc)==SVRF_OK);
    CHECK(svrf_split_keywords(doc,NULL,0)==3);
    svrf_span hits[3]={0};
    CHECK(svrf_split_keywords(doc,hits,1)==3 && !hits[1].begin.byte);
    CHECK(hits[0].begin.byte==hits[0].begin.offset+1);
    CHECK(hits[0].begin.line==2 && hits[0].end.line==3);
    CHECK(svrf_split_keywords(doc,hits,3)==3);
    CHECK(hits[0].begin.byte<hits[1].begin.byte && hits[1].begin.byte<hits[2].begin.byte);
    svrf_free(doc);
    return 0;
}
