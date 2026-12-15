"""Sparse orthogonal visibility search with a bend penalty and occupied-edge cost."""
from heapq import heappush, heappop
import math

def hits(a,b,r,pad=0):
    x,y,w,h=r
    x1,y1=x-pad,y-pad;x2,y2=x+w+pad,y+h+pad
    if a[0]==b[0]:
        return x1<a[0]<x2 and max(a[1],b[1])>y1 and min(a[1],b[1])<y2
    if a[1]==b[1]:
        return y1<a[1]<y2 and max(a[0],b[0])>x1 and min(a[0],b[0])<x2
    return True

def collapse(points):
    path=[]
    for p in points:
        if path and p==path[-1]:continue
        if len(path)>=2 and any(path[-2][i]==path[-1][i]==p[i] for i in (0,1)):path.pop()
        path.append(p)
    return path

def route(s,t,sd,td,boxes,frame,occupied=()):
    s,t=tuple(s),tuple(t)
    boxes=list(boxes)
    if len(boxes)>75:raise ValueError('Use explicit routing for dense drawings')
    X,Y,W,H=frame
    def free(a,b):return not any(hits(a,b,r) for r in boxes)
    def walk(clearance):
        step=clearance+2
        start=(s[0]+step*sd[0],s[1]+step*sd[1])
        goal=(t[0]+step*td[0],t[1]+step*td[1])
        vx={start[0],goal[0]};vy={start[1],goal[1]}
        if not free(s,start) or not free(goal,t):return
        for x,y,w,h in boxes:
            vx.update((x-clearance,x+w+clearance))
            vy.update((y-clearance,y+h+clearance))
        xx=sorted(x for x in vx if X<=x<=X+W);yy=sorted(y for y in vy if Y<=y<=Y+H)
        if any(a[0] not in xx or a[1] not in yy for a in (start,goal)):return
        src=(xx.index(start[0]),yy.index(start[1]),int(sd[1]!=0))
        todo=[(0,src)];cost={src:0};prev={};end=None
        while todo:
            value,state=heappop(todo)
            if cost[state]!=value:continue
            i,j,axis=state
            a=xx[i],yy[j]
            if a==goal:end=state;break
            for di,dj in ((1,0),(-1,0),(0,1),(0,-1)):
                k,l=i+di,j+dj
                if not (0<=k<len(xx) and 0<=l<len(yy)):continue
                b=xx[k],yy[l]
                if not free(a,b) or any(hits(a,b,r,clearance-.001) for r in boxes):continue
                ax=int(dj!=0);nei=k,l,ax
                v=value+math.dist(a,b)+(16 if axis!=ax else 0)
                for u,z in occupied:
                    if a[1-ax]==b[1-ax]==u[1-ax]==z[1-ax]:
                        overlap=min(max(a[ax],b[ax]),max(u[ax],z[ax]))-max(min(a[ax],b[ax]),min(u[ax],z[ax]))
                        if overlap>0:v+=80+overlap
                    elif min(a[ax],b[ax])<u[ax]<max(a[ax],b[ax]) and min(u[1-ax],z[1-ax])<a[1-ax]<max(u[1-ax],z[1-ax]):v+=18
                if v<cost.get(nei,math.inf):
                    cost[nei]=v;prev[nei]=state;heappush(todo,(v,nei))
        if end is None:return
        path=[t]
        while end is not None:
            path.append((xx[end[0]],yy[end[1]]));end=prev.get(end)
        return collapse([s]+path[::-1])
    for d in (25,13,7,2):
        points=walk(d)
        if points and len(points)>1 and all(free(a,b) for a,b in zip(points,points[1:])):return points
    raise ValueError('No clear orthogonal corridor. Separate objects, change anchors or enlarge canvas.')
