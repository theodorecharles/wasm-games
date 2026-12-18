// A check begins at a verified native save. The map list is the expected
// order of actual active clients. Stop driving as soon as the last arrival
// settles unless this case must continue to a puzzle or checkpoint.
const first='sp_a1_intro1',second='sp_a1_intro2',third='sp_a1_intro3',fourth='sp_a1_intro4',fifth='sp_a1_intro5',sixth='sp_a1_intro6',seventh='sp_a1_intro7';
const introLines=['09','10','11','12'];
export const cases=Object.freeze({
  'campaign-optics':{from:'campaign-pit',maps:[fourth],ticks:1640,drive:fourth},
  'campaign-vault':{from:'factories-chamber',maps:[first],ticks:4020,vault:true,lines:introLines},
  'campaign-cube':{from:'factories-chamber',maps:[first],ticks:5400,vault:true,cube:true,lines:introLines},
  'campaign-lift':{from:'factories-chamber',maps:[first,second],ticks:7440,vault:true,cube:true,firstExit:true,lines:introLines},
  'campaign-arrival':{from:'campaign-lift',maps:[first,second],ticks:2400,firstExit:true},
  'campaign-second':{from:'campaign-lift',maps:[first,second,third],ticks:5900,firstExit:true,drive:second,switches:3,lines:['27','28','19','20']},
  'campaign-third':{from:'campaign-second',maps:[second,third],ticks:3900,secondExit:true,drive:third,lines:['20','46']},
  'campaign-ledge':{from:'campaign-third',maps:[third,fourth],ticks:4920,drive:third},
  'campaign-fourth':{from:'campaign-ledge',maps:[third,fourth],ticks:3400,drive:third},
  'campaign-pit':{from:'campaign-ledge',maps:[third,fourth],ticks:5150,drive:fourth,approach:'campaign-fourth',endOnSave:true,lines:['42']},
  'campaign-double':{from:'campaign-pit',maps:[fourth,fifth],ticks:6200,drive:fourth,lines:['testchamber09']},
  'campaign-fifth':{from:'campaign-double',maps:[fourth,fifth],ticks:3200,drive:fourth},
  'campaign-ramp':{from:'campaign-double',maps:[fourth,fifth],ticks:5500,drive:fifth,approach:'campaign-fifth',switches:1,endOnSave:true,lines:['testchamber02']},
  'campaign-catch':{from:'campaign-ramp',maps:[fifth,sixth],ticks:5660,drive:fifth,switches:2,lines:['testchamber03']},
  'campaign-sixth':{from:'campaign-catch',maps:[fifth,sixth],ticks:3050,drive:fifth},
  'campaign-high':{from:'campaign-angle',maps:[sixth,seventh],ticks:3860,drive:sixth},
  'campaign-angle':{from:'campaign-return',maps:[sixth],ticks:3950,drive:sixth,endOnSave:true},
  'campaign-shaft':{from:'campaign-catch',maps:[fifth,sixth],ticks:3450,drive:sixth,approach:'campaign-sixth',endOnSave:true,button:false},
  'campaign-return':{from:'campaign-shaft',maps:[sixth],ticks:3400,drive:sixth,endOnSave:true},
  'campaign-flight':{from:'campaign-shaft',maps:[sixth],ticks:980,drive:sixth},
  'campaign-fling':{from:'campaign-catch',maps:[fifth,sixth],ticks:5400,drive:sixth,approach:'campaign-sixth',endOnSave:true}
});

// Check both the pre-save camera and the receipt used for Continue. Keep
// the older opening checkpoint format readable. It predates map reporting.
export const checkpoints=Object.freeze({
  'factories-chamber':{map:first,after:20399,at:([x,y,z])=>Math.abs(x+1232)<120 && Math.abs(y-4400)<120 && z>2660 && z<2820},
  'campaign-lift':{map:first,after:3800,at:([x,y,z])=>Math.abs(x+688)<55 && y>3510 && y<3690 && z>2660 && z<2820},
  'campaign-second':{map:second,after:3800,at:([x,y,z,,yaw])=>Math.abs(x+320)<48 && y>680 && y<870 && z>-62 && z<45 && Math.abs(yaw-90)<6},
  'campaign-third':{map:third,after:3000,at:([x,y,z])=>Math.abs(x-96)<45 && y>2195 && y<=2296 && z>-265 && z<-140},
  'campaign-ledge':{map:third,after:2150,at:([x,y,z])=>Math.abs(x+1344)<48 && y>3740 && y<3970 && z>-250 && z<-50},
  'campaign-pit':{map:fourth,after:2400,at:([x,y,z])=>x>400 && x<550 && Math.abs(y-160)<76 && z>50 && z<90},
  'campaign-double':{map:fourth,after:2850,at:([x,y,z])=>Math.abs(x-1710)<70 && Math.abs(y+528)<48 && z>158 && z<230},
  'campaign-ramp':{map:fifth,after:2000,at:([x,y,z])=>Math.abs(x+194)<48 && Math.abs(y-512)<55 && z>296 && z<369},
  'campaign-catch':{map:fifth,after:1700,at:([x,y,z])=>Math.abs(x+64)<48 && Math.abs(y-834)<60 && z>270 && z<370},
  'campaign-high':{map:sixth,after:780,at:([x,y,z])=>Math.abs(x-2360)<49 && Math.abs(y+160)<45 && z>405 && z<462},
  'campaign-angle':{map:sixth,after:1080,at:([x,y,z])=>Math.abs(x-1910)<52 && Math.abs(y+236)<55 && z>150 && z<236},
  'campaign-shaft':{map:sixth,after:1700,at:([x,y,z])=>Math.abs(x-143)<23 && Math.abs(y+35)<40 && Math.abs(z-64)<4},
  'campaign-return':{map:sixth,after:1300,at:([x,y,z])=>Math.abs(x-785)<56 && Math.abs(y)<60 && z>150 && z<235},
  'campaign-fling':{map:sixth,after:2000,at:([x,y,z])=>Math.abs(x-785)<56 && Math.abs(y)<60 && z>150 && z<235}
});

export function atCheckpoint(name,{map,elapsed,pose}) {
  const target=Object.hasOwn(checkpoints,name) && checkpoints[name];
  return Boolean(target && target.map===map && Number.isInteger(elapsed) && elapsed>target.after &&
    Array.isArray(pose) && pose.length===6 && pose.every(Number.isFinite) && target.at(pose));
}
