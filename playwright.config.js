module.exports = {
  testDir: "tests",
  testMatch: "*.spec.js",
  forbidOnly: !!process.env.CI,
  use: { timezoneId: "America/New_York", locale: "en-US" },
};
