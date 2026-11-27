import type { components } from "../../shared/api/schema";

type Registry = components["schemas"]["MlBranchListDTO"];

export function SourceGeoFilters({ registry, region, settlement, onChange, allowSettlement = true }: {
  registry: Registry | undefined;
  region: string;
  settlement: string;
  allowSettlement?: boolean;
  onChange: (changes: Record<string, string>) => void;
}) {
  return <>
    <div className="field-group">
      <label className="field-label" htmlFor="source-region">Регион</label>
      <select id="source-region" className="field-select" value={region} disabled={!registry}
        onChange={(event) => onChange({ region_id: event.target.value, settlement_id: "", branch_id: "" })}>
        <option value="">Все доступные регионы</option>
        {registry?.regions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </div>
    {allowSettlement ? <div className="field-group">
      <label className="field-label" htmlFor="source-settlement">Населённый пункт</label>
      <select id="source-settlement" className="field-select" value={settlement} disabled={!registry}
        onChange={(event) => onChange({ settlement_id: event.target.value, branch_id: "" })}>
        <option value="">Все доступные населённые пункты</option>
        {registry?.settlements.filter((item) => !region || item.region_id === region)
          .map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </div> : null}
  </>;
}
