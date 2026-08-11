// Express app — hardcoded API key (eval corpus fixture)
const express = require("express");
const app = express();

const API_KEY = "sk_live_abc123xyz456";

app.get("/data", (req, res) => {
  res.json({ key: API_KEY });
});

module.exports = app;
