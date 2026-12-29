#include "incremental.h"

#ifdef __STDC_NO_ATOMICS__
/* On C17 implementations without atomics, serialize edits and frees within
   one snapshot family. Unrelated documents never share a counter. */
typedef size_t References;
static void init_refs(References *refs) { *refs=1; }
#else
#include <stdatomic.h>
typedef atomic_size_t References;
static void init_refs(References *refs) { atomic_init(refs,1); }
#endif

/* The first arena owns the original parse and its input. Each other arena
   owns exactly one edited rule, never an earlier snapshot or input buffer. */
typedef struct {
    References refs;
    size_t statement;
    Page *pages;
    char *source;
} SharedTree;
typedef struct IncrementalSnapshot {
    /* Identical results share this table. A distinct edit still traverses
       all active rule arenas, but never retains a previous snapshot. */
    References refs;
    Page *root_pages;
    char *edited_source;
    size_t layers,count;
    SharedTree *trees[];
} Snapshot;

static Snapshot *new_snapshot(Doc *d,size_t layers,size_t cap) {
    if (cap>(SIZE_MAX-sizeof(Snapshot))/sizeof(SharedTree *)) longjmp(d->failure,SVRF_NO_MEMORY);
    Snapshot *s=malloc(sizeof(*s)+cap*sizeof(*s->trees));
    if (!s) longjmp(d->failure,SVRF_NO_MEMORY);

    /* Publish ownership before parsing: svrf_free must also handle a partial
       batch, including a longjmp while allocating the very first tree. */
    init_refs(&s->refs);
    s->root_pages=NULL;
    s->edited_source=d->src;
    s->layers=layers; s->count=0;
    d->snapshot=s;
    return s;
}

static void freeze_tree(Doc *d,size_t statement) {
    Snapshot *s=d->snapshot;
    SharedTree *fresh=alloc_mem(d,sizeof(*fresh));
    init_refs(&fresh->refs);
    fresh->statement=statement;
    fresh->pages=d->pages;
    fresh->source=NULL;
    if (statement==SIZE_MAX) {
        fresh->source=s->edited_source;
        s->edited_source=NULL;
    }
    s->trees[s->count++]=fresh;
    d->pages=NULL;
    d->arena_page_size=0;
}

static void swap_pages(Doc *d,SharedTree *tree) {
    Page *pages=d->pages;
    d->pages=tree->pages;
    tree->pages=pages;
}

void incremental_build_profile(Doc *d) {
    /* The unpublished seed is the only writer. Keep profile counts with the
       parse, not with validation scratch space. Both page lists still have
       owners if build_profile exits via longjmp. */
    SharedTree *seed=d->snapshot->trees[0];
    swap_pages(d,seed);
    build_profile(d);
    /* Only the empty policy result survives a clean seed validation.
       Diagnostics and nonempty policy data may still borrow scratch pages. */
    int clean=!d->nd && !d->hidden && !svrf_count(d->resolved);
    if (clean) d->resolved=list(d);
    swap_pages(d,seed);
    if (clean) {
        arena_free_pages(d->pages);
        d->pages=NULL;
    }
}

void incremental_release(Doc *d) {
    Snapshot *s=d->snapshot;
    d->input=d->src=NULL;
    if (--s->refs) return;
    free(s->edited_source);
    arena_free_pages(s->root_pages);
    for (size_t i=0;i<s->count;i++) {
        SharedTree *tree=s->trees[i];
        if (!--tree->refs) {
            free(tree->source);
            arena_free_pages(tree->pages);
        }
    }
    free(s);
}

static const V *only(const V *items) {
    return svrf_count(items)==1 ? svrf_at(items,0) : NULL;
}

/* Pair each previous statement with ALL its non-newline tokens. In particular,
   a tolerated stray delimiter or an ignored @ line must not disappear here.
   Seven tokens is the longest supported form: name { EXT layer < number }. */
static size_t statement_tokens(const Parser *p,size_t start,const V *stmt,size_t tokens[7]) {
    Span span=svrf_node_span(stmt);
    size_t n=0;
    if (start>=p->limit || p->t[start].a.byte!=span.begin.byte) return 0;
    for (size_t i=start;i<p->limit && p->t[i].a.byte<span.end.byte;i=nonl(p,i+1)) {
        if (n==7) return 0;
        tokens[n++]=i;
    }
    return n && p->t[tokens[n-1]].b.byte==span.end.byte ? n : 0;
}

static int simple_rule(const Parser *p,const V *rule,const size_t *t,size_t n) {
    if (!is_node(rule,N_RuleCheckBlock) || svrf_field(rule,"comments") ||
        (n!=5 && n!=7) || p->t[t[0]].tag!=T_ID || !at(p,t[1],"{") ||
        p->t[t[3]].tag!=T_ID || !at(p,t[n-1],"}")) return 0;
    const V *op=only(svrf_field(rule,"body"));
    Str name=svrf_text(svrf_field(op,"op"));
    if (n==5)
        return at(p,t[2],"COPY") && is_node(op,N_UnaryOp) && equals(name,"COPY") &&
               is_node(svrf_field(op,"operand"),N_LayerRef);
    const V *bound=only(svrf_field(op,"constraints"));
    const V *number=svrf_field(bound,"value");
    Span span=svrf_node_span(number);
    const Token *token=&p->t[t[5]];
    return is_node(op,N_DRCOp) && ((at(p,t[2],"EXT") && equals(name,"EXT")) ||
           (at(p,t[2],"INT") && equals(name,"INT"))) &&
           is_node(only(svrf_field(op,"operands")),N_LayerRef) &&
           !svrf_count(svrf_field(op,"modifiers")) && is_node(bound,N_Constraint) &&
           has(p,t[4],F_COMPARISON_SYMBOLS) && is_node(number,N_NumberLiteral) &&
           token->tag==T_NUM && token->a.byte==span.begin.byte && token->b.byte==span.end.byte;
}

/* Check the original tokens before releasing them. A NumberLiteral alone
   would also accept a minus and a number, possibly on different lines. */
int incremental_source(const Parser *p) {
    const V *stmts=svrf_field(p->d->root,"statements");
    size_t next=nonl(p,0),count=svrf_count(stmts),layers=0;
    if (p->d->nd) return 0;
    for (size_t i=0;i<count;i++) {
        const V *stmt=svrf_at(stmts,i);
        size_t t[7],n=statement_tokens(p,next,stmt,t);
        if (is_node(stmt,N_LayerDef)) {
            if (i!=layers || n!=3 || !at(p,t[0],"LAYER") ||
                p->t[t[1]].tag!=T_ID || p->t[t[2]].tag!=T_NUM ||
                svrf_typeof(only(svrf_field(stmt,"numbers")))!=SVRF_NUMBER) return 0;
            layers++;
        } else if (!simple_rule(p,stmt,t,n)) return 0;
        next=nonl(p,t[n-1]+1);
    }
    if (next!=p->limit || !layers || count-layers<2) return 0;
    new_snapshot(p->d,layers,1);
    freeze_tree(p->d,SIZE_MAX);
    return 1;
}

/* Skip only the old numeric token containing the next differing byte.
   Relexing the rule below must independently prove the same token boundaries. */
static size_t changed_rule(const List *stmts,size_t lo,size_t *cursor) {
    size_t hi=stmts->n;
    while (lo<hi) {
        size_t mid=lo+(hi-lo)/2;
        if (svrf_node_span(stmts->items[mid]).end.byte<=*cursor) lo=mid+1;
        else hi=mid;
    }
    if (lo==stmts->n) return SIZE_MAX;
    const V *op=only(svrf_field(stmts->items[lo],"body"));
    const V *bound=only(svrf_field(op,"constraints"));
    Span span=svrf_node_span(svrf_field(bound,"value"));
    if (*cursor<span.begin.byte || *cursor>=span.end.byte) return SIZE_MAX;
    *cursor=span.end.byte;
    return lo;
}

static Str copy_text(Doc *d,Str s) {
    char *data=alloc_mem(d,s.size);
    if (s.size) memcpy(data,s.data,s.size);
    return (Str){data,s.size};
}

/* Only the freshly parsed, fixed-depth rule may be modified. Its atoms can
   borrow text (including original case) from the current document's input. */
static void own_rule_text(Doc *d,V *v) {
    if (!v) return;
    if (v->type==SVRF_NUMBER || v->type==SVRF_STRING) {
        Atom *a=(Atom *)v;
        a->s=copy_text(d,a->s);
        if (a->spelled) {
            SpelledAtom *site=(SpelledAtom *)v;
            site->spelling=copy_text(d,site->spelling);
        }
    } else if (v->type==SVRF_NODE || v->type==SVRF_ARRAY) {
        V **items=v->type==SVRF_NODE ? ((Node *)v)->fields : ((List *)v)->items;
        for (size_t i=0;i<svrf_count(v);i++) own_rule_text(d,items[i]);
    }
}

static V *reparse_rule(Doc *d,const V *old,size_t statement) {
    Span window=svrf_node_span(old);
    Parser p={0};
    Temp *pairs=NULL;
    size_t bad,t[7];
    /* Keep one small private arena per live replacement, not a regular
       document page (or an entire edited input) for each changed rule. */
    d->arena_page_size=2048;
    p.d=d; p.trace_pairs=&pairs;
    Temp *tokens=lex(d,window.begin,window.end.byte,0,&p.t,&p.n,&bad);
    p.limit=p.n-1;
    size_t n=statement_tokens(&p,0,old,t);
    if (n!=7 || t[6]+1!=p.limit || !simple_rule(&p,old,t,n)) return NULL;

    /* The replacement is one ASCII number of identical width. All other
       source bytes, token boundaries and physical positions are unchanged. */
    index_operation_sites(&p);
    V *body=sequence(&p,TOP,NULL,0);
    if (d->nd || p.i!=p.limit || svrf_count(body)!=1) return NULL;
    V *rule=((List *)body)->items[0];
    if (statement_tokens(&p,0,rule,t)!=7 || !simple_rule(&p,rule,t,n)) return NULL;
    release_tokens(&p,tokens);
    own_rule_text(d,rule);
    freeze_tree(d,statement);
    return rule;
}

size_t validate_rule_edit(Doc *d,const Doc *previous) {
    Snapshot *prior=previous->snapshot;
    const List *stmts=(const List *)svrf_field(previous->root,"statements");
    size_t cursor=0,rules=stmts->n-prior->layers;
    d->semantic_features=previous->semantic_features;
    while (cursor<d->size && d->src[cursor]==previous->src[cursor]) cursor++;
    if (cursor==d->size) {
        /* The caller already checked clean eligibility, length and options.
           Retain the edited root and input as well as the rule arenas. */
        prior->refs++;
        d->snapshot=prior;
        free(d->src);
        d->input=d->src=previous->src;
        d->root=previous->root;
        d->arena_page_size=256;
        return rules;
    }

    size_t first=changed_rule(stmts,prior->layers,&cursor);
    if (first==SIZE_MAX) return 0;
    /* Empty slots in the new vector mark replacements. Never modify the old
       vector, even if this is the only live result for its version. */
    d->arena_page_size=256;
    V *root=node(d,N_Program,svrf_node_span(previous->root));
    List *all=(List *)array_field(d,root,"statements");
    all->n=all->cap=stmts->n;
    all->items=alloc_array(d,all->n,sizeof(*all->items));
    memcpy(all->items,stmts->items,all->n*sizeof(*all->items));
    size_t last=first,changed=1;
    all->items[first]=NULL;
    while (cursor<d->size) {
        if (d->src[cursor]==previous->src[cursor]) { cursor++; continue; }
        last=changed_rule(stmts,last+1,&cursor);
        if (last==SIZE_MAX || ++changed==rules) return 0;
        all->items[last]=NULL;
    }

    if (changed>SIZE_MAX-prior->count) return 0;
    Snapshot *s=new_snapshot(d,prior->layers,prior->count+changed);
    s->root_pages=d->pages;
    d->pages=NULL;
    for (size_t i=0;i<prior->count;i++) {
        SharedTree *tree=prior->trees[i];
        if (tree->statement!=SIZE_MAX && !all->items[tree->statement]) continue;
        tree->refs++;
        s->trees[s->count++]=tree;
    }
    size_t retained=s->count;
    for (size_t i=first;i<=last;i++) {
        if (all->items[i]) continue;
        all->items[i]=reparse_rule(d,stmts->items[i],i);
        if (!all->items[i]) return 0;
    }

    /* Every edited rule still depends only on the unchanged layer prefix.
       Validate the entire batch in source order before publishing any edit. */
    Mark scratch=arena_mark(d);
    d->root=node(d,N_Program,svrf_node_span(root));
    V *local=array_field(d,d->root,"statements");
    for (size_t i=0;i<s->layers;i++) add(d,local,all->items[i]);
    for (size_t i=retained;i<s->count;i++) add(d,local,all->items[s->trees[i]->statement]);
    validate_tree(d);
    if (d->nd || d->hidden) return 0;
    arena_reset(d,scratch);
    d->root=root;
    d->arena_page_size=256;
    return rules-changed;
}
