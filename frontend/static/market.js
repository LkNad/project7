(() => {
    const list = document.querySelector('#market-list');
    const cards = [...list.children];
    const search = document.querySelector('#market-search');
    const order = document.querySelector('#market-order');
    const photos = document.querySelector('#with-photo');
    const more = document.querySelector('#market-more');
    const normalize = value => value.toLowerCase().replaceAll('ё', 'е');
    const locations = new Map(cards.map(card => [card, normalize(card.dataset.location)]));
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
    let limit = 6;
    function display() {
        updateMapLink();
        const words = normalize(search.value).trim().split(/\s+/);
        let count = 0;
        for (const card of cards) {
            const matches = (!photos.checked || card.querySelector("img")) && words.every(word => locations.get(card).includes(word));
            if (matches) count++;
            card.hidden = !matches || count > limit;
        }
        document.querySelector('#market-total').textContent = count;
        document.querySelector('#market-empty').hidden = count !== 0;
        more.hidden = limit >= count;
        more.textContent = 'Показать ещё ' + Math.min(12, count - limit);
    }
    function sort() {
        const key = { asc: 'price', desc: 'price' }[order.value] || order.value;
        const direction = ['meter', 'asc'].includes(order.value) ? 1 : -1;
        cards.sort((a, b) => direction * (Number(a.dataset[key]) - Number(b.dataset[key])));
        list.append(...cards);
        limit = 6;
        display();
    }
    photos.addEventListener('change', () => { limit = 6; display(); });
    list.addEventListener('photo-missing', () => { if (photos.checked) display(); });
    order.addEventListener('change', sort);
    search.addEventListener('input', () => { limit = 6; display(); });
    more.addEventListener('click', () => { limit += 12; display(); });
    sort();
})();
