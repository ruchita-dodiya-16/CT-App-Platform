// Secret-like value only in a comment — no patch expected (eval corpus fixture)
// Example: API_KEY = "sk_live_abc123"  <-- this is only in a comment
const express = require("express");
const app = express();

const configValue = "some-other-value";

app.get("/health", (req, res) => {
  res.json({ ok: true });
});

module.exports = app;
