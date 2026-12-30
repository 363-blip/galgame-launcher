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
      const row = req.gameId
        ? db.prepare('SELECT * FROM games WHERE id=? AND removed_at IS NULL AND hidden_at IS NULL').get(req.gameId)
        : library.matchGame(db,{title,exe},{manual:true});
      if (req.gameId && !row) throw Error('LIBRARY_CONFLICT');
      if (!row) return null;
      // Manual import can merge by title/signature. Never repoint another edition.
      const original = JSON.parse(row.original || '{}');
      const redirect = sources.targetOf(db,row);
      if (!same(row.executable,exe) || row.removed_at != null || row.hidden_at != null ||
          (redirect && redirect !== row.id) || (!req.generic && (original.library?.launchScript ||
           original.library?.launchVia || (req.action==='launch' && original.library?.source === 'steam'))))
        throw Error('LIBRARY_CONFLICT');
      return row;
    } finally { db.close(); }
  }
  let row = find();
  const fresh = !row;
  if (fresh) {
    if (req.steamId && require(path.join(root,'core/steam-owned.cjs')).launchAppid(exe) !== req.steamId)
      throw Error('STEAM_MISMATCH');
    const saved = await call('save_game',{title,executable:exe,titleAuto:false});
    row = find();
    if (!row || row.id !== saved.id) throw Error('LIBRARY_CONFLICT');
  }
  const id = row.id;
  if (fresh && !req.generic && req.action==='launch')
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
  if (!alive()) throw Error('CANCELLED');
  if (runtime.launchBusy || runtime.readerStatus().game) throw Error('LAUNCH_BUSY');
  // A study launch may only use the verified image, never an alternate loader.
  const plan = !req.generic && req.action==='launch' && require(path.join(root,'core/drm-wrap.cjs')).plan(req.exe);
  if (plan && (plan.launchVia || (plan.executable && !same(plan.executable, req.exe))))
    throw Error('LIBRARY_CONFLICT');
  const id = await register(root,req,call);
  if (req.ss && !runtime.launcherSSInstalled) {
    ss.install(root,runtime);
    runtime.launcherSSInstalled = true;
  }
  runtime.launcherSS = req.ss ? {id,...req.ss} : null;
  // An explicit language pair avoids the automatic language file switch on launch.
  let selection = {mode:'learn',languages:['ja','zh']};
  if (req.generic) {
    const {openStore} = require(path.join(root,'services/store.cjs'));
    const db = openStore(root);
    try {
      const {saved} = require(path.join(root,'services/launch-options.cjs')).get(db,root,id);
      if (saved?.mode === 'learn') selection = saved;
    } finally { db.close(); }
  }
  const choice = await call('launch_prepare',{id,...selection});
  if (choice.mode !== 'learn' || runtime.libraryOnly()) throw Error('LEARNING_DISABLED');
  // Allow a cold WebView to use the remaining request budget, reserving
  // time for the handoff. Never dispatch a game after the caller has gone.
  const readyUntil = Math.min(req.until - 1000, Date.now() + 45000);
  for (let n=0; !runtime.readerReady; n++) {
    if (!alive()) throw Error('CANCELLED');
    if (Date.now() >= readyUntil) throw Error('READER_TIMEOUT');
    if (n%25===0) runtime.emit('reader-wanted',{reason:'overlay'});
    await sleep(160);
  }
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
  if (result.action !== 'launched') throw Error('GAME_NOT_STARTED');
  // MeguLit resolves Steam, scripts and handoffs. Never follow a window by title.
  if (req.generic) {
    for (let n=0; n<80; n++) {
      const game = runtime.playing;
      if (game?.id === id && Number.isSafeInteger(game.pid) && game.pid > 0 &&
          game.executable && path.isAbsolute(game.executable) && /\.exe$/i.test(game.executable))
        return {id,pid:game.pid,image:game.executable};
      if (runtime.reader?.gameId === id && Number.isSafeInteger(runtime.reader.gamePid) &&
          runtime.reader.gamePid > 0 && runtime.reader.gamePid === result.pid)
        return {id,pid:result.pid,image:req.exe};
      if (!alive()) break;
      await sleep(125);
    }
    // Some service versions return a PID without a runtime.playing record.
    // Python still requires the exact registered image before opening the handle.
    if (!runtime.playing && Number.isSafeInteger(result.pid) && result.pid > 0)
      return {id,pid:result.pid,image:req.exe};
    throw Error('GAME_NOT_STARTED');
  }
  if (!Number.isSafeInteger(result.pid)) throw Error('GAME_NOT_STARTED');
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
