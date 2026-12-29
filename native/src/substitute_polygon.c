#include "result_files.h"
#include <float.h>
#include <math.h>

typedef struct { double x,y; } Point;
typedef struct { double lo,hi,lo2,hi2; size_t i; } Edge;
static int sign_of(double x) { return (x>0)-(x<0); }
static int turn(Point a,Point b,Point c) {
    if (a.x==b.x) return -sign_of(b.y-a.y)*sign_of(c.x-a.x);
    if (a.y==b.y) return sign_of(b.x-a.x)*sign_of(c.y-a.y);
    double l=(b.x-a.x)*(c.y-a.y),r=(b.y-a.y)*(c.x-a.x),det=l-r;
    if (fabs(det)>fmax(DBL_MIN,16*DBL_EPSILON*(fabs(l)+fabs(r)))) return sign_of(det);
    double v[6]={a.x,a.y,b.x,b.y,c.x,c.y},largest=0; int exponent;
    for (int i=0;i<6;i++) largest=fmax(largest,fabs(v[i]));
    (void)frexp(largest,&exponent);
    for (int i=0;i<6;i++) {
        double z=ldexp(v[i],25-exponent);
        if (trunc(z)!=z || (!z && v[i])) return 2; /* Unproved orientation. */
        v[i]=z;
    }
    return sign_of((v[2]-v[0])*(v[5]-v[1])-(v[3]-v[1])*(v[4]-v[0]));
}
static int inside(Point a,Point b,Point q) {
    return q.x>=fmin(a.x,b.x) && q.x<=fmax(a.x,b.x) && q.y>=fmin(a.y,b.y) && q.y<=fmax(a.y,b.y);
}
static int intersects(Point a,Point b,Point c,Point d) {
    int s=turn(a,b,c),t=turn(a,b,d),u=turn(c,d,a),v=turn(c,d,b);
    return (!s && inside(a,b,c)) || (!t && inside(a,b,d)) || (!u && inside(c,d,a)) || (!v && inside(c,d,b)) ||
           (s!=2 && t!=2 && u!=2 && v!=2 && s*t<0 && u*v<0);
}
static int points(const void *l,const void *r) {
    const Point *a=l,*b=r;
    return a->x!=b->x ? (a->x>b->x)-(a->x<b->x) : (a->y>b->y)-(a->y<b->y);
}
static int edges(const void *l,const void *r) {
    const Edge *a=l,*b=r;
    return a->lo!=b->lo ? (a->lo>b->lo)-(a->lo<b->lo) : (a->i>b->i)-(a->i<b->i);
}
static int invalid(Doc *d,const double *xy,size_t count) {
    Point *p=alloc_array(d,count,sizeof(*p)); size_t n=0;
    double xmin=xy[0],xmax=xmin,ymin=xy[1],ymax=ymin;
    for (size_t i=0;i<count;i++) {
        Point a={xy[2*i],xy[2*i+1]}; if (!n || points(p+n-1,&a)) p[n++]=a;
        xmin=fmin(xmin,a.x); xmax=fmax(xmax,a.x); ymin=fmin(ymin,a.y); ymax=fmax(ymax,a.y);
    }
    if (n>1 && !points(p,p+n-1)) n--;
    if (n<3) return 1;
    Point *sorted=alloc_array(d,n,sizeof(*sorted)); memcpy(sorted,p,n*sizeof(*p)); qsort(sorted,n,sizeof(*sorted),points);
    for (size_t i=1;i<n;i++) if (!points(sorted+i-1,sorted+i)) return 1;
    int along_y=ymax-ymin>xmax-xmin; Edge *e=alloc_array(d,n,sizeof(*e));
    for (size_t i=0;i<n;i++) {
        Point a=p[i ? i-1 : n-1],b=p[i],c=p[(i+1)%n];
        if (!turn(a,b,c) && !inside(a,c,b)) return 1;
        Edge x={fmin(b.x,c.x),fmax(b.x,c.x),fmin(b.y,c.y),fmax(b.y,c.y),i};
        e[i]=along_y ? (Edge){x.lo2,x.hi2,x.lo,x.hi,i} : x;
    }
    qsort(e,n,sizeof(*e),edges); unsigned budget=131072;
    for (size_t k=0;k<n;k++) for (size_t j=k+1;j<n && e[j].lo<=e[k].hi;j++) {
        if (!budget) return 0;
        budget--;
        size_t a=e[k].i,b=e[j].i,gap=a>b ? a-b : b-a;
        if (gap!=1 && gap!=n-1 && e[k].lo2<=e[j].hi2 && e[j].lo2<=e[k].hi2 &&
            intersects(p[a],p[(a+1)%n],p[b],p[(b+1)%n])) return 1;
    }
    return 0;
}
int invalid_substitute_ring(Doc *d,const double *xy,size_t n) {
    for (size_t i=0;i<n;i++) if (!isfinite(xy[i])) return 0;
    Mark scratch=arena_mark(d); int bad=invalid(d,xy,n/2); arena_reset(d,scratch); return bad;
}
