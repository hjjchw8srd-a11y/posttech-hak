import React from '../../frontend/node_modules/react/index.js';
import { render, screen, fireEvent, waitFor, cleanup } from '../../frontend/node_modules/@testing-library/react/dist/index.js';
import { afterEach, expect, it, vi } from '../../frontend/node_modules/vitest/dist/index.js';
import { AppProviders } from '../../frontend/src/app/providers';
import { useAuth } from '../../frontend/src/features/auth/authContext';
import { createApiClient, ApiClientError } from '../../frontend/src/shared/api/client';

const userA = { id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', version:1, created_at:'2026-11-25T09:00:00Z',updated_at:'2026-11-25T09:00:00Z',archived_at:null, display_name:'A',role_code:'admin',branch_ids:[],region_ids:[],active:true };
const userB = {...userA,id:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',display_name:'B',role_code:'employee'};
function Probe() {
  const auth = useAuth();
  return <><output data-testid="status">{auth.status}</output><output data-testid="user">{auth.user?.id ?? 'none'}</output><button onClick={()=>{void auth.login(userB.id)}}>login B</button><button onClick={()=>{void auth.logout().catch(()=>{})}}>logout</button></>;
}
afterEach(()=>{cleanup();vi.restoreAllMocks()});
it('reproduces local logout on server failure, with server session still valid', async()=>{
  const client=createApiClient();
  vi.spyOn(client,'getHealth').mockResolvedValue({status:'ok',is_demo:true});
  vi.spyOn(client,'getCurrentUser').mockResolvedValue({user:userA,etag:'"1"'});
  vi.spyOn(client,'logout').mockRejectedValue(new ApiClientError({status:503,kind:'server',code:'STORAGE_BUSY',message:'busy'}));
  render(<AppProviders apiClient={client}><Probe/></AppProviders>);
  await waitFor(()=>expect(screen.getByTestId('user').textContent).toBe(userA.id));
  fireEvent.click(screen.getByText('logout'));
  await waitFor(()=>expect(screen.getByTestId('status').textContent).toBe('unauthenticated'));
  expect((await client.getCurrentUser()).user.id).toBe(userA.id);
});
it('reproduces stale bootstrap replacing the newly logged in identity',async()=>{
  let resolveBootstrap;
  const pending=new Promise(resolve=>{resolveBootstrap=resolve});
  const client=createApiClient();
  vi.spyOn(client,'getHealth').mockResolvedValue({status:'ok',is_demo:true});
  vi.spyOn(client,'getCurrentUser').mockReturnValue(pending);
  vi.spyOn(client,'loginDemoSession').mockResolvedValue({user:userB,expires_at:'2026-11-25T17:00:00Z'});
  render(<AppProviders apiClient={client}><Probe/></AppProviders>);
  fireEvent.click(screen.getByText('login B'));
  await waitFor(()=>expect(screen.getByTestId('user').textContent).toBe(userB.id));
  resolveBootstrap({user:userA,etag:'"1"'});
  await waitFor(()=>expect(screen.getByTestId('user').textContent).toBe(userA.id));
});
