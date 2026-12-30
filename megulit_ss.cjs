'use strict';
const path = require('node:path');

// SS has a writable CS2 plane, but no per-character coordinates. Without a
// reference area MeguLit drops the plane after three lines (placesMissing).
function calibrate(profiles, profile, session) {
  if (!session || profile.exeSha256 !== session.image || profile.engine !== 'catsystem2' ||
      !profile.draw?.cs2Plane || profile.placement?.dialogueArea) return profile;
  return profiles.apply(profile, {placement: {
    dialogueArea: {client:[1024,768], x:96, y:544, w:832, h:184},
    fitDialogueArea:true
  }}, 'launcher-ss');
}

const flat = text => String(text || '').replace(/\s+/g,'');
function translations(rows, scenes) {
  const groups = new Map(), seen = new Map(), byId = new Map(), byText = new Map();
  for (const row of rows) {
    if (row?.kind !== 'dialogue' && row?.kind !== 'narration') continue;
    const match = /^(.+)#(\d+)$/.exec(row.id);
    if (!match) continue;
    if (!groups.has(match[1])) groups.set(match[1], []);
    groups.get(match[1]).push([match[2],row]);
  }
  for (const group of groups.values()) {
    const key = group.map(([id,row])=>id+':'+(row.voice || '')).join(',');
    seen.set(key, seen.has(key) ? null : group);
  }
  for (const [key, group] of seen) {
    const lines = scenes[key];
    if (!group || !lines || group.length !== lines.length) continue;
    group.forEach(([,row],i)=>{
      const ja = flat(row.text), zh = lines[i];
      if (!ja || !zh || ja === flat(zh)) return;
      byId.set(row.id,{ja,zh});
    });
  }
  // Text-only fallback must account for unpaired occurrences in other scenes.
  for (const group of groups.values()) {
    for (const [,row] of group) {
      const ja = flat(row.text), zh = byId.get(row.id)?.zh;
      byText.set(ja, byText.has(ja) && byText.get(ja)!==zh ? null : zh);
    }
  }
  return {count:byId.size, lookup(text,id) {
    const ja = flat(text);
    if (!id || id === 'unknown') return byText.get(ja);
    const pair = byId.get(id);
    return pair?.ja === ja ? pair.zh : undefined;
  }};
}

function indexFor(session, reader) {
  if (!session || reader?.gameId !== session.id ||
      reader.runtime?.launchChoice?.id !== session.id) return;
  const sync = reader.gal?.hooks?.scriptSync || reader.studyScript;
  if (!sync?.rows?.length) return;
  if (session.sync !== sync) {
    session.index = translations(sync.rows,session.scenes);
    session.sync = sync;
  }
  return session.index;
}

// Index while the title is loading so the first sentence need not wait for it.
function warm(runtime, pid) {
  const session = runtime.launcherSS;
  let tries = 0;
  const timer = setInterval(()=>{
    if (session !== runtime.launcherSS || ++tries > 60 ||
        (runtime.reader?.gamePid === pid && indexFor(session,runtime.reader))) clearInterval(timer);
  },500);
  timer.unref();
}

// Keep the runtime's study turn, cancellation and WebView delivery intact.
// Never persist a modified game, profile, script model or translation setting.
function install(root, runtime) {
  const profiles = require(path.join(root,'core/profiles/index.cjs'));
  const source = require(path.join(root,'services/language-source.cjs'));
  const profileFor = profiles.profileFor, languageRow = source.languageRow;
  profiles.profileFor = input => {
    const session = runtime.launcherSS;
    const active = session && runtime.launchChoice?.id === session.id;
    return calibrate(profiles,profileFor(input),active && session);
  };
  source.languageRow = (reader,text,role,fields)=>{
    const row = languageRow(reader,text,role,fields);
    if (reader.runtime !== runtime || role !== 'body' ||
        row?.langs?.['zh-Hans'] || row?.langs?.zh || row?.machine || row?.filled) return row;
    const index = indexFor(runtime.launcherSS,reader);
    const zh = index?.lookup(text,fields?.id && fields.id!=='unknown' ? fields.id : row?.id);
    if (!zh) return row;
    return {...row,text:row?.text || text,lang:'ja',langs:{...row?.langs,'zh-Hans':zh}};
  };
}

module.exports = {install,calibrate,translations,warm};
