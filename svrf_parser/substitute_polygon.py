"""Prove simple-polygon violations on constant AREF substitute coordinates."""

from math import frexp, isfinite, ldexp
from sys import float_info


def _sign(x):
    return (x > 0) - (x < 0)


def _turn(a, b, c):
    x,y = a
    if x == b[0]:
        return -_sign(b[1]-y)*_sign(c[0]-x)
    if y == b[1]:
        return _sign(b[0]-x)*_sign(c[1]-y)
    left, right = (b[0]-x)*(c[1]-y), (b[1]-y)*(c[0]-x)
    det = left-right
    if abs(det) > max(float_info.min, 16*float_info.epsilon*(abs(left)+abs(right))):
        return _sign(det)
    # A common binary scale can turn many fine grids into small integers.
    # With at most 25 bits per coordinate the determinant is exact in binary64.
    coords = (*a,*b,*c)
    shift = 25-frexp(max(map(abs,coords)))[1]
    scaled = [ldexp(z,shift) for z in coords]
    if all(v.is_integer() and (v != 0 or z == 0) for v,z in zip(scaled,coords)):
        x,y,u,v,s,t = scaled
        return _sign((u-x)*(t-y)-(v-y)*(s-x))
    return None


def _inside(a, b, p):
    return all(min(lo,hi) <= x <= max(lo,hi) for lo,hi,x in zip(a,b,p))


def _intersects(a, b, c, d):
    s,t,u,v = _turn(a,b,c),_turn(a,b,d),_turn(c,d,a),_turn(c,d,b)
    if s == 0 and _inside(a,b,c) or t == 0 and _inside(a,b,d) or u == 0 and _inside(c,d,a) or v == 0 and _inside(c,d,b):
        return True
    return None not in (s,t,u,v) and s*t < 0 and u*v < 0


def invalid_ring(coords):
    if any(x is None or not isfinite(x) for x in coords):
        return False
    points = []
    for p in zip(coords[::2],coords[1::2]):
        if not points or p != points[-1]:
            points.append(p)
    if len(points)>1 and points[0] == points[-1]:
        points.pop()
    n = len(points)
    if n < 3 or len(set(points)) != n:
        return True
    axis = max(range(2),key=lambda k: max(p[k] for p in points)-min(p[k] for p in points))
    other = 1-axis
    edges = []
    for i,b in enumerate(points):
        a,c = points[i-1],points[(i+1)%n]
        if _turn(a,b,c) == 0 and not _inside(a,c,b):
            return True
        edges.append((min(b[axis],c[axis]),i,max(b[axis],c[axis]),min(b[other],c[other]),max(b[other],c[other])))
    edges.sort()
    # Limit only unproved edge comparisons, never infer an error on exhaustion.
    budget = 131072
    for k,(_,i,hi,lo2,hi2) in enumerate(edges):
        for j in range(k+1,n):
            low,idx,_,low2,high2 = edges[j]
            if low > hi:
                break
            if not budget:
                return False
            budget -= 1
            if low2 <= hi2 and lo2 <= high2 and abs(i-idx) not in (1,n-1) and _intersects(
                    points[i],points[(i+1)%n],points[idx],points[(idx+1)%n]):
                return True
    return False
