#include "connectivity.h"
#include "layer_fields.h"
#include "typed_directives.h"

enum { BLACK_PORT=1, PRESERVE_PORTS };
enum { YES_KEY=1, NO_KEY, TRANSFORM_KEY, ALSO_KEY };
static const char *const options[]={"YES","NO","TRANSFORM","ALSO",NULL};
static const char *const expected[]={
    "Expected a port layer in LVS BLACK BOX PORT",
    "Expected a text layer name in LVS BLACK BOX PORT",
    "Expected an interconnect layer in LVS BLACK BOX PORT"
};

int lvs_box_ports_head(const V *n) {
    const V *keys=svrf_field(n,"keywords");
    if (svrf_count(keys)!=4 || !equals(svrf_text(svrf_at(keys,0)),"LVS") ||
        !equals(svrf_text(svrf_at(keys,2)),"BOX")) return 0;
    Str second=svrf_text(svrf_at(keys,1)),last=svrf_text(svrf_at(keys,3));
    if (equals(second,"BLACK") && equals(last,"PORT")) return BLACK_PORT;
    if (equals(second,"PRESERVE") && equals(last,"PORTS")) return PRESERVE_PORTS;
    return 0;
}

static int separator(const Parser *p,size_t i) {
    return at(p,i,":") || at(p,i,"::");
}

static size_t port_name_end(const Parser *p,size_t i) {
    /* A qualifier may start a new line, but must not borrow the next line's name. */
    size_t end=layer_field_end(p,i),sep;
    while (separator(p,sep=nonl(p,end))) {
        if (sep==end || !part(p,sep+1)) return sep;
        end=layer_field_end(p,sep+1);
    }
    return end;
}

static int prefix_operation(const Parser *p,size_t op) {
    if (!field_starts_statement(p,op)) return 0;
    /* Count operands after the entire head, not after the first word of NOT INTERACT. */
    size_t end;
    const ExprHead *head=expression_head(p,op,&end);
    size_t left=nonl(p,head ? end : op+1);
    if (at(p,op,"NOT") && has(p,left,F_PREFIX_BOOLEAN_OPS) && !separator(p,left+1) &&
        !field_definition(p,left)) left=nonl(p,left+1);
    size_t right=measure_atom_end(p,left);
    if (right>=p->limit || (right==left+1 && field_starts_statement(p,left))) return 0;
    int comparison=has(p,nonl(p,right),F_COMPARISON_SYMBOLS);
    if (head && (head->kind==H_SELECTION || head->kind==H_WIDTH)) return comparison;
    if (at(p,op,"AND") && comparison) return 1;
    end=measure_atom_end(p,right);
    return end!=SIZE_MAX && !field_definition(p,right) &&
           (end>right+1 || (!field_starts_statement(p,right) && !has(p,right,F_MODIFIER_STARTERS)));
}

static int boundary(const Parser *p,size_t i,int last) {
    if (part(p,i)) {
        size_t end=port_name_end(p,i);
        if (separator(p,end)) return 0;
        if (field_definition(p,i) || (end==i+1 && p->t[i].tag==T_ID && field_starts_statement(p,i)))
            return 1;
        Parser view=*p;
        view.i=i;
        if (next_layer_infix(&view)) return !last || !prefix_operation(p,end);
    } else if (layer_field_boundary(p,i,0)) return 1;

    /* A postfix operation can start with a layer even without an infix RHS. */
    size_t op=measure_atom_end(p,i);
    if (op>=p->limit || p->t[op].tag!=T_ID || field_definition(p,op)) return 0;
    size_t arg=nonl(p,op+1);
    if (separator(p,arg)) return 0;
    static const char *const by[]={"BY",NULL},*const width[]={"WIDTH",NULL};
    if (at(p,op,"SIZE")) return measure_key(p,arg,by);
    if (at(p,op,"COPY"))
        return !can_expr(p,arg) || field_definition(p,arg) || (arg>op+1 && starts_line(p,arg));
    if (at(p,op,"NET") && arg<p->limit && p->t[arg].tag==T_STR)
        return layer_field_boundary(p,nonl(p,arg+1),1);
    if (at(p,op,"WITH") && measure_key(p,arg,width)) arg=nonl(p,arg+1);
    else if (!has(p,op,F_MEASUREMENT_OPS) && !at(p,op,"AND")) return 0;
    return has(p,arg,F_COMPARISON_SYMBOLS);
}

static void bad_field(Parser *p,size_t i,const char *message) {
    p->window.ceiling=p->limit;
    if (at(p,i,"[") && closing_bracket(p,i)>=p->limit) {
        p->i=i;
        reject_bracket_field(p,lit("An LVS box port field"));
    }
    /* Stop at the same operation boundaries as the normal field reader. */
    size_t end=i;
    while (!boundary(p,end,1)) {
        if (at(p,end,"[")) {
            size_t close=closing_bracket(p,end);
            end=(close<p->limit ? close : end)+1;
        } else if (part(p,end)) end=port_name_end(p,end);
        else {
            size_t stop=measure_atom_end(p,end);
            end=stop==SIZE_MAX ? end+1 : stop;
        }
        end=nonl(p,end);
    }
    p->window.claimed=p->recovery_stop=end;
    syntax_at(p,i,lit(message));
}

static void layers(Parser *p,V *args) {
    Doc *d=p->d;
    d->semantic_features|=NEED_SELECTION_LAYER_KIND;
    for (size_t index=0;index<3;index++) {
        size_t i=nonl(p,p->i),end=i+1;
        if (i>=p->limit) break;
        Tag tag=p->t[i].tag;
        /* Only the last field can immediately precede a complete prefix operation. */
        if (boundary(p,i,index==2)) break;
        if (tag==T_ID || tag==T_STR) {
            end=port_name_end(p,i);
            if (separator(p,end)) bad_field(p,end,"Expected a qualified layer name");
            for (size_t j=i;j<end;j++) {
                Str word=raw(p,j);
                if (p->t[j].tag==T_STR && !closed_quoted_field(word))
                    bad_field(p,j,"Unterminated layer name");
                if (p->t[j].tag==T_ID && memchr(word.data,'?',word.size))
                    bad_field(p,j,"Quote wildcard layer names");
            }
            int quoted=tag==T_STR && end==i+1;
            Str id=pack(p,i,end,0,1,1);
            V *value=quoted ? strv(d,id) : spelled_str(d,id,pack(p,i,end,0,0,0),range(p,i,end),0);
            p->i=end;
            add(d,args,measure_item(p,quoted ? N_StringLiteral : N_LayerRef,quoted ? "value" : "name",value,i));
        } else if (index!=1 && (tag==T_NUM || ((at(p,i,"-") || at(p,i,"+")) &&
                                               end<p->limit && p->t[end].tag==T_NUM))) {
            if (tag!=T_NUM) end++;
            Str digits=raw(p,end-1);
            if (at(p,i,"-")) digits=join(d,lit("-"),digits);
            p->i=end;
            add(d,args,measure_item(p,N_NumberLiteral,"value",numv(d,digits),i));
        } else bad_field(p,i,expected[index]);
    }
}

static int option_key(const Parser *p,size_t i) {
    int key=measure_key(p,i,options);
    return key && !separator(p,nonl(p,i+1)) ? key : 0;
}

static void preserve(Parser *p,V *args) {
    size_t i=nonl(p,p->i);
    int key=option_key(p,i);
    if ((key!=YES_KEY && key!=NO_KEY) || boundary(p,i,1))
        bad_field(p,i,"Expected YES or NO in LVS PRESERVE BOX PORTS");
    p->i=i+1;
    add(p->d,args,measure_option(p,options[key-1],list(p->d),i));
    i=nonl(p,p->i);
    if (key==YES_KEY && option_key(p,i)==TRANSFORM_KEY && !boundary(p,i,0)) {
        size_t j=nonl(p,i+1);
        if (option_key(p,j)!=ALSO_KEY || boundary(p,j,1))
            bad_field(p,j,"Expected ALSO after TRANSFORM");
        p->i=j+1;
        add(p->d,args,measure_option(p,"TRANSFORM ALSO",list(p->d),i));
    }
}

void parse_lvs_box_ports(Parser *p,V *n,int kind,const char *command) {
    (void)command;
    V *args=get(n,"arguments");
    if (kind==BLACK_PORT) layers(p,args);
    else preserve(p,args);
    size_t i=nonl(p,p->i);
    if (!boundary(p,i,kind==PRESERVE_PORTS))
        bad_field(p,i,kind==BLACK_PORT ? "Unexpected field in LVS BLACK BOX PORT" :
                                         "Unexpected field in LVS PRESERVE BOX PORTS");
}

void validate_lvs_box_ports(Doc *d,V *n,int kind) {
    if (kind!=BLACK_PORT) return;
    const V *args=svrf_field(n,"arguments");
    if (svrf_count(args)<3) {
        diagnostic(d,"semantic.directive.missing_argument",lit("LVS BLACK BOX PORT requires three layers"),
                   SVRF_ERROR,svrf_node_span(n));
        return;
    }
    /* Reference, origin and polygon checks use the caller's active scope. */
    for (size_t i=0;i<3;i++) {
        V *layer=(V *)svrf_at(args,i);
        if (is_node(layer,N_NumberLiteral) && original_layer_number(d,layer)<0)
            diagnostic(d,"semantic.lvs_box.layer_number",lit("Original layer number must be an integer from 0 to 1048575"),
                       SVRF_ERROR,svrf_node_span(layer));
        if (is_node(layer,N_StringLiteral) && !svrf_text(get(layer,"value")).size)
            diagnostic(d,"semantic.lvs_box.name",lit("Expected a nonempty layer name"),SVRF_ERROR,svrf_node_span(layer));
    }
}

typedef struct Use {
    struct Use *next;
    PPRegion *region;
    V *node;
} Use;

typedef struct Target Target;
typedef struct MapBinding {
    struct MapBinding *next;
    PPRegion *owner;
    Target *source;
} MapBinding;

struct Target {
    PPPath *kind[2];
    MapBinding *bindings;
    size_t visited;
};

typedef struct {
    PPIndex *guards;
    PPPath *seen,*opaque;
    Use *uses,*maps,*locals;
    size_t target_limit,serial;
    ConnectLayers *links;
} Ports;

static void collect(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    if (!certain || !is_node(node,N_Directive)) return;
    Ports *ports=ctx;
    int kind=lvs_box_ports_head(node);
    if (kind==PRESERVE_PORTS) {
        int level=pp_coverage(ports->guards,ports->seen,region);
        if (level) result_config_note(d,node,"semantic.lvs_box.duplicate_preserve_ports",
                                      "LVS PRESERVE BOX PORTS may appear only once",level==2);
        pp_remember(ports->guards,&ports->seen,region);
    } else if (kind==BLACK_PORT && svrf_count(get(node,"arguments"))==3) {
        Use *use=alloc_mem(d,sizeof(*use));
        *use=(Use){ports->uses,region,node};
        ports->uses=use;
    }
}

static void aliases(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    Ports *ports=ctx;
    if (!certain || is_node(node,N_Include) || is_node(node,N_MacroCall) || is_node(node,N_ErrorNode) ||
        is_node(node,N_EncryptedBlock) || is_node(node,N_TvfScript))
        pp_remember(ports->guards,&ports->opaque,region);
    else if (is_node(node,N_LayerDef)) {
        connect_layers_alias(ports->links,node,region);
        if (region!=pp_root(ports->guards) && svrf_count(get(node,"numbers"))==1) {
            Use *local=alloc_mem(d,sizeof(*local));
            *local=(Use){ports->locals,region,node};
            ports->locals=local;
            ports->target_limit+=2;
        }
    } else if (is_node(node,N_LayerAssignment)) connect_layers_copy(ports->links,node,region);
    else if (is_node(node,N_LayerMap)) {
        Use *map=alloc_mem(d,sizeof(*map));
        *map=(Use){ports->maps,region,node};
        ports->maps=map;
        ports->target_limit++;
    }
}

static void connections(Doc *d,V *node,PPRegion *region,int certain,void *ctx) {
    (void)d;
    if (!certain || !is_node(node,N_Connect)) return;
    Ports *ports=ctx;
    const V *args=get(node,"layers"),*via=get(node,"via_layer");
    /* Every participating layer is a donor for this query, even in SCONNECT. */
    for (size_t i=0;i<svrf_count(args);i++)
        connect_layers_input(ports->links,svrf_at(args,i),region,0,1);
    if (via) connect_layers_input(ports->links,via,region,0,1);
}

static size_t map_vertex(Doc *d,Ports *ports,const V *value) {
    Str name=svrf_text(value);
    V *key=svrf_typeof(value)==SVRF_NUMBER ? strv(d,layer_digits(name)) : quotedv(d,name);
    /* Reserve a vertex without donating connectivity. */
    connect_layers_input(ports->links,key,pp_root(ports->guards),1,0);
    return connect_layers_vertex(ports->links,key);
}

static Target *map_targets(Doc *d,Ports *ports) {
    if (!ports->maps) return NULL;
    Target *targets=alloc_array(d,ports->target_limit+1,sizeof(*targets));
    memset(targets,0,(ports->target_limit+1)*sizeof(*targets));
    for (Use *map=ports->maps;map;map=map->next) {
        V *number=get(map->node,"internal_num");
        Str digits=layer_digits(svrf_text(number));
        if (!digits.size || !in_layer_range(digits)) continue;
        size_t slot=map_vertex(d,ports,number);
        int text=equals(svrf_text(get(map->node,"map_type")),"TEXTTYPE");
        pp_remember(ports->guards,&targets[slot].kind[text],map->region);
    }
    /* Vertices already coalesce unconditional aliases. Retain guarded definitions
       in the direction of the original layer, without following COPY projections. */
    for (Use *u=ports->locals;u;u=u->next) {
        size_t dest=map_vertex(d,ports,get(u->node,"name"));
        size_t source=map_vertex(d,ports,svrf_at(get(u->node,"numbers"),0));
        if (!dest || !source || dest==source) continue;
        MapBinding *binding=alloc_mem(d,sizeof(*binding));
        *binding=(MapBinding){targets[dest].bindings,u->region,&targets[source]};
        targets[dest].bindings=binding;
    }
    return targets;
}

static Target *map_target(Target *t,PPRegion *region,PPRegion **choice,size_t serial) {
    while (t->visited!=serial) {
        if (t->kind[0] || t->kind[1]) return t;
        t->visited=serial;
        MapBinding *b=t->bindings;
        while (b && !pp_compatible(b->owner,region)) b=b->next;
        if (!b) return NULL;
        if (!pp_guaranteed(b->owner,region)) {
            *choice=b->owner;
            return NULL;
        }
        t=b->source;
    }
    return NULL;
}

typedef struct { int level[2]; } MapLevels;

static MapLevels map_levels(Ports *ports,Target *a,Target *b,PPRegion *region,unsigned *budget,unsigned depth) {
    PPRegion *choice=NULL;
    MapLevels result={0};
    Target *first=map_target(a,region,&choice,++ports->serial);
    if (first) {
        Target *second=map_target(b,region,&choice,++ports->serial);
        if (first==second) {
            for (int i=0;i<2;i++)
                result.level[i]=pp_coverage_excluding(ports->guards,first->kind[1-i],first->kind[i],region);
            return result;
        }
    }
    if (!choice || !*budget || depth==32) return result;
    /* Only split undecided declarations on the two operand paths. */
    (*budget)--;
    PPRegion arms[2];
    pp_split_query(region,choice,arms);
    result=map_levels(ports,a,b,&arms[0],budget,depth+1);
    MapLevels other=map_levels(ports,a,b,&arms[1],budget,depth+1);
    for (int i=0;i<2;i++) if (result.level[i]!=other.level[i]) result.level[i]=1;
    return result;
}

static void shared_map(Doc *d,Ports *ports,Target *targets,V *args,PPRegion *region) {
    V *port=(V *)svrf_at(args,0),*text=(V *)svrf_at(args,1);
    V *a=connect_layers_input_key(d,port),*b=connect_layers_input_key(d,text);
    if (!a || !b) return;
    size_t left=connect_layers_vertex(ports->links,a),right=connect_layers_vertex(ports->links,b);
    if (!left || !right || pp_reachable(ports->opaque,region)) return;
    unsigned budget=128;
    MapLevels levels=map_levels(ports,&targets[left],&targets[right],region,&budget,0);
    for (int i=0;i<2;i++) {
        int level=levels.level[i];
        if (level) result_config_note(d,i ? text : port,"semantic.lvs_box.shared_map",
            i ? "Shared port and text target requires a TEXTTYPE mapping" :
                "Shared port and text target requires a DATATYPE mapping",level==2);
    }
}

void check_lvs_box_ports(Doc *d,V *statements,PPIndex *guards,PPRegion *root) {
    Ports ports={.guards=guards};
    pp_visit_configuration(d,statements,guards,root,collect,&ports);
    if (!ports.uses) return;
    ports.links=connect_layers_new(d,guards);
    pp_visit_configuration(d,statements,guards,root,aliases,&ports);
    connect_layers_project(ports.links);
    pp_visit_configuration(d,statements,guards,root,connections,&ports);
    connect_layers_prepare(ports.links,ports.opaque,1);
    Target *targets=map_targets(d,&ports);
    for (Use *use=ports.uses;use;use=use->next) {
        V *args=get(use->node,"arguments");
        if (targets) shared_map(d,&ports,targets,args,use->region);
        V *layer=(V *)svrf_at(args,2);
        V *key=connect_layers_input_key(d,layer);
        if (!key) continue;
        int level=connect_layers_upper(ports.links,key,use->region);
        if (level<2) result_config_note(d,layer,
            level ? "semantic.lvs_box.conditional" : "semantic.lvs_box.not_connected",
            level ? "Interconnect layer is not connected on every branch" : "Interconnect layer requires CONNECT or SCONNECT",
            !level);
    }
}
