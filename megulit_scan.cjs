// Run only MeguLit's local scanner. No service, reconciliation or library writes.
'use strict';
const path = require('node:path');
const root = process.env.MEGULIT_ROOT;
const {Library} = require(path.join(root,'core/library.cjs'));
const layout = require(path.join(root,'core/layout.cjs'));

async function scan() {
  const library = new Library(layout);
  library.write = () => {};
  library.logRoot = process.cwd();
  library.coverDir = path.join(process.cwd(),'covers');
  await library.scan(() => {}, {network:false,incremental:false});
  const games = library.state.games.map(({title,exe,dir,source,appid,engine}) =>
    ({title,exe,dir,source,appid,engine}));
  process.stdout.write(JSON.stringify(games));
}
scan().catch(() => { process.exitCode = 1; });
