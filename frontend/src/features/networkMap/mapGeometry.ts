import type { components } from "../../shared/api/schema";
import regionNames from "./regionNames.json";

export type MapNode = components["schemas"]["MapNode"];
export type MapData = components["schemas"]["MapResponse"];
export const STATUS_LABELS = { normal: "Норма", warning: "Замечания", critical: "Критическое состояние", unknown: "Недостаточно данных для оценки" };
export const STATUS_COLORS = { normal: "#26835c", warning: "#efd119", critical: "#d64e4e", unknown: "#8495a8" };
export const KIND_LABELS = { region: "Регионы", settlement: "Населённые пункты", branch: "Отделения", network: "Сети" };

function normalizeRegionName(name: string) {
  return name.trim().toLocaleLowerCase("ru").replace(/^г\.\s*/u, "").replaceAll("ё", "е");
}

const regionIsoByName = new Map(
  Object.entries(regionNames).map(([iso, name]) => [normalizeRegionName(name), iso]),
);

export function regionIsoForName(name: string) {
  return regionIsoByName.get(normalizeRegionName(name));
}

export function longitude(value: number) { return value < 0 ? value + 360 : value; }

export function clusterNodes(nodes: MapNode[], project: (lat: number, lon: number) => { x: number; y: number }, radius = 45) {
  const groups: { nodes: MapNode[]; x: number; y: number }[] = [];
  const cells = new Map<string, number[]>();
  for (const node of nodes) {
    if (!node.coordinate) continue;
    const point = project(node.coordinate.latitude, longitude(node.coordinate.longitude));
    const cx = Math.floor(point.x / radius), cy = Math.floor(point.y / radius);
    let found = -1;
    for (let dx = -1; dx <= 1 && found < 0; dx++) for (let dy = -1; dy <= 1 && found < 0; dy++) {
      for (const index of cells.get(`${cx + dx}:${cy + dy}`) ?? []) {
        const group = groups[index];
        if (group && Math.hypot(group.x - point.x, group.y - point.y) < radius) { found = index; break; }
      }
    }
    if (found >= 0) groups[found]!.nodes.push(node);
    else {
      const key = `${cx}:${cy}`;
      cells.set(key, [...(cells.get(key) ?? []), groups.length]);
      groups.push({ nodes: [node], x: point.x, y: point.y });
    }
  }
  return groups.map(group => group.nodes);
}

export function clusterStatus(nodes: MapNode[]): MapNode["status"] {
  return nodes.some(n => n.status === "critical") ? "critical" : nodes.some(n => n.status === "warning") ? "warning" : nodes.some(n => n.status === "unknown") ? "unknown" : "normal";
}

export function statusShares(nodes: MapNode[]) {
  const result = { normal: 0, warning: 0, critical: 0, unknown: 0 };
  for (const node of nodes) {
    const count = Object.values(node.counts).reduce((sum, value) => sum + value, 0);
    if (count) for (const key of Object.keys(result) as (keyof typeof result)[]) result[key] += node.counts[key] ?? 0;
    else result[node.status] += node.branch_count || 1;
  }
  return result;
}

export function spiderOffsets(count: number) {
  const points: { x: number; y: number }[] = [];
  let radius = 52;
  while (points.length < count) {
    const slots = Math.min(count - points.length, Math.floor(2 * Math.PI * radius / 36));
    for (let index = 0; index < slots; index++) {
      const angle = -Math.PI / 2 + 2 * Math.PI * index / slots;
      points.push({ x: Math.cos(angle) * radius, y: Math.sin(angle) * radius });
    }
    radius += 38;
  }
  return points;
}
