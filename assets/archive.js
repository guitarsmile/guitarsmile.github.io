'use strict';

const archive = document.querySelector('.archive');
const en = document.documentElement.lang === 'en';
const search = archive.querySelector('input[type="search"]');
const filters = [...archive.querySelectorAll('.topics button')];
const status = archive.querySelector('[role="status"]');
const clear = archive.querySelector('.results button');
const more = archive.querySelector('.more');
const alternate = document.querySelector('.language');
const params = new URLSearchParams(location.search);
const words = text => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().match(/[\p{L}\d]+/gu) || [];
const papers = [...archive.querySelectorAll('.paper')].map(item => ({
  item,
  terms: words([item.dataset.tags, ...Array.from(item.querySelectorAll('.paper-info, h2, p'),
    node => node.textContent)].join(' ')),
}));
const batch = 6;
let topic = filters.find(button => button.dataset.topic === params.get('topic'))?.dataset.topic || '';
let limit = Math.min(papers.length, 1 + batch * Math.max(1, parseInt(params.get('page'), 10) || 1));
search.value = (params.get('q') || '').slice(0, search.maxLength);

function updateArchive(expand = false) {
  const query = words(search.value);
  const matches = papers.filter(({item, terms}) =>
    (!topic || topic === item.dataset.topic) &&
    query.every(term => terms.some(word => word.startsWith(term))));
  const previous = limit;
  if (expand) limit += batch;
  const visible = new Set(matches.slice(0, limit));
  for (const paper of papers) {
    paper.item.hidden = !visible.has(paper);
    paper.item.classList.toggle('lead', paper === matches[0]);
  }
  for (const button of filters) {
    button.setAttribute('aria-pressed', String(button.dataset.topic === topic));
  }
  more.hidden = matches.length <= limit;
  const filtered = Boolean(search.value.trim() || topic);
  const count = matches.length;
  const caption = en ? (count === 1 ? '1 article' : count + ' articles')
    : (count === 1 ? '1 artigo' : count + ' artigos');
  status.textContent = !count ? (en ? 'No articles found.' : 'Nenhum artigo encontrado.')
    : (filtered ? caption : '');
  clear.hidden = !filtered;
  if (expand) matches[previous]?.item.querySelector('a').focus();

  // O botão Voltar recupera a consulta e a quantidade de artigos exibidos.
  const url = new URL(location.href);
  const other = new URL(alternate.href);
  const state = {q: search.value.trim(), topic, page: limit > batch + 1 ? Math.ceil((limit - 1) / batch) : ''};
  for (const [key, value] of Object.entries(state)) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  other.search = url.search;
  alternate.href = other.href;
  if (url.href !== location.href) history.replaceState(null, '', url);
}
function filterBy(value) {
  topic = value;
  limit = 1 + batch;
  updateArchive();
}
for (const button of filters) {
  button.addEventListener('click', () => filterBy(button.dataset.topic));
}
search.addEventListener('input', () => filterBy(topic));
clear.addEventListener('click', () => {
  search.value = '';
  filterBy('');
  search.focus();
});
more.addEventListener('click', () => updateArchive(true));
archive.querySelector('.explore').hidden = !papers.length;
updateArchive();
