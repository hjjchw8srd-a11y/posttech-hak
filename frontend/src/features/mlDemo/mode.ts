export const legacyFixtureEnabled = import.meta.env.MODE === "test"
  || import.meta.env.VITE_LEGACY_TEST_FIXTURE === "true";
