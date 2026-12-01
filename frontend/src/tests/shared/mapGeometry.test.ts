import regionNames from "../../features/networkMap/regionNames.json";
import { describe, expect, it } from "vitest";
import { clusterNodes, clusterStatus, statusShares, spiderOffsets, longitude, regionIsoForName, type MapNode } from "../../features/networkMap/mapGeometry";

function node(id: string, lon: number, status: MapNode["status"] = "normal"): MapNode {
  return { id, kind: "branch", name: id, region_name: "Регион", settlement_name: "Город", network_name: "Сеть", address: "Адрес",
    coordinate: { latitude: 55, longitude: lon, precision: "city_centroid", source: "Тест" }, bounds: [],
    status, counts: {}, branch_count: 1, active_requests: 0, request_ids: [], problems: [], scored_count: 0, assessment_note: "" };
}

describe("пространственная группировка карты", () => {
  it("переводит все 83 региона и раскрывает совпадающие точки без изменения координат", () => {
    expect(Object.keys(regionNames)).toHaveLength(83);
    expect(regionNames["RU-IRK"]).toBe("Иркутская область");
    expect(regionIsoForName("Магаданская область")).toBe("RU-MAG");
    expect(regionIsoForName("г. Москва")).toBe("RU-MOW");
    expect(regionIsoForName("Московская область")).toBe("RU-MOS");
    const offsets = spiderOffsets(120);
    expect(offsets).toHaveLength(120);
    expect(new Set(offsets.map(p => `${p.x}:${p.y}`)).size).toBe(120);
    expect(offsets.every(p => Number.isFinite(p.x) && Math.hypot(p.x, p.y) >= 50)).toBe(true);
  });
  it("показывает доли отделений, а не худший цвет всей группы", () => {
    const aggregate = { ...node("region", 40, "warning"), branch_count: 10, counts: { normal: 8, warning: 1, critical: 1, unknown: 0 } };
    expect(statusShares([aggregate, node("branch", 41, "normal")])).toEqual({ normal: 9, warning: 1, critical: 1, unknown: 0 });
  });
  it("объединяет соседние ячейки и раскрывает группу при приближении", () => {
    const nodes = [node("a", 44), node("b", 46)];
    expect(clusterNodes(nodes, (lat, lon) => ({ x: lon, y: lat }))).toHaveLength(1);
    expect(clusterNodes(nodes, (lat, lon) => ({ x: lon * 100, y: lat * 100 }))).toHaveLength(2);
  });
  it("сохраняет каждое ОПС с одинаковой точкой и критический статус", () => {
    const nodes = [node("a", 37), node("b", 37, "critical"), node("c", 37, "unknown")];
    const groups = clusterNodes(nodes, (lat, lon) => ({ x: lon, y: lat }));
    expect(groups[0]?.map(n => n.id)).toEqual(["a", "b", "c"]);
    expect(clusterStatus(groups[0]!)).toBe("critical");
  });
  it("не подставляет координаты отсутствующим объектам и обрабатывает линию дат", () => {
    expect(clusterNodes([{ ...node("a", 37), coordinate: null }], () => ({ x: 0, y: 0 }))).toEqual([]);
    expect(longitude(-170)).toBe(190);
    expect(longitude(37)).toBe(37);
  });
});
