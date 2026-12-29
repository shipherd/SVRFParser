#include "measurement_fields.h"

typedef struct { size_t at,next; Str text; int quoted; } ControlWord;
enum { K_NET=1,K_MODEL,K_NETLIST,K_FORMAT,K_RS,K_RX,K_LS,K_LX };
static const char *const keys[]={"NET:","MODEL:","NETLIST:","NETLIST_FORMAT:","R_LAYERS_SELECT:",
    "R_LAYERS_EXCLUDE:","L_LAYERS_SELECT:","L_LAYERS_EXCLUDE:",NULL};
static const char *const models[]={"RCCLK","RCCL","RCC","RCLK","RCL","RC","RLK","RL","R","C","Cg",NULL};
static const char *const formats[]={"DSPF","HSPICE","SPEF","SPECTRE","ELDO","CALIBREVIEW",NULL};
static const char *const names[]={"LAYOUTNAMES","SOURCENAMES","SOURCEBASED",NULL};
static const char *const scopes[]={"TOPLEVEL","RECURSIVE",NULL};

static int member(Str s,const char *const *table) {
    for (int k=0;table[k];k++) if (equals(s,table[k])) return k+1;
    return 0;
}
static ControlWord word(const Parser *p,size_t i,size_t stop) {
    i=nonl(p,i);
    if (i>=stop) return (ControlWord){stop,stop,lit(""),0};
    size_t j=i+1;
    while (j<stop && p->t[j].tag!=T_NL && p->t[j-1].b.byte==p->t[j].a.byte) j++;
    return (ControlWord){i,j,svrf_source(p->d,range(p,i,j)),j==i+1 && p->t[i].tag==T_STR};
}
static void issue_span(Parser *p,Span span,size_t end,const char *why) {
    p->i=end; p->recovery_stop=end; p->window.ceiling=p->limit; p->window.claimed=end;
    syntax_span(p,span,join(p->d,lit("PEX XACT CONTROL "),lit(why)));
}
static void issue(Parser *p,size_t i,size_t end,const char *why) {
    issue_span(p,range(p,i,i+(i<p->n-1)),end,why);
}
static void check_comments(Parser *p,size_t start,size_t end) {
    const unsigned char *src=(const unsigned char *)p->d->src;
    for (size_t i=start+1;i<end;i++) {
        Pos base=p->t[i-1].b;
        if (p->t[i-1].tag==T_NL && p->t[i-1].a.byte==base.byte) {
            const LiteralJoin *boundary=literal_join_at(p->d,base.byte);
            if (boundary) base=boundary->resume;
        }
        size_t a=base.byte,b=p->t[i].a.byte;
        if (a>=b) continue;
        while (a<b && (src[a]==' ' || src[a]=='\t' || src[a]=='\f' || src[a]=='\v')) a++;
        if (b-a>=2 && src[a]=='/' && (src[a+1]=='*' || (src[a+1]=='/' && p->t[i-1].tag!=T_NL))) {
            Pos begin=base; advance_position(src,&begin,a);
            Pos finish=begin; advance_position(src,&finish,a+2);
            issue_span(p,(Span){begin,finish},end,"accepts only whole-line // comments");
        }
    }
}
static int allowed(int extract,int prev,int key) {
    if (extract) {
        if (key==K_NET) return prev!=K_NET;
        if (key==K_MODEL) return prev==K_NET;
        if (key==K_RS || key==K_RX) return prev==K_MODEL;
        return (key==K_LS || key==K_LX) && (prev==K_MODEL || prev==K_RS || prev==K_RX);
    }
    if (key==K_MODEL) return !prev || prev==K_NET;
    if (key==K_NETLIST) return prev==K_MODEL || prev==K_FORMAT || prev==K_NET;
    if (key==K_FORMAT) return prev==K_NETLIST;
    return key==K_NET && (prev==K_MODEL || prev==K_NET || prev==K_FORMAT);
}
static int invalid_word(ControlWord w) {
    if (w.quoted) return 0;
    for (size_t j=0;j<w.text.size;j++) {
        if (strchr("[]{}\"",w.text.data[j])) return 1;
        if (w.text.data[j]==':') {
            if (j+1==w.text.size) return 1;
            Str prefix=sub(w.text,0,j+1);
            for (int k=0;keys[k];k++) if (raw_word_is(prefix,keys[k])) return 1;
        }
    }
    return 0;
}
static void arguments(Parser *p,int extract,int key,size_t begin,size_t stop,size_t field,size_t end) {
    ControlWord w=word(p,begin,stop);
    if (key==K_MODEL) {
        if (w.at==stop || word(p,w.next,stop).at!=stop || !(member(w.text,models)||(!extract && equals(w.text,"NONE"))))
            issue(p,w.at==stop ? field : w.at,end,"requires one valid MODEL value");
    } else if (key==K_NETLIST) {
        ControlWord second=word(p,w.next,stop);
        if (w.at==stop || second.at!=stop) issue(p,w.at==stop ? field : second.at,end,"requires one NETLIST filename");
    } else if (key==K_NET || key==K_FORMAT) {
        if (key==K_FORMAT) {
            if (!member(w.text,formats)) issue(p,w.at==stop ? field : w.at,end,"requires a valid NETLIST_FORMAT");
            w=word(p,w.next,stop);
        } else {
            if (w.at==stop || member(w.text,names) || member(w.text,scopes)) issue(p,field,end,"requires at least one net name");
            while (w.at<stop && !member(w.text,names) && !member(w.text,scopes)) w=word(p,w.next,stop);
        }
        if (member(w.text,names) && (key!=K_NET || !equals(w.text,"SOURCEBASED"))) w=word(p,w.next,stop);
        if (member(w.text,scopes)) w=word(p,w.next,stop);
        if (w.at!=stop) issue(p,w.at,end,"has invalid name or scope options");
    } else if (key==K_RS || key==K_RX) {
        while (w.at<stop && !equals(w.text,"VIA") && !equals(w.text,"VIANAME")) w=word(p,w.next,stop);
        while (w.at<stop) {
            if (!equals(w.text,"VIA")) issue(p,w.at,end,"requires VIA before VIANAME");
            size_t via=w.at;
            w=word(p,w.next,stop);
            for (int j=0;j<2;j++) {
                if (w.at==stop || equals(w.text,"VIA") || equals(w.text,"VIANAME")) issue(p,via,end,"requires two layers after VIA");
                w=word(p,w.next,stop);
            }
            if (equals(w.text,"VIANAME")) {
                size_t label=w.at; w=word(p,w.next,stop);
                if (w.at==stop || equals(w.text,"VIA") || equals(w.text,"VIANAME")) issue(p,label,end,"requires a via name");
                while (w.at<stop && !equals(w.text,"VIA") && !equals(w.text,"VIANAME")) w=word(p,w.next,stop);
            } else if (w.at<stop && !equals(w.text,"VIA")) issue(p,w.at,end,"requires VIA or VIANAME after a via layer pair");
        }
    }
}
static void check_body(Parser *p,size_t start,size_t end) {
    check_comments(p,start,end);
    size_t stop=end-1;
    ControlWord w=word(p,start+1,stop);
    int seen_extract=0;
    if (w.at==stop) issue(p,stop,end,"requires a control section");
    while (w.at<stop) {
        int extract=equals(w.text,"EXTRACT_CONTROL"),prev=0,have_target=0;
        if (!extract && !equals(w.text,"NETLIST_CONTROL")) issue(p,w.at,end,"requires a control section");
        if (extract && seen_extract) issue(p,w.at,end,"repeats EXTRACT_CONTROL");
        seen_extract|=extract; w=word(p,w.next,stop);
        if (!equals(w.text,"{")) issue(p,w.at,end,"requires a space-delimited {");
        w=word(p,w.next,stop);
        while (w.at<stop && !equals(w.text,"}")) {
            int key=member(w.text,keys);
            if (!key) issue(p,w.at,end,"requires an uppercase field followed immediately by :");
            if (!allowed(extract,prev,key)) issue(p,w.at,end,"has a misplaced field");
            size_t field=w.at,begin=w.next;
            w=word(p,begin,stop);
            while (w.at<stop && !member(w.text,keys) && !equals(w.text,"}")) {
                if (w.quoted && !closed_quoted_field(w.text)) issue(p,w.at,end,"has an unterminated quoted name");
                if (invalid_word(w)) issue(p,w.at,end,"requires space-delimited fields and quoted special names");
                w=word(p,w.next,stop);
            }
            arguments(p,extract,key,begin,w.at,field,end); prev=key; have_target|=key==K_FORMAT || key==K_NET;
        }
        if (w.at==stop) issue(p,stop,end,"requires a space-delimited }");
        if ((extract && (!prev || prev==K_NET)) || (!extract && (!have_target || prev==K_NETLIST)))
            issue(p,w.at,end,"has an incomplete control section");
        w=word(p,w.next,stop);
    }
}

/* Match the filename/operation distinction used by PEX PROBE FILE. */
static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t right=measure_atom_end(p,nonl(p,end));
    return right<p->limit && measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}

static int boundary(const Parser *p,size_t i,int operand) {
    static const char *const measures[]={"AREA","LENGTH","PERIMETER",NULL};
    static const char *const selections[]={"NET","WITH",NULL};
    if (i>=p->limit || p->t[i].tag==T_END || p->t[i].tag==T_PP || p->t[i].tag==T_AT || at(p,i,"}")) return 1;
    if (at(p,i,"(")) return infix_line(p,i);
    if (!part(p,i)) return 0;
    size_t stop=compact_field_end(p,i,1);
    if (at(p,stop-1,":") || at(p,stop-1,"::")) return 0;
    if (field_definition(p,i) || (p->t[i].tag==T_ID && stop==i+1 && field_starts_statement(p,i))) return 1;
    size_t op=name_end(p,i);
    if (measure_key(p,op,measures) && has(p,nonl(p,op+1),F_COMPARISON_SYMBOLS)) return 1;
    Parser view=*p;
    view.i=i;
    if (!next_layer_infix(&view)) {
        if (!measure_key(p,op,selections)) return 0;
        size_t end;
        const ExprHead *head=expression_head(p,op,&end);
        if (!head || head->kind==H_PRIMARY) return 0;
    }
    return !operand || !prefix_operation(p,op);
}

static size_t inline_stop(const Parser *p,size_t start) {
    /* A closed program owns directive-shaped names and rule-shaped sections. */
    size_t close=closing_bracket(p,start),braces=0,j=start+1;
    for (;j<p->limit && j!=close;j++) {
        if (p->t[j].tag==T_PP) break;
        if (at(p,j,"{")) braces++;
        else if (at(p,j,"}")) {
            if (!braces) break;
            braces--;
        } else if (close>=p->limit && boundary(p,j,1)) {
            Str token=raw(p,j);
            if (!(equals(token,"EXTRACT_CONTROL") || equals(token,"NETLIST_CONTROL")) ||
                !at(p,nonl(p,j+1),"{")) break;
        }
    }
    return j;
}

static void source_issue(Parser *p,size_t i,const char *why) {
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            end=inline_stop(p,end);
            if (!at(p,end,"]")) break;
            end++;
        } else end=compact_field_end(p,end,1);
        end=nonl(p,end);
    }
    issue(p,i,end,why);
}

void pex_xact_control(Parser *p,V *directive,size_t head_end) {
    Doc *d=p->d;
    V *args=get(directive,"arguments");
    p->i=head_end;
    size_t i=nonl(p,p->i);
    if (at(p,i,"FILE") && !field_definition(p,i)) {
        p->i=i+1; i=nonl(p,p->i);
        if (i<p->limit && p->t[i].tag==T_STR && !closed_quoted_field(raw(p,i)))
            source_issue(p,i,"has an unterminated filename");
        V *path=boundary(p,i,1) ? NULL : field_literal(p,NULL,1);
        if (!path) source_issue(p,i,"FILE requires a filename");
        V *name=node(d,N_StringLiteral,range(p,i,p->i)); field(name,"value",strv(d,svrf_text(path)));
        add(d,args,strv(d,lit("FILE"))); add(d,args,name);
    } else if (at(p,i,"[")) {
        size_t j=inline_stop(p,i);
        if (!at(p,j,"]")) source_issue(p,j,"requires ]");
        j++;
        p->i=j;
        check_body(p,i,j);
        Span span=range(p,i,j); V *body=node(d,N_OperationClause,span);
        field(body,"text",strv(d,verbatim_source(d,span))); add(d,args,body);
    } else source_issue(p,i,"requires FILE or [");
    i=nonl(p,p->i);
    if (!boundary(p,i,0)) source_issue(p,i,"accepts only one control source");
}
