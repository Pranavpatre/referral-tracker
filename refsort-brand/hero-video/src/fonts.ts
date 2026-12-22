import {continueRender, delayRender, staticFile} from 'remotion';
const h = delayRender('fonts');
Promise.all(
  ([['Jakarta', 'jakarta-600.woff2', '600'], ['Inter', 'inter-400.woff2', '400'], ['Inter', 'inter-500.woff2', '500'],
    ['Inter', 'inter-600.woff2', '600'], ['Plex', 'plex-500.woff2', '500']] as const).map(async ([f, file, weight]) => {
    const face = new FontFace(f, `url(${staticFile(file)})`, {weight});
    document.fonts.add(await face.load());
  })
).then(() => continueRender(h));
export const C = {green: '#0E5A4E', mint: '#E2EFE9', ground: '#FAF8F4', beige: '#F1ECE2', ink: '#1A1712', muted: '#5E584F',
  border: '#E3DDD2', amber: '#F7EFE2', amberInk: '#8A5A12'};
