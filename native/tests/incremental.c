#include "svrf.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <string.h>

static void same_text(svrf_string a,svrf_string b) {
    assert(a.size==b.size && (!a.size || !memcmp(a.data,b.data,a.size)));
}
static void same_name(const char *a,const char *b) {
    assert((!a && !b) || (a && b && !strcmp(a,b)));
}
static void same_position(svrf_position a,svrf_position b) {
    assert(a.byte==b.byte && a.offset==b.offset && a.line==b.line && a.column==b.column);
}
static void same_span(svrf_span a,svrf_span b) {
    same_position(a.begin,b.begin); same_position(a.end,b.end);
}
static void same_value(const svrf_value *a,const svrf_value *b) {
    assert(svrf_typeof(a)==svrf_typeof(b) && svrf_count(a)==svrf_count(b));
    same_name(svrf_node_kind(a),svrf_node_kind(b));
    same_text(svrf_text(a),svrf_text(b));
    same_span(svrf_value_span(a),svrf_value_span(b));
    assert(svrf_boolean(a)==svrf_boolean(b));
    for (size_t i=0;i<svrf_count(a);i++) {
        same_name(svrf_field_name(a,i),svrf_field_name(b,i));
        same_value(svrf_at(a,i),svrf_at(b,i));
    }
}
static void same_result(const svrf_result *a,const svrf_result *b) {
    assert(svrf_valid(a)==svrf_valid(b));
    same_text(svrf_input(a),svrf_input(b));
    same_value(svrf_root(a),svrf_root(b));
    same_value(svrf_resolved_symbols(a),svrf_resolved_symbols(b));
    assert(svrf_profile_size(a)==svrf_profile_size(b));
    assert(svrf_feature_count(a,"rule_check")==svrf_feature_count(b,"rule_check"));
    assert(svrf_feature_count(a,"layer_definition")==svrf_feature_count(b,"layer_definition"));
    svrf_policy_counts p=svrf_policy(a),q=svrf_policy(b);
    assert(p.raw_unresolved==q.raw_unresolved && p.deduped_unresolved==q.deduped_unresolved &&
           p.manifest_resolved==q.manifest_resolved && p.remaining_unresolved==q.remaining_unresolved);
    assert(svrf_diagnostic_count(a)==svrf_diagnostic_count(b));
    for (size_t i=0;i<svrf_diagnostic_count(a);i++) {
        const svrf_diagnostic *x=svrf_diagnostic_at(a,i),*y=svrf_diagnostic_at(b,i);
        same_name(x->code,y->code); same_text(x->message,y->message);
        assert(x->severity==y->severity && x->occurrences==y->occurrences);
        same_span(x->span,y->span); same_text(x->symbol,y->symbol);
        same_name(x->reference_context,y->reference_context);
        same_text(x->origin.filename,y->origin.filename); same_text(x->origin.source,y->origin.source);
        same_span(x->origin.span,y->origin.span);
        assert(x->origin.include_depth==0 && y->origin.include_depth==0);
    }
}

/* Consume the previous result before inspecting the next one. Constructing
   the full reference afterwards can also recycle the previous allocations. */
static svrf_result *step(svrf_result *old,const char *text,const svrf_options *opts,size_t expected) {
    svrf_validation_options val={0};
    svrf_result *result=NULL,*full=NULL;
    size_t n=strlen(text),reused=(size_t)-1;
    val.skip_includes=1;
    if (opts) val.parser=*opts;
    svrf_status status=svrf_validate_incremental(old,text,n,opts,&result,&reused);
    svrf_free(old);
    assert(status==svrf_validate(text,n,&val,&full));
    assert(reused==expected);
    if (expected) assert(svrf_valid(result) && !svrf_diagnostic_count(result));
    same_result(result,full);
    svrf_free(full);
    return result;
}

#define PAIR(x) "LAYER A 1\nR1 { EXT A < " x " }\nR2 { COPY A }\n"
#define FOUR(x,y,z) "// \xc2\xb5\r\nLAYER a 1\r\nLAYER b 2\r\n\r\n" \
    "firstRule { EXT a < " x " }\r\nsecondRule { COPY b }\r\n" \
    "r3 { /* gap */ INT a >= " y " }\r\nr4 {\r\n EXT b < " z " // tail\r\n}\r\n"

static svrf_result *batch(const svrf_result *old,const char *text,const size_t *changed,
                          size_t count,size_t expected) {
    svrf_result *result=NULL;
    size_t reused=0;
    assert(svrf_validate_incremental(old,text,strlen(text),NULL,&result,&reused)==SVRF_OK);
    assert(svrf_valid(result) && !svrf_diagnostic_count(result) && reused==expected);
    const svrf_value *a=svrf_field(svrf_root(old),"statements");
    const svrf_value *b=svrf_field(svrf_root(result),"statements");
    assert(a!=b && svrf_count(a)==svrf_count(b));
    size_t next=0;
    for (size_t i=0;i<svrf_count(a);i++) {
        int replaced=next<count && i==changed[next];
        assert((svrf_at(a,i)!=svrf_at(b,i))==replaced);
        if (replaced) next++;
    }
    assert(next==count);
    return result;
}

static svrf_result *branch(const svrf_result *old,const char *text,size_t changed,size_t expected) {
    return batch(old,text,&changed,1,expected);
}

static void check_full(const svrf_result *r,const char *text) {
    svrf_result *full=NULL;
    svrf_validation_options val={0};
    val.skip_includes=1;
    assert(svrf_validate(text,strlen(text),&val,&full)==SVRF_OK);
    same_result(r,full);
    svrf_free(full);
}

static svrf_result *identical(svrf_result *old,const char *text) {
    svrf_result *next=NULL;
    size_t reused=0;
    assert(svrf_validate_incremental(old,text,strlen(text),NULL,&next,&reused)==SVRF_OK);
    assert(next && next!=old && reused==4);
    assert(svrf_root(next)==svrf_root(old));
    assert(svrf_input(next).data==svrf_input(old).data);
    svrf_free(old);
    check_full(next,text);
    return next;
}

static void identical_snapshots(void) {
    const char *original=FOUR("0.2","1.2","3.4");
    const char *first=FOUR("0.3","1.2","3.4");
    const char *second=FOUR("0.3","2.5","3.4");
    const char *third=FOUR("0.3","2.5","4.5");
    svrf_result *seed=identical(step(NULL,original,NULL,0),original);
    svrf_result *edited=branch(seed,first,2,3);
    svrf_free(seed);
    for (size_t i=0;i<16;i++) edited=identical(edited,first);
    svrf_result *next=branch(edited,second,4,3);
    svrf_result *last=branch(next,third,5,3);
    svrf_free(next);
    check_full(edited,first);
    svrf_free(edited);
    check_full(last,third);
    last=identical(last,third);
    svrf_free(step(last,second,NULL,3));
}

static void simultaneous_edits(void) {
    const char *original=FOUR("0.2","1.2","3.4");
    const char *first=FOUR("0.3","1.2","3.5");
    const char *second=FOUR("2e1",".25","3.5");
    const char *other=FOUR("0.3","7.5","6e1");
    const char *third=FOUR("1.1","2.2","3.3");
    const size_t ends[]={2,5},front[]={2,4},back[]={4,5},all[]={2,4,5};
    svrf_result *seed=step(NULL,original,NULL,0);
    svrf_result *parent=batch(seed,first,ends,2,2);
    svrf_free(seed);
    parent=identical(parent,first);
    svrf_result *left=batch(parent,second,front,2,2);
    svrf_result *right=batch(parent,other,back,2,2);
    check_full(parent,first);
    svrf_free(parent);
    /* Each sibling now owns a different surviving rule from the first edit. */
    check_full(left,second);
    check_full(right,other);
    svrf_result *next=batch(left,third,all,3,1);
    svrf_free(left);
    check_full(next,third);
    svrf_free(next);
    right=identical(right,other);
    svrf_free(step(right,first,NULL,2));
}

static void siblings(void) {
    const char *original=FOUR("0.2","1.2","3.4");
    const char *first=FOUR("0.3","1.2","3.4");
    const char *second=FOUR("0.3","2.5","3.4");
    const char *other=FOUR("0.3","1.2","4.5");
    svrf_result *base=step(NULL,original,NULL,0);
    svrf_result *parent=branch(base,first,2,3);
    svrf_result *left=branch(parent,second,4,3);
    svrf_result *right=branch(parent,other,5,3);
    svrf_free(parent);
    check_full(base,original);
    svrf_free(base);
    check_full(left,second);
    svrf_free(left);
    check_full(right,other);
    svrf_result *child=branch(right,first,5,3);
    svrf_free(child);
    check_full(right,other);
    svrf_free(right);
}

static void repeated_edits(void) {
    char text[]=FOUR("0.2","1.2","3.4");
    char *digits[]={strstr(text,"0.2"),strstr(text,"1.2"),strstr(text,"3.4")};
    const size_t statements[]={2,4,5};
    svrf_result *r=step(NULL,text,NULL,0);
    for (size_t i=0;i<1024;i++) {
        size_t at=i%3;
        assert(digits[at]);
        digits[at][2]=digits[at][2]=='7' ? '5' : '7';
        svrf_result *next=branch(r,text,statements[at],3);
        svrf_free(r);
        r=next;
    }
    check_full(r,text);
    svrf_free(r);
}

static void lifetime(void) {
    const svrf_options strict={1,0};
    svrf_result *r=step(NULL,FOUR("0.2","1.2","3.4"),&strict,0);
    r=step(r,FOUR("0.3","1.2","3.4"),&strict,3);
    r=step(r,FOUR("0.3","2.1","3.4"),&strict,3);
    r=step(r,FOUR("0.3","2.1","4.5"),&strict,3);
    assert(svrf_feature_count(r,"rule_check")==4);
    svrf_free(r);

    r=step(NULL,PAIR("2"),NULL,0);
    r=step(r,PAIR("3"),NULL,1);
    svrf_result *next=NULL;
    assert(svrf_validate_incremental(r,PAIR("4"),strlen(PAIR("4")),NULL,&next,NULL)==SVRF_OK);
    svrf_free(r);
    svrf_free(step(next,PAIR("5"),NULL,1));
}

static void many_rules(void) {
    char text[4096]="LAYER A 1\n";
    size_t digits[100],changed_rules[99];
    size_t n=strlen(text);
    for (int i=0;i<100;i++) {
        int written=snprintf(text+n,sizeof(text)-n,"Rule%d { EXT A < 2 }\n",i);
        assert(written>0 && (size_t)written<sizeof(text)-n);
        n+=(size_t)written;
        digits[i]=n-4;
        assert(text[digits[i]]=='2');
    }
    svrf_result *r=step(NULL,text,NULL,0);
    text[digits[50]]='7';
    svrf_result *edited=branch(r,text,51,99);
    svrf_free(r);
    check_full(edited,text);
    for (size_t round=0;round<4;round++) {
        size_t count=0;
        for (size_t i=0;i<100;i++) {
            if (i==33+round) continue;
            text[digits[i]]=text[digits[i]]=='5' ? '6' : '5';
            changed_rules[count++]=i+1;
        }
        svrf_result *next=batch(edited,text,changed_rules,count,1);
        svrf_free(edited);
        edited=next;
        check_full(edited,text);
    }
    /* With no reusable rule the API falls back, then accepts the next edit. */
    for (size_t i=0;i<100;i++) text[digits[i]]='8';
    edited=step(edited,text,NULL,0);
    text[digits[0]]='1';
    text[digits[99]]='2';
    svrf_free(step(edited,text,NULL,98));
}

static void fallback(const char *before,const char *after) {
    svrf_result *r=step(NULL,before,NULL,0);
    svrf_free(step(r,after,NULL,0));
}
static void invalidation(void) {
    const svrf_options strict={1,0},low={1,2};
    svrf_result *r=NULL;
    assert(svrf_parse(PAIR("2"),strlen(PAIR("2")),NULL,&r)==SVRF_OK);
    svrf_free(step(r,PAIR("3"),NULL,0));
    assert(svrf_validate(PAIR("2"),strlen(PAIR("2")),NULL,&r)==SVRF_OK);
    r=step(r,PAIR("3"),NULL,0);
    r=step(r,PAIR("4"),&strict,0);
    r=step(r,PAIR("5"),&low,0);
    assert(!svrf_valid(r) && svrf_diagnostic_count(r));
    svrf_free(r);
    r=step(NULL,PAIR("2"),&strict,0);
    r=step(r,PAIR("2"),&strict,2);
    r=step(r,PAIR("2"),NULL,0);
    r=step(r,PAIR("2"),&strict,0);
    r=step(r,PAIR(" "),&strict,0);
    assert(svrf_diagnostic_count(r));
    svrf_free(r);

    fallback(PAIR(" "),PAIR(" "));
    fallback(PAIR("2") "R3 { COPY MISSING }",PAIR("2") "R3 { COPY MISSING }");
    fallback("#DEFINE FLAG\n" PAIR("2"),"#DEFINE FLAG\n" PAIR("2"));
    fallback(PAIR("2"),PAIR("20"));
    fallback(PAIR("2"),PAIR("|"));
    fallback(PAIR("2"),PAIR("X"));
    fallback(PAIR("2"),PAIR("}"));
    fallback(PAIR("123"),PAIR("1+2"));
    fallback(PAIR("123"),PAIR("1 2"));
    fallback(PAIR("123"),PAIR("1\n2"));
    fallback(PAIR("123"),PAIR("1//"));
    fallback(PAIR("123"),PAIR("1/*"));
    fallback(PAIR("123"),PAIR("1e+"));
    fallback(PAIR("-2"),PAIR("12"));
    fallback(PAIR("2"),"LAYER B 1\nR1 { EXT A < 2 }\nR2 { COPY A }\n");
    fallback(PAIR("2"),"LAYER A 1\nR1 { EXT A > 2 }\nR2 { COPY A }\n");
    fallback(PAIR("2"),"LAYER A 1\nR1 { EXT A < 2 }\nR1 { COPY A }\n");
    /* The total length matches, but a token boundary moved, a second edit
       changed trivia, or a later rule failed after earlier rules froze. */
    fallback(FOUR("0.2","1.2","3.4"),FOUR("0.31","12","3.4"));
    fallback(FOUR("0.2","1.2","3.4") "// x",FOUR("0.3","1.2","3.5") "// y");
    fallback(FOUR("0.2","1.2","3.4"),FOUR("0.3","7.5","1+2"));
    fallback(FOUR("0.2","1.2","3.4"),FOUR("0.3","7.5","   "));
    r=step(NULL,FOUR("0.2","1.2","3.4"),&strict,0);
    r=step(r,FOUR("0.3","1.2","3.5"),&strict,2);
    r=step(r,FOUR("2e1",".25","   "),&strict,0);
    assert(!svrf_valid(r) && svrf_diagnostic_count(r));
    svrf_free(r);
    fallback("// a\n" PAIR("2"),"// b\n" PAIR("2"));
    fallback("#DEFINE FLAG\n" PAIR("2"),"#DEFINE FLAG\n" PAIR("3"));
    fallback("#IFDEF X\n" PAIR("2") "#ENDIF","#IFDEF X\n" PAIR("3") "#ENDIF");
    fallback("INCLUDE missing\n" PAIR("2"),"INCLUDE missing\n" PAIR("3"));
    fallback("DMACRO F X { COPY X }\n" PAIR("2"),"DMACRO F X { COPY X }\n" PAIR("3"));
    fallback(PAIR("2") "R3 { @ note\n COPY A }",PAIR("3") "R3 { @ note\n COPY A }");
    fallback(PAIR("2") "R3 { COPY A\n COPY A }",PAIR("3") "R3 { COPY A\n COPY A }");
    fallback(PAIR("2") "B = COPY A",PAIR("3") "B = COPY A");
    fallback(PAIR("2") "R3 { COPY MISSING }",PAIR("3") "R3 { COPY MISSING }");
}
int main(void) {
    size_t reused=9;
    svrf_result *r=NULL;
    assert(svrf_validate_incremental(NULL,NULL,1,NULL,&r,&reused)==SVRF_BAD_ARGUMENT);
    assert(!r && !reused);
    assert(svrf_validate_incremental(NULL,NULL,0,NULL,NULL,NULL)==SVRF_BAD_ARGUMENT);
    svrf_free(step(NULL,"",NULL,0));
    lifetime();
    identical_snapshots();
    simultaneous_edits();
    siblings();
    repeated_edits();
    many_rules();
    invalidation();
    return 0;
}
