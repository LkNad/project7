// Only return to a different section of this site, never to an external referrer.
if (document.referrer) {
    const previous = new URL(document.referrer);
    const back = document.querySelector('[data-city-back]');
    if (previous.origin === location.origin && previous.pathname !== location.pathname) {
        back.href = previous.pathname + previous.search + previous.hash;
        back.addEventListener('click', event => {
            if (history.length > 1 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
                event.preventDefault();
                history.back();
            }
        });
    }
}
