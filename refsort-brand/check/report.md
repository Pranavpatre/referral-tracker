# RefSort: check

**6 fail, 7 warn, 16 pass**

## FAIL
- [colour] "Paper" and "Beige" are the same colour to the eye (distance 3.6). Drop one.
- [colour] "Mint" and "Beige" are the same colour to the eye (distance 2.0). Drop one.
- [measured] lockup (board/lockup.png) is flat: 99% of it is four plain colours and it has no grain (0.05). Give it light, grain and shadow from kit.css, or build it on a picture.
- [measured] picture rack: only 8% of its colour is in the palette's hues. Make it again, or treat it with visual.mjs duotone.
- [measured] picture phone: only 59% of its colour is in the palette's hues. Make it again, or treat it with visual.mjs duotone.
- [measured] the symbol as a lit object is no longer the symbol: its silhouette agrees 4% with logo symbol (60% is the floor, 80%+ is right). Make the picture again with the symbol attached, or use visual.mjs emboss.

## WARN
- [colour] the brand colour #0E5A4E (teal) sits close to SuperMe (#484135, distance 8.9). On a street or a results page they will read as one company.
- [imagery] made but not used on any tile: hands.
- [measured] lockup and silhouette sit one above the other on almost the same ground. Alternate the grounds.
- [measured] app2 and visual3 sit one above the other on almost the same ground. Alternate the grounds.
- [measured] app0 and palette sit one above the other on almost the same ground. Alternate the grounds.
- [board] app0: printed matter floating on a colour. With an image model it is pasted on a photographed wall or lies on a photographed surface (.pasted, references/image.md).
- [imagery] 9 shots written; a full board needs ten (references/image.md, The pictures a board needs).

## PASS
- [strategy] one idea, 5 words: "The best fit on top."
- [colour] #1A1712 on #FAF8F4 (text): 16.85
- [colour] #FAF8F4 on #0E5A4E (text): 7.64
- [colour] #FAF8F4 on #1A1712 (text): 16.85
- [colour] #1A1712 on #E2EFE9 (text): 15.11
- [colour] #0E5A4E on #FAF8F4 (text): 7.64
- [colour] #0E5A4E on #E2EFE9 (text): 6.85
- [colour] #1A1712 on #F1ECE2 (text): 15.18
- [logo] the symbol has 36 points.
- [pixels] the favicon has its own ground plate.
- [pixels] the favicon holds at 16 px (35% ink, 55% survives).
- [pixels] the logo holds at its minimum size of 72 px (56% survives).
- [gradients] "Top of the pile" is defined in full (linear, grain 0.28).
- [gradients] "Night" is defined in full (radial, grain 0.32).
- [gradients] "Shortlist" is defined in full (mesh, grain 0.25).
- [board] the logo is on 4 photographed things.
