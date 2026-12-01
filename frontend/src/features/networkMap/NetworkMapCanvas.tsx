import { useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minimize2 } from "lucide-react";
import L from "leaflet";
import type { FeatureCollection, Feature, Geometry } from "geojson";
import "leaflet/dist/leaflet.css";
import { clusterNodes, clusterStatus, statusShares, spiderOffsets, longitude, regionIsoForName, STATUS_COLORS, type MapNode } from "./mapGeometry";

import regionNames from "./regionNames.json";
import { MapBranchNavigator } from "./MapBranchNavigator";

interface Props {
  geometry?: FeatureCollection;
  geoError: boolean;
  onGeometryRetry: () => void;
  nodes: MapNode[];
  bounds: number[][];
  focusKey: string;
  selectedId?: string;
  regionIso?: string;
  onSelect: (node: MapNode) => void;
  onOutlineRegion?: (iso: string) => void;
  onZoomOut: () => void;
  countryView: boolean;
  initialView?: { lat: number; lon: number; zoom: number };
  onViewportChange: (view: { lat: number; lon: number; zoom: number }) => void;
  ready: boolean;
  onOpenBranch: (node: MapNode) => void;
  navigationNodes: MapNode[];
  navigationEnabled: boolean;
  navigationLoading: boolean;
  navigationFailed: boolean;
  onNavigationRetry: () => void;
  areaLabel: string;
}

const regionStyle: L.PathOptions = {
  color: "#96afc5", weight: 1, fillColor: "#e4edf3", fillOpacity: 0.8, className: "map-region-boundary",
};

function outlineRegion(layer: L.GeoJSON, iso: string | undefined) {
  layer.setStyle(feature => feature?.properties?.shapeISO === iso && iso
    ? { ...regionStyle, color: "#000000", weight: 2.5 }
    : regionStyle);
  if (!iso) return;
  layer.eachLayer(area => {
    if (area instanceof L.Polygon && area.feature?.properties?.shapeISO === iso) area.bringToFront();
  });
}

export default function NetworkMapCanvas({ geometry, geoError, onGeometryRetry, nodes, bounds, focusKey, selectedId, regionIso, onSelect, onOutlineRegion, onZoomOut, countryView, initialView, onViewportChange, ready, onOpenBranch, navigationNodes, navigationEnabled, navigationLoading, navigationFailed, onNavigationRetry, areaLabel }: Props) {
  const stage = useRef<HTMLDivElement>(null);
  const fullscreenButton = useRef<HTMLButtonElement>(null);
  const nativeFullscreen = useRef(false);
  const preserveResizeUntil = useRef(0);
  const [fullscreen, setFullscreen] = useState(false);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markerLayer = useRef<L.LayerGroup | null>(null);
  const regionLayer = useRef<L.GeoJSON | null>(null);
  const outlinedIso = useRef(regionIso);
  const [overlap, setOverlap] = useState<MapNode[]>([]);
  const [zoom, setZoom] = useState(3);
  const [expanded, setExpanded] = useState<string | null>(null);
  const preview = navigationNodes.find(node => node.id === previewId);
  const displayedNodes = useMemo(() => navigationNodes.length && (zoom >= 9 || preview) ? navigationNodes : nodes, [navigationNodes, nodes, zoom, preview]);
  const lastFocus = useRef("");
  const programmaticUntil = useRef(0);
  const savedView = useRef(initialView);
  const country = useRef(countryView);
  const viewport = useRef(onViewportChange);
  const selection = useRef(onSelect);
  const previewRegion = useRef(onOutlineRegion);
  const zoomOut = useRef(onZoomOut);
  const openBranch = useRef(onOpenBranch);
  useEffect(() => { openBranch.current = onOpenBranch; }, [onOpenBranch]);
  useEffect(() => { selection.current = onSelect; previewRegion.current = onOutlineRegion; zoomOut.current = onZoomOut; viewport.current = onViewportChange; }, [onSelect, onOutlineRegion, onZoomOut, onViewportChange]);
  useEffect(() => {
    outlinedIso.current = regionIso;
    if (regionLayer.current) outlineRegion(regionLayer.current, regionIso);
  }, [regionIso]);
  useEffect(() => { country.current = countryView; }, [countryView]);
  useEffect(() => {
    const changed = () => {
      preserveResizeUntil.current = performance.now() + 600;
      if (document.fullscreenElement === stage.current) { nativeFullscreen.current = true; setFullscreen(true); }
      else if (nativeFullscreen.current) { nativeFullscreen.current = false; setFullscreen(false); }
    };
    document.addEventListener("fullscreenchange", changed);
    return () => document.removeEventListener("fullscreenchange", changed);
  }, []);
  useEffect(() => {
    if (!fullscreen) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    fullscreenButton.current?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        preserveResizeUntil.current = performance.now() + 600;
        if (document.fullscreenElement === stage.current) void document.exitFullscreen();
        else setFullscreen(false);
      }
      if (event.key !== "Tab") return;
      const controls = [...(stage.current?.querySelectorAll<HTMLElement>('button:not(:disabled),a[href],[tabindex]:not([tabindex="-1"])') ?? [])].filter(element => element.getClientRects().length);
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", keydown);
    return () => { document.body.style.overflow = overflow; document.removeEventListener("keydown", keydown); if (previousFocus?.isConnected) previousFocus.focus(); };
  }, [fullscreen]);
  const toggleFullscreen = async () => {
    preserveResizeUntil.current = performance.now() + 600;
    if (fullscreen) {
      if (document.fullscreenElement === stage.current) await document.exitFullscreen();
      else setFullscreen(false);
    } else {
      setFullscreen(true);
      if (stage.current?.requestFullscreen) {
        try { await stage.current.requestFullscreen(); } catch { setFullscreen(true); }
      }
    }
  };
  const previewBranch = (node: MapNode | null) => {
    setPreviewId(node?.id ?? null);
    const map = mapRef.current;
    if (!node?.coordinate || !map) return;
    programmaticUntil.current = performance.now() + 800;
    map.stop();
    const targetZoom = Math.max(11, map.getZoom());
    const projected = map.project([node.coordinate.latitude, longitude(node.coordinate.longitude)], targetZoom);
    const center = map.unproject(projected.add([0, map.getSize().y * 0.18]), targetZoom);
    map.flyTo(center, targetZoom, { duration: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 0.45 });
  };
  useEffect(() => {
    if (!container.current) return;
    const map = L.map(container.current, { center: [63, 100], zoom: 3, minZoom: 1, maxZoom: 18, zoomControl: true, attributionControl: false });
    mapRef.current = map;
    if (savedView.current) {
      const { lat, lon, zoom } = savedView.current;
      map.setView([lat, lon], zoom, { animate: false });
      setZoom(zoom);
    } else if (country.current) {
      map.fitBounds([[41, 19], [81, 191]], { padding: [12, 12], maxZoom: 3, animate: false });
      setZoom(map.getZoom());
    }
    map.getContainer().dataset.moving = "false";
    map.on("movestart", () => { map.getContainer().dataset.moving = "true"; });
    map.zoomControl.setPosition("topright");
    map.zoomControl.getContainer()?.querySelector(".leaflet-control-zoom-in")?.setAttribute("aria-label", "Приблизить карту");
    map.zoomControl.getContainer()?.querySelector(".leaflet-control-zoom-out")?.setAttribute("aria-label", "Отдалить карту");
    markerLayer.current = L.layerGroup().addTo(map);
    let previous = map.getZoom();
    map.on("zoomend", () => {
      const current = map.getZoom();
      setZoom(current);
      if (current < previous && current < 11) { setExpanded(null); setOverlap([]); }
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
    map.on("moveend", () => { map.getContainer().dataset.moving = "false"; if (lastFocus.current) { const center = map.getCenter(); viewport.current({ lat: center.lat, lon: center.lng, zoom: map.getZoom() }); } });
    const observer = new ResizeObserver(() => {
      map.invalidateSize({ pan: false });
      if (country.current && lastFocus.current && performance.now() > preserveResizeUntil.current) {
        programmaticUntil.current = performance.now() + 400;
        map.fitBounds([[41, 19], [81, 191]], { padding: [12, 12], maxZoom: 3, animate: false });
      }
    });
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      map.off();
      map.stop();
      map.remove();
      markerLayer.current = null;
      regionLayer.current = null;
      mapRef.current = null;
    };
  }, []);
  const latestNodes = useRef(nodes);
  useEffect(() => { latestNodes.current = nodes; }, [nodes]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !geometry) return;
    const layer = L.geoJSON(geometry, {
      coordsToLatLng: coords => L.latLng(coords[1], longitude(coords[0])),
      style: regionStyle,
      onEachFeature: (feature: Feature<Geometry>, featureLayer) => {
        const iso = String(feature.properties?.shapeISO ?? "");
        const label = document.createElement("span");
        label.textContent = (regionNames as Record<string, string>)[iso] ?? "Регион России";
        featureLayer.on("add", () => {
          const element = (featureLayer as L.Polygon).getElement();
          element?.setAttribute("data-region-iso", iso);
          element?.setAttribute("aria-label", label.textContent ?? "Регион России");
        });
        featureLayer.bindTooltip(label, { className: "map-region-tooltip", sticky: true });
        featureLayer.on("click", () => {
          const candidate = latestNodes.current.find(node => node.kind === "region" && regionIsoForName(node.name) === iso);
          if (candidate) selection.current(candidate);
          else if (iso && iso !== outlinedIso.current) previewRegion.current?.(iso);
        });
      },
    }).addTo(map);
    layer.bringToBack();
    regionLayer.current = layer;
    outlineRegion(layer, outlinedIso.current);
    return () => {
      layer.remove();
      regionLayer.current = null;
    };
  }, [geometry]);
  useEffect(() => {
    const map = mapRef.current, layer = markerLayer.current;
    if (!map || !layer) return;
    layer.clearLayers();
    if (!ready) return;
    const palette = { ...STATUS_COLORS, warning: getComputedStyle(map.getContainer()).getPropertyValue("--color-warning-marker").trim() || STATUS_COLORS.warning };
    const drawPin = (node: MapNode, position: L.LatLng, schematic = false) => {
      const icon = document.createElement("div"); icon.className = node.id === (preview?.id ?? selectedId) ? "map-pin map-marker-selected" : "map-pin";
      icon.style.background = palette[node.status]; icon.style.width = "24px"; icon.style.height = "24px";
      const marker = L.marker(position, { icon: L.divIcon({ html: icon, className: "map-pin-marker", iconSize: [24, 24], iconAnchor: [12, 12] }), keyboard: true, riseOnHover: true }).addTo(layer);
      const label = document.createElement("div");
      const title = document.createElement("strong"); title.textContent = `ОПС № ${node.name}`; label.append(title);
      const info = document.createElement("p"); info.textContent = node.address; label.append(info);
      const state = document.createElement("p"); state.textContent = { normal: "Норма", warning: "Есть замечания", critical: "Критическое состояние", unknown: "Нет данных" }[node.status]; label.append(state);
      if (schematic) { const note = document.createElement("small"); note.textContent = "Общая координата — точки раскрыты схематически"; label.append(note); }
      marker.bindTooltip(label, { direction: "top", offset: [0, -14], className: "map-status-tooltip" });
      marker.on("click", () => openBranch.current(node));
      marker.getElement()?.setAttribute("aria-label", `Открыть ОПС № ${node.name}`);
    };
    const distinct = displayedNodes.filter(node => node.kind === "branch" && node.coordinate);
    const seenCoordinates = new Set<string>();
    const points = distinct.filter(node => { const key = `${node.coordinate!.latitude}:${node.coordinate!.longitude}`; if (seenCoordinates.has(key)) return false; seenCoordinates.add(key); return true; });
    if (map.getZoom() >= 9) for (let index = 1; index < points.length; index++) {
      const current = points[index]!;
      const near = points.slice(0, index).reduce((best, node) => map.distance([current.coordinate!.latitude, longitude(current.coordinate!.longitude)], [node.coordinate!.latitude, longitude(node.coordinate!.longitude)]) < map.distance([current.coordinate!.latitude, longitude(current.coordinate!.longitude)], [best.coordinate!.latitude, longitude(best.coordinate!.longitude)]) ? node : best, points[0]!);
      L.polyline([[near.coordinate!.latitude, longitude(near.coordinate!.longitude)], [current.coordinate!.latitude, longitude(current.coordinate!.longitude)]], { color: near.status === current.status ? palette[current.status] : "#98aaba", opacity: 0.55, weight: 2, interactive: false, className: "map-state-link" }).addTo(layer);
    }
    const clusters = clusterNodes(displayedNodes, (lat, lon) => map.project([lat, lon], map.getZoom()));
    for (const group of clusters) {
      const first = group.find(node => node.id === (preview?.id ?? selectedId)) ?? group[0];
      if (!first?.coordinate) continue;
      const point: L.LatLngExpression = [first.coordinate.latitude, longitude(first.coordinate.longitude)];
      const groupKey = group.map(node => node.id).sort().join(":");
      if (group.length > 1 && first.kind === "branch" && (map.getZoom() >= 11 || expanded === groupKey)) {
        const ordered = [...group].sort((a, b) => a.id.localeCompare(b.id));
        const center = map.latLngToLayerPoint(L.latLng(point));
        const offsets = spiderOffsets(ordered.length);
        ordered.forEach((node, index) => {
          const offset = offsets[index]!;
          const display = map.layerPointToLatLng(L.point(center.x + offset.x, center.y + offset.y));
          L.polyline([point, display], { color: palette[node.status], weight: 2, opacity: 0.7, interactive: false, className: "map-state-link map-spider-link" }).addTo(layer);
          drawPin(node, display, true);
        });
        continue;
      }
      const status = clusterStatus(group);
      const count = group.reduce((total, node) => total + node.branch_count, 0);
      const shares = statusShares(group);
      const isGroup = group.length > 1 || first.kind !== "branch";
      const size = isGroup ? Math.min(66, 36 + Math.log2(count + 1) * 3) : 24;
      const icon = document.createElement("div");
      icon.className = isGroup ? "map-pie" : "map-pin";
      icon.style.width = `${size}px`; icon.style.height = `${size}px`;
      let angle = 0;
      const sectors = (Object.keys(shares) as (keyof typeof shares)[]).filter(key => shares[key] > 0).map(key => {
        const start = angle; angle += shares[key] / Math.max(1, count) * 360;
        return `${palette[key]} ${start}deg ${angle}deg`;
      });
      icon.style.background = isGroup ? `conic-gradient(${sectors.join(",")})` : palette[status];
      if (shares.critical > 0) icon.classList.add("map-pie-critical");
      if (first.id === (preview?.id ?? selectedId)) icon.classList.add("map-marker-selected");
      if (isGroup) { const center = document.createElement("span"); center.textContent = String(count); icon.append(center); }
      const label = document.createElement("div");
      const title = document.createElement("strong"); title.textContent = isGroup ? (group.length === 1 ? first.name : `${group.length} объектов`) : `ОПС № ${first.name}`; label.append(title);
      for (const text of [`Отделений: ${count}`, `Норма: ${shares.normal}`, `Замечания: ${shares.warning}`, `Критические: ${shares.critical}`, `Нет данных: ${shares.unknown}`]) { const row = document.createElement("div"); row.textContent = text; label.append(row); }
      if (isGroup) { const note = document.createElement("small"); note.textContent = "Нажмите, чтобы раскрыть объекты"; label.append(note); }
      const marker = L.marker(point, { icon: L.divIcon({ html: icon, className: isGroup ? "map-pie-marker" : "map-pin-marker", iconSize: [size, size], iconAnchor: [size / 2, size / 2] }), keyboard: true, riseOnHover: true }).addTo(layer);
      marker.bindTooltip(label, { direction: "top", offset: [0, -size / 2], className: "map-status-tooltip" });
      const select = () => {
        if (group.length === 1) { setOverlap([]); if (first.kind === "branch") openBranch.current(first); else selection.current(first); return; }
        const same = group.every(node => node.coordinate?.latitude === first.coordinate?.latitude && node.coordinate?.longitude === first.coordinate?.longitude);
        if (first.kind === "branch" && (same || map.getZoom() >= 11)) {
          programmaticUntil.current = performance.now() + 750;
          setExpanded(groupKey); setOverlap([]);
        }
        else if (same || map.getZoom() >= 17) setOverlap(group);
        else map.fitBounds(L.latLngBounds(group.map(n => [n.coordinate!.latitude, longitude(n.coordinate!.longitude)])), { padding: [55, 55], maxZoom: map.getZoom() + 3 });
      };
      marker.on("click", select);
      const element = marker.getElement();
      if (element) {
        element.setAttribute("data-node-kind", first.kind);
        element.setAttribute("aria-label", label.textContent ?? first.name);
        element.addEventListener("keydown", event => { if ((event as KeyboardEvent).key === " ") { event.preventDefault(); select(); } });
      }
    }
  }, [displayedNodes, selectedId, zoom, expanded, ready, preview]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    if (lastFocus.current === focusKey) return;
    const restore = lastFocus.current === "" && savedView.current;
    lastFocus.current = focusKey;
    programmaticUntil.current = performance.now() + 750;
    setOverlap([]); setExpanded(null); setPreviewId(null);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (restore) map.setView([restore.lat, restore.lon], restore.zoom, { animate: false });
    else if (countryView) map.flyToBounds([[41, 19], [81, 191]], { padding: [12, 12], maxZoom: 3, duration: reduced ? 0 : 0.55 });
    else if (bounds.length === 2) map.flyToBounds(bounds as L.LatLngBoundsExpression, { padding: [55, 55], maxZoom: selectedId ? 14 : 10, duration: reduced ? 0 : 0.55 });
    else map.setView([63, 100], 3, { animate: !reduced });
  }, [bounds, focusKey, selectedId, countryView, ready]);
  return <div ref={stage} className={`network-map-stage${fullscreen ? " map-fullscreen" : ""}`} role={fullscreen ? "dialog" : undefined} aria-modal={fullscreen || undefined} aria-label={fullscreen ? "Полноэкранная карта сети ОПС" : undefined}>
    <div ref={container} className="network-map-canvas" role="region" aria-label="Интерактивная карта России" />
    <div className="map-canvas-actions"><button ref={fullscreenButton} type="button" onClick={() => void toggleFullscreen()} aria-label={fullscreen ? "Свернуть карту" : "На весь экран"} title={fullscreen ? "Свернуть карту (Esc)" : "На весь экран"}>{fullscreen ? <Minimize2 size={19} aria-hidden="true" /> : <Maximize2 size={19} aria-hidden="true" />}</button>{fullscreen ? <span>{areaLabel}</span> : null}</div>
    {navigationEnabled ? <MapBranchNavigator branches={navigationNodes} activeId={preview?.id ?? null} loading={navigationLoading} failed={navigationFailed} onRetry={onNavigationRetry} onChange={previewBranch} onOpen={onOpenBranch} /> : null}
    {geoError ? <div className="map-float-message" role="alert">Границы не загрузились. Маркеры и список доступны. <button type="button" onClick={onGeometryRetry}>Повторить</button></div> : null}
    {ready && overlap.length ? <div className="map-overlap" role="region" aria-label="Объекты с близкими координатами"><div className="map-card-heading"><strong>Объекты в этой точке</strong><button type="button" onClick={() => setOverlap([])}>Закрыть</button></div>{overlap.map(node => <button key={node.id} type="button" onClick={() => { setOverlap([]); if (node.kind === "branch") openBranch.current(node); else selection.current(node); }}><i style={{ background: STATUS_COLORS[node.status] }} />{node.name} · {node.address || `${node.branch_count} ОПС`}</button>)}</div> : null}
  </div>;
}
