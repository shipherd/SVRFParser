"""Source expectations for simple, complete device-property comparisons."""


def outside_groups(tokens, rows, T, *, brackets_only=False):
    """Only a matched group can hide a row; alternative branches can leave unmatched opens."""
    if not rows:
        return {}
    sites = sorted(rows)
    changes = [0] * (len(sites)+1)
    stack, visited = [], 0
    close = {"]":"["} if brackets_only else {")":"(", "]":"["}
    opens = set(close.values())
    for t in tokens:
        if visited < len(sites) and sites[visited] == t.offset:
            visited += 1
        if t.type != T.SYMBOL:
            continue
        if t.raw in opens:
            stack.append((t.raw, visited))
        elif t.raw in close and stack and stack[-1][0] == close[t.raw]:
            _, start = stack.pop()
            changes[start] += 1
            changes[visited] -= 1
    depth, out = 0, {}
    for i, offset in enumerate(sites):
        depth += changes[i]
        if not depth:
            out[offset] = rows[offset]
    return out


def protected_assignments(out, payload, T, commands):
    """Lex a promising plaintext payload once. Opaque data provides no evidence."""
    import directional_size_anchors as growth
    import extents_anchors as extents
    import width_anchors as width
    import neighbor_anchors as neighbor
    import single_layer_anchors as polygon
    import marker_anchors as marker
    import layout_extent_anchors as layout_extent
    import cell_list_anchors as cell_lists
    import stamp_direction_anchors as stamp_direction
    import fill_anchors as fill
    from property_anchors import collect as collect_property
    from svrf_parser.exceptions import LexerError
    from svrf_parser.lexer import Lexer
    from svrf_parser.tokens import rebase_tokens
    chain, extent = growth.PROTECTED.search(payload.raw), extents.PROTECTED.search(payload.raw)
    widths = width.PROTECTED.search(payload.raw)
    neighbors = neighbor.PROTECTED.search(payload.raw)
    polygons = polygon.PROTECTED.search(payload.raw)
    markers = marker.PROTECTED.search(payload.raw)
    layout = layout_extent.PROTECTED.search(payload.raw)
    drawn = layout_extent.DRAWN_PAYLOAD.search(payload.raw)
    lists = cell_lists.PROTECTED.search(payload.raw)
    stamps = stamp_direction.PROTECTED.search(payload.raw)
    fills = fill.PROTECTED.search(payload.raw)
    if not (chain or extent or widths or neighbors or polygons or markers or layout or drawn or lists or stamps or fills):
        return
    try:
        tokens = Lexer(payload.raw, _svrf_only=True).tokens()
    except LexerError:
        return
    rebase_tokens(tokens, payload.line, payload.col, payload.offset)
    rows, start = {}, 0
    for i, t in enumerate(tokens):
        if t.type in {T.NEWLINE, T.EOF}:
            if drawn and 2 <= i-start <= 9:
                layout_extent.collect_drawn(rows,tokens[start:i],tokens,i,T)
            if fills and i-start>=5:
                if tokens[start+2].value=="RECTANGLES":
                    fill.collect(rows,tokens[start:i],tokens,i,T)
                elif ([x.value for x in tokens[start+2:start+4]]==["DFM","PROPERTY"]
                      and tokens[start+4].value in {"SINGLETON","NET"}):
                    collect_property(rows,tokens[start:i],tokens,i,T,commands)
            if stamps and i-start>=6 and tokens[start+2].value in {"STAMP","DFM"}:
                stamp_direction.collect(rows,tokens[start:i],tokens,i,T)
            if lists and i-start>=4 and tokens[start].value in {"LAYOUT","PEX"}:
                cell_lists.collect(rows,tokens[start:i],tokens,i,T)
            if layout and i>start and (tokens[start].value=="EXTENT" or i-start>2 and tokens[start+2].value=="EXTENT"
                                       or i-start==9 and tokens[start+3].value=="EXTENT"):
                layout_extent.collect(rows,tokens[start:i],tokens,i,T)
            if markers and i-start in (8,10):
                marker.collect(rows, tokens[start:i], tokens, i, T)
            if polygons and i-start>=2:
                polygon.collect(rows, tokens[start:i], tokens, i, T)
            if i-start >= 4:
                if chain and tokens[start+2].raw == "(":
                    growth.collect(rows, tokens[start:i], tokens, i, T)
                if extent and tokens[start+2].value == "EXTENTS":
                    extents.collect(rows, tokens[start:i], tokens, i, T)
                if widths and tokens[start+3].value in {"WITH", "NOT"}:
                    width.collect(rows, tokens[start:i], tokens, i, T)
                if neighbors:
                    neighbor.collect(rows, tokens[start:i], tokens, i, T)
            start = i+1
    out.update(outside_groups(tokens, rows, T))


def collect(rows,line,tokens,end,T,next_commands):
    if (len(line)<5 or line[0].type!=T.IDENT or line[0].value!="TRACE"
            or line[1].type!=T.IDENT or line[1].value!="PROPERTY"):
        return
    while tokens[end].type==T.NEWLINE:
        end+=1
    following = tokens[end]
    if (following.type in (T.EOF,T.PREPROCESSOR) or following.raw=="}"
            or following.type==T.IDENT and following.value in next_commands
            or end+1<len(tokens) and tokens[end+1].raw in {"=","{"}):
        row = expected(line,T)
        if row is not None:
            rows[line[0].offset] = row


def literal_rows(text, T, next_commands):
    from collections import deque
    from text_filter_anchors import collect as collect_text
    from dfm_copy_anchors import collect as collect_dfm_copy
    from path_check_anchors import collect as collect_path
    from offgrid_anchors import collect as collect_offgrid
    from directional_anchors import collect as collect_directional
    from group_anchors import collect as collect_group
    from polyfill_anchors import collect as collect_polyfill
    from pitch_anchors import collect as collect_pitch
    from push_anchors import collect as collect_push
    from measurement_anchors import collect as collect_measurement
    from property_anchors import collect as collect_property
    from filename_anchors import collect as collect_filename
    from directional_size_anchors import collect as collect_growth
    from extents_anchors import collect as collect_extents
    from width_anchors import collect as collect_width
    from neighbor_anchors import collect as collect_neighbor
    from single_layer_anchors import collect as collect_polygon
    from marker_anchors import collect as collect_marker
    from layout_extent_anchors import collect as collect_layout_extent
    from cell_list_anchors import collect as collect_cell_lists
    from stamp_direction_anchors import collect as collect_stamp_direction
    from fill_anchors import collect as collect_fill
    from svrf_parser.lexer import Lexer
    from svrf_parser.tokens import rebase_tokens
    from svrf_parser.tvf import tvf_prefix
    tokens = []
    for kind, start, stop in tvf_prefix(text):
        if kind!="literal":
            break
        part = Lexer(text[start:stop],_svrf_only=True).tokens()
        rebase_tokens(part,1,1,start)  # Only original offsets are used by this oracle.
        if tokens:
            tokens[-1].type = T.NEWLINE  # Adjacent literal arguments can continue an SVRF statement.
        tokens.extend(part)
    rows, text_rows, payload_rows, line = {}, {}, {}, []
    recent=deque(maxlen=4)
    for i,t in enumerate(tokens):
        if t.type == T.ENCRYPTED:
            sites = {}
            protected_assignments(sites,t,T,next_commands)
            if sites:
                payload_rows[t.offset] = sites
        if t.type in (T.NEWLINE,T.EOF):
            collect_group(rows,text,line,tokens,i,T)
            collect_polyfill(rows,text,line,tokens,i,T)
            collect_pitch(rows,line,tokens,i,T)
            collect_growth(rows,line,tokens,i,T)
            collect_extents(rows,line,tokens,i,T)
            collect_width(rows,line,tokens,i,T)
            collect_neighbor(rows,line,tokens,i,T)
            collect_polygon(rows,line,tokens,i,T)
            collect_marker(rows,line,tokens,i,T)
            collect_layout_extent(rows,line,tokens,i,T)
            collect_cell_lists(rows,line,tokens,i,T)
            collect_stamp_direction(rows,line,tokens,i,T)
            collect_fill(rows,line,tokens,i,T)
            collect_push(rows,line,tokens,i,T)
            collect_measurement(rows,line,T)
            collect_property(rows,line,tokens,i,T,next_commands)
            collect_filename(rows,line,T)
            collect(rows,line,tokens,i,T,next_commands)
            collect_dfm_copy(rows,line,tokens,i,T)
            collect_path(rows,line,tokens,i,T,next_commands)
            collect_offgrid(rows,line,T)
            collect_directional(rows,line,tokens,i,recent,T)
            if line:
                recent.append(line)
            if any(t.value=="WITH" for t in line):
                j=i
                while j<len(tokens)-1 and tokens[j].type==T.NEWLINE:
                    j+=1
                collect_text(text_rows,line,tokens[j],tokens[j+1] if j+1<len(tokens) else None,T)
            line = []
        else:
            line.append(t)
    out = {**outside_groups(tokens,rows,T), **outside_groups(tokens,text_rows,T,brackets_only=True)}
    for sites in outside_groups(tokens,payload_rows,T).values():
        out.update(sites)
    return out


def expected(row, T):
    if len(row) < 5 or [t.value for t in row[:2]] != ["TRACE", "PROPERTY"] or row[2].type != T.IDENT:
        return
    i, device = 3, row[2].raw
    if len(row) > 5 and row[3].raw == "(" and row[4].type == T.IDENT and row[5].raw == ")":
        device += "(" + row[4].raw + ")"
        i = 6
    if not 2 <= len(row) - i <= 4:
        return
    items = []
    for t, role in zip(row[i:], ("SOURCE", "LAYOUT", "TOLERANCE1", "TOLERANCE2")):
        if t.type == T.IDENT and t.value not in {"NO","CELL","SCALE","UNITS","STRING","ABSOLUTE"}:
            typ, val = ("VarRef" if role.startswith("TOLERANCE") else "TraceName"), t.raw
        elif role in {"SOURCE","LAYOUT"} and t.type == T.STRING:
            typ, val = "StringLiteral", t.value
        elif role.startswith("TOLERANCE") and t.type == T.NUMBER:
            typ, val = "NumberLiteral", t.value
        else:
            return
        items.append((role,t.offset,t.end_offset,typ,val,t.offset,t.end_offset,None))
    return ("TraceProperty","trace",device,tuple(items),row[-1].end_offset)


def actual(n,native,end):
    def get(v,k):
        return v.get(k) if native else getattr(v,k,None)
    def span(v):
        s = v["span"] if native else v
        return get(s,"start_offset"),get(s,"end_offset")
    items = []
    for f in get(n,"args"):
        v = get(f,"value")
        if not v or not (isinstance(v,dict) if native else hasattr(v,"iter_fields")):
            return
        typ = v["type"] if native else type(v).__name__
        items.append((get(f,"kind"),*span(f),typ,get(v,"name") if typ in {"VarRef","TraceName"} else get(v,"value"),
                      *span(v),get(f,"parameter")))
    return ("TraceProperty","trace",get(n,"device"),tuple(items),end)
