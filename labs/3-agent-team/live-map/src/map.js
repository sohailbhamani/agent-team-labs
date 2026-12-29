import { myLocation } from "./location.js";

// Free map tiles from OpenFreeMap. No key and no signup.
export const map = new maplibregl.Map({
  container: "map",
  style: "https://tiles.openfreemap.org/styles/positron",
  center: myLocation.center,
  zoom: 6,
});
