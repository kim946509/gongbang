import MarkdownIt from 'markdown-it';
import DOMPurify from 'dompurify';
import emphasis from 'markdown-it/lib/rules_inline/emphasis.mjs';

const markdown = new MarkdownIt({html:false, linkify:true, breaks:true});
// A Korean particle can directly follow quoted or parenthesized bold text.
// Keep markdown-it's escape, code, nesting and delimiter pairing rules.
markdown.inline.ruler.at('emphasis', (state, silent) => {
  const start = state.pos;
  if (!emphasis.tokenize(state, silent)) return false;
  if (state.src[start] === '*' && state.pos - start === 2 &&
      start > 0 && state.pos < state.posMax &&
      !/\s/u.test(state.src[start - 1]) && /\p{Script=Hangul}/u.test(state.src[state.pos])) {
    const markers = state.delimiters;
    markers[markers.length - 2].close = true;
    markers[markers.length - 1].close = true;
  }
  return true;
});
markdown.disable('image');
markdown.linkify.set({fuzzyLink:false, fuzzyEmail:false});
markdown.validateLink = href => {
  try {
    const url = new URL(href);
    return url.protocol === 'https:' && !url.username && !url.password;
  } catch {
    return false;
  }
};
markdown.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
  tokens[index].attrSet('target','_blank');
  tokens[index].attrSet('rel','noopener noreferrer');
  return renderer.renderToken(tokens,index,options);
};

window.renderReplyMarkdown = (parent, text) => {
  parent.classList.add('reply-markdown');
  parent.innerHTML = markdown.render(text);
  for (const table of parent.querySelectorAll('table')) {
    const wrap = document.createElement('div');
    wrap.className = 'reply-table';
    wrap.tabIndex = 0;
    wrap.setAttribute('role','region');
    wrap.setAttribute('aria-label','답변 표');
    table.before(wrap);
    wrap.append(table);
    for (const heading of table.querySelectorAll('th')) heading.scope = 'col';
  }
};

const readme = new MarkdownIt({html:true, linkify:true});
readme.validateLink = value => {
  if (value.startsWith('#')) return true;
  if (/^[\\/]{2}|\\/.test(value)) return false;
  try {
    const url = new URL(value, 'https://github.com/');
    return url.protocol === 'https:' && !url.username && !url.password;
  } catch { return false; }
};

function documentTarget(current, href) {
  const split = href.indexOf('#');
  const path = split < 0 ? href : href.slice(0, split);
  if (path.startsWith('/') || path.includes('?') || path.endsWith('/')) return null;
  try {
    const heading = split < 0 ? '' : decodeURIComponent(href.slice(split + 1)).normalize('NFC');
    if (!path) return {path:current, heading};
    const parts = current.split('/').slice(0, -1);
    for (const raw of path.split('/')) {
      const part = decodeURIComponent(raw);
      if (part === '.') continue;
      if (part === '..') {
        if (!parts.length) return null;
        parts.pop();
      } else {
        if (!part || part.startsWith('.') || /[\\/:\u0000-\u001f\u007f]/.test(part)) return null;
        parts.push(part);
      }
    }
    return parts.length ? {path:parts.join('/'), heading} : null;
  } catch { return null; }
}

window.renderProjectReadme = (article, doc, {route, heading = ''} = {}) => {
  article.className = 'project-readme';
  if (doc.format === 'text') {
    const source = document.createElement('pre');
    source.textContent = doc.text;
    article.replaceChildren(source);
    return;
  }
  const template = document.createElement('template');
  template.innerHTML = DOMPurify.sanitize(readme.render(doc.text), {
    ALLOWED_TAGS: ['p','h1','h2','h3','h4','h5','h6','a','img','code','pre','blockquote','ul','ol','li','strong','em','s','del','b','i','hr','br','table','thead','tbody','tr','th','td','details','summary','kbd','sub','sup','div','span'],
    ALLOWED_ATTR: ['href','src','alt','title','open','start','align','colspan','rowspan'],
    ALLOW_DATA_ATTR: false
  });
  const content = template.content;
  const repo = /^[\w.-]+\/[\w.-]+$/.test(doc.repository) ? 'https://github.com/'+doc.repository : '';
  const sections = new Map();
  for (const heading of content.querySelectorAll('h1,h2,h3,h4,h5,h6')) {
    const slug = heading.textContent.trim().normalize('NFC').toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu,'').replace(/\s/g,'-');
    let key = slug, i = 0;
    while (sections.has(key)) key = slug + '-' + (++i);
    sections.set(key, heading);
  }
  for (const node of content.querySelectorAll('a[href],img[src]')) {
    const image = node.tagName === 'IMG', attr = image ? 'src' : 'href';
    const value = node.getAttribute(attr);
    if (!readme.validateLink(value) || (image && value.startsWith('#'))) {
      node.removeAttribute(attr);
      continue;
    }
    if (!/^https:\/\//i.test(value)) {
      const target = documentTarget(doc.path, value);
      if (!target || (image ? !repo : !route)) {
        if (image) node.replaceWith(document.createTextNode(node.alt));
        else node.removeAttribute(attr);
        continue;
      }
      if (!image) {
        const params = new URLSearchParams({doc:target.path});
        if (target.heading) params.set('heading', target.heading);
        node.href = route+'?'+params;
        node.addEventListener('click', event => {
          if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          if (node.hash === location.hash) {
            sections.get(target.heading)?.scrollIntoView({block:'start'});
            return;
          }
          history.pushState({readmeBack:route}, '', node.hash);
          window.dispatchEvent(new HashChangeEvent('hashchange'));
        });
        continue;
      }
      node.src = repo+'/raw/HEAD/'+target.path.split('/').map(encodeURIComponent).join('/');
    }
    if (image) {node.loading='lazy';node.referrerPolicy='no-referrer';}
    else {node.target='_blank';node.rel='noopener noreferrer';}
  }
  article.replaceChildren(content);
  const section = sections.get(heading.normalize('NFC'));
  if (section && heading) {
    section.tabIndex = -1;
    section.focus({preventScroll:true});
    section.scrollIntoView({block:'start'});
  }
};
