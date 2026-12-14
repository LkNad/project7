// Do not substitute stock images when the listing no longer has a working photo.
for (const image of document.querySelectorAll('.catalog-photo, .detail-photo, .property-photo')) {
    if (image.complete && !image.naturalWidth) image.remove();
    else image.addEventListener('error', () => {
        const card = image.parentElement;
        image.remove();
        card?.dispatchEvent(new Event('photo-missing', { bubbles: true }));
    }, { once: true });
}
