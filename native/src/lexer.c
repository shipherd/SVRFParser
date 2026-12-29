#include "internal.h"

static const struct { const char *key; Word word; } words[] = {
#include "words.inc"
};
int alpha_(unsigned char c) { return (c>='a'&&c<='z') || (c>='A'&&c<='Z') || c=='_'; }
int digit_(unsigned char c) { return c>='0' && c<='9'; }
static unsigned char fold(unsigned char c) { return c>='a'&&c<='z' ? (unsigned char)(c-32) : c; }
static int icmp(Str s,const char *u) {
    size_t i;
    for (i=0;i<s.size && u[i];i++) {
        int diff=(int)fold((unsigned char)s.data[i])-(unsigned char)u[i];
        if (diff) return diff;
    }
    return i<s.size ? 1 : -(int)(unsigned char)u[i];
}
int raw_word_is(Str s,const char *upper_word) { return !icmp(s,upper_word); }
const Word *lookup(Str s) {
    size_t lo=0,hi=sizeof(words)/sizeof(*words);
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2;
        int c=icmp(s,words[mid].key);
        if (!c) return &words[mid].word;
        if (c<0) hi=mid; else lo=mid+1;
    }
    return NULL;
}
/* Invalid UTF-8 consumes the longest prefix that could start a scalar, as
   in the reference file decoder's replacement-error mode. */
size_t utf8_width(const unsigned char *s,size_t n,int *valid) {
    unsigned c=s[0], lo=128,hi=191;
    size_t len=1,i;
    *valid=1;
    if (c<128) return 1;
    if (c>=194 && c<=223) len=2;
    else if (c>=224 && c<=239) { len=3; if (c==224) lo=160; if (c==237) hi=159; }
    else if (c>=240 && c<=244) { len=4; if (c==240) lo=144; if (c==244) hi=143; }
    else { *valid=0; return 1; }
    for (i=1;i<len;i++) {
        if (i>=n || s[i]<lo || s[i]>hi) { *valid=0; return i; }
        lo=128; hi=191;
    }
    return len;
}
static int newline(unsigned c) { return c=='\r'||c=='\n'; }
static size_t nl_end(const unsigned char *s,size_t i,size_t n) {
    return i+1+(s[i]=='\r' && i+1<n && s[i+1]=='\n');
}
static void advance_ascii(Pos *p,size_t end) {
    size_t width=end-p->byte;
    p->byte=end; p->offset+=width; p->column+=width;
}
static void advance_newline(Pos *p,size_t end) {
    p->offset+=end-p->byte; p->byte=end;
    p->line++; p->column=1;
}
/* Count a line in one pass, discounting only continuation bytes consumed
   by the decoder. Invalid prefixes use the same width as individual tokens. */
static void line_text(const unsigned char *s,Pos *p,size_t end) {
    size_t i=p->byte,extra=0;
    while (i<end && !newline(s[i])) {
        if (s[i]<128) i++;
        else {
            int valid;
            size_t width=utf8_width(s+i,end-i,&valid);
            extra+=width-1;
            i+=width;
        }
    }
    size_t chars=i-p->byte-extra;
    p->byte=i; p->offset+=chars; p->column+=chars;
}
void advance_position(const unsigned char *s,Pos *p,size_t end) {
    while (p->byte<end) {
        line_text(s,p,end);
        if (p->byte<end) advance_newline(p,nl_end(s,p->byte,end));
    }
}
typedef struct { Pos physical; size_t logical,join; } LiteralCursor;
typedef struct { Doc *d; Temp *mem; size_t n,cap,hint; LiteralCursor *map; } Tokens;

/* Tokens arrive in source order. A logical newline advances over the whole
   Tcl gap, but the token itself occupies no bytes in the original file. */
static Pos physical_position(Tokens *v,size_t offset) {
    LiteralCursor *m=v->map;
    Doc *d=v->d;
    while (m->join<d->njoin) {
        LiteralJoin j=d->literal_joins[m->join];
        size_t remaining=j.stop-m->physical.byte;
        if (offset-m->logical<=remaining) break;
        m->logical+=remaining+1;
        m->physical=j.resume;
        m->join++;
    }
    advance_position((const unsigned char *)d->src,&m->physical,m->physical.byte+(offset-m->logical));
    m->logical=offset;
    return m->physical;
}

static void emit(Tokens *v,Pos a,Pos b,Tag tag,const Word *w) {
    Token *t;
    if (v->n==v->cap) {
        v->cap=doubled(v->d,v->cap,sizeof(Token));
        /* Leave sparse payloads at the small initial capacity. Once the
           stream fills it, skip intermediate reallocations for larger decks. */
        if (v->n && v->cap<v->hint) v->cap=v->hint;
        temp_resize(v->d,v->mem,v->cap*sizeof(Token));
    }
    t=(Token *)v->mem->data+v->n++;
    if (v->map) {
        a=physical_position(v,a.byte);
        size_t join=v->map->join;
        b=physical_position(v,b.byte);
        if (tag==T_NL && v->map->join!=join) b=a;
    }
    t->a=a; t->b=b; t->tag=tag; t->word=w;
}
size_t closing_crypt(const unsigned char *s,size_t i,size_t n) {
    size_t scan=i;
    while (scan<n && n-scan>=9) {
        const unsigned char *hit=memchr(s+scan,'#',n-scan-8);
        if (!hit) break;
        size_t j=(size_t)(hit-s);
        scan=j+1;
        if (icmp((Str){(const char *)hit,9},"#ENDCRYPT") ||
            (j+9<n && (alpha_(s[j+9])||digit_(s[j+9])))) continue;
        /* The token begins after optional indentation, but the caller needs
           the physical start of this line, including the first partial line. */
        while (j>i && (s[j-1]==' '||s[j-1]=='\t')) j--;
        if (j==i || newline(s[j-1])) return j;
    }
    return n;
}
/* i points at the opening slash. The opener's star cannot close the block. */
static size_t block_end(const unsigned char *s,size_t i,size_t n) {
    if (n-i<4) return SIZE_MAX;
    for (i+=3;i<n;) {
        const unsigned char *slash=memchr(s+i,'/',n-i);
        if (!slash) break;
        i=(size_t)(slash-s)+1;
        if (slash[-1]=='*') return i;
    }
    return SIZE_MAX;
}
static size_t white(const unsigned char *s,size_t i,size_t n) {
    while (i<n && (s[i]==' '||s[i]=='\t'||s[i]=='\r'||s[i]=='\n'||s[i]=='\f')) i++;
    return i;
}
static int head_word(const unsigned char *s,size_t i,size_t n,const char *w) {
    size_t len=strlen(w);
    return n-i>len && !icmp((Str){(const char *)s+i,len},w) && white(s,i+len,n)>i+len;
}
int tvf_bounds(const unsigned char *s,size_t i,size_t n,size_t *open,size_t *end) {
    size_t a;
    if (!head_word(s,i,n,"TVF")) return 0;
    i=white(s,i+3,n); if (!head_word(s,i,n,"FUNCTION")) return 0;
    i=white(s,i+8,n);
    if (head_word(s,i,n,"EDGE")) i=white(s,i+4,n);
    else if (head_word(s,i,n,"ERROR")) i=white(s,i+5,n);
    a=i;
    if (i<n && (s[i]=='"'||s[i]=='\'')) {
        unsigned char quote=s[i++];
        while (i<n && s[i]!=quote) { if (s[i]=='\\' && i+1<n) i++; i++; }
        if (i==n) return 0;
        i++;
    } else while (i<n && white(s,i,n)==i && s[i]!='[' && s[i]!=']' && s[i]!='{' && s[i]!='}') i++;
    if (i==a) return 0;
    i=white(s,i,n); if (i==n || s[i]!='[') return 0;
    a=i; i=white(s,i+1,n); if (n-i<2 || s[i]!='/' || s[i+1]!='*') return 0;
    *open=a; i=block_end(s,i,n);
    if (i==SIZE_MAX) { *end=SIZE_MAX; return 1; }
    i=white(s,i,n); *end=i<n && s[i]==']' ? i+1 : SIZE_MAX; return 1;
}
static int suffix_ok(const unsigned char *s,size_t i,size_t n) {
    return i==n || (!alpha_(s[i]) && s[i]!='.');
}
static size_t ascii_trivia(const unsigned char *s,size_t i,size_t n) {
    for (;;) {
        i=white(s,i,n);
        if (n-i<2 || s[i]!='/') return i;
        if (s[i+1]=='/') { while (i<n && !newline(s[i])) i++; }
        else if (s[i+1]=='*') {
            size_t k=block_end(s,i,n);
            if (k==SIZE_MAX) return i;
            i=k;
        } else return i;
    }
}
static int ascii_word(const unsigned char *s,size_t i,size_t n,const char *w) {
    size_t k=strlen(w);
    if (k>n-i || icmp((Str){(const char *)s+i,k},w)) return 0;
    return i+k==n || !(alpha_(s[i+k])||digit_(s[i+k])||s[i+k]=='.'||s[i+k]=='?');
}
int ascii_marker(const unsigned char *s,size_t i,size_t n,size_t *depth,size_t *open,size_t *end) {
    if (ascii_word(s,i,n,"DFM")) {
        i=ascii_trivia(s,i+3,n);
        if (ascii_word(s,i,n,"RDB") && ascii_word(s,ascii_trivia(s,i+3,n),n,"ASCII")) *depth=1;
    } else if (*depth) {
        if (s[i]=='{') (*depth)++;
        else if (s[i]=='}') (*depth)--;
        else if (ascii_word(s,i,n,"END")) {
            i=ascii_trivia(s,i+3,n);
            if (ascii_word(s,i,n,"FORMAT") && ascii_word(s,ascii_trivia(s,i+6,n),n,"SPECS")) *depth=0;
        } else if (ascii_word(s,i,n,"FORMAT")) {
            i=ascii_trivia(s,i+6,n);
            if (i==n || s[i]!='[') return 0;
            *open=i++;
            while (i<n) {
                while (i<n && !newline(s[i])) i++;
                if (i==n) break;
                i=nl_end(s,i,n);
                while (i<n && (s[i]==' '||s[i]=='\t'||s[i]=='\f')) i++;
                if (i<n && s[i]==']') { *end=i+1; return 1; }
            }
            *end=SIZE_MAX; return 1;
        }
    }
    return 0;
}
static size_t quoted_end(const unsigned char *s,size_t i,size_t n) {
    unsigned char q=s[i++];
    size_t continuation=SIZE_MAX;
    while (i<n && !newline(s[i])) {
        unsigned char c=s[i++];
        if (c==q) return i;
        if (c=='\\' && i<n) {
            if (newline(s[i])) {
                if (continuation==SIZE_MAX) continuation=i;
                i=nl_end(s,i,n);
            } else i++;
        }
    }
    /* Recover at the first physical line break only if the quote never closed. */
    return continuation==SIZE_MAX ? i : continuation;
}
size_t extract_include_offset(const unsigned char *s,size_t i,size_t n) {
    if (!ascii_word(s,i,n,"PEX")) return SIZE_MAX;
    i=ascii_trivia(s,i+3,n);
    if (!ascii_word(s,i,n,"EXTRACT")) return SIZE_MAX;
    i=ascii_trivia(s,i+7,n);
    return ascii_word(s,i,n,"INCLUDE") ? i : SIZE_MAX;
}
size_t thickness_opening(const unsigned char *s,size_t i,size_t n) {
    if (!ascii_word(s,i,n,"PEX")) return SIZE_MAX;
    i=ascii_trivia(s,i+3,n); if (!ascii_word(s,i,n,"THICKNESS")) return SIZE_MAX;
    i=ascii_trivia(s,i+9,n);
    for (;;) {
        size_t a=i;
        if (i<n && (s[i]=='"' || s[i]=='\'')) i=quoted_end(s,i,n);
        else {
            while (i<n && (alpha_(s[i])||digit_(s[i])||s[i]=='.')) i++;
            if (i==a) return SIZE_MAX;
            if (i<n && s[i]=='?') i++;
        }
        i=ascii_trivia(s,i,n);
        if (i==n || s[i]!=':') break;
        i++; if (i<n && s[i]==':') i++;
        i=ascii_trivia(s,i,n);
    }
    if (!ascii_word(s,i,n,"EQN")) return SIZE_MAX;
    i=ascii_trivia(s,i+3,n);
    if (ascii_word(s,i,n,"RONLY")) i=ascii_trivia(s,i+5,n);
    return i<n && s[i]=='[' ? i : SIZE_MAX;
}
/* POSTPROCESS brackets delimit shell text: @ and // are not SVRF comments. */
int postprocess_bounds(const unsigned char *s,size_t i,size_t n,size_t *open,size_t *end) {
    if (!ascii_word(s,i,n,"PEX")) return 0;
    i=ascii_trivia(s,i+3,n);
    if (!ascii_word(s,i,n,"NETLIST")) return 0;
    i=ascii_trivia(s,i+7,n);
    if (!ascii_word(s,i,n,"POSTPROCESS")) return 0;
    i=ascii_trivia(s,i+11,n);
    if (i==n || s[i]!='[') return 0;
    size_t a=i++,depth=1;
    unsigned char quote=0;
    while (i<n) {
        unsigned char c=s[i++];
        if (c=='\\' && i<n) i++;
        else if (quote) { if (c==quote) quote=0; }
        else if (c=='"' || c=='\'') quote=c;
        else if (c=='[') depth++;
        else if (c==']' && !--depth) {
            *open=a; *end=i;
            return 1;
        }
    }
    return 0;
}
static size_t bracket_end(const unsigned char *s,size_t i,size_t n) {
    size_t depth=1;
    i++;
    while (i<n) {
        if (s[i]=='"' || s[i]=='\'') i=quoted_end(s,i,n);
        else if (s[i]=='@' || (n-i>=2 && s[i]=='/' && s[i+1]=='/')) { while (i<n && !newline(s[i])) i++; }
        else if (n-i>=2 && s[i]=='/' && s[i+1]=='*') {
            i=block_end(s,i,n);
            if (i==SIZE_MAX) return SIZE_MAX;
        } else {
            if (s[i]=='[') depth++;
            if (s[i++]==']' && !--depth) return i;
        }
    }
    return SIZE_MAX;
}
static void thickness_bounds(const unsigned char *s,size_t i,size_t n,size_t *open,size_t *end) {
    size_t a=thickness_opening(s,i,n),b;
    if (a==SIZE_MAX || (b=bracket_end(s,a,n))==SIZE_MAX) return;
    *open=a; *end=b;
}
int litho_bounds(const unsigned char *s,size_t i,size_t n,size_t *open,size_t *end) {
    if (!ascii_word(s,i,n,"LITHO")) return 0;
    i=ascii_trivia(s,i+5,n);
    if (!ascii_word(s,i,n,"FILE")) return 0;
    i=ascii_trivia(s,i+4,n);
    if (i<n && (s[i]=='"' || s[i]=='\'')) i=quoted_end(s,i,n);
    else if (i<n && (alpha_(s[i]) || digit_(s[i]))) {
        while (i<n && (alpha_(s[i]) || digit_(s[i]) || (s[i] && strchr(".:$+~?*\\-/",s[i])))) {
            if (s[i]=='/' && n-i>=2 && (s[i+1]=='/' || s[i+1]=='*')) break;
            i++;
        }
    }
    i=ascii_trivia(s,i,n);
    if (i==n || s[i]!='[') return 0;
    *open=i; *end=bracket_end(s,i,n);
    return 1;
}
int ascii_opening_line(Str raw) {
    const unsigned char *s=(const unsigned char *)raw.data;
    size_t n=1;
    while (n<raw.size && !newline(s[n])) n++;
    return n<raw.size && ascii_trivia(s,1,n)==n;
}
static size_t number_end(const unsigned char *s,size_t i,size_t n) {
    size_t j=i,k,min,exp;
    while (j<n && digit_(s[j])) j++;
    if (j>i && j<n && alpha_(s[j])) {
        k=j+1;
        if (fold(s[j])!='E') return i;
        if (k<n && (s[k]=='+'||s[k]=='-')) k++;
        if (k==n || !digit_(s[k])) return i;
    }
    k=j;
    if (k<n && s[k]=='.') {
        k++; min=k+(i==j);
        while (k<n && digit_(s[k])) k++;
    } else min=i+1;
    if (k<min) return i;
    if (k<n && fold(s[k])=='E') {
        size_t first=k+1;
        if (first<n && (s[first]=='+'||s[first]=='-')) first++;
        exp=first;
        while (exp<n && digit_(s[exp])) exp++;
        if (exp>first && suffix_ok(s,exp,n)) return exp;
        if (exp-first>1) return exp-1;
    }
    if (suffix_ok(s,k,n)) return k;
    if (k>min) return k-1;
    if (j>i && suffix_ok(s,j,n)) return j;
    return j>i+1 ? j-1 : i;
}
Str litho_parameters(Str text) {
    size_t a=0,b=text.size;
    while (a<b && !newline((unsigned char)text.data[a])) a++;
    while (a<b && !newline((unsigned char)text.data[b-1])) b--;
    return sub(text,a,b);
}
Str litho_word(Str text,size_t *cursor) {
    const unsigned char *s=(const unsigned char *)text.data;
    size_t n=text.size,i=ascii_trivia(s,*cursor,n),a=i;
    if (i<n && (s[i]=='"' || s[i]=='\'')) i=quoted_end(s,i,n);
    else while (i<n && white(s,i,n)==i && s[i]!='"' && s[i]!='\'') {
        if (n-i>=2 && s[i]=='/' && (s[i+1]=='/' || s[i+1]=='*')) break;
        i++;
    }
    *cursor=i;
    return sub(text,a,i);
}
int nonpositive_literal(Str text) {
    const unsigned char *s=(const unsigned char *)text.data;
    size_t i=text.size && (s[0]=='+' || s[0]=='-');
    if (i==text.size || number_end(s,i,text.size)!=text.size) return 0;
    if (s[0]=='-') return 1;
    for (;i<text.size && fold(s[i])!='E';i++) if (s[i]>'0' && s[i]<='9') return 0;
    return 1;
}
int tvf_script(Str s) {
    return s.size>=5 && !icmp(sub(s,0,5),"#!TVF") &&
           (s.size==5 || (s.data[5] && strchr(" \t\r\n",s.data[5])));
}
/* Only literal commands at a known Tcl command boundary may contribute SVRF. */
TvfPart tvf_next(Str s,size_t *cursor,size_t *begin,size_t *end) {
    size_t i=*cursor,j,depth;
    const char *p=s.data;
    for (;;) {
        while (i<s.size && p[i] && strchr(" \t\r\n;",p[i])) i++;
        *begin=i;
        if (i==s.size) return TVF_DONE;
        if (p[i]!='#') break;
        while (i<s.size && !newline((unsigned char)p[i])) i++;
        if (p[i-1]=='\\') return TVF_TCL;
    }
    if (s.size-i>=2 && p[i]==':' && p[i+1]==':') i+=2;
    if (s.size-i<14 || memcmp(p+i,"tvf::VERBATIM",13)) return TVF_TCL;
    i+=13;
    if (p[i]!=' ' && p[i]!='\t') return TVF_TCL;
    while (i<s.size && (p[i]==' ' || p[i]=='\t')) i++;
    if (i==s.size || p[i++]!='{') return TVF_TCL;
    j=i; depth=1;
    while (i<s.size && depth) {
        char ch=p[i++];
        if (ch=='\\' && i<s.size) {
            if (newline((unsigned char)p[i])) return TVF_TCL;
            i++;
        } else if (ch=='{') depth++;
        else if (ch=='}') depth--;
    }
    if (depth) return TVF_UNCLOSED;
    *end=i-1;
    while (i<s.size && (p[i]==' ' || p[i]=='\t')) i++;
    if (i<s.size && p[i]!=';' && !newline((unsigned char)p[i])) return TVF_TCL;
    *begin=j; *cursor=i; return TVF_LITERAL;
}
/* Only the first layer of EXCLUDE FAULTS BETWEEN admits a single '&'
   outside a thickness equation. Skip newlines and namespace separators. */
static int fault_separator(const Tokens *v) {
    static const char *const prefix[]={"BETWEEN","FAULTS","EXCLUDE"};
    Parser view={.d=v->d,.t=v->mem->data,.limit=v->n};
    size_t i=v->n;
    for (;;) {
        while (i && view.t[i-1].tag==T_NL) i--;
        if (!i || !part(&view,i-1)) return 0;
        i--;
        while (i && view.t[i-1].tag==T_NL) i--;
        if (!i || (!at(&view,i-1,":") && !at(&view,i-1,"::"))) break;
        i--;
    }
    for (size_t k=0;k<3;k++) {
        while (i && view.t[i-1].tag==T_NL) i--;
        if (!i || !at(&view,--i,prefix[k])) return 0;
    }
    return 1;
}

/* LAYOUT PROPERTY TEXT requires a number; retain its trailing-field span. */
static int text_attribute(const Tokens *v) {
    static const char *const prefix[]={"TEXT","PROPERTY","LAYOUT"};
    Parser view={.d=v->d,.t=v->mem->data,.limit=v->n};
    size_t i=v->n;
    while (i && view.t[i-1].tag==T_NL) i--;
    if (i && (at(&view,i-1,"+") || at(&view,i-1,"-"))) i--;
    for (size_t k=0;k<3;k++) {
        while (i && view.t[i-1].tag==T_NL) i--;
        if (!i || !at(&view,--i,prefix[k])) return 0;
    }
    return 1;
}

/* Only override a shortened number if the whole name contains a letter
   other than an exponent marker, or an underscore. */
static int numeric_name(const Tokens *v,const unsigned char *s,size_t i,size_t n) {
    if (!digit_(s[i])) return 0;
    while (i<n && digit_(s[i])) i++;
    if (i<n && s[i]=='.') {
        while (i<n && s[i]=='.') i++;
        while (i<n && digit_(s[i])) i++;
    }
    if (i<n && fold(s[i])=='E') {
        i++;
        while (i<n && digit_(s[i])) i++;
    }
    return i<n && alpha_(s[i]) && fold(s[i])!='E' && !text_attribute(v);
}

static Pos lex_range(Tokens *v,Pos pos,size_t n,int recover,size_t *bad,const unsigned char *s) {
    Doc *d=v->d;
    size_t first=v->n;
    size_t tvf_open=SIZE_MAX,tvf_end=SIZE_MAX;
    size_t litho_open=SIZE_MAX,litho_end=SIZE_MAX;
    size_t shell_start=SIZE_MAX,shell_stop=SIZE_MAX;
    size_t ascii_depth=0,format_open=SIZE_MAX,format_end=SIZE_MAX;
    size_t eq_open=0,eq_end=0;
    int no_block_end=0;
    while (pos.byte<n) {
        size_t i=pos.byte,j=i+1,k;
        unsigned char c=s[i];
        unsigned next=j<n ? s[j] : 0;
        Pos a=pos;
        Tag tag=T_BAD;
        const Word *word=NULL;
        int unclosed_format=i==format_open && format_end==SIZE_MAX;
        int unclosed_tvf=i==tvf_open && tvf_end==SIZE_MAX;
        if (c==' '||c=='\t'||c=='\f') {
            while (j<n && (s[j]==' '||s[j]=='\t'||s[j]=='\f')) j++;
            advance_ascii(&pos,j); continue;
        }
        if (i==format_open) { tag=format_end==SIZE_MAX ? T_BAD : T_FORMAT_TEXT; j=format_end==SIZE_MAX ? n : format_end; format_open=SIZE_MAX; }
        else if (i==tvf_open) {
            if (unclosed_tvf && recover) {
                /* Even tolerant lexing cannot delimit this body. Keep the
                   entire plaintext probe opaque, including any declarations. */
                v->n=first;
            }
            tag=unclosed_tvf ? T_BAD : T_TVF;
            j=unclosed_tvf ? n : tvf_end;
            tvf_open=SIZE_MAX;
        }
        else if (i==litho_open && litho_end!=SIZE_MAX) { tag=T_LITHO; j=litho_end; litho_open=SIZE_MAX; }
        else if (i==shell_start && i<shell_stop) { tag=T_SHELL; j=shell_stop; }
        else if (newline(c)) { tag=T_NL; j=nl_end(s,i,n); }
        else if (c=='/' && next=='/') {
            line_text(s,&pos,n); continue;
        } else if (c=='/' && next=='*') {
            /* A failed search also rules out a close for any later opener. */
            if (!no_block_end) {
                k=block_end(s,i,n);
                if (k!=SIZE_MAX) { advance_position(s,&pos,k); continue; }
                no_block_end=1;
            }
            tag=T_SYM;
        } else if (c=='"'||c=='\'') {
            tag=T_STR;
            j=quoted_end(s,i,n);
        } else if (c=='#' && alpha_((unsigned char)next)) {
            tag=T_PP;
            while (j<n && (alpha_(s[j])||digit_(s[j]))) j++;
        } else if ((digit_(c)||c=='.') && (k=number_end(s,i,n))>i &&
                   !(k<n && digit_(s[k]) && numeric_name(v,s,i,n))) { tag=T_NUM; j=k; }
        else if (alpha_(c)||digit_(c)) {
            tag=T_ID;
            while (j<n && (alpha_(s[j])||digit_(s[j])||s[j]=='.')) j++;
            if (j<n && s[j]=='?' && !(eq_open<i && i<eq_end)) j++;
            if (j-i==3 && fold(c)=='T') tvf_bounds(s,i,n,&tvf_open,&tvf_end);
            if (j-i==5 && fold(c)=='L') litho_bounds(s,i,n,&litho_open,&litho_end);
            if (j-i==3 && fold(c)=='P' && i>=eq_end) {
                size_t open,end;
                thickness_bounds(s,i,n,&eq_open,&eq_end);
                if (i>=eq_end && (!i || s[i-1]!=':') && postprocess_bounds(s,i,n,&open,&end)) {
                    shell_start=white(s,open+1,end-1);
                    shell_stop=end-1;
                    while (shell_stop>shell_start && white(s,shell_stop-1,shell_stop)==shell_stop) shell_stop--;
                }
            }
        } else if (c=='@') {
            tag=T_AT; line_text(s,&pos,n); j=pos.byte;
        } else if (eq_open<i && i<eq_end && ((c=='<'||c=='>') && next==c)) { tag=T_SYM; j++; }
        else if (eq_open<i && i<eq_end && (c=='&'||c=='|') && next!=c) tag=T_SYM;
        else if (((c=='<'||c=='>'||c=='='||c=='!')&&next=='=') ||
                   ((c=='&'||c=='|'||c==':')&&next==c)) { tag=T_SYM; j++; }
        else if (c=='&' && fault_separator(v)) tag=T_SYM;
        else if (c && strchr("{}[](),=<>+-*/^%?:$~!;.",c)) tag=T_SYM;
        else if (c>=128) { int valid; j=i+utf8_width(s+i,n-i,&valid); }
        if ((tag==T_ID && ((j-i==3 && fold(c)=='D') || (ascii_depth && (fold(c)=='E'||fold(c)=='F')))) ||
            (ascii_depth && tag==T_SYM && (c=='{'||c=='}')))
            ascii_marker(s,i,n,&ascii_depth,&format_open,&format_end);
        if (tag==T_ID || tag==T_SYM) word=lookup((Str){(const char *)s+i,j-i});
        if (tag==T_ID || tag==T_SYM || tag==T_PP || tag==T_NUM) advance_ascii(&pos,j);
        else if (tag==T_NL) advance_newline(&pos,j);
        else if (tag!=T_AT) advance_position(s,&pos,j);
        emit(v,a,pos,tag,word);
        if (tag==T_BAD) {
            (*bad)++;
            if (!recover) {
                Token *error=(Token *)v->mem->data+v->n-1;
                if (unclosed_tvf) {
                    diagnostic(d,"lexer.unterminated_tvf",lit("Unterminated TVF function block"),SVRF_ERROR,(Span){error->a,error->a});
                } else if (unclosed_format) {
                    Pos b=error->a;
                    advance_position((const unsigned char *)d->src,&b,b.byte+1);
                    diagnostic(d,"lexer.unterminated_format",lit("Unterminated ASCII format template"),SVRF_ERROR,(Span){error->a,b});
                } else diagnostic(d,"lexer.unexpected_character",lit("Unexpected character"),SVRF_ERROR,(Span){error->a,error->b});
                longjmp(d->failure,SVRF_LEX_ERROR);
            }
        }
        if (tag==T_PP && (j-i==8) && (!icmp((Str){(const char *)s+i,8},"#ENCRYPT") ||
                                        !icmp((Str){(const char *)s+i,8},"#DECRYPT"))) {
            size_t end=closing_crypt(s,j,n),body=end;
            if (j<end && newline(s[j])) advance_position(s,&pos,nl_end(s,j,end));
            if (end<n && body>pos.byte && newline(s[body-1])) {
                if (s[--body]=='\n' && body>pos.byte && s[body-1]=='\r') body--;
            }
            a=pos;
            if (pos.byte<body) { advance_position(s,&pos,body); emit(v,a,pos,T_PAYLOAD,NULL); }
            advance_position(s,&pos,end);
        }
    }
    return pos;
}
static Pos lex_fragment(Tokens *v,Pos pos,size_t n,int recover,size_t *bad) {
    Doc *d=v->d;
    size_t i=literal_join_index(d,pos.byte);
    if (i==d->njoin || d->literal_joins[i].resume.byte>n)
        return lex_range(v,pos,n,recover,bad,(const unsigned char *)d->src);
    /* Re-lexed plaintext payloads use the same literal map as the outer
       script. Only physical token locations survive the temporary view. */
    Mark mark=arena_mark(d);
    Str text=verbatim_source(d,(Span){pos,{.byte=n}});
    LiteralCursor cursor={pos,0,i};
    v->map=&cursor;
    lex_range(v,(Pos){0,0,1,1},text.size,recover,bad,(const unsigned char *)text.data);
    pos=physical_position(v,text.size);
    v->map=NULL;
    arena_reset(d,mark);
    return pos;
}
Temp *lex(Doc *d,Pos pos,size_t n,int recover,Token **out,size_t *count,size_t *bad) {
    /* Estimate from this fragment only; large opaque sections need very few
       tokens, so cap the hint and use normal geometric growth beyond it. */
    size_t hint=(n-pos.byte)/4;
    Tokens v={.d=d,.mem=temp_new(d),.hint=hint<512 ? hint : 512};
    const unsigned char *s=(const unsigned char *)d->src;
    Str input={d->src,n};
    *bad=0;
    if (!pos.byte && !recover && tvf_script(input)) {
        size_t cursor=0,begin,end,previous=0,join_cap=0;
        TvfPart kind;
        Pos header=pos,first_literal=pos,scan=pos;
        advance_position(s,&pos,5); emit(&v,header,pos,T_TVF_HEADER,NULL);
        while ((kind=tvf_next(input,&cursor,&begin,&end))==TVF_LITERAL) {
            advance_position(s,&scan,begin);
            if (previous) {
                if (d->njoin==join_cap) {
                    join_cap=doubled(d,join_cap,sizeof(LiteralJoin));
                    LiteralJoin *items=alloc_array(d,join_cap,sizeof(*items));
                    if (d->njoin) memcpy(items,d->literal_joins,d->njoin*sizeof(*items));
                    d->literal_joins=items;
                }
                d->literal_joins[d->njoin++]=(LiteralJoin){previous,scan};
            } else first_literal=scan;
            previous=end;
        }
        if (previous) {
            pos=lex_fragment(&v,first_literal,previous,0,bad);
            emit(&v,pos,pos,T_NL,NULL);
        }
        if (kind!=TVF_DONE) {
            Pos first;
            advance_position(s,&pos,begin); first=pos;
            /* A one-character diagnostic, with character rather than byte columns. */
            if (s[begin]>=128) { int valid; begin+=utf8_width(s+begin,n-begin,&valid); }
            else begin++;
            advance_position(s,&pos,begin);
            emit(&v,first,pos,kind==TVF_TCL ? T_TVF_TCL : T_TVF_UNCLOSED,NULL);
        }
        advance_position(s,&pos,n);
    } else pos=lex_fragment(&v,pos,n,recover,bad);
    emit(&v,pos,pos,T_END,NULL);
    *out=v.mem->data; *count=v.n;
    return v.mem;
}
Str raw(const Parser *p,size_t i) {
    const Token *t=&p->t[i];
    if (p->d->njoin && (t->tag==T_TVF || t->tag==T_LITHO || t->tag==T_SHELL ||
                        t->tag==T_FORMAT_TEXT || t->tag==T_PAYLOAD || t->tag==T_STR))
        return verbatim_source(p->d,(Span){t->a,t->b});
    Str s={p->d->src+t->a.byte,t->b.byte-t->a.byte}; return s;
}
Str decoded(Doc *d,Str s) {
    size_t i=1,n=0;
    char *out;
    if (!s.size) return s;
    if (!memchr(s.data,'\\',s.size)) {
        return sub(s,1,s.size-(s.size>1 && s.data[s.size-1]==s.data[0]));
    }
    out=alloc_mem(d,s.size);
    while (i<s.size) {
        char ch=s.data[i++];
        if (ch==s.data[0]) break;
        if (ch=='\\' && i<s.size) {
            ch=s.data[i++];
            if (ch=='n') ch='\n';
            else if (ch=='r') ch='\r';
            else if (ch=='t') ch='\t';
            else if (ch=='\r') { ch='\n'; if (i<s.size && s.data[i]=='\n') i++; }
        }
        out[n++]=ch;
    }
    return (Str){out,n};
}
Str spelling(const Parser *p,size_t i) {
    const Token *t=p->t+i;
    if (t->word) return lit(t->word->text);
    if (t->tag==T_STR) return decoded(p->d,raw(p,i));
    if (t->tag==T_ID || t->tag==T_PP) return upper(p->d,raw(p,i));
    return raw(p,i);
}
int at(const Parser *p,size_t i,const char *s) {
    const Token *t;
    if (i>=p->limit) return 0;
    t=p->t+i;
    if (t->tag!=T_ID && t->tag!=T_SYM && t->tag!=T_PP) return 0;
    return t->word ? !strcmp(t->word->text,s) : !icmp(raw(p,i),s);
}
int has(const Parser *p,size_t i,uint64_t f) {
    return i<p->limit && p->t[i].word && (p->t[i].word->flags&f)!=0;
}
size_t nonl(const Parser *p,size_t i) { while (i<p->limit && p->t[i].tag==T_NL) i++; return i; }
Span range(const Parser *p,size_t i,size_t end) {
    Span s={p->t[i].a, end>i ? p->t[end-1].b : p->t[i].a}; return s;
}
