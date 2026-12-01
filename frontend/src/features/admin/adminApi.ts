import type { ApiClient } from "../../shared/api/client";
import type { components } from "../../shared/api/schema";
import { fetchAllPages } from "../branches/branchesApi";

export type ResourceTypeSchema = components["schemas"]["ResourceType"];
export type ResourceTypeCreateSchema = components["schemas"]["ResourceTypeCreate"];
export type ResourceTypePatchSchema = components["schemas"]["ResourceTypePatch"];
export type ResourceTypeListSchema = components["schemas"]["ResourceTypeList"];
export type MaintenanceTypeSchema = components["schemas"]["MaintenanceType"];
export type MaintenanceTypeCreateSchema = components["schemas"]["MaintenanceTypeCreate"];
export type MaintenanceTypePatchSchema = components["schemas"]["MaintenanceTypePatch"];
export type MaintenanceTypeListSchema = components["schemas"]["MaintenanceTypeList"];
export type ContractorSchema = components["schemas"]["Contractor"];
export type ContractorCreateSchema = components["schemas"]["ContractorCreate"];
export type ContractorPatchSchema = components["schemas"]["ContractorPatch"];
export type ContractorListSchema = components["schemas"]["ContractorList"];
export type BranchTypeSchema = components["schemas"]["BranchType"];
export type BranchTypeCreateSchema = components["schemas"]["BranchTypeCreate"];
export type BranchTypePatchSchema = components["schemas"]["BranchTypePatch"];
export type EquipmentTypeSchema = components["schemas"]["EquipmentType"];
export type EquipmentTypeCreateSchema = components["schemas"]["EquipmentTypeCreate"];
export type EquipmentTypePatchSchema = components["schemas"]["EquipmentTypePatch"];
export type CustomFieldSchema = components["schemas"]["CustomField"];
export type CustomFieldCreateSchema = components["schemas"]["CustomFieldCreate"];
export type CustomFieldPatchSchema = components["schemas"]["CustomFieldPatch"];
export type CustomFieldListSchema = components["schemas"]["CustomFieldList"];
export type UserSchema = components["schemas"]["User"];
export type UserCreateSchema = components["schemas"]["UserCreate"];
export type UserPatchSchema = components["schemas"]["UserPatch"];
export type UserListSchema = components["schemas"]["UserList"];
export type RoleListSchema = components["schemas"]["RoleList"];

export type CatalogKind =
  | "branch-types"
  | "equipment-types"
  | "resource-types"
  | "maintenance-types"
  | "contractors";

export type AnyCatalogItem =
  | BranchTypeSchema
  | EquipmentTypeSchema
  | ResourceTypeSchema
  | MaintenanceTypeSchema
  | ContractorSchema;

export interface CatalogListResponse {
  items: AnyCatalogItem[];
  total: number;
  limit: number;
  offset: number;
  revision: number;
}

export function fetchCatalog(
  client: ApiClient,
  kind: CatalogKind,
  signal?: AbortSignal,
): Promise<CatalogListResponse> {
  return fetchAllPages<AnyCatalogItem>(
    (offset, limit, innerSignal) =>
      client.request<CatalogListResponse>({
        method: "GET",
        path: `/catalogs/${kind}`,
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function createCatalogItem(
  client: ApiClient,
  kind: CatalogKind,
  payload: unknown,
  idempotencyKey: string,
): Promise<AnyCatalogItem> {
  return client.request<AnyCatalogItem>({
    method: "POST",
    path: `/catalogs/${kind}`,
    body: payload,
    idempotencyKey,
  });
}

export function updateCatalogItem(
  client: ApiClient,
  kind: CatalogKind,
  id: string,
  etag: string | number,
  payload: unknown,
): Promise<AnyCatalogItem> {
  return client.request<AnyCatalogItem>({
    method: "PATCH",
    path: `/catalogs/${kind}/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function fetchCustomFields(
  client: ApiClient,
  entityType?: CustomFieldSchema["entity_type"],
  signal?: AbortSignal,
): Promise<CustomFieldListSchema> {
  return fetchAllPages<CustomFieldSchema>(
    (offset, limit, innerSignal) =>
      client.request<CustomFieldListSchema>({
        method: "GET",
        path: "/custom-fields",
        query: { entity_type: entityType, limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function createCustomField(
  client: ApiClient,
  payload: CustomFieldCreateSchema,
  idempotencyKey: string,
): Promise<CustomFieldSchema> {
  return client.request<CustomFieldSchema>({
    method: "POST",
    path: "/custom-fields",
    body: payload,
    idempotencyKey,
  });
}

export function updateCustomField(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: CustomFieldPatchSchema,
): Promise<CustomFieldSchema> {
  return client.request<CustomFieldSchema>({
    method: "PATCH",
    path: `/custom-fields/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function fetchUsers(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<UserListSchema> {
  return fetchAllPages<UserSchema>(
    (offset, limit, innerSignal) =>
      client.request<UserListSchema>({
        method: "GET",
        path: "/users",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function createUser(
  client: ApiClient,
  payload: UserCreateSchema,
  idempotencyKey: string,
): Promise<UserSchema> {
  return client.request<UserSchema>({
    method: "POST",
    path: "/users",
    body: payload,
    idempotencyKey,
  });
}

export function updateUser(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: UserPatchSchema,
): Promise<UserSchema> {
  return client.request<UserSchema>({
    method: "PATCH",
    path: `/users/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function archiveUser(client: ApiClient, id: string, version: number): Promise<void> {
  return client.request<void>({
    method: "DELETE",
    path: `/users/${id}`,
    ifMatch: version,
  });
}

export function fetchRoles(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<RoleListSchema> {
  return client.request<RoleListSchema>({
    method: "GET",
    path: "/roles",
    query: { limit: 50, offset: 0 },
    signal,
  });
}
