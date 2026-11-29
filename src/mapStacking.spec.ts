import { describe, it, expect } from 'vitest'
import coverageMap from './components/CoverageMap.vue?raw'

// jsdom does not compute stacking contexts, so this guards the source of the fix: the coverage map
// wrapper (which also holds z-[400] overlays) must be its own stacking context, otherwise Leaflet's
// panes (z-index up to 1000) paint over the sticky header. The global `.leaflet-container` rule in
// style.css covers the address picker.
describe('map stacking', () => {
  it('isolates the coverage map wrapper', () => {
    expect(coverageMap).toMatch(/<template>\s*<div class="relative isolate /)
  })
})
