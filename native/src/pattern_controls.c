#include "measurement_fields.h"

static const char puzzle_name[]="DFM PUZZLE ANALYZE";
enum {
    MARKER=1,BBOX_MARKER,DRAWN_MARKER,MATCHED_MARKER,XOR_MARKER,PUZZLE_BOX_MARKER,MARKERS,
    TOLERANCE,LAYER_MAP_SPEC,EXCLUDE_PATTERN_LAYERS,FILTER,PROPERTIES,TRAITS,KEYS,
    MAG,MAGNIFICATION,CENTER_SIZE,FIXED_LAYERS,ONLY,ALSO,UNMERGED
};
static const char *const puzzle_keys[]={
    "MARKER","BBOX_MARKER","DRAWN_MARKER","MATCHED_MARKER","XOR_MARKER","PUZZLE_BOX_MARKER","MARKERS",
    "TOLERANCE","LAYER_MAP_SPEC","EXCLUDE_PATTERN_LAYERS","FILTER","PROPERTIES","TRAITS","KEYS",
    "MAG","MAGNIFICATION","CENTER_SIZE","FIXED_LAYERS","ONLY","ALSO","UNMERGED",NULL
};
static const char *const traits[]={"MATCH_ID","MATCH_ORIENT","PUZZLE_MATCH_RATIO","PUZZLE_BOX_MATCH_RATIO",NULL};
static const char *const legacy[]={"AS_MATCHED_XOR","AS_MATCHED","AS_DRAWN",NULL};

static void require(Parser *p,const char *symbol) {
    if (!field_take(p,symbol))
        measure_issue(p,join(p->d,join(p->d,lit("Expected "),lit(symbol)),lit(" in DFM PUZZLE ANALYZE")),SIZE_MAX);
}

static V *pattern_layer(Parser *p) {
    Parser view; size_t i=field_peek(p,&view);
    if (i>=view.limit || (view.t[i].tag!=T_STR && view.t[i].tag!=T_NUM) || field_definition(&view,i))
        measure_issue(p,lit("Expected a quoted or numeric pattern layer"),i);
    claim_token(p,&view,i); p->i=i+1;
    Str value=p->t[i].tag==T_STR ? spelling(p,i) : raw(p,i);
    return measure_item(p,N_StringLiteral,"value",strv(p->d,value),i);
}

static V *distance_value(Parser *p) {
    Parser view; size_t i=field_peek(p,&view);
    if (i>=view.limit || view.t[i].tag!=T_NUM)
        measure_issue(p,lit("Expected a puzzle tolerance distance"),i);
    claim_token(p,&view,i); p->i=i+1;
    return measure_item(p,N_NumberLiteral,"value",numv(p->d,raw(p,i)),i);
}

static V *call(Parser *p,size_t i,V *value) {
    require(p,")");
    V *n=measure_item(p,N_FuncCall,"name",strv(p->d,spelling(p,i)),i);
    add(p->d,array_field(p->d,n,"args"),value);
    return n;
}

static void tolerance(Parser *p,V *items) {
    static const char *const options[]={"WINDOWS","CENTER","CORNERS",NULL};
    unsigned allowed=1u<<1;
    size_t count_at=0;
    V *count=NULL;
    int limit=9;
    Doc *d=p->d;
    Parser view;
    while (!field_take(p,"]")) {
        size_t i=field_peek(p,&view);
        int key=measure_key(&view,i,options);
        if (!(allowed&(1u<<key))) measure_issue(p,lit("Expected a puzzle tolerance window"),i);
        claim_token(p,&view,i); p->i=i+1;
        require(p,"(");
        size_t start=field_peek(p,&view);
        V *args=list(d);
        if (key==1 && at(&view,start,"<")) {
            for (int row=0;row<3;row++) {
                size_t opening=field_peek(p,&view);
                require(p,"<");
                V *values=list(d);
                for (int col=0;col<3;col++) add(d,values,distance_value(p));
                require(p,">");
                add(d,args,measure_option(p,"WINDOW_ROW",values,opening));
            }
            allowed=0;
        } else if (key==1) {
            count_at=start;
            count=distance_value(p);
            require(p,"::");
            V *right=distance_value(p);
            V *pair=measure_item(p,N_BinaryOp,"op",strv(d,lit("::")),start);
            field(pair,"left",count); field(pair,"right",right);
            add(d,args,pair);
            size_t option=field_peek(p,&view);
            if (field_take(p,"DEFAULT")) {
                require(p,"::");
                V *values=list(d);
                add(d,values,distance_value(p));
                add(d,args,measure_option(p,"DEFAULT",values,option));
            }
            allowed=(1u<<2)|(1u<<3);
        } else {
            add(d,args,distance_value(p));
            limit-=key==2 ? 1 : 4;
            allowed&=~(1u<<key);
        }
        require(p,")");
        V *n=measure_item(p,N_FuncCall,"name",strv(d,spelling(p,i)),i);
        field(n,"args",args);
        add(d,items,n);
    }
    double size;
    if (count && (!numeric(d,count,&size) || !integral_literal(d,count) || size<1 || size>limit))
        measure_issue(p,lit("Invalid puzzle window count"),count_at);
}

static V *puzzle_list(Parser *p,int key) {
    Parser view; size_t start=field_peek(p,&view);
    Doc *d=p->d;
    require(p,"[");
    V *items=list(d);
    if (key==TOLERANCE) tolerance(p,items);
    else if (key==MARKERS) {
        /* The FILTER examples use the older bracketed output syntax. */
        size_t i=field_peek(p,&view);
        if (field_take(p,"BBOX"))
            add(d,items,measure_item(p,N_OperationClause,"text",strv(d,lit("BBOX")),i));
        else if (measure_key(&view,i,legacy)) {
            claim_token(p,&view,i); p->i=i+1;
            require(p,"(");
            add(d,items,call(p,i,pattern_layer(p)));
        } else measure_issue(p,lit("Expected a puzzle marker"),i);
        require(p,"]");
    } else {
        while (!field_take(p,"]")) {
            if (svrf_count(items)) field_take(p,",");
            size_t i=field_peek(p,&view);
            if (key==FIXED_LAYERS) add(d,items,pattern_layer(p));
            else if (measure_key(&view,i,traits)) {
                claim_token(p,&view,i); p->i=i+1;
                add(d,items,measure_item(p,N_OperationClause,"text",strv(d,spelling(p,i)),i));
            } else measure_issue(p,lit("Expected a puzzle trait"),i);
        }
    }
    if (!svrf_count(items)) measure_issue(p,lit("Empty puzzle option list"),p->i-1);
    return measure_item(p,N_BracketExpr,"items",items,start);
}

static void puzzle(Parser *p,V *op) {
    Parser view; size_t start=field_peek(p,&view);
    Doc *d=p->d;
    int unmerged=field_take(p,"UNMERGED");
    V *layer=measure_arg(p,puzzle_keys,LAYER,50,0,puzzle_name,"a pattern library layer");
    if (unmerged) {
        V *args=list(d); add(d,args,layer);
        layer=measure_option(p,"UNMERGED",args,start);
    }
    add(d,get(op,"operands"),layer);
    V *clauses=get(op,"modifiers");
    unsigned seen=0;
    for (;;) {
        size_t i=field_peek(p,&view);
        int key=measure_key(&view,i,puzzle_keys);
        if (!key) break;
        int slot=key<=MARKERS ? MARKER : key==MAG ? MAGNIFICATION : key==ALSO ? ONLY : key;
        if ((seen&(1u<<slot)) || key==UNMERGED)
            measure_issue(p,lit("Duplicate or misplaced puzzle option"),i);
        if (key<MARKERS && !unmerged)
            measure_issue(p,lit("Expected UNMERGED before the pattern library"),i);
        seen|=1u<<slot;
        claim_token(p,&view,i); p->i=i;
        if (key!=TRAITS && pattern_option_at(p,i)) {
            add(d,clauses,pattern_clause(p));
            continue;
        }
        p->i++;
        V *args=list(d);
        if (key==MARKERS || key==TRAITS || key==TOLERANCE || key==FIXED_LAYERS)
            add(d,args,puzzle_list(p,key));
        else if (key==XOR_MARKER || key==PUZZLE_BOX_MARKER) {
            require(p,"("); add(d,args,pattern_layer(p)); require(p,")");
        } else if (key==CENTER_SIZE)
            add(d,args,measure_arg(p,puzzle_keys,SCALAR,35,MEASURE_NUMERIC,puzzle_name,"a center size"));
        V *clause=node(d,N_DfmClause,range(p,i,p->i));
        add(d,array_field(d,clause,"keywords"),strv(d,spelling(p,i)));
        field(clause,"arguments",args); add(d,clauses,clause);
    }
    if (!(seen&(1u<<MARKER)) || !(seen&(1u<<TOLERANCE)))
        measure_issue(p,lit("Expected a puzzle marker and TOLERANCE"),SIZE_MAX);
    measure_no_extra_field(p,puzzle_name);
}

void pattern_controls(Parser *p,V *op) {
    Str name=svrf_text(get(op,"op"));
    if (equals(name,puzzle_name)) puzzle(p,op);
    else if (equals(name,"DFM PATTERN ANALYZE") || equals(name,"DFM PATTERN EXPORT") || equals(name,"DFM PATTERN SMOOTH"))
        pattern_analyze(p,op);
    else if (equals(name,"DFM PATTERN CLUSTER") || equals(name,"DFM PATTERN FILTER"))
        pattern_cluster(p,op);
    else if (equals(name,"DFM PATTERN CAPTURE") || equals(name,"DFM PATTERN CLASSIFY"))
        pattern_capture(p,op);
    else syntax(p,"Unknown pattern control");
}
