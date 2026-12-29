"""Source checks for single-input selections, including literal protected/TVF rows."""
import re
import path_length_anchors as path
import polygon_anchors as polygon
from selection_fields import fields

OPS = polygon.OPS | path.OPS
TAGS = tuple(OPS.values())
PROTECTED = re.compile(polygon.PROTECTED.pattern+"|"+path.PROTECTED.pattern,re.I | re.ASCII)


def actual(n):
    return fields(n,OPS)


def collect(out,row,tokens,end,T):
    polygon.collect(out,row,tokens,end,T)
    if len(row)>=4 and any(t.value=="LENGTH" for t in row):
        path.collect(out,row,tokens,end,T)
