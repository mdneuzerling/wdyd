// The globe. Knows how to draw a world; app.js decides what to show.
import * as maplibregl from "./vendor/maplibre-gl.mjs";

const FONT = ["system-ui", "sans-serif"];
const STATES = ["grey", "orange", "red", "blue", "purple"];
// Zoom at which each kind of place gets its name.
const TIERS = { continent: 0, region: 2.6, country: 3.6, "city-state": 3.6, city: 4.8 };
const MARKS = { red: "▲", orange: "●" };
const CONFIDENCE = { high: [1, 0], medium: [4, 2], low: [1, 2] };
const BORDERS = { coast: 1, region: 1.4, country: 0.9, city: 0.5 };
const EMPTY = { type: "FeatureCollection", features: [] };

export function createMap(container, theme, onPick, selectable) {
  const map = new maplibregl.Map({
    container, style: style(theme), center: [0, 15], zoom: 1.8, maxZoom: 8,
    attributionControl: false, dragRotate: false, pitchWithRotate: false,
    touchPitch: false, keyboard: false,
  });
  map.touchZoomRotate.disableRotation();
  const ready = new Promise((resolve) => map.once("load", resolve));
  map.on("click", (event) => {
    const [hit] = map.queryRenderedFeatures(event.point, { layers: ["cells"] });
    const id = hit?.properties.id;
    onPick(id && selectable(id) ? id : null);
  });
  map.on("mousemove", "cells", (event) => {
    const { id } = event.features[0].properties;
    map.getCanvas().style.cursor = selectable(id) ? "pointer" : "";
  });
  map.on("mouseleave", "cells", () => (map.getCanvas().style.cursor = ""));

  let current = theme;
  const addHatch = () => {
    if (map.hasImage("hatch")) map.removeImage("hatch");
    map.addImage("hatch", hatch(current.hatch));
  };
  ready.then(addHatch);

  return {
    ready,
    setTheme(next) {
      current = next;
      for (const layer of style(next).layers) {
        for (const [name, value] of Object.entries(layer.paint ?? {})) {
          map.setPaintProperty(layer.id, name, value);
        }
      }
      addHatch();
    },
    draw(world, selected) {
      const { symbols } = world;
      // A selected type covers everything inside it. A container covers only its own land.
      const deep = symbols[selected]?.kind !== "container";
      const within = (id) => id === selected || (deep && id !== null && within(symbols[id]?.parent ?? null));
      const cells = world.cells.features.map((cell) => {
        const { id } = cell.properties;
        const { state, unreadable } = symbols[id];
        const chosen = selected !== null && within(id);
        return { ...cell, properties: { id, state, unreadable, selected: chosen } };
      });
      map.getSource("cells").setData({ type: "FeatureCollection", features: cells });
      map.getSource("borders").setData(world.borders);
      map.getSource("names").setData(points(symbols, (id, s) => ({
        at: s.label, properties: { text: title(s), place: s.place, rank: -s.size },
      })));
      map.getSource("marks").setData(points(symbols, (id, s) => MARKS[s.state] && {
        at: s.at, properties: { text: MARKS[s.state], state: s.state },
      }));
    },
    // Each line runs from the code that refers to the code referred to. Focused lines,
    // those of a selected place, also get arrows and the names of the places they reach.
    showLines(lines, focused = false, ends = {}) {
      map.getSource("lines").setData({
        type: "FeatureCollection",
        features: lines.map((line) => ({
          type: "Feature", properties: { confidence: line.confidence, focused },
          geometry: { type: "LineString", coordinates: line.path },
        })),
      });
      map.getSource("ends").setData(points(ends, (id, s) => ({
        at: s.at, properties: { text: s.name },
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

function title(symbol) {
  const { red, orange } = symbol.inside;
  const counts = [red && `▲${red}`, orange && `●${orange}`].filter(Boolean).join(" ");
  return counts ? `${symbol.name}\n${counts}` : symbol.name;
}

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

function style(theme) {
  const source = { type: "geojson", data: EMPTY };
  const state = ["match", ["get", "state"], ...STATES.flatMap((s) => [s, theme[s]]), theme.land];
  const text = { "text-color": theme.label, "text-halo-color": theme.labelHalo, "text-halo-width": 1.6 };
  return {
    version: 8,
    projection: { type: "globe" },
    sources: { cells: source, borders: source, lines: source, marks: source, names: source,
               ends: source },
    layers: [
      { id: "ocean", type: "background", paint: { "background-color": theme.ocean } },
      { id: "cells", type: "fill", source: "cells",
        paint: { "fill-color": state, "fill-outline-color": state } },
      { id: "unreadable", type: "fill", source: "cells", filter: ["==", ["get", "unreadable"], true],
        paint: { "fill-pattern": "hatch" } },
      { id: "selected", type: "fill", source: "cells", filter: ["==", ["get", "selected"], true],
        paint: { "fill-color": theme.selected, "fill-opacity": 0.18 } },
      ...["city", "country", "region", "coast"].map((level) => ({
        id: `border-${level}`, type: "line", source: "borders",
        minzoom: level === "city" ? 4 : 0,
        filter: ["==", ["get", "level"], level],
        paint: {
          "line-color": theme[level === "coast" ? "coast" : `${level}Border`],
          "line-width": BORDERS[level],
        },
      })),
      ...Object.entries(CONFIDENCE).map(([confidence, dashes]) => ({
        id: `lines-${confidence}`, type: "line", source: "lines",
        filter: ["==", ["get", "confidence"], confidence],
        paint: { "line-color": theme.line,
                 "line-width": ["case", ["get", "focused"], 2.2, 1],
                 "line-opacity": ["case", ["get", "focused"], 1, 0.35],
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
      ...["orange", "red"].map((mark) => ({
        id: `mark-${mark}`, type: "symbol", source: "marks",
        filter: ["==", ["get", "state"], mark],
        layout: {
          "text-field": ["get", "text"], "text-font": FONT,
          "text-size": ["interpolate", ["linear"], ["zoom"], 2, 7, 6, 20],
          // Every urgent mark is shown. Changed ones thin out rather than hide the land.
          "text-allow-overlap": mark === "red", "text-ignore-placement": mark === "red",
        },
        paint: { "text-color": theme[mark === "red" ? "mark" : "markOnOrange"] },
      })),
      // Later layers are placed first, so bigger kinds of place win a collision.
      ...Object.entries(TIERS).reverse().map(([place, minzoom]) => ({
        id: `name-${place}`, type: "symbol", source: "names", minzoom,
        filter: ["==", ["get", "place"], place],
        layout: {
          "text-field": ["get", "text"], "text-font": FONT,
          "text-size": place === "continent" ? 16 : place === "region" ? 13 : 12,
          "symbol-sort-key": ["get", "rank"], "text-offset": [0, 1], "text-anchor": "top",
        },
        paint: text,
      })),
      { id: "ends", type: "symbol", source: "ends",
        layout: { "text-field": ["get", "text"], "text-font": FONT, "text-size": 13,
                  "text-offset": [0, 0.8], "text-anchor": "top" },
        paint: text },
    ],
  };
}
