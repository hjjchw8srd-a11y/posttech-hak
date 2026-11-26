import { createRequire } from 'node:module';
import { dirname } from 'node:path';
const require = createRequire(new URL('../../frontend/package.json', import.meta.url));
const react = require('@vitejs/plugin-react').default;
export default {
  plugins: [react()],
  resolve: { alias: { react: dirname(require.resolve('react')) } },
  test: { environment:'jsdom', globals:false, setupFiles:['./src/tests/setup.ts'], include:['../tasks/reports/FE-01_REVIEW_PROBES.test.tsx'] },
};
