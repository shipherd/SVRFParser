#include "measurement_fields.h"
#include "conditional_fields.h"
#include "pp_guards.h"

static const char *const keys[]={
#define SVDB(key,tail,full) key,
#include "svdb_fields.inc"
#undef SVDB
    NULL};
static const struct { const char *tail,*full; } flags[]={
#define SVDB(key,tail,full) {tail,full},
#include "svdb_fields.inc"
#undef SVDB
};

static size_t peek(const Parser *p,Parser *v) {
    *v=*p;
    if (p->limit==p->window.end) v->limit=p->window.ceiling;
    return nonl(v,p->i);
}
static void take_at(Parser *p,const Parser *v,size_t i) { claim_token(p,v,i); p->i=i+1; }
static int next_expression(const Parser *p,const Parser *v,size_t i) {
    if (i==p->i) return 0;
    if (infix_line(v,i)) return 1;
    size_t end=measure_atom_end(v,i);
    if (end==SIZE_MAX || end==i || end>=v->limit) return 0;
    return (at(v,end,"?") || at(v,end,"&&") || at(v,end,"||") || has(v,end,F_ARITHMETIC_BP|F_COMPARISON_SYMBOLS)) &&
           (v->t[end].a.byte!=v->t[end-1].b.byte || v->t[i].tag==T_NUM || at(v,i,"("));
}
static V *selector_name(Parser *p,const Parser *v,size_t i,int model) {
    if (!part(v,i) || field_definition(v,i)) return NULL;
    int quoted=v->t[i].tag==T_STR;
    size_t end=quoted ? i+1 : compact_field_end(v,i,0);
    if (!model && (next_expression(p,v,i) || (end==i+1 && v->t[i].tag==T_ID &&
        (i!=p->i || !at(v,end,"(")) && field_starts_statement(v,i)))) return NULL;
    if (model && i!=p->i && field_starts_statement(v,i) && !at(v,nonl(v,end),")")) return NULL;
    take_at(p,v,end-1);
    V *name=node(p->d,quoted ? N_StringLiteral : N_TraceName,range(v,i,end));
    field(name,quoted ? "value" : "name",strv(p->d,quoted ? spelling(v,i) : svrf_source(p->d,range(v,i,end))));
    return name;
}
static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    size_t end;
    if (!expression_head(p,op,&end)) end=op+1;
    size_t left=nonl(p,end),right=measure_atom_end(p,left);
    if (right>=p->limit || field_starts_statement(p,left)) return 0;
    if (at(p,op,"AND") && has(p,right,F_COMPARISON_SYMBOLS)) return 1;
    return measure_atom_end(p,right)!=SIZE_MAX &&
           !(has(p,right,F_MODIFIER_STARTERS) && !at(p,right+1,":") && !at(p,right+1,"::")) &&
           !field_definition(p,right) && !field_starts_statement(p,right);
}
static int postfix(const Parser *p,size_t op) {
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    size_t arg=nonl(p,op+1);
    if (at(p,arg,":") || at(p,arg,"::") ||
        (at(p,op+1,"/") && p->t[op].b.byte==p->t[op+1].a.byte)) return 0;
    if (has(p,op,F_MEASUREMENT_OPS) || at(p,op,"AND")) return has(p,arg,F_COMPARISON_SYMBOLS);
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) return has(p,nonl(p,arg+1),F_COMPARISON_SYMBOLS);
    if (at(p,op,"COPY")) return !can_expr(p,arg) || field_definition(p,arg) ||
        (arg>op+1 && (starts_line(p,arg) || op_start(p,arg)));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR) {
        size_t end=nonl(p,arg+1);
        if (end>=p->limit || p->t[end].tag==T_END || p->t[end].tag==T_PP || p->t[end].tag==T_AT ||
            at(p,end,"}") || field_definition(p,end)) return 1;
        size_t next=nonl(p,end+1);
        return p->t[end].tag==T_ID && !at(p,next,":") && !at(p,next,"::") &&
               (at(p,end,"MASK") ? manual_at(p,end,&next)!=NULL : field_starts_statement(p,end));
    }
    return 0;
}
static int svdb_boundary(const Parser *p,const Parser *v,size_t i,int directory) {
    static const char *const property[]={"PROPERTY",NULL};
    if (i>=v->limit || v->t[i].tag==T_END || v->t[i].tag==T_PP || v->t[i].tag==T_AT ||
        at(v,i,"}") || field_definition(v,i)) return 1;
    if (at(v,i,"[")) return measure_key(v,nonl(v,i+1),property);
    if (v->t[i].tag==T_ID && compact_field_end(v,i,1)==i+1 && field_starts_statement(v,i)) return 1;
    if (!infix_line(v,i)) {
        if (directory && v->t[i].tag==T_NUM && compact_field_end(v,i,1)>i+1) return 0;
        return next_expression(p,v,i);
    }
    /* BY belongs to this command, including a malformed BY GATE. */
    size_t op=measure_atom_end(v,i);
    if (op>=v->limit || at(v,op,"BY") || field_definition(v,op)) return 0;
    if (postfix(v,op)) return 1;
    if (has(v,op,F_INFIX_BP) && !at(v,op+1,":") && !at(v,op+1,"::")) return !prefix_operation(v,op);
    return !field_starts_statement(v,op);
}
static void svdb_error(Parser *p,const Parser *v,size_t i,Str message) {
    size_t end=i;
    while (!svdb_boundary(p,v,end,0)) {
        if (at(v,end,"[")) {
            size_t close=closing_bracket(v,end);
            end=(close<v->limit ? close : end)+1;
        } else if (at(v,end,"(")) {
            size_t after=measure_atom_end(v,end);
            end=after==SIZE_MAX ? end+1 : after;
        } else end=compact_field_end(v,end,1);
        end=nonl(v,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,message);
}
static int svdb_key(const Parser *p,const Parser *v,size_t i,const char *const words[]) {
    int k=measure_key(v,i,words);
    return k && compact_field_end(v,i,1)==i+1 && !svdb_boundary(p,v,i,0) ? k : 0;
}
static V *flag(Parser *p,const Parser *v,size_t i) {
    int k=svdb_key(p,v,i,keys);
    if (!k) return NULL;
    take_at(p,v,i); const char *tail=flags[k-1].tail;
    if (*tail) {
        Parser view; size_t j=peek(p,&view); const char *words[]={tail,NULL};
        if (!svdb_key(p,&view,j,words))
            svdb_error(p,&view,j,join(p->d,join(p->d,lit(keys[k-1]),lit(" requires ")),lit(tail)));
        take_at(p,&view,j);
    }
    return measure_option(p,flags[k-1].full,list(p->d),i);
}
static V *guarded_flag(Parser *p,size_t i,void *ctx) { (void)ctx; return flag(p,p,i); }
void parse_pin_report(Parser *p,V *args,int kind) {
    Doc *d=p->d;
    Parser v; size_t i=peek(p,&v);
    if (kind==RC_SVDB) {
        if (svdb_boundary(p,&v,i,1)) return;
        if (v.t[i].tag==T_STR && !closed_quoted_field(raw(&v,i)))
            svdb_error(p,&v,i,lit("Unterminated SVDB directory name"));
        V *name=field_literal(p,NULL,1);
        if (!name) svdb_error(p,&v,i,lit("Expected an SVDB directory name"));
        add(d,args,measure_item(p,N_StringLiteral,"value",strv(d,svrf_text(name)),i));
        for (;;) {
            i=peek(p,&v);
            V *f=condition_open(&v,i) ? field_choice(p,&v,i,guarded_flag,NULL,NULL) : flag(p,&v,i);
            if (!f) break;
            add(d,args,f);
        }
        if (!svdb_boundary(p,&v,i,0)) svdb_error(p,&v,i,lit("Unexpected field after MASK SVDB DIRECTORY"));
        return;
    }
    static const char *const original[]={"ORIGINAL",NULL},*const subtype[]={"SUBTYPE",NULL};
    if (measure_key(&v,i,original)) {
        size_t j=nonl(&v,i+1);
        if (measure_key(&v,j,subtype)) {
            take_at(p,&v,j); add(d,args,measure_option(p,"ORIGINAL SUBTYPE",list(d),i));
        }
    }
    for (;;) {
        i=peek(p,&v);
        V *element=selector_name(p,&v,i,0);
        if (!element) {
            if ((at(&v,i,"(") || at(&v,i,")")) && !next_expression(p,&v,i))
                measure_issue(p,lit("Expected a PINSWAPPED element before parentheses"),i);
            break;
        }
        V *model=NULL; size_t j=peek(p,&v);
        if (at(&v,j,"(") && !next_expression(p,&v,j)) {
            take_at(p,&v,j); size_t k=peek(p,&v);
            model=selector_name(p,&v,k,1);
            if (!model) measure_issue(p,lit("Expected a PINSWAPPED model name"),k);
            k=peek(p,&v);
            if (!at(&v,k,")")) measure_issue(p,lit("Expected ) after PINSWAPPED model name"),k);
            take_at(p,&v,k);
        }
        V *n=node(d,N_DeviceSelector,range(p,i,p->i));
        field(n,"component_type",element); field(n,"component_subtype",model); add(d,args,n);
    }
}
static void issue(Doc *d,V *site,const char *code,const char *message) {
    diagnostic(d,code,lit(message),SVRF_ERROR,svrf_value_span(site));
}
static int missing_env_name(Str path) {
    for (size_t i=0;i<path.size;i++) {
        if (path.data[i]!='$' || (i && path.data[i-1]!='/')) continue;
        if (++i==path.size || path.data[i]=='/') return 1;
        if (path.data[i]!='{') continue;
        size_t start=++i;
        while (i<path.size && path.data[i]!='/' && path.data[i]!='}') i++;
        if (i==start || i==path.size || path.data[i]!='}') return 1;
    }
    return 0;
}
void validate_pin_report(Doc *d,V *n,int kind,PPIndex *guards,PPRegion *region) {
    V *args=get(n,"arguments"); size_t count=svrf_count(args);
    if (kind==RC_PINS) {
        size_t i=is_node(svrf_at(args,0),N_GeometryOption);
        if (i==count) issue(d,n,"semantic.directive.missing_argument","PINSWAPPED requires at least one device element");
        for (;i<count;i++) for (int model=0;model<2;model++) {
            V *s=get((V *)svrf_at(args,i),model ? "component_subtype" : "component_type");
            if (is_node(s,N_StringLiteral) && !svrf_text(get(s,"value")).size)
                issue(d,s,"semantic.directive.invalid_value","Expected a nonempty device name");
        }
        return;
    }
    V *dest=(V *)svrf_at(args,0);
    if (!dest) { issue(d,n,"semantic.directive.missing_argument","Expected an SVDB directory name"); return; }
    Str path=svrf_text(get(dest,"value"));
    if (!path.size) issue(d,dest,"semantic.directive.invalid_value","Expected a nonempty SVDB directory name");
    else if (missing_env_name(path))
        issue(d,dest,"semantic.directive.invalid_value","Expected an environment variable name in SVDB directory");
    PPPath *seen[4]={0}; PPFieldFrame first={NULL,args,1,region},*stack=&first; PPRegion *owner; V *f;
    while ((f=pp_next_field(guards,&stack,&owner))) {
        Str k=svrf_text(get(f,"kind"));
        int slot=equals(k,"PINLOC") ? 0 : equals(k,"NOPINLOC") ? 1 : equals(k,"XRC") ? 2 : equals(k,"XACT") ? 3 : -1;
        if (slot<0) continue;
        int level=pp_coverage(guards,seen[slot^1],owner);
        if (level) result_config_note(d,f,"semantic.svdb.conflict","Incompatible SVDB directory options",level==2);
        pp_remember(guards,seen+slot,owner);
    }
}
