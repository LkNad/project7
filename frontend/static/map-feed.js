// Keep the selected group intact while the map moves or changes zoom.
function createMapFeed({total, requestCards, escapeHtml, formatMoney, focus, filters, highlight, inView}) {
    const byId = id => document.getElementById(id);
    const panel = byId('map-results');
    const cards = byId('feed-cards');
    const sort = byId('feed-sort');
    const search = byId('feed-search');
    const area = byId('feed-area');

    const zoom = byId('feed-zoom');
    const back = byId('feed-return');
    const dialog = byId('map-photo');
    const mobile = matchMedia('(max-width: 760px)');
    const items = null; // No explicit selection means the entire filtered catalog.
    let selection = items;
    let selectedGroup = null;
    let visible = [];
    let pending, timer;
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
                <span class="feed-price">${formatMoney(item.price)}</span>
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
    async function render(append = false) {
        clearTimeout(timer);
        pending?.abort();
        const controller = new AbortController();
        pending = controller;
        byId('feed-more')?.remove();
        if (!append) {
            cards.replaceChildren();
            visible = [];
        }
        try {
            if (panel.classList.contains('one-offer')) {
                visible = selection;
                cards.innerHTML = card(selection[0]);
                return;
            }
            const scope = selectedGroup?.area ? {bounds: selectedGroup.bounds} :
                selectedGroup ? {ids: selectedGroup.ids} : {};
            const result = await requestCards({...scope, query: search.value, sort: sort.value,
                offset: visible.length}, controller.signal);
            if (controller.signal.aborted) return;
            visible.push(...result.items);
            byId('feed-info').textContent = result.count ?
                'Объявлений: ' + result.count + ' · от ' + formatMoney(result.low) : 'Нет совпадений';
            cards.insertAdjacentHTML('beforeend', result.items.map(card).join('') +
                (visible.length < result.count ? '<button id="feed-more">Показать ещё</button>' : ''));
        } catch (error) {
            if (!controller.signal.aborted) {
                byId('feed-info').textContent = 'Не удалось загрузить объявления';
                cards.insertAdjacentHTML('beforeend', '<button id="feed-more">Повторить</button>');
            }
        }
    }
    function open(rows, group = null) {
        if (!total) return;
        selection = rows;
        selectedGroup = group;
        byId("feed-info").textContent = "Загрузка…";
        const all = rows === items;
        const single = !all && !group && rows.length === 1;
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
        highlight(rows || [], group?.ids);
    }
    function close() {
        pending?.abort();
        clearTimeout(timer);
        panel.hidden = true;
        document.body.classList.remove('results-open');
        highlight([]);
    }
    search.oninput = () => {
        pending?.abort();
        clearTimeout(timer);
        timer = setTimeout(() => render(), 200);
        cards.scrollTop = 0;
    };
    area.onclick = () => open([], {area: true, bounds: inView()});
    sort.onchange = () => { render(); cards.scrollTop = 0; };
    zoom.onclick = () => focus(selectedGroup || selection[0], Boolean(selectedGroup));
    back.onclick = () => open(items);
    byId('feed-close').onclick = close;
    byId('feed-filter').onclick = () => { close(); filters(); };
    byId('open-results').onclick = () => open(items);
    byId('open-results').hidden = !total;
    cards.addEventListener('error', event => {
        if (event.target.tagName === 'IMG') event.target.closest('button')?.remove();
    }, true);
    cards.onclick = event => {
        if (event.target.id === 'feed-more') {
            render(true);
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
        } else if (!event.target.closest('a')) {
            focus(item, false);
            highlight([item]);
            cards.querySelector('.focused')?.classList.remove('focused');
            row.classList.add('focused');
        }
    };
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && !panel.hidden && !dialog.open) close();
    });
    if (!mobile.matches && total) open(items);
    return {open, close};
}
