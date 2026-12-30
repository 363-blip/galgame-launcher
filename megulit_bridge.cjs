// Only loaded in the desktop instance started by megulit.py. Keep one Runtime,
// WebView, library and reader. Never start a second, headless server.cjs.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const net = require('node:net');
const readline = require('node:readline');
const {setTimeout: sleep} = require('node:timers/promises');
const ss = require('./megulit_ss.cjs');

const same = (a,b) => path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase();

async function register(root, req, call) {
  const {openStore} = require(path.join(root,'services/store.cjs'));
  const library = require(path.join(root,'services/library.cjs'));
  const sources = require(path.join(root,'services/import-source.cjs'));
  const {exe, title} = req;
  if (!path.isAbsolute(exe) || !/\.exe$/i.test(exe) || !fs.statSync(exe).isFile())
    throw Error('INVALID_EXECUTABLE');
  function find() {
    const db = openStore(root);
    try {
      const row = library.matchGame(db,{title,exe},{manual:true});
      if (!row) return null;
      // Manual import can merge by title/signature. Never repoint another edition.
      const original = JSON.parse(row.original || '{}');
      const redirect = sources.targetOf(db,row);
      if (!same(row.executable,exe) || original.library?.launchScript || original.library?.launchVia ||
          (redirect && redirect !== row.id) || (req.action==='launch' && original.library?.source === 'steam'))
        throw Error('LIBRARY_CONFLICT');
      return row.removed_at == null ? row : null;
    } finally { db.close(); }
  }
  let row = find();
  if (!row) {
    const saved = await call('save_game',{title,executable:exe,titleAuto:false});
    row = find();
    if (!row || row.id !== saved.id) throw Error('LIBRARY_CONFLICT');
  }
  const id = row.id;
  if (req.action==='launch' && JSON.parse(row.original).library?.localeMode !== 'japanese')
    await call('game_locale_mode',{id,japanese:true});
  return id;
}

function state(runtime) {
  const status = runtime.readerStatus();
  const reader = runtime.reader;
  const hooks = reader?.gal?.hooks;
  const line = reader?.gamePid && reader.studyLine;
  return {phase:status.phase, ready:!!runtime.readerReady, pid:reader?.gamePid || 0,
    sequence:line?.hookSequence || 0, translationState:line?.assist?.text ? 'ready' : line?.assist?.state || 'idle',
    translationSource:line?.assist?.source || '', translatedChars:line?.assist?.text?.length || 0,
    paired:reader?.gamePid && reader.gameId === runtime.launcherSS?.id && runtime.launcherSS?.index?.count || 0,
    renderMode:!reader?.gamePid ? 'idle' : hooks?.enabled ? 'embed' : 'read',
    cs2Plane:!!hooks?.profile?.draw?.cs2Plane, dialogueArea:!!hooks?.profile?.placement?.dialogueArea,
    bound:!!reader?.gal?.state?.bound, attached:status.attachedGameId || '',
    permission:!!status.hookPermission, overlay:String(reader?.gal?.layout?.overlayHwnd || '0')};
}

async function launch(root,runtime,req,call,alive) {
  if (runtime.launchBusy || runtime.readerStatus().game) throw Error('LAUNCH_BUSY');
  // A study launch may only use the verified image, never an alternate loader.
  const plan = req.action==='launch' && require(path.join(root,'core/drm-wrap.cjs')).plan(req.exe);
  if (plan && (plan.launchVia || (plan.executable && !same(plan.executable, req.exe))))
    throw Error('LIBRARY_CONFLICT');
  const id = await register(root,req,call);
  if (req.ss && !runtime.launcherSSInstalled) {
    ss.install(root,runtime);
    runtime.launcherSSInstalled = true;
  }
  runtime.launcherSS = req.ss ? {id,...req.ss} : null;
  // An explicit language pair avoids the automatic language file switch on launch.
  const choice = await call('launch_prepare',{id,mode:'learn',languages:['ja','zh']});
  if (choice.mode !== 'learn' || runtime.libraryOnly()) throw Error('LEARNING_DISABLED');
  for (let n=0; n<150 && !runtime.readerReady; n++) {
    if (!alive()) throw Error('CANCELLED');
    if (n%25===0) runtime.emit('reader-wanted',{reason:'overlay'});
    await sleep(160);
  }
  if (!runtime.readerReady) throw Error('READER_TIMEOUT');
  if (!alive()) throw Error('CANCELLED');
  if (req.action==='attach') {
    // Keep Steam, arguments and locale handling with the originating launcher.
    const {gameProcesses} = require(path.join(root,'services/game-process.cjs'));
    const {openStore} = require(path.join(root,'services/store.cjs'));
    const options = require(path.join(root,'services/launch-options.cjs'));
    const db = openStore(root);
    try {
      return await options.run(db,root,runtime,id,choice,async ()=>{
        const game = (await gameProcesses(root,req.exe)).find(g=>g.pid===req.pid);
        if (!game || !alive()) throw Error('GAME_NOT_STARTED');
        const {pid,started} = game;
        runtime.playing = {id,executable:req.exe,pid,started};
        runtime.prepareGame(req.exe);
        runtime.bindLaunched(pid,started);
        return {action:'launched',id,pid};
      });
    } finally { db.close(); }
  }
  const result = await call('launch',{id,...choice});
  if (result.action !== 'launched' || !Number.isSafeInteger(result.pid))
    throw Error('GAME_NOT_STARTED');
  if (runtime.launcherSS) ss.warm(runtime,result.pid);
  return {id,pid:result.pid};
}

function connect(root,runtime,{port,token}) {
  const {dispatch} = require(path.join(root,'services/bridge.cjs'));
  const call = (action,data) => dispatch({action,...data},runtime);
  const socket = net.createConnection({host:'127.0.0.1',port});
  socket.on('error',()=>socket.destroy());
  const send = data => { if (!socket.destroyed) socket.write(JSON.stringify(data)+'\n'); };
  socket.once('connect',()=>send({token,parent:process.ppid,version:1}));
  let busy = false, confirmed = false;
  readline.createInterface({input:socket}).on('line',async line=>{
    if (busy) return;
    busy = true;
    try {
      const req = JSON.parse(line);
      if (!confirmed) {
        if (req.confirm !== token) socket.destroy();
        else confirmed = true;
        return;
      }
      if (req.action==='status') send(state(runtime));
      else if (req.action==='launch' || req.action==='attach')
        send(await launch(root,runtime,req,call,()=>!socket.destroyed && Date.now()<req.until));
      else throw Error('INVALID_REQUEST');
    } catch (err) {
      send({error:/^[A-Z0-9_]{1,80}$/.test(err.message)?err.message:'BRIDGE_FAILED'});
    } finally { busy=false; }
  });
}

if (process.env.GALGAME_SESSION && process.env.MEGULIT_ROOT && process.argv[1] &&
    same(process.argv[1],path.join(process.env.MEGULIT_ROOT,'services/server.cjs'))) {
  const opts = JSON.parse(process.env.GALGAME_SESSION);
  delete process.env.GALGAME_SESSION;
  delete process.env.NODE_OPTIONS; // Never propagate the preload to games or Node workers.
  const services = require(path.join(process.env.MEGULIT_ROOT,'services/runtime.cjs'));
  services.Runtime = class extends services.Runtime {
    constructor(root,emit) {
      super(root,emit);
      setImmediate(()=>connect(root,this,opts));
    }
  };
}
