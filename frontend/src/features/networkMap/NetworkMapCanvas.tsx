import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import type { GeoJsonObject, Feature, Geometry } from "geojson";
import "leaflet/dist/leaflet.css";
import { clusterNodes, clusterStatus, longitude, STATUS_COLORS, STATUS_LABELS, type MapNode } from "./mapGeometry";

interface Props {
  nodes: MapNode[];
  bounds: number[][];
  focusKey: string;
  selectedId?: string;
  onSelect: (node: MapNode) => void;
  onZoomOut: () => void;
  countryView: boolean;
  initialView?: { lat: number; lon: number; zoom: number };
  onViewportChange: (view: { lat: number; lon: number; zoom: number }) => void;
  ready: boolean;
}

export default function NetworkMapCanvas({ nodes, bounds, focusKey, selectedId, onSelect, onZoomOut, countryView, initialView, onViewportChange, ready }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markerLayer = useRef<L.LayerGroup | null>(null);
  const [geoError, setGeoError] = useState(false);
  const [overlap, setOverlap] = useState<MapNode[]>([]);
  const [zoom, setZoom] = useState(3);
  const lastFocus = useRef("");
  const programmaticUntil = useRef(0);
  const savedView = useRef(initialView);
  const country = useRef(countryView);
  const viewport = useRef(onViewportChange);
  const selection = useRef(onSelect);
  const zoomOut = useRef(onZoomOut);
  useEffect(() => { selection.current = onSelect; zoomOut.current = onZoomOut; viewport.current = onViewportChange; }, [onSelect, onZoomOut, onViewportChange]);
  useEffect(() => { country.current = countryView; }, [countryView]);
  useEffect(() => {
    if (!container.current) return;
    const map = L.map(container.current, { center: [63, 100], zoom: 3, minZoom: 1, maxZoom: 18, zoomControl: true, attributionControl: true });
    mapRef.current = map;
    map.attributionControl.addAttribution('<a href="https://www.geoboundaries.org/">geoBoundaries</a> · <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap, ODbL</a>');
    map.zoomControl.setPosition("topright");
    map.zoomControl.getContainer()?.querySelector(".leaflet-control-zoom-in")?.setAttribute("aria-label", "Приблизить карту");
    map.zoomControl.getContainer()?.querySelector(".leaflet-control-zoom-out")?.setAttribute("aria-label", "Отдалить карту");
    markerLayer.current = L.layerGroup().addTo(map);
    const controller = new AbortController();
    fetch("/geo/russia-regions.geojson", { signal: controller.signal }).then(response => {
      if (!response.ok) throw new Error("Границы недоступны");
      return response.json();
    }).then((geo: GeoJsonObject) => {
      const layer = L.geoJSON(geo, {
        coordsToLatLng: coords => L.latLng(coords[1], longitude(coords[0])),
        style: { color: "#96afc5", weight: 1, fillColor: "#e4edf3", fillOpacity: 0.8 },
        onEachFeature: (feature: Feature<Geometry>, featureLayer) => {
          const label = document.createElement("span");
          label.textContent = String(feature.properties?.shapeName ?? "Регион");
          featureLayer.bindTooltip(label);
          featureLayer.on("click", () => {
            const area = featureLayer as L.Polygon;
            const candidate = latestNodes.current.find(node => node.kind === "region" && node.coordinate && area.getBounds().contains([node.coordinate.latitude, longitude(node.coordinate.longitude)]));
            if (candidate) selection.current(candidate);
          });
        },
      }).addTo(map);
      layer.bringToBack();
    }).catch(error => { if (error.name !== "AbortError") setGeoError(true); });
    let previous = map.getZoom();
    map.on("zoomend", () => {
      const current = map.getZoom();
      setZoom(current);
      if (performance.now() > programmaticUntil.current) {
        if (current < previous && (current < 4 || (current < 7 && previous >= 7))) zoomOut.current();
        if (current > previous) {
          const center = map.getCenter();
          const candidates = latestNodes.current.filter(node => node.coordinate && ((node.kind === "region" && current >= 5) || (node.kind === "settlement" && current >= 9)) && map.getBounds().contains([node.coordinate.latitude, longitude(node.coordinate.longitude)]));
          candidates.sort((a, b) => map.distance(center, [a.coordinate!.latitude, longitude(a.coordinate!.longitude)]) - map.distance(center, [b.coordinate!.latitude, longitude(b.coordinate!.longitude)]));
          if (candidates[0]) selection.current(candidates[0]);
        }
      }
      previous = current;
    });
    map.on("moveend", () => { if (lastFocus.current) { const center = map.getCenter(); viewport.current({ lat: center.lat, lon: center.lng, zoom: map.getZoom() }); } });
    const observer = new ResizeObserver(() => {
      map.invalidateSize({ pan: false });
      if (country.current && lastFocus.current) {
        programmaticUntil.current = performance.now() + 400;
        map.fitBounds([[41, 19], [81, 191]], { padding: [12, 12], maxZoom: 3, animate: false });
      }
    });
    observer.observe(container.current);
    return () => { controller.abort(); observer.disconnect(); map.remove(); mapRef.current = null; };
  }, []);
  const latestNodes = useRef(nodes);
  useEffect(() => { latestNodes.current = nodes; }, [nodes]);
  useEffect(() => {
    const map = mapRef.current, layer = markerLayer.current;
    if (!map || !layer) return;
    layer.clearLayers();
    const clusters = clusterNodes(nodes, (lat, lon) => map.project([lat, lon], map.getZoom()));
    for (const group of clusters) {
      const first = group.find(node => node.id === selectedId) ?? group[0];
      if (!first?.coordinate) continue;
      const point: L.LatLngExpression = [first.coordinate.latitude, longitude(first.coordinate.longitude)];
      const status = clusterStatus(group);
      const count = group.reduce((total, node) => total + node.branch_count, 0);
      const marker = L.circleMarker(point, { radius: group.length > 1 ? 19 : first.kind === "branch" ? 10 : 17,
        color: first.id === selectedId ? "#124d9a" : "#fff", weight: first.id === selectedId ? 4 : 2,
        fillColor: STATUS_COLORS[status], fillOpacity: 0.96 }).addTo(layer);
      const label = document.createElement("div");
      label.textContent = group.length > 1 ? `${group.length} объектов · ${count} ОПС · ${STATUS_LABELS[status]}` : `${first.name} · ${count} ОПС · ${STATUS_LABELS[status]}${first.rank ? ` · Место ${first.rank}` : ""}`;
      if (group.length === 1 && first.counts) label.textContent += ` · Норма ${first.counts.normal ?? 0}, замечания ${first.counts.warning ?? 0}, критические ${first.counts.critical ?? 0}, нет данных ${first.counts.unknown ?? 0}`;
      marker.bindTooltip(label);
      const select = () => {
        if (group.length === 1) { setOverlap([]); selection.current(first); return; }
        const same = group.every(node => node.coordinate?.latitude === first.coordinate?.latitude && node.coordinate?.longitude === first.coordinate?.longitude);
        if (same || map.getZoom() >= 17) setOverlap(group);
        else map.fitBounds(L.latLngBounds(group.map(n => [n.coordinate!.latitude, longitude(n.coordinate!.longitude)])), { padding: [55, 55], maxZoom: map.getZoom() + 3 });
      };
      marker.on("click", select);
      const element = marker.getElement();
      if (element) {
        element.setAttribute("role", "button"); element.setAttribute("tabindex", "0");
        element.setAttribute("aria-label", label.textContent ?? first.name);
        element.addEventListener("keydown", event => { if ((event as KeyboardEvent).key === "Enter" || (event as KeyboardEvent).key === " ") { event.preventDefault(); select(); } });
      }
      if (group.length > 1 || first.kind !== "branch") {
        const badge = document.createElement("span"); badge.textContent = String(count);
        L.marker(point, { interactive: false, keyboard: false, icon: L.divIcon({ html: badge, className: "map-count", iconSize: [30, 18], iconAnchor: [15, 9] }) }).addTo(layer);
      }
    }
  }, [nodes, selectedId, zoom]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    if (lastFocus.current === focusKey) return;
    const restore = lastFocus.current === "" && savedView.current;
    lastFocus.current = focusKey;
    programmaticUntil.current = performance.now() + 750;
    setOverlap([]);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (restore) map.setView([restore.lat, restore.lon], restore.zoom, { animate: false });
    else if (countryView) map.flyToBounds([[41, 19], [81, 191]], { padding: [12, 12], maxZoom: 3, duration: reduced ? 0 : 0.55 });
    else if (bounds.length === 2) map.flyToBounds(bounds as L.LatLngBoundsExpression, { padding: [55, 55], maxZoom: selectedId ? 14 : 10, duration: reduced ? 0 : 0.55 });
    else map.setView([63, 100], 3, { animate: !reduced });
  }, [bounds, focusKey, selectedId, countryView, ready]);
  return <div className="network-map-stage">
    <div ref={container} className="network-map-canvas" role="region" aria-label="Интерактивная карта России" />
    {geoError ? <div className="map-float-message" role="alert">Границы не загрузились. Маркеры и список доступны. <button onClick={() => window.location.reload()}>Обновить</button></div> : null}
    {overlap.length ? <div className="map-overlap" role="region" aria-label="Объекты с близкими координатами"><div className="map-card-heading"><strong>Объекты в этой точке</strong><button type="button" onClick={() => setOverlap([])}>Закрыть</button></div>{overlap.map(node => <button key={node.id} type="button" onClick={() => { setOverlap([]); selection.current(node); }}><i style={{ background: STATUS_COLORS[node.status] }} />{node.name} · {node.address || `${node.branch_count} ОПС`}</button>)}</div> : null}
  </div>;
}
