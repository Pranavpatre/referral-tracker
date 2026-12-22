# Home page video

The loop at the top of refsort.com: messy referral messages become one ranked shortlist. Everyone in it is made up.
Made with [Remotion](https://www.remotion.dev). To change it, edit `src/Hero.tsx`, then:

    npm install
    npx remotion render src/index.ts Hero out/hero.mp4 --codec=h264 --crf=31 --scale=0.75 --pixel-format=yuv420p --muted --x264-preset=slower
    npx remotion still src/index.ts Hero out/poster.png --frame=258 --scale=0.75
    npx remotion still src/index.ts Og out/og.png

Copy the results to `platform/assets/` as `hero.mp4` (keep it under 350 KB), `hero-poster.webp` and `og.png`.
