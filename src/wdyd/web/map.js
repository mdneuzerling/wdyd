// The globe. Knows how to draw a world; app.js decides what to show.
import * as maplibregl from "./vendor/maplibre-gl.mjs";

const FONT = ["system-ui", "sans-serif"];
// MapLibre reads the style from the first name. No font is called this, so the text falls
// through to the system font, slanted.
const ITALIC = ["any-italic", "system-ui", "sans-serif"];
const STATES = ["grey", "orange", "red", "blue"];
// Zoom at which each kind of place gets its name.
const TIERS = { continent: 0, country: 1.8, "city-state": 1.8, city: 3 };
const DETAIL_ZOOM = 4.5;
const MODULE_NAME_MAX_ZOOM = 5.2; // beyond this you are inside a module, among its objects
const CONFIDENCE = { high: [1, 0], medium: [4, 2], low: [1, 2] };
const BORDERS = { coast: 1, object: 2.6, member: 1 };
const EMPTY = { type: "FeatureCollection", features: [] };

export function createMap(container, theme, onPick) {
  const map = new maplibregl.Map({
    container, style: style(theme), center: [0, 15], zoom: 1.8, maxZoom: 8,
    attributionControl: false, dragRotate: false, pitchWithRotate: false,
    touchPitch: false, keyboard: false,
  });
  map.touchZoomRotate.disableRotation();
  const ready = new Promise((resolve) => map.once("load", resolve));
  // A name comes first: it is the way to pick something that is made of other things.
  const names = Object.keys(TIERS).map((place) => `name-${place}`);
  map.on("click", (event) => {
    const [name] = map.queryRenderedFeatures(event.point, { layers: names });
    const [cell] = map.queryRenderedFeatures(event.point, { layers: ["cells"] });
    onPick((name ?? cell)?.properties.id ?? null);
  });
  map.on("mousemove", "cells", () => (map.getCanvas().style.cursor = "pointer"));
  map.on("mouseleave", "cells", () => (map.getCanvas().style.cursor = ""));

  let current = theme;
  let icons = {}; // by file suffix
  const addImages = () => {
    for (const id of ["hatch", "oval"]) if (map.hasImage(id)) map.removeImage(id);
    map.addImage("hatch", hatch(current.hatch));
    map.addImage("oval", ...oval(current));
    for (const [suffix, { image, ink }] of Object.entries(icons)) {
      if (map.hasImage(`icon-${suffix}`)) map.removeImage(`icon-${suffix}`);
      map.addImage(`icon-${suffix}`, drawn(image, ink && current.label), { pixelRatio: 2 });
    }
  };
  ready.then(addImages);

  return {
    ready,
    async setIcons(found) {
      await Promise.all(Object.entries(found).map(async ([suffix, { icon, ink }]) => {
        const image = Object.assign(new Image(), { src: icon });
        await image.decode();
        icons[suffix] = { image, ink };
      }));
      addImages();
    },
    setTheme(next) {
      current = next;
      for (const layer of style(next).layers) {
        if (layer.layout?.["text-field"]) {  // names carry a colour of their own
          map.setLayoutProperty(layer.id, "text-field", layer.layout["text-field"]);
        }
        for (const [name, value] of Object.entries(layer.paint ?? {})) {
          map.setPaintProperty(layer.id, name, value);
        }
      }
      addImages();
    },
    // `view` says what is selected, and which land, coasts and names to show.
    draw(world, view) {
      const { symbols } = world;
      const cells = world.cells.features.filter((f) => view.land(f.properties.id)).map((cell) => {
        const { id } = cell.properties;
        const { state, unreadable } = symbols[id];
        return { ...cell, properties: { id, state, unreadable, selected: view.selected(id) } };
      });
      map.getSource("cells").setData({ type: "FeatureCollection", features: cells });
      map.getSource("borders").setData({
        type: "FeatureCollection",
        features: world.borders.features.filter(({ properties: { level, owners } }) =>
          level === "coast" ? view.coast(owners[0]) : owners.some(view.land)),
      });
      map.getSource("outlines").setData({
        type: "FeatureCollection",
        features: world.outlines.features
          .map((f) => ({ ...f, properties: { id: f.properties.id, state: symbols[f.properties.id].state } }))
          .filter((f) => f.properties.state !== "grey" && view.land(f.properties.id)),
      });
      map.getSource("names").setData(points(symbols, (id, s) => view.name(id) && ({
        at: s.label,
        properties: {
          name: s.name,
          // Only a module's badge carries the icon for its kind of file.
          ...(s.place === "continent" && icons[kindOf(s.file)] && { icon: `icon-${kindOf(s.file)}` }),
          // What has happened is written out, so that colour is never the only sign.
          term: { red: `${s.term} · important`, orange: `${s.term} · changed`,
                  blue: `${s.term} · ${s.mark}` }[s.state] ?? s.term,
          place: s.place,
          rank: (s.state === "red" ? -1e6 : 0) - s.size, // important places are named first
        },
      })));
    },
    // Each line runs from the code that refers to the code referred to. Focused lines,
    // those of a selected place, also get arrows and the names of the places they reach.
    showLines(lines, ends = {}) {
      map.getSource("lines").setData({
        type: "FeatureCollection",
        features: lines.map((line) => ({
          type: "Feature",
          properties: { confidence: line.confidence, focused: Boolean(line.focused),
                        module: Boolean(line.module), detail: Boolean(line.detail) },
          geometry: { type: "LineString", coordinates: line.path },
        })),
      });
      map.getSource("ends").setData(points(ends, (id, s) => ({
        at: s.at, properties: { name: s.name, term: s.term },
      })));
    },
    flyTo(symbol) {
      // No closer than this, so that what it connects to stays in view.
      map.flyTo({ center: symbol.at, zoom: Math.min(map.getZoom(), 4), duration: 900 });
    },
    lookAt(view) {
      map.jumpTo(view);
    },
  };
}

// The name, then quietly underneath it what kind of thing it names.
function named(theme) {
  const label = [["get", "name"], {},
    "\n", {},
    ["get", "term"], { "text-font": ["literal", ITALIC], "text-color": theme.labelMuted,
                       "font-scale": 0.85 }];
  return ["case", ["has", "icon"],
    ["format", ["image", ["get", "icon"]], {}, " ", {}, ...label],
    ["format", ...label]];
}

// A file's suffix, which says what kind it is.
const kindOf = (file) => file?.split(".").pop().toLowerCase();

function points(symbols, describe) {
  const features = [];
  for (const [id, symbol] of Object.entries(symbols)) {
    const found = describe(id, symbol);
    if (found) {
      features.push({
        type: "Feature", properties: { id, ...found.properties },
        geometry: { type: "Point", coordinates: found.at },
      });
    }
  }
  return { type: "FeatureCollection", features };
}

function hatch(colour) {
  const size = 16;
  const canvas = Object.assign(document.createElement("canvas"), { width: size, height: size });
  const context = canvas.getContext("2d");
  context.strokeStyle = colour;
  context.lineWidth = 3;
  for (let x = -size; x <= size; x += 8) {
    context.beginPath();
    context.moveTo(x, size);
    context.lineTo(x + size, 0);
    context.stroke();
  }
  return context.getImageData(0, 0, size, size);
}

// An icon as an image for the map, keeping its shape. `ink` repaints a one-colour mark.
function drawn(image, ink) {
  const height = 24; // shown at half this
  const width = Math.round(height * (image.naturalWidth / image.naturalHeight || 1));
  const canvas = Object.assign(document.createElement("canvas"), { width, height });
  const context = canvas.getContext("2d");
  context.drawImage(image, 0, 0, width, height);
  if (ink) {
    context.globalCompositeOperation = "source-in";
    context.fillStyle = ink;
    context.fillRect(0, 0, width, height);
  }
  return context.getImageData(0, 0, width, height);
}

// The shape behind a module's name, so that it cannot be taken for an object's. Returns
// the image and how it stretches: the ends stay round and the middle grows with the text.
function oval(theme) {
  const [width, height, radius] = [96, 72, 34];
  const canvas = Object.assign(document.createElement("canvas"), { width, height });
  const context = canvas.getContext("2d");
  context.beginPath();
  context.roundRect(2, 2, width - 4, height - 4, radius);
  context.fillStyle = theme.moduleName;
  context.fill();
  context.strokeStyle = theme.moduleNameEdge;
  context.lineWidth = 3;
  context.stroke();
  return [context.getImageData(0, 0, width, height), {
    pixelRatio: 2, stretchX: [[radius + 2, width - radius - 2]], stretchY: [[35, 37]],
    content: [14, 8, width - 14, height - 8],
  }];
}

function style(theme) {
  const source = { type: "geojson", data: EMPTY };
  const state = ["match", ["get", "state"], ...STATES.flatMap((s) => [s, theme[s]]), theme.land];
  const text = { "text-color": theme.label, "text-halo-color": theme.labelHalo, "text-halo-width": 1.6 };
  return {
    version: 8,
    projection: { type: "globe" },
    sources: { cells: source, borders: source, outlines: source, lines: source, names: source,
               ends: source },
    layers: [
      { id: "ocean", type: "background", paint: { "background-color": theme.ocean } },
      { id: "cells", type: "fill", source: "cells",
        paint: { "fill-color": state, "fill-outline-color": state } },
      { id: "unreadable", type: "fill", source: "cells", filter: ["==", ["get", "unreadable"], true],
        paint: { "fill-pattern": "hatch" } },
      { id: "selected", type: "fill", source: "cells", filter: ["==", ["get", "selected"], true],
        // Fainter over a changed place, so that its own colour still reads.
        paint: { "fill-color": theme.selected,
                 "fill-opacity": ["case", ["==", ["get", "state"], "grey"], 0.4, 0.15],
                 "fill-antialias": false } },
      ...["member", "object", "coast"].map((level) => ({
        id: `border-${level}`, type: "line", source: "borders",
        minzoom: level === "coast" ? 0 : 2.2,
        filter: ["==", ["get", "level"], level],
        paint: {
          "line-color": theme[level === "coast" ? "coast" : `${level}Border`],
          "line-width": BORDERS[level],
        },
      })),
      // A change to a module or class itself, not to anything inside it.
      { id: "outlines", type: "line", source: "outlines",
        paint: { "line-color": state, "line-width": 3 } },
      ...Object.entries(CONFIDENCE).map(([confidence, dashes]) => ({
        id: `lines-${confidence}`, type: "line", source: "lines",
        filter: ["==", ["get", "confidence"], confidence],
        paint: { "line-color": theme.line,
                 "line-width": ["case", ["get", "focused"], 2.2, ["get", "module"], 1.4, 1],
                 // Lines between objects that have not changed wait until you zoom in.
                 "line-opacity": ["step", ["zoom"],
                   ["case", ["get", "focused"], 1, ["get", "module"], 0.55, ["get", "detail"], 0, 0.3],
                   DETAIL_ZOOM,
                   ["case", ["get", "focused"], 1, ["get", "module"], 0.55, 0.3],
                   // Module lines go when the badges they join do.
                   MODULE_NAME_MAX_ZOOM,
                   ["case", ["get", "focused"], 1, ["get", "module"], 0, 0.3]],
                 "line-dasharray": dashes },
      })),
      { id: "arrows", type: "symbol", source: "lines", filter: ["==", ["get", "focused"], true],
        layout: {
          "symbol-placement": "line", "symbol-spacing": 80, "text-field": "▶", "text-font": FONT,
          "text-size": 12, "text-keep-upright": false,
          "text-allow-overlap": true, "text-ignore-placement": true,
        },
        paint: { "text-color": theme.line, "text-halo-color": theme.labelHalo,
                 "text-halo-width": 1 } },
      // Later layers are placed first, so bigger kinds of place win a collision.
      ...Object.entries(TIERS).reverse().map(([place, minzoom]) => ({
        id: `name-${place}`, type: "symbol", source: "names", minzoom,
        maxzoom: place === "continent" ? MODULE_NAME_MAX_ZOOM : 24,
        filter: ["==", ["get", "place"], place],
        layout: {
          "text-field": named(theme), "text-font": FONT,
          // Object names grow as you come closer, so that more of them fit from further out.
          "text-size": place === "continent" ? 15
            : ["interpolate", ["linear"], ["zoom"], 2, 10, 5, 13],
          "symbol-sort-key": ["get", "rank"],
          // Beside its point, on whichever side there is room.
          ...(place !== "continent" && {
            "text-variable-anchor": ["top", "bottom", "left", "right"], "text-radial-offset": 0.8,
            "text-justify": "auto", "text-padding": 0,
          }),
          // A module's badge sits on the point its lines join, and is never left out.
          ...(place === "continent" && {
            "text-offset": [0, 0], "text-anchor": "center",
            "text-allow-overlap": true, "icon-allow-overlap": true,
            "icon-image": "oval", "icon-text-fit": "both", "icon-text-fit-padding": [2, 6, 2, 6],
          }),
        },
        paint: text,
      })),
      { id: "ends", type: "symbol", source: "ends",
        layout: { "text-field": named(theme), "text-font": FONT, "text-size": 13,
                  "text-offset": [0, 0.8], "text-anchor": "top" },
        paint: text },
    ],
  };
}
