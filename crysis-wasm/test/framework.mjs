import assert from 'node:assert/strict'
import {gameInput,engineState,hintText} from '../browser/framework.mjs'
import '../../../wasm-game-framework/dist/wasm-game-framework.js'
const events=[]
let toggles=0
const game=gameInput(e=>events.push(e),()=>++toggles)
const frame=(axes=[0,0,0,0],button=-1)=>{
  const gamepad={axes,buttons:Array.from({length:17},(_,n)=>({value:+(n===button),pressed:n===button}))}
  const actions=globalThis.WasmGameFramework.normalizeWasdMouseController(gamepad,{})
  game.controllerFrame({actions,deltaMs:16},true,true)
}
const change=activeIndex=>game.controllerChanged({selection:'auto',activeIndex})
change(0)
frame([.08,-.08,.05,-.05])
assert.equal(events.length,0)
frame([0,-1,0,0])
assert.deepEqual(events.map(e=>[e.key,e.down]),[[87,true]])
game.edge('keyboard',87,true)
change(null)
assert.equal(events.length,1)
game.edge('keyboard',87,false)
assert.equal(events.at(-1).down,false)
change(1)
frame([1,0,0,0])
change(null)
assert.deepEqual(events.slice(-2).map(e=>[e.key,e.down]),[[68,true],[68,false]])
change(2)
frame(undefined,9)
frame(undefined,9)
assert.equal(toggles,1)
frame()
frame(undefined,9)
assert.equal(toggles,2)
frame([0,0,.6,-.8])
assert.equal(events.at(-1).type,'mouse')
assert(events.at(-1).args[4]>0 && events.at(-1).args[5]<0)
assert.equal(hintText({id:'@tutorial.crouch',text:'Hold [ Left Ctrl ] - Crouch'}),'Hold [ K ] - Crouch')
assert.equal(hintText({id:'@tutorial.crouch',text:'[ B ]'}),'[ B ]')
assert.equal(hintText({id:'@tutorial.jump',text:'[ Space ]'}),'[ Space ]')
assert.equal(hintText(null),undefined)
const crouch={code:'KeyK',key:'k',keyCode:75,shiftKey:false,ctrlKey:false,altKey:false}
const leftCtrl={...crouch,code:'ControlLeft',key:'Control',keyCode:17,ctrlKey:true}
const count=events.length
game.keyboard(crouch,true)
game.keyboard(leftCtrl,true)
game.keyboard(crouch,false)
assert.equal(events.length,count+1)
assert.equal(events.at(-1).key,17)
assert.equal(events.at(-1).mods,2)
game.release()
assert.equal(events.at(-1).down,false)
game.keyboard(crouch,true)
game.keyboard(crouch,false)
assert.equal(events.at(-1).mods,0)
assert.equal(events.at(-1).down,false)
const active={phase:'running',updates:10,presents:20,draws:50,control:true}
assert.equal(engineState(active),'gameplay')
for(const name of ['control','presents','draws','updates'])assert.equal(engineState({...active,[name]:0}),'loading')
assert.equal(engineState({...active,loadingSlot:true}),'loading')
assert.equal(engineState({...active,paused:true}),'paused')
assert.equal(engineState({phase:'error'}),'crashed')
assert.equal(engineState({phase:'ended'}),'launcher')
console.log('PASS framework',globalThis.WasmGameFramework.version,'controller edges, dead zones, shared inputs and state changes')
