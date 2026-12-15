// Keep the selected group intact while the map moves or changes zoom.
function createMapFeed({items, escapeHtml, formatMoney, focus, filters, highlight, inView}) {
    const byId = id => document.getElementById(id);
    const panel = byId('map-results');
    const cards = byId('feed-cards');
    const sort = byId('feed-sort');
    const search = byId('feed-search');
    const area = byId('feed-area');
    const normalize = value => value.toLowerCase().replaceAll('ё', 'е');
    const zoom = byId('feed-zoom');
    const back = byId('feed-return');
    const dialog = byId('map-photo');
    const mobile = matchMedia('(max-width: 760px)');
    let selection = items;
    let selectedGroup = null;
    let visible = [];
    let limit = 12;
    const orders = {
        photo: (a, b) => Number(Boolean(b.image_url)) - Number(Boolean(a.image_url)) || b.scenario_score - a.scenario_score,
        cheap: (a, b) => a.price - b.price,
        large: (a, b) => b.area - a.area,
        best: (a, b) => b.scenario_score - a.scenario_score
    };
    function safeLink(value) {
        try {
            const url = new URL(value);
            return ['https:', 'http:'].includes(url.protocol) ? escapeHtml(url.href) : '';
        } catch { return ''; }
    }
    function card(item) {
        const image = safeLink(item.image_url);
        const source = safeLink(item.url);
        const title = [item.rooms ? item.rooms + '-комн. квартира' : 'Студия',
            item.area + ' м²', item.floor ? item.floor + (item.total_floors ? '/' + item.total_floors : '') + ' этаж' : ''].filter(Boolean).join(' · ');
        const metro = item.metro_station ? 'м. ' + item.metro_station + (item.metro_time_min ? ' · ' + item.metro_time_min + ' мин' : '') : item.district;
        return `<article data-id="${Number(item.id)}">
            ${image ? `<button class="feed-picture" aria-label="Увеличить фото"><img loading="lazy" referrerpolicy="no-referrer" src="${image}" alt="${escapeHtml(title)}"></button>` : ''}
            <div class="feed-copy">
                <a class="feed-price" href="/listing/${Number(item.id)}">${formatMoney(item.price)}</a>
                <strong>${escapeHtml(title)}</strong>
                <p>${escapeHtml(item.address)}</p>
                <small>${escapeHtml(metro || '')}</small>
                ${item.approximate ? '<small class="approx-note">≈ Место указано примерно</small>' : ''}
            </div>
            <footer>
                <a href="/listing/${Number(item.id)}">Подробнее</a>
                <button type="button" data-focus>На карте</button>
                ${source ? `<a href="${source}" target="_blank" rel="noopener noreferrer">Источник ↗</a>` : ''}
            </footer>
        </article>`;
    }
    function render() {
        const words = normalize(search.value).trim().split(/\s+/);
        visible = selection.filter(item => {
            const text = normalize([item.address, item.district, item.metro_station].join(' '));
            return words.every(word => text.includes(word));
        }).sort(orders[sort.value]);
        if (!panel.classList.contains('one-offer')) {
            byId('feed-info').textContent = visible.length ?
                'Объявлений: ' + visible.length + ' · от ' + formatMoney(Math.min(...visible.map(item => item.price))) :
                'Нет совпадений';
        }
        cards.innerHTML = visible.slice(0, limit).map(card).join('') +
            (visible.length > limit ? '<button id="feed-more">Показать ещё</button>' : '');
    }
    function open(rows, group = null) {
        if (!rows.length && !items.length) return;
        selection = rows;
        selectedGroup = group;
        limit = 12;
        const all = rows === items;
        const single = !all && rows.length === 1 && !group?.area;
        panel.hidden = false;
        document.body.classList.add('results-open');
        panel.classList.toggle('one-offer', single);
        back.hidden = all;
        search.value = '';
        search.hidden = single;
        area.hidden = !all;
        zoom.hidden = all || Boolean(group?.area);
        zoom.textContent = single ? 'Приблизить дом' : 'Приблизить';
        sort.hidden = single;
        byId('feed-heading').textContent = all ? 'Квартиры Москвы' : group?.area ? 'В этой зоне' : single ? 'Квартира на карте' : 'В этой группе';
        if (single) byId('feed-info').textContent = formatMoney(rows[0].price_per_m2) + '/м²';
        render();
        cards.scrollTop = 0;
        highlight(all || group?.area ? [] : rows);
    }
    function close() {
        panel.hidden = true;
        document.body.classList.remove('results-open');
        highlight([]);
    }
    search.oninput = () => { limit = 12; render(); cards.scrollTop = 0; };
    area.onclick = () => open(items.filter(inView), { area: true });
    sort.onchange = () => { limit = 12; render(); cards.scrollTop = 0; };
    zoom.onclick = () => focus(selectedGroup || selection[0], Boolean(selectedGroup));
    back.onclick = () => open(items);
    byId('feed-close').onclick = close;
    byId('feed-filter').onclick = () => { close(); filters(); };
    byId('open-results').onclick = () => open(items);
    byId('open-results').hidden = !items.length;
    cards.addEventListener('error', event => {
        if (event.target.tagName === 'IMG') event.target.closest('button')?.remove();
    }, true);
    cards.onclick = event => {
        if (event.target.id === 'feed-more') {
            const start = limit;
            limit += 12;
            event.target.remove();
            cards.insertAdjacentHTML('beforeend', visible.slice(start, limit).map(card).join(''));
            if (limit < visible.length) cards.append(event.target);
            return;
        }
        const row = event.target.closest('article');
        if (!row) return;
        const item = visible.find(entry => entry.id === Number(row.dataset.id));
        if (event.target.closest('.feed-picture')) {
            const img = dialog.querySelector('img');
            img.referrerPolicy = 'no-referrer';
            img.src = row.querySelector('img').src;
            img.alt = item.title;
            dialog.querySelector('p').textContent = item.address;
            dialog.showModal();
        } else if (event.target.closest('[data-focus]')) {
            focus(item, false);
            highlight([item]);
            cards.querySelector('.focused')?.classList.remove('focused');
            row.classList.add('focused');
        }
    };
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !panel.hidden && !dialog.open) close();
    });
    if (!mobile.matches && items.length) open(items);
    return {open, close};
}
