#include "../src/internal.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>

typedef struct { Doc *d; Token *t; size_t n,bad; } Scan;

/* Deliberately count one scalar at a time, independent of the run scanner. */
static Pos count_to(const unsigned char *s,Pos p,size_t end) {
    while (p.byte<end) {
        unsigned c=s[p.byte];
        int valid;
        p.byte+=utf8_width(s+p.byte,end-p.byte,&valid);
        p.offset++;
        if (c=='\r' || c=='\n') {
            if (c=='\r' && p.byte<end && s[p.byte]=='\n') { p.byte++; p.offset++; }
            p.line++; p.column=1;
        } else p.column++;
    }
    return p;
}
static void same_pos(Pos a,Pos b) {
    assert(a.byte==b.byte && a.offset==b.offset && a.line==b.line && a.column==b.column);
}
static Scan scan(const char *text,size_t size,size_t start,int recover) {
    Scan r={0};
    Doc *d=calloc(1,sizeof(*d));
    assert(d);
    d->src=malloc(size+1);
    assert(d->src);
    memcpy(d->src,text,size); d->src[size]=0; d->size=size;
    r.d=d;
    if (setjmp(d->failure)) abort();
    const unsigned char *s=(const unsigned char *)text;
    Pos p=count_to(s,(Pos){0,0,1,1},start);
    lex(d,p,size,recover,&r.t,&r.n,&r.bad);
    assert(r.n && r.t[r.n-1].tag==T_END);
    for (size_t i=0;i<r.n;i++) {
        Token t=r.t[i];
        assert(p.byte<=t.a.byte && t.a.byte<=t.b.byte && t.b.byte<=size);
        p=count_to(s,p,t.a.byte); same_pos(t.a,p);
        p=count_to(s,p,t.b.byte); same_pos(t.b,p);
    }
    assert(p.byte==size);
    return r;
}
static void expect_token(Scan r,size_t i,Tag tag,const char *text) {
    assert(i<r.n && r.t[i].tag==tag);
    Span span={r.t[i].a,r.t[i].b};
    assert(equals(svrf_source(r.d,span),text));
}

static void mixed(void) {
    const char text[]=" \t\fLAYER\tA1234 12.5e-2 // \xc2\xb5 \xe2\x82\r\n"
        "/* \xf0\x9f\x99\x82\n\t * / ***/ COPY Metal\r"
        "@ \xe2\x82X \xc2\xb5\n#DEFINE K 7\r\n";
    Scan r=scan(text,sizeof(text)-1,0,0);
    assert(r.n==14 && !r.bad);
    expect_token(r,0,T_ID,"LAYER");
    expect_token(r,1,T_ID,"A1234");
    expect_token(r,2,T_NUM,"12.5e-2");
    expect_token(r,3,T_NL,"\r\n");
    expect_token(r,4,T_ID,"COPY");
    expect_token(r,5,T_ID,"Metal");
    expect_token(r,6,T_NL,"\r");
    expect_token(r,7,T_AT,"@ \xe2\x82X \xc2\xb5");
    expect_token(r,8,T_NL,"\n");
    expect_token(r,9,T_PP,"#DEFINE");
    expect_token(r,10,T_ID,"K");
    expect_token(r,11,T_NUM,"7");
    expect_token(r,12,T_NL,"\r\n");
    svrf_free(r.d);

    const char fragment[]="// \xc2\xb5\r\n\tA \xe2\x82X\r\nB";
    r=scan(fragment,sizeof(fragment)-1,strlen("// \xc2\xb5\r\n"),1);
    assert(r.n==6 && r.bad==1);
    expect_token(r,0,T_ID,"A");
    expect_token(r,1,T_BAD,"\xe2\x82");
    expect_token(r,2,T_ID,"X");
    expect_token(r,4,T_ID,"B");
    svrf_free(r.d);
}

static void blocks(void) {
    const char text[]="TVF FUNCTION F [/* ] */]\r\nLITHO/**/FILE X [/* ] */ Y]";
    Scan r=scan(text,sizeof(text)-1,0,0);
    assert(r.n==10 && !r.bad);
    expect_token(r,3,T_TVF,"[/* ] */]");
    expect_token(r,8,T_LITHO,"[/* ] */ Y]");
    svrf_free(r.d);

    const char missing[]="/* /* /*";
    r=scan(missing,sizeof(missing)-1,0,0);
    assert(r.n==7 && !r.bad);
    for (size_t i=0;i<6;i++) expect_token(r,i,T_SYM,i%2 ? "*" : "/");
    svrf_free(r.d);

    const char joined[]="#!TVF\r\ntvf::VERBATIM {LAYER A 1}\r\n"
        "# \xc2\xb5\n tvf::VERBATIM {COPY A}\n";
    r=scan(joined,sizeof(joined)-1,0,0);
    assert(r.n==9 && r.d->njoin==1);
    expect_token(r,0,T_TVF_HEADER,"#!TVF");
    expect_token(r,4,T_NL,"");
    expect_token(r,5,T_ID,"COPY");
    expect_token(r,7,T_NL,"");
    svrf_free(r.d);
}

static void protected_text(void) {
    const char payload[]="a #ENDCRYPT\r\n#ENDCRYPT_2\n\f#ENDCRYPT\r#endcrypt9\n\xc2\xb5";
    const char head[]="#ENCRYPT\r\n";
    const char tail[]="\r\n \t#eNdCrYpT\r\n";
    char text[sizeof(head)+sizeof(payload)+sizeof(tail)];
    int size=snprintf(text,sizeof(text),"%s%s%s",head,payload,tail);
    assert(size>0 && (size_t)size<sizeof(text));
    Scan r=scan(text,(size_t)size,0,0);
    assert(r.n==5 && !r.bad);
    expect_token(r,0,T_PP,"#ENCRYPT");
    expect_token(r,1,T_PAYLOAD,payload);
    expect_token(r,2,T_PP,"#eNdCrYpT");
    expect_token(r,3,T_NL,"\r\n");
    svrf_free(r.d);

    const unsigned char first[]="ignored \t#ENDCRYPT";
    assert(closing_crypt(first,7,sizeof(first)-1)==7);
    assert(closing_crypt(first,0,sizeof(first)-1)==sizeof(first)-1);
    const char unclosed[]="#DECRYPT\nabc\0def\r\n#ENDCRYP";
    r=scan(unclosed,sizeof(unclosed)-1,0,0);
    assert(r.n==3 && r.t[1].tag==T_PAYLOAD && r.t[1].b.byte==sizeof(unclosed)-1);
    svrf_free(r.d);
}

static void growth(void) {
    const char row[]="    /* gap */ R { EXT A <= 0.12 } // tail\r\n";
    size_t width=sizeof(row)-1,rows=2048;
    char *text=malloc(rows*width);
    assert(text);
    for (size_t i=0;i<rows;i++) memcpy(text+i*width,row,width);
    Scan r=scan(text,rows*width,0,0);
    assert(r.n==rows*8+1 && !r.bad);
    for (size_t i=0;i<rows;i++) {
        expect_token(r,i*8,T_ID,"R");
        expect_token(r,i*8+4,T_SYM,"<=");
        expect_token(r,i*8+5,T_NUM,"0.12");
        expect_token(r,i*8+7,T_NL,"\r\n");
    }
    svrf_free(r.d);
    free(text);
}
int main(void) {
    mixed();
    blocks();
    protected_text();
    growth();
    return 0;
}
