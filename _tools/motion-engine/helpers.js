// ================= shared helpers =================
function HL(parts,X,Y,s,times,q=0,al='left'){RL(parts,X,Y,{f:'S',s},tNow,0,0,.45,q,al,times);}
function A(p,q=0){return Math.min(1,p*2.5)*(1-eo(q));}
function card(X,Y,w,h,r=16,fill='#FFFFFF'){x.fillStyle=SAND;rr(X+8,Y+10,w,h,r);x.fill();x.fillStyle=fill;rr(X,Y,w,h,r);x.fill();x.strokeStyle=INK;x.lineWidth=2;rr(X,Y,w,h,r);x.stroke();}
function panel(X,Y,w,h,lab){x.fillStyle=SURF;rr(X,Y,w,h,18);x.fill();if(lab){x.fillStyle=COP;x.beginPath();x.arc(X+38,Y+44,7,0,7);x.fill();T(lab,X+56,Y+50,{f:'M',w:700,s:16,ls:3,c:'#FFFFFF'});x.fillStyle='#3A3A3A';x.fillRect(X,Y+80,w,1.5);}}
function mono(s,X,Y,p,q=0,c=MUT,al='left',sz=16){R(s,X,Y,{f:'M',w:700,s:sz,ls:3,c,al},p,q);}
function strike(X1,X2,Y,p,col=COP,lw=6){if(p<=0)return;x.fillStyle=col;x.fillRect(X1,Y-lw/2,(X2-X1)*eio(p),lw);}
function cross(X,Y,s,p,col=COP){if(p<=0)return;const e1=eo(P(p,0,.5)),e2=eo(P(p,.5,1));x.save();x.strokeStyle=col;x.lineWidth=10;x.lineCap='round';x.beginPath();
 x.moveTo(X-s,Y-s);x.lineTo(X-s+2*s*e1,Y-s+2*s*e1);if(e2>0){x.moveTo(X+s,Y-s);x.lineTo(X+s-2*s*e2,Y-s+2*s*e2);}x.stroke();x.restore();}
function person(X,Y,s,col=INK){x.fillStyle=col;x.beginPath();x.arc(X,Y-s*.55,s*.32,0,7);x.fill();x.beginPath();x.arc(X,Y+s*.5,s*.58,Math.PI,0);x.fill();}
function popS(t,a,d=.35){return eb(P(t,a-.05,a-.05+d));}
function cnt(v0,v1,t,a,b){return Math.round(lerp(v0,v1,eo(P(t,a,b))));}
function zipArc(A_,B_,p,lift=120,col=COP){if(p<=0||p>=1)return;const e=eio(p);const px=lerp(A_[0],B_[0],e),py=lerp(A_[1],B_[1],e)-Math.sin(e*Math.PI)*lift;
 x.save();x.strokeStyle=col;x.lineWidth=2;x.setLineDash([6,6]);x.beginPath();for(let i=0;i<=30;i++){const u=i/30*e;const qx=lerp(A_[0],B_[0],u),qy=lerp(A_[1],B_[1],u)-Math.sin(u*Math.PI)*lift;i?x.lineTo(qx,qy):x.moveTo(qx,qy);}x.stroke();x.restore();
 x.fillStyle=col;x.beginPath();x.arc(px,py,10,0,7);x.fill();}
function line(a,b,p,col=INK,lw=2,dash=false){if(p<=0)return;const e=eo(p);x.save();x.strokeStyle=col;x.lineWidth=lw;if(dash){x.setLineDash([8,8]);x.lineDashOffset=-tNow*30;}
 x.beginPath();x.moveTo(a[0],a[1]);x.lineTo(lerp(a[0],b[0],e),lerp(a[1],b[1],e));x.stroke();x.restore();}
function hatch(X,Y,w,h,col=COP){x.save();x.beginPath();x.rect(X,Y,w,h);x.clip();x.strokeStyle=col;x.lineWidth=3;const o=(tNow*30)%18;for(let i=-h-18;i<w+18;i+=18){x.beginPath();x.moveTo(X+i+o,Y+h);x.lineTo(X+i+o+h,Y);x.stroke();}x.restore();}
function spinner(X,Y,r,col=LAV){x.save();x.strokeStyle=col;x.lineWidth=4;x.lineCap='round';x.beginPath();x.arc(X,Y,r,tNow*6,tNow*6+4.2);x.stroke();x.restore();}
function textTile(lab,name,X,Y,w,h,ns=46){card(X,Y,w,h);T(lab,X+32,Y+48,{f:'M',w:700,s:14,ls:3,c:MUT});T(name,X+32,Y+h-36,{f:'J',w:700,s:ns});}
// browser chrome + local 1440x810 content
function browser(X,Y,w,fn,url='your-store.com'){const bar=Math.round(w*.034)+6;const ch=w*9/16;const Hh=ch+bar;
 x.fillStyle=SAND;rr(X+10,Y+12,w,Hh,14);x.fill();x.fillStyle='#FFFFFF';rr(X,Y,w,Hh,14);x.fill();
 x.save();rr(X,Y,w,Hh,14);x.clip();x.translate(X,Y+bar);x.scale(w/1440,w/1440);fn();x.restore();
 x.fillStyle=SAND;x.fillRect(X,Y+bar-1,w,1.5);for(let i=0;i<3;i++){x.fillStyle=i==0?COP:SAND;x.beginPath();x.arc(X+bar*.55+i*bar*.42,Y+bar/2,bar*.13,0,7);x.fill();}
 const us=Math.max(9,bar*.34);const uo={f:'M',s:us,c:MUT};const uw=TW(url,uo)+us*3;x.fillStyle=CREAM;rr(X+w/2-uw/2,Y+bar*.2,uw,bar*.6,bar*.3);x.fill();T(url,X+w/2,Y+bar*.5+us*.36,Object.assign({al:'center'},uo));
 x.strokeStyle=INK;x.lineWidth=2;rr(X,Y,w,Hh,14);x.stroke();return Hh;}
function blk(r,col,rad=8){x.fillStyle=col;rr(r[0],r[1],r[2],r[3],rad);x.fill();}
function goodSite(d=1){x.fillStyle='#FFFFFF';x.fillRect(0,0,1440,810);
 x.fillStyle=mix('#EFEAE0',INK,d);x.fillRect(0,0,1440,72);blk([40,18,36,36],mix(SAND,COP,d));blk([90,29,200,14],mix('#DCD4C4','#FFFFFF',d),4);
 x.fillStyle='#FFFFFF';rr(520,18,520,36,18);x.fill();blk([1290,24,24,24],mix('#DCD4C4','#FFFFFF',d),12);blk([1340,24,24,24],mix('#DCD4C4',COP,d),12);
 x.fillStyle='#FFFFFF';x.fillRect(0,72,1440,46);x.fillStyle=SAND;x.fillRect(0,117,1440,2);for(let i=0;i<8;i++)blk([60+i*150,88,96,12],mix(SAND,MUT,d),6);
 blk([80,170,170,26],mix(SAND,COP,d*.6),13);blk([80,222,520,40],mix(SAND,INK,d),6);blk([80,274,400,40],mix(SAND,INK,d),6);
 [[80,340,480],[80,364,450],[80,388,330]].forEach(([X,Y,w])=>blk([X,Y,w,12],mix('#EEE8DC','#CFC6B6',d),6));
 blk([80,428,200,54],mix(SAND,COP,d),12);
 blk([720,160,640,320],mix('#EFE9DD',LAV,d),18);x.save();x.globalAlpha*=d;x.fillStyle=COP;x.beginPath();x.arc(1180,300,86,0,7);x.fill();x.fillStyle=CREAM;x.beginPath();x.arc(1060,380,54,0,7);x.fill();x.restore();
 for(let i=0;i<4;i++){const X=80+i*330,Y=520;x.fillStyle='#FFFFFF';rr(X,Y,310,262,14);x.fill();x.strokeStyle=SAND;x.lineWidth=2;rr(X,Y,310,262,14);x.stroke();
  blk([X+12,Y+12,286,150],mix('#EFE9DD',i%2?LAV:COP,d*.75),10);blk([X+16,Y+182,190,16],mix(SAND,INK,d),6);blk([X+16,Y+214,80,16],mix(SAND,COP,d),6);blk([X+196,Y+206,98,36],mix(SAND,INK,d),10);}}
function blandSite(){x.fillStyle='#F4F1EC';x.fillRect(0,0,1440,810);blk([60,40,300,40],'#DDD7CC');blk([60,140,1320,260],'#E6E1D8',6);
 for(let i=0;i<3;i++)blk([60+i*450,450,420,300],'#E6E1D8',6);x.strokeStyle='#D6D0C4';x.lineWidth=3;x.beginPath();x.moveTo(60,140);x.lineTo(1380,400);x.moveTo(1380,140);x.lineTo(60,400);x.stroke();}
function quirkySite(t){x.fillStyle='#F2EFEA';x.fillRect(0,0,1440,810);
 [[260,250,170],[760,180,110],[1150,330,200],[520,600,140],[1000,650,90]].forEach(([X,Y,r],i)=>{x.save();x.translate(X+Math.sin(t*1.3+i)*8,Y+Math.cos(t+i)*8);x.rotate(t*.3*(i%2?1:-1));
  x.fillStyle=['#E1DBD0','#D8D1C4','#E6DECF'][i%3];x.beginPath();x.arc(0,0,r,0,7);x.fill();x.fillStyle='#C9C1B2';x.fillRect(-r*.5,-8,r,16);x.restore();});
 T('MENU?',60,780,{f:'M',w:700,s:34,ls:6,c:MUT});}
function megaMenu(X,Y,w,h,t,t0){const p=P(t,t0-.1,t0+.3);if(p<=0)return;card(X,Y,w,h);
 x.fillStyle=INK;rr(X,Y,w,64,16);x.fill();x.fillRect(X,Y+40,w,24);
 const tab='ALL CATEGORIES ▾';const to={f:'M',w:700,s:15,ls:2};x.fillStyle=COP;rr(X+20,Y+12,TW(tab,to)+36,40,8);x.fill();T(tab,X+38,Y+38,Object.assign({c:'#FFFFFF'},to));
 for(let i=0;i<4;i++)blk([X+300+i*120,Y+26,84,12],'#5A5A5A',6);
 const cols=[['Fruit & Veg',COP],['Dairy & Eggs',LAV],['Snacks',INK],['Drinks',COP]];const cw=(w-60)/4;
 const dp=eio(P(t,t0,t0+.4));x.save();x.beginPath();x.rect(X,Y+64,w,(h-64)*dp);x.clip();
 cols.forEach(([n,c],i)=>{const a=t0+.15+i*.12;const cp=P(t,a,a+.3);if(cp<=0)return;const cx=X+30+i*cw;x.save();x.globalAlpha*=Math.min(1,cp*2);
  x.fillStyle=c;rr(cx,Y+100,cw-30,6,3);x.fill();T(n,cx,Y+146,{f:'J',w:700,s:Math.min(24,cw*.12)});
  for(let j=0;j<6;j++){const rp=P(t,a+.1+j*.05,a+.35+j*.05);if(rp>0)blk([cx,Y+182+j*46,(cw-60)*(.55+.4*((i*7+j*3)%5)/5)*eo(rp),14],SAND,7);}x.restore();});
 x.restore();}
function cursorPath(pts,t){let k=0;for(let i=0;i<pts.length;i++)if(t>=pts[i][0])k=i;if(k==0&&t<pts[0][0])return[pts[0][1],pts[0][2]];const a=pts[k],b=pts[Math.min(k+1,pts.length-1)];
 if(k==pts.length-1)return[a[1],a[2]];const e=eio(P(t,b[0]-.35,b[0]));return[lerp(a[1],b[1],e),lerp(a[2],b[2],e)];}
