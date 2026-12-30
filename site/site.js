// The versions come from GitHub, so that a release has to be described in one place only.
// Without an answer, the links in the page lead to GitHub.
const REPOSITORY = 'HenryLeinen/AstroVault';

// The first paragraph of the release notes, without Markdown.
function summary(notes) {
  const first = (notes || '').split(/\r?\n\s*\r?\n/).find(p => p.trim() && !/^\s*[#>*-]/.test(p)) || '';
  return first.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[*`]/g, '').trim();
}

function element(name, text, attributes = {}) {
  const e = document.createElement(name);
  e.textContent = text;
  for (const [key, value] of Object.entries(attributes)) e.setAttribute(key, value);
  return e;
}

async function versions() {
  const answer = await fetch(`https://api.github.com/repos/${REPOSITORY}/releases?per_page=12`);
  if (!answer.ok) return;
  const releases = (await answer.json()).filter(r => !r.draft && !r.prerelease);
  if (!releases.length) return;
  const latest = releases[0];
  for (const e of document.querySelectorAll('[data-version]')) e.textContent = `version ${latest.tag_name.replace(/^v/, '')}`;
  for (const e of document.querySelectorAll('[data-download]')) e.href = `https://github.com/${REPOSITORY}/archive/refs/tags/${encodeURIComponent(latest.tag_name)}.zip`;
  const place = document.querySelector('[data-releases]');
  if (!place) return;
  const list = document.createElement('ul');
  for (const r of releases.slice(0, 4)) {
    const item = document.createElement('li');
    const heading = element('h3', '');
    const page = `https://github.com/${REPOSITORY}/releases/tag/${encodeURIComponent(r.tag_name)}`;
    heading.append(element('a', `Version ${r.tag_name.replace(/^v/, '')}`, {href: page}), ' ',
      element('time', new Date(r.published_at).toLocaleDateString('en-GB', {day: 'numeric', month: 'long', year: 'numeric'}), {datetime: r.published_at}));
    item.append(heading, element('p', summary(r.body)));
    list.append(item);
  }
  const more = element('p', '');
  more.append(element('a', 'All versions with full release notes', {href: `https://github.com/${REPOSITORY}/releases`}));
  place.replaceChildren(list, more);
}

versions().catch(() => {});

// A copy button under each command.
if (navigator.clipboard) for (const pre of document.querySelectorAll('#download pre')) {
  const button = Object.assign(document.createElement('button'), {type: 'button', className: 'copy', textContent: 'Copy command'});
  button.onclick = async () => {
    try { await navigator.clipboard.writeText(pre.textContent); button.textContent = 'Copied'; } catch { button.textContent = 'Please copy it by hand'; }
    setTimeout(() => { button.textContent = 'Copy command'; }, 2500);
  };
  pre.after(button);
}
