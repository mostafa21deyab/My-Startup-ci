// Colour tests for the served-browser checks of the colour rule of the concept design (#95, #99) on Live and
// Investigate (green = running, amber = early warning only, red = fault only, grey stripes = stopped). Each takes
// a computed rgb() colour.

// Relative luminance of a computed rgb() colour, 0 (black) to 1 (white).
function luminance(rgb) {
  const [r, g, b] = rgb.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number).map(c => {
    c /= 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

// Hue (degrees) and chroma (0 grey to 1 fully saturated: max minus min channel) of a computed rgb() colour.
function hueChroma(rgb) {
  const [r, g, b] = rgb.match(/\d+(\.\d+)?/g).slice(0, 3).map(Number).map(c => c / 255);
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b);
  if (!d) return {hue: 0, chroma: 0};
  const hue = max === r ? 60 * (((g - b) / d) % 6) : max === g ? 60 * ((b - r) / d + 2) : 60 * ((r - g) / d + 4);
  return {hue: (hue + 360) % 360, chroma: d};
}
const grey = rgb => hueChroma(rgb).chroma < 0.1;
const tinted = (rgb, from, to, least = 0.35) => {
  const {hue, chroma} = hueChroma(rgb);
  return chroma > least && (from <= to ? hue >= from && hue <= to : hue >= from || hue <= to);
};
const red = rgb => tinted(rgb, 345, 12);
const amber = rgb => tinted(rgb, 28, 50);
// The concept's green is muted (chroma about 0.2), still far from grey's 0.1.
const green = rgb => tinted(rgb, 90, 165, 0.16);
const colours = image => image.match(/rgba?\([^)]*\)/g) || [];

module.exports = {luminance, hueChroma, grey, red, amber, green, colours};
