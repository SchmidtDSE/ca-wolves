# Voice-over outline for the GLEN tutorial

A draft for Carl to speak over the clean cut (`clean.mp4`, no captions). Each section starts at a
mark in the session (`events.json`); the times in the cut are in `clean.json`. The bold lines
carry the story, and the bullets are what is on screen and what can be said about it.

The framing follows the California Biodiversity Data Commons proposal: a system that lets
scientists ask "what changed, where, when, for which organisms, and in response to which
perturbation". The tutorial walks through one example of each: organisms (ungulates and wolves),
where (the territories and the H3 grid), when (the fire-year slider), and the perturbation (the
2021 fires).

## opening and fly-in

**Animals move across the West on a seasonal clock, and the records of those movements sit in
public data.**

- On screen: the globe with USGS migration routes of elk, mule deer and pronghorn playing on one
  calendar year, then a descent over the eastern Sierra Nevada (Casa Diablo, the Walker herds)
  north toward Lassen.
- The camera is flown through the live app; the dots are the app's own animated layer.

## overhead and sidebar

**This is a live map app, and what follows is a person and an agent working it.**

- The sidebar opens on the View tab: basemaps, the globe, and every layer in the catalog.

## wolves, info, raster, vector

**Every layer comes from one catalog, with a description that travels with it.**

- Wolf pack territories on, migrations off.
- The info button shows the catalog's description of the layer: source, date, caveats.
- A raster (species richness, a cloud-optimized GeoTIFF) and a vector layer (30x30 conserved
  areas, PMTiles).

## hexgrid

**Every dataset is also indexed to the H3 hexagon grid, which is how layers of different
resolution are joined.**

- The grid refines as the map zooms toward the Lassen pack territory.

## view, slider, drag

**The chat agent uses the same tools as the person at the map.**

- It frames the Lassen pack territory, then adds a slider on the CAL FIRE fire year.
- Dragging the slider filters the perimeters; at 2021 the year's fires sit over the territory.

## filter and habitat

**Questions become SQL over the same data, and the answers can be checked.**

- The agent filters to 2021 and reports how much of the territory burned and in which fires.
- It joins fires, CWHR habitat and the territory on the H3 grid and publishes the burned habitat
  as a new hex layer. The badge gives the agent's real working time.
- Pause on the answer: this is where to say what was learned.

## fly-out and end

**The same catalog extends beyond California.**

- Migrations return, and the camera flies east over the Great Basin to the Wyoming Range, where
  the Red Desert to Hoback mule deer migrate, then out to the globe.
- GLEN is open source at github.com/SchmidtDSE/glen.
