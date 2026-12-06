const {build} = require('esbuild');
const fs = require('node:fs');
const path = require('node:path');

async function bundle(entry, filename) {
  const result = await build({absWorkingDir:__dirname, entryPoints:[entry], bundle:true,
    minify:true, metafile:true, write:false, legalComments:'inline'});
  const packages = new Set();
  for (const input of Object.keys(result.metafile.inputs)) {
    const match = input.match(/^(.*node_modules\/(?:@[^/]+\/)?[^/]+)\//);
    if (match) packages.add(match[1]);
  }
  const notices = [];
  for (const relative of [...packages].sort()) {
    const dir = path.join(__dirname,relative);
    const license = fs.readdirSync(dir).find(name=>/^licen[cs]e(?:-[\w-]+)?(?:\.\w+)?$/i.test(name));
    if (!license) throw new Error('Missing license in '+relative);
    notices.push(relative+'\n'+fs.readFileSync(path.join(dir,license),'utf8'));
  }
  const output = result.outputFiles[0].text+'\n/*! Bundled dependencies\n'+notices.join('\n\n').replaceAll('*/','* /')+'\n*/\n';
  fs.writeFileSync(path.join(__dirname,'../live',filename),output);
}

const graphPackage=path.join(__dirname,'node_modules/cytoscape');
const graphVersion=JSON.parse(fs.readFileSync(path.join(graphPackage,'package.json'),'utf8')).version;
const graphLicense=fs.readFileSync(path.join(graphPackage,'LICENSE'),'utf8');
fs.writeFileSync(path.join(__dirname,'../live/cytoscape.js'),
  fs.readFileSync(path.join(graphPackage,'dist/cytoscape.min.js'),'utf8')+'\n/*! Cytoscape.js '+graphVersion+'\n'+graphLicense+'\n*/\n');
Promise.all([bundle('src/live-editor.js','source_editor.js'),bundle('src/reply-markdown.js','reply_markdown.js')]).catch(error=>{console.error(error);process.exitCode=1;});
