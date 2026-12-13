"""Editable slide shapes shared by the defense deck generators."""

from xml.sax.saxutils import escape as e, quoteattr as q


W=13.33333333; H=7.5
PUR='4B7036'; DEEP='2B4623'; GOLD='B88F4D'; DARK='202820'; MUTED='535C51'; SOFT='F4F7F1'; LINE='DDE5D8'; WHITE='FFFFFF'
def u(inch): return round(inch*914400)
class Layer:
    def __init__(self): self.parts=[]; self.id=10000
    def frame(self,x,y,w,h): return f'<a:xfrm><a:off x="{u(x)}" y="{u(y)}"/><a:ext cx="{u(w)}" cy="{u(h)}"/></a:xfrm>'
    def shape(self,x,y,w,h,body=None,fill=None,border=None):
        self.id += 1
        f= f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else '<a:noFill/>'
        l= f'<a:ln w="11000"><a:solidFill><a:srgbClr val="{border}"/></a:solidFill></a:ln>' if border else '<a:ln><a:noFill/></a:ln>'
        self.parts.append(f'<p:sp><p:nvSpPr><p:cNvPr id="{self.id}" name="Text or shape {self.id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>{self.frame(x,y,w,h)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{f}{l}</p:spPr>{body or ""}</p:sp>')
    def text(self,x,y,w,h,s,size=20,color=DARK,bold=False,align='l',vert='ctr'):
        ps=[]
        for v in s.split('\n'):
            ps.append(f'<a:p><a:pPr algn="{align}"><a:lnSpc><a:spcPct val="114000"/></a:lnSpc></a:pPr><a:r><a:rPr lang="zh-CN" sz="{round(size*100)}" b="{int(bold)}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:latin typeface="Microsoft YaHei"/><a:ea typeface="Microsoft YaHei"/></a:rPr><a:t>{e(v)}</a:t></a:r></a:p>')
        self.shape(x,y,w,h,'<p:txBody><a:bodyPr wrap="square" lIns="0" rIns="0" tIns="0" bIns="0" anchor="'+vert+'"><a:noAutofit/></a:bodyPr><a:lstStyle/>'+''.join(ps)+'</p:txBody>')
    def pic(self,x,y,w,h,rel,desc):
        self.id+=1
        self.parts.append(f'<p:pic><p:nvPicPr><p:cNvPr id="{self.id}" name="Thesis Figure" descr={q(desc)}/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="{rel}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr>{self.frame(x,y,w,h)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
    def card(self,x,y,w,h,k,heading,body,sz=19):
        self.shape(x,y,w,h,fill=SOFT,border=LINE)
        self.shape(x,y,.055,h,fill=PUR)
        self.text(x+.25,y+.17,w-.5,.28,k,13,PUR,True)
        self.text(x+.25,y+.55,w-.38,.45,heading,23,DEEP,True)
        self.text(x+.25,y+1.13,w-.37,h-1.29,body,sz-1,vert='t')
    def callout(self,s,y=6.15):
        self.shape(.78,y,11.77,.54,fill=SOFT)
        self.shape(.78,y,.05,.54,fill=GOLD)
        self.text(1.00,y+.035,11.35,.46,s,15,DEEP,True)
    def table(self,cols,rows,widths,y=2.08,rh=.66,highlight=(),size=16):
        x=.78; total=sum(widths)
        for i,row in enumerate([cols]+rows):
            self.shape(x,y+i*rh,total,rh,fill=PUR if i==0 else ('E6EEDF' if i in highlight else (SOFT if i%2 else WHITE)))
            if i: self.shape(x,y+(i+1)*rh-.012,total,.012,fill=LINE)
            for j,v in enumerate(row):
                a=x+sum(widths[:j]); align='l' if j==0 else 'ctr'
                self.text(a+.13,y+i*rh+.025,widths[j]-.26,rh-.05,v,size if i else 14,WHITE if not i else DARK,i==0 or i in highlight,align)
