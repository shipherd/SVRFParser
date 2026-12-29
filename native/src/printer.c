#include "internal.h"
#include "typed_directives.h"

typedef enum { EMIT, STATEMENT, OPERAND, SCALAR_FIELD, LAYOUT_OPTION, DIM_INPUT, PATH_CONDITION, NAME, LAYER_NAME, CONNECT_NAME, CONTROL_NAME, QUOTE, QUOTE_PART, ARG, LITERAL, COMMENT, DFM_MOD, MOD } Style;
typedef struct { const V *v; Str s; Style style; } Action;
typedef struct { FILE *f; Action *stack; size_t n,cap; int failed; } Print;
static void push(Print *p,Action x) {
    if (p->failed) return;
    if (p->n==p->cap) {
        Action *buf;
        if (p->cap>SIZE_MAX/sizeof(*buf)/2) { p->failed=1; return; }
        p->cap=p->cap ? p->cap*2 : 32;
        buf=realloc(p->stack,p->cap*sizeof(*buf));
        if (!buf) { p->failed=1; return; } p->stack=buf;
    }
    p->stack[p->n++]=x;
}
static void write_bytes(Print *p,Str s) { if (s.size && fwrite(s.data,1,s.size,p->f)!=s.size) p->failed=1; }
static void put(Print *p,const char *s) { push(p,(Action){NULL,lit(s),LITERAL}); }
static void emit(Print *p,const V *v,Style style) { if (v) push(p,(Action){v,{NULL,0},style}); }
static int signed_field(const V *v) {
    Str num=svrf_text(svrf_field(v,"value")),op=svrf_text(svrf_field(v,"op"));
    return (is_node(v,N_NumberLiteral) && num.size && num.data[0]=='-') ||
           (is_node(v,N_UnaryOp) && (equals(op,"+") || equals(op,"-")));
}
static void segment_scalar(Print *p,const V *v,Style style) {
    /* Scalar lookahead checks for the option keyword after unary signs. */
    const V *head=v;
    while (is_node(head,N_UnaryOp)) head=svrf_field(head,"operand");
    if ((is_node(head,N_LayerRef) || is_node(head,N_FuncCall)) && equals(svrf_text(svrf_field(head,"name")),"DISTRIBUTE")) {
        put(p,"("); emit(p,v,OPERAND); put(p,")");
    } else emit(p,v,style);
}
static void items(Print *p,const V *l,const char *before,const char *between,Style style) {
    size_t i;
    for (i=0;i<svrf_count(l);i++) { put(p,i ? between : before); emit(p,svrf_at(l,i),style); }
}
static int safe_name(Str s,int mixed) {
    size_t i;
    if (!s.size || !alpha_((unsigned char)s.data[0])) return 0;
    for (i=0;i<s.size;i++) {
        unsigned char c=(unsigned char)s.data[i];
        if (!alpha_(c) && !digit_(c) && c!='.') return 0;
        if (c>='a'&&c<='z'&&!mixed) return 0;
    }
    return 1;
}
static void quote(Print *p,Str s,Style style) {
    size_t i;
    if (style==LAYER_NAME) {
        /* Keep the head bare: quoting the whole name would make a string literal. */
        for (i=0;;) {
            size_t start=i;
            while (i<s.size && s.data[i]!=':') i++;
            Str part=sub(s,start,i);
            if (!start || layer_digits(part).size) write_bytes(p,part);
            else quote(p,part,CONNECT_NAME);
            if (i==s.size) return;
            start=i++;
            if (i<s.size && s.data[i]==':') i++;
            write_bytes(p,sub(s,start,i));
        }
    }
    if (style==CONTROL_NAME) {
        if (s.size && s.data[0]=='$') {
            write_bytes(p,lit("$")); s=sub(s,1,s.size);
            if (!s.size) return;
            style=safe_name(s,1) ? EMIT : QUOTE;
        } else style=NAME;
    }
    int quoted=style==QUOTE || (style==NAME && !safe_name(s,0));
    if (style==CONNECT_NAME) quoted=!safe_name(s,0) || lookup(s)!=NULL;
    if (style==MOD && safe_name(s,1) && !safe_name(s,0)) quoted=1;
    if (style==ARG) for (i=0;i<s.size;i++)
        if ((s.data[i]>='a'&&s.data[i]<='z') || strchr(" .\\/\t\r\n\"",s.data[i])) { quoted=1; break; }
    if (!quoted && style!=COMMENT && style!=QUOTE_PART) { write_bytes(p,s); return; }
    if (quoted) write_bytes(p,lit("\""));
    for (i=0;i<s.size;i++) {
        char c=s.data[i];
        const char *esc=NULL;
        if (style==COMMENT) { if (c=='^') esc="\\^"; }
        else {
            if (c=='\\') esc="\\\\"; else if (c=='"') esc="\\\"";
            else if (c=='\n') esc="\\n"; else if (c=='\r') esc="\\r"; else if (c=='\t') esc="\\t";
        }
        write_bytes(p,esc ? lit(esc) : sub(s,i,i+1));
    }
    if (quoted) write_bytes(p,lit("\""));
}
static int complex_operand(const V *v) { return is_node(v,N_BinaryOp)||is_node(v,N_ConstrainedExpr)||is_node(v,N_DRCOp); }
static int size_with_distance(const V *v) {
    if (!is_node(v,N_DRCOp) || !equals(svrf_text(svrf_field(v,"op")),"SIZE") ||
        svrf_count(svrf_field(v,"operands"))!=1 || svrf_count(svrf_field(v,"constraints"))) return 0;
    const V *by=svrf_at(svrf_field(v,"modifiers"),0);
    if (svrf_count(by)!=2 || !equals(svrf_text(svrf_at(by,0)),"BY")) return 0;
    const V *distance=svrf_at(by,1);
    return is_node(distance,N_NumberLiteral) ||
           (is_node(distance,N_LayerRef) && !equals(svrf_text(svrf_field(distance,"name")),"POLYGON"));
}
static void grouped_layer(Print *p,const V *v) {
    int group=!is_node(v,N_LayerRef) && !is_node(v,N_NumberLiteral) && !is_node(v,N_StringLiteral);
    if (group) put(p,"(");
    emit(p,v,EMIT);
    if (group) put(p,")");
}
static void body(Print *p,const V *l,const char *close,Style style) { items(p,l,"\n  ","\n  ",style); put(p,"\n"); put(p,close); }
static void expand(Print *p,Action a) {
    const V *v=a.v,*l,*r,*s;
    size_t i;
    if (a.s.data) { write_bytes(p,a.s); return; }
    if (svrf_typeof(v)==SVRF_STRING) {
        if (((const Atom *)v)->spelled) write_bytes(p,((const SpelledAtom *)v)->spelling);
        else if (a.style==CONNECT_NAME && connect_number(v).size) write_bytes(p,svrf_text(v));
        else quote(p,svrf_text(v),((const Atom *)v)->quoted ? QUOTE : a.style);
        return;
    }
    if (svrf_typeof(v)==SVRF_NUMBER) { write_bytes(p,svrf_text(v)); return; }
    if (svrf_typeof(v)==SVRF_ARRAY) {
        if (svrf_count(v)==2) { emit(p,svrf_at(v,0),EMIT); put(p," "); emit(p,svrf_at(v,1),OPERAND); }
        return;
    }
    if (svrf_typeof(v)!=SVRF_NODE) return;
    if (a.style==PATH_CONDITION) {
        Str op=svrf_text(svrf_field(v,"op"));
        if (is_node(v,N_BinaryOp) && (equals(op,"&&") || equals(op,"||"))) {
            emit(p,svrf_field(v,"left"),PATH_CONDITION); put(p," "); emit(p,svrf_field(v,"op"),EMIT);
            put(p," "); emit(p,svrf_field(v,"right"),PATH_CONDITION); return;
        }
        if (is_node(v,N_UnaryOp) && equals(op,"NOT")) { put(p,"!"); emit(p,svrf_field(v,"operand"),OPERAND); return; }
        emit(p,v,OPERAND); return;
    }
    if (a.style==DIM_INPUT && dimensional_implicit(v)) {
        put(p,"("); emit(p,v,EMIT); put(p,")"); return;
    }
    if (((a.style==OPERAND || a.style==SCALAR_FIELD) && complex_operand(v)) ||
        (a.style==SCALAR_FIELD && signed_field(v))) { put(p,"("); emit(p,v,EMIT); put(p,")"); return; }
    if (a.style==DFM_MOD && !is_node(v,N_Constraint)) {
        put(p,"[");
        emit(p,is_node(v,N_ConstrainedExpr) ? svrf_field(v,"expr") : v,EMIT);
        put(p,"]");
        if (is_node(v,N_ConstrainedExpr)) {
            items(p,svrf_field(v,"constraints")," "," ",EMIT); items(p,svrf_field(v,"modifiers")," "," ",EMIT);
        }
        return;
    }
#define F(key) svrf_field(v,key)
#define E(key) emit(p,F(key),EMIT)
#define N(key) emit(p,F(key),NAME)
#define A(key,prefix,sep,style) items(p,F(key),prefix,sep,style)
    switch (((const Node *)v)->kind) {
    case N_Program: A("statements","","\n",STATEMENT); break;
    case N_PexThickness:
        put(p,"PEX THICKNESS "); E("layer"); put(p," "); E("kind");
        if (equals(svrf_text(F("kind")),"NOMINAL")) { put(p," "); emit(p,F("value"),OPERAND); }
        else { if (F("ronly")) put(p," RONLY"); put(p," ["); body(p,F("body"),"]",EMIT); }
        break;
    case N_EquationName: case N_DfmSizeName: E("name"); break;
    case N_DfmPropertyLabel: emit(p,F("name"),QUOTE); break;
    case N_EquationAssignment: E("target"); put(p," = "); E("value"); break;
    case N_EquationProperty: A("names","PROPERTY ",", ",EMIT); break;
    case N_DeviceAuxLayers:
        for (i=0;i<svrf_count(F("layers"));i++) {
            put(p,i ? " <" : "<"); emit(p,svrf_at(F("layers"),i),NAME); put(p,">");
        } break;
    case N_PropertyDeclaration: E("keyword"); A("properties"," ",", ",NAME); break;
    case N_OperationClause: E("text"); break;
    case N_Define: put(p,"#DEFINE "); emit(p,F("name"),CONTROL_NAME); if (F("value")) { put(p," "); E("value"); } break;
    case N_IfDef: case N_IfDefExp: case N_GridDirectionChoice: case N_DfmFormulaChoice:
        if (is_node(v,N_DfmFormulaChoice)) put(p,"\n");
        put(p,(is_node(v,N_IfDefExp) || svrf_boolean(F("expression_test"))) ? "#IFDEF_EXP " : svrf_boolean(F("negated")) ? "#IFNDEF " : "#IFDEF ");
        emit(p,F("name"),CONTROL_NAME);
        if (F("value")) { put(p," "); E("value"); }
        A("then_body","\n","\n",STATEMENT);
        if (svrf_count(F("else_body"))) { put(p,"\n#ELSE"); A("else_body","\n","\n",STATEMENT); }
        put(p,"\n#ENDIF"); A("rows","\n","\n",STATEMENT);
        if (is_node(v,N_DfmFormulaChoice)) put(p,"\n");
        break;
    case N_Include: put(p,svrf_boolean(F("preprocessor")) ? "#INCLUDE " : "INCLUDE "); emit(p,F("path"),QUOTE); break;
    case N_TvfScript: E("content"); break;
    case N_EncryptedBlock: {
        Str text=svrf_text(F("content"));
        E("directive"); put(p,"\n"); E("content");
        put(p,text.size && text.data[text.size-1]=='\r' ? "\r\n#ENDCRYPT" : "\n#ENDCRYPT"); break;
    }
    case N_LayerDef:
        put(p,"LAYER "); emit(p,F("name"),((const Atom *)F("name"))->quoted || equals(svrf_text(F("name")),"MAP") ||
            equals(svrf_text(F("name")),"RESOLUTION") || equals(svrf_text(F("name")),"DIRECTORY") ? QUOTE : NAME);
        A("numbers"," "," ",NAME); break;
    case N_LayerMap:
        put(p,"LAYER MAP ");
        if (svrf_typeof(F("gds_num"))==SVRF_ARRAY) A("gds_num",""," ",EMIT); else E("gds_num");
        put(p," "); E("map_type"); put(p," ");
        if (svrf_typeof(F("type_num"))==SVRF_ARRAY) A("type_num",""," ",EMIT); else E("type_num");
        put(p," "); E("internal_num");
        if (F("target_texttype")) { put(p," "); E("target_texttype"); }
        break;
    case N_VariableDef: put(p,"VARIABLE "); N("name"); if (svrf_boolean(F("environment"))) put(p," ENVIRONMENT"); else A("values"," "," ",EMIT); break;
    case N_DfmSpec: {
        const Word *name=lookup(svrf_text(F("name")));
        int quote=equals(svrf_text(F("kind")),"OPTIMIZE") || equals(svrf_text(F("variant")),"REDUNDANCY COUNT") ||
                  (!svrf_text(F("variant")).size && name && (name->flags&F_FILL_VARIANT));
        if (equals(svrf_text(F("kind")),"FILL") && (equals(svrf_text(F("variant")),"GUIDE") ||
            (!svrf_text(F("variant")).size && equals(svrf_text(F("name")),"GUIDE")))) quote=1;
        put(p,"DFM SPEC "); E("kind"); if (svrf_text(F("variant")).size) { put(p," "); E("variant"); }
        put(p," "); emit(p,F("name"),quote ? QUOTE : NAME);
        A("arguments"," "," ",EMIT); A("body","\n","\n",EMIT); break;
    }
    case N_LocalSvrf:
        put(p,"DFM SPEC SVRF "); N("name"); put(p," (");
        for (i=0;i<svrf_count(F("inputs"));i++) {
            l=svrf_at(F("inputs"),i); if (i) put(p," "); emit(p,svrf_at(l,0),NAME);
            if (svrf_boolean(svrf_at(l,1))) put(p,"(NODAL)");
        }
        put(p," : "); A("outputs",""," ",NAME); put(p,")");
        if (svrf_count(F("variables"))) {
            put(p," VARIABLES [");
            for (i=0;i<svrf_count(F("variables"));i++) {
                l=svrf_at(F("variables"),i); if (i) put(p," "); emit(p,svrf_at(l,0),NAME);
                if (svrf_at(l,1)) { put(p," = "); emit(p,svrf_at(l,1),EMIT); }
            }
            put(p,"]");
        }
        put(p,svrf_boolean(F("wrapped")) ? " [/*" : " ["); A("body","\n","\n",STATEMENT);
        put(p,svrf_boolean(F("wrapped")) ? "\n*/]" : "\n]"); if (svrf_boolean(F("center"))) put(p," CENTER");
        break;
    case N_DfmClause: {
        Str head=svrf_text(svrf_at(F("keywords"),0));
        if (svrf_count(F("arguments")) && (pattern_marker_parens(head) || equals(head,"XOR_MARKER") || equals(head,"PUZZLE_BOX_MARKER"))) {
            A("keywords",""," ",EMIT); put(p,"("); emit(p,svrf_at(F("arguments"),0),EMIT); put(p,")"); break;
        }
        int coordinates=equals(head,"POLYFILL") || equals(head,"RECTFILL") || equals(head,"ARRAYFILL") ||
                        equals(head,"STRETCHFILL") || equals(head,"OUTPUT");
        A("keywords",""," ",EMIT); A("arguments",svrf_count(F("keywords")) ? " " : ""," ",coordinates ? SCALAR_FIELD : EMIT); break;
    }
    case N_PatternMapEntry:
        E("pattern"); if (F("layout")) { put(p," ("); E("layout"); put(p,")"); } break;
    case N_CellFilter: E("kind"); A("arguments"," "," ",OPERAND); break;
    case N_DfmLayerDerivation: E("layer"); put(p,":"); E("kind"); break;
    case N_AnalyzeFormula:
        put(p,"["); E("expression"); put(p,"]"); A("constraints"," "," ",EMIT); break;
    case N_DfmPropertyDefinition:
        put(p,"["); E("name"); put(p," = "); E("expression"); put(p,"]");
        if (svrf_boolean(F("negated"))) put(p," !");
        A("constraints"," "," ",EMIT);
        if (svrf_boolean(F("absolute"))) {
            put(p," ABSOLUTE");
            if (F("tolerance")) { put(p," "); emit(p,F("tolerance"),OPERAND); }
        }
        break;
    case N_DfmSelectClause:
        put(p,"SELECT "); E("target"); if (svrf_boolean(F("nomulti"))) put(p," NOMULTI");
        A("properties"," "," ",EMIT); break;
    case N_SizeRestriction:
        E("kind"); put(p," "); emit(p,F("layer"),OPERAND);
        if (F("step")) { put(p," STEP "); emit(p,F("step"),OPERAND); }
        break;
    case N_DefectRadius:
        put(p,"S "); emit(p,F("value"),OPERAND); if (F("output")) put(p," OUTPUT"); break;
    case N_PathBreakCell:
        E("cell"); put(p,"("); A("nets",""," ",EMIT); put(p,")"); break;
    case N_RatioReport:
        put(p,svrf_boolean(F("only")) ? "RDB ONLY " : "RDB "); E("destination"); A("fields"," "," ",EMIT); break;
    case N_RatioInput:
        if (svrf_boolean(F("over"))) put(p,"OVER ");
        emit(p,F("layer"),OPERAND);
        if (F("scale")) { put(p," SCALE BY "); emit(p,F("scale"),OPERAND); }
        if (F("mode")) { put(p," "); E("mode"); }
        break;
    case N_RatioReportLayer:
        E("layer"); if (F("maximum")) { put(p," MAXIMUM "); emit(p,F("maximum"),OPERAND); } break;
    case N_TransitionClause:
        E("kind"); A("arguments",F("kind") ? " " : ""," ",SCALAR_FIELD); break;
    case N_ReportWarningLimit:
        if (F("warning_type")) { E("warning_type"); put(p," "); }
        emit(p,F("maximum"),SCALAR_FIELD);
        if (F("max_labels")) { put(p," "); emit(p,F("max_labels"),SCALAR_FIELD); }
        break;
    case N_EnclosureSide:
        emit(p,F("spacing"),SCALAR_FIELD);
        if (F("metric")) { put(p," "); E("metric"); }
        break;
    case N_GeometryOption: case N_DensityDimensions: {
        int after=0;
        E("kind"); l=is_node(v,N_GeometryOption) ? F("arguments") : F("values");
        for (i=0;i<svrf_count(l);i++) {
            const V *val=svrf_at(l,i);
            int ctrl=is_node(val,N_IfDef) || is_node(val,N_IfDefExp);
            put(p,ctrl || after ? "\n" : " ");
            Str key=svrf_text(F("kind"));
            if (equals(key,"MAXIMUM WARNINGS") || equals(key,"INSIDE OF CELL")) emit(p,val,EMIT);
            else if (a.style==LAYOUT_OPTION && equals(key,"PREC") && !is_node(val,N_NumberLiteral)) {
                /* Bare names can start another option or the next filename. */
                put(p,"("); emit(p,val,EMIT); put(p,")");
            }
            else if (equals(key,"LOCATE") || equals(key,"IGNORE") ||
                (i+1==svrf_count(l) && is_node(val,N_UnaryOp) &&
                 (equals(key,"SPACE") || equals(key,"SPACEX") || equals(key,"SPACEY") || equals(key,"SPACEXY"))))
                grouped_layer(p,val);
            else emit(p,val,SCALAR_FIELD);
            after=ctrl;
        }
        if (after) put(p,"\n");
        break;
    }
    case N_DensityReport: E("kind"); put(p,svrf_boolean(F("only")) ? " ONLY " : " "); E("destination"); break;
    case N_DensityFile: put(p,"FILE "); if (F("parameter_block")) E("parameter_block"); else E("inline_text"); break;
    case N_DensityOptions: A("modifiers",""," ",EMIT); break;
    case N_VoltageLayer:
        if (svrf_boolean(F("lower_priority"))) put(p,"> ");
        emit(p,F("layer"),OPERAND);
        if (F("mode")) { put(p," "); E("mode"); A("properties"," "," ",EMIT); }
        break;
    case N_VoltageParameters: {
        static const char *const keys[]={"net_layer","min_property","min_default","max_property","max_default","sync_property"};
        put(p,"DVPARAMS");
        for (i=0;i<sizeof keys/sizeof *keys;i++) { put(p," "); emit(p,F(keys[i]),OPERAND); }
        A("constraints"," "," ",EMIT); break;
    }
    case N_VoltageOption: E("kind"); A("arguments"," "," ",OPERAND); break;
    case N_RdbDestination:
        if (F("value")) emit(p,F("value"),QUOTE); else E("kind");
        break;
    case N_RdbDefLayerMap:
        put(p,"LAYERMAP "); E("output"); put(p," "); E("object_type");
        if (F("mask")) { put(p,":"); E("mask"); } put(p," "); E("layer"); break;
    case N_RdbDefPoint:
        put(p,"("); E("x"); put(p," "); E("y"); put(p,")"); break;
    case N_RdbAsciiTemplate:
        if (equals(svrf_text(F("kind")),"FILE")) { put(p,"FILE "); emit(p,F("value"),QUOTE); }
        else E("value");
        break;
    case N_RdbAsciiSpec:
        if (svrf_count(F("priority"))) { A("priority","PRIORITY "," ",EMIT); put(p," "); }
        if (svrf_boolean(F("dbu"))) put(p,"DBU ");
        put(p,"FORMAT "); E("template");
        for (i=0;i<svrf_count(F("layers"));i++) { put(p," "); grouped_layer(p,svrf_at(F("layers"),i)); }
        put(p," ;"); break;
    case N_RdbLayoutHeader: put(p,"DFM RDB "); E("format"); put(p," "); E("destination"); break;
    case N_RdbLayoutChoice: E("selector"); break;
    case N_RdbLayerMapping:
        grouped_layer(p,F("layer"));
        if (F("number")) { put(p," "); E("number"); }
        if (F("datatype")) { put(p," "); E("datatype"); }
        break;
    case N_PercLoad: put(p,"PERC LOAD "); N("function"); A("body","\n","\n",EMIT); break;
    case N_PercGroup: put(p,"("); A("items",""," ",EMIT); put(p,")"); break;
    case N_DatabaseSelection: put(p,"["); A("options",""," ",EMIT); put(p,"]"); break;
    case N_DatabaseAnnotation: put(p,"ANNOTATE ["); E("name"); put(p," = "); E("value"); put(p,"]"); break;
    case N_Directive: {
        NamedFields named=named_fields(F("keywords"));
        A("keywords",""," ",EMIT);
        if (erc_paths_head(v) && svrf_count(F("keywords"))==2) {
            for (i=0;i<svrf_count(F("arguments"));i++) {
                put(p," ");
                emit(p,svrf_at(F("arguments"),i),i ? EMIT : PATH_CONDITION);
            }
            break;
        }
        if (pex_fill_model_head(v)) { A("arguments"," "," ",OPERAND); break; }
        if (pex_temperature_head(v)) { A("arguments"," "," ",SCALAR_FIELD); break; }
        int contour=dfm_spec_contour_head(v);
        if (!contour && (is_lvs_reduce(v) || device_layer_head(v) || lvs_device_head(v) || typed_directive(v,NULL))) {
            A("arguments"," "," ",EMIT); break;
        }
        if (equals(svrf_text(svrf_at(F("keywords"),0)),"LITHO") && equals(svrf_text(svrf_at(F("keywords"),1)),"FILE")) {
            put(p," "); emit(p,svrf_field(svrf_at(F("arguments"),0),"value"),EMIT);
            put(p," "); emit(p,svrf_at(F("arguments"),1),EMIT); break;
        }
        int window=layout_window_head(v),text_kind=text_control_head(v);
        if (text_kind==TC_DEPTH) { A("arguments"," "," ",OPERAND); break; }
        if (contour || window==LW_WINDOW || window==LW_WINDEL || text_kind) {
            for (i=0;i<svrf_count(F("arguments"));i++) {
                l=svrf_at(F("arguments"),i); put(p," ");
                if (is_node(l,N_GeometryOption)) emit(p,l,EMIT);
                else grouped_layer(p,l);
            }
            break;
        }
        int control=result_control(v);
        if (typed_result_control(control)) {
            int after=0;
            for (i=0;i<svrf_count(F("arguments"));i++) {
                l=svrf_at(F("arguments"),i);
                int choice=is_control(l);
                put(p,after || choice || is_node(l,N_Include) ? "\n" : " "); emit(p,l,OPERAND); after=choice;
            }
            break;
        }
        int selection=selection_head(v);
        if (selection==SELECT_ERC) {
            size_t line=svrf_node_span(v).begin.line;
            for (i=0;i<svrf_count(F("arguments"));i++) {
                l=svrf_at(F("arguments"),i); Span span=svrf_node_span(l); int option=is_node(l,N_GeometryOption);
                put(p,option && span.begin.line!=line ? "\n" : " ");
                if (option && span.begin.line==line && span.end.line!=line)
                    put(p,equals(svrf_text(svrf_field(l,"kind")),"ABORT LVS") ? "ABORT\nLVS" : "SVDB\nONLY");
                else emit(p,l,EMIT);
            }
            break;
        }
        if (selection || cell_list_head(v) || window || preservation_head(v) || layout_edit_head(v)) { A("arguments"," "," ",EMIT); break; }
        if (equals(svrf_text(svrf_at(F("keywords"),0)),"TVF") && equals(svrf_text(svrf_at(F("keywords"),1)),"FUNCTION")) {
            for (i=0;i<svrf_count(F("arguments"));i++) {
                l=svrf_at(F("arguments"),i); put(p," ");
                emit(p,l,i+2==svrf_count(F("arguments")) ? (equals(svrf_text(l),"EDGE")||equals(svrf_text(l),"ERROR") ? QUOTE : NAME) : EMIT);
            }
            break;
        }
        for (i=0;i<svrf_count(F("arguments"));i++) {
            const V *arg=svrf_at(F("arguments"),i);
            put(p,is_node(arg,N_Include) ? "\n" : " ");
            if (!i && equals(svrf_text(svrf_at(F("keywords"),0)),"#UNDEFINE")) { emit(p,arg,CONTROL_NAME); continue; }
            if (svrf_typeof(arg)==SVRF_STRING && !((const Atom *)arg)->quoted) {
                Str val=svrf_text(arg);
                if (named || precision_head(F("keywords")) ||
                    (val.size>=2 && val.data[0]=='[' && val.data[val.size-1]==']')) { emit(p,arg,EMIT); continue; }
            }
            if (svrf_typeof(arg)==SVRF_NODE && !is_node(arg,N_Include) && !is_node(arg,N_UnaryOp) &&
                !is_node(arg,N_StringLiteral) && !is_node(arg,N_PercGroup) && !is_node(arg,N_OperationClause) &&
                !is_node(arg,N_DatabaseSelection) && !is_node(arg,N_DatabaseAnnotation)) {
                put(p,"("); emit(p,arg,EMIT); put(p,")");
            } else emit(p,arg,equals(svrf_text(svrf_at(F("keywords"),0)),"#PRAGMA") ? QUOTE : ARG);
        }
        if (F("property_block")) { put(p,"\n"); E("property_block"); }
        break;
    }
    case N_LayerAssignment: N("name"); put(p," = "); E("expression"); break;
    case N_RuleCheckBlock:
        N("name"); put(p," {");
        for (i=0;i<svrf_count(F("comments"));i++) { put(p,"\n  @ "); items(p,svrf_at(F("comments"),i),"","",COMMENT); }
        body(p,F("body"),"}",STATEMENT); break;
    case N_Connect:
        put(p,svrf_boolean(F("soft")) ? "SCONNECT" : "CONNECT"); A("layers"," "," ",CONNECT_NAME);
        if (F("via_layer")) { put(p," BY "); emit(p,F("via_layer"),CONNECT_NAME); }
        if (F("link_name")) { put(p," LINK "); emit(p,F("link_name"),QUOTE); }
        if (svrf_boolean(F("abut_also"))) put(p," ABUT ALSO");
        break;
    case N_Device: {
        size_t j;
        const V *element=F("device_type") ? F("device_type") : F("device_name");
        put(p,"DEVICE ");
        emit(p,element,equals(svrf_text(element),"LAYER") ? QUOTE : NAME);
        if (F("device_type")) { put(p,"("); N("device_name"); put(p,")"); }
        if (svrf_text(F("seed_layer")).size) { put(p," "); N("seed_layer"); }
        for (i=0;i<svrf_count(F("pins"));i++) {
            l=svrf_at(F("pins"),i); put(p," "); emit(p,svrf_at(l,0),NAME);
            if (svrf_at(l,1)) { put(p,"("); emit(p,svrf_at(l,1),NAME); put(p,")"); }
        }
        for (i=0;i<svrf_count(F("aux_layers"));i++) {
            put(p," <"); emit(p,svrf_at(F("aux_layers"),i),NAME); put(p,">");
        }
        for (i=0;i<svrf_count(F("swap_lists"));i++) {
            l=svrf_at(F("swap_lists"),i); put(p," (");
            if (svrf_typeof(svrf_at(l,0))==SVRF_ARRAY) {
                for (j=0;j<svrf_count(l);j++) {
                    put(p,j ? " [" : "["); items(p,svrf_at(l,j),""," ",NAME); put(p,"]");
                }
            } else items(p,l,""," ",NAME);
            put(p,")");
        }
        if (F("connection_mode")) { put(p," BY "); E("connection_mode"); }
        if (F("cmacro")) { put(p," CMACRO "); E("cmacro"); A("cmacro_args"," "," ",OPERAND); }
        for (i=0;i<svrf_count(F("netlist_options"));i++) {
            l=svrf_at(F("netlist_options"),i); put(p," NETLIST "); emit(p,svrf_at(l,0),EMIT); put(p," "); emit(p,svrf_at(l,1),NAME);
        }
        if (F("text_model_layer")) { put(p," TEXT MODEL LAYER "); N("text_model_layer"); }
        if (svrf_count(F("text_property_layers"))) { put(p," TEXT PROPERTY LAYER"); A("text_property_layers"," "," ",NAME); }
        if (F("signature")) {
            l=F("signature"); put(p," SIGNATURE ");
            if (svrf_at(l,0)) emit(p,svrf_at(l,0),QUOTE); else put(p,"?");
            items(p,svrf_at(l,1)," "," ",NAME);
        }
        if (F("template")) { put(p," TEMPLATE "); N("template"); }
        if (F("property_specification")) { put(p," "); E("property_specification"); }
        for (i=0;i<svrf_count(F("annotation_layers"));i++) {
            put(p," <"); emit(p,svrf_field(svrf_at(F("annotation_layers"),i),"name"),NAME); put(p,">");
        }
        l=F("annotation_program");
        if (l) {
            put(p," ");
            if (svrf_count(svrf_field(l,"properties")) || svrf_count(svrf_field(l,"body")) ||
                svrf_count(svrf_field(l,"controls"))) emit(p,l,EMIT);
            else put(p,"[]");
        }
        break;
    }
    case N_DeviceParameters: put(p,"["); A("values",""," ",EMIT); put(p,"]"); break;
    case N_DMacro: put(p,"DMACRO "); N("name"); A("params"," "," ",NAME); put(p," {"); body(p,F("body"),"}",STATEMENT); break;
    case N_MacroCall:
        E("kind"); put(p," "); N("name");
        if (equals(svrf_text(F("kind")),"FMACRO")) { put(p,"("); A("arguments",""," ",OPERAND); put(p,")"); }
        else A("arguments"," "," ",OPERAND);
        break;
    case N_MacroNumericArgument: put(p,"("); E("expression"); put(p,")"); break;
    case N_DeviceDebug:
        put(p,"DEBUG ");
        if (F("cell")) { put(p,"CELL="); E("cell"); put(p," "); }
        for (i=0;i<svrf_count(F("ranges"));i++) {
            l=svrf_at(F("ranges"),i);
            if (i) put(p,", ");
            emit(p,svrf_at(l,0),EMIT);
            if (svrf_at(l,1)) { put(p,"-"); emit(p,svrf_at(l,1),EMIT); }
        }
        break;
    case N_DeviceSelect:
        put(p,"SELECT ");
        for (i=0;i<svrf_count(F("layers"));i++) {
            if (i) put(p,", ");
            emit(p,svrf_field(svrf_at(F("layers"),i),"name"),NAME);
        }
        break;
    case N_PropertyBlock:
        put(p,"[");
        for (i=0;i<svrf_count(F("controls"));i++) { emit(p,svrf_at(F("controls"),i),EMIT); put(p,"\n"); }
        put(p,"PROPERTY "); A("properties","",", ",NAME); body(p,F("body"),"]",EMIT); break;
    case N_Group: put(p,"GROUP "); N("name"); A("members"," "," ",EMIT); break;
    case N_Attach: put(p,"ATTACH "); emit(p,F("layer"),CONNECT_NAME); put(p," "); emit(p,F("net"),CONNECT_NAME); break;
    case N_TraceProperty: put(p,"TRACE PROPERTY "); E("device"); A("args"," "," ",EMIT); break;
    case N_TraceName: E("name"); break;
    case N_DevicePinMapping: E("builtin_pin"); put(p,"="); E("user_pin"); break;
    case N_FilterProperty:
        E("property_name");
        if (F("parameter")) { put(p,"("); E("parameter"); put(p,")"); }
        A("constraints"," "," ",EMIT); break;
    case N_ReductionCheck:
        E("property_name");
        if (F("parameter")) { put(p,"("); E("parameter"); put(p,")"); }
        if (F("operator")) { put(p," "); E("operator"); }
        if (F("value")) { put(p," "); E("value"); }
        break;
    case N_LayoutInputFile: E("path"); A("options"," "," ",LAYOUT_OPTION); break;
    case N_DeviceSelector:
        E("component_type");
        if (F("component_subtype")) { put(p,"("); E("component_subtype"); put(p,")"); }
        break;
    case N_TraceField: {
        Str k=svrf_text(F("kind"));
        int positional=equals(k,"SOURCE") || equals(k,"LAYOUT") || equals(k,"TOLERANCE1") ||
            equals(k,"TOLERANCE2") || equals(k,"EXTRA") || equals(k,"COMPUTATION");
        if (!positional) E("kind");
        if (F("value")) {
            if (!positional) put(p," ");
            if (is_node(F("value"),N_VarRef)) emit(p,svrf_field(F("value"),"name"),EMIT);
            else E("value");
        }
        if (F("parameter")) { put(p,"("); E("parameter"); put(p,")"); }
        break;
    }
    case N_BinaryOp: {
        if (a.style==STATEMENT && equals(svrf_text(F("op")),"=")) {
            put(p,"["); emit(p,v,EMIT); put(p,"]"); break;
        }
        l=F("left"); r=F("right");
        Style first=a.style==STATEMENT && is_node(l,N_LayerRef) ? STATEMENT : OPERAND;
        if (equals(svrf_text(F("op")),"?:") && is_node(r,N_BinaryOp)) {
            const V *alt=svrf_field(r,"right");
            emit(p,l,first); put(p," ? "); emit(p,svrf_field(r,"left"),EMIT); put(p," : ");
            emit(p,alt,equals(svrf_text(svrf_field(alt,"op")),"?:") ? EMIT : OPERAND);
        } else if (equals(svrf_text(F("op")),"STAMP")) {
            put(p,"STAMP "); emit(p,l,OPERAND); if (r) { put(p," BY "); emit(p,r,OPERAND); }
        } else {
            Str op=svrf_text(F("op")); const Word *w=lookup(op);
            if (is_node(l,N_BinaryOp) && w && (w->flags&F_ARITHMETIC_BP) && equal(op,svrf_text(svrf_field(l,"op"))))
                first=a.style==STATEMENT ? STATEMENT : EMIT;
            emit(p,l,first);
            put(p," "); E("op"); if (r) { put(p," "); emit(p,r,OPERAND); }
        }
        break;
    }
    case N_UnaryOp:
        if (selection_scalar_measure(svrf_text(F("op")))) { E("op"); put(p,"("); E("operand"); put(p,")"); }
        else if (equals(svrf_text(F("op")),"NOT") && (selection_scalar_measure(svrf_text(svrf_field(F("operand"),"op"))) ||
                 (is_node(F("operand"),N_FuncCall) && selection_scalar_measure(svrf_text(svrf_field(F("operand"),"name")))))) {
            put(p,"NOT ("); E("operand"); put(p,")");
        } else { E("op"); put(p," "); emit(p,F("operand"),OPERAND); }
        break;
    case N_VarRef: put(p,"^"); E("name"); break;
    case N_LayerRef:
        /* A bare MASK at statement start is read as a directive. */
        if (a.style==STATEMENT && equals(svrf_text(F("name")),"MASK")) { put(p,"("); E("name"); put(p,")"); }
        else emit(p,F("name"),a.style==OPERAND || a.style==STATEMENT ? LAYER_NAME : EMIT);
        break;
    case N_NumberLiteral: E("value"); break;
    case N_LayoutTextEdit:
        put(p,"\"");
        emit(p,F("delimiter"),QUOTE_PART); emit(p,F("search"),QUOTE_PART);
        emit(p,F("delimiter"),QUOTE_PART); emit(p,F("replacement"),QUOTE_PART);
        emit(p,F("delimiter"),QUOTE_PART); emit(p,F("flags"),QUOTE_PART);
        put(p,"\""); break;
    case N_StringLiteral: emit(p,F("value"),QUOTE); break;
    case N_FuncCall: {
        const V *args=F("args"),*first=svrf_at(args,0),*second=svrf_at(args,1);
        int windows=equals(svrf_text(F("name")),"WINDOWS");
        E("name"); put(p,"(");
        if (windows && is_node(first,N_GeometryOption) && equals(svrf_text(svrf_field(first,"kind")),"WINDOW_ROW")) {
            for (i=0;i<svrf_count(args);i++) {
                put(p,i ? " <" : "<");
                items(p,svrf_field(svrf_at(args,i),"arguments"),""," ",EMIT);
                put(p,">");
            }
        } else if (windows && svrf_count(args)==2 && is_node(second,N_GeometryOption) &&
                   equals(svrf_text(svrf_field(second,"kind")),"DEFAULT")) {
            emit(p,first,EMIT); put(p," DEFAULT::"); emit(p,svrf_at(svrf_field(second,"arguments"),0),EMIT);
        } else A("args","",", ",EMIT);
        put(p,")"); break;
    }
    case N_BracketExpr: put(p,"["); A("items",""," ",EMIT); put(p,"]"); break;
    case N_EdgeDirectedLayer: {
        int positive=equals(svrf_text(F("mode")),"positive");
        put(p,positive ? "[" : "("); E("layer"); put(p,positive ? "]" : ")"); break;
    }
    case N_Constraint: E("op"); put(p," "); emit(p,F("value"),OPERAND); break;
    case N_ConstrainedExpr:
        if (is_node(F("expr"),N_BinaryOp) && equals(svrf_text(svrf_field(F("expr"),"op")),"=")) { put(p,"["); E("expr"); put(p,"]"); }
        else emit(p,F("expr"),a.style==STATEMENT ? STATEMENT : EMIT);
        A("constraints"," "," ",EMIT); A("modifiers"," "," ",MOD); break;
    case N_DRCOp: {
        Str op=svrf_text(F("op")); const Word *w=lookup(op);
        const V *args=F("operands");
        const V *ms=F("modifiers"),*dest=svrf_at(ms,0);
        if (equals(op,"DFM OR") || equals(op,"DFM OR EDGE")) {
            int edge=equals(op,"DFM OR EDGE");
            size_t prefix=dest && equals(svrf_text(svrf_field(dest,"kind")),"ONTO");
            E("op");
            if (prefix) { put(p," "); emit(p,dest,EMIT); }
            for (i=0;i<svrf_count(args);i++) {
                const V *arg=svrf_at(args,i);
                Str name=svrf_text(svrf_field(arg,"name"));
                int reserved=edge ? (equals(name,"BOTH") || equals(name,"CONFLICTS")) : dfm_or_keyword(name);
                if (signed_field(arg) || (is_node(arg,N_LayerRef) && reserved)) {
                    put(p," ("); emit(p,arg,EMIT); put(p,")");
                } else { put(p," "); grouped_layer(p,arg); }
            }
            for (i=prefix;i<svrf_count(ms);i++) { put(p," "); emit(p,svrf_at(ms,i),EMIT); }
            break;
        }
        if (equals(op,"DEVICE LAYER")) {
            E("op");
            for (i=0;i<svrf_count(ms);i++) {
                l=svrf_at(ms,i);
                put(p," ");
                if (is_node(l,N_PropertyBlock) && !svrf_count(svrf_field(l,"properties"))) put(p,"[]");
                else emit(p,l,EMIT);
            }
            break;
        }
        if (equals(op,"OFFGRID") || equals(op,"SNAP")) {
            E("op");
            for (i=0;i<svrf_count(args);i++) {
                const V *varg=svrf_at(args,i); int group=i && signed_field(varg);
                put(p,group ? " (" : " "); emit(p,varg,OPERAND); if (group) put(p,")");
            }
            A("modifiers"," "," ",EMIT); break;
        }
        if (equals(op,"PATHCHK")) {
            E("op");
            for (i=0;i<svrf_count(args);i++) { put(p," "); emit(p,svrf_at(args,i),i ? OPERAND : PATH_CONDITION); }
            A("modifiers"," "," ",EMIT); break;
        }
        if (is_node(dest,N_RdbDestination)||is_node(dest,N_RdbLayoutChoice)) {
            if (equals(op,"DFM RDB DEF")) {
                E("op"); put(p," "); emit(p,dest,EMIT); A("operands"," "," ",EMIT);
                for (size_t k=1;k<svrf_count(ms);k++) { put(p,"\n"); emit(p,svrf_at(ms,k),EMIT); }
                break;
            }
            if (equals(op,"DFM RDB ASCII")) {
                put(p,"DFM RDB ASCII OUTPUT FILE"); A("modifiers"," "," ",EMIT);
                put(p,"\nFORMAT SPECS"); A("operands","\n","\n",EMIT); put(p,"\nEND FORMAT SPECS"); break;
            }
            const char *sep=" ";
            if (is_node(dest,N_RdbLayoutChoice)||equals(op,"DFM RDB GDS")||equals(op,"DFM RDB OASIS")) {
                if (is_node(dest,N_RdbLayoutChoice)) sep="\n";
                else { E("op"); put(p," "); }
                for (i=0;i<svrf_count(args);i++) {
                    const V *varg=svrf_at(args,i);
                    if (is_node(varg,N_IfDef)||is_node(varg,N_IfDefExp)) sep="\n";
                }
                emit(p,dest,EMIT); A("operands",sep,sep,EMIT);
            } else {
                put(p,"DFM RDB "); grouped_layer(p,svrf_at(args,0));
                if (!equals(svrf_text(svrf_field(dest,"kind")),"INHERITED")) { put(p," "); emit(p,dest,EMIT); }
                if (equals(op,"DFM RDB CSG")) put(p," CSG");
                for (i=1;i<svrf_count(args);i++) { put(p," "); grouped_layer(p,svrf_at(args,i)); }
            }
            for (i=1;i<svrf_count(ms);i++) { put(p,sep); emit(p,svrf_at(ms,i),EMIT); }
            break;
        }
        if (equals(op,"PUSH") || equals(op,"EXTENT DRAWN")) {
            E("op");
            for (i=0;i<svrf_count(args);i++) { put(p," "); grouped_layer(p,svrf_at(args,i)); }
        } else if (equals(op,"OFFGRID DIRECTIONAL")) {
            E("op"); put(p," "); emit(p,svrf_at(args,0),OPERAND);
            put(p," INSIDE OF LAYER "); emit(p,svrf_at(args,1),OPERAND);
        } else if (selection_op_name(op)) {
            const V *src=svrf_at(args,0);
            E("op"); put(p," ");
            if (is_node(src,N_NumberLiteral) && signed_field(src)) { put(p,"("); emit(p,src,EMIT); put(p,")"); }
            else grouped_layer(p,src);
        } else if (svrf_count(args) && ((w && (w->flags&F_INFIX_BP) &&
            !(w->flags&(F_GENERIC_PREFIX_OPS|F_PREFIX_BOOLEAN_OPS)) &&
            !equals(op,"CUT") && !equals(op,"TOUCH") && !equals(op,"INSIDE") && !equals(op,"OUTSIDE")) ||
            equals(op,"NOT ENCLOSE RECTANGLE") || equals(op,"TOUCH EDGE") || equals(op,"COIN EDGE") || equals(op,"COINCIDENT EDGE"))) {
            emit(p,svrf_at(args,0),OPERAND); put(p," "); E("op");
            for (i=1;i<svrf_count(args);i++) { put(p," "); emit(p,svrf_at(args,i),OPERAND); }
        } else if (equals(op,"DFM SEGMENT")) {
            E("op");
            for (i=0;i<svrf_count(args);i++) {
                put(p," ");
                if (i) segment_scalar(p,svrf_at(args,i),i==2 ? SCALAR_FIELD : OPERAND);
                else emit(p,svrf_at(args,i),OPERAND);
            }
            for (i=0;i<svrf_count(ms);i++) {
                const V *option=svrf_at(ms,i);
                put(p," "); emit(p,svrf_field(option,"kind"),EMIT);
                put(p," "); segment_scalar(p,svrf_at(svrf_field(option,"arguments"),0),SCALAR_FIELD);
            }
            break;
        } else if (equals(op,"SIZE") && size_with_distance(v) && size_with_distance(svrf_at(args,0))) {
            /* The next distance BY closes the inner SIZE even after options. */
            E("op"); A("operands"," "," ",EMIT);
        } else if (equals(op,"DFM STRIPE")) {
            E("op");
            for (i=0;i<svrf_count(args);i++) {
                put(p," "); emit(p,svrf_at(args,i),i==2 ? SCALAR_FIELD : OPERAND);
            }
        } else { E("op"); if (equals(op,"DFM PATTERN MATCH")) put(p," UNMERGED");
            A("operands"," "," ",dimensional_op(op) ? DIM_INPUT : equals(op,"RECTANGLES") ? SCALAR_FIELD : OPERAND); }
        A("constraints"," "," ",EMIT);
        int after_choice=0;
        for (i=0;i<svrf_count(F("modifiers"));i++) {
            const V *m=svrf_at(F("modifiers"),i);
            int choice=is_node(m,N_IfDef)||is_node(m,N_IfDefExp);
            put(p,after_choice || choice || is_node(m,N_OperationClause) ? "\n" : " ");
            emit(p,m,equals(op,"DFM PROPERTY SELECT SECONDARY") || is_node(m,N_GeometryOption) || is_node(m,N_DfmPropertyDefinition) || is_node(m,N_TransitionClause) ? EMIT :
                 equals(op,"DFM PROPERTY")||(op.size>13 && equals(sub(op,0,13),"DFM PROPERTY ")) ? DFM_MOD : MOD);
            after_choice=choice && (voltage_variant(op) || equals(op,"DFM MEASURE") || equals(op,"TDDRC") || equals(op,"OFFGRID DIRECTIONAL"));
        }
        if (after_choice) put(p,"\n");
        break;
    }
    case N_IfExpr:
        put(p,"IF ("); E("condition"); put(p,") {"); body(p,F("then_body"),"}",STATEMENT);
        for (i=0;i<svrf_count(F("elseifs"));i++) {
            s=svrf_at(F("elseifs"),i); put(p,"\nELSE IF ("); emit(p,svrf_at(s,0),EMIT); put(p,") {"); body(p,svrf_at(s,1),"}",STATEMENT);
        }
        if (svrf_count(F("else_body"))) { put(p,"\nELSE {"); body(p,F("else_body"),"}",STATEMENT); }
        break;
    case N_ErrorNode: E("skipped_text"); break;
    default: p->failed=1; break;
    }
#undef F
#undef E
#undef N
#undef A
}
int svrf_write_svrf(FILE *f,const V *v) {
    Print p={0};
    if (!f || svrf_typeof(v)!=SVRF_NODE) return -1;
    p.f=f; emit(&p,v,EMIT);
    while (p.n && !p.failed) {
        size_t lo,hi;
        Action current=p.stack[--p.n]; lo=p.n;
        expand(&p,current);
        for (hi=p.n;hi>lo && --hi>lo;lo++) { Action t=p.stack[lo]; p.stack[lo]=p.stack[hi]; p.stack[hi]=t; }
    }
    free(p.stack); return p.failed ? -1 : 0;
}
