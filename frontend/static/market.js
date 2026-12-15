(() => {
    const list = document.querySelector('#market-list');
    const cards = window.marketIndex;
    const search = document.querySelector('#market-search');
    const order = document.querySelector('#market-order');
    const photos = document.querySelector('#with-photo');
    const more = document.querySelector('#market-more');
    const normalize = value => value.toLowerCase().replaceAll('ё', 'е');
    const locations = new Map(cards.map(card => [card, normalize(card.location)]));
    photos.checked = new URL(location.href).searchParams.get('with_photo') === '1' &&
        new URL(location.href).searchParams.get('action') !== 'reset_filters';
    const mapLink = document.querySelector('.open-map');
    const mapUrl = new URL(mapLink.href);
    const filters = document.querySelector('#market-filters');
    function updateMapLink() {
        for (const key of ['price_min', 'price_max', 'district', 'rooms']) {
            const value = filters.elements[key].value;
            if (value) mapUrl.searchParams.set(key, value);
            else mapUrl.searchParams.delete(key);
        }
        if (search.value.trim()) mapUrl.searchParams.set('location', search.value.trim());
        else mapUrl.searchParams.delete('location');
        if (photos.checked) mapUrl.searchParams.set('photos', '1');
        else mapUrl.searchParams.delete('photos');
        mapLink.href = mapUrl.href;
    }
    filters.addEventListener('input', updateMapLink);
    search.addEventListener('keydown', event => {
        if (event.key === 'Enter') event.preventDefault();
    });
    let matches = [];
    let shown = 0;
    let pending;
    let timer;
    const cache = new Map([...list.children].map(node => [Number(node.dataset.id), node]));
    const index = new Map(cards.map(item => [item.id, item]));

    async function loadNext() {
        const batch = matches.slice(shown, shown + (shown ? 12 : 6));
        const missing = batch.filter(item => !cache.has(item.id));
        const controller = new AbortController();
        pending = controller;
        more.disabled = true;
        more.textContent = 'Загрузка…';
        try {
            if (missing.length) {
                const url = new URL('/market/cards', location.origin);
                url.search = location.search;
                url.searchParams.delete('card_id');
                missing.forEach(item => url.searchParams.append('card_id', item.id));
                const response = await fetch(url, {signal: controller.signal});
                if (!response.ok) throw new Error(response.status);
                const template = document.createElement('template');
                template.innerHTML = await response.text();
                if (controller.signal.aborted) return;
                for (const node of template.content.children) cache.set(Number(node.dataset.id), node);
            }
            list.append(...batch.map(item => cache.get(item.id)).filter(Boolean));
            shown += batch.length;
            document.dispatchEvent(new Event('market-rendered'));
            more.hidden = shown >= matches.length;
            more.textContent = 'Показать ещё ' + Math.min(12, matches.length - shown);
            if (cache.size > 60) {
                for (const [id, node] of cache) if (!node.isConnected) cache.delete(id);
            }
        } catch (error) {
            if (!controller.signal.aborted) {
                more.hidden = false;
                more.textContent = 'Повторить загрузку';
            }
        } finally {
            if (pending === controller) more.disabled = false;
        }
    }

    function display() {
        clearTimeout(timer);
        pending?.abort();
        updateMapLink();
        const words = normalize(search.value).trim().split(/\s+/);
        matches = cards.filter(item => (!photos.checked || item.photo) &&
            words.every(word => locations.get(item).includes(word)));
        const key = {asc: 'price', desc: 'price'}[order.value] || order.value;
        const direction = ['meter', 'asc', 'rating'].includes(order.value) ? 1 : -1;
        matches.sort((a, b) => direction * (a[key] - b[key]));
        document.querySelector('#market-total').textContent = matches.length;
        document.querySelector('#market-empty').hidden = matches.length !== 0;
        list.replaceChildren();
        shown = 0;
        more.hidden = !matches.length;
        loadNext();
    }
    photos.addEventListener('change', display);
    list.addEventListener('photo-missing', event => {
        const item = index.get(Number(event.target.dataset.id));
        if (item) item.photo = false;
        if (photos.checked) display();
    });
    order.addEventListener('change', display);
    search.addEventListener('input', () => {
        updateMapLink();
        clearTimeout(timer);
        timer = setTimeout(display, 220);
    });
    more.addEventListener('click', loadNext);
    display();
})();
