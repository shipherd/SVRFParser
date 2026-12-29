"""Independent field and source expectations for complete cell-list and cell-window rows."""
import re

PROTECTED = re.compile(r"^[ \t]*(?:LAYOUT|PEX)[ \t]+(?:CELL[ \t]+LIST|PRESERVE[ \t]+CELL[ \t]+LIST|WIN(?:DOW|DEL)[ \t]+(?:CELL|LAYER))\b",re.I|re.M|re.ASCII)
TAGS = {"cell_list_patterns","cell_list_layers","layout_preserve_list","pex_preserve_list","window_cell","windel_cell","window_layer","windel_layer"}
FLAGS = {"TEXTED","LVS_BOX_BLACK","LVS_BOX_REGULAR"}


def window_items(words, T, leaf, exclusion):
    # Single physical row, the documented clause order, and a simple scalar.
    # Leave compound expressions and ambiguous names to the parser tests.
    from svrf_parser.command_dictionary import FIRST_WORDS
    keys = {"LIST","HIER","PRESERVE","BY","PRIMARY","ORIGINAL","OCCUPIED","HALO","OVER"}
    reserved = keys | FIRST_WORDS
    i = 0
    result = []
    def at(word):
        return i < len(words) and words[i].type == T.IDENT and words[i].raw.upper() == word
    def name(layer=False):
        nonlocal i
        if (i == len(words) or words[i].type == T.IDENT and words[i].value in reserved
                or layer and words[i].type == T.NUMBER):
            return None
        value = leaf(words[i],layer)
        if value is not None: i += 1
        return value
    def option(kind,start,values):
        return kind,words[start].offset,words[i-1].end_offset,tuple(values)
    def halo():
        nonlocal i
        start = i
        i += 1
        over = at("OVER")
        if over and exclusion: return False
        i += over
        if i == len(words): return False
        t = words[i]
        if t.type == T.NUMBER:
            value = "NumberLiteral",t.value,t.offset,t.end_offset
            i += 1
        else:
            value = name(True)
            if value is None or value[0]!="LayerRef": return False
        result.append(option("HALO OVER" if over else "HALO",start,[value]))
        return True
    if at("LIST"):
        i += 1
        n = name()
        if n is None or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*",n[1]): return
        result.append(option("LIST",0,[n]))
    else:
        while (n := name()) is not None: result.append(n)
        if not result: return
    if not exclusion and at("HALO") and not halo(): return
    hier = exclusion and at("HIER")
    if hier:
        start = i
        i += 1
        keep = []
        if at("PRESERVE"):
            j = i
            i += 1
            layers = []
            while (n := name(True)) is not None: layers.append(n)
            if not layers: return
            keep.append(option("PRESERVE",j,layers))
        result.append(option("HIER",start,keep))
    if at("ORIGINAL"):
        start = i
        i += 1
        occupied = at("OCCUPIED")
        i += occupied
        result.append(option("ORIGINAL OCCUPIED" if occupied else "ORIGINAL",start,[]))
    elif at("BY"):
        if exclusion and not hier: return
        start = i
        i += 1
        if not at("LAYER"): return
        i += 1
        n = name(True)
        if n is None: return
        values = [n]
        if at("PRIMARY"):
            j = i
            i += 1
            values.append(option("PRIMARY",j,[]))
        result.append(option("BY LAYER",start,values))
    if exclusion and at("HALO") and not halo(): return
    return tuple(result) if i == len(words) else None


def collect(out,row,tokens,end,T):
    if len(row)<4 or row[0].type!=T.IDENT or row[0].value not in {"LAYOUT","PEX"}:
        return
    heads=tuple(t.value for t in row[:4])
    if heads[:3]==("LAYOUT","CELL","LIST"):
        head=heads[:3]
        tag="cell_list_patterns"
    elif heads[:3] in {("LAYOUT","WINDOW","CELL"),("LAYOUT","WINDEL","CELL")}:
        head=heads[:3]
        tag="window_cell" if head[1]=="WINDOW" else "windel_cell"
    elif heads[:3] in {("LAYOUT","WINDOW","LAYER"),("LAYOUT","WINDEL","LAYER")}:
        head=heads[:3]
        tag="window_layer" if head[1]=="WINDOW" else "windel_layer"
    elif heads[1:]==("PRESERVE","CELL","LIST"):
        head=heads
        tag="layout_preserve_list" if head[0]=="LAYOUT" else "pex_preserve_list"
    else:
        return
    if any(t.type!=T.IDENT for t in row[:len(head)]):
        return
    j=end
    while j<len(tokens) and tokens[j].type==T.NEWLINE:
        j+=1
    if j<len(tokens) and not (tokens[j].type in (T.EOF,T.PREPROCESSOR,T.RULE_COMMENT)
            or tokens[j].raw=="}" or j+1<len(tokens) and tokens[j+1].raw in {"=","{"}
            or tokens[j].type==T.IDENT and tokens[j].value in {"LAYOUT","LAYER","PEX","DRC","LVS","VARIABLE","SOURCE"}):
        return
    def leaf(t,layer=False):
        if t.type==T.STRING: return "StringLiteral",t.value,t.offset,t.end_offset
        if t.type in (T.IDENT,T.NUMBER): return "LayerRef",t.raw.upper() if layer else t.raw,t.offset,t.end_offset
    args=row[len(head):]
    if tag in {"window_layer","windel_layer"}:
        from svrf_parser.command_dictionary import FIRST_WORDS
        items=[]
        i=0
        while i<len(args):
            t=args[i];j=i+1
            while j+1<len(args) and args[j].raw in {":","::"} and args[j+1].type in {T.IDENT,T.NUMBER}:
                j+=2
            if j>i+1 and t.type==T.IDENT:
                item=("LayerRef","".join(x.raw.upper() for x in args[i:j]),t.offset,args[j-1].end_offset)
            elif t.type==T.NUMBER:
                item=("NumberLiteral",t.value,t.offset,t.end_offset)
            elif t.type==T.STRING or t.type==T.IDENT and t.value not in FIRST_WORDS:
                item=leaf(t,True)
            else: return
            items.append(item);i=j
        if items:
            out[row[0].offset]="Directive",tag,head,row[0].offset,row[-1].end_offset,tuple(items)
        return
    if tag in {"window_cell","windel_cell"}:
        items=window_items(args,T,leaf,tag=="windel_cell")
        if items:
            start=row[0].offset
            out[start]="Directive",tag,head,start,row[-1].end_offset,items
        return
    if not args or (name:=leaf(args[0])) is None:
        return
    items=[name]
    if len(head)==4:
        if len(args)!=1: return
    else:
        fields=args[1:]; j=0
        if len(fields)>=2 and all(t.type==T.IDENT for t in fields[:2]) and tuple(t.value for t in fields[:2])==("BY","LAYER"):
            j=2
            while j<len(fields) and not (fields[j].type==T.IDENT and fields[j].value in FLAGS):j+=1
            layers=tuple(leaf(t,True) for t in fields[2:j])
            if not layers or None in layers:return
            items.append(("BY LAYER",fields[0].offset,fields[j-1].end_offset,layers))
            tag="cell_list_layers"
        else:
            while j<len(fields) and not (fields[j].type==T.IDENT and fields[j].value in FLAGS):
                item=leaf(fields[j])
                if item is None or fields[j].type==T.IDENT and fields[j].value=="BY":return
                items.append(item);j+=1
            if j==0:return
        for t in fields[j:]:
            if t.type!=T.IDENT or t.value not in FLAGS:return
            items.append((t.value,t.offset,t.end_offset,()))
    start=row[0].offset
    out[start]="Directive",tag,head,start,row[-1].end_offset,tuple(items)


def actual(n,tag):
    def site(v):
        sp=v.get("span",v)
        return sp["start_offset"],sp["end_offset"]
    def item(v):
        if not isinstance(v,dict):return None
        if v["type"]=="GeometryOption":
            return v["kind"],*site(v),tuple(map(item,v["arguments"]))
        return v["type"],v.get("name",v.get("value")),*site(v)
    return "Directive",tag,tuple(n["keywords"]),*site(n),tuple(map(item,n["arguments"]))
