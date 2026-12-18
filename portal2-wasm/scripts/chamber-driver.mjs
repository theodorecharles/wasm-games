// Ordinary mouse and keyboard route from the arriving elevator. The view
// comes from the client camera. Don't teleport or change native entities.
const walk=(x,y,range=36,pitch=4)=>({x,y,range,pitch});
const use=(name,x,y,pitch)=>({name,x,y,pitch});
const portal=(name,x,y,crossed)=>({name,x,y,crossed,pitch:1});
const orange=(name,crossed)=>[walk(-320,-105),portal(name,-320,-248,crossed)];
function secondRoom() {
  return [
    walk(-320,-480),walk(-320,-80,38,12),
    walk(-144,128,91),use('right',-144,128,16),
    ...orange('to-cube',([x,y])=>x>-128 && y>200),
    walk(-60,128,85,14),use('pickup',-60,128,39),
    walk(-32,293),portal('from-cube',-32,416,([x,y])=>x<-220 && y<0),
    walk(-320,-4),use('set-down',-320,60,20),
    walk(-453,40),walk(-496,192,90),use('left',-496,192,16),
    walk(-320,60,86,12),use('retrieve',-320,60,39),
    ...orange('to-button',([x,y])=>x<-540 && y>0),
    walk(-608,288,102),use('place',-608,288,20),
    walk(-599,96),portal('from-button',-704,96,([x,y])=>x>-450 && y<0),
    walk(-400,432,89),use('exit',-400,432,16),
    ...orange('to-exit',([,y])=>y>448),
    walk(-320,512),walk(-320,765),{save:true},walk(-320,1260,40)
  ];
}

function thirdRoom() {
  return [
    walk(-160,511),walk(222,512),walk(222,848),
    // Keep moving until the floor opens, then let the fall finish.
    {name:'collapse',x:-96,y:848,pitch:12,crossed:([,,z])=>z<885,wait:176},
    // The flooded passage has concrete supports along its right side.
    walk(-150,1604,38,1),walk(-82,1825,37,2),
    walk(24,1958,58,4),
    {name:'pickup',x:24,y:1960,z:-302,jump:true,wait:168},
    {name:'wall',shot:true,x:-5,y:2242,z:-368,wait:80},
    {name:'linked',look:true,x:-5,y:2242,z:-368},
    portal('first-blue',-5,2242,([,y,z])=>y>2195 && z>-265),
    {name:'ledge',look:true,x:-194,y:2060,pitch:-12},{save:true}
  ];
}

// The announcer can keep the lift closed for the rest of the current
// scene and the incoming car animation, even after an exit save reload.
const thirdElevator=()=>({...walk(-1344,4324,36),patience:1560});

function ledgeRoute() {
  return [
    {name:'ramp',look:true,x:-153,y:2081,pitch:-6},
    walk(-37,2230,33,5),walk(-284,2028,36,-12),walk(-390,2048),
    {name:'office',look:true,x:-697,y:2048,pitch:0},
    walk(-702,2048),{name:'hall',look:true,x:-704,y:1840,pitch:0},
    walk(-704,1720),walk(-982,1720),walk(-953,2200),
    walk(-704,2200),walk(-670,2390,38,9),
    // Step through the open right pane beside the broken mullions.
    walk(-670,2616,36,8),
    {name:'gap',look:true,x:-1350,y:2624,pitch:4},
    {name:'wall',shot:true,x:-670,y:2752,z:-135,wait:60},
    portal('over-gap',-670,2752,([x])=>x<-1200),
    // Aim through the corridor before returning to the fixed portal.
    walk(-1316,2830),{name:'exit-wall',shot:true,x:-1488,y:3648,z:-134,wait:60},
    {name:'exit-link',look:true,x:-1488,y:3648,z:-134},
    walk(-1332,2624),portal('to-door',-1464,2624,([,y])=>y>3350),
    walk(-1344,3556),walk(-1344,3820),{save:true},thirdElevator()
  ];
}

function pitRoute() {
  return [
    walk(-255,182),walk(-70,185,34,22),
    {name:'pit',look:true,x:0,y:64,pitch:52,wait:224},
    walk(-67,-38,33,14),{name:'south',shot:true,x:0,y:-128,z:-197,wait:56},
    walk(0,64,88,18),use('pit-cube',0,64,39),
    portal('carry-out',0,-128,([x,,z])=>x<-285 && z>0),
    walk(-448,192,100,4),use('pit-button',-448,192,18),
    {name:'button-down',look:true,x:-448,y:192,pitch:28},
    walk(-320,181),walk(462,166),{save:true}
  ];
}

function doubleRoute() {
  return [
    walk(530,-116),walk(530,-530),{name:'room',look:true,x:256,y:-250,pitch:-16},
    // Reach the high ledge via the fixed portal and link the facing wall.
    {name:'rise',shot:true,x:464,y:-848,z:62,wait:58},
    portal('up',464,-848,([,,z])=>z>138),
    walk(272,-763,34),{name:'across',shot:true,x:310,y:-208,z:186,wait:58},
    portal('high',272,-845,([,y])=>y>-400),
    {name:'high-cube',x:261,y:-237,z:148},
    walk(375,-397,36),use('north',464,-400,18),
    {name:'north-down',look:true,x:464,y:-400,pitch:27},
    // Take the other cube out of the sunken part of the chamber.
    walk(275,-528),{name:'lower',look:true,x:21,y:-526,pitch:38},
    walk(11,-452,33),{name:'low-wall',shot:true,x:-112,y:-540,z:-69,wait:60},
    {name:'low-cube',x:21,y:-526,z:-108},
    portal('carry',-112,-540,([x,,z])=>x>204 && z>130),
    walk(366,-656,38),use('south',464,-656,17),
    {name:'south-down',look:true,x:464,y:-656,pitch:27},
    walk(384,-528),walk(860,-528),
    // The ceiling emitter switches on only after the entrance closes.
    {name:'ceiling',look:true,x:868,y:-528,pitch:-76,wait:170},
    {name:'glass',shot:true,x:1008,y:-528,z:61,wait:64},
    {...portal('drop',1008,-528,([,,z])=>z>225),wait:74},
    {name:'landing',look:true,x:1424,y:-528,pitch:4},
    // The collapsed corridor has a full-height clip at the broken frame.
    // Use the opening on the right and return through the next panel.
    walk(1073,-528,47),walk(1078,-632,38),walk(1145,-705,42),
    {name:'backstage',look:true,x:1280,y:-690,pitch:8},
    walk(1280,-698,44),walk(1292,-531,42),
    {name:'return',look:true,x:1510,y:-528,pitch:6},
    walk(1710,-528),{save:true},fourthElevator()
  ];
}

const fourthElevator=()=>({...walk(2144,-528),patience:1600});

function rampRoute() {
  return [
    walk(0,-501),
    {name:'entry',shot:true,x:0,y:-418,z:128,wait:56},
    {...portal('into-room',0,-413,([x,y])=>x<-120 && y>-180),wait:100},
    walk(-87,-246),walk(304,-258),walk(316,-393),
    {name:'landing-pad',shot:true,x:704,y:-416,z:128,wait:64},
    {name:'pad-link',look:true,x:704,y:-416,z:128},
    walk(301,-262),walk(-287,-251),walk(-288,-113),
    use('drop-switch',-368,-112,16),
    {name:'catch',look:true,x:-181,y:0,pitch:15,wait:225},
    {name:'first-cube',look:true,x:-167,y:0,pitch:18},
    walk(-177,0,86,16),{name:'pickup',x:-177,y:0,z:148},
    // Turn first so the held cube stops swinging. Release only after it
    // settles against the button, then allow the moving stairs to rise.
    {name:'center',look:true,x:-192,y:-128,pitch:23,wait:60},
    walk(-192,-128,87,23),{...use('place',-192,-128,23),wait:76},
    {name:'button',look:true,x:-192,y:-128,pitch:28},
    walk(-193,218),{name:'stairs',look:true,x:-192,y:404,pitch:-18},
    // The moving panels rise from west to east.
    walk(-390,252),walk(-388,382),
    {name:'ramp-ascent',look:true,x:-62,y:383,pitch:-12},
    walk(-44,381,43,-12),walk(-59,512),walk(-194,512),{save:true}
  ];
}

const fifthElevator=()=>({...walk(-64,1326,35),patience:1680});

function catchRoute() {
  return [
    walk(-37,350),walk(231,335),
    {name:'angled',shot:true,x:696,y:0,z:200,wait:70},
    {name:'linked',look:true,x:696,y:0,z:200},
    walk(320,287,40),
    // The dispenser starts after 1.2 s, then holds for another 1.1 s.
    // Raise the panel as the cube begins to fall, before it hits the floor.
    {...use('dispenser',368,208,16),wait:105},
    {...use('backstop',272,208,16),wait:46},
    {name:'bounce',look:true,x:56,y:0,pitch:4,wait:165},
    walk(3,337),{name:'search',look:true,x:-86,y:0,pitch:26},
    walk(-46,162),{name:'find',look:true,x:-60,y:0,pitch:18},
    walk(42,0,106,18),{name:'catch-cube',x:42,y:0,z:148},
    walk(-365,162),walk(-385,379),walk(-44,384,43,-12),
    walk(-23,443),{name:'center-high',look:true,x:64,y:448,pitch:23,wait:52},
    {...use('exit-button',64,448,23),wait:70},
    {name:'exit-open',look:true,x:64,y:448,pitch:28},
    walk(-65,566),walk(-64,834),{save:true},fifthElevator()
  ];
}

function approachPit() {
  return [
    walk(416,-411),walk(-20,-418),
    {name:'starter',shot:true,x:-128,y:-426,z:-64,wait:66},
    {...portal('entrance',-128,-426,([x,,z])=>x<-250 && z>246),wait:109},
    {name:'field',look:true,x:0,y:-28,pitch:21},
    // The broken tiles extend into the shaft from the west rim.
    walk(-177,167,43),walk(154,159,43),walk(143,-35,44,35),
  ];
}

function throughPit() {
  return [
    {name:'bottom',shot:true,x:-40,y:-32,z:-384,wait:70},
    {name:'pit-linked',look:true,x:-40,y:-32,z:-384},
    // Release forward on the way down, looking into the opening. The
    // engine guides the fall only while there is no steering input.
    {name:'momentum',x:-40,y:-32,pitch:70,crossed:([,,z])=>z<54,wait:190},
    {name:'platform',look:true,x:256,y:192,pitch:39},
  ];
}

function finishPit() {
  return [...throughPit(),
    walk(256,181,44,34),{name:'cube-floor',shot:true,x:263,y:196,z:0,wait:20},
    // The cube bounces out of the wall portal onto the west lip. Link
    // the pit again before picking it up, then carry it through the fall.
    walk(184,18,42,35),{name:'relaunch',shot:true,x:-8,y:-68,z:-384,wait:62},
    {name:'west',look:true,x:-130,y:-69,z:18},
    walk(152,165,40),walk(-198,166,42),walk(-206,-67,40,23),
    {name:'take',x:-128,y:-69,z:18,wait:54},
    {name:'carry',x:-8,y:-68,pitch:64,crossed:([,,z])=>z<52,wait:192},
    {name:'landed',look:true,x:352,y:-160,pitch:22,wait:57},
    walk(352,-160,104),{name:'center-low',look:true,x:352,y:-160,pitch:22,wait:53},
    {...use('unlock',352,-160,22),wait:68},
    {name:'open',look:true,x:352,y:-160,pitch:26},
    walk(376,0),walk(785,0),{save:true}
  ];
}

function angledRoom() {
  return [
    walk(1232,0,42),{name:'angled-room',look:true,x:1568,y:0,pitch:18},
    walk(1302,48,42),{name:'ramp-link',shot:true,x:1170,y:384,z:196,wait:72},
    {name:'ramp-open',look:true,x:1170,y:384,z:196},
    walk(1422,0,40,38),
    {name:'pit-orange',look:true,x:1568,y:0,z:-632},
    {name:'ramp-flight',x:1568,y:0,pitch:74,crossed:([,,z])=>z<168,wait:200},
    {name:'cube-ledge',look:true,x:2080,y:384,z:146},
    // Place the return portal before taking the cube. Drop beside the
    // cube instead of landing on it, then use the lower grate for the fall.
    {name:'return-link',shot:true,x:1088,y:-303,z:323,wait:76},
    walk(2008,304,40,25),walk(2038,339,24,38),{name:'load',x:2080,y:384,z:146,wait:62},
    {name:'passage',look:true,x:1920,y:-128,pitch:8},
    walk(1952,158,38,14),walk(1940,0,43,16),walk(1774,0,36,24),
    {name:'bottom-link',look:true,x:1568,y:0,z:-632},
    {name:'return-flight',x:1568,y:0,pitch:65,crossed:([,,z])=>z<50,wait:184},
    // Walk around the broken observation window to reach the switch.
    walk(1758,-310,44,10),{name:'glass',look:true,x:1800,y:-457,pitch:12},
    walk(1758,-449,39,8),walk(1816,-450,32,16),
    {name:'socket',look:true,x:1920,y:-450,pitch:22,wait:50},
    walk(1920,-450,105,22),{...use('release',1920,-450,22),wait:70},
    {name:'pressed',look:true,x:1920,y:-450,pitch:29},
    walk(1748,-449,34),walk(1752,-300,42),walk(1910,-236),{name:'exit-ramp',look:true,x:2100,y:-128,pitch:-20},
    {save:true}
  ];
}

function highExit() {
  return [
    // Send the next fall through the highest row of the opposite wall.
    {name:'high-link',shot:true,x:1088,y:-160,z:831,wait:75},
    {name:'high-open',look:true,x:1088,y:-160,z:831},
    walk(1942,-154,39,13),walk(1942,0,40,23),walk(1774,0,39,25),
    {name:'last-pit',look:true,x:1568,y:0,z:-632},
    {name:'high-flight',x:1568,y:0,pitch:65,crossed:([,,z])=>z<50,wait:180},
    {name:'door',look:true,x:2256,y:-160,z:440},
    walk(2360,-160,40),{save:true},walk(3008,-160,48)
  ];
}

function coreAirlock() {
  return [
    walk(-2692,-400,32),walk(-2690,152,37),
    {name:'tube-exit',look:true,x:-2208,y:160,pitch:2},
    walk(-2410,160,40),walk(-2208,160,34),
    {name:'airlock',look:true,x:-2208,y:384,pitch:6},
    walk(-2208,386,39),{name:'closed',look:true,x:-2208,y:455,pitch:4}
  ];
}

function opticsRoute() {
  return [
    walk(530,-115),walk(530,-525),
    {name:'at-rest',look:true,x:463,y:-848,z:62,wait:180},
    {name:'place-blue',shot:true,x:463,y:-848,z:62,wait:82},
    {name:'portal-far',look:true,x:463,y:-848,z:62},
    walk(462,-738,45),
    {name:'portal-near',look:true,x:463,y:-848,z:62,wait:168},
    portal('pass',463,-848,([,,z])=>z>138),
    {name:'other-side',look:true,x:272,y:-208,z:190,wait:96}
  ];
}

export function chamberDriver(page,inspect,start,checkpoint,name,route) {
  const stepsByCase={
    'campaign-second':secondRoom, 'campaign-third':thirdRoom,
    'campaign-ledge':ledgeRoute, 'campaign-fourth':()=>[thirdElevator()],
    'campaign-pit':pitRoute, 'campaign-double':doubleRoute,
    'campaign-fifth':()=>[fourthElevator()], 'campaign-ramp':rampRoute,
    'campaign-catch':catchRoute, 'campaign-sixth':()=>[fifthElevator()],
    'campaign-shaft':()=>[...approachPit(),{save:true}], 'campaign-flight':throughPit,
    'core-airlock':coreAirlock, 'campaign-high':highExit, 'campaign-angle':angledRoom, 'campaign-return':finishPit, 'campaign-fling':()=>[...approachPit(),...finishPit()], 'campaign-optics':opticsRoute
  };
  const steps=route ? [...route] : stepsByCase[name]();
  const angle=n=>((n+540)%360)-180;
  let busy=false,walking=false,stopped=false,entered=0,wait=0,progress=0,closest=Infinity;
  let mx=start.x+start.width/2,my=start.y+start.height/2;
  async function forward(down) {
    if(walking===down) return;
    walking=down;
    await page.keyboard[down?'down':'up']('w');
  }
  return async ({pose,tick,elapsed})=>{
    if(stopped || busy || tick<450 || elapsed<90 || !steps.length || elapsed<wait) return;
    busy=true;
    try {
      const step=steps[0],{name,x,y,crossed,range}=step;
      if(step.save) {
        steps.shift();
        const resume=await checkpoint();
        mx=resume.x+resume.width/2;
        my=resume.y+resume.height/2;
        return;
      }
      const dx=x-pose[0],dy=y-pose[1],distance=Math.hypot(dx,dy);
      const yaw=Math.atan2(dy,dx)*180/Math.PI;
      const pitch=step.z!=null?Math.atan2(pose[2]-step.z,distance)*180/Math.PI:step.pitch;
      if(!entered) {
        entered=elapsed;
        console.log('Chamber',name||[x,y],elapsed,pose);
      }
      if(distance<closest-6) {progress=elapsed;closest=distance;}
      const used=name && !crossed;
      if(crossed?.(pose) || distance<range || used && Math.abs(angle(yaw-pose[4]))<2 && Math.abs(pitch-pose[3])<2) {
        await forward(false);
        if(used) {
          await inspect(name);
          if(step.jump) {
            await page.keyboard.press('Space',{delay:100});
            await page.waitForTimeout(100);
            await page.keyboard.press('e',{delay:95});
          } else if(step.shot) {
            await page.mouse.down();
            await page.waitForTimeout(100);
            await page.mouse.up();
          } else if(!step.look) await page.keyboard.press('e',{delay:95});
        }
        steps.shift();
        closest=Infinity;
        entered=0;
        wait=elapsed+(step.wait??(used?42:30));
        return;
      }
      if(elapsed-progress>(step.patience??138) || elapsed-entered>(step.patience??540)) {
        await forward(false);
        stopped=true;
        console.warn('No progress',name||[x,y],elapsed,pose);
        await inspect('stalled');
        throw Error('Stalled at '+(name||[x,y])+' '+pose.join(' '));
      }
      if(step.hop && walking && elapsed-progress>54) {
        await page.keyboard.press('Space',{delay:95});
        wait=elapsed+32;
        return;
      }
      const turn=angle(yaw-pose[4]);
      // In the portal plane keep walking forward until the paired exit is visible.
      if(!(crossed && distance<20) && (Math.abs(turn)>1.8 || Math.abs(pitch-pose[3])>1.8)) {
        if(Math.abs(turn)>22) await forward(false);
        const sx=Math.round(-turn/.066),sy=Math.round((pitch-pose[3])/.066);
        mx+=sx;
        my+=sy;
        await page.mouse.move(mx,my,{steps:Math.max(1,Math.ceil(Math.max(Math.abs(sx),Math.abs(sy))/240))});
        wait=elapsed+(walking?8:20);
        return;
      }
      if(!used) await forward(true);
    } finally {busy=false;}
  };
}
