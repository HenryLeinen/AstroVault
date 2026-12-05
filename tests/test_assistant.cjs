const assert=require('node:assert/strict');
global.esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const A=require('../astrovault/static/assistant-ui.js');
const html=A.assistantMarkdown('You have **7** lights, e.g. #12645.\n- L: 2 h\n- R: 1 h\n\n| Filter | Hours |\n|---|---|\n| L | 2 |\n<script>alert(1)</script>');
assert.match(html,/<strong>7<\/strong>/);assert.match(html,/data-assistant-frame="12645"/);assert.match(html,/<ul><li>L: 2 h<\/li><li>R: 1 h<\/li><\/ul>/);
assert.match(html,/<table><tr><th>Filter<\/th><th>Hours<\/th><\/tr><tr><td>L<\/td><td>2<\/td><\/tr><\/table>/);assert.doesNotMatch(html,/<script>/);
assert.equal(A.assistantStepLabel({name:'find_frames',args:{target:'M 31'}}),'Searching frames (target: M 31)');assert.equal(A.assistantStepLabel('old label'),'old label');
console.log('Assistant checks passed: escaped markdown, frame links, lists, tables and lookup labels.');
