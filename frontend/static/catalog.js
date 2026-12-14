const cards = [...document.querySelectorAll('.offers article')];
const saved = document.querySelector('#saved');
const photos = document.querySelector('#with-photo');
const more = document.querySelector('#more');
const storageKey = 'city.catalog.favorites';
let favorites = new Set();
try {
    favorites = new Set(JSON.parse(localStorage.getItem(storageKey) || '[]'));
} catch { /* Список останется доступен до обновления страницы. */ }
let limit = 24;
let onlySaved = false;
function render() {
    let count = 0;
    for (const card of cards) {
        const chosen = favorites.has(card.querySelector('a').href);
        const heart = card.querySelector('.heart');
        heart.textContent = chosen ? '♥' : '♡';
        heart.setAttribute('aria-pressed', String(chosen));
        const match = (!onlySaved || chosen) && (!photos.checked || card.querySelector('img'));
        if (match) count++;
        card.hidden = !match || count > limit;
    }
    saved.setAttribute('aria-pressed', String(onlySaved));
    saved.textContent = onlySaved ? '♥ Только избранное' : '♡ Избранное';
    document.querySelector('#total').textContent = count;
    document.querySelector('#none').hidden = count > 0;
    more.hidden = limit >= count;
    more.textContent = 'Показать ещё · ' + Math.min(24, count - limit);
}
document.querySelector('.offers').addEventListener('click', event => {
    if (!event.target.closest('.heart')) return;
    const url = event.target.closest('article').querySelector('a').href;
    if (favorites.has(url)) favorites.delete(url);
    else favorites.add(url);
    try { localStorage.setItem(storageKey, JSON.stringify([...favorites])); } catch {}
    render();
});
photos.onchange = () => { limit = 24; render(); };
document.querySelector('.offers').addEventListener('photo-missing', () => { if (photos.checked) render(); });
saved.onclick = () => { onlySaved = !onlySaved; limit = 24; render(); };
more.onclick = () => { limit += 24; render(); };
render();
