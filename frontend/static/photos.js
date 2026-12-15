// Capture errors for both initial and dynamically appended cards.
function removeBrokenPhoto(image) {
    if (!image.matches('.catalog-photo, .detail-photo, .property-photo')) return;
    const card = image.parentElement;
    image.remove();
    card?.dispatchEvent(new Event('photo-missing', { bubbles: true }));
}
document.addEventListener('error', event => {
    if (event.target instanceof HTMLImageElement) removeBrokenPhoto(event.target);
}, true);
for (const image of [...document.images]) {
    if (image.complete && !image.naturalWidth) removeBrokenPhoto(image);
}
